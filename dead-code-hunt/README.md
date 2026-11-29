# Dead-code-hunt

Triage dead-code detector output instead of trusting it.

Saturday, November 29: I ran knip on my portfolio and vulture on two Python services, expecting a cleanup list. What I got was 144 findings out of the box and a strong suspicion most of them were lies. I checked every one by hand: 9 were actually dead. The other 135 were code the detectors could not see being used — route handlers the framework calls, model fields the API serializes, exports used inside their own file, a dependency loaded by file path instead of an import. Deleting on the detector's word would have deleted a route handler.

Configuring knip found 1 more dead export (BACKGROUND, which the raw run had missed — it flagged the file, not the export), and re-running vulture after the first deletions found 1 more (train_split, name-shadowed). Eleven dead in total, 26 lines of code. The full story is in the [November 29, 2026 post on sanoj.dev](https://sanoj.dev/blog/dead-code-detectors-cry-wolf/).

Original work, built from the author's own measurement on three repos (sine-portfolio, retriever-doc-answer, jokeGPT) with knip 5.88.1 and vulture 2.16.

## Install

Copy this folder into `~/.claude/skills/` (every project) or `<project>/.claude/skills/` (one project):

```bash
cp -r dead-code-hunt ~/.claude/skills/
```

Requires Python 3.10+. Standard library only — no packages, no network, no model calls. knip (`npx knip`) and/or vulture installed separately; the script only shells out to them.

## Quick start

1. Detect — run the detectors and triage every finding:

```bash
cd <your-repo>
python3 scripts/dead-code-hunt.py audit . --tool vulture --vulture-paths app --min-confidence 60 --json report.json
```

```text
# dead-code-hunt: /home/hatch/workspace/jokeGPT
detectors: vulture; findings: 36

app/api/v1/corpus.py:12 get_corpus_stats (funct...   ALIVE        FastAPI route handler: registered by its @router/@app decorator, never called by name
app/core/config.py:23 visuals_dir (variable)         DEAD         no references anywhere; a Settings field is only alive if code reads settings.visuals_dir -- none does
app/repositories/corpus_repository.py:56 sample...   DEAD         no code reference anywhere; only a prose/string mention at app/api/v1/generate.py:1 (a mention is not a use)
app/services/tokenizer_service.py:45 from_file ...   DEAD         no code reference anywhere; only a prose/string mention at app/services/tokenizer_service.py:4 (a mention is not a use)
app/services/training_service.py:30 TERMINAL_PU...   DEAD         no references anywhere in the repo

Summary: 36 findings, 7 DEAD, 29 ALIVE, 0 NEEDS-HUMAN.
```

(Trimmed — the full run lists all 36 findings with their evidence.)

Exit code 1 when anything is DEAD, 0 otherwise. For a JavaScript repo, run knip first with a config (see step 2 in `SKILL.md` — an unconfigured knip run flags every entry point as an unused file):

```bash
python3 scripts/dead-code-hunt.py audit . --tool knip --knip-config knip.json
```

2. Verify — delete the DEAD items in a scratch copy, run the test suite there, then re-run the audit against the first report:

```bash
cp -r <repo> /tmp/<repo>-scratch
# delete the DEAD items in the scratch copy, run the tests
python3 scripts/dead-code-hunt.py audit /tmp/<repo>-scratch --tool vulture --vulture-paths app \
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

The re-run is not optional: deleting `train_val_split` unshielded `train_split`, which the first pass could not see at all. Run until a pass finds no new DEAD.

3. Delete for real — on a branch, with the audit summary in the PR: how many flagged, how many dead, what the second pass found, and the test run that followed.

## The rules

The script classifies every finding with these rules, in order. A finding is DEAD only when no rule fires:

1. **Same-file use → ALIVE.** The name is used in its own file — over-exported, not dead. Drop the `export`, not the function.
2. **FastAPI-route-decorated function → ALIVE.** Registered by its decorator, never called by name.
3. **Pydantic `model_config` or model field → ALIVE.** `model_config` is framework-reserved. A model field is alive when referenced as a dict key, a kwarg, or in scripts/tests — or when its model is serialized as a route's `response_model`. A model field with no references is DEAD, but check the serialized shape before deleting; a Settings field is only alive if code reads `settings.<name>`.
4. **Dependency loaded by file path → ALIVE.** A package read from `node_modules` by path, never imported, is alive.
5. **Name used anywhere outside the scanned tree → ALIVE.** Called from `scripts/` or `tests/` while the detector scanned `app/` only.
6. **No references anywhere → DEAD** (candidate for deletion — in a scratch copy, with tests, then a re-run).
7. **Name appearing only via `getattr` / dynamic strings → NEEDS-HUMAN.** The script cannot tell whether the dynamic lookup is live, so it says so instead of guessing.

Two things are explicitly not references: a docstring mention (the module docstring still lists `from_file` among the API) and a same-name local binding (the loop variable `sample`, the local `const BACKGROUND` in another file). The classifier parses Python with scope tracking and checks JS files for local declarations, so both are excluded.

## What it measures

Precision on flagged items, not recall. Out of the box the detectors flagged 144 things and 9 were dead (135 false positives, 94%); 11 dead in total after configuring and re-running. A clean audit means nothing the detectors flagged is dead — it says nothing about dead code the detectors never flagged.

## What it cannot tell you

Whether unflagged code is dead (imported but never called at runtime, dead branches), whether a dynamically-dispatched name is live (NEEDS-HUMAN), or whether a DEAD verdict is safe to act on without the scratch-copy test run. There is no `--delete` flag and there will not be one: the script names candidates, a human deletes them.

## Tests

```bash
python3 tests/run_skill_tests.py
```

Offline tests on fixtures: a tiny Python package and a tiny JS project with known dead and alive items — a route-like decorated function, a model field, a same-file-used export, a genuinely dead function and setting, a shadowed name, a docstring-only mention — asserting the classifier's verdicts match, plus the `--baseline` diff on a finding hidden in run 1 and revealed in run 2.

See `SKILL.md` for the full procedure and the measurement, and `examples/before-after.md` for the jokeGPT cleanup read the wrong way and the right way.
