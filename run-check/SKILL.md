---
name: run-check
description: Before you promise a model run, check the hardware floor — weights size against free disk, GPU memory, and RAM — and refuse the runs that don't fit. Use when someone says "I can run that model", before writing a post, plan, or PR that promises a local run; when a new open-weights model lands and the question is whether it runs on your machine; or on a schedule over the models you keep meaning to try. Measures the machine, reads the model's real download size, and reports RUNS, RUNS-WITH-CAVEATS, or DOES-NOT-RUN, with the need-vs-have table.
---

# Run-check: "open weights" is not "runnable here"

On December 8, 2026, I said I could run Amazon Ergo. It had just been released as open weights, and days earlier I had run a downloadable model on this machine — a 4-billion-parameter agent, CPU-only, no GPU — and written about what it actually did. Ergo was also downloadable. The inference felt safe.

It was wrong in every direction the check would have caught. Ergo's smallest download is 626 GB. This machine has 140 GB of free disk and no GPU at all. The weights would not have fitted on the disk, let alone in any GPU memory, and the machine has 8.4 GB of RAM against a model that needs roughly 690 GB of it to load on CPU. The mistake was not a bad guess about one number. It was promising a run without measuring anything: no weights size, no free disk, no GPU, no RAM. The label "open weights" had done all the reasoning.

The rule this skill enforces is simple: a run is promised only after three numbers line up — the weights fit on the disk, the weights fit in GPU memory (or in RAM, for a CPU-only run), and the machine actually has that hardware. The script does the arithmetic; a human reads the verdict before the promise goes out.

```bash
python3 scripts/run-check.py --model models.json --name ergo-mxfp4 \
    --machine examples/machine-this-vm.json
python3 scripts/run-check.py --params-b 8.03 --precision bf16 \
    --free-disk-gb 140 --gpu-gb 0 --ram-gb 8.4
python3 scripts/run-check.py --weights-gb 2.6 --params-b 4 --precision q4 \
    --free-disk-gb 140 --gpu-gb 0 --ram-gb 8.4 --kv-gb 1.61
```

Tools: Python 3.10+. Standard library only, no packages, no network, no model calls. `--check` exits 0 only on RUNS, 1 on RUNS-WITH-CAVEATS or DOES-NOT-RUN, 2 on input errors.

## The measurement behind it

The dogfood run, December 10, 2026, on the shared virtual machine the blog's runs use — 140.1 GB free on `/home/hatch`, 8.4 GB of RAM, 4 CPU threads, no GPU. Five cases, full report in `examples/dogfood-this-machine.json`:

| Model | Weights | Disk | GPU | RAM | Verdict |
| --- | --- | --- | --- | --- | --- |
| Ergo MXFP4 | 626 GB | FAIL (688.6 needed) | FAIL (none) | FAIL (688.6 needed) | DOES-NOT-RUN |
| Ergo MXFP8 | 1,170 GB | FAIL (1,287.0 needed) | FAIL (none) | FAIL (1,287.0 needed) | DOES-NOT-RUN |
| Ergo BF16 | 2,220 GB | FAIL (2,442.0 needed) | FAIL (none) | FAIL (2,442.0 needed) | DOES-NOT-RUN |
| Llama-3.1-8B BF16 | 16.06 GB | PASS (17.7 needed) | FAIL (none) | FAIL (17.7 needed) | DOES-NOT-RUN |
| DR-Tulu2-4B Q4_K_M | 2.6 GB | PASS (2.9 needed) | FAIL (none) | PASS (4.5 needed, incl. 1.61 GB KV) | RUNS-WITH-CAVEATS |

Three things in that table are worth more than the verdicts. First, Ergo fails three gates at once — disk, GPU, and RAM — and the script lists every failing check — disk, GPU, RAM, and CPU size — because a verdict that hides a failing gate invites the next wrong promise ("the disk is the only problem"). Second, Llama-3.1-8B fails on RAM, not disk: 16 GB of weights fits on a 140 GB disk and does not fit in 8.4 GB of RAM, and with no GPU there is nowhere else for it to live. Disk is the gate everyone checks; RAM is the one that kills the model that "fits". Third, the one case that passes is the one that already ran: DR-Tulu2-4B, a 2.6 GB quantized file, ran CPU-only on this machine in December, 4 of 5 tasks in about 71 minutes at roughly 4 tokens a second. RUNS-WITH-CAVEATS is not a consolation prize — it is the honest form of "it runs, slowly, on CPU", and the caveat belongs in the same sentence as the promise.

The weights sizes are real numbers, not estimates. Ergo's three sizes are the model card's own download-size table, read December 10, 2026. Llama-3.1-8B's 16.06 GB is the four BF16 shards in the Hugging Face file list, summed the same day: 16,060,556,376 bytes, which is exactly 8.03 billion parameters at 2 bytes each. The Tulu file is 2.6 GB from the run that used it. The full sources are in `models.json`.

## What it checks — and what it does not

Three gates, each with its own need-vs-have row:

- **Disk.** Need is the download plus 10% headroom, for temp files, the index, and the cache. Safetensors need no unpack step; the margin is for the rest of the machine not choking while the download lands. Measure the filesystem the weights will actually land on. On this VM, `df -BG /` reads 8G — but `/` is a small overlay mount, and `-BG` counts GiB. The home volume has 140.1 GB free. The wrong mount is a wrong verdict.
- **GPU.** Need is the weights times 1.15, plus the KV cache for the planned context. The 15% is framework, CUDA context, and fragmentation. A GPU that holds the weights but not the weights plus overhead is a CAVEAT, not a pass: it runs with offloading, or it runs quantized, and the promise should say which.
- **RAM.** On a GPU machine, need is an 8 GB floor for the serving stack — a thin host qualifies the run, it does not block it. On a CPU-only machine, need is the weights times 1.10 plus the KV cache, because the weights have to live in RAM. The KV cache is not optional arithmetic: Tulu's 12,288-token context cost 1.61 GB of KV on top of 2.6 GB of weights, and a run that forgets it will load and then die at the first long turn.

Verdicts:

- **RUNS.** All gates pass on GPU. `--check` exits 0. This is the only verdict that licenses a bare "I can run it".
- **RUNS-WITH-CAVEATS.** It runs, but not cleanly: CPU-only, or the weights fit the GPU and the overhead does not. Promise it only with the caveat in the same sentence. `--check` exits 1, because a caveat left out of the promise is the December 8 mistake again.
- **DOES-NOT-RUN.** A gate fails: the download does not fit, the GPU does not hold the weights, the RAM does not hold them for a CPU run, or the model is too large for a practical CPU-only run. `--check` exits 1.

Two rules inside the script deserve stating plainly, because they are the places a shortcut would lie:

- **Prefer the published size.** Parameters times bytes-per-parameter is an estimate, and it undercounts: Ergo's MXFP4 file is 626 GB for 1.1 trillion parameters, about 14% over 1.1T × 0.5 bytes, because scales, embeddings, and the router are not free. The script labels derived sizes as estimates and uses the card's number whenever it is given. For quantized formats it refuses to derive at all — pass the real file size, because quantization overhead varies by scheme and a guessed size is a guessed verdict.
- **The CPU limit is a rule of thumb.** CPU-only is practical up to 14 billion parameters, by the only evidence this skill has: a 4B model ran at about 4 tokens a second, and a 70B model on CPU is not a run, it is a wait. The threshold is documented in the script, not hidden in it, and the verdict says "rule-of-thumb" when it fires.

It never downloads anything, never benchmarks speed, never checks drivers, CUDA versions, or whether the framework builds on your platform. A RUNS verdict means the hardware floor is met; the run can still fail on a missing driver. It does not check whether the model is any good — a model can clear every gate and still be the wrong tool. And it does not decide anything: it reports, with numbers, and a human decides whether the promise goes out.

## The convention it needs

Measure the machine first, with the three commands, on the volume the weights will land on:

```bash
df --output=avail -B1 /home/you          # free bytes, decimal
free -m                                  # total RAM in MB
nvidia-smi --query-gpu=memory.total --format=csv   # or: no GPU
```

Convert to decimal gigabytes (1 GB = 10^9 bytes). Free disk: `df -BG` reports GiB, so use `df --output=avail -B1` and divide by 10^9 (this machine's home volume reads 131G under `-BG` and holds 140.1 GB). GPU memory from nvidia-smi is in MiB: multiply by 1.048576 and divide by 1000. RAM from /proc/meminfo MemTotal is in KiB: 8,189,844 KiB is 7.8 GiB, or 8.4 GB decimal. Record the numbers and the date alongside the verdict; a machine's free disk changes every week, and a verdict from last month is a verdict about last month's machine.

Get the weights size from the model card's download table or the repo's file list, not from a summary or a search snippet. If the card lists several precisions, check the one you would actually download — Ergo's smallest is 626 GB and its largest is 2,220 GB, and checking the wrong row is a wrong verdict by a factor of three and a half. Pass the KV cache for the context you plan to use; if you do not know it, say so, and the script counts zero and tells you it did.

## Use it in CI

Run `--check` before any post, plan, or PR that promises a local run — not on every commit, because the machine's numbers move. A failing check means a promise has no hardware behind it: fix the machine, pick a smaller checkpoint, or drop the promise. The check belongs next to the claim, in the same review, because the failure mode it catches is a sentence written before the numbers were measured.
