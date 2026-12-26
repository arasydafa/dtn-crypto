"""Contact plans computed from orbital geometry."""

from __future__ import annotations

import pytest

from simulator.orbits import (
    build_mars_relay_plan,
    earth_mars_light_time_s,
    elongation_deg,
    orbital_period_s,
    orbiter_earth_windows,
    rover_orbiter_windows,
)
from simulator.scenarios import parse_contact_plan


def test_orbital_period_of_a_low_mars_orbit() -> None:
    assert orbital_period_s(400) / 60 == pytest.approx(118, abs=1)


def test_light_time_between_the_known_extremes() -> None:
    # Roughly 3-4 minutes at opposition (closest) and about 21 at conjunction.
    assert 3.5 < earth_mars_light_time_s(0, 0) / 60 < 5
    assert 19 < earth_mars_light_time_s(0, 180) / 60 < 23


def test_elongation_small_near_conjunction_large_at_opposition() -> None:
    assert elongation_deg(0, 180) < 5
    assert elongation_deg(0, 0) > 150


def test_rover_passes_repeat_each_orbit() -> None:
    wins = rover_orbiter_windows(86_400)
    assert 8 <= len(wins) <= 14
    assert all(5 < w.end - w.start < 1200 for w in wins)


def test_orbiter_is_hidden_behind_mars_part_of_each_orbit() -> None:
    wins = orbiter_earth_windows(86_400)
    up = sum(w.end - w.start for w, _ in wins)
    assert 0.5 * 86_400 < up < 0.95 * 86_400


def test_no_link_to_earth_at_solar_conjunction() -> None:
    assert orbiter_earth_windows(3_600, phase_deg=180, conjunction_deg=10) == []


def test_the_plan_loads_into_the_simulator() -> None:
    plan = build_mars_relay_plan(86_400)
    events = parse_contact_plan(plan, num_nodes=3, duration=86_400)
    assert events
    deep = [e for e in events if {e.node_a, e.node_b} == {"node-1", "node-2"}]
    assert deep and all(e.delay_s and e.delay_s > 100 for e in deep)


def test_the_checked_in_plan_is_current() -> None:
    """scenarios/mars_relay_computed.json is what the generator makes with its defaults."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "scenarios" / "mars_relay_computed.json"
    assert json.loads(path.read_text())["contacts"] == build_mars_relay_plan(86_400)
