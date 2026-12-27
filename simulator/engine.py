# simulator/engine.py — Discrete event simulation engine for DTN.
# Purpose: Implements the core simulation loop using a priority queue (heapq).
#          Manages contact events, bundle creation, delivery, expiration, and
#          routing algorithm dispatch. Supports event callbacks for WebSocket
#          streaming and PCAP capture for Wireshark analysis.
# Dependencies: heapq, simulator.models, simulator.routers, simulator.crypto_layer,
#               simulator.metrics, simulator.scenarios, simulator.pcap_logger
# Usage: engine = SimulationEngine(config); engine.run()

"""Discrete-event simulation engine for DTN networks.

Uses a priority queue (heapq) to process events in chronological order.
Integrates routing algorithms, cryptographic operations, metric collection,
optional PCAP bundle protocol capture, and real-time event streaming.
"""

from __future__ import annotations

import heapq
import json
import logging
import os
import random
import threading
import time as wallclock
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from dtn_crypto.cpabe import Policy, PolicyAttributeMatcher
from simulator.attacks import (
    ATTACKS,
    FORGE_PROBABILITY,
    assign_attackers,
    tamper_bundle,
    try_abe_bypass,
)
from simulator.crypto_cost import CryptoCost
from simulator.crypto_layer import CryptoLayer
from simulator.metrics import MetricsCollector, SimulationMetrics
from simulator.models import EventType, Node, SimBundle, SimEvent
from simulator.pcap_logger import PcapBundleLogger
from simulator.routers.base import BaseRouter
from simulator.routers.cgr import CGRRouter
from simulator.routers.epidemic import EpidemicRouter
from simulator.routers.prophet import PRoPHETRouter
from simulator.routers.spray import SprayAndWaitRouter
from simulator.scenarios import (
    assign_node_attributes,
    generate_contact_schedule,
    get_scenario_config,
    parse_contact_plan,
)

logger = logging.getLogger(__name__)


@dataclass
class _Contact:
    """Link state of a contact that is currently up.

    Each direction is a serial link: bundles are sent back to back, and a bundle
    must be fully transmitted before ``end``. ``sending_until`` remembers when
    each sender's link becomes free, across the bundles planned at different
    times during the same contact.
    """

    a: str
    b: str
    end: float
    bandwidth_bps: float
    delay_s: float
    sending_until: dict[str, float] = field(default_factory=dict)


class SimulationCancelledError(Exception):
    """Raised inside the engine when its cancel event is set."""


def create_router(router_name: str, **params: Any) -> BaseRouter:
    """Create a routing algorithm instance by name.

    Args:
        router_name: One of "epidemic", "prophet", "spray", "cgr".
        **params: Constructor options of that router (e.g. ``aging_interval`` for PRoPHET).

    Returns:
        A BaseRouter subclass instance.

    Raises:
        ValueError: If the router name is not recognized.
    """
    routers: dict[str, type[BaseRouter]] = {
        "epidemic": EpidemicRouter,
        "cgr": CGRRouter,
        "prophet": PRoPHETRouter,
        "spray": SprayAndWaitRouter,
    }
    if router_name not in routers:
        raise ValueError(f"Unknown router: '{router_name}'. Available: {', '.join(routers.keys())}")
    return routers[router_name](**params)


class SimulationEngine:
    """Discrete-event simulation engine for DTN networks.

    Manages the simulation lifecycle: node initialization, event scheduling,
    routing algorithm dispatch, crypto operations, metric collection,
    optional PCAP capture, and real-time event streaming via callbacks.

    Args:
        router: The routing algorithm to use.
        num_nodes: Number of nodes in the network.
        duration: Simulation duration in seconds.
        scenario: Scenario name for configuration.
        seed: Random seed for reproducibility.
        message_rate: Messages per minute generation rate.
        config: Optional custom configuration dict (overrides scenario).
        output_path: Directory for results output.
        event_callback: Optional callback for live event streaming.
        enable_pcap: If True, write BPv7 frames to a PCAP file.
        live_udp: If True, also send live UDP packets on localhost.
        rsa_key_pool: RSA key pairs shared between runs (used by batches to avoid
            regenerating keys); see ``CryptoLayer``.
        relay_verify: If True, every honest node checks the source signature of a copy
            when it receives it and refuses copies that fail (modified or forged ones),
            instead of leaving that to the destination. Off by default.
        group_bundles: If True, every bundle is a *group* bundle: CP-ABE only (no
            per-destination outer layer), addressed to everyone whose attributes satisfy
<<<<<<< HEAD
            the policy. Reach is reported separately in ``metrics.group``. Epidemic or
            Spray-and-Wait routing only; not combined with the ``forge`` attack.
=======
            the policy. Reach is reported separately in ``metrics.group``. Epidemic routing
            only; not combined with the ``forge`` attack.
        crypto_slowdown: If above 0, charge simulated time for cryptography: a new bundle
            can be forwarded only after its encryption time, and a delivery completes after
            the decryption time. The reference times (see ``simulator.crypto_cost``) are
            multiplied by this factor, so it models a slower processor. 0 (default) means
            cryptography is free in simulated time, as before.
>>>>>>> 062e01e (feat: optional cryptography cost in simulated time)
    """

    def __init__(
        self,
        router: BaseRouter,
        num_nodes: int = 10,
        duration: int = 3600,
        scenario: str = "disaster",
        seed: int = 42,
        message_rate: float = 1.0,
        config: dict[str, Any] | None = None,
        output_path: str = "./results/",
        event_callback: Callable[[dict[str, Any]], None] | None = None,
        enable_pcap: bool = False,
        live_udp: bool = False,
        custom_payload: bytes | None = None,
        verbose: bool = True,
        cancel_event: threading.Event | None = None,
        cpabe_backend: str = "simulated",
        attackers: dict[str, str] | None = None,
        attack: str | None = None,
        attacker_fraction: float = 0.2,
        rsa_key_pool: list[tuple[Any, Any]] | None = None,
        relay_verify: bool = False,
        group_bundles: bool = False,
        crypto_slowdown: float = 0.0,
    ) -> None:
        """Initialize the simulation engine.

        Args:
            router: Routing algorithm instance.
            num_nodes: Number of network nodes.
            duration: Simulation duration in seconds.
            scenario: Scenario name.
            seed: Random seed.
            message_rate: Messages per minute.
            config: Optional custom config dict.
            output_path: Results output directory.
            event_callback: Optional callback invoked on every event for live
                streaming (e.g., to a WebSocket). Receives an event dict.
            enable_pcap: If True, write BPv7 bundle frames to a PCAP file.
            live_udp: If True and enable_pcap is True, also send live UDP
                packets on localhost for real-time Wireshark capture.
            custom_payload: Optional payload used for every bundle.
            verbose: If False, suppress console progress output.
            cancel_event: Optional event; when set, the run aborts with
                SimulationCancelledError at the next event boundary.
            cpabe_backend: ``"simulated"`` (fast stand-in, not secure) or
                ``"bsw07"`` (real CP-ABE; slow).
            attackers: Optional mapping node id -> attack name (see
                :mod:`simulator.attacks`); overrides ``config['attackers']``.
            attack: Convenience: compromise ``attacker_fraction`` of the nodes
                with this attack (chosen reproducibly from the seed).
            attacker_fraction: Fraction of nodes compromised when ``attack`` is set.
        """
        self.router = router
        self._rsa_key_pool = rsa_key_pool
        self._relay_verify = relay_verify
        self._group_bundles = group_bundles
        self._crypto_cost = CryptoCost(cpabe_backend, crypto_slowdown)
        self.seed = seed
        self.output_path = output_path
        self._rng = random.Random(seed)
        self._event_callback = event_callback
        self._enable_pcap = enable_pcap
        self._live_udp = live_udp
        self._custom_payload = custom_payload
        self._verbose = verbose
        self._cancel_event = cancel_event
        self._cpabe_backend = cpabe_backend
        self._bundle_seq = 0

        # Load scenario config
        if config is not None:
            self._config = config
        else:
            self._config = get_scenario_config(scenario, num_nodes, duration, seed, message_rate)

        self._params = self._config["params"]
        self._attackers: dict[str, str] = dict(
            attackers if attackers is not None else self._config.get("attackers", {})
        )
        for attack in set(self._attackers.values()):
            if attack not in ATTACKS:
                raise ValueError(f"Unknown attack '{attack}'. Available: {', '.join(ATTACKS)}")
        self._attack_rng = random.Random(seed + 7919)  # independent of the workload RNG
        self._attack_bundles: set[str] = set()
        self._detected: set[tuple[str, str]] = set()
        self._tampered: set[tuple[str, str]] = set()
        self._forge_seq = 0
        self.num_nodes: int = self._params["num_nodes"]
        self.duration: int = self._params["duration"]
        self.message_rate: float = self._params["message_rate"]
        if attackers is None and attack:
            self._attackers = assign_attackers(self.num_nodes, attack, attacker_fraction, seed)

        if group_bundles:
            if not isinstance(router, EpidemicRouter | SprayAndWaitRouter):
                raise ValueError(
                    "group bundles are addressed to a policy, not a node, so only routers that "
                    "do not route towards a destination can carry them: epidemic or spray "
                    f"(got {router.name!r})"
                )
            if "forge" in self._attackers.values():
                raise ValueError("the forge attack is not supported with group bundles")

        # Simulation state
        self.current_time: float = 0.0
        self.nodes: dict[str, Node] = {}
        self._event_queue: list[SimEvent] = []
        self._contacts: dict[int, _Contact] = {}
        self._all_bundles: dict[str, SimBundle] = {}

        # Subsystems
        self._crypto: CryptoLayer | None = None
        self._pcap: PcapBundleLogger | None = None
        self._metrics: MetricsCollector = MetricsCollector(
            router_name=router.name,
            duration=self.duration,
            num_nodes=self.num_nodes,
        )

    def _print(self, *args: Any, **kwargs: Any) -> None:
        """Print only when verbose output is enabled."""
        if self._verbose:
            print(*args, **kwargs)

    @staticmethod
    def _wire_payload(bundle: SimBundle) -> bytes:
        """Bytes a bundle occupies on the wire: ciphertext when encrypted."""
        if bundle.encrypted_payload is not None:
            return json.dumps(bundle.encrypted_payload, sort_keys=True).encode("utf-8")
        return bundle.payload

    def _attack_event(
        self,
        kind: str,
        node_from: str,
        node_to: str,
        bundle_id: str,
        **data: Any,
    ) -> None:
        """Count an attack action and log/emit it as an ``ATTACK_<KIND>`` event."""
        self._metrics.attack_stats[kind] += 1
        event_type = f"ATTACK_{kind.upper()}"
        self._metrics.log_event(
            event_type,
            self.current_time,
            node_from=node_from,
            node_to=node_to,
            bundle_id=bundle_id,
            event_data=data,
        )
        self._emit_event(
            {
                "type": event_type,
                "time": round(self.current_time, 3),
                "node_from": node_from,
                "node_to": node_to,
                "bundle_id": bundle_id,
                "event_data": data,
            }
        )

    def _set_wire_size(self, bundle: SimBundle) -> None:
        """Set ``payload_size_bytes`` to the size the bundle occupies on the wire."""
        if bundle.encrypted_payload is not None and self._crypto is not None:
            bundle.payload_size_bytes = self._crypto.wire_size(bundle)
        elif bundle.encrypted_payload is not None:
            bundle.payload_size_bytes = len(json.dumps(bundle.encrypted_payload))
        else:
            bundle.payload_size_bytes = len(bundle.payload)

    def _inject_forgery(self, attacker: Node) -> None:
        """A ``forge`` attacker injects a bundle claiming another node as its source.

        Anyone can encrypt to a destination's public key, so the forgery is a
        well-formed bundle; it is signed with the *attacker's* key, which will
        not verify against the claimed source's public key.
        """
        rng = self._attack_rng
        ids = list(self.nodes)
        victim = rng.choice([n for n in ids if n != attacker.node_id])
        candidates = [n for n in ids if n not in (attacker.node_id, victim)]
        if not candidates:
            return
        dest = self.nodes[rng.choice(candidates)]
        self._forge_seq += 1
        forged = SimBundle(
            bundle_id=f"f{self._forge_seq:07x}",
            source=victim,
            destination=dest.node_id,
            creation_time=self.current_time,
            ttl=self._params.get("bundle_ttl", 3600),
            priority=1,
            payload=f"FORGED message claiming to be from {victim}".encode(),
            max_hop_count=self._params.get("max_hop_count", 32),
            cpabe_policy=self._config.get("default_policy", "role:receiver OR role:node"),
        )
        if isinstance(self.router, SprayAndWaitRouter):
            self.router.init_bundle_tokens(forged)
        if self._crypto is not None:
            self._crypto.encrypt_bundle(forged, dest, attacker)  # signed by the attacker
        self._set_wire_size(forged)
        if not attacker.add_bundle(forged):
            return
        self._attack_bundles.add(forged.bundle_id)
        self._attack_event(
            "forge", attacker.node_id, dest.node_id, forged.bundle_id, claimed_source=victim
        )
        expire_time = self.current_time + forged.ttl
        if expire_time <= self.duration:
            heapq.heappush(
                self._event_queue,
                SimEvent(
                    time=expire_time,
                    event_type=EventType.BUNDLE_EXPIRE,
                    data={"bundle_id": forged.bundle_id},
                ),
            )

    def _check_cancelled(self) -> None:
        """Abort the run if the cancel event has been set."""
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise SimulationCancelledError("simulation cancelled")

    def _emit_event(self, event_dict: dict[str, Any]) -> None:
        """Emit an event to the callback if one is registered.

        Args:
            event_dict: The event data dictionary.
        """
        if self._event_callback is not None:
            try:
                self._event_callback(event_dict)
            except Exception:
                logger.warning("Event callback failed", exc_info=True)

    def _log_progress(self, message: str) -> None:
        """Log a progress message with timestamp.

        Args:
            message: The message to log.
        """
        sim_pct = (self.current_time / self.duration * 100) if self.duration > 0 else 0
        self._print(
            f"[t={self.current_time:>8.1f}s / {self.duration}s ({sim_pct:5.1f}%)] {message}",
            flush=True,
        )

    def _init_nodes(self) -> None:
        """Initialize all network nodes with keys and attributes."""
        scenario_attrs = self._config.get("node_attributes", {})
        if not scenario_attrs:
            scenario_attrs = {"default": ["role:node", "role:receiver"]}

        attr_assignments = assign_node_attributes(self.num_nodes, scenario_attrs, self.seed)

        self._crypto = CryptoLayer(
            attribute_assignments=attr_assignments,
            cpabe_backend=self._cpabe_backend,
            rsa_key_pool=self._rsa_key_pool,
        )

        for i in range(self.num_nodes):
            self._check_cancelled()
            node_id = f"node-{i}"
            attrs = attr_assignments.get(node_id, ["role:node", "role:receiver"])
            node = Node(
                node_id=node_id,
                attributes=attrs,
                buffer_size=self._params.get("buffer_size", 100),
            )
            self._crypto.setup_node_keys(node)
            self.router.on_node_join(node)
            self.nodes[node_id] = node

        self._log_progress(f"Initialized {self.num_nodes} nodes")

    def _init_pcap(self) -> None:
        """Initialize PCAP logger if enabled."""
        if self._enable_pcap:
            os.makedirs(self.output_path, exist_ok=True)
            pcap_path = os.path.join(self.output_path, f"bundles_{self.router.name}.pcap")
            self._pcap = PcapBundleLogger(
                pcap_path=pcap_path,
                live_udp=self._live_udp,
            )
            self._log_progress(f"PCAP capture enabled -> {pcap_path}")

    def _schedule_contacts(self) -> None:
        """Generate (or load from a contact plan) and schedule all contact events."""
        plan = self._config.get("contact_plan")
        if plan is not None:
            contacts = parse_contact_plan(plan, self.num_nodes, self.duration)
        else:
            contacts = generate_contact_schedule(
                num_nodes=self.num_nodes,
                duration=self.duration,
                contact_probability=self._params.get("contact_probability", 0.15),
                min_contact_duration=self._params.get("min_contact_duration", 20),
                max_contact_duration=self._params.get("max_contact_duration", 120),
                contact_interval_mean=self._params.get("contact_interval_mean", 200),
                seed=self.seed,
            )

        if isinstance(self.router, CGRRouter):
            self.router.set_contact_plan(
                contacts, float(self._params.get("propagation_delay_s", 0.0))
            )

        for cid, contact in enumerate(contacts):
            heapq.heappush(
                self._event_queue,
                SimEvent(
                    time=contact.time,
                    event_type=EventType.CONTACT_START,
                    data={
                        "cid": cid,
                        "node_a": contact.node_a,
                        "node_b": contact.node_b,
                        "duration": contact.duration,
                        "bandwidth_bps": contact.bandwidth_bps,
                        "delay_s": contact.delay_s,
                    },
                ),
            )
            heapq.heappush(
                self._event_queue,
                SimEvent(
                    time=contact.time + contact.duration,
                    event_type=EventType.CONTACT_END,
                    data={
                        "cid": cid,
                        "node_a": contact.node_a,
                        "node_b": contact.node_b,
                    },
                ),
            )

        self._log_progress(f"Scheduled {len(contacts)} contact events")

    def _schedule_bundle_creations(self) -> None:
        """Schedule bundle creation events based on message rate."""
        if self.message_rate <= 0:
            return

        interval = 60.0 / self.message_rate
        t = self._rng.expovariate(1.0 / interval)
        node_ids = list(self.nodes.keys())

        count = 0
        while t < self.duration:
            source = self._rng.choice(node_ids)
            dest = self._rng.choice([n for n in node_ids if n != source])
            heapq.heappush(
                self._event_queue,
                SimEvent(
                    time=t,
                    event_type=EventType.BUNDLE_CREATE,
                    data={"source": source, "destination": dest},
                ),
            )
            count += 1
            t += self._rng.expovariate(1.0 / interval)

        self._log_progress(f"Scheduled {count} bundle creation events")

    def _handle_contact_start(self, event: SimEvent) -> None:
        """Handle a CONTACT_START event."""
        node_a_id = event.data["node_a"]
        node_b_id = event.data["node_b"]

        node_a = self.nodes.get(node_a_id)
        node_b = self.nodes.get(node_b_id)
        if node_a is None or node_b is None:
            return

        # Link parameters: per-contact values (contact plans) override the scenario's.
        bandwidth_bps = event.data.get("bandwidth_bps")
        if bandwidth_bps is None:
            bandwidth_bps = self._params.get("link_bandwidth_bps", 100_000)
        delay_s = event.data.get("delay_s")
        if delay_s is None:
            delay_s = self._params.get("propagation_delay_s", 0.0)
        contact = _Contact(
            a=node_a_id,
            b=node_b_id,
            end=self.current_time + event.data.get("duration", 0),
            bandwidth_bps=bandwidth_bps,
            delay_s=delay_s,
        )
        self._contacts[event.data["cid"]] = contact

        evt = {
            "type": "CONTACT_START",
            "time": round(self.current_time, 3),
            "node_from": node_a_id,
            "node_to": node_b_id,
            "bundle_id": "",
            "event_data": {"duration": event.data.get("duration", 0)},
        }
        self._metrics.log_event(
            "CONTACT_START",
            self.current_time,
            node_from=node_a_id,
            node_to=node_b_id,
            event_data={"duration": event.data.get("duration", 0)},
        )
        self._emit_event(evt)

        for participant in (node_a, node_b):
            if (
                self._attackers.get(participant.node_id) == "forge"
                and self._attack_rng.random() < FORGE_PROBABILITY
            ):
                self._inject_forgery(participant)

        # Run routing algorithm (this is also where encounter state is updated)
        transfers = self.router.on_contact(node_a, node_b, self.current_time)
        self._dispatch(contact, transfers)

    def _dispatch(self, contact: _Contact, transfers: list[tuple[str, str, SimBundle]]) -> None:
        """Put planned transfers on the contact's serial links and schedule their arrival.

        A transfer that cannot be sent (hop limit, or it would not finish before
        the contact ends) is refused immediately; the others occupy the link and
        arrive after their transmission time plus the propagation delay.
        """
        for from_id, to_id, bundle in transfers:
            receiver = self.nodes.get(to_id)
            sender = self.nodes.get(from_id)
            if receiver is None or sender is None:
                continue

            if (bundle.bundle_id, from_id) in receiver.refuses:
                # The receiver already rejected this bundle from this sender (it failed
                # verification); offering it again would only waste the link.
                self.router.on_transfer_result(sender, receiver, bundle, False)
                continue

            bandwidth = contact.bandwidth_bps
            tx_s = bundle.payload_size_bytes * 8 / bandwidth if bandwidth > 0 else 0.0
            tx_start = max(contact.sending_until.get(from_id, 0.0), self.current_time)
            tx_end = tx_start + tx_s
            if bundle.is_hop_limited() or tx_end > contact.end + 1e-9:
                self.router.on_transfer_result(sender, receiver, bundle, False)
                continue

            contact.sending_until[from_id] = tx_end
            receiver.inbound.add(bundle.bundle_id)  # in flight: do not send it again
            heapq.heappush(
                self._event_queue,
                SimEvent(
                    time=tx_end + contact.delay_s,
                    event_type=EventType.BUNDLE_ARRIVE,
                    data={
                        "from": from_id,
                        "to": to_id,
                        "bundle": bundle,
                        "tx_ms": tx_s * 1000,
                        "delay_s": contact.delay_s,
                    },
                ),
            )

    def _forward_during_contacts(self, node: Node) -> None:
        """Offer ``node``'s bundles to its peers over the contacts that are up now.

        Called when a bundle is created at, or arrives at, a node while it has
        active contacts, so it need not wait for the next contact to start.
        """
        for contact in list(self._contacts.values()):
            if node.node_id not in (contact.a, contact.b):
                continue
            node_a, node_b = self.nodes[contact.a], self.nodes[contact.b]
            self._dispatch(contact, self.router.plan(node_a, node_b, self.current_time))

    def _handle_bundle_arrive(self, event: SimEvent) -> None:
        """Handle a BUNDLE_ARRIVE event: a transmitted copy reaches its receiver."""
        from_id = event.data["from"]
        to_id = event.data["to"]
        bundle: SimBundle = event.data["bundle"]
        tx_ms: float = event.data["tx_ms"]
        sender = self.nodes[from_id]
        receiver = self.nodes[to_id]

        receiver.inbound.discard(bundle.bundle_id)

        # A tampering relay modifies the copy it forwards (never its own buffer).
        if self._attackers.get(from_id) == "tamper" and from_id != bundle.source:
            kind = tamper_bundle(bundle, self._attack_rng, from_id, list(self.nodes))
            first = (bundle.bundle_id, from_id) not in self._tampered
            self._tampered.add((bundle.bundle_id, from_id))
            self._attack_event("tamper", from_id, to_id, bundle.bundle_id, how=kind)
            if first:
                self._metrics.attack_stats["tampered_bundles"] += 1

        # Optional hop-by-hop check of the source signature (honest receivers only).
        if (
            self._relay_verify
            and self._crypto is not None
            and bundle.encrypted_payload is not None
            and to_id not in self._attackers
            and not self._crypto.verify_source_signature(bundle, self.nodes.get(bundle.source))
        ):
            self._reject_at_relay(bundle, from_id, to_id)
            self.router.on_transfer_result(sender, receiver, bundle, False)
            return

        # The receiver may have obtained the bundle elsewhere or filled up
        # while this copy was in flight, and the TTL may have run out.
        accepted = (
            not bundle.is_expired(self.current_time)
            and not receiver.has_bundle(bundle.bundle_id)
            and receiver.add_bundle(bundle)
        )
        self.router.on_transfer_result(sender, receiver, bundle, accepted)
        if not accepted:
            return

        self._metrics.record_transfer()
        bundle.transmission_time_ms += tx_ms

        # Track hop history (detach list to avoid shallow-copy mutation)
        bundle.hop_history = list(bundle.hop_history)
        bundle.hop_history.append(
            {
                "from_node": from_id,
                "to_node": to_id,
                "time": round(self.current_time, 3),
                "transmission_time_ms": round(tx_ms, 3),
            }
        )

        event_data = {
            "transmission_time_ms": round(tx_ms, 3),
            "propagation_delay_s": round(event.data["delay_s"], 3),
        }
        self._metrics.log_event(
            "BUNDLE_TRANSFER",
            self.current_time,
            node_from=from_id,
            node_to=to_id,
            bundle_id=bundle.bundle_id,
            event_data=event_data,
        )
        self._emit_event(
            {
                "type": "BUNDLE_TRANSFER",
                "time": round(self.current_time, 3),
                "node_from": from_id,
                "node_to": to_id,
                "bundle_id": bundle.bundle_id,
                "event_data": event_data,
            }
        )

        # PCAP: log bundle transfer (the wire carries ciphertext)
        if self._pcap is not None:
            self._pcap.log_bundle_transfer(
                from_node=from_id,
                to_node=to_id,
                bundle_payload=self._wire_payload(bundle) or b"<empty>",
                sim_time=self.current_time,
                bundle_id=bundle.bundle_id,
                source=bundle.source,
                destination=bundle.destination,
                creation_time=bundle.creation_time,
                ttl=bundle.ttl,
            )

        # A blackhole acknowledges what it relays, then discards it.
        if self._attackers.get(to_id) == "blackhole" and to_id != bundle.destination:
            receiver.remove_bundle(bundle.bundle_id)
            # It acknowledged the bundle, so senders consider it handled and never
            # re-offer it (has_bundle() consults this set).
            receiver.delivered_ids.add(bundle.bundle_id)
            self._attack_event("blackhole", from_id, to_id, bundle.bundle_id)
            return

        if bundle.mode == "group":
            self._handle_group_receive(bundle, receiver, from_id)
            return
        if to_id == bundle.destination:
            self._handle_delivery(bundle, receiver, from_id)
        self._forward_during_contacts(receiver)

    def _reject_at_relay(self, bundle: SimBundle, from_id: str, to_id: str) -> None:
        """Refuse a copy whose signature does not verify, and count it against ground truth."""
        stats = self._metrics.attack_stats
        stats["relay_rejected"] += 1
        if bundle.bundle_id in self._attack_bundles:
            if ("forged_relay", bundle.bundle_id) not in self._detected:
                self._detected.add(("forged_relay", bundle.bundle_id))
                stats["forged_stopped_at_relay"] += 1
        elif bundle.tampered_by:
            key = (f"relay:{bundle.bundle_id}", bundle.tampered_by)
            if key not in self._detected:
                self._detected.add(key)
                stats["tamper_stopped_at_relay"] += 1
        else:
            stats["relay_false_positive"] += 1
        self.nodes[to_id].refuses.add((bundle.bundle_id, from_id))
        data = {"reason": "authentication_fail"}
        self._metrics.log_event(
            "RELAY_REJECT",
            self.current_time,
            node_from=from_id,
            node_to=to_id,
            bundle_id=bundle.bundle_id,
            event_data=data,
        )
        self._emit_event(
            {
                "type": "RELAY_REJECT",
                "time": round(self.current_time, 3),
                "node_from": from_id,
                "node_to": to_id,
                "bundle_id": bundle.bundle_id,
                "event_data": data,
            }
        )

    def _handle_contact_end(self, event: SimEvent) -> None:
        """Handle a CONTACT_END event."""
        node_a_id = event.data["node_a"]
        node_b_id = event.data["node_b"]
        self._contacts.pop(event.data["cid"], None)

        evt = {
            "type": "CONTACT_END",
            "time": round(self.current_time, 3),
            "node_from": node_a_id,
            "node_to": node_b_id,
            "bundle_id": "",
            "event_data": {},
        }
        self._metrics.log_event(
            "CONTACT_END",
            self.current_time,
            node_from=node_a_id,
            node_to=node_b_id,
        )
        self._emit_event(evt)

    def _create_group_bundle(self, source_node: Node, policy_str: str) -> None:
        """Create a bundle addressed to every node whose attributes satisfy the policy."""
        policy = Policy(policy_str)
        eligible = frozenset(
            nid
            for nid, n in self.nodes.items()
            if nid != source_node.node_id and PolicyAttributeMatcher.evaluate(policy, n.attributes)
        )
        if not eligible:
            return  # nobody could ever read it
        self._bundle_seq += 1
        payload = (
            self._custom_payload
            if self._custom_payload is not None
            else (f"DTN-GROUP from {source_node.node_id} at t={self.current_time:.1f}".encode())
        )
        bundle = SimBundle(
            bundle_id=f"{self._bundle_seq:08x}",
            source=source_node.node_id,
            destination="group:all",
            creation_time=self.current_time,
            ttl=self._params.get("bundle_ttl", 3600),
            priority=1,
            payload=payload,
            max_hop_count=self._params.get("max_hop_count", 32),
            cpabe_policy=policy_str,
            mode="group",
            eligible=eligible,
        )
        if isinstance(self.router, SprayAndWaitRouter):
            self.router.init_bundle_tokens(bundle)
        if self._crypto is not None:
            self._crypto.encrypt_group_bundle(bundle, source_node)
        self._set_wire_size(bundle)
        encrypt_delay = self._crypto_cost.encrypt_s() if self._crypto_cost.enabled else 0.0
        if encrypt_delay == 0.0 and not source_node.add_bundle(bundle):
            bundle.dropped = True
        self._all_bundles[bundle.bundle_id] = bundle
        self._metrics.register_bundle(bundle)
        event_data = {
            "encrypt_time_ms": round(bundle.encrypt_time_ms, 3),
            "payload_size_bytes": bundle.payload_size_bytes,
            "cpabe_policy": policy_str,
            "eligible_nodes": len(eligible),
            "mode": "group",
        }
        self._metrics.log_event(
            "BUNDLE_CREATE",
            self.current_time,
            node_from=source_node.node_id,
            node_to=bundle.destination,
            bundle_id=bundle.bundle_id,
            event_data=event_data,
        )
        self._emit_event(
            {
                "type": "BUNDLE_CREATE",
                "time": round(self.current_time, 3),
                "node_from": source_node.node_id,
                "node_to": bundle.destination,
                "bundle_id": bundle.bundle_id,
                "event_data": event_data,
            }
        )
        if encrypt_delay > 0.0:
            self._schedule_ready(bundle, encrypt_delay)
        else:
            self._forward_during_contacts(source_node)

    def _handle_group_receive(self, bundle: SimBundle, receiver: Node, from_id: str) -> None:
        """A group bundle reached ``receiver``: eligible nodes read it once, all keep relaying.

        Whether a node is eligible is ground truth held by the simulator; routing never
        sees it. Only eligible nodes spend a (possibly expensive) CP-ABE decryption.
        """
        nid = receiver.node_id
        if nid in bundle.eligible and nid not in bundle.readers and self._crypto is not None:
            plaintext = self._crypto.decrypt_bundle(bundle, receiver, self.nodes.get(bundle.source))
            if plaintext is not None:
                bundle.readers[nid] = self.current_time + (
                    self._crypto_cost.decrypt_s() if self._crypto_cost.enabled else 0.0
                )
                data = {"decrypt_time_ms": round(bundle.decrypt_time_ms or 0.0, 3)}
                self._metrics.log_event(
                    "GROUP_READ",
                    self.current_time,
                    node_from=from_id,
                    node_to=nid,
                    bundle_id=bundle.bundle_id,
                    event_data=data,
                )
                self._emit_event(
                    {
                        "type": "GROUP_READ",
                        "time": round(self.current_time, 3),
                        "node_from": from_id,
                        "node_to": nid,
                        "bundle_id": bundle.bundle_id,
                        "event_data": data,
                    }
                )
            elif bundle.decrypt_failure == "authentication_fail":
                # A modified copy: refuse it, as the unicast path does.
                if bundle.tampered_by:
                    key = (bundle.bundle_id, bundle.tampered_by)
                    if key not in self._detected:
                        self._detected.add(key)
                        self._metrics.attack_stats["tamper_detected"] += 1
                else:
                    self._metrics.attack_stats["auth_false_positive"] += 1
                receiver.remove_bundle(bundle.bundle_id)
                receiver.refuses.add((bundle.bundle_id, from_id))
                self._metrics.log_event(
                    "INTEGRITY_FAIL",
                    self.current_time,
                    node_to=nid,
                    bundle_id=bundle.bundle_id,
                    event_data={"reason": "authentication_fail"},
                )
                return
        elif (
            nid not in bundle.eligible
            and self._attackers.get(nid) == "insider"
            and self._crypto is not None
            and (bundle.bundle_id, nid) not in self._detected
        ):
            self._detected.add((bundle.bundle_id, nid))
            self._metrics.attack_stats["insider_attempts"] += 1
            stolen = try_abe_bypass(self._crypto, bundle, receiver)
            if stolen is not None:
                self._attack_event(
                    "breach",
                    "",
                    nid,
                    bundle.bundle_id,
                    cpabe_backend=self._cpabe_backend,
                    bytes=len(stolen),
                )
        self._forward_during_contacts(receiver)

    def _handle_bundle_create(self, event: SimEvent) -> None:
        """Handle a BUNDLE_CREATE event."""
        source_id = event.data["source"]
        dest_id = event.data["destination"]

        source_node = self.nodes.get(source_id)
        dest_node = self.nodes.get(dest_id)
        if source_node is None or dest_node is None:
            return

        default_policy = self._config.get("default_policy", "role:receiver OR role:node")
        if self._group_bundles:
            self._create_group_bundle(source_node, default_policy)
            return

        if self._custom_payload is not None:
            payload = self._custom_payload
        else:
            payload = f"DTN-MSG from {source_id} to {dest_id} at t={self.current_time:.1f}".encode()
        self._bundle_seq += 1
        bundle = SimBundle(
            bundle_id=f"{self._bundle_seq:08x}",
            source=source_id,
            destination=dest_id,
            creation_time=self.current_time,
            ttl=self._params.get("bundle_ttl", 3600),
            priority=1,
            payload=payload,
            max_hop_count=self._params.get("max_hop_count", 32),
            cpabe_policy=default_policy,
        )

        if isinstance(self.router, SprayAndWaitRouter):
            self.router.init_bundle_tokens(bundle)

        if self._crypto is not None:
            self._crypto.encrypt_bundle(bundle, dest_node, source_node)

        # Compute payload size for transmission time calculation
        self._set_wire_size(bundle)

        encrypt_delay = self._crypto_cost.encrypt_s() if self._crypto_cost.enabled else 0.0
        if encrypt_delay == 0.0 and not source_node.add_bundle(bundle):
            bundle.dropped = True
            self._metrics.log_event(
                "BUNDLE_DROPPED",
                self.current_time,
                node_from=source_id,
                bundle_id=bundle.bundle_id,
                event_data={"reason": "buffer_full"},
            )

        self._all_bundles[bundle.bundle_id] = bundle
        self._metrics.register_bundle(bundle)

        # Build content previews for inspector
        plaintext_preview = (
            bundle.payload.decode("utf-8", errors="replace")[:120] if bundle.payload else ""
        )
        encrypted_preview = None
        if bundle.encrypted_payload is not None:
            encrypted_preview = json.dumps(bundle.encrypted_payload)[:80]

        create_evt = {
            "type": "BUNDLE_CREATE",
            "time": round(self.current_time, 3),
            "node_from": source_id,
            "node_to": dest_id,
            "bundle_id": bundle.bundle_id,
            "event_data": {
                "encrypt_time_ms": round(bundle.encrypt_time_ms, 3),
                "payload_size_bytes": bundle.payload_size_bytes,
                "plaintext_preview": plaintext_preview,
                "encrypted_preview": encrypted_preview,
                "payload_hash": bundle.payload_hash,
                "cpabe_policy": bundle.cpabe_policy,
            },
        }
        self._metrics.log_event(
            "BUNDLE_CREATE",
            self.current_time,
            node_from=source_id,
            node_to=dest_id,
            bundle_id=bundle.bundle_id,
        )
        self._emit_event(create_evt)

        # PCAP: log bundle creation
        if self._pcap is not None:
            self._pcap.log_bundle_creation(
                source=source_id,
                destination=dest_id,
                bundle_payload=self._wire_payload(bundle),
                sim_time=self.current_time,
                bundle_id=bundle.bundle_id,
                ttl=bundle.ttl,
            )

        expire_time = self.current_time + bundle.ttl
        if expire_time <= self.duration:
            heapq.heappush(
                self._event_queue,
                SimEvent(
                    time=expire_time,
                    event_type=EventType.BUNDLE_EXPIRE,
                    data={"bundle_id": bundle.bundle_id},
                ),
            )

        # A new bundle can use the contacts the source has right now.
        if encrypt_delay > 0.0:
            self._schedule_ready(bundle, encrypt_delay)
        else:
            self._forward_during_contacts(source_node)

    def _schedule_ready(self, bundle: SimBundle, delay: float) -> None:
        """Make a freshly encrypted bundle available to forwarding after ``delay`` seconds."""
        heapq.heappush(
            self._event_queue,
            SimEvent(
                time=self.current_time + delay,
                event_type=EventType.BUNDLE_READY,
                data={"bundle_id": bundle.bundle_id},
            ),
        )

    def _handle_bundle_ready(self, event: SimEvent) -> None:
        """A bundle has been encrypted: put it in the source's buffer and forward it."""
        bundle = self._all_bundles.get(event.data["bundle_id"])
        if bundle is None or bundle.is_expired(self.current_time):
            return
        source_node = self.nodes[bundle.source]
        if not source_node.add_bundle(bundle):
            bundle.dropped = True
            self._metrics.log_event(
                "BUNDLE_DROPPED",
                self.current_time,
                node_from=bundle.source,
                bundle_id=bundle.bundle_id,
                event_data={"reason": "buffer_full"},
            )
            return
        self._forward_during_contacts(source_node)

    def _handle_delivery(
        self, bundle: SimBundle, dest_node: Node, from_id: str | None = None
    ) -> None:
        """Handle bundle delivery at the destination.

        Args:
            bundle: The arriving copy.
            dest_node: The destination node.
            from_id: The node that sent this copy; a copy that fails verification
                is refused from that sender from then on.
        """
        if bundle.delivered:
            return

        denied = False
        if self._crypto is not None and bundle.encrypted_payload is not None:
            plaintext = self._crypto.decrypt_bundle(
                bundle, dest_node, self.nodes.get(bundle.source)
            )
            if plaintext is None:
                # Distinguish modified/forged data from a policy refusal.
                reason = bundle.decrypt_failure or (
                    "integrity_fail" if bundle.integrity_verified is False else "policy_mismatch"
                )
                if reason in ("integrity_fail", "authentication_fail"):
                    event_type = "INTEGRITY_FAIL"
                    # The metrics collector counts failures on the registered
                    # master bundle, not on this per-node copy.
                    master_bundle = self._all_bundles.get(bundle.bundle_id)
                    if master_bundle is not None:
                        master_bundle.integrity_verified = False
                else:
                    event_type = "DECRYPT_FAIL"

                # Attack accounting against ground truth the simulator knows.
                if reason == "authentication_fail":
                    # Each forged bundle / (bundle, tampering node) pair is counted once,
                    # however many copies reach a destination.
                    if bundle.bundle_id in self._attack_bundles:
                        if ("forged", bundle.bundle_id) not in self._detected:
                            self._detected.add(("forged", bundle.bundle_id))
                            self._metrics.attack_stats["forged_detected"] += 1
                    elif bundle.tampered_by:
                        key = (bundle.bundle_id, bundle.tampered_by)
                        if key not in self._detected:
                            self._detected.add(key)
                            self._metrics.attack_stats["tamper_detected"] += 1
                    else:
                        self._metrics.attack_stats["auth_false_positive"] += 1
                if event_type == "INTEGRITY_FAIL":
                    # Discard the bad copy so a genuine copy can still arrive, but do
                    # not accept this bundle from the same sender again.
                    dest_node.remove_bundle(bundle.bundle_id)
                    if from_id is not None:
                        dest_node.refuses.add((bundle.bundle_id, from_id))
                self._metrics.log_event(
                    event_type,
                    self.current_time,
                    node_to=dest_node.node_id,
                    bundle_id=bundle.bundle_id,
                    event_data={"reason": reason},
                )
                self._emit_event(
                    {
                        "type": event_type,
                        "time": round(self.current_time, 3),
                        "node_from": "",
                        "node_to": dest_node.node_id,
                        "bundle_id": bundle.bundle_id,
                        "event_data": {"reason": reason},
                    }
                )
                # A compromised destination tries to read what its policy denies.
                if (
                    reason == "policy_mismatch"
                    and self._attackers.get(dest_node.node_id) == "insider"
                ):
                    self._metrics.attack_stats["insider_attempts"] += 1
                    stolen = try_abe_bypass(self._crypto, bundle, dest_node)
                    if stolen is not None:
                        self._attack_event(
                            "breach",
                            "",
                            dest_node.node_id,
                            bundle.bundle_id,
                            cpabe_backend=self._cpabe_backend,
                            bytes=len(stolen),
                        )
                if reason != "policy_mismatch":
                    return
                # The bundle reached its destination and is authentic; only the access
                # policy withholds its content. The network delivered it, so it counts
                # as delivered (and is reported separately as denied).
                denied = True

            if not denied and bundle.bundle_id in self._attack_bundles:
                # A forgery passed verification: must never happen.
                self._attack_event("forged_accepted", "", dest_node.node_id, bundle.bundle_id)
                dest_node.remove_bundle(bundle.bundle_id)
                return
            if not denied and bundle.tampered_by:
                self._metrics.attack_stats["tamper_undetected"] += 1

        bundle.delivered = True
        bundle.policy_denied = denied
        decrypt_delay = self._crypto_cost.decrypt_s() if self._crypto_cost.enabled else 0.0
        bundle.delivery_time = self.current_time + decrypt_delay
        dest_node.delivered_count += 1
        # The destination consumes the bundle: free the buffer slot, and
        # remember the id so a later copy is never accepted (and decrypted,
        # counted) a second time.
        dest_node.remove_bundle(bundle.bundle_id)
        dest_node.delivered_ids.add(bundle.bundle_id)

        master = self._all_bundles.get(bundle.bundle_id)
        if master is not None and not master.delivered:
            master.delivered = True
            master.delivery_time = self.current_time + decrypt_delay
            master.decrypt_time_ms = bundle.decrypt_time_ms
            master.hop_count = bundle.hop_count
            master.transmission_time_ms = bundle.transmission_time_ms
            master.integrity_verified = bundle.integrity_verified
            master.policy_denied = denied
            master.hop_history = list(bundle.hop_history)

        latency = round(self.current_time - bundle.creation_time, 3)
        deliver_evt = {
            "type": "BUNDLE_DELIVER",
            "time": round(self.current_time, 3),
            "node_from": bundle.source,
            "node_to": dest_node.node_id,
            "bundle_id": bundle.bundle_id,
            "event_data": {
                "latency": latency,
                "hops": bundle.hop_count,
                "encrypt_time_ms": round(bundle.encrypt_time_ms, 3),
                "decrypt_time_ms": round(bundle.decrypt_time_ms, 3)
                if bundle.decrypt_time_ms is not None
                else 0,
                "transmission_time_ms": round(bundle.transmission_time_ms, 3),
                "integrity_verified": bundle.integrity_verified,
                "payload_hash": bundle.payload_hash,
                "readable": not denied,
            },
        }
        self._metrics.log_event(
            "BUNDLE_DELIVER",
            self.current_time,
            node_to=dest_node.node_id,
            bundle_id=bundle.bundle_id,
            event_data={"latency": latency, "hops": bundle.hop_count},
        )
        self._emit_event(deliver_evt)

        # PCAP: log bundle delivery
        if self._pcap is not None:
            self._pcap.log_bundle_delivery(
                from_node=bundle.source,
                to_node=dest_node.node_id,
                bundle_payload=self._wire_payload(bundle) or b"<delivered>",
                sim_time=self.current_time,
                bundle_id=bundle.bundle_id,
                source=bundle.source,
                destination=bundle.destination,
                ttl=bundle.ttl,
                creation_time=bundle.creation_time,
            )

    def _handle_bundle_expire(self, event: SimEvent) -> None:
        """Handle a BUNDLE_EXPIRE event."""
        bundle_id = event.data["bundle_id"]
        # TTL is local knowledge: every node may drop its copy, even when the
        # bundle was delivered elsewhere (other copies are not told).
        for node in self.nodes.values():
            node.remove_bundle(bundle_id)
        bundle = self._all_bundles.get(bundle_id)
        # Outcomes are exclusive: a bundle already dropped at its source never expires too.
        if bundle is None or bundle.delivered or bundle.expired or bundle.dropped:
            return

        bundle.expired = True

        expire_evt = {
            "type": "BUNDLE_EXPIRE",
            "time": round(self.current_time, 3),
            "node_from": "",
            "node_to": "",
            "bundle_id": bundle_id,
            "event_data": {},
        }
        self._metrics.log_event("BUNDLE_EXPIRE", self.current_time, bundle_id=bundle_id)
        self._emit_event(expire_evt)

    def run(self) -> SimulationMetrics:
        """Run the complete simulation.

        Returns:
            Computed simulation metrics.
        """
        wall_start = wallclock.perf_counter()

        self._print(f"\n{'=' * 60}")
        self._print(f"DTN Crypto Simulator -- {self.router.name.upper()} Router")
        self._print(f"Nodes: {self.num_nodes} | Duration: {self.duration}s | Seed: {self.seed}")
        self._print(f"Scenario: {self._config.get('name', 'custom')}")
        self._print(f"{'=' * 60}\n")

        # Initialize
        self._init_nodes()
        self._init_pcap()
        self._schedule_contacts()
        self._schedule_bundle_creations()

        total_events = len(self._event_queue)
        processed = 0
        last_progress = -1

        self._log_progress(f"Starting simulation with {total_events} events")

        # Main event loop
        while self._event_queue:
            self._check_cancelled()
            event = heapq.heappop(self._event_queue)

            if event.time > self.duration:
                break

            self.current_time = event.time
            processed += 1

            pct = int(self.current_time / self.duration * 10) if self.duration > 0 else 10
            if pct > last_progress:
                last_progress = pct
                self._log_progress(
                    f"Processed {processed}/{total_events} events, "
                    f"{len(self._all_bundles)} bundles created"
                )

            if event.event_type == EventType.CONTACT_START:
                self._handle_contact_start(event)
            elif event.event_type == EventType.CONTACT_END:
                self._handle_contact_end(event)
            elif event.event_type == EventType.BUNDLE_CREATE:
                self._handle_bundle_create(event)
            elif event.event_type == EventType.BUNDLE_ARRIVE:
                self._handle_bundle_arrive(event)
            elif event.event_type == EventType.BUNDLE_READY:
                self._handle_bundle_ready(event)
            elif event.event_type == EventType.BUNDLE_EXPIRE:
                self._handle_bundle_expire(event)

        # Mark remaining undelivered bundles
        for bundle in self._all_bundles.values():
            if not bundle.delivered and not bundle.expired and not bundle.dropped:
                if bundle.is_expired(self.duration):
                    bundle.expired = True

        # Close PCAP logger
        if self._pcap is not None:
            self._pcap.close()
            self._log_progress(
                f"PCAP capture saved: {self._pcap.packet_count} packets -> {self._pcap.pcap_path}"
            )

        # Compute and export metrics
        metrics = self._metrics.compute_metrics()
        metrics.cpabe_backend = self._cpabe_backend if self._crypto is not None else "none"
        wall_elapsed = wallclock.perf_counter() - wall_start

        self._print(f"\n{'=' * 60}")
        self._print(f"Simulation Complete -- {self.router.name.upper()}")
        self._print(f"{'=' * 60}")
        self._print(f"  Wall-clock time:    {wall_elapsed:.2f}s")
        if metrics.cpabe_backend == "simulated":
            self._print("  CP-ABE backend:     simulated (research stand-in, NOT secure)")
        elif metrics.cpabe_backend != "none":
            self._print(f"  CP-ABE backend:     {metrics.cpabe_backend} (real, research-grade)")
        self._print(f"  Events processed:   {processed}")
        self._print(f"  Bundles created:    {metrics.total_bundles}")
        self._print(f"  Bundles delivered:  {metrics.delivered_bundles}")
        self._print(f"  Delivery ratio:     {metrics.delivery_ratio:.2%}")
        if metrics.policy_denied_bundles:
            self._print(
                f"  Denied by policy:   {metrics.policy_denied_bundles} of the delivered bundles"
                f" (readable: {metrics.readable_ratio:.2%})"
            )
        if metrics.group:
            g = metrics.group
            self._print(
                f"  Group bundles:      {g['bundles']:.0f}; eligible readers reached "
                f"{g['eligible_reached']:.0f}/{g['eligible_total']:.0f} ({g['reach_ratio']:.2%}), "
                f"first read after {g['avg_first_read_s']:.1f}s, last after {g['avg_last_read_s']:.1f}s"
            )
        self._print(f"  Avg latency:        {metrics.avg_latency_seconds:.1f}s")
        self._print(f"  Bundle drop rate:   {metrics.bundle_drop_rate:.2%}")
        self._print(f"  Avg encrypt time:   {metrics.avg_encrypt_overhead_ms:.2f}ms")
        self._print(f"  Avg decrypt time:   {metrics.avg_decrypt_overhead_ms:.2f}ms")
        self._print(f"  Avg transmit time:  {metrics.avg_transmission_time_ms:.2f}ms")
        self._print(f"  Integrity failures: {metrics.integrity_failures}")
        self._print(f"  Total transfers:    {metrics.total_transfers}")
        if metrics.attacks:
            self._print(f"  Attack activity:    {metrics.attacks}")
        if metrics.hop_count_distribution:
            self._print(
                f"  Hop distribution:   {dict(sorted(metrics.hop_count_distribution.items()))}"
            )
        self._print(f"{'=' * 60}\n")

        # Export results
        self._metrics.export_json(self.output_path, metrics)
        self._metrics.export_csv(self.output_path, metrics)

        # Emit completion event
        self._emit_event(
            {
                "type": "SIMULATION_COMPLETE",
                "time": round(self.current_time, 3),
                "node_from": "",
                "node_to": "",
                "bundle_id": "",
                "event_data": {
                    "total_bundles": metrics.total_bundles,
                    "delivered": metrics.delivered_bundles,
                    "delivery_ratio": round(metrics.delivery_ratio, 4),
                    "avg_latency": round(metrics.avg_latency_seconds, 3),
                },
            }
        )

        return metrics

    def get_event_log(self) -> list[dict[str, Any]]:
        """Get the simulation event log.

        Returns:
            List of event dictionaries.
        """
        return self._metrics.get_event_log()

    def get_bundle_details(self) -> dict[str, dict[str, Any]]:
        """Get detailed information for all bundles (for inspector panel).

        Returns:
            Dict mapping bundle_id to detail dict.
        """

        details: dict[str, dict[str, Any]] = {}
        for bid, b in self._all_bundles.items():
            # The simulator knows the plaintext, but a destination the policy refused never
            # read it: do not show it as if it had.
            plaintext_preview = (
                b.payload.decode("utf-8", errors="replace")[:120]
                if b.payload and not b.policy_denied
                else ""
            )
            encrypted_preview = None
            if b.encrypted_payload is not None:
                encrypted_preview = json.dumps(b.encrypted_payload)[:80]
            details[bid] = {
                "policy_denied": b.policy_denied,
                "bundle_id": b.bundle_id,
                "source": b.source,
                "destination": b.destination,
                "creation_time": round(b.creation_time, 3),
                "delivered": b.delivered,
                "delivery_time": round(b.delivery_time, 3) if b.delivery_time is not None else None,
                "expired": b.expired,
                "dropped": b.dropped,
                "hop_count": b.hop_count,
                "hop_history": b.hop_history,
                "encrypt_time_ms": round(b.encrypt_time_ms, 3),
                "decrypt_time_ms": round(b.decrypt_time_ms, 3)
                if b.decrypt_time_ms is not None
                else None,
                "transmission_time_ms": round(b.transmission_time_ms, 3),
                "payload_size_bytes": b.payload_size_bytes,
                "payload_hash": b.payload_hash,
                "integrity_verified": b.integrity_verified,
                "cpabe_policy": b.cpabe_policy,
                "plaintext_preview": plaintext_preview,
                "encrypted_preview": encrypted_preview,
            }
        return details

    def get_node_details(self) -> dict[str, dict[str, Any]]:
        """Get detailed information for all nodes (for inspector panel).

        Returns:
            Dict mapping node_id to detail dict.
        """
        from dtn_crypto.utils import serialize_public_key

        details: dict[str, dict[str, Any]] = {}
        for nid, node in self.nodes.items():
            pem_preview = ""
            if node.rsa_public_key is not None:
                try:
                    pem_bytes = serialize_public_key(node.rsa_public_key)
                    pem_lines = pem_bytes.decode("utf-8").strip().splitlines()
                    pem_preview = "\n".join(pem_lines[:4])
                    if len(pem_lines) > 4:
                        pem_preview += "\n..."
                except Exception:
                    pem_preview = "<unavailable>"
            details[nid] = {
                "node_id": nid,
                "attributes": list(node.attributes),
                "delivered_count": node.delivered_count,
                "buffer_count": len(node.buffer),
                "rsa_public_key_pem": pem_preview,
                "attack": self._attackers.get(nid),
            }
        return details
