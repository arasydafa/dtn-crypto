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
specification (CCSDS 734.3-B-1 / RFC 9171 context): it ignores link capacity
and volume limits, queued backlog, route lists and anti-loop rules, and
treats contacts as undirected. It needs a contact plan, so it does nothing on
randomly generated contacts.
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
    """Earliest-arrival forwarding over a known contact plan."""

    name = "cgr"

    def __init__(self) -> None:
        self._contacts: list[ContactEvent] = []
        self._by_node: dict[str, list[ContactEvent]] = {}

    def set_contact_plan(self, contacts: list[ContactEvent], default_delay_s: float = 0.0) -> None:
        """Give the router the contact plan (called by the engine before the run)."""
        self._contacts = list(contacts)
        self._default_delay = default_delay_s
        self._by_node = {}
        for c in self._contacts:
            self._by_node.setdefault(c.node_a, []).append(c)
            self._by_node.setdefault(c.node_b, []).append(c)

    def _delay(self, contact: ContactEvent) -> float:
        return contact.delay_s if contact.delay_s is not None else self._default_delay

    def next_hop(
        self, here: str, destination: str, now: float, deadline: float = float("inf")
    ) -> tuple[str, float] | None:
        """First hop and arrival time of the earliest-arrival route, or ``None``.

        Args:
            here: Node holding the bundle.
            destination: Node the bundle is addressed to.
            now: Current time.
            deadline: Routes arriving later than this are ignored.
        """
        if here == destination:
            return None
        best: dict[str, float] = {here: now}
        first: dict[str, str] = {}
        heap: list[tuple[float, str]] = [(now, here)]
        while heap:
            t, node = heapq.heappop(heap)
            if t > best.get(node, float("inf")):
                continue
            if node == destination:
                return first[node], t
            for c in self._by_node.get(node, ()):
                other = c.node_b if c.node_a == node else c.node_a
                end = c.time + c.duration
                depart = max(t, c.time)
                if depart >= end:
                    continue
                arrive = depart + self._delay(c)
                if arrive > deadline or arrive >= best.get(other, float("inf")):
                    continue
                best[other] = arrive
                first[other] = other if node == here else first[node]
                heapq.heappush(heap, (arrive, other))
        return None

    def _push(
        self, src: Node, dst: Node, now: float, out: list[tuple[str, str, SimBundle]]
    ) -> None:
        for bundle in src.get_bundles_for_transfer():
            if bundle.is_expired(now) or dst.has_bundle(bundle.bundle_id):
                continue
            if not dst.buffer_has_space():
                continue
            deadline = bundle.creation_time + bundle.ttl
            hop = self.next_hop(src.node_id, bundle.destination, now, deadline)
            if hop is not None and hop[0] == dst.node_id:
                copy_ = copy.copy(bundle)
                copy_.hop_count += 1
                out.append((src.node_id, dst.node_id, copy_))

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
