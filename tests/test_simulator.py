# tests/test_simulator.py — Invariant tests for the DTN simulation engine.
# Purpose: Guards the simulation's physical/protocol invariants (buffers, delivery,
#          TTL, hop limit, contact capacity, spray tokens, determinism).
# Dependencies: pytest
# Usage: pytest tests/test_simulator.py -v

"""Invariant tests for the discrete-event simulator."""

from __future__ import annotations

import threading
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from simulator.engine import SimulationCancelledError, SimulationEngine, create_router
from simulator.models import Node, SimBundle
from simulator.routers.spray import SprayAndWaitRouter
from simulator.scenarios import get_scenario_config


def _engine(
    tmp_path: Path,
    router: str = "epidemic",
    scenario: str = "disaster",
    seed: int = 3,
    nodes: int = 6,
    duration: int = 1200,
    params: dict[str, Any] | None = None,
    **kwargs: Any,
) -> SimulationEngine:
    config = get_scenario_config(scenario, nodes, duration, seed, 3.0)
    config["params"].update(params or {})
    return SimulationEngine(
        router=create_router(router),
        num_nodes=nodes,
        duration=duration,
        scenario=scenario,
        seed=seed,
        message_rate=3.0,
        config=config,
        output_path=str(tmp_path),
        verbose=False,
        **kwargs,
    )


@pytest.fixture(params=["epidemic", "prophet", "spray"])
def finished(request: pytest.FixtureRequest, tmp_path: Path) -> SimulationEngine:
    """A completed run for each router, with a small buffer to force pressure."""
    engine = _engine(tmp_path, router=request.param, params={"buffer_size": 8})
    engine.run()
    return engine


def test_each_bundle_delivered_at_most_once(finished: SimulationEngine) -> None:
    delivers = Counter(
        e["bundle_id"] for e in finished.get_event_log() if e["type"] == "BUNDLE_DELIVER"
    )
    assert delivers, "scenario should deliver something"
    assert max(delivers.values()) == 1


def test_buffers_never_exceed_capacity(finished: SimulationEngine) -> None:
    for node in finished.nodes.values():
        assert len(node.buffer) <= node.buffer_size


def test_destination_does_not_keep_delivered_bundles(finished: SimulationEngine) -> None:
    for node in finished.nodes.values():
        assert all(b.destination != node.node_id for b in node.buffer if b.delivered)
        # ...and the node refuses to take them again.
        for bid in node.delivered_ids:
            assert node.has_bundle(bid)


def test_no_expired_bundle_is_transferred(finished: SimulationEngine) -> None:
    details = finished.get_bundle_details()
    ttl = finished._params["bundle_ttl"]
    for e in finished.get_event_log():
        if e["type"] == "BUNDLE_TRANSFER":
            assert e["time"] - details[e["bundle_id"]]["creation_time"] <= ttl + 1e-6


def test_expired_bundles_leave_all_buffers(finished: SimulationEngine) -> None:
    expired = {e["bundle_id"] for e in finished.get_event_log() if e["type"] == "BUNDLE_EXPIRE"}
    for node in finished.nodes.values():
        assert not any(b.bundle_id in expired for b in node.buffer)


def test_hop_limit_is_enforced(tmp_path: Path) -> None:
    engine = _engine(tmp_path, params={"max_hop_count": 1})
    engine.run()
    for detail in engine.get_bundle_details().values():
        assert detail["hop_count"] <= 1
    transfers = [e for e in engine.get_event_log() if e["type"] == "BUNDLE_TRANSFER"]
    assert transfers
    # With a one-hop limit every transfer must come from the bundle's source.
    details = engine.get_bundle_details()
    assert all(e["node_from"] == details[e["bundle_id"]]["source"] for e in transfers)


def test_contact_capacity_limits_bytes_per_direction(tmp_path: Path) -> None:
    bps = 400  # a 60-300 s contact carries 3-15 kB; bundles are ~1-2 kB
    engine = _engine(tmp_path, params={"link_bandwidth_bps": bps, "contact_probability": 0.2})
    engine.run()
    log = engine.get_event_log()
    details = engine.get_bundle_details()
    durations = {
        (e["time"], e["node_from"], e["node_to"]): e["event_data"]["duration"]
        for e in log
        if e["type"] == "CONTACT_START"
    }
    sent: Counter[tuple[float, str]] = Counter()
    for e in log:
        if e["type"] == "BUNDLE_TRANSFER":
            sent[(e["time"], e["node_from"])] += details[e["bundle_id"]]["payload_size_bytes"]
    assert sent
    for (t, sender), used in sent.items():
        cap = max(
            bps * d / 8 for (ct, a, b), d in durations.items() if ct == t and sender in (a, b)
        )
        assert used <= cap + 1e-6


def test_capacity_reduces_transfers(tmp_path: Path) -> None:
    fast = _engine(tmp_path / "fast", params={"link_bandwidth_bps": 10_000_000})
    slow = _engine(tmp_path / "slow", params={"link_bandwidth_bps": 200})
    assert slow.run().total_transfers < fast.run().total_transfers


def test_spray_tokens_never_created_and_conserved_on_refusal(tmp_path: Path) -> None:
    engine = _engine(tmp_path, router="spray", params={"buffer_size": 4})
    engine.run()
    limit = engine.router.num_copies  # type: ignore[attr-defined]
    per_bundle: Counter[str] = Counter()
    for node in engine.nodes.values():
        for b in node.buffer:
            assert b.spray_tokens >= 1
            per_bundle[b.bundle_id] += b.spray_tokens
    assert all(total <= limit for total in per_bundle.values())


def test_spray_tokens_only_deducted_on_success() -> None:
    router = SprayAndWaitRouter(num_copies=6)
    a, b = Node(node_id="a", buffer_size=5), Node(node_id="b", buffer_size=5)
    bundle = SimBundle(bundle_id="x1", source="a", destination="z", creation_time=0.0, ttl=999)
    router.init_bundle_tokens(bundle)
    a.add_bundle(bundle)

    (_, _, copy_) = router.on_contact(a, b, 1.0)[0]
    assert a.buffer[0].spray_tokens == 6, "planning must not mutate the sender"
    assert copy_.spray_tokens == 3

    router.on_transfer_result(a, b, copy_, success=False)
    assert a.buffer[0].spray_tokens == 6
    router.on_transfer_result(a, b, copy_, success=True)
    assert a.buffer[0].spray_tokens == 3


def test_destination_rejects_duplicate_after_eviction() -> None:
    node = Node(node_id="d", buffer_size=2)
    bundle = SimBundle(bundle_id="b1", source="s", destination="d", creation_time=0.0)
    node.add_bundle(bundle)
    node.remove_bundle("b1")
    node.delivered_ids.add("b1")
    assert node.has_bundle("b1")


@pytest.mark.parametrize("router", ["epidemic", "prophet", "spray"])
def test_runs_are_reproducible(tmp_path: Path, router: str) -> None:
    runs = []
    for i in range(2):
        engine = _engine(tmp_path / str(i), router=router, nodes=5, duration=600)
        m = engine.run()
        runs.append(
            (
                m.total_bundles,
                m.delivered_bundles,
                m.total_transfers,
                sorted(engine.get_bundle_details()),
            )
        )
    assert runs[0] == runs[1]


def test_cancel_event_aborts_run(tmp_path: Path) -> None:
    cancel = threading.Event()
    cancel.set()
    engine = _engine(tmp_path, cancel_event=cancel)
    with pytest.raises(SimulationCancelledError):
        engine.run()
