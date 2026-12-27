"""Optional hop-by-hop signature checks (``relay_verify``)."""

from __future__ import annotations

from pathlib import Path

from simulator.metrics import SimulationMetrics
from tests.test_attacks import run, stats


def test_tampered_copies_stop_at_the_relay_when_nodes_verify(tmp_path: Path) -> None:
    off = run(tmp_path / "off", attackers={"node-1": "tamper"})
    on = run(tmp_path / "on", attackers={"node-1": "tamper"}, relay_verify=True)
    s_off, s_on = stats(off), stats(on)
    # Without relay checks the destination catches every modified copy that reaches it.
    assert s_off["tamper_detected"] > 0
    assert "relay_rejected" not in s_off
    # With them, node-2 refuses at receipt, so none reaches the destination's decryption.
    assert s_on["tamper_stopped_at_relay"] > 0
    assert s_on.get("tamper_detected", 0) == 0
    assert s_on.get("tamper_undetected", 0) == 0
    assert s_on.get("relay_false_positive", 0) == 0


def test_forged_bundles_are_refused_at_the_first_honest_hop(tmp_path: Path) -> None:
    on = run(tmp_path, attackers={"node-1": "forge"}, relay_verify=True)
    s = stats(on)
    assert s["forge"] > 0
    assert s.get("forged_stopped_at_relay", 0) + s.get("forged_detected", 0) == s["forge"]
    assert s.get("forged_accepted", 0) == 0
    assert s.get("relay_false_positive", 0) == 0


def test_an_honest_network_is_unaffected_by_the_flag(tmp_path: Path) -> None:
    def key(e) -> tuple[int, int, int]:  # type: ignore[no-untyped-def]
        m: SimulationMetrics = e._metrics.compute_metrics()
        return (m.delivered_bundles, m.total_bundles, m.total_transfers)

    off = run(tmp_path / "a")
    on = run(tmp_path / "b", relay_verify=True)
    assert key(off) == key(on)
    assert stats(on).get("relay_rejected", 0) == 0
