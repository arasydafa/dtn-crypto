# tests/test_real_traces.py — Parser and simulator checks on real-world contact data.
# Purpose: Real traces are messier than synthetic ones; these tests run only for the datasets
#          that have been fetched (they are third-party data, not part of the repository).
# Dependencies: pytest, data/*.{gz,zip} (python scripts/fetch_real_traces.py)
# Usage: pytest tests/test_real_traces.py -v

"""Checks against the SocioPatterns datasets (face-to-face contacts, 20 s slots)."""

from __future__ import annotations

import gzip
import os
import zipfile
from itertools import pairwise
from pathlib import Path

import pytest

from run_simulation import main
from simulator.traces import load_contact_trace

DATA_DIR = Path(os.environ.get("DTN_TRACE_DIR", Path(__file__).resolve().parent.parent / "data"))

# file -> (hosts, merged contacts, span in seconds). Counts come from the published datasets.
DATASETS = {
    "ht2009_contact_list.dat.gz": (113, 9865, 212360.0),
    "hospital_lyon_contacts.dat.gz": (75, 14037, None),
    "workplace_InVS_tij.dat.zip": (92, 4592, None),
    "primaryschool.csv.gz": (242, 77521, None),
    "HighSchool2013_proximity_net.csv.gz": (327, 67613, None),
}


def present(name: str) -> bool:
    return (DATA_DIR / name).is_file()


def raw_slots(path: Path) -> set[tuple[float, str, str]]:
    """Independent re-read of the raw file: the set of (slot end, host a, host b)."""
    if path.suffix == ".gz":
        text = gzip.open(path, "rt", encoding="utf-8", errors="replace").read()
    else:
        with zipfile.ZipFile(path) as archive:
            text = archive.read(archive.namelist()[0]).decode("utf-8", errors="replace")
    slots = set()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            a, b = sorted(parts[1:3])
            slots.add((float(parts[0]), a, b))
    return slots


params = [
    pytest.param(
        name,
        marks=pytest.mark.skipif(
            not present(name), reason="not fetched: python scripts/fetch_real_traces.py"
        ),
    )
    for name in DATASETS
]


@pytest.fixture(params=params)
def loaded(request):  # type: ignore[no-untyped-def]
    name = request.param
    return name, load_contact_trace(str(DATA_DIR / name))


def test_every_dataset_is_detected_and_has_the_published_size(loaded) -> None:  # type: ignore[no-untyped-def]
    name, trace = loaded
    hosts, contacts, span = DATASETS[name]
    assert trace.fmt == "snapshots"
    assert (trace.num_nodes, len(trace.entries)) == (hosts, contacts)
    assert trace.skipped == 0
    if span is not None:
        assert trace.span[1] == span


def test_merging_slots_preserves_every_second_of_contact(loaded) -> None:  # type: ignore[no-untyped-def]
    name, trace = loaded
    # Recomputed from the raw file, independently of the parser: slots x 20 s.
    expected = len(raw_slots(DATA_DIR / name)) * 20
    assert sum(e["end"] - e["start"] for e in trace.entries) == expected


def test_no_overlapping_contacts_for_a_pair(loaded) -> None:  # type: ignore[no-untyped-def]
    _, trace = loaded
    by_pair: dict[tuple[str, str], list[tuple[float, float]]] = {}
    for e in trace.entries:
        key = (str(e["node_a"]), str(e["node_b"]))
        by_pair.setdefault(key, []).append((float(e["start"]), float(e["end"])))  # type: ignore[arg-type]
    for spans in by_pair.values():
        spans.sort()
        assert all(a_end < b_start for (_, a_end), (b_start, _) in pairwise(spans))


@pytest.mark.parametrize(
    "name",
    [p for p in DATASETS if present(p)]
    or [pytest.param("none", marks=pytest.mark.skip(reason="no data fetched"))],
)
def test_simulation_runs_on_each_real_trace(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "--contact-trace",
            str(DATA_DIR / name),
            "--duration",
            "3600",
            "--message-rate",
            "1",
            "--output",
            str(tmp_path),
        ]
    )
    assert code == 0
    assert "Delivery ratio" in capsys.readouterr().out
