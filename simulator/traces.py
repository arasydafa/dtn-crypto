# simulator/traces.py — Import real contact traces as contact plans.
# Purpose: Turns mobility/contact datasets (ONE connectivity events, contact tables) into the
#          simulator's contact-plan format so routing can be evaluated on real encounters.
# Dependencies: none
# Usage: trace = load_contact_trace("haggle.txt"); config["contact_plan"] = trace.entries

"""Contact-trace import.

Supported formats (``fmt="auto"`` detects them):

* ``one`` — connectivity events as written by the ONE simulator and many
  trace converters: ``<time> CONN <host_a> <host_b> up|down``.
* ``csv`` — comma-separated contacts. With a header row, columns are found by
  name (``node_a``/``a``/``src``/``id1``, ``node_b``/``b``/``dst``/``id2``,
  ``start``/``begin``, ``end``/``stop``, optional ``bandwidth_bps`` and
  ``delay_s``). Without a header the order is ``node_a, node_b, start, end``.
* ``table`` — whitespace-separated rows ``node_a node_b start end [extra...]``,
  as in the Haggle/Infocom/CRAWDAD contact tables. Extra columns are ignored.
* ``snapshots`` — one row per *time slot*: ``t node_a node_b [extra...]`` means the
  two nodes were in contact during the slot of ``resolution`` seconds that ends at
  ``t`` (SocioPatterns face-to-face datasets use 20 s). Consecutive slots of the same
  pair are merged into one contact. Detected automatically for 3-column files and for
  files whose fourth column is a label (``t a b class_a class_b``); force it with
  ``fmt="snapshots"`` when the extra columns are numeric.

Host ids may be any tokens; they are mapped to ``node-0`` .. ``node-<n-1>`` in
sorted order (numerically when every id is an integer), so the mapping is
reproducible. Times are multiplied by ``scale`` (e.g. ``0.001`` for
milliseconds) and, by default, shifted so the first contact starts at 0.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Any

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "node_a": ("node_a", "a", "src", "from", "id1", "host1", "node1"),
    "node_b": ("node_b", "b", "dst", "to", "id2", "host2", "node2"),
    "start": ("start", "begin", "t_start", "start_time", "up"),
    "end": ("end", "stop", "t_end", "end_time", "down"),
    "bandwidth_bps": ("bandwidth_bps", "bandwidth", "rate_bps"),
    "delay_s": ("delay_s", "delay", "latency_s"),
}
FORMATS = ("auto", "one", "csv", "table", "snapshots")


@dataclass
class ContactTrace:
    """A parsed trace, ready to use as ``config["contact_plan"]``.

    Attributes:
        entries: Contact-plan entries (``node_a``, ``node_b``, ``start``, ``end``).
        hosts: Mapping from the trace's host ids to simulator node ids.
        fmt: The detected format.
        span: ``(first_start, last_end)`` in seconds after normalization.
        skipped: Number of zero-length or inverted contacts that were dropped.
    """

    entries: list[dict[str, object]]
    hosts: dict[str, str]
    fmt: str
    span: tuple[float, float]
    skipped: int = 0
    _raw: list[tuple[str, str, float, float, float | None, float | None]] = field(
        default_factory=list, repr=False
    )

    @property
    def num_nodes(self) -> int:
        """Number of distinct hosts in the trace."""
        return len(self.hosts)


def _is_number(token: str) -> bool:
    try:
        float(token)
    except ValueError:
        return False
    return True


def _detect(first: str) -> str:
    tokens = first.split()
    if len(tokens) >= 5 and tokens[1].upper() == "CONN":
        return "one"
    if "," in first:
        return "csv"
    if len(tokens) == 3:
        return "snapshots"  # "t a b": a table needs at least four columns
    if len(tokens) >= 4 and not _is_number(tokens[3]):
        # "t a b class_a class_b": a table's fourth column is an end time, so a label means
        # per-slot rows with extra columns (SocioPatterns school/hospital/office files).
        return "snapshots"
    return "table"


def _to_float(token: str, line_no: int, what: str) -> float:
    try:
        return float(token)
    except ValueError as exc:
        raise ValueError(f"line {line_no}: invalid {what} {token!r}") from exc


def _parse_one(lines: list[tuple[int, str]]) -> list[tuple[str, str, float, float, None, None]]:
    open_at: dict[frozenset[str], float] = {}
    contacts: list[tuple[str, str, float, float, None, None]] = []
    last_time = 0.0
    for line_no, line in lines:
        tokens = line.split()
        if len(tokens) < 5 or tokens[1].upper() != "CONN":
            continue  # other ONE event types (message events, ...) are ignored
        time = _to_float(tokens[0], line_no, "time")
        a, b, state = tokens[2], tokens[3], tokens[4].lower()
        if state not in ("up", "down"):
            raise ValueError(
                f"line {line_no}: connectivity state must be up or down, got {state!r}"
            )
        last_time = max(last_time, time)
        key = frozenset((a, b))
        if len(key) != 2:
            raise ValueError(f"line {line_no}: host {a!r} connected to itself")
        if state == "up":
            open_at.setdefault(key, time)
        elif key in open_at:
            lo, hi = sorted(key)  # canonical order, independent of which side logged 'down'
            contacts.append((lo, hi, open_at.pop(key), time, None, None))
    for key, start in open_at.items():  # still up when the trace ends
        a, b = sorted(key)
        contacts.append((a, b, start, last_time, None, None))
    return contacts


def _parse_csv(
    lines: list[tuple[int, str]],
) -> list[tuple[str, str, float, float, float | None, float | None]]:
    rows = [(n, next(csv.reader([ln]))) for n, ln in lines]
    columns = {"node_a": 0, "node_b": 1, "start": 2, "end": 3}
    first_no, first = rows[0]
    try:
        float(first[2])
        has_header = False
    except (ValueError, IndexError):
        has_header = True
    if has_header:
        names = [c.strip().lower() for c in first]
        columns = {}
        for key, aliases in _HEADER_ALIASES.items():
            for alias in aliases:
                if alias in names:
                    columns[key] = names.index(alias)
                    break
        missing = {"node_a", "node_b", "start", "end"} - columns.keys()
        if missing:
            raise ValueError(f"line {first_no}: CSV header lacks columns {sorted(missing)}")
        rows = rows[1:]
    contacts = []
    for line_no, cells in rows:
        try:
            bw = cells[columns["bandwidth_bps"]] if "bandwidth_bps" in columns else ""
            dl = cells[columns["delay_s"]] if "delay_s" in columns else ""
            contacts.append(
                (
                    cells[columns["node_a"]].strip(),
                    cells[columns["node_b"]].strip(),
                    _to_float(cells[columns["start"]], line_no, "start"),
                    _to_float(cells[columns["end"]], line_no, "end"),
                    _to_float(bw, line_no, "bandwidth") if bw.strip() else None,
                    _to_float(dl, line_no, "delay") if dl.strip() else None,
                )
            )
        except IndexError as exc:
            raise ValueError(f"line {line_no}: too few columns") from exc
    return contacts


def _parse_table(lines: list[tuple[int, str]]) -> list[tuple[str, str, float, float, None, None]]:
    contacts = []
    for line_no, line in lines:
        tokens = line.split()
        if len(tokens) < 4:
            raise ValueError(f"line {line_no}: expected 'node_a node_b start end'")
        contacts.append(
            (
                tokens[0],
                tokens[1],
                _to_float(tokens[2], line_no, "start"),
                _to_float(tokens[3], line_no, "end"),
                None,
                None,
            )
        )
    return contacts


def _parse_snapshots(
    lines: list[tuple[int, str]], resolution: float
) -> list[tuple[str, str, float, float, None, None]]:
    """Merge per-slot ``t a b`` rows into contacts (slot ``t`` covers ``[t - resolution, t]``)."""
    if resolution <= 0:
        raise ValueError("resolution must be positive")
    slots: dict[tuple[str, str], set[float]] = {}
    for line_no, line in lines:
        tokens = line.split()
        if len(tokens) < 3:
            raise ValueError(f"line {line_no}: expected 't node_a node_b'")
        t = _to_float(tokens[0], line_no, "time")
        a, b = sorted((tokens[1], tokens[2]))
        slots.setdefault((a, b), set()).add(t)

    contacts: list[tuple[str, str, float, float, None, None]] = []
    for (a, b), times in slots.items():
        ordered = sorted(times)
        start, end = ordered[0] - resolution, ordered[0]
        for t in ordered[1:]:
            if t - resolution <= end + 1e-9:  # this slot starts where the last one ended
                end = t
            else:
                contacts.append((a, b, start, end, None, None))
                start, end = t - resolution, t
        contacts.append((a, b, start, end, None, None))
    return contacts


def parse_contact_trace(
    text: str,
    fmt: str = "auto",
    scale: float = 1.0,
    normalize: bool = True,
    resolution: float = 20.0,
) -> ContactTrace:
    """Parse a contact trace.

    Args:
        text: The trace file contents.
        fmt: ``auto``, ``one``, ``csv`` or ``table``.
        scale: Multiplier converting the trace's time unit to seconds.
        normalize: Shift times so the first contact starts at 0.
        resolution: Slot length in the trace's own time unit for the ``snapshots``
            format (SocioPatterns: 20).

    Returns:
        The parsed trace.

    Raises:
        ValueError: If the format is unknown, the trace is empty or malformed.
    """
    if fmt not in FORMATS:
        raise ValueError(f"Unknown trace format '{fmt}'. Available: {', '.join(FORMATS)}")
    if scale <= 0:
        raise ValueError("scale must be positive")
    lines = [
        (n, ln.strip())
        for n, ln in enumerate(io.StringIO(text), start=1)
        if ln.strip() and not ln.lstrip().startswith(("#", "//"))
    ]
    if not lines:
        raise ValueError("trace contains no contacts")
    detected = _detect(lines[0][1]) if fmt == "auto" else fmt
    raw: list[Any]
    if detected == "snapshots":
        raw = _parse_snapshots(lines, resolution)
    else:
        parsers: dict[str, Any] = {"one": _parse_one, "csv": _parse_csv, "table": _parse_table}
        raw = parsers[detected](lines)

    skipped = 0
    kept = []
    for a, b, start, end, bw, dl in raw:
        if a == b or end <= start:
            skipped += 1
            continue
        kept.append((a, b, start * scale, end * scale, bw, dl))
    if not kept:
        raise ValueError("trace contains no usable contacts")

    ids = {h for c in kept for h in c[:2]}
    ordered = sorted(ids, key=int) if all(h.lstrip("-").isdigit() for h in ids) else sorted(ids)
    hosts = {h: f"node-{i}" for i, h in enumerate(ordered)}
    offset = min(c[2] for c in kept) if normalize else 0.0
    entries: list[dict[str, object]] = []
    for a, b, start, end, bw, dl in sorted(kept, key=lambda c: (c[2], c[0], c[1])):
        entry: dict[str, object] = {
            "node_a": hosts[a],
            "node_b": hosts[b],
            "start": round(start - offset, 6),
            "end": round(end - offset, 6),
        }
        if bw is not None:
            entry["bandwidth_bps"] = bw
        if dl is not None:
            entry["delay_s"] = dl
        entries.append(entry)
    span = (float(entries[0]["start"]), max(float(e["end"]) for e in entries))  # type: ignore[arg-type]
    return ContactTrace(entries, hosts, detected, span, skipped)


def load_contact_trace(
    path: str,
    fmt: str = "auto",
    scale: float = 1.0,
    normalize: bool = True,
    resolution: float = 20.0,
) -> ContactTrace:
    """Read and parse a contact-trace file (see :func:`parse_contact_trace`).

    Files ending in ``.gz`` are decompressed transparently, and ``.zip`` archives are read
    through their first data file.
    """
    if path.endswith(".gz"):
        import gzip

        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
            text = f.read()
    elif path.endswith(".zip"):
        import zipfile

        with zipfile.ZipFile(path) as archive:
            members = [n for n in archive.namelist() if not n.endswith("/")]
            if not members:
                raise ValueError(f"{path} contains no files")
            text = archive.read(members[0]).decode("utf-8", errors="replace")
    else:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    return parse_contact_trace(
        text, fmt=fmt, scale=scale, normalize=normalize, resolution=resolution
    )
