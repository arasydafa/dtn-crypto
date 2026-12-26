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
from simulator.scenarios import get_scenario_config, load_contact_plan, parse_contact_plan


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


def test_spray_tokens_never_created_and_conserved_on_refusal(tmp_path: Path) -> None:
    engine = _engine(tmp_path, router="spray", params={"buffer_size": 4})
    engine.run()
    limit = engine.router.num_copies  # type: ignore[attr-defined]
    per_bundle: Counter[str] = Counter()
    for node in engine.nodes.values():
        for b in node.buffer:
            if b.destination == node.node_id:
                continue  # a direct-delivery copy is not a spray copy
            assert b.spray_tokens >= 1
            per_bundle[b.bundle_id] += b.spray_tokens
    assert all(total <= limit for total in per_bundle.values())


def test_spray_tokens_reserved_on_plan_and_refunded_on_failure() -> None:
    router = SprayAndWaitRouter(num_copies=6)
    a, b = Node(node_id="a", buffer_size=5), Node(node_id="b", buffer_size=5)
    bundle = SimBundle(bundle_id="x1", source="a", destination="z", creation_time=0.0, ttl=999)
    router.init_bundle_tokens(bundle)
    a.add_bundle(bundle)

    (_, _, copy_) = router.on_contact(a, b, 1.0)[0]
    assert copy_.spray_tokens == 3
    assert a.buffer[0].spray_tokens == 3, "handed-over tokens are reserved at planning"

    router.on_transfer_result(a, b, copy_, success=True)
    assert a.buffer[0].spray_tokens == 3
    router.on_transfer_result(a, b, copy_, success=False)
    assert a.buffer[0].spray_tokens == 6, "failed transfers refund the reservation"


def test_overlapping_contacts_cannot_spend_tokens_twice(tmp_path: Path) -> None:
    """node-0 meets two peers at once; together they may receive at most L-1 tokens."""
    plan = [
        {"node_a": "node-0", "node_b": "node-1", "start": 100, "end": 400},
        {"node_a": "node-0", "node_b": "node-2", "start": 100, "end": 400},
    ]
    engine = _plan_engine(tmp_path, plan, nodes=4, router="spray", message_rate=6.0)
    engine.run()
    held = [(n, b) for n in engine.nodes.values() for b in n.buffer if b.destination != n.node_id]
    assert held
    for bundle_id in {b.bundle_id for _, b in held}:
        total = sum(b.spray_tokens for _, b in held if b.bundle_id == bundle_id)
        assert total <= engine.router.num_copies  # type: ignore[attr-defined]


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


def _plan_engine(
    tmp_path: Path,
    plan: list[dict[str, Any]],
    nodes: int = 3,
    router: str = "epidemic",
    seed: int = 5,
    message_rate: float = 4.0,
    params: dict[str, Any] | None = None,
    **kwargs: Any,
) -> SimulationEngine:
    config = get_scenario_config("disaster", nodes, 600, seed, message_rate)
    config["params"].update(params or {})
    config["contact_plan"] = plan
    return SimulationEngine(
        router=create_router(router),
        num_nodes=nodes,
        duration=600,
        scenario="disaster",
        seed=seed,
        message_rate=message_rate,
        config=config,
        output_path=str(tmp_path),
        verbose=False,
        **kwargs,
    )


def _transfers(engine: SimulationEngine) -> list[dict[str, Any]]:
    return [e for e in engine.get_event_log() if e["type"] == "BUNDLE_TRANSFER"]


def test_contact_plan_replaces_random_contacts(tmp_path: Path) -> None:
    plan = [{"node_a": "node-0", "node_b": "node-1", "start": 200, "end": 260}]
    engine = _plan_engine(tmp_path, plan)
    engine.run()
    starts = [e for e in engine.get_event_log() if e["type"] == "CONTACT_START"]
    assert [(e["node_from"], e["node_to"], e["time"]) for e in starts] == [
        ("node-0", "node-1", 200)
    ]
    assert all({e["node_from"], e["node_to"]} == {"node-0", "node-1"} for e in _transfers(engine))


def test_contact_capacity_limits_bytes(tmp_path: Path) -> None:
    # 100 bps for 240 s carries 3000 bytes per direction; bundles are ~1-2 kB.
    plan = [
        {"node_a": "node-0", "node_b": "node-1", "start": 100, "end": 340, "bandwidth_bps": 100}
    ]
    engine = _plan_engine(tmp_path, plan, message_rate=8.0)
    engine.run()
    details = engine.get_bundle_details()
    sent: Counter[str] = Counter()
    for e in _transfers(engine):
        sent[e["node_from"]] += details[e["bundle_id"]]["payload_size_bytes"]
    assert sent, "something should have been transferred"
    assert all(used <= 3000 for used in sent.values())


def test_transfers_are_stamped_at_arrival(tmp_path: Path) -> None:
    """Back-to-back serial transmission plus propagation delay, per direction."""
    bps, delay = 8000, 5.0  # 1 kB/s
    plan = [
        {
            "node_a": "node-0",
            "node_b": "node-1",
            "start": 100,
            "end": 500,
            "bandwidth_bps": bps,
            "delay_s": delay,
        }
    ]
    engine = _plan_engine(tmp_path, plan, message_rate=8.0)
    engine.run()
    details = engine.get_bundle_details()
    by_sender: dict[str, list[dict[str, Any]]] = {}
    for e in _transfers(engine):
        by_sender.setdefault(e["node_from"], []).append(e)
    assert by_sender
    for events in by_sender.values():
        previous = 100.0 + delay
        for e in sorted(events, key=lambda x: x["time"]):
            tx = details[e["bundle_id"]]["payload_size_bytes"] * 8 / bps
            assert e["time"] >= 100 + tx + delay - 1e-3  # never before first bit sent + propagated
            assert e["time"] >= previous + tx - 1e-2 or previous == 100.0 + delay  # serial link
            assert e["event_data"]["propagation_delay_s"] == delay
            assert e["time"] <= 500 + delay + 1e-3
            previous = e["time"]


def test_propagation_delay_adds_latency(tmp_path: Path) -> None:
    pairs = [("node-0", "node-1"), ("node-0", "node-2"), ("node-1", "node-2")]

    def run(delay: float) -> dict[str, float]:
        plan = [
            {
                "node_a": a,
                "node_b": b,
                "start": 50 + 100 * k,
                "end": 110 + 100 * k,
                "delay_s": delay,
            }
            for k in range(5)
            for a, b in pairs
        ]
        engine = _plan_engine(tmp_path / str(delay), plan, message_rate=3.0)
        engine.run()
        return {
            bid: d["delivery_time"] - d["creation_time"]
            for bid, d in engine.get_bundle_details().items()
            if d["delivered"]
        }

    fast, slow = run(0.0), run(30.0)
    common = fast.keys() & slow.keys()
    assert len(common) >= 3
    assert all(slow[b] >= fast[b] + 30.0 - 1e-3 for b in common)


def test_scenario_default_delay_applies(tmp_path: Path) -> None:
    plan = [{"node_a": "node-0", "node_b": "node-1", "start": 100, "end": 400}]
    engine = _plan_engine(tmp_path, plan, params={"propagation_delay_s": 40.0})
    engine.run()
    transfers = _transfers(engine)
    assert transfers and all(e["time"] >= 140.0 for e in transfers)


@pytest.mark.parametrize(
    "entry",
    [
        {"node_a": "node-0", "node_b": "node-9", "start": 0, "end": 10},
        {"node_a": "node-0", "node_b": "node-0", "start": 0, "end": 10},
        {"node_a": "node-0", "node_b": "node-1", "start": 10, "end": 10},
        {"node_a": "node-0", "node_b": "node-1", "start": -1, "end": 10},
        {"node_a": "node-0", "node_b": "node-1", "start": 0, "end": 10, "delay_s": -1},
        {"node_a": "node-0", "start": 0, "end": 10},
    ],
)
def test_invalid_contact_plan_is_rejected(entry: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        parse_contact_plan([entry], num_nodes=3, duration=100)


def test_contact_plan_clipping_and_forms() -> None:
    contacts = parse_contact_plan(
        [
            {"node_a": "node-1", "node_b": "node-2", "time": 90, "duration": 50},
            {"node_a": "node-0", "node_b": "node-1", "start": 10, "end": 20, "bandwidth_bps": 500},
            {"node_a": "node-0", "node_b": "node-1", "start": 150, "end": 160},
        ],
        num_nodes=3,
        duration=100,
    )
    assert [(c.time, c.duration) for c in contacts] == [(10, 10), (90, 10)]
    assert contacts[0].bandwidth_bps == 500


def test_load_contact_plan_file_forms(tmp_path: Path) -> None:
    import json

    entries = [{"node_a": "node-0", "node_b": "node-1", "start": 0, "end": 5}]
    (tmp_path / "a.json").write_text(json.dumps(entries))
    (tmp_path / "b.json").write_text(json.dumps({"contacts": entries}))
    (tmp_path / "c.json").write_text(json.dumps({"nope": 1}))
    assert load_contact_plan(str(tmp_path / "a.json")) == entries
    assert load_contact_plan(str(tmp_path / "b.json")) == entries
    with pytest.raises(ValueError):
        load_contact_plan(str(tmp_path / "c.json"))


def test_in_flight_copies_never_duplicate_in_a_buffer(tmp_path: Path) -> None:
    """node-1 and node-2 both hold a bundle and send it to node-3 while both copies are in flight."""
    plan: list[dict[str, Any]] = []
    for k in range(5):
        base = 100 * k
        plan += [
            {
                "node_a": "node-0",
                "node_b": "node-1",
                "start": base + 10,
                "end": base + 40,
                "delay_s": 5,
            },
            {
                "node_a": "node-0",
                "node_b": "node-2",
                "start": base + 10,
                "end": base + 40,
                "delay_s": 5,
            },
            {
                "node_a": "node-1",
                "node_b": "node-3",
                "start": base + 60,
                "end": base + 95,
                "delay_s": 30,
            },
            {
                "node_a": "node-2",
                "node_b": "node-3",
                "start": base + 60,
                "end": base + 95,
                "delay_s": 30,
            },
        ]
    engine = _plan_engine(tmp_path, plan, nodes=4, message_rate=20.0)
    engine.run()
    for node in engine.nodes.values():
        ids = [b.bundle_id for b in node.buffer]
        assert len(ids) == len(set(ids))
    received: Counter[tuple[str, str]] = Counter(
        (e["node_to"], e["bundle_id"]) for e in _transfers(engine)
    )
    assert any(node == "node-3" for node, _ in received), "scenario must exercise node-3"
    assert max(received.values()) == 1, "a node accepts each bundle at most once"


def test_cli_contact_plan(tmp_path: Path) -> None:
    import json

    from run_simulation import main

    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps({"contacts": [{"node_a": "node-0", "node_b": "node-1", "start": 5, "end": 300}]})
    )
    out = tmp_path / "out"
    assert (
        main(
            ["--nodes", "3", "--duration", "300", "--contact-plan", str(plan), "--output", str(out)]
        )
        == 0
    )
    assert (
        main(
            ["--nodes", "3", "--duration", "300", "--contact-plan", str(tmp_path / "missing.json")]
        )
        == 1
    )
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"node_a": "node-0", "node_b": "node-7", "start": 0, "end": 5}]))
    assert (
        main(
            ["--nodes", "3", "--duration", "300", "--contact-plan", str(bad), "--output", str(out)]
        )
        == 1
    )


# --- continuous forwarding during a contact -------------------------------------------------


def test_bundles_created_mid_contact_are_forwarded_in_that_contact(tmp_path: Path) -> None:
    plan = [{"node_a": "node-0", "node_b": "node-1", "start": 50, "end": 550}]
    engine = _plan_engine(tmp_path, plan, nodes=2, message_rate=12.0)
    engine.run()
    details = engine.get_bundle_details()
    late = [e for e in _transfers(engine) if details[e["bundle_id"]]["creation_time"] > 60]
    assert late, "bundles created after the contact began must still be sent during it"
    assert all(e["time"] <= 550 for e in late)


def test_multi_hop_within_one_overlapping_window(tmp_path: Path) -> None:
    """One bundle, created at a known time, must cross both links without waiting for a new contact."""
    import heapq

    from simulator.models import EventType, SimEvent

    plan = [
        {"node_a": "node-0", "node_b": "node-1", "start": 50, "end": 550},
        {"node_a": "node-1", "node_b": "node-2", "start": 50, "end": 550},
    ]
    engine = _plan_engine(tmp_path, plan, nodes=3, message_rate=0.0)
    heapq.heappush(
        engine._event_queue,
        SimEvent(
            time=100.0,
            event_type=EventType.BUNDLE_CREATE,
            data={"source": "node-0", "destination": "node-2"},
        ),
    )
    engine.run()
    (detail,) = engine.get_bundle_details().values()
    # Policy mismatch could refuse delivery, but the bundle must at least reach node-2.
    reached = {e["node_to"] for e in _transfers(engine)}
    assert reached == {"node-1", "node-2"}
    assert all(100.0 <= e["time"] <= 550 for e in _transfers(engine))
    assert detail["creation_time"] == 100.0


def test_overlapping_contacts_of_one_pair_are_independent(tmp_path: Path) -> None:
    plan = [
        {"node_a": "node-0", "node_b": "node-1", "start": 100, "end": 300},
        {"node_a": "node-0", "node_b": "node-1", "start": 150, "end": 500},
    ]
    engine = _plan_engine(tmp_path, plan, nodes=2, message_rate=12.0)
    engine.run()
    details = engine.get_bundle_details()
    # The first contact ending at 300 must not tear down the second one.
    after = [e for e in _transfers(engine) if details[e["bundle_id"]]["creation_time"] > 320]
    assert after and all(e["time"] <= 500 for e in after)


def test_prophet_plan_does_not_update_predictabilities() -> None:
    from simulator.routers.prophet import PRoPHETRouter

    router = PRoPHETRouter()
    a, b = Node(node_id="a", buffer_size=5), Node(node_id="b", buffer_size=5)
    router.on_node_join(a)
    router.on_node_join(b)
    router.on_contact(a, b, 10.0)  # the encounter updates the tables
    snapshot = (dict(a.routing_table), dict(b.routing_table))
    bundle = SimBundle(bundle_id="x", source="a", destination="z", creation_time=0.0, ttl=999)
    a.add_bundle(bundle)
    for t in (11.0, 12.0, 13.0):
        router.plan(a, b, t)
    assert (dict(a.routing_table), dict(b.routing_table)) == snapshot


def test_in_flight_copies_are_not_resent(tmp_path: Path) -> None:
    """With a long propagation delay, a bundle is sent to a peer once, not once per trigger."""
    plan = [{"node_a": "node-0", "node_b": "node-1", "start": 10, "end": 580, "delay_s": 90}]
    engine = _plan_engine(tmp_path, plan, nodes=2, message_rate=12.0)
    engine.run()
    pairs = Counter((e["node_to"], e["bundle_id"]) for e in _transfers(engine))
    assert pairs and max(pairs.values()) == 1


def test_inbound_marks_block_duplicate_planning() -> None:
    node = Node(node_id="n", buffer_size=2)
    node.inbound.add("b1")
    assert node.has_bundle("b1") and not node.has_bundle("b2")


def test_bundle_outcomes_are_mutually_exclusive(tmp_path: Path) -> None:
    """Regression: a bundle dropped at its source (buffer full) was also counted as expired,
    so drop_rate could exceed 1 (seen in 3 of 90 real-trace runs)."""
    plan = [
        {"node_a": "node-0", "node_b": "node-1", "start": 5 + 40 * k, "end": 25 + 40 * k}
        for k in range(12)
    ]
    engine = _plan_engine(
        tmp_path, plan, nodes=2, message_rate=40.0, params={"buffer_size": 1, "bundle_ttl": 120}
    )
    metrics = engine.run()
    assert metrics.dropped_bundles > 0, "the scenario must actually overflow the source buffer"
    assert (
        metrics.delivered_bundles + metrics.dropped_bundles + metrics.expired_bundles
        <= metrics.total_bundles
    )
    assert 0.0 <= metrics.bundle_drop_rate <= 1.0
    for bundle in engine._all_bundles.values():
        assert sum([bundle.delivered, bundle.dropped, bundle.expired]) <= 1, bundle.bundle_id


def test_a_bundle_refused_by_policy_still_counts_as_delivered(tmp_path: Path) -> None:
    """Regression: the network delivered it; the access policy only withheld the content.

    Counting policy refusals as routing failures depressed every delivery ratio
    (13 of 63 military and 10 of 63 disaster bundles in the default presets).
    """
    plan = [
        {"node_a": "node-0", "node_b": "node-1", "start": 10 + 60 * k, "end": 40 + 60 * k}
        for k in range(8)
    ] + [
        {"node_a": "node-1", "node_b": "node-2", "start": 40 + 60 * k, "end": 70 + 60 * k}
        for k in range(8)
    ]
    engine = _plan_engine(tmp_path, plan, nodes=3, message_rate=6.0, params={"max_hop_count": 8})
    # Nobody satisfies the policy, so no destination can read what it receives.
    engine._config["default_policy"] = "role:admin"
    engine._config["node_attributes"] = {"x": ["role:node"]}
    metrics = engine.run()
    assert metrics.delivered_bundles > 0, "bundles reached their destinations"
    assert metrics.policy_denied_bundles == metrics.delivered_bundles
    assert metrics.delivery_ratio > 0
    assert metrics.readable_ratio == 0.0
    assert metrics.latencies, "a denied delivery still has a latency"
    for bundle in engine._all_bundles.values():
        if bundle.delivered:
            assert bundle.policy_denied


def test_the_mars_example_plan_loads_and_crosses_the_delay(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from run_simulation import main

    plan = Path(__file__).resolve().parent.parent / "scenarios" / "deep_space_mars_example.json"
    code = main(
        [
            "--nodes",
            "3",
            "--duration",
            "86400",
            "--message-rate",
            "0.2",
            "--contact-plan",
            str(plan),
            "--output",
            str(tmp_path),
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "Delivery ratio" in out
    import json

    results = json.loads(next(tmp_path.glob("results_*.json")).read_text())
    assert results["delivered_bundles"] > 0
    assert (
        max(
            e["event_data"]["latency"]
            for e in results["event_log"]
            if e["type"] == "BUNDLE_DELIVER"
        )
        >= 720
    )


def test_results_say_which_cpabe_backend_produced_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A result from the insecure stand-in must be recognisable as such in every export."""
    import csv
    import json

    plan = [{"node_a": "node-0", "node_b": "node-1", "start": 10, "end": 60}]
    engine = _plan_engine(tmp_path, plan, nodes=2, message_rate=2.0)
    engine._verbose = True
    metrics = engine.run()
    assert metrics.cpabe_backend == "simulated"
    data = json.loads(next(tmp_path.glob("results_*.json")).read_text())
    assert data["cpabe_backend"] == "simulated" and data["cpabe_secure"] is False
    row = next(csv.DictReader(next(tmp_path.glob("results_*.csv")).open()))
    assert row["cpabe_backend"] == "simulated"


def test_the_simulator_sizes_bundles_by_their_raw_wire_bytes(tmp_path: Path) -> None:
    plan = [{"node_a": "node-0", "node_b": "node-1", "start": 10, "end": 60}]
    engine = _plan_engine(tmp_path, plan, nodes=2, message_rate=2.0)
    engine.run()
    sized = [b for b in engine._all_bundles.values() if b.encrypted_payload is not None]
    assert sized
    for bundle in sized:
        assert bundle.payload_size_bytes == engine._crypto.wire_size(bundle)  # type: ignore[union-attr]
        assert bundle.payload_size_bytes > len(bundle.payload)


def test_has_bundle_follows_add_and_remove() -> None:
    from simulator.models import Node, SimBundle

    node = Node(node_id="n", buffer_size=3)
    b = SimBundle(bundle_id="x")
    assert not node.has_bundle("x")
    node.add_bundle(b)
    assert node.has_bundle("x")
    assert node.remove_bundle("x") is b
    assert not node.has_bundle("x")
    assert node.remove_bundle("x") is None


def test_a_shared_key_pool_gives_the_same_results_and_reuses_keys(tmp_path: Path) -> None:
    plan = [{"node_a": "node-0", "node_b": "node-1", "start": 10, "end": 60}]
    pool: list[tuple[Any, Any]] = []
    first = _plan_engine(tmp_path / "a", plan, nodes=2, rsa_key_pool=pool)
    m1 = first.run()
    keys = list(pool)
    assert len(keys) == 2
    second = _plan_engine(tmp_path / "b", plan, nodes=2, rsa_key_pool=pool)
    m2 = second.run()
    assert pool == keys, "no new keys were generated"
    plain = _plan_engine(tmp_path / "c", plan, nodes=2).run()
    assert (m1.delivered_bundles, m1.total_transfers) == (m2.delivered_bundles, m2.total_transfers)
    assert (m1.delivered_bundles, m1.total_transfers) == (
        plain.delivered_bundles,
        plain.total_transfers,
    )
