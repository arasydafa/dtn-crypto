# simulator/routers/cgr.py — Contact-plan routing (earliest arrival).
# Purpose: Forward along the route that reaches the destination soonest, computed
#          from the known contact plan, instead of flooding.
# Dependencies: simulator.models, simulator.routers.base
# Usage: router = CGRRouter(); the engine hands it the plan via set_contact_plan()

"""Contact-plan routing in the spirit of Contact Graph Routing (CGR).

Space DTNs know their contacts in advance. For each bundle this router runs
an earliest-arrival search (Dijkstra over the contact graph, where an edge is
a contact window with its propagation delay) from the current node and
forwards the bundle only if the *next hop* of the best route is the peer it
is in contact with right now.

This is a deliberately small version, not an implementation of the CGR
specification (CCSDS 734.3-B-1 / RFC 9171 context). It does model what a
contact can carry: each contact is a serial link per direction, a bundle needs
``size * 8 / bandwidth`` seconds of it, and bytes already committed to a
contact queue ahead of later bundles (so a busy contact delays or rules out
routes through it, and bundles are handled most urgent first). It has no route
lists and no anti-loop rules, and treats contacts as undirected. It needs a
contact plan, so it does nothing on randomly generated contacts.
"""

from __future__ import annotations

import copy
import heapq
import logging
from typing import TYPE_CHECKING

from simulator.models import Node, SimBundle
from simulator.routers.base import BaseRouter

if TYPE_CHECKING:
    from simulator.models import ContactEvent

logger = logging.getLogger(__name__)

DEFAULT_DELAY_S = 0.0


class CGRRouter(BaseRouter):
    """Earliest-arrival forwarding over a known contact plan, aware of link capacity."""

    name = "cgr"

    def __init__(self) -> None:
        self._contacts: list[ContactEvent] = []
        self._by_node: dict[str, list[int]] = {}
        self._default_delay = 0.0
        self._default_bandwidth_bps = 100_000.0
        # Bytes already committed per (contact index, sending node): the queue ahead.
        self._reserved: dict[tuple[int, str], int] = {}
        self._pending: dict[tuple[str, str, str], tuple[tuple[int, str], int]] = {}

    def set_contact_plan(
        self,
        contacts: list[ContactEvent],
        default_delay_s: float = 0.0,
        default_bandwidth_bps: float = 100_000.0,
    ) -> None:
        """Give the router the contact plan (called by the engine before the run)."""
        self._contacts = list(contacts)
        self._default_delay = default_delay_s
        self._default_bandwidth_bps = default_bandwidth_bps
        self._reserved = {}
        self._pending = {}
        self._by_node = {}
        for i, c in enumerate(self._contacts):
            self._by_node.setdefault(c.node_a, []).append(i)
            self._by_node.setdefault(c.node_b, []).append(i)

    def _delay(self, contact: ContactEvent) -> float:
        return contact.delay_s if contact.delay_s is not None else self._default_delay

    def _bandwidth(self, contact: ContactEvent) -> float:
        bw = (
            contact.bandwidth_bps
            if contact.bandwidth_bps is not None
            else self._default_bandwidth_bps
        )
        return bw if bw > 0 else self._default_bandwidth_bps

    def route(
        self,
        here: str,
        destination: str,
        now: float,
        deadline: float = float("inf"),
        size_bytes: int = 0,
    ) -> tuple[str, float, tuple[int, str]] | None:
        """First hop, arrival time and first link of the earliest-arrival route, or ``None``.

        A link is usable only if the bundle can be fully sent before the contact ends,
        after the bytes already committed to that contact and direction.

        Args:
            here: Node holding the bundle.
            destination: Node the bundle is addressed to.
            now: Current time.
            deadline: Routes arriving later than this are ignored.
            size_bytes: Bundle size on the wire (0 ignores transmission time and capacity).
        """
        if here == destination:
            return None
        best: dict[str, float] = {here: now}
        first: dict[str, tuple[str, tuple[int, str]]] = {}
        heap: list[tuple[float, str]] = [(now, here)]
        while heap:
            t, node = heapq.heappop(heap)
            if t > best.get(node, float("inf")):
                continue
            if node == destination:
                hop, link = first[node]
                return hop, t, link
            for idx in self._by_node.get(node, ()):
                c = self._contacts[idx]
                other = c.node_b if c.node_a == node else c.node_a
                end = c.time + c.duration
                bw = self._bandwidth(c)
                backlog_s = self._reserved.get((idx, node), 0) * 8 / bw
                depart = max(t, c.time + backlog_s)
                tx_s = size_bytes * 8 / bw
                if depart + tx_s > end or (size_bytes == 0 and depart >= end):
                    continue
                arrive = depart + tx_s + self._delay(c)
                if arrive > deadline or arrive >= best.get(other, float("inf")):
                    continue
                best[other] = arrive
                first[other] = (other, (idx, node)) if node == here else first[node]
                heapq.heappush(heap, (arrive, other))
        return None

    def next_hop(
        self,
        here: str,
        destination: str,
        now: float,
        deadline: float = float("inf"),
        size_bytes: int = 0,
    ) -> tuple[str, float] | None:
        """First hop and arrival time of the earliest-arrival route, or ``None``."""
        found = self.route(here, destination, now, deadline, size_bytes)
        return None if found is None else (found[0], found[1])

    def _push(
        self, src: Node, dst: Node, now: float, out: list[tuple[str, str, SimBundle]]
    ) -> None:
        # Most urgent first, then oldest: the queue discipline for a contested contact.
        queue = sorted(src.get_bundles_for_transfer(), key=lambda b: (-b.priority, b.creation_time))
        for bundle in queue:
            if bundle.is_expired(now) or dst.has_bundle(bundle.bundle_id):
                continue
            if not dst.buffer_has_space():
                continue
            deadline = bundle.creation_time + bundle.ttl
            size = bundle.payload_size_bytes or len(bundle.payload)
            found = self.route(src.node_id, bundle.destination, now, deadline, size)
            if found is not None and found[0] == dst.node_id:
                link = found[2]
                if self._contacts[link[0]].time > now:
                    continue  # the best link is a later contact: wait for it
                self._reserved[link] = self._reserved.get(link, 0) + size
                self._pending[(bundle.bundle_id, src.node_id, dst.node_id)] = (link, size)
                copy_ = copy.copy(bundle)
                copy_.hop_count += 1
                out.append((src.node_id, dst.node_id, copy_))

    def on_transfer_result(
        self, sender: Node, receiver: Node, bundle: SimBundle, success: bool
    ) -> None:
        """Release the capacity reserved for a transfer that did not happen."""
        pending = self._pending.pop((bundle.bundle_id, sender.node_id, receiver.node_id), None)
        if pending is not None and not success:
            link, size = pending
            self._reserved[link] = max(0, self._reserved.get(link, 0) - size)

    def on_contact(
        self,
        node_a: Node,
        node_b: Node,
        current_time: float,
    ) -> list[tuple[str, str, SimBundle]]:
        """Forward each bundle the peer is the best next hop for."""
        transfers: list[tuple[str, str, SimBundle]] = []
        self._push(node_a, node_b, current_time, transfers)
        self._push(node_b, node_a, current_time, transfers)
        return transfers
