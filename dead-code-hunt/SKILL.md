---
name: dead-code-hunt
description: Triage dead-code detector output instead of trusting it. Use when knip or vulture flags code and you want to know which of it is actually dead, when a cleanup PR keeps growing because the detector cried wolf, or before deleting anything a detector named. Runs the detectors, then classifies every finding by grepping for real references -- same-file use, framework registration, Pydantic model fields, file-path loads, uses outside the scanned tree -- and prints a triage table with an exit code your CI can gate on, plus a baseline diff so a second pass can reveal code the first pass could not see.
---

# Dead-code-hunt: the detector flagged 144 things; 9 were dead

Saturday, November 29. I ran knip on my portfolio and vulture on two Python services, expecting a cleanup list. What I got was 144 findings out of the box and a strong suspicion most of them were lies. So I checked every one by hand: 9 were actually dead. The other 135 were code the detectors could not see being used — route handlers the framework calls, model fields the API serializes, exports used inside their own file, a dependency loaded by file path instead of an import. Deleting on the detector's word would have deleted a route handler.

A dead-code detector is a name-matcher, not a call-graph. Vulture looks for a name and reports it unused when nothing in the scanned tree mentions it — but a FastAPI route handler is never called by name, it is registered by a decorator. A Pydantic model field is never read by attribute in the service — it is set as a dict key, or serialized by the framework when the route returns the model. Knip flags an export as unused when nothing imports it — but the function can be called inside its own file, where no import is needed. The detector is not wrong about the names; it is wrong about what "used" means. The fix is not a better detector. It is a triage step that checks each finding against the five ways code gets used without being named. The full story is in the blog post ["Your dead-code detector cries wolf — I measured how often on three repos"](https://sanoj.dev/blog/dead-code-detectors-cry-wolf/) (November 29, 2026).

```bash
S="${CLAUDE_SKILL_DIR}/scripts"
python3 "$S/dead-code-hunt.py" audit . --tool knip --knip-config knip.json
python3 "$S/dead-code-hunt.py" audit . --tool vulture --vulture-paths app --min-confidence 60 --json report.json
python3 "$S/dead-code-hunt.py" audit . --tool vulture --vulture-paths app --min-confidence 60 --json report2.json --baseline report.json
```

Tools: Python 3.10+. Standard library only, no packages, no network, no model calls. knip (`npx knip`) and/or vulture installed separately — the script only shells out to them. Exit code 1 when anything is DEAD, 0 otherwise.

## The measurement behind it

Three repos, two detectors, one Saturday. The raw runs — no config, default settings — and then the configured runs and the re-runs after deletion:

| Run | Flagged | Actually dead | Precision |
| --- | --- | --- | --- |
| knip, raw, sine-portfolio | 81 | 0 | 0/81 |
| knip, configured, sine-portfolio | 25 | 1 | 1/25 |
| vulture, retriever-doc-answer | 27 | 2 | 2/27 |
| vulture, jokeGPT, first pass | 36 | 7 | 7/36 |
| vulture, jokeGPT, second pass | 30 | 1 | 1/30 |
| **Raw, out of the box** | **144** | **9** | **9/144** |
| **Total, all runs** | — | **11** | — |

Out of the box: 144 flagged, 9 dead — 135 false positives, 94%. Configuring knip found 1 more dead export (BACKGROUND, which the raw run had missed — it flagged the file, not the export), and re-running vulture after the first deletions found 1 more (train_split, name-shadowed). Eleven dead in total, 26 lines of code: retriever 2 lines, jokeGPT 23, sine-portfolio 1. The deletion was verified in scratch copies, not in the live repos: retriever 66/66 tests pass, jokeGPT 26/26, sine-portfolio's three checks green (`check:blog`, `build:dist`, `check:a11y` with 0 violations).

The 135 false positives break down by mechanism — the ways code gets used without being named, plus the one way a detector misreads the repo itself:

| Mechanism | Count | Example |
| --- | --- | --- |
| Unconfigured entries (knip raw: 63 "unused files") | 63 | every app main, service and view — knip did not know the entry points |
| Same-file use (over-exported, not dead) | 11 | `findChrome`, called by `launchChrome` at `chrome.js:170` |
| Severed import graph (missing path alias) | 6 | `clamp`, `ease`, `shape`, `buildCurve`, `PageCanvas` ×2 — imported through `/core/*`, invisible without the alias map |
| FastAPI route handler (decorator-registered) | 11 | `get_corpus_stats`, 4 in retriever + 7 in jokeGPT |
| Pydantic model field (dict key / kwarg / serialized) | 36 | `recall_at_1`, a field of `EvaluationResult`, serialized as a `response_model` |
| `model_config` (Pydantic-reserved) | 3 | flagged twice in retriever, once in jokeGPT |
| Used outside the scanned tree | 4 | `save_runs`, called from `scripts/run_experiments.py` |
| Dependency loaded by file path | 1 | `axe-core`, read from `node_modules` by `scripts/check-a11y.js:9` |

63 + 11 + 6 + 11 + 36 + 3 + 4 + 1 = 135. The model-field count includes the four attribute findings (`elapsed_seconds` ×3 and `error` ×1 at `training_service.py:292–310`) — the same two fields of `TrainJobStatus`, set on the job object. Two of those mechanisms deserve a closer look, because a bare grep gets both wrong. First, `sample` in jokeGPT: vulture flags `CorpusRepository.sample` as unused, and a grep for `sample` finds hits — a loop variable in `scripts/run_v2.py:506` (`for verdict, sample in zip(...)`) and prose in `scripts/clean_corpus.py`. Neither is a caller. The classifier parses the Python and tracks scope, so a name that resolves to a local binding is not counted as a reference to the module-level method. Second, `train_split`: vulture never flags the setting in the first pass at all, because `train_val_split`'s parameter is also named `train_split` and vulture is name-based — the shared name shields the setting. Deleting the method unshields it, and the second pass flags it. A single-pass audit cannot find name-shadowed dead code; that is why step 4 re-runs.

Counting note: these numbers are precision on flagged items, NOT recall. Unflagged dead code — imported but never called at runtime, dead branches — is not measured here, and a clean audit does not mean the repo has no dead code. It means nothing the detectors flagged is dead.

## 1. Detect: run the detectors

```bash
cd <your-repo>
python3 "$S/dead-code-hunt.py" audit . --tool vulture --vulture-paths app --min-confidence 60
```

```text
# dead-code-hunt: /home/hatch/workspace/jokeGPT
detectors: vulture; findings: 36

finding                                              verdict      evidence
--------------------------------------------------------------------------------------------------------------
app/api/v1/corpus.py:12 get_corpus_stats (funct...   ALIVE        FastAPI route handler: registered by its @router/@app decorator, never called by name
app/core/config.py:23 visuals_dir (variable)         DEAD         no references anywhere; a Settings field is only alive if code reads settings.visuals_dir -- none does
app/repositories/corpus_repository.py:56 sample...   DEAD         no code reference anywhere; only a prose/string mention at app/api/v1/generate.py:1 (a mention is not a use)
app/services/tokenizer_service.py:45 from_file ...   DEAD         no code reference anywhere; only a prose/string mention at app/services/tokenizer_service.py:4 (a mention is not a use)
app/services/training_service.py:30 TERMINAL_PU...   DEAD         no references anywhere in the repo

Summary: 36 findings, 7 DEAD, 29 ALIVE, 0 NEEDS-HUMAN.
This measures precision on flagged items, not recall: unflagged dead code is not measured here.
```

(Trimmed to the rows that teach something — the full run lists all 36.)

The audit runs knip (`npx knip`, `--knip-config` passed through) and/or vulture (`vulture <paths> --min-confidence N`) when the tool is present, parses the output, and classifies every finding. `--vulture-paths` is the tree the detector scans — for a FastAPI service that is `app`, so `scripts/` and `tests/` count as outside the scanned tree. `--json report.json` writes the machine-readable report the baseline diff reads. If a detector is missing the audit says so and runs the other one; if neither is available it errors out instead of reporting a clean bill of health. Pass `--knip-output` / `--vulture-output` with saved detector output to re-triage offline without re-running the tools.

## 2. Configure: teach the detector your repo first

Run knip raw on a real repo and most of what it flags is the configuration, not the code. On sine-portfolio the raw run flagged 63 "unused files" — every app main, every service, every view — because knip did not know the entry points. The fix is a `knip.json` before you trust a single verdict:

```json
{
  "entry": ["apps/*/app/main.js", "scripts/*.js", "server/dev-server.js", "src/widgets/loader/main.js"],
  "paths": {"/core/*": ["./src/core/*"], "/widgets/*": ["./src/widgets/*"]},
  "project": ["apps/**/app/**/*.js", "scripts/**/*.js", "src/**/*.js", "server/**/*.js"]
}
```

Entries are the files nothing imports but something loads — app mains (loaded by `<script type="module" src="app/main.js">` in the HTML), scripts (run by npm or by hand), the dev server. `paths` is the alias map: without it, knip cannot resolve `/core/*` imports and reports 16 unresolved imports plus 6 exports as unused that are in fact imported through the alias (`clamp`, `ease`, `shape`, `buildCurve`, `PageCanvas` twice — the severed-graph false positives that went away between run 1 and run 2). Configured, the run is 0 unused files, 24 unused exports, 0 unresolved imports, 1 unused devDependency. The one real kill, `BACKGROUND`, only appears in the configured run — the raw run had flagged its file, not the export.

For vulture, the configuration is whitelists and `--min-confidence 60`, plus `--ignore-decorators` for the decorators your framework registers (vulture has no built-in FastAPI awareness). But whitelists are a record of judgment, not a substitute for it: every entry should name the mechanism that keeps the code alive, or the next person deletes the whitelist entry and the code with it.

## 3. Triage: the five ALIVE mechanisms

The script classifies every finding with these rules, in this order. A finding is DEAD only when no rule fires:

1. **Same-file use → ALIVE.** The name is used in its own file, so the export is over-exported, not dead. `findChrome` is called by `launchChrome` at `chrome.js:170`; `decodeGif` by `gifFirstFrame` at `gif.js:203`; `parseFrontMatter` and `parseBlocks` by `parseMarkdown` at `markdown.js:417/425`. Knip flags the export, not the code — 23 of the 24 configured exports were this. The fix, if you want it, is to drop the `export`, not to delete the function.
2. **FastAPI-route-decorated function → ALIVE.** The handler is registered by its `@router.get(...)` / `@app.post(...)` decorator and never called by name. Vulture reports the decorator's line, not the `def` line, so the check looks at the decorator. All 11 route handlers in the experiment were this.
3. **Pydantic `model_config` or model field → ALIVE.** `model_config` is framework-reserved: the framework reads it, code never does. A model field is alive when it is referenced as a dict key (`out["median_gold_rank"]`), a kwarg (`files=sorted(posts)`), or in scripts or tests — or when its model is serialized as a route's `response_model`, which is the case that needs the most care: `recall_at_1` is never named anywhere in code, because the service builds the dict with the alias key `recall@1` and the route returns `EvaluationResult(**result)`. Deleting the field would change the API shape without breaking a single test that does not check the shape. A model field with no references at all is DEAD, but the verdict carries the warning: confirm the serialized shape allows removing it first. A Settings field is simpler — it is only alive if code reads `settings.<name>`, which is why `default_chunk_size`, `min_chunk_words`, `visuals_dir`, `grad_clip` and `train_split` are dead.
4. **Dependency loaded by file path → ALIVE.** `axe-core` is never imported; `scripts/check-a11y.js:9` reads it with `path.join(node_modules, 'axe-core', 'axe.min.js')`. Knip sees no import and flags it. The classifier greps for the package name as a string and prefers a path load over a prose mention — the README mentions axe-core too, and that mention is not evidence.
5. **Name used anywhere outside the scanned tree → ALIVE.** `save_runs`, `quality_signals` and `generate_batch` are called from `scripts/run_experiments.py` and `run_v2.py`; `pad_id` is read in `tests/test_word_tokenizer.py:33`. Vulture scanned `app/` only, so all four looked dead from inside the tree.

Two things are explicitly NOT references. A docstring mention is not a use: the module docstring at `tokenizer_service.py:4` still lists `from_file` among the API, and deleting the methods leaves that line stale — a grep hit that must not be counted. And a same-name local binding is not a use: the loop variable `sample` in `run_v2.py:506`, and the local `const BACKGROUND = '#131313'` in `scripts/make-favicon.js`, are different variables that happen to share a name. The classifier parses Python with scope tracking and checks JS files for local declarations, so both are excluded. A name that appears only via `getattr` or another dynamic string is NEEDS-HUMAN: the script cannot tell whether the dynamic lookup is live, so it says so instead of guessing.

## 4. Verify: delete in a scratch copy, run the tests, re-run

The skill never auto-deletes, and neither should you. The procedure that verified all 11:

```bash
# 1. Copy the repo to a scratch location (not the live checkout).
cp -r <repo> /tmp/<repo>-scratch
# 2. Delete the DEAD items there.
# 3. Run the test suite in the scratch copy.
cd /tmp/<repo>-scratch && pytest tests/ -q
# 4. Re-run the audit against the baseline from the first run.
python3 "$S/dead-code-hunt.py" audit . --tool vulture --vulture-paths app \
  --min-confidence 60 --json report2.json --baseline report.json
```

```text
NEWLY REVEALED since the baseline (delete-then-re-run surfaces name-shadowed code):
  NEW app/core/config.py:35 train_split (variable) -> DEAD

GONE since the baseline (7): app/core/config.py:23 visuals_dir, app/core/config.py:36 grad_clip,
  app/repositories/corpus_repository.py:49 train_val_split, app/repositories/corpus_repository.py:56 sample,
  app/services/tokenizer_service.py:45 from_file, app/services/tokenizer_service.py:121 from_file,
  app/services/training_service.py:30 TERMINAL_PUNCT

Summary: 30 findings, 1 DEAD, 29 ALIVE, 0 NEEDS-HUMAN.
```

The re-run is not optional. Deleting `train_val_split` unshielded `train_split`, which the first pass could not see at all — vulture went 36 → 30, not 36 → 29, because one new finding appeared as seven disappeared. Any audit that runs once and deletes is a single-pass audit, and a single-pass audit misses exactly the code that shares a name with the code it just deleted. Run until a pass finds no new DEAD: in the experiment that took two passes for jokeGPT and one for the other two repos. The test suite is the second check, not the first: the audit says a thing is unreferenced, the suite says nothing else depended on it. Both have to pass before the deletion is real.

## 5. Delete for real, and report what you found

Delete on a branch, not on `main`, and put the audit's summary in the PR: how many flagged, how many dead, what the second pass found, and the test run that followed. The numbers are the point of the exercise — a cleanup PR that says "deleted 26 lines" without saying "of 144 flagged" hides the fact that the detector was wrong 94% of the time, and the next person will run the detector, trust it, and delete a route handler. The report for this experiment fits in one line per repo: sine-portfolio 25 flagged, 1 dead (`BACKGROUND`); retriever 27 flagged, 2 dead (`default_chunk_size`, `min_chunk_words`); jokeGPT 36 flagged, 7 dead first pass, 1 more on the second (`train_split`).

## What this does not do

- **It does not measure recall.** A clean audit means nothing the detectors flagged is dead. It says nothing about dead code the detectors never flagged — imported but never called at runtime, dead branches, a handler registered for a route nobody hits. Say which one you measured.
- **It does not understand dynamic dispatch.** A name reached only through `getattr`, a string-built attribute, or a plugin registry is NEEDS-HUMAN by design. If your codebase leans on dynamic dispatch, expect a long NEEDS-HUMAN list and budget the human time.
- **It does not know your framework.** The route and Pydantic rules cover FastAPI + Pydantic because that is what the experiment measured. A Flask blueprint, a Django view, a Click command, a Celery task — same shape, different decorator — needs the same treatment added, not assumed.
- **It never deletes anything.** There is no `--delete` flag and there will not be one. The script names candidates; a human deletes them in a scratch copy, watches the tests, and re-runs. A tool that deletes on a name match is how a route handler gets deleted.
- **A DEAD verdict is a candidate, not a proof.** The classifier is name-based with scope tracking, not a call graph. If the deletion breaks a test in the scratch copy, the verdict was wrong and the test was right.

## Tests

```bash
python3 tests/run_skill_tests.py
```

Offline tests on fixtures: a tiny Python package and a tiny JS project with known dead and alive items — a route-like decorated function, a model field, a same-file-used export, a genuinely dead function and setting, a shadowed name, a docstring-only mention — asserting the classifier's verdicts match, plus the `--baseline` diff on a finding hidden in run 1 and revealed in run 2.
