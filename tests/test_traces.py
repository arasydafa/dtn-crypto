# tests/test_traces.py — Contact-trace import.
# Purpose: Verifies the ONE, CSV and table parsers, host mapping and CLI integration.
# Dependencies: pytest
# Usage: pytest tests/test_traces.py -v

"""Tests for simulator.traces and --contact-trace."""

from __future__ import annotations

from pathlib import Path

import pytest

from run_simulation import main
from simulator.scenarios import parse_contact_plan
from simulator.traces import load_contact_trace, parse_contact_trace

ONE = """\
# comment
100 CONN a b up
130 CONN b a down
110 CONN a c up
200 CONN a c down
300 CONN b c up
350 MSG ignored line
"""


def test_one_format_pairs_up_and_down() -> None:
    trace = parse_contact_trace(ONE)
    assert trace.fmt == "one"
    got = {(e["node_a"], e["node_b"], e["start"], e["end"]) for e in trace.entries}
    # Times are normalised to the first contact (t=100). The b-c link is still up at the
    # last CONN event (t=300), so it has zero length and is skipped; the MSG line is ignored.
    assert got == {("node-0", "node-1", 0.0, 30.0), ("node-0", "node-2", 10.0, 100.0)}
    assert trace.skipped == 1
    assert trace.num_nodes == 3 and trace.hosts == {"a": "node-0", "b": "node-1", "c": "node-2"}


def test_one_format_unclosed_contact_ends_at_last_event() -> None:
    trace = parse_contact_trace("10 CONN a b up\n50 CONN c d up\n90 CONN c d down\n")
    ab = next(e for e in trace.entries if e["node_a"] == "node-0")
    assert (ab["start"], ab["end"]) == (0.0, 80.0)  # closed at the last timestamp (90) - 10


def test_csv_with_and_without_header() -> None:
    with_header = parse_contact_trace(
        "id1,id2,start,end,bandwidth_bps,delay_s\n7,3,0,60,5000,2.5\n3,9,100,160,,\n"
    )
    assert with_header.fmt == "csv"
    assert with_header.hosts == {"3": "node-0", "7": "node-1", "9": "node-2"}  # numeric sort
    assert (
        with_header.entries[0]["bandwidth_bps"] == 5000 and with_header.entries[0]["delay_s"] == 2.5
    )
    assert "bandwidth_bps" not in with_header.entries[1]
    bare = parse_contact_trace("x,y,10,20\ny,z,30,40\n", fmt="csv")
    assert len(bare.entries) == 2 and bare.entries[0]["start"] == 0.0


def test_table_format_ignores_extra_columns() -> None:
    trace = parse_contact_trace("1 2 1000 1060 3 120\n2 3 2000 2100 1 0\n")
    assert trace.fmt == "table"
    assert [(e["start"], e["end"]) for e in trace.entries] == [(0.0, 60.0), (1000.0, 1100.0)]


def test_scale_and_normalize() -> None:
    ms = parse_contact_trace("a b 5000 65000\n", fmt="table", scale=0.001, normalize=False)
    assert (ms.entries[0]["start"], ms.entries[0]["end"]) == (5.0, 65.0)
    shifted = parse_contact_trace("a b 5000 65000\n", fmt="table", scale=0.001)
    assert shifted.entries[0]["start"] == 0.0 and shifted.span == (0.0, 60.0)


def test_unusable_rows_are_skipped_and_counted() -> None:
    trace = parse_contact_trace("a b 10 20\na a 30 40\na b 50 50\nb c 60 40\n", fmt="table")
    assert len(trace.entries) == 1 and trace.skipped == 3


@pytest.mark.parametrize(
    ("text", "fmt"),
    [
        ("", "auto"),
        ("# only comments\n", "auto"),
        ("a b notanumber 5\n", "table"),
        ("a b 1\n", "table"),
        ("1 CONN a b sideways\n", "one"),
        ("id1,id2,begin\n1,2,3\n", "csv"),
        ("a a 5 5\n", "table"),  # nothing usable
        ("a b 1 2\n", "nope"),
    ],
)
def test_malformed_traces_raise(text: str, fmt: str) -> None:
    with pytest.raises(ValueError):
        parse_contact_trace(text, fmt=fmt)


def test_scale_must_be_positive() -> None:
    with pytest.raises(ValueError):
        parse_contact_trace("a b 1 2\n", fmt="table", scale=0)


def test_entries_are_a_valid_contact_plan() -> None:
    trace = parse_contact_trace(ONE)
    contacts = parse_contact_plan(trace.entries, trace.num_nodes, duration=1000)
    assert len(contacts) == len(trace.entries)


def test_bundled_sample_trace() -> None:
    trace = load_contact_trace("scenarios/sample_trace_one.txt")
    assert trace.fmt == "one" and trace.num_nodes == 8 and len(trace.entries) > 50
    assert 0.0 <= trace.span[0] < 200 and trace.span[1] <= 7200


def test_cli_runs_on_a_trace(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "--contact-trace", "scenarios/sample_trace_one.txt",
            "--duration", "3600", "--message-rate", "2",
            "--output", str(tmp_path),
        ]
    )  # fmt: skip
    captured = capsys.readouterr()
    assert code == 0
    assert "Loaded" in captured.err and "8 hosts" in captured.err
    assert "Delivery ratio" in captured.out


def test_cli_trace_works_with_batch_and_rejects_conflicts(tmp_path: Path) -> None:
    base = ["--contact-trace", "scenarios/sample_trace_one.txt", "--duration", "1800"]
    assert main([*base, "--compare", "--runs", "2", "--output", str(tmp_path)]) == 0
    plan = tmp_path / "plan.json"
    plan.write_text('[{"node_a":"node-0","node_b":"node-1","start":0,"end":5}]')
    assert main([*base, "--contact-plan", str(plan), "--output", str(tmp_path)]) == 1
    assert main(["--contact-trace", str(tmp_path / "missing.txt")]) == 1


# --- "snapshots" format (SocioPatterns style: one row per time slot) ---------------------------

SNAPSHOTS = """\
20 7 3
40 3 7
60 7 3
100 3 7
20 5 3
"""


def test_snapshots_are_detected_and_consecutive_slots_merge() -> None:
    trace = parse_contact_trace(SNAPSHOTS, normalize=False)
    assert trace.fmt == "snapshots"
    got = sorted((e["node_a"], e["node_b"], e["start"], e["end"]) for e in trace.entries)
    # hosts 3,5,7 -> node-0,1,2. Pair 3-7: slots 20,40,60 -> [0,60]; slot 100 -> [80,100]. Pair 3-5: slot 20.
    assert got == [
        ("node-0", "node-1", 0.0, 20.0),
        ("node-0", "node-2", 0.0, 60.0),
        ("node-0", "node-2", 80.0, 100.0),
    ]


def test_snapshots_pair_order_does_not_matter_and_duplicates_collapse() -> None:
    trace = parse_contact_trace("20 1 2\n20 2 1\n40 1 2\n", fmt="snapshots", normalize=False)
    assert [(e["start"], e["end"]) for e in trace.entries] == [(0.0, 40.0)]


def test_snapshots_resolution_and_forced_format_with_extra_columns() -> None:
    # SocioPatterns files such as the primary-school data have extra class columns.
    text = "300 10 11 1A 1A\n600 10 11 1A 1A\n1500 10 11 1A 1A\n"
    trace = parse_contact_trace(text, fmt="snapshots", resolution=300, normalize=False)
    assert [(e["start"], e["end"]) for e in trace.entries] == [(0.0, 600.0), (1200.0, 1500.0)]
    with pytest.raises(ValueError):
        parse_contact_trace(text, fmt="snapshots", resolution=0)


def test_snapshots_total_contact_time_equals_slots_times_resolution() -> None:
    rows = [(t, a, b) for t in range(20, 400, 20) for a, b in ((1, 2), (2, 3)) if (t // 20 + a) % 3]
    text = "\n".join(f"{t} {a} {b}" for t, a, b in rows)
    trace = parse_contact_trace(text, normalize=False)
    assert sum(e["end"] - e["start"] for e in trace.entries) == len(rows) * 20


def test_gzip_files_are_read_transparently(tmp_path: Path) -> None:
    import gzip

    path = tmp_path / "trace.dat.gz"
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.write(SNAPSHOTS)
    assert load_contact_trace(str(path)).fmt == "snapshots"


# --- SocioPatterns variants: labelled extra columns and zip archives ------------------------


def test_labelled_extra_columns_are_detected_as_snapshots() -> None:
    text = "31220 1426 1488 3B 3B\n31240 1426 1488 3B 3B\n31300 1426 1500 3B 4A\n"
    trace = parse_contact_trace(text, normalize=False)
    assert trace.fmt == "snapshots"
    assert sorted((e["start"], e["end"]) for e in trace.entries) == [
        (31200.0, 31240.0),
        (31280.0, 31300.0),
    ]


def test_a_numeric_four_column_row_is_still_a_table() -> None:
    assert parse_contact_trace("1 2 10 20\n", normalize=False).fmt == "table"


def test_numeric_extra_columns_need_the_format_to_be_forced() -> None:
    text = "20 1 2 7 9\n40 1 2 7 9\n"
    assert parse_contact_trace(text, normalize=False).fmt == "table"  # ambiguous: read as a table
    forced = parse_contact_trace(text, fmt="snapshots", normalize=False)
    assert [(e["start"], e["end"]) for e in forced.entries] == [(0.0, 40.0)]


def test_zip_archives_are_read(tmp_path: Path) -> None:
    import zipfile

    path = tmp_path / "trace.dat.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("tij.dat", SNAPSHOTS)
    assert load_contact_trace(str(path)).fmt == "snapshots"
    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w"):
        pass
    with pytest.raises(ValueError, match="no files"):
        load_contact_trace(str(empty))


def test_undecodable_bytes_do_not_crash_the_loader(tmp_path: Path) -> None:
    path = tmp_path / "odd.txt"
    path.write_bytes(b"20 1 2\n40 1 2\n# caf\xe9 comment\n")
    assert load_contact_trace(str(path)).fmt == "snapshots"
