# simulator/attacks.py — Adversary models for the DTN simulator.
# Purpose: Defines compromised-node behaviours so the simulator can measure how well the
#          cryptographic design resists them (detection rate, confidentiality breaches).
# Dependencies: dtn_crypto
# Usage: attackers = assign_attackers(20, "tamper", 0.2, seed=1)  # {"node-3": "tamper", ...}

"""Adversary models for security evaluation (defensive research).

Threat model: some nodes are *compromised*. A compromised node holds only its
own legitimate keys (its RSA key pair and its CP-ABE attribute key), follows
the contact schedule, and deviates from the protocol as described below. It
cannot break the primitives; the question is what the protocol design lets it
get away with.

* ``blackhole`` — accepts bundles it relays, then silently discards them
  (availability attack). Not detectable cryptographically; shows up as lost
  deliveries.
* ``tamper`` — modifies bundles it relays: flips a ciphertext bit, extends the
  TTL, or redirects the destination. With header authentication every one of
  these must be detected at the destination.
* ``forge`` — injects bundles that claim to come from another node, encrypted
  to a real destination (anyone can do that: RSA encryption does not
  authenticate the sender). The destination must reject them by signature.
* ``insider`` — a node that is the *destination* of a bundle whose CP-ABE policy
  it does not satisfy tries to read it anyway. With the simulated (stand-in)
  CP-ABE backend this succeeds, because the policy key derives from public
  parameters; with the real ``bsw07`` backend it cannot. This quantifies why the
  stand-in is not secure.
"""

from __future__ import annotations

import base64
import copy
import random
from typing import TYPE_CHECKING

from dtn_crypto.cpabe import CPABECiphertext, CPABEPublicParams, CPABEService
from dtn_crypto.rsa_aes import HybridCiphertext, hybrid_decrypt

if TYPE_CHECKING:
    from simulator.crypto_layer import CryptoLayer
    from simulator.models import Node, SimBundle

ATTACKS = ("blackhole", "tamper", "forge", "insider")

#: Probability that a forge attacker injects a bundle at a contact it takes part in.
FORGE_PROBABILITY = 0.5


def assign_attackers(
    num_nodes: int,
    attack: str,
    fraction: float,
    seed: int,
) -> dict[str, str]:
    """Choose which nodes are compromised.

    Args:
        num_nodes: Number of nodes (ids ``node-0`` .. ``node-<n-1>``).
        attack: One of :data:`ATTACKS`.
        fraction: Fraction of nodes to compromise (0 disables the attack;
            otherwise at least one node).
        seed: Seed for a reproducible choice (independent of the workload RNG).

    Returns:
        Mapping node id -> attack name.

    Raises:
        ValueError: If the attack name is unknown or the fraction is out of range.
    """
    if attack not in ATTACKS:
        raise ValueError(f"Unknown attack '{attack}'. Available: {', '.join(ATTACKS)}")
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("attacker fraction must be between 0 and 1")
    if fraction == 0.0:
        return {}
    count = min(num_nodes, max(1, round(fraction * num_nodes)))
    rng = random.Random(seed ^ 0x5EED)
    chosen = rng.sample([f"node-{i}" for i in range(num_nodes)], count)
    return {node_id: attack for node_id in sorted(chosen)}


def tamper_bundle(
    bundle: SimBundle, rng: random.Random, attacker_id: str, node_ids: list[str]
) -> str:
    """Modify a relayed bundle copy in place (never the sender's own copy).

    Args:
        bundle: The in-flight copy to modify.
        rng: Attack RNG.
        attacker_id: The tampering node.
        node_ids: All node ids (for choosing a bogus destination).

    Returns:
        The kind of tampering applied: ``ciphertext``, ``ttl`` or ``destination``.
    """
    bundle.tampered_by = attacker_id
    kind = rng.choice(["ciphertext", "ttl", "destination"])
    if kind == "ciphertext" and bundle.encrypted_payload is not None:
        payload = dict(bundle.encrypted_payload)  # new dict: copies share the original
        field = "cpabe_ciphertext" if bundle.mode == "group" else "ciphertext"
        raw = bytearray(base64.urlsafe_b64decode(payload[field]))
        raw[rng.randrange(len(raw))] ^= 1 << rng.randrange(8)
        payload[field] = base64.urlsafe_b64encode(bytes(raw)).decode("ascii")
        bundle.encrypted_payload = payload
        return "ciphertext"
    if kind == "destination":
        others = [n for n in node_ids if n not in (bundle.destination, attacker_id)]
        if others:
            bundle.destination = rng.choice(others)
            return "destination"
    bundle.ttl = bundle.ttl * 10
    return "ttl"


def try_abe_bypass(
    crypto: CryptoLayer,
    bundle: SimBundle,
    insider: Node,
) -> bytes | None:
    """Try to read a bundle addressed to ``insider`` despite failing its CP-ABE policy.

    The insider legitimately unwraps the outer RSA-AES layer (the bundle is
    addressed to it) and then attacks the inner layer using only public
    information. This works against the simulated stand-in (the policy key is
    derived from the public parameters) and cannot work against real CP-ABE.

    Args:
        crypto: The simulation's crypto layer.
        bundle: The bundle the insider failed to decrypt legitimately.
        insider: The compromised destination node.

    Returns:
        The plaintext if the attack succeeds, else None.
    """
    service = crypto.cpabe_service
    if bundle.encrypted_payload is None:
        return None
    if not isinstance(service, CPABEService):
        return None  # real CP-ABE: nothing to exploit without a satisfying key
    if bundle.mode == "group":
        # No outer layer: any node that holds the bundle can attack the CP-ABE layer.
        try:
            from dtn_crypto.utils import base64_to_bytes

            ct = CPABECiphertext.from_bytes(
                base64_to_bytes(bundle.encrypted_payload["cpabe_ciphertext"])
            )
            return _decrypt_with_public_params_only(ct, crypto.public_params)
        except Exception:
            return None
    if insider.rsa_private_key is None:
        return None
    try:
        outer = HybridCiphertext.from_dict(bundle.encrypted_payload)
        outer = copy.copy(outer)
        inner_bytes = hybrid_decrypt(_with_header_aad(outer, bundle), insider.rsa_private_key)
        ct = CPABECiphertext.from_bytes(inner_bytes)
        public: CPABEPublicParams = crypto.public_params
        return _decrypt_with_public_params_only(ct, public)
    except Exception:
        return None


def _with_header_aad(outer: HybridCiphertext, bundle: SimBundle) -> HybridCiphertext:
    """Attach the header AAD the legitimate recipient would recompute."""
    from dataclasses import replace

    from dtn_crypto.bundle import BundleMetadata, BundlePriority

    metadata = BundleMetadata(
        bundle_id=bundle.bundle_id,
        source=bundle.source,
        destination=bundle.destination,
        creation_time=bundle.creation_time,
        ttl=bundle.ttl,
        priority=BundlePriority(bundle.priority),
        max_hop_count=bundle.max_hop_count,
    )
    return replace(outer, aad=metadata.header_bytes())


def _decrypt_with_public_params_only(
    ct: CPABECiphertext, public: CPABEPublicParams
) -> bytes | None:
    """The stand-in's break: derive the policy key from public data and decrypt."""
    import hashlib
    import hmac

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    policy_key = hmac.new(
        public.public_seed,
        b"cpabe-policy:" + ct.policy.policy_string.strip().lower().encode("utf-8"),
        hashlib.sha256,
    ).digest()
    sym_key = bytes(a ^ b for a, b in zip(ct.encrypted_key, policy_key, strict=True))
    try:
        return AESGCM(sym_key).decrypt(ct.nonce, ct.ciphertext, None)
    except Exception:
        return None
