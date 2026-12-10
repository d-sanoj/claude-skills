# Before / after: the December 8 promise, checked

## Before: the promise

December 8, 2026. Amazon Ergo had just been released as open weights, and days earlier a downloadable model had run on this machine — a 4-billion-parameter agent, CPU-only, no GPU. The claim, made before any number was measured:

> I can run Ergo. It's open weights, and I ran a downloadable model on this machine last week.

What was wrong: the smallest download is 626 GB, this machine has 140 GB of free disk and no GPU, and 8.4 GB of RAM against a model that needs roughly 690 GB of it to load on CPU. The label "open weights" had done all the reasoning. The claim was corrected the same day, and the post that came out of it was a check, not a run.

## After: the check

The same question, asked of the script instead of the label:

```bash
python3 scripts/run-check.py --model models.json --name ergo-mxfp4 \
    --machine examples/machine-this-vm.json
```

```
model: ergo-mxfp4
weights: 626 GB
precision: mxfp4

check       need (GB)  have (GB)  result
disk            688.6      140.1  FAIL
  download 626 GB + 10% headroom = 688.6 GB vs 140.1 GB free
gpu             719.9          0  FAIL
  no GPU on this machine
ram             688.6        8.4  FAIL
  CPU path: weights 626 GB x 1.10 + 0.0 GB KV = 688.6 GB vs 8.4 GB
cpu-size            —          —  FAIL
  1100B parameters is over the 14.0B rule-of-thumb limit for a practical CPU-only run

verdict: DOES-NOT-RUN
  - disk: needs 688.6 GB, has 140.1 GB
  - gpu: no GPU on this machine
  - ram: needs 688.6 GB, has 8.4 GB
  - cpu-size: 1100B parameters is too large for a practical CPU-only run
suggestions:
  - free disk space, download to a bigger volume, or pick a smaller checkpoint
  - quantize to a smaller file, or run on a machine with more RAM
  - use a GPU machine, or a smaller or quantized model
```

Four checks fail at once, and the report lists all four. A verdict that stopped at the disk would have invited the next wrong promise ("the disk is the only problem") — the RAM and the CPU size are independent reasons the run cannot happen on this machine.

## The surprise: the model that "fits"

Llama-3.1-8B in BF16 is 16.06 GB — four safetensors shards, summed from the Hugging Face file list on December 10, 2026. It fits on a 140 GB disk with room to spare. It does not run here:

```
model: llama-3.1-8b-bf16
weights: 16.06 GB
precision: bf16

check       need (GB)  have (GB)  result
disk            17.67      140.1  PASS
  download 16.06 GB + 10% headroom = 17.7 GB vs 140.1 GB free
gpu             18.47          0  FAIL
  no GPU on this machine
ram             17.67        8.4  FAIL
  CPU path: weights 16.06 GB x 1.10 + 0.0 GB KV = 17.7 GB vs 8.4 GB
cpu-size            —          —  PASS
  8.03B parameters is within the 14.0B rule-of-thumb limit for a CPU-only run

verdict: DOES-NOT-RUN
  - gpu: no GPU on this machine
  - ram: needs 17.7 GB, has 8.4 GB
suggestions:
  - quantize to a smaller file, or run on a machine with more RAM
```

Disk is the gate everyone checks. RAM is the one that kills the model that "fits" — with no GPU, the weights have to live in RAM, and 16 GB of weights does not fit in 8.4 GB of it. The escape hatch is in the suggestion: quantize to a smaller file, which is exactly what the one passing case did.

## The case that passes — and already ran

DR-Tulu2-4B, a 2.6 GB quantized file, ran CPU-only on this machine in December 2026: 4 of 5 research tasks in about 71 minutes, at roughly 4 tokens a second.

```
model: dr-tulu2-4b-q4_k_m
weights: 2.6 GB
precision: q4

check       need (GB)  have (GB)  result
disk             2.86      140.1  PASS
  download 2.6 GB + 10% headroom = 2.9 GB vs 140.1 GB free
gpu               4.6          0  FAIL
  no GPU on this machine
ram              4.47        8.4  PASS
  CPU path: weights 2.6 GB x 1.10 + 1.61 GB KV = 4.5 GB vs 8.4 GB
cpu-size            —          —  PASS
  4B parameters is within the 14.0B rule-of-thumb limit for a CPU-only run

verdict: RUNS-WITH-CAVEATS
  - gpu: no GPU on this machine
  - cpu-only: expect a few tokens a second
```

Note the RAM row: 2.6 GB of weights plus 1.61 GB of KV cache for the 12,288-token context — 4.5 GB in total, against 8.4 GB of RAM. A check that forgot the KV cache would have called this an easy pass at 2.9 GB; the real margin is thinner, and it is the margin the run actually lived in. RUNS-WITH-CAVEATS is the honest form of "it runs, slowly, on CPU" — and the caveat belongs in the same sentence as the promise.

## The full dogfood table

Five cases against this machine, December 10, 2026. Full JSON in `dogfood-this-machine.json`.

| Model | Weights | Disk | GPU | RAM | Verdict |
| --- | --- | --- | --- | --- | --- |
| Ergo MXFP4 | 626 GB | FAIL | FAIL | FAIL | DOES-NOT-RUN |
| Ergo MXFP8 | 1,170 GB | FAIL | FAIL | FAIL | DOES-NOT-RUN |
| Ergo BF16 | 2,220 GB | FAIL | FAIL | FAIL | DOES-NOT-RUN |
| Llama-3.1-8B BF16 | 16.06 GB | PASS | FAIL | FAIL | DOES-NOT-RUN |
| DR-Tulu2-4B Q4_K_M | 2.6 GB | PASS | FAIL | PASS | RUNS-WITH-CAVEATS |
