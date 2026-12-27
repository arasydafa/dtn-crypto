# api/simulator.py — Async wrapper around the Phase 2 simulation engine.
# Purpose: Runs the synchronous SimulationEngine in a thread pool and
#          streams events through an asyncio queue for WebSocket delivery.
# Dependencies: asyncio, simulator.engine
# Usage: result = await run_simulation_async(config); async for event in stream(config): ...

"""Async wrapper for running DTN simulations in a background thread.

Provides both one-shot simulation execution and live event streaming
through asyncio queues, enabling the WebSocket endpoint to push events
to the frontend in real-time.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import threading
import uuid
from typing import Any

from api.config import MAX_CONCURRENT_SIMULATIONS, RESULTS_DIR
from api.schemas import (
    BundleDetail,
    MetricsResponse,
    NodeDetail,
    SimulationConfig,
    SimulationEvent,
    SimulationResult,
)
from simulator.engine import SimulationCancelledError, SimulationEngine, create_router
from simulator.scenarios import get_scenario_config

logger = logging.getLogger(__name__)

# Number of simulations currently running. Only touched from the event loop
# thread, so a plain counter is enough (and is independent of any loop object).
_active_runs = 0


def try_acquire_slot() -> bool:
    """Reserve a simulation slot.

    Returns:
        True if a slot was reserved (call release_slot() when done), False if
        the server is already running the maximum number of simulations.
    """
    global _active_runs
    if _active_runs >= MAX_CONCURRENT_SIMULATIONS:
        return False
    _active_runs += 1
    return True


def release_slot() -> None:
    """Release a slot reserved by try_acquire_slot()."""
    global _active_runs
    _active_runs = max(0, _active_runs - 1)


def _metrics_to_response(metrics: Any) -> MetricsResponse:
    """Convert SimulationMetrics to a Pydantic MetricsResponse.

    Args:
        metrics: SimulationMetrics from the engine.

    Returns:
        MetricsResponse model.
    """
    return MetricsResponse(
        total_bundles=metrics.total_bundles,
        delivered_bundles=metrics.delivered_bundles,
        dropped_bundles=metrics.dropped_bundles,
        expired_bundles=metrics.expired_bundles,
        delivery_ratio=round(metrics.delivery_ratio, 4),
        policy_denied_bundles=metrics.policy_denied_bundles,
        group=metrics.group,
        readable_ratio=round(metrics.readable_ratio, 4),
        cpabe_backend=metrics.cpabe_backend,
        avg_latency_seconds=round(metrics.avg_latency_seconds, 3),
        bundle_drop_rate=round(metrics.bundle_drop_rate, 4),
        avg_encrypt_overhead_ms=round(metrics.avg_encrypt_overhead_ms, 3),
        avg_decrypt_overhead_ms=round(metrics.avg_decrypt_overhead_ms, 3),
        total_transfers=metrics.total_transfers,
        integrity_failures=metrics.integrity_failures,
        attacks=metrics.attacks,
        avg_transmission_time_ms=round(metrics.avg_transmission_time_ms, 3),
        hop_count_distribution={
            str(k): v for k, v in sorted(metrics.hop_count_distribution.items())
        },
        router_name=metrics.router_name,
        duration=metrics.duration,
        num_nodes=metrics.num_nodes,
    )


def _run_sync(
    config: SimulationConfig,
    event_callback: Any | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[Any, list[dict[str, Any]], dict[str, Any], dict[str, Any], str | None]:
    """Run the simulation synchronously (called from thread pool).

    Every run writes into its own directory, so concurrent requests can never
    overwrite each other's files. The directory is removed afterwards unless a
    PCAP capture was requested (its path is then returned to the caller).

    Args:
        config: Simulation configuration.
        event_callback: Optional callback for event streaming.
        cancel_event: Optional event that aborts the run when set.

    Returns:
        Tuple of (SimulationMetrics, event_log, bundle_details, node_details,
        pcap_path or None).
    """
    router = create_router(config.router)
    custom_payload = config.payload_text.encode("utf-8") if config.payload_text else None
    run_dir = os.path.join(RESULTS_DIR, f"run-{uuid.uuid4().hex[:12]}")
    os.makedirs(run_dir, exist_ok=True)
    keep_dir = False
    try:
        scenario_config = None
        if config.contact_plan:
            scenario_config = get_scenario_config(
                config.scenario, config.nodes, config.duration, config.seed, config.message_rate
            )
            scenario_config["contact_plan"] = config.contact_plan
        engine = SimulationEngine(
            router=router,
            config=scenario_config,
            num_nodes=config.nodes,
            duration=config.duration,
            scenario=config.scenario,
            seed=config.seed,
            message_rate=config.message_rate,
            output_path=run_dir,
            event_callback=event_callback,
            enable_pcap=config.enable_pcap,
            custom_payload=custom_payload,
            verbose=False,
            cancel_event=cancel_event,
            cpabe_backend=config.cpabe_backend,
            attack=config.attack,
            attacker_fraction=config.attacker_fraction,
            relay_verify=config.relay_verify,
            group_bundles=config.group_bundles,
            crypto_slowdown=config.crypto_cpu_slowdown,
        )
        metrics = engine.run()
        pcap_path = (
            os.path.join(run_dir, f"bundles_{config.router}.pcap") if config.enable_pcap else None
        )
        keep_dir = pcap_path is not None
        return (
            metrics,
            engine.get_event_log(),
            engine.get_bundle_details(),
            engine.get_node_details(),
            pcap_path,
        )
    finally:
        if not keep_dir:
            shutil.rmtree(run_dir, ignore_errors=True)


def _build_result(
    metrics: Any,
    event_log: list[dict[str, Any]],
    raw_bundles: dict[str, Any],
    raw_nodes: dict[str, Any],
    pcap_path: str | None,
) -> SimulationResult:
    """Convert raw engine output into the API response model."""
    return SimulationResult(
        metrics=_metrics_to_response(metrics),
        event_log=[SimulationEvent(**evt) for evt in event_log],
        pcap_file=pcap_path,
        bundle_details={k: BundleDetail(**v) for k, v in raw_bundles.items()},
        node_details={k: NodeDetail(**v) for k, v in raw_nodes.items()},
    )


async def run_simulation_async(config: SimulationConfig) -> SimulationResult:
    """Run a simulation asynchronously in a thread pool.

    Args:
        config: Simulation configuration.

    Returns:
        SimulationResult with metrics and event log.
    """
    loop = asyncio.get_running_loop()
    outcome = await loop.run_in_executor(None, _run_sync, config, None, None)
    return _build_result(*outcome)


async def stream_simulation(
    config: SimulationConfig,
    queue: asyncio.Queue[dict[str, Any] | None],
    cancel_event: threading.Event | None = None,
) -> SimulationResult:
    """Run a simulation and stream events through an asyncio queue.

    Events are pushed to the queue in real-time as the simulation runs.
    A None sentinel is always pushed when the run ends, even if it failed or
    was cancelled; the exception then propagates to whoever awaits this task.

    Args:
        config: Simulation configuration.
        queue: Asyncio queue for event streaming.
        cancel_event: Optional event that aborts the run when set (e.g. when
            the WebSocket client disconnects).

    Returns:
        SimulationResult with metrics and event log.
    """
    loop = asyncio.get_running_loop()

    def _event_callback(event_dict: dict[str, Any]) -> None:
        """Thread-safe callback that pushes events to the asyncio queue."""
        loop.call_soon_threadsafe(queue.put_nowait, event_dict)

    try:
        outcome = await loop.run_in_executor(None, _run_sync, config, _event_callback, cancel_event)
    finally:
        loop.call_soon_threadsafe(queue.put_nowait, None)

    return _build_result(*outcome)


__all__ = [
    "SimulationCancelledError",
    "release_slot",
    "run_simulation_async",
    "stream_simulation",
    "try_acquire_slot",
]
