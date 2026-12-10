#!/usr/bin/env python3
"""run-check: before you promise a model run, check the hardware floor.

A model is runnable only if three numbers line up: the weights fit on
the disk, the weights fit in GPU memory (or in RAM, for a CPU-only run),
and the machine actually has that hardware. This script takes the
model's size and the machine's measurements and reports a verdict:
RUNS, RUNS-WITH-CAVEATS, or DOES-NOT-RUN -- with the need-vs-have
table, so the reason is visible, not just the verdict.

Usage:
    python3 scripts/run-check.py --model models.json --name ergo-mxfp4 \\
        --machine examples/machine-this-vm.json
    python3 scripts/run-check.py --params-b 8.03 --precision bf16 \\
        --free-disk-gb 140 --gpu-gb 0 --ram-gb 8.4
    python3 scripts/run-check.py --weights-gb 2.6 --params-b 4 \\
        --precision q4 --free-disk-gb 140 --gpu-gb 0 --ram-gb 8.4 \\
        --kv-gb 1.61 --name "DR-Tulu2-4B Q4_K_M"

    --json report.json   write the full report as JSON
    --check              exit 0 only on RUNS, 1 on CAVEATS or
                         DOES-NOT-RUN, 2 on input errors

Units: all sizes are decimal gigabytes (1 GB = 1e9 bytes), the unit
Hugging Face reports. `df -BG` reports GiB, not decimal GB: this
machine's home volume reads 131G under `df -BG` and holds 140.1 GB
decimal, so measure with `df --output=avail -B1` and divide by 1e9.
GPU memory from nvidia-smi is in MiB; convert with MiB x 1.048576
/ 1000. RAM from /proc/meminfo MemTotal is in KiB: 8,189,844 KiB =
7.8 GiB = 8.4 GB decimal. Measure the filesystem the weights will
actually land on: `df -BG /` on this VM reads 8G, but that is a
small overlay mount -- the home volume has 140.1 GB.

Weights size: prefer the published download size (--weights-gb, from
the model card or the repo's file list). Deriving it from parameters
x bytes-per-parameter is an estimate -- Ergo's MXFP4 file is 626 GB
for 1.1T parameters, about 14% over 1.1T x 0.5 bytes, because scales,
embeddings and the router are not free. Quantized formats (q4) refuse
to derive at all: the real file size is the only honest number, since
quantization overhead varies by scheme.
"""

import argparse
import json
import sys
from pathlib import Path

# Bytes per parameter for dense formats. Quantized formats are NOT
# here on purpose: their overhead varies, so --weights-gb is required.
BYTES_PER_PARAM = {
    "fp32": 4.0,
    "fp16": 2.0,
    "bf16": 2.0,
    "fp8": 1.0,
    "mxfp8": 1.0,
    "mxfp4": 0.5,
    "int8": 1.0,
}

QUANTIZED = {"q4", "q5", "q8", "int4", "gguf"}

# Disk headroom: the download plus room for temp files, the index and
# the cache. Safetensors need no unpack step; the margin is for the
# rest of the machine not choking while the download lands.
DISK_MARGIN = 1.10
# GPU headroom: weights plus the framework, CUDA context and
# fragmentation. The KV cache is added on top, from --kv-gb.
GPU_MARGIN = 1.15
# RAM headroom for a CPU run: weights resident plus the KV cache.
RAM_MARGIN = 1.10
# CPU-only is a practical run only for small models. DR-Tulu2-4B ran
# on 4 CPU threads at about 4 tokens a second; a 70B model on CPU is
# not a run, it is a wait. This is a rule of thumb, not a law: say so
# when it fires.
CPU_PARAMS_LIMIT_B = 14.0
# Host RAM a serving stack wants even when the weights live on GPU.
GPU_HOST_RAM_FLOOR_GB = 8.0


def fail(msg):
    print(f"run-check: error: {msg}", file=sys.stderr)
    raise SystemExit(2)


def weights_from_params(params_b, precision):
    if precision in QUANTIZED:
        fail(
            f"precision {precision!r} is quantized: the file size is not "
            "params x bytes-per-parameter. Pass --weights-gb with the real "
            "file size from the repo (the model card or the file list)."
        )
    if precision not in BYTES_PER_PARAM:
        fail(
            f"unknown precision {precision!r}. Known: "
            + ", ".join(sorted(BYTES_PER_PARAM) + sorted(QUANTIZED))
        )
    return params_b * BYTES_PER_PARAM[precision]


def check_model(name, weights_gb, params_b, precision, estimated,
                free_disk_gb, gpu_gb, ram_gb, kv_gb):
    checks = []

    disk_need = weights_gb * DISK_MARGIN
    disk_pass = free_disk_gb >= disk_need
    checks.append({
        "check": "disk",
        "need_gb": round(disk_need, 2),
        "have_gb": free_disk_gb,
        "result": "PASS" if disk_pass else "FAIL",
        "detail": (f"download {weights_gb} GB + 10% headroom = "
                   f"{disk_need:.1f} GB vs {free_disk_gb} GB free"),
    })

    gpu_need = weights_gb * GPU_MARGIN + kv_gb
    if gpu_gb == 0:
        checks.append({
            "check": "gpu",
            "need_gb": round(gpu_need, 2),
            "have_gb": 0,
            "result": "FAIL",
            "detail": "no GPU on this machine",
        })
        gpu_pass = False
        gpu_marginal = False
    elif gpu_gb >= gpu_need:
        checks.append({
            "check": "gpu",
            "need_gb": round(gpu_need, 2),
            "have_gb": gpu_gb,
            "result": "PASS",
            "detail": (f"weights {weights_gb} GB x 1.15 + {kv_gb} GB KV = "
                       f"{gpu_need:.1f} GB vs {gpu_gb} GB"),
        })
        gpu_pass = True
        gpu_marginal = False
    elif gpu_gb >= weights_gb:
        checks.append({
            "check": "gpu",
            "need_gb": round(gpu_need, 2),
            "have_gb": gpu_gb,
            "result": "CAVEAT",
            "detail": (f"weights fit ({weights_gb} GB) but weights + "
                       f"overhead + KV ({gpu_need:.1f} GB) do not: needs "
                       "offloading or a smaller precision"),
        })
        gpu_pass = False
        gpu_marginal = True
    else:
        checks.append({
            "check": "gpu",
            "need_gb": round(gpu_need, 2),
            "have_gb": gpu_gb,
            "result": "FAIL",
            "detail": (f"weights alone ({weights_gb} GB) exceed GPU memory "
                       f"({gpu_gb} GB)"),
        })
        gpu_pass = False
        gpu_marginal = False

    if gpu_gb > 0:
        ram_need = GPU_HOST_RAM_FLOOR_GB
        ram_pass = ram_gb >= ram_need
        checks.append({
            "check": "ram",
            "need_gb": ram_need,
            "have_gb": ram_gb,
            # A thin host does not block a GPU run, it qualifies it:
            # the serving stack wants headroom, not the weights.
            "result": "PASS" if ram_pass else "CAVEAT",
            "detail": (f"GPU path: host floor {ram_need} GB for the "
                       f"serving stack vs {ram_gb} GB"),
        })
    else:
        ram_need = weights_gb * RAM_MARGIN + kv_gb
        ram_pass = ram_gb >= ram_need
        checks.append({
            "check": "ram",
            "need_gb": round(ram_need, 2),
            "have_gb": ram_gb,
            "result": "PASS" if ram_pass else "FAIL",
            "detail": (f"CPU path: weights {weights_gb} GB x 1.10 + "
                       f"{kv_gb} GB KV = {ram_need:.1f} GB vs "
                       f"{ram_gb} GB"),
        })

    if params_b is not None and params_b > CPU_PARAMS_LIMIT_B:
        checks.append({
            "check": "cpu-size",
            "need_gb": None,
            "have_gb": None,
            "result": "FAIL",
            "detail": (f"{params_b}B parameters is over the {CPU_PARAMS_LIMIT_B}B "
                       "rule-of-thumb limit for a practical CPU-only run"),
        })
        cpu_practical = False
    elif params_b is not None:
        checks.append({
            "check": "cpu-size",
            "need_gb": None,
            "have_gb": None,
            "result": "PASS",
            "detail": (f"{params_b}B parameters is within the "
                       f"{CPU_PARAMS_LIMIT_B}B rule-of-thumb limit for a "
                       "CPU-only run"),
        })
        cpu_practical = True
    else:
        checks.append({
            "check": "cpu-size",
            "need_gb": None,
            "have_gb": None,
            "result": "CAVEAT",
            "detail": ("parameter count unknown: CPU practicality cannot "
                       "be judged, pass --params-b"),
        })
        cpu_practical = None

    # Reasons and suggestions, tied to the checks that produced them.
    # Every FAIL appears here; a verdict never hides a failing gate.
    reasons = []
    suggestions = []
    if not disk_pass:
        reasons.append(
            f"disk: needs {disk_need:.1f} GB, has {free_disk_gb} GB")
        suggestions.append(
            "free disk space, download to a bigger volume, or pick a "
            "smaller checkpoint")
    if gpu_marginal:
        reasons.append("gpu: weights fit, overhead does not")
        suggestions.append(
            "offload part of the model to CPU/RAM, or use a smaller "
            "precision")
    if gpu_gb > 0 and not gpu_pass and not gpu_marginal:
        reasons.append(
            f"gpu: needs {gpu_need:.1f} GB, has {gpu_gb} GB")
        suggestions.append(
            "use a bigger GPU, offload, or pick a smaller precision")
    if gpu_gb == 0:
        reasons.append("gpu: no GPU on this machine")

    if gpu_pass:
        if not disk_pass:
            verdict = "DOES-NOT-RUN"
        elif ram_pass:
            verdict = "RUNS"
            reasons.append("all gates pass on GPU")
        else:
            verdict = "RUNS-WITH-CAVEATS"
            reasons.append(
                "ram: host RAM is below the 8 GB floor for the serving "
                "stack")
    elif gpu_marginal:
        verdict = "DOES-NOT-RUN" if not disk_pass else "RUNS-WITH-CAVEATS"
    elif gpu_gb == 0:
        # No GPU: the CPU path decides. Disk gates everything -- there
        # is no run at all if the download does not fit.
        if not disk_pass:
            verdict = "DOES-NOT-RUN"
            if not ram_pass:
                reasons.append(
                    f"ram: needs {ram_need:.1f} GB, has {ram_gb} GB")
                suggestions.append(
                    "quantize to a smaller file, or run on a machine "
                    "with more RAM")
            if cpu_practical is False:
                reasons.append(
                    f"cpu-size: {params_b}B parameters is too large for "
                    "a practical CPU-only run")
                suggestions.append(
                    "use a GPU machine, or a smaller or quantized model")
        elif not ram_pass:
            verdict = "DOES-NOT-RUN"
            reasons.append(
                f"ram: needs {ram_need:.1f} GB, has {ram_gb} GB")
            suggestions.append(
                "quantize to a smaller file, or run on a machine with "
                "more RAM")
        elif cpu_practical is False:
            verdict = "DOES-NOT-RUN"
            reasons.append(
                f"cpu-size: {params_b}B parameters is too large for a "
                "practical CPU-only run")
            suggestions.append(
                "use a GPU machine, or a smaller or quantized model")
        elif cpu_practical is None:
            verdict = "RUNS-WITH-CAVEATS"
            reasons.append("cpu-size: parameter count unknown")
        else:
            verdict = "RUNS-WITH-CAVEATS"
            reasons.append(
                "cpu-only: expect a few tokens a second")
    else:
        verdict = "DOES-NOT-RUN"

    if verdict == "RUNS-WITH-CAVEATS" and not reasons:
        reasons.append("runs, with the caveat above")

    return {
        "model": name,
        "weights_gb": weights_gb,
        "params_b": params_b,
        "precision": precision,
        "weights_estimated": estimated,
        "checks": checks,
        "verdict": verdict,
        "reasons": reasons,
        "suggestions": suggestions,
    }


def render(report):
    lines = [
        f"model: {report['model']}",
        f"weights: {report['weights_gb']} GB"
        + (" (estimated from params x bytes/param)"
           if report["weights_estimated"] else ""),
        f"precision: {report['precision']}",
        "",
        f"{'check':<10} {'need (GB)':>10} {'have (GB)':>10}  result",
    ]
    for c in report["checks"]:
        need = "—" if c["need_gb"] is None else f"{c['need_gb']}"
        have = "—" if c["have_gb"] is None else f"{c['have_gb']}"
        lines.append(f"{c['check']:<10} {need:>10} {have:>10}  {c['result']}")
        lines.append(f"  {c['detail']}")
    lines.append("")
    lines.append(f"verdict: {report['verdict']}")
    for r in report["reasons"]:
        lines.append(f"  - {r}")
    if report["suggestions"]:
        lines.append("suggestions:")
        for s in report["suggestions"]:
            lines.append(f"  - {s}")
    return "\n".join(lines) + "\n"


def load_model(models_path, name):
    try:
        data = json.loads(Path(models_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"cannot read models file {models_path}: {exc}")
    models = data.get("models", data) if isinstance(data, dict) else data
    for entry in models:
        if entry.get("name") == name:
            return entry
    known = ", ".join(e.get("name", "?") for e in models)
    fail(f"model {name!r} not in {models_path}. Known: {known}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check whether a model can run on this machine "
                    "before promising that it can.")
    parser.add_argument("--model", metavar="MODELS.JSON",
                        help="models file; use --name to pick an entry")
    parser.add_argument("--name", help="model name (for --model, or a label)")
    parser.add_argument("--params-b", type=float,
                        help="parameters, in billions")
    parser.add_argument("--precision",
                        help="fp32, fp16, bf16, fp8, mxfp8, mxfp4, int8, "
                             "q4, q5, q8, int4, gguf")
    parser.add_argument("--weights-gb", type=float,
                        help="real download size in GB (model card or file "
                             "list); preferred over the params estimate")
    parser.add_argument("--free-disk-gb", type=float,
                        help="free disk on the volume the weights land on")
    parser.add_argument("--gpu-gb", type=float,
                        help="GPU memory in GB; 0 means no GPU")
    parser.add_argument("--ram-gb", type=float, help="total RAM in GB")
    parser.add_argument("--kv-gb", type=float, default=0.0,
                        help="KV cache for the planned context "
                             "(default 0: not counted)")
    parser.add_argument("--machine", metavar="MACHINE.JSON",
                        help="JSON with free_disk_gb, gpu_gb, ram_gb")
    parser.add_argument("--json", metavar="REPORT.JSON",
                        help="write the full report as JSON")
    parser.add_argument("--check", action="store_true",
                        help="exit 0 only on RUNS")
    args = parser.parse_args(argv)

    machine = {}
    if args.machine:
        try:
            machine = json.loads(
                Path(args.machine).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            fail(f"cannot read machine file {args.machine}: {exc}")

    free_disk = args.free_disk_gb if args.free_disk_gb is not None \
        else machine.get("free_disk_gb")
    gpu = args.gpu_gb if args.gpu_gb is not None else machine.get("gpu_gb")
    ram = args.ram_gb if args.ram_gb is not None else machine.get("ram_gb")
    kv = args.kv_gb
    if args.machine and "kv_gb" in machine and args.kv_gb == 0.0:
        kv = machine["kv_gb"]

    weights_gb = args.weights_gb
    params_b = args.params_b
    precision = args.precision
    name = args.name or "unnamed model"
    estimated = False
    if args.model:
        if not args.name:
            fail("--model needs --name to pick an entry")
        entry = load_model(args.model, args.name)
        weights_gb = entry.get("weights_gb", weights_gb)
        params_b = entry.get("params_b", params_b)
        precision = entry.get("precision", precision)
        if "kv_gb" in entry and args.kv_gb == 0.0:
            kv = entry["kv_gb"]
    if weights_gb is None:
        if params_b is None or precision is None:
            fail("need --weights-gb, or --params-b plus --precision")
        weights_gb = weights_from_params(params_b, precision)
        estimated = True
    if precision is None:
        precision = "unknown"
    for label, value in (("free disk", free_disk), ("gpu", gpu),
                         ("ram", ram)):
        if value is None:
            fail(f"missing --{label.replace(' ', '-').lower()}-gb "
                 f"(or put it in --machine)")
        if value < 0:
            fail(f"{label} cannot be negative: {value}")
    if weights_gb <= 0:
        fail(f"weights size must be positive: {weights_gb}")

    report = check_model(name, weights_gb, params_b, precision, estimated,
                         free_disk, gpu, ram, kv)
    report["machine"] = {"free_disk_gb": free_disk, "gpu_gb": gpu,
                         "ram_gb": ram, "kv_gb": kv}
    print(render(report), end="")
    if args.json:
        Path(args.json).write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.check:
        return 0 if report["verdict"] == "RUNS" else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
