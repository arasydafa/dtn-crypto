# tests/test_real_traces.py — Parser and simulator checks on real-world contact data.
# Purpose: Real traces are messier than synthetic ones; these tests run only when the
#          third-party dataset has been fetched (it is not part of the repository).
# Dependencies: pytest, data/ht2009_contact_list.dat.gz (python scripts/fetch_real_traces.py)
# Usage: pytest tests/test_real_traces.py -v

"""Checks against the SocioPatterns Hypertext 2009 contact list (113 hosts, 20,818 slots)."""

from __future__ import annotations

import os
from itertools import pairwise
from pathlib import Path

import pytest

from run_simulation import main
from simulator.traces import load_contact_trace

DATA = Path(
    os.environ.get(
        "DTN_TRACE_SOCIOPATTERNS",
        Path(__file__).resolve().parent.parent / "data" / "ht2009_contact_list.dat.gz",
    )
)

pytestmark = pytest.mark.skipif(
    not DATA.is_file(), reason="real trace not fetched (python scripts/fetch_real_traces.py)"
)


@pytest.fixture(scope="module")
def trace():  # type: ignore[no-untyped-def]
    return load_contact_trace(str(DATA))


def test_known_properties_of_the_dataset(trace) -> None:  # type: ignore[no-untyped-def]
    assert trace.fmt == "snapshots"
    assert trace.num_nodes == 113
    assert len(trace.entries) == 9865
    assert trace.skipped == 0
    assert trace.span == (0.0, 212360.0)


def test_merging_slots_preserves_every_second_of_contact(trace) -> None:  # type: ignore[no-untyped-def]
    # 20,818 rows of 20 s each; none overlap, so merging must neither lose nor invent time.
    assert sum(e["end"] - e["start"] for e in trace.entries) == 20818 * 20


def test_no_overlapping_contacts_for_a_pair(trace) -> None:  # type: ignore[no-untyped-def]
    by_pair: dict[tuple[str, str], list[tuple[float, float]]] = {}
    for e in trace.entries:
        by_pair.setdefault((str(e["node_a"]), str(e["node_b"])), []).append(
            (float(e["start"]), float(e["end"]))
        )  # type: ignore[arg-type]
    for spans in by_pair.values():
        spans.sort()
        assert all(a_end < b_start for (_, a_end), (b_start, _) in pairwise(spans))


def test_simulation_runs_on_the_real_trace(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "--contact-trace",
            str(DATA),
            "--duration",
            "7200",
            "--message-rate",
            "1",
            "--output",
            str(tmp_path),
        ]
    )
    assert code == 0
    assert "Delivery ratio" in capsys.readouterr().out
