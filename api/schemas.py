# api/schemas.py — Pydantic request/response models for the DTN Simulator API.
# Purpose: Defines typed request and response models for all API endpoints.
# Dependencies: pydantic
# Usage: from api.schemas import SimulationConfig, SimulationResult

"""Pydantic request/response models for the DTN Simulator API."""

from __future__ import annotations

from importlib.util import find_spec
from typing import Any

from pydantic import BaseModel, Field, model_validator

from simulator.scenarios import parse_contact_plan


class SimulationConfig(BaseModel):
    """Request model for POST /simulate.

    Attributes:
        router: Routing algorithm name.
        nodes: Number of network nodes.
        duration: Simulation duration in seconds.
        scenario: Preset scenario name.
        seed: Random seed for reproducibility.
        message_rate: Messages per minute generation rate.
        enable_pcap: Whether to generate a PCAP capture file.
        contact_plan: Optional scheduled contacts (required for the cgr router).
    """

    router: str = Field(default="epidemic", pattern="^(epidemic|prophet|spray|cgr)$")
    nodes: int = Field(default=10, ge=3, le=50)
    duration: int = Field(default=3600, ge=60, le=7200)
    scenario: str = Field(
        default="disaster",
        pattern="^(deepspace|disaster|military|custom)$",
    )
    seed: int = Field(default=42, ge=0)
    message_rate: float = Field(default=1.0, ge=0.1, le=10.0)
    enable_pcap: bool = Field(default=False)
    cpabe_backend: str = Field(
        default="simulated",
        pattern="^(simulated|bsw07|bsw07-bn254)$",
        description=(
            "CP-ABE implementation. 'simulated' is a fast stand-in that is NOT secure; "
            "'bsw07' is real CP-ABE on BLS12-381 and 'bsw07-bn254' on the legacy BN254 "
            "curve; both are slow (limited to small runs)."
        ),
    )
    attack: str | None = Field(
        default=None,
        pattern="^(blackhole|tamper|forge|insider)$",
        description="Compromise some nodes with this attack (see simulator.attacks).",
    )
    attacker_fraction: float = Field(default=0.2, ge=0.0, le=0.5)
    relay_verify: bool = Field(
        default=False,
        description=(
            "Honest nodes check the source signature of every copy they receive and refuse "
            "modified or forged ones (otherwise only the destination checks)."
        ),
    )
    contact_plan: list[dict[str, Any]] | None = Field(
        default=None,
        max_length=5000,
        description=(
            "Scheduled contacts instead of random ones: a list of {node_a, node_b, start, end, "
            "bandwidth_bps?, delay_s?} (node ids node-0 ... node-<nodes-1>). Required by the "
            "'cgr' router."
        ),
    )
    group_bundles: bool = Field(
        default=False,
        description=(
            "Every bundle is a group bundle: CP-ABE only, readable by every node whose "
            "attributes satisfy the policy. Epidemic or Spray-and-Wait router only. With the simulated CP-ABE "
            "backend such bundles are NOT confidential."
        ),
    )
    crypto_cpu_slowdown: float = Field(
        default=0.0,
        ge=0.0,
        le=1000.0,
        description=(
            "Charge simulated time for cryptography (0 = free). Reference encrypt/decrypt "
            "times of the chosen CP-ABE backend are multiplied by this factor to model a "
            "slower processor."
        ),
    )
    payload_text: str | None = Field(
        default=None,
        max_length=1_048_576,
        description="Optional custom payload text (max 1MB).",
    )

    @model_validator(mode="after")
    def _check_contact_plan(self) -> SimulationConfig:
        """Validate the plan against the node count; the cgr router needs one."""
        if self.group_bundles and self.router not in ("epidemic", "spray"):
            raise ValueError("group bundles can only be carried by the epidemic or spray router")
        if self.group_bundles and self.attack == "forge":
            raise ValueError("the forge attack is not supported with group bundles")
        if self.router == "cgr" and not self.contact_plan:
            raise ValueError("the 'cgr' router needs a contact_plan")
        if self.contact_plan:
            parse_contact_plan(self.contact_plan, self.nodes, float(self.duration))
        return self

    @model_validator(mode="after")
    def _check_real_abe_limits(self) -> SimulationConfig:
        """The real CP-ABE backend is ~100x slower: allow it only for small runs."""
        if self.cpabe_backend.startswith("bsw07"):
            if find_spec("py_ecc") is None:
                raise ValueError(
                    f"cpabe_backend '{self.cpabe_backend}' is not installed on this server"
                )
            if self.nodes > 20 or self.duration > 1800 or self.message_rate > 2.0:
                raise ValueError(
                    f"cpabe_backend '{self.cpabe_backend}' is limited to nodes <= 20, duration <= 1800 "
                    "and message_rate <= 2.0"
                )
        return self


class MetricsResponse(BaseModel):
    """Simulation metrics summary.

    Attributes:
        total_bundles: Total bundles generated.
        delivered_bundles: Bundles successfully delivered.
        dropped_bundles: Bundles dropped (buffer full, hop limit).
        expired_bundles: Bundles expired (TTL).
        delivery_ratio: Fraction of bundles delivered.
        policy_denied_bundles: Delivered bundles the destination's attributes could not read.
        readable_ratio: Fraction of bundles delivered and readable.
        cpabe_backend: The CP-ABE backend of the run (``simulated`` is not secure).
        avg_latency_seconds: Average delivery latency.
        bundle_drop_rate: Fraction of bundles dropped/expired.
        avg_encrypt_overhead_ms: Average encryption time.
        avg_decrypt_overhead_ms: Average decryption time.
        total_transfers: Total bundle transfers between nodes.
        hop_count_distribution: Histogram of hop counts.
        router_name: Routing algorithm used.
        duration: Simulation duration.
        num_nodes: Number of nodes.
    """

    total_bundles: int = 0
    delivered_bundles: int = 0
    dropped_bundles: int = 0
    expired_bundles: int = 0
    delivery_ratio: float = 0.0
    policy_denied_bundles: int = 0
    group: dict[str, float] = {}
    readable_ratio: float = 0.0
    cpabe_backend: str = "none"
    avg_latency_seconds: float = 0.0
    bundle_drop_rate: float = 0.0
    avg_encrypt_overhead_ms: float = 0.0
    avg_decrypt_overhead_ms: float = 0.0
    total_transfers: int = 0
    integrity_failures: int = 0
    attacks: dict[str, int] = {}
    avg_transmission_time_ms: float = 0.0
    hop_count_distribution: dict[str, int] = {}
    router_name: str = ""
    duration: int = 0
    num_nodes: int = 0


class SimulationEvent(BaseModel):
    """A single simulation event (streamed via WebSocket).

    Attributes:
        type: Event type string.
        time: Simulation timestamp.
        node_from: Source node ID.
        node_to: Destination node ID.
        bundle_id: Bundle identifier.
        event_data: Additional event-specific data.
    """

    type: str = ""
    time: float = 0.0
    node_from: str = ""
    node_to: str = ""
    bundle_id: str = ""
    event_data: dict = {}


class HopEntry(BaseModel):
    """A single hop in a bundle's path."""

    from_node: str = ""
    to_node: str = ""
    time: float = 0.0
    transmission_time_ms: float = 0.0


class BundleDetail(BaseModel):
    """Detailed information for a single bundle (inspector panel)."""

    bundle_id: str = ""
    source: str = ""
    destination: str = ""
    creation_time: float = 0.0
    delivered: bool = False
    delivery_time: float | None = None
    expired: bool = False
    dropped: bool = False
    hop_count: int = 0
    hop_history: list[HopEntry] = []
    encrypt_time_ms: float = 0.0
    decrypt_time_ms: float | None = None
    transmission_time_ms: float = 0.0
    payload_size_bytes: int = 0
    payload_hash: str = ""
    integrity_verified: bool | None = None
    cpabe_policy: str = ""
    policy_denied: bool = False
    plaintext_preview: str = ""
    encrypted_preview: str | None = None


class NodeDetail(BaseModel):
    """Detailed information for a single node (inspector panel)."""

    node_id: str = ""
    attributes: list[str] = []
    delivered_count: int = 0
    buffer_count: int = 0
    rsa_public_key_pem: str = ""
    attack: str | None = None


class SimulationResult(BaseModel):
    """Response model for POST /simulate.

    Attributes:
        metrics: Simulation metrics summary.
        event_log: List of all simulation events.
        pcap_file: Path to PCAP file if capture was enabled.
        bundle_details: Per-bundle detail data for inspector panel.
        node_details: Per-node detail data for inspector panel.
    """

    metrics: MetricsResponse
    event_log: list[SimulationEvent] = []
    pcap_file: str | None = None
    bundle_details: dict[str, BundleDetail] = {}
    node_details: dict[str, NodeDetail] = {}


class ScenarioInfo(BaseModel):
    """Description of a preset scenario.

    Attributes:
        key: Scenario identifier string.
        name: Human-readable scenario name.
        description: Short description of the scenario.
    """

    key: str
    name: str
    description: str


class HealthResponse(BaseModel):
    """Response model for GET /health.

    Attributes:
        status: Service status string.
        version: API version string.
    """

    status: str = "ok"
    version: str = "0.5.0"
