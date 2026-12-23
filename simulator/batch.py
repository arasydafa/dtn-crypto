# simulator/batch.py — Multi-seed batch runner with confidence intervals.
# Purpose: Runs router/scenario combinations over many seeds and summarises
#          each metric as mean +/- 95% CI, so results are statistically meaningful.
# Dependencies: simulator.engine
# Usage: results = run_batch(["epidemic", "spray"], "disaster", seeds=range(1, 11))

"""Batch experiments: repeat simulations over seeds and summarise the results.

Contact schedules and message workloads depend only on the seed, not on the
router, so using the same seeds for every router gives a *paired* comparison.
"""

from __future__ import annotations

import contextlib
import csv
import io
import math
import os
import statistics
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from simulator.engine import SimulationEngine, create_router
from simulator.metrics import SimulationMetrics

# Two-sided 95% Student-t critical values, indexed by degrees of freedom.
_T_95 = {
    1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306,
    9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131,
    16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074,
    23: 2.069, 24: 2.064, 25: 2.060, 26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045,
    30: 2.042,
}  # fmt: skip

#: Metrics summarised per router: name -> extractor.
METRIC_EXTRACTORS: dict[str, Callable[[SimulationMetrics], float]] = {
    "delivery_ratio": lambda m: m.delivery_ratio,
    "avg_latency_s": lambda m: m.avg_latency_seconds,
    "drop_rate": lambda m: m.bundle_drop_rate,
    "transfers": lambda m: float(m.total_transfers),
    # Standard DTN overhead ratio: extra copies sent per delivered bundle.
    "overhead_ratio": lambda m: (
        (m.total_transfers - m.delivered_bundles) / m.delivered_bundles
        if m.delivered_bundles
        else math.nan
    ),
    "encrypt_ms": lambda m: m.avg_encrypt_overhead_ms,
    "decrypt_ms": lambda m: m.avg_decrypt_overhead_ms,
}


def t_critical_95(df: int) -> float:
    """Two-sided 95% Student-t critical value for ``df`` degrees of freedom.

    Args:
        df: Degrees of freedom (n - 1), at least 1.

    Returns:
        The critical value; the normal approximation 1.96 beyond df=30.
    """
    if df < 1:
        raise ValueError("df must be >= 1")
    return _T_95.get(df, 1.96 if df > 30 else _T_95[30])


@dataclass(frozen=True)
class Summary:
    """Mean and 95% confidence interval of one metric over several runs.

    Attributes:
        n: Number of runs with a defined value.
        mean: Sample mean (nan if n == 0).
        std: Sample standard deviation (0 if n < 2).
        ci95: Half-width of the 95% CI of the mean (nan if n < 2).
    """

    n: int
    mean: float
    std: float
    ci95: float

    def format(self, digits: int = 3) -> str:
        """Render as ``mean ± ci`` (just the mean when no CI is defined)."""
        if self.n == 0:
            return "n/a"
        if math.isnan(self.ci95):
            return f"{self.mean:.{digits}f}"
        return f"{self.mean:.{digits}f} ± {self.ci95:.{digits}f}"


def summarize(values: Iterable[float]) -> Summary:
    """Summarise samples as mean, standard deviation and 95% CI (Student-t).

    Undefined samples (nan) are ignored.

    Args:
        values: The per-run values.

    Returns:
        A Summary.
    """
    xs = [v for v in values if not math.isnan(v)]
    n = len(xs)
    if n == 0:
        return Summary(0, math.nan, 0.0, math.nan)
    mean = statistics.fmean(xs)
    if n == 1:
        return Summary(1, mean, 0.0, math.nan)
    std = statistics.stdev(xs)
    return Summary(n, mean, std, t_critical_95(n - 1) * std / math.sqrt(n))


def run_batch(
    routers: list[str],
    scenario: str,
    seeds: Iterable[int],
    nodes: int = 10,
    duration: int = 3600,
    message_rate: float = 1.0,
    config: dict[str, Any] | None = None,
    progress: Callable[[str, int, int], None] | None = None,
    cpabe_backend: str = "simulated",
) -> dict[str, list[SimulationMetrics]]:
    """Run every router on every seed.

    Args:
        routers: Router names (``epidemic``, ``prophet``, ``spray``).
        scenario: Scenario preset name.
        seeds: Seeds to run; the same seeds are used for each router.
        nodes: Number of nodes.
        duration: Simulated seconds per run.
        message_rate: Messages per minute.
        config: Optional custom config dict (overrides the scenario).
        progress: Optional callback ``(router, done, total)`` after each run.
        cpabe_backend: ``"simulated"`` or ``"bsw07"`` (real, slow).

    Returns:
        Mapping router name -> list of metrics, one per seed (in seed order).
    """
    seed_list = list(seeds)
    results: dict[str, list[SimulationMetrics]] = {r: [] for r in routers}
    total = len(routers) * len(seed_list)
    done = 0
    with tempfile.TemporaryDirectory(prefix="dtn-batch-") as scratch:
        for seed in seed_list:
            for name in routers:
                engine = SimulationEngine(
                    router=create_router(name),
                    num_nodes=nodes,
                    duration=duration,
                    scenario=scenario,
                    seed=seed,
                    message_rate=message_rate,
                    config=config,
                    output_path=scratch,
                    verbose=False,
                    cpabe_backend=cpabe_backend,
                )
                with contextlib.redirect_stdout(io.StringIO()):
                    results[name].append(engine.run())
                done += 1
                if progress is not None:
                    progress(name, done, total)
    return results


def summarize_batch(
    results: dict[str, list[SimulationMetrics]],
) -> dict[str, dict[str, Summary]]:
    """Summarise every metric for every router.

    Args:
        results: Output of :func:`run_batch`.

    Returns:
        Mapping router -> metric name -> Summary.
    """
    return {
        router: {name: summarize(fn(m) for m in runs) for name, fn in METRIC_EXTRACTORS.items()}
        for router, runs in results.items()
    }


def format_batch_table(summaries: dict[str, dict[str, Summary]], n_runs: int) -> str:
    """Render summaries as a fixed-width text table (mean ± 95% CI)."""
    metrics = list(METRIC_EXTRACTORS)
    width = 20
    lines = [f"Results over {n_runs} seeds (mean ± 95% CI, Student-t)", ""]
    lines.append(f"{'router':<10}" + "".join(f"{m:>{width}}" for m in metrics))
    lines.append("-" * (10 + width * len(metrics)))
    for router, row in summaries.items():
        digits = {"transfers": 1, "encrypt_ms": 2, "decrypt_ms": 2, "avg_latency_s": 1}
        cells = "".join(f"{row[m].format(digits.get(m, 3)):>{width}}" for m in metrics)
        lines.append(f"{router:<10}{cells}")
    return "\n".join(lines)


def export_batch_csv(
    results: dict[str, list[SimulationMetrics]],
    seeds: list[int],
    output_dir: str,
    scenario: str,
) -> tuple[str, str]:
    """Write per-run and summary CSV files.

    Args:
        results: Output of :func:`run_batch`.
        seeds: The seeds that were run, in order.
        output_dir: Directory to write to.
        scenario: Scenario name (used in file names).

    Returns:
        ``(runs_csv_path, summary_csv_path)``.
    """
    os.makedirs(output_dir, exist_ok=True)
    runs_path = os.path.join(output_dir, f"batch_{scenario}_runs.csv")
    summary_path = os.path.join(output_dir, f"batch_{scenario}_summary.csv")
    names = list(METRIC_EXTRACTORS)

    with open(runs_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["router", "seed", *names])
        for router, runs in results.items():
            for seed, m in zip(seeds, runs, strict=True):
                writer.writerow([router, seed, *(f"{METRIC_EXTRACTORS[n](m):.6g}" for n in names)])

    with open(summary_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["router", "metric", "n", "mean", "std", "ci95_halfwidth"])
        for router, row in summarize_batch(results).items():
            for name, s in row.items():
                writer.writerow(
                    [router, name, s.n, f"{s.mean:.6g}", f"{s.std:.6g}", f"{s.ci95:.6g}"]
                )
    return runs_path, summary_path
