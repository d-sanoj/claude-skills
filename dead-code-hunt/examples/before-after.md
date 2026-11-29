# Before / after: the jokeGPT cleanup

## The wrong way: trust the detector

```bash
cd jokeGPT
vulture app --min-confidence 60
```

```text
app/api/v1/corpus.py:12: unused function 'get_corpus_stats' (60% confidence)
app/api/v1/experiments.py:12: unused function 'list_experiments' (60% confidence)
...
app/services/training_service.py:30: unused variable 'TERMINAL_PUNCT' (60% confidence)
...
36 findings
```

Thirty-six findings, and the tool's word for all of them is "unused". Delete on that word and you delete 7 FastAPI route handlers — every endpoint in the service — plus 13 model fields your API serializes, a function your scripts call, and a property your tests read. The service would not start, or would start with no routes. The detector is not lying about the names; it is wrong about what "used" means.

## The right way: audit, delete in scratch, re-run

```bash
python3 scripts/dead-code-hunt.py audit . --tool vulture --vulture-paths app --min-confidence 60 --json report.json
```

```text
Summary: 36 findings, 7 DEAD, 29 ALIVE, 0 NEEDS-HUMAN.
```

The 7 DEAD — `TERMINAL_PUNCT`, `train_val_split`, `sample`, `from_file` ×2, `visuals_dir`, `grad_clip` — were deleted in a scratch copy (`/tmp/jokeGPT-scratch2`, not the live checkout). The test suite ran there first: 23 passed, 3 skipped (the skips need trained checkpoint files, which were not copied to the scratch), 0 failed — the same 26 tests, 0 failures, as the pristine repo.

Then the audit ran again, against the first report as its baseline:

```bash
python3 scripts/dead-code-hunt.py audit /tmp/jokeGPT-scratch2 --tool vulture --vulture-paths app \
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

`train_split` was invisible to the first pass: `train_val_split`'s parameter was also named `train_split`, and vulture is name-based, so the shared name shielded the setting. Deleting the method unshielded it. Vulture went 36 → 30, not 36 → 29 — one new finding appeared as seven disappeared. A single-pass audit misses exactly the code that shares a name with the code it just deleted.

## The result

| | Before | After |
| --- | --- | --- |
| vulture findings | 36 | 29 (after deleting the 8th dead item, `train_split`) |
| Genuinely dead | 8 | 0 |
| Lines removed | — | 23 |
| Tests | 26, 0 failures | 26, 0 failures |

Eight dead items, 23 lines, no test broken. The other 28 flagged items stay — they were never dead, and the audit says why for each one: route handlers, model fields, scripts and tests outside the scanned tree. The same procedure on the other two repos: sine-portfolio 25 flagged, 1 dead (`BACKGROUND`); retriever-doc-answer 27 flagged, 2 dead (`default_chunk_size`, `min_chunk_words`).
