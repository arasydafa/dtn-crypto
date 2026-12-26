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
