# Readme-run

Run the runnable code examples in a README and report which ones fail — in file order and standalone.

Tuesday, December 1: I ran every `>>>` example in the READMEs of seven popular Python libraries — xmltodict, humanize, attrs, dateutil, more-itertools, rich, tqdm — 132 examples in total, each one twice: in file order with one shared namespace, the way a reader typing from the top would, and standalone with a fresh namespace per block, the way a reader who jumps straight to one section would. 120 passed in order (91%). 101 passed standalone (77%). The 19 that only work in order are not broken, but they are not self-contained: they silently depend on an import or a variable from an earlier block, and a reader who lands mid-page fails.

The worst case is xmltodict: 19/25 in order, 11/25 standalone. The README has exactly one `import xmltodict`, and it sits in block 6 of 9. With `--setup "import json, xmltodict; from xmltodict import parse, unparse"` it goes to 21/25 in both modes. The full story is in the [December 1, 2026 post on sanoj.dev](https://sanoj.dev/blog/readme-examples-one-section/).

Original work, built from the author's own measurement on seven Python libraries (xmltodict, humanize, attrs, dateutil, more-itertools, rich, tqdm) with a stdlib-only checker. MIT license.

## Install

Copy this folder into `~/.claude/skills/` (every project) or `<project>/.claude/skills/` (one project):

```bash
cp -r readme-run ~/.claude/skills/
```

Requires Python 3.10+. Standard library only — no packages, no network, no model calls.

## Quick start

1. Check — run every example twice, in order and standalone:

```bash
cd <your-repo>
python3 scripts/readme-run.py check README.md
```

```text
README.md: 3/6 examples pass in order (2/6 standalone) in 1/5 blocks (1 plain python blocks listed, not run)
  block 1 (line 7): FAIL [in order 0/1, standalone 0/1] -- missing import/setup: 'json' is not imported yet at this point -- the README first imports it in a later section
  block 2 (line 12): FAIL [in order 0/1, standalone 0/1] -- missing import/setup: 'json' is not imported yet at this point -- the README first imports it in a later section
  block 3 (line 17): FAIL [in order 0/1, standalone 0/1] -- stale output: the code ran but the shown output no longer matches
  block 4 (line 28): PASS [in order 2/2, standalone 2/2]
  block 5 (line 34): FAIL [in order 1/1, standalone 0/1] -- needs earlier context: 'json' is defined in an earlier block (passes in order, fails standalone)
```

Exit code 1 when any block fails, errors, or times out; 0 otherwise. A block that passes in order but fails standalone fails the check. Skipped blocks (network, shell-out, destructive) do not fail the run.

2. Fix — edit the README yourself: move the import up or repeat it in each block that uses it, fix the shown output, take the `>>>` prompts out of a docstring fragment. The checker has no fix flag and never edits the README. Moving the import to the top alone is not enough — the before/after example shows it fixing the in-order run (6/6) and still failing standalone (3/6), because the later blocks still ride on block 1's import. Each section has to stand alone.

3. Re-run until clean:

```bash
python3 scripts/readme-run.py check README.md
```

```text
README.md: 9/9 examples pass in order (9/9 standalone) in 5/5 blocks (1 plain python blocks listed, not run)
  block 1 (line 5): PASS [in order 2/2, standalone 2/2]
  block 2 (line 11): PASS [in order 2/2, standalone 2/2]
  block 3 (line 17): PASS [in order 1/1, standalone 1/1]
  block 4 (line 28): PASS [in order 2/2, standalone 2/2]
  block 5 (line 34): PASS [in order 2/2, standalone 2/2]
```

For a README that assumes shared imports, pass them with `--setup` instead of editing every block — it runs before every block, in order and standalone:

```bash
python3 scripts/readme-run.py check README.md --setup "import json, xmltodict; from xmltodict import parse, unparse"
```

For a `.rst` README, or a library that needs a source dir on the path:

```bash
python3 scripts/readme-run.py check README.rst --pythonpath src --json report.json
```

## The rules

The checker extracts every fenced `python` / `py` / `pycon` / `doctest` block containing `>>>` lines (for `.rst`, every indented doctest run), runs each with doctest twice — in order, then standalone — and classifies the first failure in each block:

1. **Missing import, never shown → FAIL.** The README never shows the import. xmltodict blocks 1, 5 (`json`, `unparse`).
2. **Not imported yet → FAIL.** The README first imports it in a later section. xmltodict: the one `import xmltodict` sits in block 6 of 9.
3. **Needs earlier context → FAIL.** The name is defined earlier, but in a plain block the checker lists but does not run, or in a doctest block the standalone run cannot see. rich block 3 (`console = Console()` in a plain block).
4. **Stale output → FAIL.** The code runs; the shown output no longer matches. xmltodict block 6 (attribute order) and block 2 (the namespace comparison is genuinely wrong).
5. **Placeholder path or file → FAIL.** The example points at a path or file the reader does not have (`raises FileNotFoundError`). humanize block 12 (`path/to/my/own/translation/`); xmltodict block 4 (`discogs_artists.xml.gz`, not in the repo).
6. **Docstring fragment → FAIL, as missing import.** The `>>>` lines are fragments of an API docstring, not runnable examples. tqdm: 4 lines in 2 blocks. The checker cannot tell a fragment from a missing import — the human has to recognize it.
7. **Network → SKIPPED, not run.** The block touches the network, so it is skipped and not counted as a failure. httpx and requests: every example calls the network.

Three leniencies, all stated in the output as a pass with a note: a whitespace-only mismatch (tabs vs spaces — xmltodict blocks 5, 7); an example that prints output the README does not show (rich block 2); an example that raises exactly the exception the README shows, stack abbreviated with `<...>` (humanize block 12).

## What it measures

Precision on the examples found, not recall. 132 examples across 7 READMEs: 120/132 (91%) pass in order, 101/132 (77%) pass standalone; 12 fail even in order, 19 only work in order. A clean check means nothing the checker found is broken — it says nothing about examples the extractor misses (`>>>` lines inside prose, console sessions) or plain blocks it lists but does not run.

## What it cannot tell you

Whether an example the extractor missed is broken, whether a fragment is a missing import (both print the same label), or whether a fix is safe without re-running. Examples run in an empty throwaway directory, so one that reads a file by relative path fails even when the file exists in the repo. There is no `--fix` flag and there will not be one: the script names failures, a human fixes them.

## Tests

```bash
python3 tests/run_skill_tests.py
```

Offline tests on fixtures: a good README (all pass, in order and standalone), a broken README with one example of each failure mode (missing import, stale output, needs-earlier-context, network block skipped), the three leniencies (whitespace-only, unshown output, expected exception), an `.rst` fixture, the `--setup` flag, and the extract/classify/deny helpers.

See `SKILL.md` for the full procedure and the measurement, and `examples/before-after.md` for the xmltodict shape — the import that sits too low — fixed the wrong way and the right way.
