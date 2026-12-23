# tests/test_engine_integrity.py — Engine-level integrity metric regression tests.
# Purpose: Ensures integrity failures at a destination reach the metrics.
# Dependencies: pytest
# Usage: pytest tests/test_engine_integrity.py -v

"""Regression tests for the ``integrity_failures`` metric."""

from __future__ import annotations

import contextlib
import io
from unittest import mock

from simulator.crypto_layer import CryptoLayer
from simulator.engine import SimulationEngine, create_router


def _run(tmp_path, **kwargs):  # type: ignore[no-untyped-def]
    with contextlib.redirect_stdout(io.StringIO()):
        engine = SimulationEngine(
            router=create_router("epidemic"),
            num_nodes=6,
            duration=900,
            scenario="disaster",
            seed=7,
            message_rate=2.0,
            output_path=str(tmp_path),
            **kwargs,
        )
        return engine.run()


def test_integrity_failures_are_counted(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A failed integrity check at delivery shows up in the metrics."""

    def tampered(self, bundle, dest_node, source_node=None):  # type: ignore[no-untyped-def]
        bundle.integrity_verified = False
        bundle.decrypt_failure = "integrity_fail"
        return None

    with mock.patch.object(CryptoLayer, "decrypt_bundle", tampered):
        metrics = _run(tmp_path)

    assert metrics.integrity_failures > 0
    assert metrics.delivered_bundles == 0


def test_no_integrity_failures_without_tampering(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """An untampered run reports zero integrity failures."""
    metrics = _run(tmp_path)
    assert metrics.integrity_failures == 0
    assert metrics.delivered_bundles > 0
