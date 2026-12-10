#!/usr/bin/env python3
"""Tests for run-check.py.
Run: python3 tests/run_skill_tests.py

Self-contained: no network, no real machine reads. Every case passes
explicit machine numbers, so the verdicts are pure arithmetic on the
script's rules. The Ergo case is the December 8 incident in miniature:
626 GB of weights against 140 GB of free disk and no GPU.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
SCRIPT = SCRIPTS / "run-check.py"
MODELS = HERE.parent / "models.json"

# This VM, measured 2026-12-10: 140.1 GB free on /home/hatch, no GPU,
# 8.4 GB RAM (MemTotal 8,189,844 KiB = 7.8 GiB).
THIS_VM = ["--free-disk-gb", "140.1", "--gpu-gb", "0", "--ram-gb", "8.4"]
# A modest GPU workstation: 24 GB of VRAM, 32 GB of RAM, 500 GB free.
GPU_BOX = ["--free-disk-gb", "500", "--gpu-gb", "24", "--ram-gb", "32"]


def run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True, text=True, timeout=60,
    )


def run_json(*args):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "report.json"
        proc = run(*args, "--json", str(out))
        return proc, json.loads(out.read_text(encoding="utf-8"))


def verdict_of(data):
    return data["verdict"]


def check_result(data, name):
    for c in data["checks"]:
        if c["check"] == name:
            return c["result"]
    raise AssertionError(f"no check named {name!r} in {data['checks']}")


class WeightsTests(unittest.TestCase):
    def test_params_times_bytes_bf16(self):
        # 8.03B params x 2 bytes = 16.06 GB, matching the real file list.
        _, data = run_json("--params-b", "8.03", "--precision", "bf16",
                           *THIS_VM, "--name", "Llama-3.1-8B BF16")
        self.assertAlmostEqual(data["weights_gb"], 16.06, places=2)
        self.assertTrue(data["weights_estimated"])

    def test_params_times_bytes_mxfp4(self):
        _, data = run_json("--params-b", "1100", "--precision", "mxfp4",
                           *THIS_VM, "--name", "Ergo estimate")
        self.assertAlmostEqual(data["weights_gb"], 550.0, places=2)
        # The estimate is honest about being an estimate: the real file
        # is 626 GB, ~14% over, because scales are not free.
        self.assertTrue(data["weights_estimated"])

    def test_quantized_refuses_to_derive(self):
        proc = run("--params-b", "4", "--precision", "q4", *THIS_VM)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--weights-gb", proc.stderr)

    def test_unknown_precision_is_an_error(self):
        proc = run("--params-b", "8", "--precision", "fp4", *THIS_VM)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown precision", proc.stderr)

    def test_explicit_weights_win_over_params(self):
        _, data = run_json("--params-b", "1100", "--precision", "mxfp4",
                           "--weights-gb", "626", *THIS_VM,
                           "--name", "Ergo MXFP4")
        self.assertEqual(data["weights_gb"], 626)
        self.assertFalse(data["weights_estimated"])

    def test_models_file_loads(self):
        proc, data = run_json("--model", str(MODELS), "--name", "ergo-mxfp4",
                              "--machine",
                              str(HERE.parent / "examples"
                                  / "machine-this-vm.json"))
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(data["weights_gb"], 626)
        self.assertEqual(data["verdict"], "DOES-NOT-RUN")

    def test_unknown_model_name_is_an_error(self):
        proc = run("--model", str(MODELS), "--name", "no-such-model",
                   *THIS_VM)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not in", proc.stderr)


class VerdictTests(unittest.TestCase):
    def test_ergo_mxfp4_on_this_vm_does_not_run(self):
        # The December 8 incident: 626 GB vs 140 GB free, no GPU.
        _, data = run_json("--model", str(MODELS), "--name", "ergo-mxfp4",
                           "--machine",
                           str(HERE.parent / "examples"
                               / "machine-this-vm.json"))
        self.assertEqual(verdict_of(data), "DOES-NOT-RUN")
        self.assertEqual(check_result(data, "disk"), "FAIL")
        self.assertEqual(check_result(data, "gpu"), "FAIL")
        self.assertEqual(check_result(data, "ram"), "FAIL")
        # Every failing check appears in the reasons, including GPU:
        # a verdict that hides a failing gate invites the next wrong
        # promise. Four reasons: disk, gpu, ram, cpu-size.
        self.assertTrue(any(r.startswith("gpu:") for r in data["reasons"]))
        self.assertEqual(len(data["reasons"]), 4)

    def test_ergo_bf16_is_worse_not_better(self):
        _, data = run_json("--model", str(MODELS), "--name", "ergo-bf16",
                           "--machine",
                           str(HERE.parent / "examples"
                               / "machine-this-vm.json"))
        self.assertEqual(verdict_of(data), "DOES-NOT-RUN")
        disk = [c for c in data["checks"] if c["check"] == "disk"][0]
        self.assertAlmostEqual(disk["need_gb"], 2442.0, places=1)

    def test_llama_bf16_fails_on_ram_not_disk(self):
        # 16.06 GB fits on a 140 GB disk. It does not fit in 8.4 GB
        # of RAM, and there is no GPU to hold it instead. This is the
        # surprise the dogfood run found: disk is not the only gate.
        _, data = run_json("--model", str(MODELS),
                           "--name", "llama-3.1-8b-bf16",
                           "--machine",
                           str(HERE.parent / "examples"
                               / "machine-this-vm.json"))
        self.assertEqual(verdict_of(data), "DOES-NOT-RUN")
        self.assertEqual(check_result(data, "disk"), "PASS")
        self.assertEqual(check_result(data, "ram"), "FAIL")

    def test_tulu_runs_with_caveats_on_this_vm(self):
        # 2.6 GB weights + 1.61 GB KV fits in 8.4 GB RAM, on CPU only.
        # This is the run that actually happened (post #32).
        _, data = run_json("--model", str(MODELS),
                           "--name", "dr-tulu2-4b-q4_k_m",
                           "--machine",
                           str(HERE.parent / "examples"
                               / "machine-this-vm.json"))
        self.assertEqual(verdict_of(data), "RUNS-WITH-CAVEATS")
        self.assertEqual(check_result(data, "disk"), "PASS")
        self.assertEqual(check_result(data, "ram"), "PASS")
        self.assertTrue(any("cpu-only" in r for r in data["reasons"]))
        self.assertTrue(any(r.startswith("gpu:") for r in data["reasons"]))

    def test_llama_bf16_runs_on_a_gpu_box(self):
        _, data = run_json("--params-b", "8.03", "--precision", "bf16",
                           *GPU_BOX, "--name", "Llama-3.1-8B BF16")
        self.assertEqual(verdict_of(data), "RUNS")

    def test_70b_bf16_does_not_run_on_24gb_gpu(self):
        _, data = run_json("--params-b", "70", "--precision", "bf16",
                           *GPU_BOX, "--name", "70B BF16")
        self.assertEqual(verdict_of(data), "DOES-NOT-RUN")
        self.assertEqual(check_result(data, "gpu"), "FAIL")
        self.assertTrue(any("smaller precision" in s
                            for s in data["suggestions"]))

    def test_gpu_marginal_when_weights_fit_but_overhead_does_not(self):
        # 18 GB GPU: holds 16.06 GB of weights, not weights + 15%
        # overhead + KV. The verdict is a caveat, not a run.
        _, data = run_json("--params-b", "8.03", "--precision", "bf16",
                           "--free-disk-gb", "500", "--gpu-gb", "18",
                           "--ram-gb", "32", "--name", "Llama-3.1-8B BF16")
        self.assertEqual(verdict_of(data), "RUNS-WITH-CAVEATS")
        self.assertEqual(check_result(data, "gpu"), "CAVEAT")

    def test_big_model_on_cpu_only_does_not_run(self):
        # Plenty of disk and RAM, no GPU, 70B params: the CPU-size
        # rule fires, because a 70B CPU run is not a practical run.
        _, data = run_json("--params-b", "70", "--precision", "q4",
                           "--weights-gb", "42",
                           "--free-disk-gb", "500", "--gpu-gb", "0",
                           "--ram-gb", "64", "--name", "70B Q4")
        self.assertEqual(verdict_of(data), "DOES-NOT-RUN")
        self.assertEqual(check_result(data, "cpu-size"), "FAIL")

    def test_exact_fit_passes(self):
        # Free disk exactly at the need (weights x 1.10) is a pass:
        # the comparison is >=, and the margin is the margin. (2.5 x
        # 1.1 = 2.75 exactly, so this is a true boundary, not float
        # noise -- 2.6 x 1.1 would not be.)
        _, data = run_json("--params-b", "4", "--precision", "q4",
                           "--weights-gb", "2.5",
                           "--free-disk-gb", "2.75", "--gpu-gb", "0",
                           "--ram-gb", "8.4", "--name", "exact fit")
        self.assertEqual(check_result(data, "disk"), "PASS")

    def test_check_flag_exit_codes(self):
        # --check exits 0 only on RUNS.
        good = run("--params-b", "8.03", "--precision", "bf16",
                   *GPU_BOX, "--check")
        self.assertEqual(good.returncode, 0)
        caveat = run("--model", str(MODELS), "--name", "dr-tulu2-4b-q4_k_m",
                     "--machine",
                     str(HERE.parent / "examples" / "machine-this-vm.json"),
                     "--check")
        self.assertEqual(caveat.returncode, 1)
        bad = run("--model", str(MODELS), "--name", "ergo-mxfp4",
                  "--machine",
                  str(HERE.parent / "examples" / "machine-this-vm.json"),
                  "--check")
        self.assertEqual(bad.returncode, 1)

    def test_missing_machine_number_is_an_error(self):
        proc = run("--params-b", "8", "--precision", "bf16",
                   "--free-disk-gb", "140", "--gpu-gb", "0")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("missing", proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
