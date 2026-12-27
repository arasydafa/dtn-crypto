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
from concurrent.futures import ProcessPoolExecutor, as_completed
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


#: Attack counters (see simulator.attacks), reported only when an attack was simulated.
ATTACK_COUNTERS = {
    "blackholed": "blackhole",
    "tampered": "tampered_bundles",
    "tamper_detected": "tamper_detected",
    "tamper_undetected": "tamper_undetected",
    "forged": "forge",
    "forged_detected": "forged_detected",
    "forged_accepted": "forged_accepted",
    "insider_tries": "insider_attempts",
    "breaches": "breach",
    "relay_rejected": "relay_rejected",
    "tamper_stopped": "tamper_stopped_at_relay",
    "forged_stopped": "forged_stopped_at_relay",
    "relay_false_pos": "relay_false_positive",
}


def metric_extractors(
    results: dict[str, list[SimulationMetrics]],
) -> dict[str, Callable[[SimulationMetrics], float]]:
    """The metrics to report: the standard set, plus attack counters when present."""
    extractors = dict(METRIC_EXTRACTORS)
    seen = {key for runs in results.values() for m in runs for key in m.attacks}
    for name, key in ATTACK_COUNTERS.items():
        if key in seen:
            extractors[name] = lambda m, key=key: float(m.attacks.get(key, 0))  # type: ignore[misc]
    return extractors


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


# RSA keys are generated once per process, not per run: they only identify nodes.
_KEY_POOL: list[tuple[Any, Any]] = []


def _run_one(task: tuple[str, int, dict[str, Any], dict[str, Any]]) -> SimulationMetrics:
    """Run one (router, seed) simulation; top level so worker processes can import it."""
    name, seed, params, common = task
    with tempfile.TemporaryDirectory(prefix="dtn-batch-") as scratch:
        engine = SimulationEngine(
            router=create_router(name, **params),
            num_nodes=common["nodes"],
            duration=common["duration"],
            scenario=common["scenario"],
            seed=seed,
            message_rate=common["message_rate"],
            config=common["config"],
            output_path=scratch,
            verbose=False,
            cpabe_backend=common["cpabe_backend"],
            attack=common["attack"],
            attacker_fraction=common["attacker_fraction"],
            rsa_key_pool=_KEY_POOL,
            relay_verify=common["relay_verify"],
            group_bundles=common["group_bundles"],
            crypto_slowdown=common["crypto_slowdown"],
        )
        with contextlib.redirect_stdout(io.StringIO()):
            return engine.run()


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
    attack: str | None = None,
    attacker_fraction: float = 0.2,
    router_params: dict[str, dict[str, Any]] | None = None,
    workers: int = 1,
    relay_verify: bool = False,
    group_bundles: bool = False,
    crypto_slowdown: float = 0.0,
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
        attack: Optional attack name (see :mod:`simulator.attacks`).
        attacker_fraction: Fraction of compromised nodes when ``attack`` is set.
        router_params: Optional per-router constructor options, e.g.
            ``{"prophet": {"aging_interval": 600.0}}``.
        relay_verify: Honest nodes check the source signature on every receipt (see
            ``SimulationEngine``).
        group_bundles: Send group bundles (see ``SimulationEngine``).
        crypto_slowdown: Charge simulated time for cryptography (see ``SimulationEngine``).
        workers: Run this many simulations in parallel processes (default 1: in this
            process). Results are the same either way; ``progress`` is called as runs finish.

    Returns:
        Mapping router name -> list of metrics, one per seed (in seed order).
    """
    seed_list = list(seeds)
    results: dict[str, list[SimulationMetrics]] = {r: [] for r in routers}
    total = len(routers) * len(seed_list)
    common = {
        "scenario": scenario,
        "nodes": nodes,
        "duration": duration,
        "message_rate": message_rate,
        "config": config,
        "cpabe_backend": cpabe_backend,
        "attack": attack,
        "attacker_fraction": attacker_fraction,
        "relay_verify": relay_verify,
        "group_bundles": group_bundles,
        "crypto_slowdown": crypto_slowdown,
    }
    tasks = [
        (name, seed, (router_params or {}).get(name, {}), common)
        for seed in seed_list
        for name in routers
    ]
    done = 0
    by_task: dict[int, SimulationMetrics] = {}
    if workers > 1 and len(tasks) > 1:  # pragma: no cover - exercised by a test with processes
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_run_one, t): k for k, t in enumerate(tasks)}
            for fut in as_completed(futures):
                k = futures[fut]
                by_task[k] = fut.result()
                done += 1
                if progress is not None:
                    progress(tasks[k][0], done, total)
    else:
        for k, t in enumerate(tasks):
            by_task[k] = _run_one(t)
            done += 1
            if progress is not None:
                progress(t[0], done, total)
    for k, t in enumerate(tasks):  # seed order, whatever order the runs finished in
        results[t[0]].append(by_task[k])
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
    extractors = metric_extractors(results)
    return {
        router: {name: summarize(fn(m) for m in runs) for name, fn in extractors.items()}
        for router, runs in results.items()
    }


def format_batch_table(summaries: dict[str, dict[str, Summary]], n_runs: int) -> str:
    """Render summaries as a fixed-width text table (mean ± 95% CI)."""
    metrics = list(next(iter(summaries.values()))) if summaries else []
    width = 20
    lines = [f"Results over {n_runs} seeds (mean ± 95% CI, Student-t)", ""]
    lines.append(f"{'router':<10}" + "".join(f"{m:>{width}}" for m in metrics))
    lines.append("-" * (10 + width * len(metrics)))
    for router, row in summaries.items():
        digits = {"transfers": 1, "encrypt_ms": 2, "decrypt_ms": 2, "avg_latency_s": 1}
        digits.update({name: 1 for name in ATTACK_COUNTERS})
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
    extractors = metric_extractors(results)
    names = list(extractors)

    with open(runs_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["router", "seed", *names])
        for router, runs in results.items():
            for seed, m in zip(seeds, runs, strict=True):
                writer.writerow([router, seed, *(f"{extractors[n](m):.6g}" for n in names)])

    with open(summary_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["router", "metric", "n", "mean", "std", "ci95_halfwidth"])
        for router, row in summarize_batch(results).items():
            for name, s in row.items():
                writer.writerow(
                    [router, name, s.n, f"{s.mean:.6g}", f"{s.std:.6g}", f"{s.ci95:.6g}"]
                )
    return runs_path, summary_path
