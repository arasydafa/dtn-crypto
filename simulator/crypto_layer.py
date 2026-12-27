# simulator/crypto_layer.py — Crypto integration layer for the DTN simulator.
# Purpose: Wraps dtn_crypto library to provide encryption/decryption for
#          simulation bundles, including key management for simulated nodes.
# Dependencies: dtn_crypto
# Usage: crypto = CryptoLayer(num_nodes=10); crypto.encrypt_bundle(bundle, src, dst)

"""Cryptographic integration layer for the DTN simulator.

Manages RSA key pairs and CP-ABE credentials for all simulated nodes,
and provides encrypt/decrypt operations that wrap the dtn_crypto library.
Measures and records encryption/decryption overhead timing.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from dtn_crypto.bundle import (
    BundleAuthenticationError,
    BundleBuilder,
    BundleIntegrityError,
    BundleMetadata,
    BundlePolicyError,
    BundlePriority,
    SecureBundle,
)
from dtn_crypto.cpabe import (
    CPABEBackend,
    CPABEDecryptionError,
    CPABEMasterKey,
    CPABEPublicParams,
    Policy,
    get_cpabe_service,
)
from dtn_crypto.utils import generate_rsa_keypair
from simulator.models import Node, SimBundle

logger = logging.getLogger(__name__)

# Default CP-ABE attributes for different node roles
DEFAULT_ATTRIBUTES: dict[str, list[str]] = {
    "default": ["role:node"],
    "relay": ["role:relay", "type:standard"],
    "ground_station": ["role:receiver", "clearance:high", "type:ground"],
    "satellite": ["role:relay", "type:satellite", "clearance:medium"],
    "commander": ["role:admin", "role:receiver", "clearance:top"],
    "medic": ["role:medic", "role:receiver", "dept:medical"],
    "responder": ["role:responder", "role:receiver", "type:field"],
}


class CryptoLayer:
    """Manages cryptographic operations for the DTN simulation.

    Sets up RSA key pairs and CP-ABE credentials for all nodes, and
    provides methods to encrypt bundles on creation and decrypt on delivery.

    Args:
        attribute_assignments: Optional dict mapping node_id to attribute list.
            If not provided, attributes are auto-assigned based on node role.
    """

    def __init__(
        self,
        attribute_assignments: dict[str, list[str]] | None = None,
        cpabe_backend: str = "simulated",
        rsa_key_pool: list[tuple[Any, Any]] | None = None,
    ) -> None:
        """Initialize the crypto layer.

        Args:
            attribute_assignments: Optional per-node attribute overrides.
            cpabe_backend: ``"simulated"`` (fast, not secure) or ``"bsw07"`` (real CP-ABE).
            rsa_key_pool: Optional list of RSA key pairs shared between several
                simulations (batch runs). Node *i* gets pool entry *i*; missing entries
                are generated and appended. Keys only identify nodes here and do not
                change any result, but a shared pool is for simulation only.
        """
        self._rsa_key_pool = rsa_key_pool
        self._keys_issued = 0
        self._cpabe_service = get_cpabe_service(cpabe_backend)
        self._master_key: CPABEMasterKey
        self._public_params: CPABEPublicParams
        self._master_key, self._public_params = self._cpabe_service.setup(key_id="dtn-sim")
        self._attribute_assignments = attribute_assignments or {}
        self._bundle_builder = BundleBuilder(self._cpabe_service, self._public_params)

    def setup_node_keys(self, node: Node) -> None:
        """Generate and assign RSA and CP-ABE keys to a node.

        Args:
            node: The node to set up keys for.
        """
        # Generate RSA key pair
        pool = self._rsa_key_pool
        if pool is not None and self._keys_issued < len(pool):
            priv, pub = pool[self._keys_issued]
        else:
            priv, pub = generate_rsa_keypair(key_size=2048)
            if pool is not None:
                pool.append((priv, pub))
        self._keys_issued += 1
        node.rsa_private_key = priv
        node.rsa_public_key = pub

        # Determine attributes for this node
        if node.node_id in self._attribute_assignments:
            attrs = self._attribute_assignments[node.node_id]
        elif node.attributes:
            attrs = node.attributes
        else:
            attrs = ["role:node", "role:receiver"]

        # Ensure attributes are set on the node
        node.attributes = attrs

        # Generate CP-ABE user key
        node.cpabe_user_key = self._cpabe_service.keygen(
            self._master_key,
            self._public_params,
            attrs,
            user_id=node.node_id,
        )

    def encrypt_bundle(
        self,
        bundle: SimBundle,
        dest_node: Node,
        source_node: Node | None = None,
    ) -> None:
        """Encrypt a bundle's payload for the destination node.

        Applies dual-layer encryption (CP-ABE inner + RSA-AES outer), binds the
        immutable header to the ciphertext, signs the bundle with the source
        node's key, and records the encryption time.

        Args:
            bundle: The simulation bundle to encrypt.
            dest_node: The destination node (need its public key).
            source_node: The sending node; if given, it signs the bundle.
        """
        if not bundle.payload:
            return
        if dest_node.rsa_public_key is None:
            logger.warning(
                "Cannot encrypt bundle %s: dest node %s has no RSA key",
                bundle.bundle_id,
                dest_node.node_id,
            )
            return

        # Build CP-ABE policy from destination attributes
        policy_str = bundle.cpabe_policy
        if not policy_str:
            # Default: require role:receiver OR role:node
            policy_str = "role:receiver OR role:node"

        start = time.perf_counter()

        try:
            policy = Policy(policy_str)
            secure_bundle = self._bundle_builder.create_secure_bundle(
                payload=bundle.payload,
                source=bundle.source,
                destination=bundle.destination,
                dest_public_key=dest_node.rsa_public_key,
                policy=policy,
                ttl=bundle.ttl,
                priority=BundlePriority(bundle.priority),
                max_hop_count=bundle.max_hop_count,
                bundle_id=bundle.bundle_id,
                creation_time=bundle.creation_time,
                source_private_key=source_node.rsa_private_key if source_node else None,
            )
            bundle.signature = secure_bundle.signature
            bundle.authenticated = secure_bundle.metadata.authenticated
            bundle.encrypted_payload = secure_bundle.encrypted_payload
            bundle.payload_hash = secure_bundle.metadata.payload_hash
        except Exception:
            logger.exception("Encryption failed for bundle %s", bundle.bundle_id)
            return

        elapsed_ms = (time.perf_counter() - start) * 1000
        bundle.encrypt_time_ms = elapsed_ms

    def encrypt_group_bundle(self, bundle: SimBundle, source_node: Node) -> None:
        """Encrypt a group bundle: CP-ABE only, signed by the source (no outer layer)."""
        if not bundle.payload or source_node.rsa_private_key is None:
            return
        start = time.perf_counter()
        try:
            secure_bundle = self._bundle_builder.create_group_bundle(
                payload=bundle.payload,
                source=bundle.source,
                group=bundle.destination.removeprefix("group:"),
                policy=Policy(bundle.cpabe_policy or "role:receiver OR role:node"),
                source_private_key=source_node.rsa_private_key,
                ttl=bundle.ttl,
                priority=BundlePriority(bundle.priority),
                max_hop_count=bundle.max_hop_count,
                bundle_id=bundle.bundle_id,
                creation_time=bundle.creation_time,
            )
        except Exception:
            logger.exception("Group encryption failed for bundle %s", bundle.bundle_id)
            return
        bundle.signature = secure_bundle.signature
        bundle.authenticated = secure_bundle.metadata.authenticated
        bundle.encrypted_payload = secure_bundle.encrypted_payload
        bundle.payload_hash = secure_bundle.metadata.payload_hash
        bundle.encrypt_time_ms = (time.perf_counter() - start) * 1000

    @staticmethod
    def _secure_bundle(bundle: SimBundle) -> SecureBundle:
        """Rebuild the library-level SecureBundle that a simulation bundle stands for."""
        metadata = BundleMetadata(
            bundle_id=bundle.bundle_id,
            source=bundle.source,
            destination=bundle.destination,
            creation_time=bundle.creation_time,
            ttl=bundle.ttl,
            priority=BundlePriority(bundle.priority),
            max_hop_count=bundle.max_hop_count,
            is_encrypted=True,
            crypto_layers=["cpabe"] if bundle.mode == "group" else ["cpabe", "rsa_aes"],
            payload_hash=bundle.payload_hash,
            authenticated=bundle.authenticated,
            mode=bundle.mode,
        )
        assert bundle.encrypted_payload is not None
        return SecureBundle(
            metadata=metadata,
            encrypted_payload=bundle.encrypted_payload,
            cpabe_policy=bundle.cpabe_policy,
            signature=bundle.signature,
        )

    def wire_size(self, bundle: SimBundle) -> int:
        """Bytes an encrypted bundle occupies on a link (see ``SecureBundle.wire_size``)."""
        return self._secure_bundle(bundle).wire_size()

    def verify_source_signature(self, bundle: SimBundle, source_node: Node | None) -> bool:
        """Check a bundle's source signature (what a relay can check without any secret key).

        A relay cannot read the bundle, but the signature covers the header and the
        ciphertext, so it can tell an unmodified bundle from a modified or forged one.

        Args:
            bundle: The bundle as received.
            source_node: The claimed source, whose public key verifies the signature;
                ``None`` (unknown source) never verifies.

        Returns:
            True only if the bundle is signed and the signature is valid.
        """
        if bundle.encrypted_payload is None:
            return True  # nothing is protected, nothing to verify
        if source_node is None or source_node.rsa_public_key is None or not bundle.signature:
            return False
        try:
            return self._secure_bundle(bundle).verify_signature(source_node.rsa_public_key)
        except Exception:
            logger.debug("Signature check of bundle %s failed unexpectedly", bundle.bundle_id)
            return False

    def decrypt_bundle(
        self,
        bundle: SimBundle,
        dest_node: Node,
        source_node: Node | None = None,
    ) -> bytes | None:
        """Decrypt a bundle's payload at the destination node.

        Verifies the source signature, then removes the RSA-AES and CP-ABE
        layers and records decryption time. A bundle whose claimed source is not
        a known node cannot be verified and is refused. On failure
        ``bundle.decrypt_failure`` says why: ``"authentication_fail"`` (forged,
        unknown source, or modified in transit), ``"policy_mismatch"`` (CP-ABE
        refused) or ``"error"``.

        Args:
            bundle: The simulation bundle to decrypt.
            dest_node: The destination node performing decryption.
            source_node: The claimed source node, whose public key verifies the
                signature; None means the claimed source is unknown.

        Returns:
            Decrypted plaintext bytes, or None if decryption fails.
        """
        bundle.decrypt_failure = None
        if bundle.encrypted_payload is None:
            return bundle.payload if bundle.payload else None

        needs_rsa = bundle.mode != "group"
        if (needs_rsa and dest_node.rsa_private_key is None) or dest_node.cpabe_user_key is None:
            logger.warning(
                "Cannot decrypt bundle %s: node %s missing keys",
                bundle.bundle_id,
                dest_node.node_id,
            )
            return None

        if source_node is None or source_node.rsa_public_key is None:
            # Nothing to verify the signature against: never decrypt on trust.
            logger.warning(
                "Bundle %s names an unknown source %r; refusing it", bundle.bundle_id, bundle.source
            )
            bundle.decrypt_failure = "authentication_fail"
            return None

        start = time.perf_counter()

        try:
            secure_bundle = self._secure_bundle(bundle)
            plaintext = secure_bundle.decrypt_payload(
                dest_node.rsa_private_key,
                dest_node.cpabe_user_key,
                self._public_params,
                self._cpabe_service,
                source_public_key=source_node.rsa_public_key,
            )
        except BundleAuthenticationError:
            logger.warning(
                "Authentication failed for bundle %s at node %s (forged or modified)",
                bundle.bundle_id,
                dest_node.node_id,
            )
            bundle.decrypt_failure = "authentication_fail"
            return None
        except BundleIntegrityError:
            logger.warning(
                "SHA-256 integrity check failed for bundle %s at node %s",
                bundle.bundle_id,
                dest_node.node_id,
            )
            bundle.integrity_verified = False
            bundle.decrypt_failure = "integrity_fail"
            return None
        except (BundlePolicyError, CPABEDecryptionError):
            logger.debug(
                "CP-ABE policy mismatch for bundle %s at node %s",
                bundle.bundle_id,
                dest_node.node_id,
            )
            bundle.decrypt_failure = "policy_mismatch"
            return None
        except Exception:
            logger.debug(
                "Decryption failed for bundle %s at node %s",
                bundle.bundle_id,
                dest_node.node_id,
            )
            bundle.decrypt_failure = "error"
            return None

        elapsed_ms = (time.perf_counter() - start) * 1000
        bundle.decrypt_time_ms = elapsed_ms
        bundle.integrity_verified = True

        return plaintext

    @property
    def cpabe_service(self) -> CPABEBackend:
        """Access the CP-ABE service."""
        return self._cpabe_service

    @property
    def public_params(self) -> CPABEPublicParams:
        """Access the CP-ABE public parameters."""
        return self._public_params
