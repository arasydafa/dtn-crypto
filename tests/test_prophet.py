# tests/test_prophet.py — PRoPHET delivery-predictability ageing.
# Purpose: PRoPHET forgets: predictabilities decay by gamma^k and vanish below 0.001. On human
#          traces with overnight gaps that decides whether its history survives, so the
#          maths and the parameter's effect are pinned down here.
# Dependencies: pytest
# Usage: pytest tests/test_prophet.py -v

"""Tests for the ageing rule of the PRoPHET router."""

from __future__ import annotations

import pytest

from simulator.models import Node
from simulator.routers.prophet import PRoPHETRouter


def aged(router: PRoPHETRouter, start: float, now: float, value: float = 0.8) -> float:
    node = Node(node_id="a")
    router.on_node_join(node)
    node.routing_table["predictabilities"] = {"b": value}
    node.routing_table["last_aging_time"] = start
    router._age_predictabilities(node, now)
    return node.routing_table["predictabilities"].get("b", 0.0)


def test_predictability_decays_by_gamma_to_the_number_of_intervals() -> None:
    router = PRoPHETRouter(gamma=0.9, aging_interval=60.0)
    assert aged(router, 0.0, 180.0) == pytest.approx(0.8 * 0.9**3)


def test_no_time_passing_changes_nothing() -> None:
    assert aged(PRoPHETRouter(), 100.0, 100.0) == pytest.approx(0.8)


def test_values_below_one_thousandth_are_forgotten() -> None:
    router = PRoPHETRouter(gamma=0.5, aging_interval=1.0)
    assert aged(router, 0.0, 20.0) == 0.0  # 0.8 * 0.5**20 is far below 0.001


def test_the_default_ageing_wipes_an_overnight_gap() -> None:
    """Defaults (gamma 0.98 per 30 s) forget everything over an 8 hour night: an honest
    caveat for any human-contact trace with long quiet periods."""
    assert aged(PRoPHETRouter(), 0.0, 8 * 3600) == 0.0


def test_a_longer_ageing_interval_keeps_history_across_the_same_gap() -> None:
    gap = 8 * 3600
    assert aged(PRoPHETRouter(aging_interval=30.0), 0.0, gap) == 0.0
    assert aged(PRoPHETRouter(aging_interval=3600.0), 0.0, gap) > 0.0


def test_a_zero_interval_disables_ageing() -> None:
    assert aged(PRoPHETRouter(aging_interval=0.0), 0.0, 1e6) == pytest.approx(0.8)


def test_the_command_line_ageing_interval_reaches_the_router() -> None:
    from run_simulation import parse_args, router_options
    from simulator.engine import create_router

    args = parse_args(["--prophet-aging-interval", "600"])
    router = create_router("prophet", **router_options(args)["prophet"])
    assert router.aging_interval == 600.0
    assert create_router("prophet").aging_interval == 30.0
    with pytest.raises(TypeError):
        create_router("epidemic", aging_interval=1.0)
