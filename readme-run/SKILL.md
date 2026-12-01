---
name: readme-run
description: Run the runnable code examples in a README and report which ones fail — in file order and standalone. Use when a README's examples are the contract: before a release, in CI, or after any edit that touches an example.
---

# Readme-run: 132 README examples, 120 work in order, 101 work standalone

Tuesday, December 1. I ran every `>>>` example in the READMEs of seven popular Python libraries — xmltodict, humanize, attrs, dateutil, more-itertools, rich, tqdm — 132 examples in total, each one twice: in file order with one shared namespace, the way a reader typing from the top would, and standalone with a fresh namespace per block, the way a reader who jumps straight to one section would. 120 passed in order (91%). 101 passed standalone (77%). The 19 that only work in order are not broken, but they are not self-contained either: they silently depend on an import or a variable from an earlier block, and a reader who lands mid-page fails.

The worst case is xmltodict: 19/25 in order, 11/25 standalone. The README has exactly one `import xmltodict`, and it sits in block 6 of 9. Everything above it fails for a reader who starts at the top. With `--setup "import json, xmltodict; from xmltodict import parse, unparse"` it goes to 21/25 in both modes — reproducing the dev.to numbers exactly (11/25 and 21/25, Szabolcs Keri, 2026-11-28). The full story is in the blog post ["README examples, one section at a time"](https://sanoj.dev/blog/readme-examples-one-section/) (December 1, 2026).

```bash
S="${CLAUDE_SKILL_DIR}/scripts"
python3 "$S/readme-run.py" check README.md
python3 "$S/readme-run.py" check README.md --setup "import json, xmltodict; from xmltodict import parse, unparse"
python3 "$S/readme-run.py" check README.rst --pythonpath src --json report.json
```

Tools: Python 3.10+. Standard library only, no packages, no network, no model calls. Exit code 1 when any block fails, errors, or times out; 0 otherwise. A block that passes in order but fails standalone fails the check — the reader who jumps to one section fails, so the check fails too. Skipped blocks (network, shell-out, destructive) do not fail the run.

## The measurement behind it

Seven repos, 132 examples, cloned 2026-12-01, each library installed the way a reader installs it — `pip install` from PyPI where the package needs a build step (humanize), otherwise importable straight from the clone on `PYTHONPATH`. `httpx` and `requests` are the control: every one of their examples needs the network, so the checker refuses to run them.

| Repo | In order | Standalone |
| --- | --- | --- |
| xmltodict | 19/25 | 11/25 |
| humanize | 61/62 | 50/62 |
| attrs | 11/11 | 11/11 |
| dateutil | 13/13 | 13/13 |
| more-itertools | 11/11 | 11/11 |
| rich | 5/6 | 5/6 |
| tqdm | 0/4 | 0/4 |
| **Total (7 repos, 132 examples)** | **120/132 (91%)** | **101/132 (77%)** |

The 12 that fail even in order:

| # | Repo | Failure | Cause |
| --- | --- | --- | --- |
| 1 | xmltodict, block 1 | `json` never imported | README never shows `import json` |
| 2 | xmltodict, block 2 | namespace comparison returns `False` | genuinely wrong: with `process_namespaces=True` the root also gets an `@xmlns` mapping, so the shown dict is not what `parse` returns (masked in run 1 by the missing import; visible with setup) |
| 3 | xmltodict, block 3 | `xml` never defined | `xml` is defined in doctest block 2 (line 41); block 3 fails in run 1 on the missing `import xmltodict`, and with `--setup` on the wrong output |
| 4 | xmltodict, block 4 | `GzipFile` never imported + file missing | README never shows `from gzip import GzipFile`, and `discogs_artists.xml.gz` is not in the repo |
| 5 | xmltodict, block 5 | `unparse` never imported | README never shows `from xmltodict import parse, unparse` |
| 6 | xmltodict, block 6 | attribute order | README shows `<text stroke="2" color="red">`, the code produces `<text color="red" stroke="2">` |
| 7 | humanize, block 12 | placeholder path | `activate("pt_BR", path="path/to/my/own/translation/")` — the path does not exist, so it raises FileNotFoundError where the README shows a translation object |
| 8 | rich, block 3 | `console` never defined | `console = Console()` lives in a plain `python` block, which the checker lists but does not run |
| 9–12 | tqdm, blocks 1–2 | `tqdm` never imported | the 4 `>>>` lines are fragments of API docstrings reproduced in the README (`t = tqdm(total=filesize)`, `with tqdm.wrapattr(...)`), not runnable examples; `filesize`, `stream`, `file_obj` are never defined either |

The other xmltodict failures in run 1 are the same missing-import story from a different angle: the README has exactly one `import xmltodict`, and it sits in block 6 of 9. Everything above it fails for a reader who starts at the top.

The 19 that only work in order (pass in order, fail standalone): xmltodict 8 (blocks 7, 8, 9 ride on the `import xmltodict` in block 6), humanize 11 (blocks 5, 6, 11 ride on `import humanize`, `import datetime as dt` and `delta` from earlier blocks). A reader who jumps to one section fails; a reader who types from the top succeeds.

One measurement trap, worth knowing before you trust the numbers: humanize from a source install is broken in a way the PyPI install is not. The clone ships `.po` files only; the `.mo` catalogs are compiled at release time, so `pip install` from the clone leaves `i18n.activate()` broken (5 examples failed that way) while the PyPI wheel (4.17.0, 36 `.mo` files) works. The measurement uses the PyPI install — what a reader actually gets.

Counting note: these numbers are precision on the examples found, NOT recall. Examples the extractor misses (`>>>` lines inside prose, console sessions) are not measured, and a clean check does not mean the README has no broken examples. It means nothing the checker found is broken.

## 1. Extract: find the runnable examples

```bash
python3 "$S/readme-run.py" check README.md
```

```text
README.md: 3/6 examples pass in order (2/6 standalone) in 1/5 blocks (1 plain python blocks listed, not run)
  block 1 (line 7): FAIL [in order 0/1, standalone 0/1] -- missing import/setup: 'json' is not imported yet at this point -- the README first imports it in a later section
```

The checker pulls every fenced `python` / `py` / `pycon` / `doctest` block that contains `>>>` lines out of a Markdown file — a bare fence counts too — and for `.rst`, every indented doctest run — and runs each one with Python's doctest module. Plain `python` blocks (no `>>>`) are listed, not run: most of them are fragments — a class definition, half a function, a config snippet — and executing fragments proves nothing. In the measurement, rich has 14 plain blocks, attrs 1, xmltodict 1. Shell blocks are never run: they have side effects by design.

## 2. Run in order: the reader who types from the top

The first run uses one shared namespace, top to bottom, merging each block's definitions into the next — the way a reader typing from the top would. This is the run that catches the missing import: xmltodict blocks 1–5 fail here because `json` and `unparse` are never imported before they are used, and the one `import xmltodict` does not appear until block 6.

## 3. Run standalone: the reader who jumps to one section

The second run gives every block a fresh namespace — the way a reader who jumps straight to one section would. A block that passes in order but fails standalone is reported as a failure with `(passes in order, fails standalone)` and the exit code is 1, because the reader who lands mid-page fails. That is the run that catches the 19: xmltodict blocks 7–9 and humanize blocks 5, 6, 11 all ride on imports and variables from earlier blocks. `examples/before-after.md` shows the same shape shrunk to six stdlib examples — moving the import to the top fixes the in-order run (6/6) and still fails the check (3/6 standalone), because the later blocks still ride on block 1's import.

## 4. Classify: name the failure, from the first one only

A block usually fails once and then fails again downstream of the same cause, and the later failures describe the cascade, not the cause — so the checker classifies the first failure in the block only:

| Failure | What the checker prints | What it means |
| --- | --- | --- |
| Missing import, never shown | `missing import/setup` — `'json' is never imported or defined in the README` | the README never shows the import. xmltodict blocks 1, 5 (`json`, `unparse`) |
| Not imported yet | `missing import/setup` — `'json' is not imported yet at this point` | the README first imports it in a later section. xmltodict: the one `import xmltodict` sits in block 6 of 9 |
| Needs earlier context | `needs earlier context` — `'console' is defined in an earlier block` | the name is defined earlier, but in a plain block the checker lists but does not run, or in a doctest block the standalone run cannot see. rich block 3 (`console = Console()` in a plain block); xmltodict block 3 (`xml`, defined in doctest block 2, invisible to the standalone run) |
| Stale output | `stale output` — `the code ran but the shown output no longer matches` | the code runs; the README's expected output is out of date or was never right. xmltodict block 6 (attribute order); block 2 (the namespace comparison is genuinely wrong) |
| Placeholder path or file | `raises FileNotFoundError` | the example points at a path or file the reader does not have. humanize block 12 (`path/to/my/own/translation/`); xmltodict block 4 (`discogs_artists.xml.gz`, not in the repo) |
| Docstring fragment | `missing import/setup` — `'tqdm' is never imported` | the `>>>` lines are fragments of an API docstring reproduced in the README, not runnable examples. tqdm: 4 lines in 2 blocks, `filesize`, `stream`, `file_obj` never defined. The checker cannot tell a fragment from a missing import — the label is the same, the human has to recognize it |
| Network | `SKIPPED -- not run: network call` | the block touches the network, so it is skipped, not run, and not counted as a failure. httpx (1 block) and requests (1 block): every example calls the network, counted as 0 runnable examples |

Two more labels the classifier can print: `setup: library not installed` (a `ModuleNotFoundError` — the README imports something that is not installed here, so install it or pass `--pythonpath`) and `truncated output` (the shown output is cut short with `...` — deliberate, but unverifiable as written). `--setup "import json, xmltodict"` runs code before every block, in order and standalone: it is the escape hatch for a README that assumes shared imports, and it takes xmltodict from 11/25 to 21/25 standalone. `--json report.json` writes the machine-readable report.

## 5. Fix and re-run: the skill never edits the README

The checker has no fix flag and there will not be one. The human edits the README — move the import up, fix the shown output, mark the fragment as prose, add the setup the example assumes — and re-runs until the check is clean. Two fixes from the measurement:

- **An import the README shows once, late, is a missing import for every block above it.** Move it to the top, or repeat it in each block that uses it. The before/after example shows why the second one matters: moving the import to the top fixes the in-order run and still fails standalone. Each section has to stand alone, because readers land mid-page.
- **A fragment is not an example.** tqdm's `>>>` lines are docstring fragments, not runnable code. Either make them runnable or take the `>>>` prompts out, so the extractor stops treating them as a contract.

## The three leniencies

A strict doctest run fails an example that prints output the README does not show, and fails a whitespace difference. Both would be false alarms on a README, so the checker passes them with a note — stated in the output, not silent:

1. **Whitespace-only.** A second run with `NORMALIZE_WHITESPACE` asks whether the mismatch is tabs versus spaces. If it is, the block passes with the note `whitespace-only difference: output matches once tabs and spaces are treated the same`. Exercised by xmltodict blocks 5 and 7: `unparse(pretty=True)` emits tabs, the README shows spaces. Content identical.
2. **Unshown output.** An example that prints output the README does not show passes with the note `1 example(s) print output the README does not show`. The example runs; the output is just not printed. Exercised by rich block 2: `inspect(my_list, methods=True)` prints a panel the README does not show. The reasoning: an example that shows no output is not claiming anything about the output — the reader is not misled, they are just not shown the result.
3. **Expected exception.** An example that raises exactly the exception the README shows — stack abbreviated with `<...>` — passes with the note `1 example(s) raise the exception the README shows (stack abbreviated with <...>)`. Exercised by humanize block 12, first example: it raises exactly the FileNotFoundError the README shows. The notation is the only gap.

A pass with a note is still a pass, and the note is in the output so the leniency is visible. Anything else stays a fail.

## Safety rules

- **Temp dir.** Examples run in a throwaway directory, never in the repo checkout, so a stray write lands nowhere that matters.
- **Child process.** Each check spawns the worker as a child process (`-s`, no user site), one file at a time, with the library on `sys.path` only through `--pythonpath`.
- **Timeout.** 20 seconds per block by default (`--timeout`), and the worker is killed if the run overruns — a block that hangs reports TIMEOUT, not a hang.
- **Denylist.** Before a block runs it is scanned for network calls, destructive filesystem calls, subprocesses, `eval`/`exec`, and interactive input. A block that trips the scan is SKIPPED with the reason, not run. The denylist is a pattern scan, not a sandbox: it catches the calls a README example would normally make, and it is not a guarantee against a deliberately hostile block.
- **Shell blocks are never run.** They have side effects by design.
- **Never auto-fix without a human.** The script names the failures; a human edits the README and re-runs. A tool that edits docs on a test result is how a correct example gets "fixed" into a wrong one.

## CI

Gate on the exit code — 1 when any block fails, errors, or times out, 0 otherwise:

```yaml
- name: Check README examples
  run: python3 scripts/readme-run.py check README.md
```

Install the package first, so the imports resolve the way a reader's install does, and pass `--setup` for the shared imports the README assumes. Run it on every change to the README or the code its examples import — an example goes stale when either side moves.

## What this does not do

- **It does not measure recall.** A clean check means nothing the checker found is broken. It says nothing about examples the extractor misses — `>>>` lines inside prose, console sessions — or about plain blocks it lists but does not run. Say which one you measured.
- **It does not run `.rst` plain blocks.** For `.rst` files the extractor finds indented doctest runs only; there is no plain-block listing, so a definition hiding in a literal block is invisible to the classifier's "earlier context" check.
- **It does not resolve relative file paths.** Examples run in an empty throwaway directory, so an example that reads a file by relative path fails even when the file exists in the repo. Pass the file's location another way, or treat the failure as the placeholder it is.
- **It does not know a fragment from a missing import.** Both print `missing import/setup`. tqdm's fragments and xmltodict's missing imports wear the same label; the human tells them apart.
- **It never edits the README.** There is no `--fix` flag and there will not be one. The script names failures; a human fixes them.

## Tests

```bash
python3 tests/run_skill_tests.py
```

Offline tests on fixtures: a good README (all pass, in order and standalone), a broken README with one example of each failure mode (missing import, stale output, needs-earlier-context, network block skipped), the three leniencies (whitespace-only, unshown output, expected exception), an `.rst` fixture, the `--setup` flag, and the extract/classify/deny helpers.

The full story — the 132 examples, the 12 failures, and the 19 that only work in order — is in the blog post ["README examples, one section at a time"](https://sanoj.dev/blog/readme-examples-one-section/).
