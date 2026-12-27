# tests/test_batch.py — Tests for the multi-seed batch runner.
# Purpose: Verifies the statistics, pairing and CLI of the batch mode.
# Dependencies: pytest
# Usage: pytest tests/test_batch.py -v

"""Tests for simulator.batch and the --runs CLI mode."""

from __future__ import annotations

import csv
import math
from pathlib import Path

import pytest

from run_simulation import main
from simulator.batch import (
    METRIC_EXTRACTORS,
    export_batch_csv,
    run_batch,
    summarize,
    summarize_batch,
    t_critical_95,
)


def test_t_critical_values() -> None:
    assert t_critical_95(1) == pytest.approx(12.706)
    assert t_critical_95(9) == pytest.approx(2.262)  # n = 10 runs, not 1.96
    assert t_critical_95(30) == pytest.approx(2.042)
    assert t_critical_95(500) == pytest.approx(1.96)
    with pytest.raises(ValueError):
        t_critical_95(0)


def test_summarize_known_sample() -> None:
    s = summarize([1.0, 2.0, 3.0, 4.0, 5.0])
    assert s.n == 5
    assert s.mean == pytest.approx(3.0)
    assert s.std == pytest.approx(math.sqrt(2.5))
    assert s.ci95 == pytest.approx(2.776 * math.sqrt(2.5) / math.sqrt(5))


def test_summarize_edge_cases() -> None:
    assert summarize([]).n == 0
    single = summarize([0.5])
    assert single.mean == 0.5 and math.isnan(single.ci95)
    assert summarize([1.0, math.nan, 3.0]).n == 2  # undefined values are ignored
    assert summarize([]).format() == "n/a"
    assert "±" in summarize([1.0, 2.0]).format()


def test_runs_are_paired_and_reproducible() -> None:
    kwargs = {"scenario": "disaster", "seeds": [1, 2], "nodes": 5, "duration": 600}
    a = run_batch(["epidemic", "spray"], **kwargs)  # type: ignore[arg-type]
    b = run_batch(["epidemic", "spray"], **kwargs)  # type: ignore[arg-type]
    for router in a:
        assert [m.total_bundles for m in a[router]] == [m.total_bundles for m in b[router]]
        assert [m.delivered_bundles for m in a[router]] == [m.delivered_bundles for m in b[router]]
    # Paired design: same seed => same workload for every router.
    assert [m.total_bundles for m in a["epidemic"]] == [m.total_bundles for m in a["spray"]]
    assert set(summarize_batch(a)["epidemic"]) == set(METRIC_EXTRACTORS)


def test_export_csv(tmp_path: Path) -> None:
    results = run_batch(["epidemic"], "disaster", [1, 2], nodes=5, duration=600)
    runs_csv, summary_csv = export_batch_csv(results, [1, 2], str(tmp_path), "disaster")
    rows = list(csv.DictReader(open(runs_csv, encoding="utf-8")))
    assert [r["seed"] for r in rows] == ["1", "2"]
    summary = list(csv.DictReader(open(summary_csv, encoding="utf-8")))
    assert {r["metric"] for r in summary} == set(METRIC_EXTRACTORS)


def test_cli_runs_mode(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        ["--compare", "--runs", "2", "--nodes", "5", "--duration", "600", "--output", str(tmp_path)]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "mean ± 95% CI" in out and "epidemic" in out and "spray" in out
    assert (tmp_path / "batch_disaster_summary.csv").is_file()


def test_cli_rejects_zero_runs() -> None:
    assert main(["--runs", "0"]) == 1


def test_parallel_batch_gives_the_same_results_in_the_same_order() -> None:
    kwargs = {"nodes": 6, "duration": 300, "message_rate": 1.0}
    seeds = [1, 2, 3]
    seq = run_batch(["epidemic", "spray"], "disaster", seeds, **kwargs)
    par = run_batch(["epidemic", "spray"], "disaster", seeds, workers=2, **kwargs)
    for name in seq:
        key = lambda m: (m.delivered_bundles, m.total_bundles, m.total_transfers)  # noqa: E731
        assert [key(m) for m in seq[name]] == [key(m) for m in par[name]]
