# Run-check

Before you promise a model run, check the hardware floor — weights size against free disk, GPU memory, and RAM — and refuse the runs that don't fit.

On December 8, 2026, I said I could run Amazon Ergo, because it was open weights and I had just run a downloadable model on the same machine. Ergo's smallest download is 626 GB. The machine has 140 GB of free disk and no GPU. The weights would not have fitted on the disk, let alone in any GPU memory. The full story is in the [December 10, 2026 post on sanoj.dev](https://sanoj.dev/blog/a-pre-flight-check-for-model-runs/).

Original work, built from that mistake and the dogfood run that followed: five models checked against this machine on December 10, 2026, with stdlib-only scripts. MIT license — see LICENSE.

## Install

Copy this folder into `~/.claude/skills/` (every project) or `<project>/.claude/skills/` (one project):

```bash
cp -r run-check ~/.claude/skills/
```

Requires Python 3.10+. Standard library only — no packages, no network, no model calls.

## Use

Check a model from the built-in table (sizes verified December 10, 2026 — see `models.json` for sources):

```bash
python3 scripts/run-check.py --model models.json --name ergo-mxfp4 \
    --machine examples/machine-this-vm.json
```

Or check any model from its parameters and precision, or its real download size:

```bash
python3 scripts/run-check.py --params-b 8.03 --precision bf16 \
    --free-disk-gb 140 --gpu-gb 0 --ram-gb 8.4
python3 scripts/run-check.py --weights-gb 2.6 --params-b 4 --precision q4 \
    --free-disk-gb 140 --gpu-gb 0 --ram-gb 8.4 --kv-gb 1.61
```

Gate a promise before it goes out (exit 0 only on RUNS — a caveat left out of the promise is the mistake this skill exists to prevent):

```bash
python3 scripts/run-check.py --model models.json --name ergo-mxfp4 \
    --machine examples/machine-this-vm.json --check
```

Measure the machine first, on the volume the weights will land on — `df --output=avail -B1 <dir>`, `free -m`, `nvidia-smi` — and pass decimal gigabytes. Get the weights size from the model card or the repo's file list, not a summary: Ergo's smallest checkpoint is 626 GB and its largest 2,220 GB, and checking the wrong row is a wrong verdict by a factor of three and a half. Quantized formats refuse a derived size — pass the real file size.

The verdicts: **RUNS** (all gates pass on GPU), **RUNS-WITH-CAVEATS** (CPU-only, or the weights fit the GPU and the overhead does not — promise it only with the caveat in the same sentence), **DOES-NOT-RUN** (a gate fails). The report lists every failing gate, not just the first: Ergo fails disk, GPU, and RAM at once, and Llama-3.1-8B fails on RAM, not disk — 16 GB of weights fits on a 140 GB disk and does not fit in 8.4 GB of RAM.

Run the tests:

```bash
python3 tests/run_skill_tests.py
```

18 tests, all self-contained (no network, no real machine reads — every case passes explicit machine numbers). They include the December 8 incident in miniature, the Llama RAM surprise, the Tulu case that actually ran, and the boundary cases for the GPU-marginal and exact-fit rules.
