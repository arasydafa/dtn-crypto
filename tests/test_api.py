# tests/test_api.py — Unit tests for the FastAPI simulator API.
# Purpose: Tests all API endpoints: POST /simulate, GET /scenarios,
#          GET /health, and basic schema validation.
# Dependencies: pytest, httpx, fastapi
# Usage: pytest tests/test_api.py -v

"""Tests for the FastAPI simulator API."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import app

client = TestClient(app)


class TestHealthEndpoint:
    """Tests for GET /health."""

    def test_health_returns_ok(self) -> None:
        """Health endpoint returns status ok."""
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert "version" in data

    def test_health_has_version(self) -> None:
        """Health endpoint includes version string."""
        resp = client.get("/health")
        data = resp.json()
        assert data["version"] == "0.4.0"


class TestScenariosEndpoint:
    """Tests for GET /scenarios."""

    def test_scenarios_returns_list(self) -> None:
        """Scenarios endpoint returns a list of presets."""
        resp = client.get("/scenarios")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) >= 3

    def test_scenarios_have_required_fields(self) -> None:
        """Each scenario has key, name, and description."""
        resp = client.get("/scenarios")
        data = resp.json()
        for scenario in data:
            assert "key" in scenario
            assert "name" in scenario
            assert "description" in scenario

    def test_scenarios_include_deepspace(self) -> None:
        """Scenarios include the deep space preset."""
        resp = client.get("/scenarios")
        data = resp.json()
        keys = [s["key"] for s in data]
        assert "deepspace" in keys

    def test_scenarios_include_disaster(self) -> None:
        """Scenarios include the disaster recovery preset."""
        resp = client.get("/scenarios")
        data = resp.json()
        keys = [s["key"] for s in data]
        assert "disaster" in keys

    def test_scenarios_include_military(self) -> None:
        """Scenarios include the military tactical preset."""
        resp = client.get("/scenarios")
        data = resp.json()
        keys = [s["key"] for s in data]
        assert "military" in keys


class TestSimulateEndpoint:
    """Tests for POST /simulate."""

    def test_simulate_with_defaults(self) -> None:
        """Simulation runs with default parameters."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 5,
                "duration": 120,
                "scenario": "disaster",
                "seed": 42,
                "message_rate": 0.5,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "metrics" in data
        assert "event_log" in data

    def test_simulate_metrics_structure(self) -> None:
        """Simulation result contains expected metric fields."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 5,
                "duration": 120,
                "scenario": "disaster",
                "seed": 42,
                "message_rate": 0.5,
            },
        )
        metrics = resp.json()["metrics"]
        assert "total_bundles" in metrics
        assert "delivered_bundles" in metrics
        assert "delivery_ratio" in metrics
        assert "avg_latency_seconds" in metrics
        assert "avg_encrypt_overhead_ms" in metrics
        assert "avg_decrypt_overhead_ms" in metrics
        assert "router_name" in metrics

    def test_simulate_prophet_router(self) -> None:
        """Simulation runs with PRoPHET router."""
        resp = client.post(
            "/simulate",
            json={
                "router": "prophet",
                "nodes": 5,
                "duration": 120,
                "scenario": "disaster",
                "seed": 42,
                "message_rate": 0.5,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["metrics"]["router_name"] == "prophet"

    def test_simulate_spray_router(self) -> None:
        """Simulation runs with Spray-and-Wait router."""
        resp = client.post(
            "/simulate",
            json={
                "router": "spray",
                "nodes": 5,
                "duration": 120,
                "scenario": "disaster",
                "seed": 42,
                "message_rate": 0.5,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["metrics"]["router_name"] == "spray"

    def test_simulate_deepspace_scenario(self) -> None:
        """Simulation runs with deepspace scenario."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 5,
                "duration": 120,
                "scenario": "deepspace",
                "seed": 42,
                "message_rate": 0.5,
            },
        )
        assert resp.status_code == 200

    def test_simulate_military_scenario(self) -> None:
        """Simulation runs with military scenario."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 5,
                "duration": 120,
                "scenario": "military",
                "seed": 42,
                "message_rate": 0.5,
            },
        )
        assert resp.status_code == 200

    def test_simulate_reproducible_with_seed(self) -> None:
        """Two runs with the same seed produce the same results."""
        config = {
            "router": "epidemic",
            "nodes": 5,
            "duration": 120,
            "scenario": "disaster",
            "seed": 99,
            "message_rate": 0.5,
        }
        resp1 = client.post("/simulate", json=config)
        resp2 = client.post("/simulate", json=config)
        m1 = resp1.json()["metrics"]
        m2 = resp2.json()["metrics"]
        assert m1["total_bundles"] == m2["total_bundles"]
        assert m1["delivered_bundles"] == m2["delivered_bundles"]
        assert m1["delivery_ratio"] == m2["delivery_ratio"]

    def test_simulate_event_log_not_empty(self) -> None:
        """Simulation produces a non-empty event log."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 5,
                "duration": 300,
                "scenario": "disaster",
                "seed": 42,
                "message_rate": 1.0,
            },
        )
        events = resp.json()["event_log"]
        assert len(events) > 0

    def test_simulate_event_log_has_types(self) -> None:
        """Event log contains expected event types."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 8,
                "duration": 600,
                "scenario": "disaster",
                "seed": 42,
                "message_rate": 1.0,
            },
        )
        events = resp.json()["event_log"]
        types = {e["type"] for e in events}
        assert "BUNDLE_CREATE" in types
        assert "CONTACT_START" in types

    def test_simulate_invalid_router_rejected(self) -> None:
        """Invalid router name is rejected with 422."""
        resp = client.post(
            "/simulate",
            json={
                "router": "invalid",
                "nodes": 5,
                "duration": 120,
            },
        )
        assert resp.status_code == 422

    def test_simulate_nodes_too_low_rejected(self) -> None:
        """Node count below minimum is rejected."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 1,
                "duration": 120,
            },
        )
        assert resp.status_code == 422

    def test_simulate_duration_too_low_rejected(self) -> None:
        """Duration below minimum is rejected."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 5,
                "duration": 10,
            },
        )
        assert resp.status_code == 422

    def test_simulate_has_integrity_failures_field(self) -> None:
        """Metrics response includes integrity_failures."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 3,
                "duration": 60,
                "seed": 42,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "integrity_failures" in data["metrics"]
        assert isinstance(data["metrics"]["integrity_failures"], int)

    def test_simulate_has_transmission_time_field(self) -> None:
        """Metrics response includes avg_transmission_time_ms."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 3,
                "duration": 60,
                "seed": 42,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "avg_transmission_time_ms" in data["metrics"]
        assert isinstance(data["metrics"]["avg_transmission_time_ms"], (int, float))

    def test_simulate_with_custom_payload_text(self) -> None:
        """Simulation with custom payload_text works."""
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 3,
                "duration": 60,
                "seed": 42,
                "payload_text": "Hello DTN thesis!",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["metrics"]["total_bundles"] >= 0

    def test_simulate_rejects_oversized_payload(self) -> None:
        """Payload text exceeding 1MB is rejected."""
        huge_text = "x" * 1_048_577
        resp = client.post(
            "/simulate",
            json={
                "router": "epidemic",
                "nodes": 3,
                "duration": 60,
                "payload_text": huge_text,
            },
        )
        assert resp.status_code == 422


class TestStreamingFailure:
    """A failing simulation must not leave the WebSocket handler hanging."""

    def test_stream_simulation_always_signals_completion(self) -> None:
        """stream_simulation pushes the None sentinel even when the run raises."""
        import asyncio
        from unittest import mock

        from api.schemas import SimulationConfig
        from api.simulator import stream_simulation

        async def scenario() -> None:
            queue: asyncio.Queue = asyncio.Queue()
            with mock.patch("api.simulator._run_sync", side_effect=RuntimeError("boom")):
                try:
                    await stream_simulation(SimulationConfig(nodes=3, duration=60), queue)
                except RuntimeError:
                    pass
            assert await asyncio.wait_for(queue.get(), timeout=2) is None

        asyncio.run(scenario())

    def test_websocket_reports_error_when_simulation_fails(self) -> None:
        """The client receives an error message instead of hanging."""
        from unittest import mock

        with mock.patch("api.simulator._run_sync", side_effect=RuntimeError("boom")):
            with client.websocket_connect("/ws/live") as ws:
                ws.send_json({"router": "epidemic", "nodes": 3, "duration": 60})
                msg = ws.receive_json()
        assert msg == {"error": "Internal server error"}


class TestWebSocketOrigin:
    """CORS does not protect WebSockets, so the server checks Origin itself."""

    def _connect(self, origin: str | None, host: str = "testserver"):  # type: ignore[no-untyped-def]
        headers = {"host": host}
        if origin is not None:
            headers["origin"] = origin
        return client.websocket_connect("/ws/live", headers=headers)

    def test_foreign_origin_is_rejected(self) -> None:
        from starlette.websockets import WebSocketDisconnect

        with pytest.raises(WebSocketDisconnect) as exc:
            with self._connect("https://evil.example"):
                pass
        assert exc.value.code == 1008

    @pytest.mark.parametrize("origin", [None, "http://localhost:5173", "http://testserver"])
    def test_allowed_origins_are_accepted(self, origin: str | None) -> None:
        with self._connect(origin) as ws:
            ws.send_text("not json")
            assert ws.receive_json() == {"error": "Invalid JSON configuration"}

    def test_invalid_configuration_is_reported(self) -> None:
        with self._connect(None) as ws:
            ws.send_json({"router": "nope"})
            error = ws.receive_json()["error"]
            assert error.startswith("Invalid simulation configuration: ")
            assert "router" not in error or len(error) > 40  # a reason follows the prefix


class TestConcurrencyLimit:
    """The server refuses work beyond MAX_CONCURRENT_SIMULATIONS."""

    def test_rest_returns_429_when_busy(self) -> None:
        from unittest import mock

        with mock.patch("api.router.try_acquire_slot", return_value=False):
            resp = client.post("/simulate", json={"nodes": 3, "duration": 60})
        assert resp.status_code == 429

    def test_websocket_reports_busy(self) -> None:
        from unittest import mock

        with mock.patch("api.router.try_acquire_slot", return_value=False):
            with client.websocket_connect("/ws/live") as ws:
                ws.send_json({"nodes": 3, "duration": 60})
                assert "busy" in ws.receive_json()["error"].lower()

    def test_slots_are_released_after_runs(self) -> None:
        import api.simulator as sim

        before = sim._active_runs
        client.post("/simulate", json={"nodes": 3, "duration": 60})
        with client.websocket_connect("/ws/live") as ws:
            ws.send_json({"nodes": 3, "duration": 60})
            while ws.receive_json().get("type") != "FINAL_RESULT":
                pass
        # Failed runs must release their slot as well.
        from unittest import mock

        with mock.patch("api.simulator._run_sync", side_effect=RuntimeError("boom")):
            resp = TestClient(app, raise_server_exceptions=False).post(
                "/simulate", json={"nodes": 3, "duration": 60}
            )
        assert resp.status_code == 500
        assert sim._active_runs == before


class TestRunIsolation:
    """Each run writes to its own directory."""

    def test_pcap_path_is_unique_per_run_and_exists(self, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
        import api.simulator as sim

        monkeypatch.setattr(sim, "RESULTS_DIR", str(tmp_path))
        body = {"nodes": 3, "duration": 120, "enable_pcap": True}
        paths = [client.post("/simulate", json=body).json()["pcap_file"] for _ in range(2)]
        assert paths[0] != paths[1]
        assert all(Path(p).is_file() for p in paths)

    def test_no_files_left_without_pcap(self, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
        import api.simulator as sim

        monkeypatch.setattr(sim, "RESULTS_DIR", str(tmp_path))
        resp = client.post("/simulate", json={"nodes": 3, "duration": 120})
        assert resp.status_code == 200
        assert resp.json()["pcap_file"] is None
        assert list(tmp_path.iterdir()) == []

    def test_disconnect_cancels_simulation(self) -> None:
        import threading
        from unittest import mock

        seen: list[threading.Event] = []

        def fake_run(config, cb, cancel):  # type: ignore[no-untyped-def]
            seen.append(cancel)
            assert cancel.wait(timeout=10), "client disconnect should set the cancel event"
            raise RuntimeError("cancelled")

        with mock.patch("api.simulator._run_sync", fake_run):
            with client.websocket_connect("/ws/live") as ws:
                ws.send_json({"nodes": 3, "duration": 60})
            # context exit closes the socket
        assert seen and seen[0].wait(timeout=10)


class TestCpabeBackendField:
    """The slow real CP-ABE backend is opt-in and bounded."""

    def test_default_is_simulated(self) -> None:
        from api.schemas import SimulationConfig

        assert SimulationConfig().cpabe_backend == "simulated"

    def test_unknown_backend_is_rejected(self) -> None:
        resp = client.post("/simulate", json={"cpabe_backend": "magic"})
        assert resp.status_code == 422

    def test_real_backend_is_limited_to_small_runs(self) -> None:
        pytest.importorskip("py_ecc")
        for backend in ("bsw07", "bsw07-bn254"):
            for extra in ({"nodes": 30}, {"duration": 3600}, {"message_rate": 5.0}):
                resp = client.post("/simulate", json={"cpabe_backend": backend, **extra})
                assert resp.status_code == 422, (backend, extra)

    def test_both_real_curves_run_small_simulations(self) -> None:
        pytest.importorskip("py_ecc")
        for backend in ("bsw07", "bsw07-bn254"):
            resp = client.post(
                "/simulate",
                json={"cpabe_backend": backend, "nodes": 4, "duration": 300, "message_rate": 1.0},
            )
            assert resp.status_code == 200, backend

    def test_real_backend_small_run_works(self) -> None:
        pytest.importorskip("py_ecc")
        resp = client.post(
            "/simulate",
            json={"cpabe_backend": "bsw07", "nodes": 4, "duration": 300, "message_rate": 1.0},
        )
        assert resp.status_code == 200
        assert resp.json()["metrics"]["total_bundles"] > 0


class TestConfigErrorsExplainThemselves:
    """The UI shows the server's message, so it has to say what to change."""

    def test_websocket_explains_the_real_backend_limits(self) -> None:
        pytest.importorskip("py_ecc")
        with client.websocket_connect("/ws/live") as ws:
            ws.send_json({"cpabe_backend": "bsw07", "nodes": 30})
            error = ws.receive_json()["error"]
        assert "nodes <= 20" in error and "duration <= 1800" in error and "bsw07" in error
        assert "Value error" not in error  # no pydantic noise


_PLAN = [
    {"node_a": "node-0", "node_b": "node-1", "start": 100, "end": 400},
    {"node_a": "node-1", "node_b": "node-2", "start": 600, "end": 900, "delay_s": 2},
]
_BASE = {"nodes": 3, "duration": 1200, "message_rate": 0.5, "seed": 3}


class TestContactPlan:
    def test_cgr_over_a_plan(self) -> None:
        resp = client.post("/simulate", json={**_BASE, "router": "cgr", "contact_plan": _PLAN})
        assert resp.status_code == 200, resp.text
        assert resp.json()["metrics"]["router_name"] == "cgr"

    def test_cgr_without_a_plan_is_rejected(self) -> None:
        assert client.post("/simulate", json={**_BASE, "router": "cgr"}).status_code == 422

    def test_plan_with_unknown_node_is_rejected(self) -> None:
        bad = [{"node_a": "node-0", "node_b": "node-9", "start": 1, "end": 5}]
        resp = client.post("/simulate", json={**_BASE, "contact_plan": bad})
        assert resp.status_code == 422

    def test_other_routers_accept_a_plan(self) -> None:
        resp = client.post("/simulate", json={**_BASE, "contact_plan": _PLAN})
        assert resp.status_code == 200


def test_relay_verify_is_accepted_and_reported() -> None:
    resp = client.post(
        "/simulate",
        json={**_BASE, "attack": "tamper", "attacker_fraction": 0.4, "relay_verify": True},
    )
    assert resp.status_code == 200, resp.text
    attacks = resp.json()["metrics"]["attacks"]
    assert attacks.get("relay_false_positive", 0) == 0


def test_details_say_which_bundles_the_policy_withheld_and_which_nodes_are_compromised() -> None:
    resp = client.post(
        "/simulate",
        json={
            "nodes": 10,
            "duration": 1800,
            "message_rate": 2.0,
            "seed": 4,
            "attack": "tamper",
            "attacker_fraction": 0.2,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    denied = [b for b in data["bundle_details"].values() if b["policy_denied"]]
    assert len(denied) == data["metrics"]["policy_denied_bundles"] > 0
    assert all(b["delivered"] and b["plaintext_preview"] == "" for b in denied)
    readable = [
        b for b in data["bundle_details"].values() if b["delivered"] and not b["policy_denied"]
    ]
    assert readable and all(b["plaintext_preview"] for b in readable)
    attacked = [n for n in data["node_details"].values() if n["attack"]]
    assert len(attacked) == 2 and {n["attack"] for n in attacked} == {"tamper"}


def test_group_bundles_through_the_api() -> None:
    ok = client.post(
        "/simulate",
        json={"nodes": 10, "duration": 1200, "message_rate": 2.0, "seed": 4, "group_bundles": True},
    )
    assert ok.status_code == 200, ok.text
    g = ok.json()["metrics"]["group"]
    assert g["bundles"] > 0 and 0 < g["reach_ratio"] <= 1
    assert (
        client.post("/simulate", json={"group_bundles": True, "router": "spray"}).status_code == 200
    )
    bad = client.post("/simulate", json={"group_bundles": True, "router": "prophet"})
    assert bad.status_code == 422
