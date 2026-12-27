"""Group bundles in the simulator: reach, who reads, attacks, and what stays unchanged."""

from __future__ import annotations

from itertools import combinations
from pathlib import Path
from typing import Any

import pytest

from simulator.engine import SimulationEngine
from tests.test_simulator import _plan_engine

NODES = 8
# Everyone meets everyone in turn, several rounds: a group bundle can spread.
PLAN = [
    {
        "node_a": f"node-{a}",
        "node_b": f"node-{b}",
        "start": 40 * k + 3 * i,
        "end": 40 * k + 3 * i + 12,
    }
    for k in range(10)
    for i, (a, b) in enumerate(combinations(range(NODES), 2))
]


def run(tmp_path: Path, **kwargs: Any) -> SimulationEngine:
    engine = _plan_engine(
        tmp_path, PLAN, nodes=NODES, message_rate=3.0, group_bundles=True, **kwargs
    )
    engine.run()
    return engine


def test_eligible_nodes_read_and_nobody_else_does(tmp_path: Path) -> None:
    engine = run(tmp_path)
    group = [b for b in engine._all_bundles.values() if b.mode == "group"]
    assert group
    for b in group:
        assert set(b.readers) <= set(b.eligible)
        assert all(t >= b.creation_time for t in b.readers.values())
    m = engine._metrics.compute_metrics()
    assert m.group["eligible_reached"] > 0
    assert 0 < m.group["reach_ratio"] <= 1
    assert m.total_bundles == 0 and m.delivery_ratio == 0  # not mixed into the unicast family


def test_group_bundles_need_a_router_that_does_not_route_to_a_node(tmp_path: Path) -> None:
    for router in ("prophet", "cgr"):
        with pytest.raises(ValueError, match="epidemic or spray"):
            _plan_engine(tmp_path / router, PLAN, nodes=NODES, router=router, group_bundles=True)


def test_forge_is_refused_with_group_bundles(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="forge"):
        _plan_engine(tmp_path, PLAN, nodes=NODES, group_bundles=True, attack="forge")


def test_an_insider_reads_group_bundles_when_cpabe_is_the_simulated_stand_in(
    tmp_path: Path,
) -> None:
    engine = run(tmp_path, attack="insider", attacker_fraction=0.4)
    stats = dict(engine._metrics.attack_stats)
    assert stats["insider_attempts"] > 0
    assert stats["breach"] == stats["insider_attempts"]  # no confidentiality without real CP-ABE


def test_real_cpabe_keeps_ineligible_nodes_out(tmp_path: Path) -> None:
    pytest.importorskip("py_ecc")
    engine = _plan_engine(
        tmp_path,
        [e for e in PLAN if e["node_b"] < "node-6" and e["node_a"] < "node-6"],
        nodes=6,
        message_rate=1.0,
        group_bundles=True,
        attack="insider",
        attacker_fraction=0.5,
        cpabe_backend="bsw07",
    )
    engine.run()
    stats = dict(engine._metrics.attack_stats)
    assert stats["insider_attempts"] > 0
    assert stats.get("breach", 0) == 0
    assert engine._metrics.compute_metrics().group["eligible_reached"] > 0


def test_modified_copies_are_never_read_and_relay_checks_stop_them(tmp_path: Path) -> None:
    off = run(tmp_path / "off", attack="tamper", attacker_fraction=0.3)
    on = run(tmp_path / "on", attack="tamper", attacker_fraction=0.3, relay_verify=True)
    s_off, s_on = dict(off._metrics.attack_stats), dict(on._metrics.attack_stats)
    assert s_off["tamper_detected"] > 0 and s_off.get("tamper_undetected", 0) == 0
    assert s_on["tamper_stopped_at_relay"] > 0 and s_on.get("relay_false_positive", 0) == 0
    for e in (off, on):
        for b in e._all_bundles.values():
            assert set(b.readers) <= set(b.eligible)


def test_the_default_is_unchanged_and_has_no_group_family(tmp_path: Path) -> None:
    engine = _plan_engine(tmp_path, PLAN, nodes=NODES, message_rate=3.0)
    engine.run()
    m = engine._metrics.compute_metrics()
    assert m.group == {} and m.total_bundles > 0


def test_spray_carries_group_bundles_with_bounded_reach(tmp_path: Path) -> None:
    flood = run(tmp_path / "e")
    spray = _plan_engine(
        tmp_path / "s", PLAN, nodes=NODES, router="spray", message_rate=3.0, group_bundles=True
    )
    spray.run()
    m_f, m_s = flood._metrics.compute_metrics(), spray._metrics.compute_metrics()
    assert m_s.group["eligible_reached"] > 0
    assert m_s.group["reach_ratio"] <= m_f.group["reach_ratio"]
    assert m_s.total_transfers < m_f.total_transfers  # copies are limited
    for b in spray._all_bundles.values():
        assert set(b.readers) <= set(b.eligible)
