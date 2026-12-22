"""Measured preset calibration on BiggestBlackbox (M3-T21).

Section 1.5 (runtime targets vs accuracy), Section 2.5 (two-tier accuracy, presets, Shannon
entropy, 6-sigma criterion) and Section 4.2 M3 (budgets from measured calibration runs).

The harness runs live OpenMC 0.16.0 full-core 3D eigenvalue calculations on the hidden
verification fixtures (AP1000, BWR/4 Mk1, RBMK-1000), records hardware telemetry, wall-clock
runtime, tracking rate, k-effective statistics, the statistical scaling constant
C_stat = sigma_k * sqrt(N_active_histories), the Shannon entropy trajectory and its convergence
behaviour under the M3-T08 criterion, and peak resident memory of the OpenMC process.

From those measurements it derives the Quick, Standard, and High particle and batch budgets.
Runtime targets are targets only: when a preset cannot meet both its runtime target and the
accuracy criterion, the accuracy-meeting budget is kept and the preset is flagged with
runtime_target_exceeded = true and accuracy_wins = true.

Command line (repository root, isolated WSL environment):
    python -m physics.neutronics.calibration --jobs-root jobs/m3_t21_calibration
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import re
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self
from zoneinfo import ZoneInfo

import h5py
import numpy as np
import openmc

from physics.neutronics.entropy import (
    PROPOSED_SHANNON_ENTROPY_CRITERION,
    evaluate_shannon_entropy_convergence,
)
from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.neutronics.verification import ONE_SIGMA_KEFF_THRESHOLD, SIX_SIGMA_KEFF_LIMIT

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"
PRESET_BUDGETS_PATH = REPO_ROOT / "data" / "calibration" / "preset_budgets.json"
DEFAULT_COMMS_DIR = Path("/mnt/c/Users/drewm/Projects/Reactor_Sim_v2_Comms")

MACHINE_NAME = "BiggestBlackbox"
FIXTURE_FILES: dict[str, str] = {
    "AP1000": "ap1000_feasibility.json",
    "BWR/4 Mk1": "bwr4_mk1_feasibility.json",
    "RBMK-1000": "rbmk1000_feasibility.json",
}

RUNTIME_TARGETS_S: dict[str, float] = {"quick": 30.0, "standard": 180.0, "high": 900.0}

# OpenMC default minimum source rejection fraction is 0.05. The RBMK-1000 fixture places
# fissionable fuel in a small fraction of its source box (measured below), so the harness
# lowers the fraction to this value for every fixture, keeping the source definition identical.
SOURCE_REJECTION_FRACTION = 1.0e-3

# Trajectory used to measure Shannon entropy convergence, tracking rate, C_stat and memory.
TRAJECTORY_PARTICLES = 20000
TRAJECTORY_BATCHES = 800
TRAJECTORY_INACTIVE = 400

# Second trajectory particle count used to size the Quick screening preset, whose particles per
# batch are far below the trajectory count; Shannon entropy noise depends on particles per batch.
QUICK_TRAJECTORY_PARTICLES = 5000

# A converged inactive-batch count must stay converged for this many consecutive inactive
# counts (guards against isolated coincidental passes of the stationarity test).
STABLE_CONVERGENCE_SPAN = 10

# Quick screening preset: smallest particles per batch considered.

EASTERN = ZoneInfo("America/New_York")


# --------------------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------------------


def _eastern_stamp() -> str:
    now = datetime.now(EASTERN)
    return now.strftime("%I:%M:%S %p").lstrip("0")


def append_comms_log(comms_dir: Path | None, message: str) -> None:
    """Append a dashed Eastern timestamp block to agent.log and live.log."""
    if comms_dir is None or not Path(comms_dir).is_dir():
        return
    block = f"\n---- [{_eastern_stamp()}] ----\n{message}\n"
    for name in ("agent.log", "live.log"):
        with (Path(comms_dir) / name).open("a", encoding="utf-8") as fh:
            fh.write(block)


def _gpu_utilization() -> str:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            return f"{out.stdout.strip().splitlines()[0].strip()}%"
    except (OSError, subprocess.SubprocessError):
        pass
    # nvidia-smi lives on the Windows host; from WSL it is reachable through the WSL interop path.
    win_smi = Path("/mnt/c/Windows/System32/nvidia-smi.exe")
    if win_smi.exists():
        try:
            out = subprocess.run(
                [str(win_smi), "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if out.returncode == 0 and out.stdout.strip():
                return f"{out.stdout.strip().splitlines()[0].strip()}%"
        except (OSError, subprocess.SubprocessError):
            pass
    return "unavailable"


class HeartbeatMonitor:
    """Writes a heartbeat to the comms logs about every 5 minutes while calibration runs."""

    def __init__(self, comms_dir: Path | None, interval_s: float = 300.0) -> None:
        self.comms_dir = comms_dir
        self.interval_s = float(interval_s)
        self.stage = "starting"
        self.progress = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.count = 0

    def update(self, stage: str, progress: str = "") -> None:
        self.stage = stage
        self.progress = progress

    def _emit(self) -> None:
        try:
            load = os.getloadavg()[0]
        except OSError:
            load = float("nan")
        cpus = os.cpu_count() or 1
        cpu_pct = min(100.0, 100.0 * load / cpus)
        mem_total_kb, mem_avail_kb = _meminfo_kb()
        used_gb = (mem_total_kb - mem_avail_kb) / 1024.0 / 1024.0
        total_gb = mem_total_kb / 1024.0 / 1024.0
        self.count += 1
        append_comms_log(
            self.comms_dir,
            f"HEARTBEAT | Stage: M3-T21 OpenMC calibration: {self.stage} | "
            f"CPU {cpu_pct:.0f}% (load {load:.2f} over {cpus} logical CPUs) | "
            f"RAM {used_gb:.1f} / {total_gb:.1f} GB (WSL) | GPU {_gpu_utilization()} | "
            f"Progress: {self.progress}",
        )

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_s):
            self._emit()

    def __enter__(self) -> Self:
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)


# --------------------------------------------------------------------------------------
# Hardware telemetry
# --------------------------------------------------------------------------------------


def _meminfo_kb() -> tuple[int, int]:
    total = avail = 0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                total = int(line.split()[1])
            elif line.startswith("MemAvailable:"):
                avail = int(line.split()[1])
    except OSError:
        pass
    return total, avail


def _windows_host_profile() -> dict[str, Any]:
    ps = Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
    if not ps.exists():
        return {"available": False}
    cmd = (
        "$p = Get-CimInstance Win32_Processor | Select-Object -First 1; "
        "$c = Get-CimInstance Win32_ComputerSystem; "
        "Write-Output ($p.Name.Trim() + '|' + $p.NumberOfCores + '|' + "
        "$p.NumberOfLogicalProcessors + '|' + $c.TotalPhysicalMemory)"
    )
    try:
        out = subprocess.run(
            [str(ps), "-NoProfile", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        parts = out.stdout.strip().split("|")
        if len(parts) == 4:
            return {
                "available": True,
                "cpu_model": parts[0],
                "physical_cores": int(parts[1]),
                "logical_processors": int(parts[2]),
                "total_physical_memory_bytes": int(parts[3]),
                "total_physical_memory_gib": int(parts[3]) / 1024.0**3,
            }
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return {"available": False}


def _wsl_physical_cores() -> int | None:
    pairs: set[tuple[str, str]] = set()
    physical = core = None
    try:
        text = Path("/proc/cpuinfo").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines() + [""]:
        if line.startswith("physical id"):
            physical = line.split(":")[1].strip()
        elif line.startswith("core id"):
            core = line.split(":")[1].strip()
        elif not line.strip():
            if core is not None:
                pairs.add((physical or "0", core))
            physical = core = None
    return len(pairs) or None


def capture_hardware_profile(openmp_threads: int) -> dict[str, Any]:
    total_kb, _ = _meminfo_kb()
    model = platform.processor()
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                model = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    return {
        "machine": MACHINE_NAME,
        "cpu_model": model,
        "wsl_logical_cpus": os.cpu_count(),
        "wsl_physical_cores": _wsl_physical_cores(),
        "openmp_threads_used": int(openmp_threads),
        "wsl_total_ram_gib": total_kb / 1024.0 / 1024.0,
        "windows_host": _windows_host_profile(),
        "kernel": platform.release(),
        "python_version": platform.python_version(),
        "openmc_version": openmc.__version__,
        "gpu": "NVIDIA RTX PRO 1000 Blackwell laptop GPU (rendering only; OpenMC transport is CPU-based)",
    }


class _ProcessTreeRssSampler:
    """Samples peak resident memory of OpenMC processes launched during one run."""

    def __init__(self, interval_s: float = 0.2) -> None:
        self.interval_s = interval_s
        self.peak_rss_kb = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _sample(self) -> None:
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                comm = (entry / "comm").read_text(encoding="utf-8").strip()
                if comm != "openmc":
                    continue
                for line in (entry / "status").read_text(encoding="utf-8").splitlines():
                    if line.startswith("VmHWM:"):
                        self.peak_rss_kb = max(self.peak_rss_kb, int(line.split()[1]))
            except (OSError, ValueError, IndexError):
                continue

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._sample()
            self._stop.wait(self.interval_s)
        self._sample()

    def __enter__(self) -> Self:
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)


# --------------------------------------------------------------------------------------
# OpenMC runs
# --------------------------------------------------------------------------------------


def apply_source_rejection_fraction(xml_dir: Path) -> None:
    """Lower settings source_rejection_fraction so sparse-fuel fixture source boxes initialize."""
    path = Path(xml_dir) / "settings.xml"
    tree = ET.parse(path)
    root = tree.getroot()
    node = root.find("source_rejection_fraction")
    if node is None:
        node = ET.SubElement(root, "source_rejection_fraction")
    node.text = repr(SOURCE_REJECTION_FRACTION)
    tree.write(path, encoding="utf-8", xml_declaration=True)


def load_fixture(label: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / FIXTURE_FILES[label]).read_text(encoding="utf-8"))


_RATE_ACTIVE_RE = re.compile(r"Calculation Rate \(active\)\s*=\s*([0-9.eE+-]+)")
_RATE_INACTIVE_RE = re.compile(r"Calculation Rate \(inactive\)\s*=\s*([0-9.eE+-]+)")
_INIT_RE = re.compile(r"Total time for initialization\s*=\s*([0-9.eE+-]+)")
_SIM_RE = re.compile(r"Total time in simulation\s*=\s*([0-9.eE+-]+)")
_ELAPSED_RE = re.compile(r"Total time elapsed\s*=\s*([0-9.eE+-]+)")


@dataclass
class MeasuredRun:
    record: dict[str, Any]
    entropy: list[float]
    k_generation: list[float]


def run_measured(
    label: str,
    jobs_root: Path,
    run_id: str,
    *,
    particles: int,
    batches: int,
    inactive: int,
    threads: int,
    seed: int = 1,
    trigger: bool = False,
    max_batch_cap: int | None = None,
    timeout_s: float = 3600.0,
) -> MeasuredRun:
    design = load_fixture(label)
    cfg = EigenvalueRunConfig(
        batches=batches,
        inactive=inactive,
        particles=particles,
        seed=seed,
        threads=threads,
        timeout_s=timeout_s,
        keff_trigger_std_dev=ONE_SIGMA_KEFF_THRESHOLD if trigger else None,
        trigger_max_batches=max_batch_cap if trigger else None,
    )
    started_utc = datetime.now(UTC).isoformat()
    t0 = time.perf_counter()
    with _ProcessTreeRssSampler() as rss:
        res = run_openmc_eigenvalue(
            design,
            jobs_root,
            run_id,
            cfg,
            openmc_xml_dir_transform=apply_source_rejection_fraction,
        )
    wall = time.perf_counter() - t0
    if res.status != "completed" or res.statepoint_path is None:
        raise RuntimeError(f"Calibration run {run_id} did not complete: {res.status} {res.failure_reason}")

    log_text = (res.job_dir / "worker.log").read_text(encoding="utf-8", errors="replace")

    def _find(rx: re.Pattern[str]) -> float | None:
        mm = rx.findall(log_text)
        return float(mm[-1]) if mm else None

    with h5py.File(res.statepoint_path, "r") as sp:
        k_gen = [float(v) for v in sp["k_generation"][:]]
        entropy = [float(v) for v in sp["entropy"][:]]
    completed = int(res.completed_batches)
    active = completed - int(inactive)
    k_active = np.asarray(k_gen[int(inactive) : completed], dtype=np.float64)
    sigma_batch = float(np.std(k_active, ddof=1)) if active > 1 else float("nan")
    sigma_k = float(res.keff_std_dev) if res.keff_std_dev is not None else float("nan")
    n_active_histories = int(particles) * int(active)
    assessment = evaluate_shannon_entropy_convergence(entropy[:completed], int(inactive))
    needed = inactive_needed_for_total(entropy[:completed], completed)

    record: dict[str, Any] = {
        "run_id": run_id,
        "fixture": label,
        "started_utc": started_utc,
        "particles": int(particles),
        "batches": int(batches),
        "completed_batches": completed,
        "inactive_batches": int(inactive),
        "active_batches": int(active),
        "seed": int(seed),
        "openmp_threads": int(threads),
        "keff_trigger_enabled": bool(trigger),
        "max_batch_cap": int(max_batch_cap) if max_batch_cap is not None else None,
        "wall_clock_runtime_s": float(wall),
        "openmc_initialization_s": _find(_INIT_RE),
        "openmc_simulation_s": _find(_SIM_RE),
        "openmc_elapsed_s": _find(_ELAPSED_RE),
        "particles_per_second_active": _find(_RATE_ACTIVE_RE),
        "particles_per_second_inactive": _find(_RATE_INACTIVE_RE),
        "k_eff": float(res.keff_mean) if res.keff_mean is not None else None,
        "sigma_k": sigma_k,
        "six_sigma_k": 6.0 * sigma_k,
        "meets_six_sigma_criterion": bool(6.0 * sigma_k <= SIX_SIGMA_KEFF_LIMIT),
        "batch_k_sample_std": sigma_batch,
        "active_histories": n_active_histories,
        "c_stat": sigma_k * math.sqrt(n_active_histories),
        "entropy_converged": bool(assessment.source_converged),
        "entropy_reason": assessment.reason,
        "inactive_batches_needed_to_converge": needed,
        "peak_rss_openmc_mib": rss.peak_rss_kb / 1024.0,
        "verified": bool(res.verified),
        "accuracy_tier": res.accuracy_tier,
        "source_rejection_fraction": SOURCE_REJECTION_FRACTION,
    }
    # max_batch_cap is null when no trigger is used; drop it so data JSON has no null values.
    if record["max_batch_cap"] is None:
        del record["max_batch_cap"]
    return MeasuredRun(record=record, entropy=entropy[:completed], k_generation=k_gen[:completed])


# --------------------------------------------------------------------------------------
# Entropy convergence analysis
# --------------------------------------------------------------------------------------


def converged_inactive_counts(entropy: Sequence[float], total_batches: int) -> list[int]:
    """Inactive counts at which the M3-T08 criterion reports convergence for the first total_batches."""
    traj = list(entropy[:total_batches])
    out: list[int] = []
    for inactive in range(1, total_batches - PROPOSED_SHANNON_ENTROPY_CRITERION.min_active_batches + 1):
        if evaluate_shannon_entropy_convergence(traj, inactive).source_converged:
            out.append(inactive)
    return out


def stable_ranges(counts: Sequence[int], span: int = STABLE_CONVERGENCE_SPAN) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    start = prev = None
    for c in counts:
        if start is None:
            start = prev = c
            continue
        assert prev is not None
        if c == prev + 1:
            prev = c
            continue
        if prev - start + 1 >= span:
            ranges.append((start, prev))
        start = prev = c
    if start is not None and prev is not None and prev - start + 1 >= span:
        ranges.append((start, prev))
    return ranges


def inactive_needed_for_total(entropy: Sequence[float], total_batches: int) -> int | None:
    """Smallest inactive count starting a stable converged range for this total batch count."""
    ranges = stable_ranges(converged_inactive_counts(entropy, total_batches))
    return ranges[0][0] if ranges else None


def entropy_convergence_profile(
    entropy: Sequence[float], totals: Sequence[int]
) -> list[dict[str, Any]]:
    profile: list[dict[str, Any]] = []
    for total in totals:
        if total > len(entropy):
            continue
        ranges = stable_ranges(converged_inactive_counts(entropy, total))
        entry: dict[str, Any] = {
            "total_batches": int(total),
            "stable_converged_inactive_ranges": [[a, b] for a, b in ranges],
        }
        if ranges:
            entry["inactive_batches_needed_to_converge"] = ranges[0][0]
        profile.append(entry)
    return profile


# --------------------------------------------------------------------------------------
# Runtime model and budget derivation
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FixtureTiming:
    fixture: str
    initialization_s: float
    seconds_per_batch_at_reference: float
    reference_particles: int
    particles_per_second_active: float


def fit_batch_cost(runs: Sequence[dict[str, Any]]) -> tuple[float, float]:
    """Least squares fit wall = overhead + slope * batch_histories over measured runs of one fixture.

    Returns (overhead_s, seconds_per_history).
    """
    xs = np.asarray([r["completed_batches"] * r["particles"] for r in runs], dtype=np.float64)
    ys = np.asarray([r["wall_clock_runtime_s"] for r in runs], dtype=np.float64)
    if len(xs) == 1:
        return 0.0, float(ys[0] / xs[0])
    slope, intercept = np.polyfit(xs, ys, 1)
    return float(intercept), float(slope)


def predict_runtime_s(overhead_s: float, seconds_per_history: float, batches: int, particles: int) -> float:
    return float(overhead_s + seconds_per_history * batches * particles)


MIN_ACTIVE_BATCHES_BEFORE_TRIGGER = 500


def required_active_histories(c_stat: float, sigma_limit: float) -> int:
    return math.ceil((c_stat / sigma_limit) ** 2)


def round_up(value: float, step: int) -> int:
    return int(math.ceil(value / step) * step)


def _worst_timing(fits: dict[str, tuple[float, float]]) -> str:
    """Fixture with the largest predicted runtime per history (slowest tracking)."""
    return max(fits, key=lambda f: fits[f][1])


# Minimum number of consecutive total-batch counts over which one inactive-batch count must be
# stably converged on every fixture before it is accepted as a reliable entropy setting.
COMMON_TOTAL_STRETCH = 20


def _stable_inactive_set(entropy: Sequence[float], total_batches: int) -> set[int]:
    out: set[int] = set()
    for a, b in stable_ranges(converged_inactive_counts(entropy, total_batches)):
        out.update(range(a, b + 1))
    return out


def select_common_entropy_setting(
    trajectories: dict[str, Sequence[float]],
) -> dict[str, Any]:
    """Find inactive/total batch counts where every fixture is stably entropy-converged.

    Returns the smallest total batch count T that lies inside a stretch of at least
    COMMON_TOTAL_STRETCH consecutive totals for which one common inactive count is stably
    converged on all fixtures, preferring the inactive count with the longest such stretch.
    """
    max_total = min(len(v) for v in trajectories.values())
    stable: dict[str, dict[int, set[int]]] = {
        label: {T: _stable_inactive_set(traj, T) for T in range(2, max_total + 1)}
        for label, traj in trajectories.items()
    }
    candidates: list[dict[str, Any]] = []
    for inactive in range(PROPOSED_SHANNON_ENTROPY_CRITERION.min_inactive_batches, max_total):
        ok_totals = [
            T
            for T in range(inactive + PROPOSED_SHANNON_ENTROPY_CRITERION.min_active_batches, max_total + 1)
            if all(inactive in stable[label][T] for label in stable)
        ]
        stretches: list[tuple[int, int]] = []
        start = prev = None
        for T in ok_totals:
            if start is None:
                start = prev = T
            elif prev is not None and T == prev + 1:
                prev = T
            else:
                assert prev is not None
                stretches.append((start, prev))
                start = prev = T
        if start is not None and prev is not None:
            stretches.append((start, prev))
        for a, b in stretches:
            if b - a + 1 >= COMMON_TOTAL_STRETCH:
                candidates.append(
                    {
                        "inactive_batches": inactive,
                        "stretch_start_total": a,
                        "stretch_end_total": b,
                        "stretch_length": b - a + 1,
                        "common_converged_totals_count": len(ok_totals),
                        "converged_through_trajectory_end": b == max_total,
                    }
                )
    if not candidates:
        raise RuntimeError(
            "No inactive/total batch combination is stably Shannon-entropy converged on every fixture"
        )
    earliest_total = min(c["stretch_start_total"] for c in candidates)
    at_earliest = [c for c in candidates if c["stretch_start_total"] == earliest_total]
    best = max(at_earliest, key=lambda c: (c["stretch_length"], -c["inactive_batches"]))
    best = dict(best)
    best["total_batches"] = earliest_total
    best["active_batches"] = earliest_total - int(best["inactive_batches"])
    best["all_candidate_stretches"] = candidates
    return best


def select_persistent_entropy_setting(
    trajectories: dict[str, Sequence[float]],
) -> dict[str, Any]:
    """Inactive count for long verification runs whose std-dev trigger extends the total batches.

    Chooses the inactive count whose common stably converged stretch on every fixture reaches the
    end of the measured trajectories and that has the smallest stretch start.
    """
    probe = select_common_entropy_setting(trajectories)
    persistent = [
        c for c in probe["all_candidate_stretches"] if c["converged_through_trajectory_end"]
    ]
    if not persistent:
        raise RuntimeError(
            "No inactive batch count stays Shannon-entropy converged on every fixture through the "
            "end of the measured trajectories"
        )
    best = dict(min(persistent, key=lambda c: (c["stretch_start_total"], c["inactive_batches"])))
    best["all_candidate_stretches"] = probe["all_candidate_stretches"]
    return best


def derive_preset_budgets(
    trajectory_runs: dict[str, MeasuredRun],
    quick_trajectory_runs: dict[str, MeasuredRun],
    fits: dict[str, tuple[float, float]],
    rates: dict[str, float],
    extra_c_stat_runs: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    """Derive Quick, Standard, and High budgets strictly from measured runs."""
    totals = list(range(50, TRAJECTORY_BATCHES + 1, 10))
    profiles = {
        label: entropy_convergence_profile(run.entropy, totals) for label, run in trajectory_runs.items()
    }
    quick_profiles = {
        label: entropy_convergence_profile(run.entropy, totals)
        for label, run in quick_trajectory_runs.items()
    }
    quick_entropy = select_common_entropy_setting(
        {label: run.entropy for label, run in quick_trajectory_runs.items()}
    )
    verification_entropy = select_persistent_entropy_setting(
        {label: run.entropy for label, run in trajectory_runs.items()}
    )

    # C_stat per measured run from the combined k-effective standard deviation reported by OpenMC,
    # plus a statistical safety margin equal to the relative 1-sigma uncertainty of a sample
    # standard deviation, 1/sqrt(2(n-1)).
    c_stat: dict[str, float] = {}
    margins: dict[str, float] = {}
    pool: list[dict[str, Any]] = [r.record for r in trajectory_runs.values()]
    pool += [r.record for r in quick_trajectory_runs.values()]
    pool += list(extra_c_stat_runs)
    for rec in pool:
        n_active = int(rec["active_batches"])
        c_stat[str(rec["run_id"])] = float(rec["c_stat"])
        margins[str(rec["run_id"])] = 1.0 + 1.0 / math.sqrt(2.0 * (n_active - 1))
    worst_run = max(c_stat, key=lambda f: c_stat[f])
    worst_c = c_stat[worst_run]
    margin = margins[worst_run]
    design_c = worst_c * margin

    slowest = _worst_timing(fits)

    def predicted(label: str, batches: int, particles: int) -> float:
        overhead, slope = fits[label]
        return predict_runtime_s(overhead, slope, batches, particles)

    def runtime_by_fixture(batches: int, particles: int) -> dict[str, float]:
        return {label: predicted(label, batches, particles) for label in fits}

    # ---------------- Quick ----------------
    q_particles = QUICK_TRAJECTORY_PARTICLES
    q_inactive = int(quick_entropy["inactive_batches"])
    q_total = int(quick_entropy["total_batches"])
    q_active = q_total - q_inactive

    # ---------------- Standard ----------------
    sigma_limit = SIX_SIGMA_KEFF_LIMIT / 6.0
    std_histories = required_active_histories(design_c, sigma_limit)
    std_particles = TRAJECTORY_PARTICLES
    std_active = math.ceil(std_histories / std_particles)
    std_inactive = int(verification_entropy["inactive_batches"])
    std_total = std_inactive + std_active
    std_cap = std_inactive + 2 * std_active

    # ---------------- High ----------------
    # M3-T23 (M3-T22 Item 12, approved by Nuclear engineer and Nova): High uses the same per-run
    # 1-sigma limit as Standard, sigma_k <= 8.333e-5 (6*sigma_k <= 0.0005, Section 2.5). High is
    # distinguished by automatically running all 6 reactivity coefficients.
    high_sigma_limit = sigma_limit
    high_histories = required_active_histories(design_c, high_sigma_limit)
    high_particles = TRAJECTORY_PARTICLES
    high_active = math.ceil(high_histories / high_particles)
    high_inactive = std_inactive
    high_total = high_inactive + high_active
    high_cap = high_inactive + 2 * high_active

    def _strip(choice: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in choice.items() if k != "all_candidate_stretches"}

    return {
        "entropy_profiles_trajectory": profiles,
        "entropy_profiles_quick_trajectory": quick_profiles,
        "quick_entropy_choice": _strip(quick_entropy),
        "verification_entropy_choice": _strip(verification_entropy),
        "c_stat_by_run": c_stat,
        "worst_c_stat_run": worst_run,
        "worst_c_stat": worst_c,
        "safety_margin_factor": margin,
        "design_c_stat": design_c,
        "sigma_limit_one_sigma": sigma_limit,
        "slowest_fixture": slowest,
        "measured_active_tracking_rate_by_fixture": rates,
        "quick": {
            "particles": q_particles,
            "inactive_batches": q_inactive,
            "active_batches": q_active,
            "total_batches": q_total,
            "predicted_runtime_s_by_fixture": runtime_by_fixture(q_total, q_particles),
        },
        "standard": {
            "particles": std_particles,
            "inactive_batches": std_inactive,
            "active_batches": std_active,
            "total_batches": std_total,
            "max_batch_cap": std_cap,
            "required_active_histories": std_histories,
            "sigma_limit": sigma_limit,
            "predicted_runtime_s_by_fixture": runtime_by_fixture(std_total, std_particles),
            "min_active_batches_before_trigger": min(std_active, MIN_ACTIVE_BATCHES_BEFORE_TRIGGER),
            "nominal_expected_active_batches": std_active,
            "settings_batches_floor": std_inactive + min(std_active, MIN_ACTIVE_BATCHES_BEFORE_TRIGGER),
        },
        "high": {
            "particles": high_particles,
            "inactive_batches": high_inactive,
            "active_batches": high_active,
            "total_batches": high_total,
            "max_batch_cap": high_cap,
            "required_active_histories": high_histories,
            "sigma_limit": high_sigma_limit,
            "predicted_runtime_s_by_fixture": runtime_by_fixture(high_total, high_particles),
            "predicted_runtime_s_note": (
                "single eigenvalue run; High also runs the 6 reactivity coefficients automatically"
            ),
            "min_active_batches_before_trigger": min(high_active, MIN_ACTIVE_BATCHES_BEFORE_TRIGGER),
            "nominal_expected_active_batches": high_active,
            "settings_batches_floor": high_inactive + min(high_active, MIN_ACTIVE_BATCHES_BEFORE_TRIGGER),
        },
    }


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------


def _json_default(obj: Any) -> Any:
    if isinstance(obj, np.generic):
        return obj.item()
    raise TypeError(f"not serializable: {type(obj)!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="M3-T21 measured preset calibration on BiggestBlackbox")
    parser.add_argument("--jobs-root", type=Path, required=True)
    parser.add_argument("--comms-dir", type=Path, default=DEFAULT_COMMS_DIR)
    parser.add_argument("--threads", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--output", type=Path, required=True, help="measurement output JSON path")
    parser.add_argument(
        "--quick-validation-particles",
        type=int,
        default=None,
        help="override Quick particles for the validation runs (default: derived)",
    )
    parser.add_argument("--skip-validation", action="store_true")
    parser.add_argument(
        "--reuse-quick-trajectories",
        type=Path,
        default=None,
        help=(
            "JSON mapping run ids probe_p<particles>_<fixture> to measured run records produced "
            "by this harness; reuse those Quick-sizing trajectories instead of rerunning them"
        ),
    )
    parser.add_argument(
        "--extra-c-stat-runs",
        type=Path,
        default=None,
        help="previous measurement JSON whose validation runs are added to the C_stat pool",
    )
    parser.add_argument(
        "--reuse-trajectories",
        type=Path,
        default=None,
        help=(
            "previous measurement JSON written by this harness; reuse its trajectory runs "
            "(and their statepoints under --jobs-root) instead of rerunning them"
        ),
    )
    args = parser.parse_args(argv)

    comms = args.comms_dir if args.comms_dir and Path(args.comms_dir).is_dir() else None
    jobs_root = Path(args.jobs_root)
    jobs_root.mkdir(parents=True, exist_ok=True)
    threads = int(args.threads)
    started = datetime.now(UTC)
    t_start = time.perf_counter()

    hardware = capture_hardware_profile(threads)
    trajectories: dict[str, MeasuredRun] = {}
    output: dict[str, Any] = {"hardware": hardware, "trajectory_runs": {}, "validation_runs": {}}

    with HeartbeatMonitor(comms) as hb:
        previous: dict[str, Any] | None = None
        if args.reuse_trajectories is not None:
            previous = json.loads(Path(args.reuse_trajectories).read_text(encoding="utf-8"))
        for idx, label in enumerate(FIXTURE_FILES, start=1):
            run_id = "traj_" + FIXTURE_FILES[label].replace("_feasibility.json", "")
            if previous is not None:
                rec = dict(previous["trajectory_runs"][label])
                sps = sorted((jobs_root / run_id / "openmc_xml").glob("statepoint.*.h5"))
                if not sps:
                    raise FileNotFoundError(f"statepoint for reusable trajectory {run_id} not found")
                with h5py.File(sps[-1], "r") as sp:
                    k_gen = [float(v) for v in sp["k_generation"][:]]
                    entropy = [float(v) for v in sp["entropy"][:]]
                completed = int(rec["completed_batches"])
                trajectories[label] = MeasuredRun(
                    record=rec, entropy=entropy[:completed], k_generation=k_gen[:completed]
                )
                output["trajectory_runs"][label] = rec
                continue
            hb.update(
                f"entropy trajectory {label}",
                f"fixture {idx} of {len(FIXTURE_FILES)}: {TRAJECTORY_PARTICLES} particles x {TRAJECTORY_BATCHES} batches",
            )
            run = run_measured(
                label,
                jobs_root,
                run_id,
                particles=TRAJECTORY_PARTICLES,
                batches=TRAJECTORY_BATCHES,
                inactive=TRAJECTORY_INACTIVE,
                threads=threads,
            )
            trajectories[label] = run
            output["trajectory_runs"][label] = run.record
            print(json.dumps(run.record, default=_json_default), flush=True)

        quick_trajectories: dict[str, MeasuredRun] = {}
        quick_prev: dict[str, Any] | None = None
        if args.reuse_quick_trajectories is not None:
            quick_prev = json.loads(Path(args.reuse_quick_trajectories).read_text(encoding="utf-8"))
        output["quick_trajectory_runs"] = {}
        for idx, label in enumerate(FIXTURE_FILES, start=1):
            stem = FIXTURE_FILES[label].replace("_feasibility.json", "")
            run_id = f"probe_p{QUICK_TRAJECTORY_PARTICLES}_" + stem
            if quick_prev is not None:
                rec = dict(quick_prev[run_id])
                sps = sorted((jobs_root / run_id / "openmc_xml").glob("statepoint.*.h5"))
                if not sps:
                    raise FileNotFoundError(f"statepoint for reusable trajectory {run_id} not found")
                with h5py.File(sps[-1], "r") as sp:
                    k_gen = [float(v) for v in sp["k_generation"][:]]
                    entropy = [float(v) for v in sp["entropy"][:]]
                completed = int(rec["completed_batches"])
                quick_trajectories[label] = MeasuredRun(
                    record=rec, entropy=entropy[:completed], k_generation=k_gen[:completed]
                )
                output["quick_trajectory_runs"][label] = rec
                continue
            hb.update(
                f"Quick-sizing trajectory {label}",
                f"fixture {idx} of {len(FIXTURE_FILES)}: {QUICK_TRAJECTORY_PARTICLES} particles x "
                f"{TRAJECTORY_BATCHES} batches",
            )
            run = run_measured(
                label,
                jobs_root,
                run_id,
                particles=QUICK_TRAJECTORY_PARTICLES,
                batches=TRAJECTORY_BATCHES,
                inactive=TRAJECTORY_INACTIVE,
                threads=threads,
            )
            quick_trajectories[label] = run
            output["quick_trajectory_runs"][label] = run.record
            print(json.dumps(run.record, default=_json_default), flush=True)

        fits: dict[str, tuple[float, float]] = {}
        rates: dict[str, float] = {}
        for label, run in trajectories.items():
            rec = run.record
            init = float(rec["openmc_initialization_s"] or 0.0)
            sim = float(rec["openmc_simulation_s"] or rec["wall_clock_runtime_s"])
            fits[label] = (init, sim / (rec["completed_batches"] * rec["particles"]))
            rates[label] = float(rec["particles_per_second_active"] or 0.0)
        output["runtime_fits"] = {
            label: {"overhead_s": v[0], "seconds_per_history": v[1]} for label, v in fits.items()
        }

        extra: list[dict[str, Any]] = []
        if args.extra_c_stat_runs is not None:
            prev_extra = json.loads(Path(args.extra_c_stat_runs).read_text(encoding="utf-8"))
            extra = list(prev_extra.get("validation_runs", {}).values())
        derived = derive_preset_budgets(trajectories, quick_trajectories, fits, rates, extra)
        output["derived"] = derived
        print(json.dumps({k: v for k, v in derived.items() if not k.startswith("entropy_profiles")}, default=_json_default, indent=1), flush=True)

        if not args.skip_validation:
            q = derived["quick"]
            q_particles = int(args.quick_validation_particles or q["particles"])
            for idx, label in enumerate(FIXTURE_FILES, start=1):
                hb.update("Quick budget validation", f"fixture {idx} of {len(FIXTURE_FILES)}")
                run_id = "quick_validation_final_" + FIXTURE_FILES[label].replace("_feasibility.json", "")
                run = run_measured(
                    label,
                    jobs_root,
                    run_id,
                    particles=q_particles,
                    batches=int(q["total_batches"]),
                    inactive=int(q["inactive_batches"]),
                    threads=threads,
                )
                output["validation_runs"][label] = run.record
                print(json.dumps(run.record, default=_json_default), flush=True)

    output["started_utc"] = started.isoformat()
    output["finished_utc"] = datetime.now(UTC).isoformat()
    output["measured_at_eastern"] = datetime.now(EASTERN).isoformat()
    output["total_wall_clock_s"] = time.perf_counter() - t_start
    output["heartbeats_written"] = hb.count
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, default=_json_default) + "\n", encoding="utf-8")
    print("total_wall_clock_s", output["total_wall_clock_s"], flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
