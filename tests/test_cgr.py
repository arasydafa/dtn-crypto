"""Contact-plan (earliest-arrival) routing."""

from __future__ import annotations

from simulator.engine import SimulationEngine, create_router
from simulator.models import ContactEvent
from simulator.routers.cgr import CGRRouter
from simulator.scenarios import get_scenario_config


def _c(a: str, b: str, start: float, end: float, delay: float | None = None) -> ContactEvent:
    return ContactEvent(time=start, node_a=a, node_b=b, duration=end - start, delay_s=delay)


def _router(contacts: list[ContactEvent]) -> CGRRouter:
    r = CGRRouter()
    r.set_contact_plan(contacts)
    return r


def test_picks_the_earliest_arrival_not_the_fewest_hops() -> None:
    r = _router(
        [
            _c("node-0", "node-2", 500, 600),  # direct but late
            _c("node-0", "node-1", 10, 20),
            _c("node-1", "node-2", 30, 40),  # two hops, arrives at 30
        ]
    )
    assert r.next_hop("node-0", "node-2", 0) == ("node-1", 30)


def test_light_time_counts_towards_arrival() -> None:
    r = _router(
        [
            _c("node-0", "node-1", 0, 100, delay=700),
            _c("node-0", "node-2", 0, 100, delay=1),
            _c("node-2", "node-1", 200, 300, delay=1),
        ]
    )
    assert r.next_hop("node-0", "node-1", 0) == ("node-2", 201)


def test_no_route_when_windows_do_not_chain() -> None:
    r = _router([_c("node-0", "node-1", 50, 60), _c("node-1", "node-2", 10, 20)])
    assert r.next_hop("node-0", "node-2", 0) is None


def test_a_closed_window_cannot_be_used() -> None:
    r = _router([_c("node-0", "node-1", 0, 10)])
    assert r.next_hop("node-0", "node-1", 10) is None


def test_deadline_rejects_late_routes() -> None:
    r = _router([_c("node-0", "node-1", 0, 100, delay=500)])
    assert r.next_hop("node-0", "node-1", 0, deadline=100) is None
    assert r.next_hop("node-0", "node-1", 0, deadline=600) == ("node-1", 500)


def test_engine_delivers_over_a_two_hop_plan_with_few_transfers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    plan = [
        {"node_a": "node-0", "node_b": "node-1", "start": 100, "end": 400},
        {"node_a": "node-1", "node_b": "node-2", "start": 1000, "end": 1300},
    ]
    results = {}
    for name in ("cgr", "epidemic"):
        config = get_scenario_config("disaster", 3, 3000, 3, 0.5)
        config["contact_plan"] = plan
        engine = SimulationEngine(
            router=create_router(name),
            num_nodes=3,
            duration=3000,
            scenario="disaster",
            seed=3,
            message_rate=0.5,
            config=config,
            output_path=str(tmp_path / name),
            verbose=False,
        )
        results[name] = engine.run()
    assert results["cgr"].delivered_bundles > 0
    assert results["cgr"].total_transfers <= results["epidemic"].total_transfers


def _plan_with_rates(rate_bps: float, windows: list[tuple[float, float]]) -> CGRRouter:
    r = CGRRouter()
    r.set_contact_plan(
        [
            ContactEvent(
                time=a, node_a="node-0", node_b="node-1", duration=b - a, bandwidth_bps=rate_bps
            )
            for a, b in windows
        ]
    )
    return r


def test_transmission_time_counts_towards_arrival() -> None:
    r = _plan_with_rates(8000, [(0, 100)])  # 1000 B/s
    assert r.next_hop("node-0", "node-1", 0, size_bytes=3000) == ("node-1", 3.0)


def test_a_bundle_that_cannot_finish_before_the_contact_ends_is_not_routed_there() -> None:
    r = _plan_with_rates(8000, [(0, 2)])  # only 2000 bytes fit
    assert r.next_hop("node-0", "node-1", 0, size_bytes=3000) is None
    assert r.next_hop("node-0", "node-1", 0, size_bytes=2000) is not None


def test_a_busy_contact_pushes_later_bundles_to_a_later_contact() -> None:
    r = _plan_with_rates(8000, [(0, 100), (200, 400)])  # 100 kB then 200 kB
    first = r.route("node-0", "node-1", 0, size_bytes=60_000)
    assert first is not None and first[2][0] == 0
    r._reserved[first[2]] = 60_000  # what _push does on committing the bundle
    r._cache.clear()
    second = r.route("node-0", "node-1", 0, size_bytes=60_000)
    assert second is not None and second[2][0] == 1  # 60 s + 60 s would overrun the first window
    assert second[1] > 200


def test_failed_transfers_release_their_reservation() -> None:
    from simulator.models import Node, SimBundle

    r = _plan_with_rates(8000, [(0, 100)])
    a, b = Node(node_id="node-0", buffer_size=10), Node(node_id="node-1", buffer_size=10)
    bundle = SimBundle(
        bundle_id="x", source="node-0", destination="node-1", payload_size_bytes=4000
    )
    a.add_bundle(bundle)
    transfers = r.on_contact(a, b, 1.0)
    assert len(transfers) == 1 and r._reserved[(0, "node-0")] == 4000
    r.on_transfer_result(a, b, transfers[0][2], False)
    assert r._reserved[(0, "node-0")] == 0
    transfers = r.on_contact(a, b, 2.0)
    assert r.on_contact(a, b, 2.0) == []  # already handed over: not offered twice
    r.on_transfer_result(a, b, transfers[0][2], True)
    assert r._reserved[(0, "node-0")] == 4000  # kept: the bytes were sent
    assert not a.has_bundle("x")  # custody moved on: the holder drops its copy


def test_urgent_bundles_go_first_when_the_contact_cannot_carry_everything() -> None:
    from simulator.models import Node, SimBundle

    r = _plan_with_rates(8000, [(0, 5)])  # 5000 bytes: room for one of two 4000 B bundles
    a, b = Node(node_id="node-0", buffer_size=10), Node(node_id="node-1", buffer_size=10)
    old = SimBundle(
        bundle_id="old", source="node-0", destination="node-1", payload_size_bytes=4000, priority=1
    )
    urgent = SimBundle(
        bundle_id="urgent",
        source="node-0",
        destination="node-1",
        payload_size_bytes=4000,
        priority=3,
        creation_time=9.0,
    )
    a.add_bundle(old)
    a.add_bundle(urgent)
    sent = [t[2].bundle_id for t in r.on_contact(a, b, 0.0)]
    assert sent == ["urgent"]


def test_the_cache_never_changes_the_answer() -> None:
    import random

    rng = random.Random(7)
    nodes = [f"node-{i}" for i in range(6)]
    for trial in range(40):
        contacts = []
        for _ in range(30):
            a, b = rng.sample(nodes, 2)
            start = rng.uniform(0, 500)
            contacts.append(
                ContactEvent(
                    time=start,
                    node_a=a,
                    node_b=b,
                    duration=rng.uniform(5, 60),
                    bandwidth_bps=rng.choice([8000, 16000]),
                    delay_s=rng.choice([0.0, 1.0, 20.0]),
                )
            )
        cached, fresh = CGRRouter(), CGRRouter()
        cached.set_contact_plan(contacts)
        fresh.set_contact_plan(contacts)
        now = 0.0
        for _ in range(40):
            now += rng.uniform(0, 12)
            here, dest = rng.sample(nodes, 2)
            size = rng.choice([0, 500, 4000])
            deadline = now + rng.choice([200.0, 3600.0])
            got = cached.route(here, dest, now, deadline, size)
            fresh._cache.clear()
            fresh._by_link.clear()
            assert got == fresh.route(here, dest, now, deadline, size), (trial, here, dest, now)
            if got is not None and rng.random() < 0.5:  # commit it, as _push would
                for r in (cached, fresh):
                    r._reserved[got[2]] = r._reserved.get(got[2], 0) + size
                    for stale in r._by_link.pop(got[2], ()):
                        r._cache.pop(stale, None)
