"""Cryptography charged in simulated time (opt-in)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from simulator.crypto_cost import REFERENCE_MS, CryptoCost
from tests.test_simulator import _plan_engine

# node-0 -> node-1 -> node-2, generous windows
PLAN = [
    {"node_a": "node-0", "node_b": "node-1", "start": 10, "end": 200},
    {"node_a": "node-1", "node_b": "node-2", "start": 300, "end": 500},
]


def metrics(tmp_path: Path, **kwargs: Any):  # type: ignore[no-untyped-def]
    engine = _plan_engine(tmp_path, PLAN, nodes=3, message_rate=2.0, seed=3, **kwargs)
    return engine, engine.run()


def test_the_cost_model_scales_the_reference_times() -> None:
    off = CryptoCost("simulated", 0.0)
    assert not off.enabled
    on = CryptoCost("simulated", 1000.0)
    enc_ms, dec_ms = REFERENCE_MS["simulated"]
    assert on.enabled
    assert on.encrypt_s() == pytest.approx(enc_ms)  # ms * 1000 / 1000
    assert on.decrypt_s() == pytest.approx(dec_ms)
    assert CryptoCost("nonexistent", 1000.0).encrypt_s() == pytest.approx(enc_ms)


def test_zero_slowdown_changes_nothing(tmp_path: Path) -> None:
    _, base = metrics(tmp_path / "a")
    _, zero = metrics(tmp_path / "b", crypto_slowdown=0.0)
    assert (base.delivered_bundles, base.total_transfers, round(base.avg_latency_seconds, 6)) == (
        zero.delivered_bundles,
        zero.total_transfers,
        round(zero.avg_latency_seconds, 6),
    )


def test_encryption_and_decryption_add_to_latency(tmp_path: Path) -> None:
    _, base = metrics(tmp_path / "a")
    slow = 20_000.0  # 8 s to encrypt, 8 s to decrypt with the simulated backend
    _, charged = metrics(tmp_path / "b", crypto_slowdown=slow)
    cost = CryptoCost("simulated", slow)
    extra = charged.avg_latency_seconds - base.avg_latency_seconds
    assert (
        extra == pytest.approx(cost.encrypt_s() + cost.decrypt_s(), abs=1.0)
        or extra >= cost.decrypt_s()
    )
    assert charged.delivered_bundles <= base.delivered_bundles


def test_a_bundle_cannot_be_forwarded_before_it_is_encrypted(tmp_path: Path) -> None:
    # The only contact ends 5 s after the bundles appear; encrypting takes far longer.
    plan = [{"node_a": "node-0", "node_b": "node-1", "start": 0, "end": 3}]
    engine = _plan_engine(
        tmp_path, plan, nodes=2, message_rate=4.0, seed=3, crypto_slowdown=500_000.0
    )
    engine.run()
    assert engine._metrics.compute_metrics().total_transfers == 0
