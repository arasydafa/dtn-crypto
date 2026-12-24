# api/router.py — API route definitions for the DTN Simulator.
# Purpose: Defines all FastAPI routes: POST /simulate, GET /scenarios,
#          GET /health, and WebSocket /ws/live.
# Dependencies: fastapi, api.schemas, api.simulator, api.scenarios
# Usage: Include this router in the FastAPI app: app.include_router(api_router)

"""API route definitions for the DTN Simulator."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from api.config import is_origin_allowed
from api.scenarios import get_presets
from api.schemas import (
    HealthResponse,
    ScenarioInfo,
    SimulationConfig,
    SimulationResult,
)
from api.simulator import (
    SimulationCancelledError,
    release_slot,
    run_simulation_async,
    stream_simulation,
    try_acquire_slot,
)

logger = logging.getLogger(__name__)

API_VERSION = "0.2.0"
_CONFIG_TIMEOUT_S = 15.0

api_router = APIRouter()


@api_router.post("/simulate", response_model=SimulationResult)
async def simulate(config: SimulationConfig) -> SimulationResult:
    """Run a DTN simulation with the given configuration.

    Args:
        config: Simulation parameters (router, nodes, duration, etc.).

    Returns:
        SimulationResult containing metrics and the full event log.

    Raises:
        HTTPException: 429 if the server is already running its maximum
            number of concurrent simulations.
    """
    if not try_acquire_slot():
        raise HTTPException(status_code=429, detail="Server busy: too many simulations running")
    try:
        return await run_simulation_async(config)
    finally:
        release_slot()


@api_router.get("/scenarios", response_model=list[ScenarioInfo])
async def scenarios() -> list[ScenarioInfo]:
    """Get available preset scenario configurations.

    Returns:
        List of scenario descriptions with key, name, and description.
    """
    return get_presets()


@api_router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Health check endpoint.

    Returns:
        Service status and version.
    """
    return HealthResponse(status="ok", version=API_VERSION)


@api_router.websocket("/ws/live")
async def websocket_live(websocket: WebSocket) -> None:
    """WebSocket endpoint for real-time simulation event streaming.

    Protocol:
    1. Client connects and sends a JSON SimulationConfig message.
    2. Server starts the simulation and streams SimulationEvent objects.
    3. Server sends a final {"type": "FINAL_RESULT", ...} message.
    4. Connection closes after simulation completes.

    Connections from foreign browser origins are refused (CORS does not
    protect WebSockets), and the run is cancelled if the client disconnects.
    """
    if not is_origin_allowed(websocket.headers.get("origin"), websocket.headers.get("host")):
        await websocket.close(code=1008)
        return

    await websocket.accept()

    slot_held = False
    cancel_event = threading.Event()
    watcher: asyncio.Task[None] | None = None

    async def _watch_disconnect() -> None:
        """Cancel the simulation as soon as the client goes away."""
        try:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break
        except Exception:
            pass
        cancel_event.set()

    try:
        raw_config = await asyncio.wait_for(websocket.receive_text(), timeout=_CONFIG_TIMEOUT_S)
        try:
            config = SimulationConfig(**json.loads(raw_config))
        except (json.JSONDecodeError, TypeError):
            await websocket.send_json({"error": "Invalid JSON configuration"})
            return
        except ValidationError as exc:
            # Say *why*: e.g. the real CP-ABE backends are limited to small runs.
            reason = "; ".join(
                str(e["msg"]).removeprefix("Value error, ") for e in exc.errors()[:2]
            )
            await websocket.send_json({"error": f"Invalid simulation configuration: {reason}"})
            return

        if not try_acquire_slot():
            await websocket.send_json({"error": "Server busy: too many simulations running"})
            return
        slot_held = True

        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        sim_task = asyncio.create_task(stream_simulation(config, queue, cancel_event))
        watcher = asyncio.create_task(_watch_disconnect())

        while True:
            event = await queue.get()
            if event is None:
                break
            await websocket.send_json(event)

        result = await sim_task
        await websocket.send_json(
            {
                "type": "FINAL_RESULT",
                "metrics": result.metrics.model_dump(),
                "bundle_details": {k: v.model_dump() for k, v in result.bundle_details.items()},
                "node_details": {k: v.model_dump() for k, v in result.node_details.items()},
            }
        )

    except (WebSocketDisconnect, SimulationCancelledError):
        logger.info("WebSocket client disconnected")
    except TimeoutError:
        await _safe_send(websocket, {"error": "Timed out waiting for configuration"})
    except Exception:
        logger.exception("WebSocket error")
        await _safe_send(websocket, {"error": "Internal server error"})
    finally:
        cancel_event.set()
        if watcher is not None:
            watcher.cancel()
        if slot_held:
            release_slot()
        try:
            await websocket.close()
        except Exception:
            pass


async def _safe_send(websocket: WebSocket, payload: dict[str, Any]) -> None:
    """Send JSON, ignoring a connection that is already gone."""
    try:
        await websocket.send_json(payload)
    except Exception:
        pass
