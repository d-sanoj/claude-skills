#!/usr/bin/env python3
"""dead-code-hunt: triage dead-code detector output instead of trusting it.

Knip and vulture flag far more code than is actually dead -- on three
real repos they flagged 144 things out of the box and only 9 were dead
(135 false positives, 94%). This script runs the detectors, then
classifies EVERY finding by grepping for real references, using the
rules measured in the experiment behind the dead-code-hunt skill:

  * same-file use              -> ALIVE (over-exported, not dead)
  * FastAPI-route-decorated fn -> ALIVE (framework-registered)
  * Pydantic model_config, or a model field referenced as a dict
    key / kwarg / in scripts or tests, or a field of a model that
    is serialized as a route's response -> ALIVE (framework)
  * dependency loaded by file path rather than import -> ALIVE
  * name used anywhere outside the scanned tree -> ALIVE
  * no references anywhere     -> DEAD (candidate for deletion)
  * name appearing only via getattr / dynamic strings -> NEEDS-HUMAN

It never deletes anything. Delete in a scratch copy or a branch,
run the test suite, re-run the audit: the second pass can reveal
code the first pass could not see (a shared name shields it -- the
train_split case in the experiment).

What it measures is precision on flagged items, NOT recall:
unflagged dead code (imported but never called at runtime, dead
branches) is not measured here.

Usage:
    python3 dead-code-hunt.py audit [PATH] [options]
        PATH is the repo root (default: .). Runs knip (npx knip)
        and/or vulture (vulture <paths> --min-confidence N) when
        the tool is present, parses the output, classifies every
        finding, prints a triage table and a summary.
        Exit 0: no DEAD finding remains. Exit 1: at least one DEAD.
        Exit 2: usage error (bad path, no detector available).

        --tool {knip,vulture,both}   detectors to run (default: both)
        --vulture-paths P [P ...]    paths vulture scans
                                     (default: app if it exists, else .)
        --min-confidence N           vulture threshold (default: 60)
        --vulture-bin PATH           vulture executable (default: look
                                     on PATH, else `sys.executable
                                     -m vulture`)
        --knip-config FILE           passed to knip as --config
        --knip-output FILE           parse saved knip output instead
                                     of running knip (offline re-triage)
        --vulture-output FILE        parse saved vulture output instead
                                     of running vulture
        --json FILE                  write a machine-readable report
        --baseline FILE              diff this run against a previous
                                     --json report; newly revealed
                                     findings are highlighted

Requires: Python 3.10+. Stdlib only. knip and/or vulture installed
separately (the script only shells out to them).
"""

import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path

# Directories never scanned for references: tooling, caches, and
# data/output trees. (data/ holds corpus and recorded runs, not code;
# the experiment's triage excluded it too.)
DEFAULT_EXCLUDES = {
    ".git", ".venv", "venv", "__pycache__", "node_modules", "dist",
    ".tox", ".pytest_cache", ".mypy_cache", "data", "checkpoints",
}

VULTURE_RE = re.compile(
    r"^(.+):(\d+): unused "
    r"(function|method|variable|attribute|property|class|import)"
    r" '([^']+)'"
)
KNIP_SECTION_RE = re.compile(
    r"^(Unused files|Unused exports|Unused dependencies|"
    r"Unused devDependencies|Unresolved imports|Configuration hints)"
    r" \((\d+)\)"
)
KNIP_EXPORT_RE = re.compile(r"^(\S+)(?:\s+function)?\s+(\S+):(\d+):(\d+)\s*$")
KNIP_DEP_RE = re.compile(r"^(\S+)\s+\S+:\d+:\d+\s*$")
ROUTE_DECORATOR_RE = re.compile(
    r"@[\w\.]*\.(get|post|put|patch|delete|route|api_route)\s*\(")
RESPONSE_MODEL_RE = re.compile(r"response_model\s*=\s*([A-Za-z_][\w]*)")
DYNAMIC_FUNCS = {"getattr", "hasattr", "setattr", "delattr",
                 "eval", "exec", "globals", "locals"}
JS_WORD_RE_CACHE = {}


# --------------------------------------------------------------------------
# Finding
# --------------------------------------------------------------------------

class Finding:
    """One detector finding: tool, kind, name, file, line."""

    def __init__(self, tool, kind, name, file, line, confidence=None):
        self.tool = tool
        self.kind = kind
        self.name = name
        self.file = file          # repo-relative, forward slashes
        self.line = line          # 1-based, or None
        self.confidence = confidence
        self.verdict = None       # DEAD | ALIVE | NEEDS-HUMAN
        self.evidence = ""

    def key(self):
        return (self.file, self.name, self.kind)

    def label(self):
        loc = self.file if self.line is None else f"{self.file}:{self.line}"
        return f"{loc} {self.name} ({self.kind})"

    def to_dict(self):
        return {"tool": self.tool, "kind": self.kind, "name": self.name,
                "file": self.file, "line": self.line,
                "confidence": self.confidence, "verdict": self.verdict,
                "evidence": self.evidence}


def parse_vulture_output(text):
    """Parse `vulture` text output into Findings."""
    findings = []
    for line in text.splitlines():
        m = VULTURE_RE.match(line.strip())
        if m:
            findings.append(Finding(
                "vulture", m.group(3), m.group(4), m.group(1),
                int(m.group(2))))
    return findings


def parse_knip_output(text):
    """Parse `knip` text output.

    Returns (findings, unresolved_imports, notes). Unresolved imports
    are configuration issues, not dead-code verdicts, so they are
    reported separately and never classified DEAD.
    """
    findings, unresolved, notes = [], [], []
    section = None
    for raw in text.splitlines():
        line = raw.rstrip()
        m = KNIP_SECTION_RE.match(line)
        if m:
            section = m.group(1)
            continue
        if not line.strip() or section is None:
            continue
        if section == "Unused files":
            findings.append(Finding("knip", "file", line.strip(),
                                    line.strip(), None))
        elif section == "Unused exports":
            m = KNIP_EXPORT_RE.match(line.strip())
            if m:
                findings.append(Finding(
                    "knip", "export", m.group(1), m.group(2),
                    int(m.group(3))))
        elif section in ("Unused dependencies", "Unused devDependencies"):
            m = KNIP_DEP_RE.match(line.strip())
            if m:
                findings.append(Finding(
                    "knip", "dependency", m.group(1), "package.json",
                    None))
        elif section == "Unresolved imports":
            unresolved.append(line.strip())
        elif section == "Configuration hints":
            notes.append(line.strip())
    return findings, unresolved, notes


# --------------------------------------------------------------------------
# Reference index: where is a name actually used?
# --------------------------------------------------------------------------

class Ref:
    """One occurrence of a name: kind, file, line, detail."""

    def __init__(self, kind, file, line, detail=""):
        self.kind = kind    # code | dictkey | kwarg | dynamic | mention
        self.file = file
        self.line = line
        self.detail = detail

    def __repr__(self):
        return f"Ref({self.kind} {self.file}:{self.line} {self.detail})"


class _Scope:
    def __init__(self, kind, parent):
        self.kind = kind    # module | class | function | comprehension
        self.parent = parent
        self.bound = set()


class PyFileIndex:
    """AST index of one Python file.

    Records, per name: code loads that resolve to module scope or to
    an import of that name, attribute uses, dict-key / subscript /
    kwarg uses, dynamic (getattr-style) uses, and prose mentions.
    A Name that resolves to a local binding (parameter, assignment,
    for-target, except-handler, comprehension target) is NOT a
    reference to a module- or class-level definition of the same
    name -- that is the shadowing that hid train_split in the
    experiment, and the reason a bare grep is not enough.
    """

    def __init__(self, path, rel):
        self.path = path
        self.rel = rel
        self.loads = []       # (name, line, resolves_to) resolves_to:
                              #   "module" | ("import", module, orig)
        self.attrs = []       # (attr, line, base_kind)
        self.dictkeys = []    # (name, line)
        self.kwargs = []      # (name, line)
        self.dynamics = []    # (name, line)
        self.mentions = []    # (name, line)
        self.from_imports = {}   # local name -> (module, original name)
        self.plain_imports = {}  # local name -> module
        self.models = {}      # model name -> (is_settings, {field: line})
        self.response_models = []  # (model, line, route_desc)
        self.route_defs = set()    # def lines with a route decorator
        self._parse()

    # -- scope helpers ----------------------------------------------------
    def _resolve(self, scope, name):
        """Where does a Load of `name` resolve? Returns
        ("local",) if a function/comprehension scope binds it,
        ("module",) if it reaches module scope, ("import", mod, orig)
        if it is an imported name, ("unknown",) if bound nowhere."""
        s = scope
        while s is not None:
            if s.kind == "class":
                # Class scope is not visible inside methods.
                s = s.parent
                continue
            if name in s.bound:
                if s.kind == "module":
                    if name in self.from_imports:
                        mod, orig = self.from_imports[name]
                        return ("import", mod, orig)
                    return ("module",)
                return ("local",)
            s = s.parent
        return ("unknown",)

    def _bind_target(self, target, scope):
        if isinstance(target, ast.Name):
            scope.bound.add(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._bind_target(elt, scope)
        elif isinstance(target, ast.Starred):
            self._bind_target(target.value, scope)

    def _bind_args(self, args, scope):
        for a in list(args.posonlyargs) + list(args.args) + list(
                args.kwonlyargs):
            scope.bound.add(a.arg)
        if args.vararg:
            scope.bound.add(args.vararg.arg)
        if args.kwarg:
            scope.bound.add(args.kwarg.arg)

    # -- main walk ---------------------------------------------------------
    def _parse(self):
        try:
            src = self.path.read_text(encoding="utf-8")
            tree = ast.parse(src)
        except (OSError, SyntaxError, UnicodeDecodeError):
            return
        self._walk(tree, _Scope("module", None))

    def _walk(self, node, scope):
        if isinstance(node, ast.Module):
            for stmt in node.body:
                self._walk(stmt, scope)
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scope.bound.add(node.name)
            if self._is_route(node):
                # Vulture reports the decorator's line, not the def
                # line, so record both.
                self.route_defs.add(node.lineno)
                for d in node.decorator_list:
                    self.route_defs.add(d.lineno)
            for d in node.decorator_list:
                self._walk(d, scope)
                self._response_model(d, node)
            fn_scope = _Scope("function", scope)
            self._bind_args(node.args, fn_scope)
            for default in (list(node.args.defaults)
                            + [d for d in node.args.kw_defaults if d]):
                self._walk(default, scope)
            for stmt in node.body:
                self._walk(stmt, fn_scope)
            return
        if isinstance(node, ast.ClassDef):
            scope.bound.add(node.name)
            for base in node.bases:
                self._walk(base, scope)
            is_model = any(self._base_name(b) in ("BaseModel",
                                                  "BaseSettings")
                           for b in node.bases)
            cls_scope = _Scope("class", scope)
            fields = {}
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign) \
                        and isinstance(stmt.target, ast.Name):
                    fields[stmt.target.id] = stmt.lineno
                elif isinstance(stmt, ast.Assign):
                    for t in stmt.targets:
                        if isinstance(t, ast.Name):
                            fields[t.id] = stmt.lineno
                self._walk(stmt, cls_scope)
            if is_model:
                is_settings = any(self._base_name(b) == "BaseSettings"
                                  for b in node.bases)
                self.models[node.name] = (is_settings, fields)
            return
        if isinstance(node, ast.Lambda):
            fn_scope = _Scope("function", scope)
            self._bind_args(node.args, fn_scope)
            self._walk(node.body, fn_scope)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp,
                             ast.GeneratorExp, ast.DictComp)):
            comp_scope = _Scope("comprehension", scope)
            # The outermost iterable is evaluated in the enclosing scope.
            first = True
            for gen in node.generators:
                self._walk(gen.iter, scope if first else comp_scope)
                first = False
                self._bind_target(gen.target, comp_scope)
                for cond in gen.ifs:
                    self._walk(cond, comp_scope)
            self._walk(node.key, comp_scope) if isinstance(
                node, ast.DictComp) else self._walk(node.elt, comp_scope)
            if isinstance(node, ast.DictComp):
                self._walk(node.value, comp_scope)
            return
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                scope.bound.add(local)
                self.plain_imports[local] = alias.name
            return
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                local = alias.asname or alias.name
                scope.bound.add(local)
                self.from_imports[local] = (node.module or "",
                                            alias.name)
            return
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                res = self._resolve(scope, node.id)
                if res[0] in ("module", "import", "unknown"):
                    # "unknown" is a global the file never binds: it
                    # can only be a reference if imported -- resolved
                    # at classify time via from_imports.
                    self.loads.append((node.id, node.lineno, res))
            elif isinstance(node.ctx, ast.Store):
                scope.bound.add(node.id)
            return
        if isinstance(node, ast.Attribute):
            self._walk(node.value, scope)
            base_kind = "other"
            if isinstance(node.value, ast.Name):
                res = self._resolve(scope, node.value.id)
                if res[0] == "import":
                    base_kind = ("import", res[1])
                elif node.value.id in ("self", "cls"):
                    base_kind = "self"
                elif res[0] == "local":
                    base_kind = "local"
            self.attrs.append((node.attr, node.lineno, base_kind))
            return
        if isinstance(node, ast.keyword):
            if node.arg is not None:
                self.kwargs.append((node.arg, node.lineno))
            if node.value is not None:
                self._walk(node.value, scope)
            return
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    self.dictkeys.append((k.value, k.lineno))
                elif k is not None:
                    self._walk(k, scope)
                if v is not None:
                    self._walk(v, scope)
            return
        if isinstance(node, ast.Subscript):
            sl = node.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                self.dictkeys.append((sl.value, sl.lineno))
            else:
                self._walk(sl, scope)
            self._walk(node.value, scope)
            return
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in DYNAMIC_FUNCS:
                for arg in node.args:
                    if isinstance(arg, ast.Constant) \
                            and isinstance(arg.value, str):
                        self.dynamics.append((arg.value, arg.lineno))
            for child in ast.iter_child_nodes(node):
                self._walk(child, scope)
            return
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            self.mentions.append((node.value, node.lineno))
            return
        if isinstance(node, (ast.For, ast.AsyncFor)):
            self._walk(node.iter, scope)
            self._bind_target(node.target, scope)
            for stmt in node.body + node.orelse:
                self._walk(stmt, scope)
            return
        if isinstance(node, ast.ExceptHandler):
            if node.name:
                scope.bound.add(node.name)
            for stmt in node.body:
                self._walk(stmt, scope)
            return
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                self._walk(item.context_expr, scope)
                if item.optional_vars:
                    self._bind_target(item.optional_vars, scope)
            for stmt in node.body:
                self._walk(stmt, scope)
            return
        if isinstance(node, ast.NamedExpr):
            self._walk(node.value, scope)
            self._bind_target(node.target, scope)
            return
        if isinstance(node, ast.Return):
            # Route handlers returning a model: the model is serialized.
            if node.value is not None:
                self._walk(node.value, scope)
                if isinstance(node.value, ast.Call) \
                        and isinstance(node.value.func, ast.Name):
                    model = node.value.func.id
                    if model in self.models:
                        self.response_models.append(
                            (model, node.lineno,
                             f"returned by {self._enclosing_fn(scope)}"))
            return
        for child in ast.iter_child_nodes(node):
            self._walk(child, scope)

    @staticmethod
    def _base_name(base):
        if isinstance(base, ast.Name):
            return base.id
        if isinstance(base, ast.Attribute):
            return base.attr
        return ""

    @staticmethod
    def _is_route(node):
        for d in node.decorator_list:
            try:
                text = ast.unparse(d)
            except Exception:  # noqa: BLE001
                continue
            if ROUTE_DECORATOR_RE.search("@" + text):
                return True
        return False

    def _response_model(self, decorator, node):
        try:
            text = ast.unparse(decorator)
        except Exception:  # noqa: BLE001
            return
        m = RESPONSE_MODEL_RE.search(text)
        if m:
            self.response_models.append(
                (m.group(1), decorator.lineno,
                 f"response_model of {node.name}"))

    @staticmethod
    def _enclosing_fn(scope):
        s = scope
        while s is not None:
            if s.kind == "function":
                return "a route handler"
            s = s.parent
        return "a route handler"


def strip_js_code(text):
    """Strip JS comments, strings and regex literals, keeping code.

    Returns (code, dictkey_strings): dictkey_strings are string
    literals used as object keys ("name": ...) -- those count as
    references, prose strings do not. The returned code has the same
    length as the input (stripped spans become spaces, newlines kept),
    so character offsets map back to the original line numbers.

    Regex literals need care: a regex can contain a quote (/"/
    swallowed 10KB of markdown.js in the first version, because the
    quote opened a phantom string). A `/` starts a regex when the
    previous significant token cannot end an expression.
    """
    out = list(text)
    dictkeys = []
    n = len(text)
    i = 0
    prev_word = ""
    prev_char = ""
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j == -1 else j
            for k in range(i, j):
                out[k] = " "
            i = j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
            continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            raw = text[i + 1:j] if j < n else text[i + 1:]
            k = j
            while k < n and text[k] in " \t":
                k += 1
            if k < n and text[k] == ":":
                dictkeys.append(raw)
            for k2 in range(i, min(j + 1, n)):
                if out[k2] != "\n":
                    out[k2] = " "
            prev_word, prev_char = "", c
            i = j + 1 if j < n else n
            continue
        if c == "`":
            # Template literal: blank everything except ${...}
            # interpolations, which stay as code.
            j = i + 1
            spans = []
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text.startswith("${", j):
                    depth = 1
                    k = j + 2
                    while k < n and depth:
                        if text[k] == "{":
                            depth += 1
                        elif text[k] == "}":
                            depth -= 1
                        k += 1
                    spans.append((j, k))
                    j = k
                    continue
                if text[j] == "`":
                    break
                j += 1
            end = j + 1 if j < n else n
            for k2 in range(i, end):
                if out[k2] != "\n":
                    out[k2] = " "
            for a, b in spans:
                for k2 in range(a, b):
                    out[k2] = text[k2]
            prev_word, prev_char = "", c
            i = end
            continue
        if c == "/" and _js_regex_follows(text, i, prev_char, prev_word):
            j = i + 1
            in_class = False
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "[":
                    in_class = True
                elif text[j] == "]":
                    in_class = False
                elif text[j] == "/" and not in_class:
                    break
                elif text[j] == "\n":
                    break
                j += 1
            while j + 1 < n and text[j + 1].isalpha():
                j += 1
            for k2 in range(i, min(j + 1, n)):
                if out[k2] != "\n":
                    out[k2] = " "
            prev_word, prev_char = "", c
            i = j + 1
            continue
        if c.isalnum() or c in "_$":
            j = i
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            prev_word, prev_char = text[i:j], text[j - 1]
            i = j
            continue
        prev_word, prev_char = "", c
        i += 1
    return "".join(out), dictkeys


_REGEX_PREV_WORDS = {"return", "typeof", "case", "delete", "void", "in",
                     "of", "new", "yield", "await", "else", "do", "throw"}


def _js_regex_follows(text, i, prev_char, prev_word):
    """Is the `/` at i the start of a regex literal?"""
    if prev_char == "":
        return True
    if prev_char in "(,=:[!&|?{};":
        return True
    if prev_word in _REGEX_PREV_WORDS:
        return True
    before = text[:i].rstrip()
    if before.endswith("=>"):
        return True
    return False


_JS_BIND_RES = [
    re.compile(r"\b(?:const|let|var|function\*?|class)\s+"
               r"([A-Za-z_$][\w$]*)"),
    re.compile(r"\b(?:const|let|var)\s*\{([^}]*)\}"),
    re.compile(r"\bcatch\s*\(\s*([A-Za-z_$][\w$]*)"),
    re.compile(r"\bfunction\s*\*?\s*[A-Za-z_$][\w$]*\s*\(([^)]*)\)"),
    re.compile(r"\(([^)]*)\)\s*=>"),
    re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*=>"),
]


def _js_local_bindings(code):
    """Names the file binds itself: declarations, params, catch
    targets, destructured names. A bare use of such a name in this
    file refers to the local binding, not to an export of the same
    name from another file (the BACKGROUND case: make-favicon.js
    declares its own BACKGROUND)."""
    bound = set()
    for rx in _JS_BIND_RES:
        for m in rx.finditer(code):
            chunk = m.group(1)
            for name in re.findall(r"[A-Za-z_$][\w$]*", chunk):
                bound.add(name)
    return bound


def _js_import_bindings(code):
    """Names the file imports: a bare use of one refers to the
    imported export, so it counts as a reference."""
    bound = set()
    for m in re.finditer(r"\bimport\s*\{([^}]*)\}", code):
        for name in re.findall(r"[A-Za-z_$][\w$]*", m.group(1)):
            bound.add(name)
    for m in re.finditer(r"\bimport\s+([A-Za-z_$][\w$]*)\s+from\b", code):
        bound.add(m.group(1))
    for m in re.finditer(r"\bimport\s*\*\s*as\s+([A-Za-z_$][\w$]*)", code):
        bound.add(m.group(1))
    return bound


class ReferenceIndex:
    """Repo-wide reference index for one audit run."""

    def __init__(self, repo, scanned_paths, exclude=None):
        self.repo = Path(repo)
        self.scanned = [Path(p) for p in scanned_paths]
        self.exclude = set(exclude or DEFAULT_EXCLUDES)
        self.py_files = {}    # rel path -> PyFileIndex
        self.text_files = []  # rel paths of all other text files
        self._build()

    def _is_excluded(self, path):
        return any(part in self.exclude for part in path.parts)

    def _build(self):
        for path in sorted(self.repo.rglob("*")):
            if not path.is_file() or self._is_excluded(
                    path.relative_to(self.repo)):
                continue
            rel = path.relative_to(self.repo).as_posix()
            if path.suffix == ".py":
                self.py_files[rel] = PyFileIndex(path, rel)
            elif path.suffix in (".js", ".mjs", ".ts", ".html", ".json",
                                 ".md", ".txt", ".yaml", ".yml", ".toml"):
                self.text_files.append(rel)

    def _is_scanned(self, rel):
        if not self.scanned:
            return True
        return any(rel == str(p) or rel.startswith(str(p).rstrip("/") + "/")
                   for p in self.scanned)

    def module_of(self, rel):
        """Dotted module name for a repo-relative .py path."""
        return rel[:-3].replace("/", ".")

    def refs_for(self, finding):
        """All occurrences of finding.name, excluding the finding's
        own definition line. Returns a list of Ref."""
        name, fline, ffile = finding.name, finding.line, finding.file
        refs = []
        mod = self.module_of(ffile) if ffile.endswith(".py") else None
        for rel, idx in self.py_files.items():
            for n, line, res in idx.loads:
                if n != name or (rel == ffile and line == fline):
                    continue
                if res[0] == "import" and mod is not None:
                    if res[1] == mod and res[2] == name:
                        refs.append(Ref("code", rel, line,
                                        "imported from "
                                        f"{mod} and called"))
                elif res[0] == "module" and rel == ffile:
                    refs.append(Ref("code", rel, line,
                                    "used in module scope"))
                elif res[0] == "module" and rel != ffile:
                    # Same name, different module, no import link:
                    # a different global. Not a reference.
                    continue
                elif res[0] == "unknown":
                    # Unbound load: a reference only if this file
                    # imports the name from the finding's module.
                    if rel in self.py_files and name in \
                            self.py_files[rel].from_imports:
                        fm, orig = self.py_files[rel].from_imports[name]
                        if mod is not None and fm == mod \
                                and orig == name:
                            refs.append(Ref("code", rel, line,
                                            f"imported from {mod}"))
            for attr, line, base in idx.attrs:
                if attr != name or (rel == ffile and line == fline):
                    continue
                if base == ("import", mod):
                    refs.append(Ref("code", rel, line,
                                    f"called as {mod}.{name}"))
                elif isinstance(base, tuple) and base[0] == "import":
                    continue  # e.g. random.sample -- another module's
                else:
                    refs.append(Ref("code", rel, line,
                                    f".{name} attribute use"))
            for k, line in idx.dictkeys:
                if k == name and not (rel == ffile and line == fline):
                    refs.append(Ref("dictkey", rel, line,
                                    f'"{name}" as a dict key'))
            for k, line in idx.kwargs:
                if k == name and not (rel == ffile and line == fline):
                    refs.append(Ref("kwarg", rel, line,
                                    f"{name}= keyword argument"))
            for k, line in idx.dynamics:
                if k == name:
                    refs.append(Ref("dynamic", rel, line,
                                    f'"{name}" via getattr/dynamic'))
            for k, line in idx.mentions:
                # A mention is a word inside a longer string (a
                # docstring listing from_file among the API, prose in
                # a comment string) -- recorded so the evidence can
                # say so, but never counted as a use. The line is the
                # line the word itself is on, not the string's first
                # line: a module docstring starts at line 1 and names
                # from_file at line 4.
                m = re.search(r"\b" + re.escape(name) + r"\b", k)
                if m is not None \
                        and not (rel == ffile and line == fline):
                    mention_line = line + k[:m.start()].count("\n")
                    refs.append(Ref("mention", rel, mention_line,
                                    f'"{name}" mentioned in a string'))
        # JSON data files: dict keys are references (serialized shape).
        for rel in self.text_files:
            if not rel.endswith(".json"):
                continue
            try:
                data = json.loads((self.repo / rel).read_text(
                    encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                continue
            if _json_has_key(data, name):
                refs.append(Ref("dictkey", rel, None,
                                f'"{name}" as a key in {rel}'))
        return refs

    def js_refs_for(self, finding):
        """Code references in JS/TS/HTML files (strings, comments
        and regexes stripped).

        A bare use counts unless the file binds the name itself
        (const/let/var/function/class, a parameter, a catch target):
        then it is the file's own BACKGROUND, not the export -- the
        make-favicon.js case. An import of the name, or a `.name`
        attribute use, still counts: those refer to the export.
        In the finding's own file the definition is the only binding,
        so same-file uses always count.
        """
        name = finding.name
        pat = re.compile(r"\b" + re.escape(name) + r"\b")
        refs = []
        for rel in self.text_files:
            if not rel.endswith((".js", ".mjs", ".ts", ".html")):
                continue
            try:
                text = (self.repo / rel).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            code, dictkeys = strip_js_code(text)
            if name in dictkeys:
                line = _line_of(text, text.find(f'"{name}"'))
                if not (rel == finding.file and line == finding.line):
                    refs.append(Ref("dictkey", rel, line,
                                    f'"{name}" as an object key'))
            same_file = rel == finding.file
            bound = set() if same_file else _js_local_bindings(code)
            imported = _js_import_bindings(code)
            for m in pat.finditer(code):
                line = code[:m.start()].count("\n") + 1
                if same_file and line == finding.line:
                    continue
                before = code[:m.start()].rstrip()
                if before.endswith("."):
                    refs.append(Ref("code", rel, line,
                                    f".{name} attribute use"))
                elif name in imported:
                    refs.append(Ref("code", rel, line,
                                    f"imported and used"))
                elif name in bound:
                    continue  # the file's own binding, not the export
                else:
                    refs.append(Ref("code", rel, line, "used in code"))
        return refs

    def text_search(self, needle):
        """Raw-text occurrences of `needle` anywhere in the repo
        (used for dependency names and file paths)."""
        hits = []
        for rel, idx in self.py_files.items():
            try:
                lines = (self.repo / rel).read_text(
                    encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for i, line in enumerate(lines, 1):
                if needle in line:
                    hits.append((rel, i, line.strip()[:120]))
        for rel in self.text_files:
            if rel in ("package.json", "package-lock.json"):
                continue
            try:
                lines = (self.repo / rel).read_text(
                    encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for i, line in enumerate(lines, 1):
                if needle in line:
                    hits.append((rel, i, line.strip()[:120]))
        return hits

    def model_field(self, finding):
        """If the finding's name is a field of a Pydantic model
        anywhere in the repo, return (model_name, is_settings,
        field_file, field_line).

        Repo-wide on purpose: vulture flags the *use* site -- an
        attribute set on a model instance in a service -- while the
        field is defined in the model file. `error` is flagged at
        training_service.py:309 but defined as a field of
        TrainJobStatus in models/train.py.
        """
        if not finding.file.endswith(".py"):
            return None
        for rel, idx in self.py_files.items():
            for model, (is_settings, fields) in idx.models.items():
                if finding.name in fields:
                    return (model, is_settings, rel,
                            fields[finding.name])
        return None

    def is_route_def(self, finding):
        idx = self.py_files.get(finding.file)
        return bool(idx) and finding.line in idx.route_defs

    def serialized_models(self):
        """model name -> list of (file, line, description) showing
        the model is serialized: response_model or returned by a
        route handler."""
        out = {}
        for rel, idx in self.py_files.items():
            for model, line, desc in idx.response_models:
                out.setdefault(model, []).append((rel, line, desc))
        return out


def _json_has_key(data, name):
    if isinstance(data, dict):
        return name in data or any(_json_has_key(v, name)
                                   for v in data.values())
    if isinstance(data, list):
        return any(_json_has_key(v, name) for v in data)
    return False


def _line_of(text, pos):
    return text[:pos].count("\n") + 1 if pos >= 0 else None


# --------------------------------------------------------------------------
# Classification
# --------------------------------------------------------------------------

def classify(finding, index):
    """Apply the experiment's triage rules. Sets verdict + evidence."""
    name = finding.name

    if finding.kind == "dependency":
        hits = index.text_search(name)
        if hits:
            # A prose mention (README, changelog, comment) is not the
            # evidence that matters; a file-path load is. Rank hits:
            # a path load beats a code mention beats a comment.
            def rank(hit):
                _rel, _line, text = hit
                score = 0
                if "node_modules" in text:
                    score += 2
                if not text.lstrip().startswith(("//", "#", "*", "<!--")):
                    score += 1
                if _rel.endswith((".py", ".js", ".mjs", ".ts")):
                    score += 1
                return score
            rel, line, _ = max(hits, key=rank)
            finding.verdict = "ALIVE"
            finding.evidence = (
                f"loaded by file path, never imported: {name!r} "
                f"appears in {rel}:{line} ({len(hits)} hit(s))")
        else:
            finding.verdict = "DEAD"
            finding.evidence = ("no import and no file-path reference "
                                "anywhere in the repo")
        return

    if finding.kind == "file":
        hits = [h for h in index.text_search(finding.file)
                if h[0] != finding.file]
        base = Path(finding.file).name
        if not hits:
            hits = [h for h in index.text_search(base)
                    if h[0] != finding.file]
        if hits:
            rel, line, _ = hits[0]
            finding.verdict = "ALIVE"
            finding.evidence = (f"referenced by path in {rel}:{line} "
                                f"({len(hits)} hit(s))")
        else:
            finding.verdict = "DEAD"
            finding.evidence = ("no file in the repo references this "
                                "path, and no entry point lists it")
        return

    if name == "model_config":
        finding.verdict = "ALIVE"
        finding.evidence = ("Pydantic-reserved name: the framework "
                            "reads model_config, code never does")
        return

    if finding.kind in ("function", "method") \
            and index.is_route_def(finding):
        finding.verdict = "ALIVE"
        finding.evidence = ("FastAPI route handler: registered by its "
                            "@router/@app decorator, never called by name")
        return

    field = index.model_field(finding)
    refs = index.refs_for(finding)
    if finding.file.endswith((".js", ".mjs", ".ts")):
        refs = refs + index.js_refs_for(finding)
    code = [r for r in refs if r.kind == "code"]
    dictkey = [r for r in refs if r.kind in ("dictkey", "kwarg")]
    dynamic = [r for r in refs if r.kind == "dynamic"]
    mentions = [r for r in refs if r.kind == "mention"]

    if field is not None:
        model, _is_settings, _ff, _fl = field
        where = f" ({_ff}:{_fl})" if _ff != finding.file else ""
        if dictkey:
            r = dictkey[0]
            finding.verdict = "ALIVE"
            finding.evidence = (
                f"Pydantic model field of {model}{where}, referenced "
                f"as a dict key / kwarg at {r.file}:{r.line}")
            return
        serialized = index.serialized_models().get(model, [])
        if serialized:
            rel, line, desc = serialized[0]
            finding.verdict = "ALIVE"
            finding.evidence = (
                f"Pydantic model field of {model}{where}, serialized "
                f"as the {desc} ({rel}:{line}); deleting it changes "
                f"the API shape even though no code names it")
            return
        if code:
            r = code[0]
            finding.verdict = "ALIVE"
            finding.evidence = (f"Pydantic model field of {model}"
                                f"{where}, used at {r.file}:{r.line}")
            return
        # A model field with no references at all is a DEAD candidate
        # -- but say what the risk is: a response-model field changes
        # the API shape, a Settings field only lives if code reads it.
        finding.verdict = "DEAD"
        if _is_settings:
            finding.evidence = (
                f"no references anywhere; a Settings field is only "
                f"alive if code reads settings.{name} -- none does")
        else:
            finding.evidence = (
                f"no references anywhere; NOTE: this is a field of the "
                f"Pydantic model {model} -- confirm the serialized/API "
                f"shape allows removing it before deleting")
        return

    if code:
        same = [r for r in code if r.file == finding.file]
        outside = [r for r in code
                   if not index._is_scanned(r.file)]
        r = (same or outside or code)[0]
        if same:
            finding.verdict = "ALIVE"
            finding.evidence = (
                f"used in its own file at {finding.file}:{same[0].line}"
                f" ({len(same)} same-file use(s)) -- over-exported, "
                f"not dead")
        elif outside:
            finding.verdict = "ALIVE"
            finding.evidence = (
                f"used outside the scanned tree at "
                f"{outside[0].file}:{outside[0].line} "
                f"({len(outside)} outside use(s))")
        else:
            finding.verdict = "ALIVE"
            finding.evidence = (f"used at {r.file}:{r.line} "
                                f"({len(code)} use(s))")
        return

    if dictkey:
        r = dictkey[0]
        finding.verdict = "ALIVE"
        finding.evidence = (f"referenced as a dict key / kwarg at "
                            f"{r.file}:{r.line}")
        return

    if dynamic:
        r = dynamic[0]
        finding.verdict = "NEEDS-HUMAN"
        finding.evidence = (
            f"referenced only via getattr/dynamic strings "
            f"({r.file}:{r.line}) -- a human must decide whether the "
            f"dynamic lookup is live")
        return

    if mentions:
        r = mentions[0]
        finding.verdict = "DEAD"
        finding.evidence = (
            f"no code reference anywhere; only a prose/string mention "
            f"at {r.file}:{r.line} (a mention is not a use)")
        return

    finding.verdict = "DEAD"
    finding.evidence = "no references anywhere in the repo"


# --------------------------------------------------------------------------
# Running the detectors
# --------------------------------------------------------------------------

def run_vulture(repo, paths, min_confidence, vulture_bin):
    if vulture_bin:
        cmd = [vulture_bin] + paths + ["--min-confidence",
                                       str(min_confidence)]
    elif _which("vulture"):
        cmd = ["vulture"] + paths + ["--min-confidence",
                                     str(min_confidence)]
    else:
        cmd = [sys.executable, "-m", "vulture"] + paths + [
            "--min-confidence", str(min_confidence)]
    proc = subprocess.run(cmd, cwd=str(repo), capture_output=True,
                          text=True, timeout=600)
    if not proc.stdout.strip() and proc.stderr.strip():
        # vulture prints nothing on a clean run, so output on stderr with
        # nothing on stdout means the run itself failed -- most commonly
        # the `python -m vulture` fallback when vulture is not installed
        # (exit 1, "No module named vulture"). Fail loud: a silent
        # 0-finding report would read as a clean bill of health.
        raise RuntimeError("vulture failed: " + proc.stderr[-500:])
    if proc.returncode not in (0, 1, 3) and not proc.stdout.strip():
        raise RuntimeError("vulture failed: " + proc.stderr[-500:])
    return proc.stdout


def run_knip(repo, config):
    cmd = ["npx", "--yes", "knip"]
    if config:
        cmd += ["--config", str(config)]
    proc = subprocess.run(cmd, cwd=str(repo), capture_output=True,
                          text=True, timeout=600)
    if not proc.stdout.strip() and proc.stderr.strip():
        raise RuntimeError("knip failed: " + proc.stderr[-500:])
    return proc.stdout


def _which(name):
    import shutil
    return shutil.which(name)


# --------------------------------------------------------------------------
# Audit command
# --------------------------------------------------------------------------

def audit(args):
    repo = Path(args.path or ".").resolve()
    if not repo.is_dir():
        print(f"error: no such directory: {repo}", file=sys.stderr)
        return 2

    tool = args.tool
    vulture_paths = args.vulture_paths
    if vulture_paths is None:
        vulture_paths = ["app"] if (repo / "app").is_dir() else ["."]

    findings, unresolved, notes = [], [], []
    ran = []

    if tool in ("vulture", "both"):
        try:
            if args.vulture_output:
                text = Path(args.vulture_output).read_text()
            else:
                text = run_vulture(repo, vulture_paths,
                                   args.min_confidence, args.vulture_bin)
            findings += parse_vulture_output(text)
            ran.append("vulture")
        except (RuntimeError, OSError, FileNotFoundError) as exc:
            print(f"warning: vulture unavailable, skipped: {exc}",
                  file=sys.stderr)

    if tool in ("knip", "both"):
        try:
            if args.knip_output:
                text = Path(args.knip_output).read_text()
            else:
                text = run_knip(repo, args.knip_config)
            k_findings, unresolved, notes = parse_knip_output(text)
            findings += k_findings
            ran.append("knip")
        except (RuntimeError, OSError, FileNotFoundError) as exc:
            print(f"warning: knip unavailable, skipped: {exc}",
                  file=sys.stderr)

    if not ran:
        print("error: no detector ran -- install vulture and/or knip, "
              "or pass --vulture-output / --knip-output with saved "
              "output", file=sys.stderr)
        return 2

    scanned = vulture_paths if tool == "vulture" else ["."]
    index = ReferenceIndex(repo, scanned)
    for f in findings:
        classify(f, index)
    findings.sort(key=lambda f: (f.file, f.line or 0, f.name))

    dead = [f for f in findings if f.verdict == "DEAD"]
    alive = [f for f in findings if f.verdict == "ALIVE"]
    human = [f for f in findings if f.verdict == "NEEDS-HUMAN"]

    report = {
        "repo": str(repo),
        "detectors": ran,
        "counts": {"findings": len(findings), "dead": len(dead),
                   "alive": len(alive), "needs_human": len(human)},
        "findings": [f.to_dict() for f in findings],
        "unresolved_imports": unresolved,
        "notes": notes,
    }

    baseline_diff = None
    if args.baseline:
        try:
            prev = json.loads(Path(args.baseline).read_text())
            prev_keys = {tuple(f["file"] for _ in [0]) and
                         (f["file"], f["name"], f["kind"])
                         for f in prev.get("findings", [])}
            new_keys = {f.key() for f in findings}
            new = [f for f in findings if f.key() not in prev_keys]
            gone = [f for f in prev.get("findings", [])
                    if (f["file"], f["name"], f["kind"]) not in new_keys]
            baseline_diff = {
                "new": [f.to_dict() for f in new],
                "gone": gone,
            }
            report["baseline"] = baseline_diff
        except (OSError, ValueError, KeyError) as exc:
            print(f"warning: could not read baseline: {exc}",
                  file=sys.stderr)

    # -- triage table -------------------------------------------------------
    print(f"# dead-code-hunt: {repo}")
    print(f"detectors: {', '.join(ran)}; "
          f"findings: {len(findings)}")
    print()
    print(f"{'finding':<52} {'verdict':<12} evidence")
    print("-" * 110)
    for f in findings:
        label = f.label()
        if len(label) > 50:
            label = label[:47] + "..."
        print(f"{label:<52} {f.verdict:<12} {f.evidence}")
    print()
    if unresolved:
        print(f"Unresolved imports ({len(unresolved)}) -- "
              f"configuration issues, not dead code:")
        for u in unresolved:
            print(f"  {u}")
        print()
    if baseline_diff is not None:
        new, gone = baseline_diff["new"], baseline_diff["gone"]
        if new:
            print("NEWLY REVEALED since the baseline "
                  "(delete-then-re-run surfaces name-shadowed code):")
            for f in new:
                print(f"  NEW {f['file']}:{f['line']} {f['name']} "
                      f"({f['kind']}) -> {f['verdict']}")
            print()
        if gone:
            print(f"GONE since the baseline ({len(gone)}): "
                  + ", ".join(f"{g['file']}:{g['line']} {g['name']}"
                              for g in gone))
            print()
    print(f"Summary: {len(findings)} findings, {len(dead)} DEAD, "
          f"{len(alive)} ALIVE, {len(human)} NEEDS-HUMAN.")
    print("This measures precision on flagged items, not recall: "
          "unflagged dead code is not measured here.")
    if dead:
        print("Next: delete the DEAD items in a scratch copy or a "
              "branch, run the test suite, then re-run the audit -- "
              "the second pass can reveal code the first pass could "
              "not see.")

    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2))
        print(f"Report in {args.json}")

    return 1 if dead else 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="dead-code-hunt",
        description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("audit", help="run the detectors and triage "
                       "every finding")
    a.add_argument("path", nargs="?", default=".")
    a.add_argument("--tool", choices=["knip", "vulture", "both"],
                   default="both")
    a.add_argument("--vulture-paths", nargs="+", default=None)
    a.add_argument("--min-confidence", type=int, default=60)
    a.add_argument("--vulture-bin", default=None)
    a.add_argument("--knip-config", default=None)
    a.add_argument("--knip-output", default=None)
    a.add_argument("--vulture-output", default=None)
    a.add_argument("--json", default=None)
    a.add_argument("--baseline", default=None)

    args = ap.parse_args(argv)
    if args.cmd == "audit":
        return audit(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
