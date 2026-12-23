# simulator/routers/base.py — Abstract base class for DTN routing algorithms.
# Purpose: Defines the interface that all routing strategies must implement.
# Dependencies: simulator.models
# Usage: Subclass BaseRouter and implement on_contact()

"""Abstract base class for DTN routing algorithms."""

from __future__ import annotations

import abc
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from simulator.models import Node, SimBundle

logger = logging.getLogger(__name__)


class BaseRouter(abc.ABC):
    """Abstract base class for DTN routing algorithms.

    All routing strategies must implement the on_contact method, which
    decides which bundles to forward when two nodes come into contact.

    Attributes:
        name: Human-readable name of the routing algorithm.
    """

    name: str = "base"

    @abc.abstractmethod
    def on_contact(
        self,
        node_a: Node,
        node_b: Node,
        current_time: float,
    ) -> list[tuple[str, str, SimBundle]]:
        """Handle a contact event between two nodes.

        Decides which bundles to forward between the two nodes based on
        the routing strategy.

        Args:
            node_a: The first node in the contact.
            node_b: The second node in the contact.
            current_time: Current simulation time in seconds.

        Returns:
            List of (from_node_id, to_node_id, bundle) tuples representing
            bundle transfers to execute.
        """

    def plan(
        self,
        node_a: Node,
        node_b: Node,
        current_time: float,
    ) -> list[tuple[str, str, SimBundle]]:
        """Plan transfers for two nodes that are *already* in contact.

        Called when a bundle is created or received while a contact is active.
        Unlike :meth:`on_contact` it must not update encounter state (e.g.
        PRoPHET predictabilities), which only changes when contacts begin.
        The default delegates to :meth:`on_contact`, which is correct for
        routers without encounter state.

        Args:
            node_a: First node of the active contact.
            node_b: Second node of the active contact.
            current_time: Current simulation time in seconds.

        Returns:
            Transfers to attempt, as for :meth:`on_contact`.
        """
        return self.on_contact(node_a, node_b, current_time)

    def on_transfer_result(  # noqa: B027
        self,
        sender: Node,
        receiver: Node,
        bundle: SimBundle,
        success: bool,
    ) -> None:
        """Called by the engine once the outcome of each planned transfer is known.

        The engine calls this exactly once for every transfer returned by
        :meth:`on_contact`: immediately if it is refused (contact capacity, hop
        limit) or when it arrives (possibly refused then: buffer full,
        duplicate, expired). Routers that reserve per-copy state while planning
        (e.g. Spray-and-Wait tokens) should release it here when ``success``
        is False.

        Args:
            sender: The sending node.
            receiver: The receiving node.
            bundle: The copy that was (or would have been) transferred.
            success: Whether the receiver accepted the copy.
        """

    def on_node_join(self, node: Node) -> None:  # noqa: B027
        """Called when a node joins the network.

        Override to initialize router-specific state on the node.

        Args:
            node: The node that joined.
        """

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}()"
