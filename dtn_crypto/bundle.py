# bundle.py — DTN Bundle wrapping with layered hybrid cryptography.
# Purpose: Implements DTN Bundle Protocol-like containers that wrap payloads
#          with layered RSA-AES + CP-ABE encryption for delay-tolerant networks.
# Dependencies: cryptography, dtn_crypto.rsa_aes, dtn_crypto.cpabe
# Usage:
#   from dtn_crypto.bundle import BundleBuilder, SecureBundle
#   builder = BundleBuilder(cpabe_service, public_params)
#   bundle = builder.create_secure_bundle(payload, src, dst, rsa_pub, policy)
#   plaintext = bundle.decrypt_payload(rsa_priv, user_key, public_params, cpabe_service,
#                                      source_public_key=source_rsa_pub)

"""DTN Bundle wrapping with layered hybrid RSA-AES + CP-ABE encryption.

Implements a secure bundle format for Delay-Tolerant Networks (DTN) where
each bundle payload is protected by two cryptographic layers:

Layer 1 (Inner): CP-ABE encryption — policy-based access control ensuring
    only nodes with matching attributes can access the content.
Layer 2 (Outer): RSA-AES hybrid encryption — public-key encryption ensuring
    only the intended destination node can unwrap the inner layer.

This dual-layer approach provides both confidentiality (RSA-AES) and
fine-grained access control (CP-ABE) suitable for disconnected, multi-hop
network environments.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from .cpabe import (
    CPABEBackend,
    CPABECiphertext,
    CPABEDecryptionError,
    CPABEPublicParams,
    CPABEUserKey,
    Policy,
)
from .rsa_aes import HybridCiphertext, hybrid_decrypt, hybrid_encrypt
from .utils import current_timestamp


class BundlePriority(IntEnum):
    """Bundle priority levels per DTN Bundle Protocol.

    Attributes:
        BULK: Lowest priority, delay-tolerant bulk data.
        NORMAL: Standard priority.
        EXPEDITED: High priority, time-sensitive.
        CRITICAL: Highest priority, mission-critical data.
    """

    BULK = 0
    NORMAL = 1
    EXPEDITED = 2
    CRITICAL = 3


@dataclass
class BundleMetadata:
    """Metadata header for a DTN bundle.

    Attributes:
        bundle_id: Unique identifier for this bundle.
        source: Source node identifier.
        destination: Destination node identifier.
        creation_time: Unix timestamp of bundle creation.
        ttl: Time-to-live in seconds.
        priority: Bundle priority level.
        hop_count: Number of hops this bundle has traversed.
        max_hop_count: Maximum allowed hops before the bundle is dropped.
        is_encrypted: Whether the payload is encrypted.
        crypto_layers: List of cryptographic layers applied (e.g., ["rsa_aes", "cpabe"]).
        payload_hash: SHA-256 fingerprint of the *encrypted* payload, for display and logs.
            It is deliberately not a hash of the plaintext (an unkeyed plaintext hash in clear
            metadata would let anyone confirm a guessed message) and it is not a security
            control: integrity comes from AES-GCM and the source signature.
        authenticated: Always True for bundles built by this library (the header is bound to
            the ciphertext). It is informational and never trusted when decrypting.
        mode: ``"unicast"`` (default: RSA-AES to one destination node, then CP-ABE) or
            ``"group"`` (CP-ABE only, addressed to a group endpoint such as ``group:medics``;
            anyone whose attributes satisfy the policy can read it, nobody else). The mode is
            part of the signed header, so it cannot be switched in transit.
    """

    bundle_id: str
    source: str
    destination: str
    creation_time: float
    ttl: int = 3600
    priority: BundlePriority = BundlePriority.NORMAL
    hop_count: int = 0
    max_hop_count: int = 32
    is_encrypted: bool = False
    crypto_layers: list[str] = field(default_factory=list)
    payload_hash: str = ""
    authenticated: bool = False
    mode: str = "unicast"

    def header_bytes(self) -> bytes:
        """Canonical encoding of the *immutable* header fields.

        These are bound to the ciphertext as AEAD associated data and signed by
        the source, so a relay cannot change them undetected. ``hop_count`` is
        deliberately excluded because every hop legitimately changes it.

        Returns:
            Deterministic JSON bytes of the immutable header.
        """
        header = {
            "bundle_id": self.bundle_id,
            "source": self.source,
            "destination": self.destination,
            "creation_time": self.creation_time,
            "ttl": self.ttl,
            "priority": int(self.priority),
            "max_hop_count": self.max_hop_count,
        }
        if self.mode != "unicast":
            # Only added for non-default modes, so unicast headers stay byte-identical.
            header["mode"] = self.mode
        return json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")

    def is_expired(self, current_time: float | None = None) -> bool:
        """Check if this bundle has expired based on TTL.

        Args:
            current_time: The current time to check against. Uses wall clock if None.

        Returns:
            True if the bundle has expired.
        """
        if current_time is None:
            current_time = time.time()
        return (current_time - self.creation_time) > self.ttl

    def increment_hop(self) -> bool:
        """Increment the hop count and check if max hops exceeded.

        Returns:
            True if the bundle is still valid (under max hops), False if it
            should be dropped.
        """
        self.hop_count += 1
        return self.hop_count <= self.max_hop_count

    def to_dict(self) -> dict[str, object]:
        """Serialize metadata to a dictionary.

        Returns:
            Dictionary representation of the metadata.
        """
        return {
            "bundle_id": self.bundle_id,
            "source": self.source,
            "destination": self.destination,
            "creation_time": self.creation_time,
            "ttl": self.ttl,
            "priority": int(self.priority),
            "hop_count": self.hop_count,
            "max_hop_count": self.max_hop_count,
            "is_encrypted": self.is_encrypted,
            "crypto_layers": self.crypto_layers,
            "payload_hash": self.payload_hash,
            "authenticated": self.authenticated,
            "mode": self.mode,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BundleMetadata:
        """Deserialize metadata from a dictionary.

        Args:
            data: Dictionary representation of the metadata.

        Returns:
            A BundleMetadata instance.
        """
        return cls(
            bundle_id=str(data["bundle_id"]),
            source=str(data["source"]),
            destination=str(data["destination"]),
            creation_time=float(data["creation_time"]),
            ttl=int(data["ttl"]),
            priority=BundlePriority(int(data["priority"])),
            hop_count=int(data["hop_count"]),
            max_hop_count=int(data["max_hop_count"]),
            is_encrypted=bool(data["is_encrypted"]),
            crypto_layers=list(data["crypto_layers"]),
            payload_hash=str(data.get("payload_hash", "")),
            authenticated=bool(data.get("authenticated", False)),
            mode=str(data.get("mode", "unicast")),
        )


# Marks a decrypt_payload() argument that must be passed explicitly (None is a real choice).
_REQUIRED: Any = object()
_PSS = padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH)


def payload_fingerprint(encrypted_payload: dict[str, str]) -> str:
    """SHA-256 fingerprint of an encrypted payload (RSA-wrapped key, nonce, ciphertext).

    Args:
        encrypted_payload: The serialized outer-layer ciphertext dict.

    Returns:
        Hex digest, length-prefixed so field boundaries cannot be shifted.
    """
    digest = hashlib.sha256()
    if "cpabe_ciphertext" in encrypted_payload:  # group bundle: no outer layer
        digest.update(str(encrypted_payload["cpabe_ciphertext"]).encode("ascii"))
        return digest.hexdigest()
    for name in ("encrypted_key", "nonce", "ciphertext"):
        raw = str(encrypted_payload.get(name, "")).encode("ascii")
        digest.update(len(raw).to_bytes(4, "big"))
        digest.update(raw)
    return digest.hexdigest()


@dataclass
class SecureBundle:
    """A DTN bundle with layered cryptographic protection.

    The payload is encrypted with two layers:
    1. Inner layer: CP-ABE (policy-based access control)
    2. Outer layer: RSA-AES hybrid (destination-specific encryption)

    To decrypt, the receiver must first unwrap RSA-AES (using their private key),
    then decrypt CP-ABE (using their attribute-based key).

    Attributes:
        metadata: Bundle metadata header.
        encrypted_payload: The outer-layer RSA-AES ciphertext as a serialized dict,
            or the raw payload bytes if unencrypted.
        cpabe_policy: The CP-ABE policy string applied to this bundle, if any.
        signature: Base64 RSA-PSS signature by the source over the immutable
            header and the encrypted payload, or None for unsigned bundles.
    """

    metadata: BundleMetadata
    encrypted_payload: dict[str, str]
    cpabe_policy: str | None = None
    signature: str | None = None

    def signing_input(self) -> bytes:
        """Bytes the source signs: immutable header plus a digest of the ciphertext."""
        digest = hashlib.sha256(
            json.dumps(self.encrypted_payload, sort_keys=True, separators=(",", ":")).encode()
        ).digest()
        return b"dtn-crypto bundle v1|" + self.metadata.header_bytes() + b"|" + digest

    def wire_size(self) -> int:
        """Bytes the bundle needs on a link, with every field sent as raw binary.

        The sum of the canonical immutable header, the hop count (4 bytes), the
        RSA-wrapped session key, the GCM nonce, the ciphertext (which includes the
        inner CP-ABE ciphertext and the GCM tag) and the signature if present, plus
        a 4-byte length prefix for each variable field. The associated data is not
        counted: it is recomputed from the header. The inner CP-ABE ciphertext is
        serialized in its compact binary form (``CPABECiphertext.to_bytes``). A group
        bundle has no outer layer: just the CP-ABE ciphertext.

        Returns:
            The size in bytes.
        """
        from .utils import base64_to_bytes

        if self.metadata.mode == "group":
            fields = ["cpabe_ciphertext"]
        else:
            fields = ["encrypted_key", "nonce", "ciphertext"]
        raw = [
            len(self.metadata.header_bytes()),
            4,
            *(len(base64_to_bytes(self.encrypted_payload[k])) for k in fields),
        ]
        if self.signature:
            raw.append(len(base64.urlsafe_b64decode(self.signature.encode("ascii"))))
        return sum(raw) + 4 * (len(raw) - 1)

    def sign(self, source_private_key: rsa.RSAPrivateKey) -> None:
        """Sign the bundle with the source node's RSA key (RSA-PSS, SHA-256)."""
        raw = source_private_key.sign(self.signing_input(), _PSS, hashes.SHA256())
        self.signature = base64.urlsafe_b64encode(raw).decode("ascii")

    def verify_signature(self, source_public_key: rsa.RSAPublicKey) -> bool:
        """Check the source's signature over the header and ciphertext.

        Args:
            source_public_key: The claimed source node's RSA public key.

        Returns:
            True only if a signature is present and valid.
        """
        if not self.signature:
            return False
        try:
            source_public_key.verify(
                base64.urlsafe_b64decode(self.signature.encode("ascii")),
                self.signing_input(),
                _PSS,
                hashes.SHA256(),
            )
        except (InvalidSignature, ValueError):
            return False
        return True

    def decrypt_payload(
        self,
        rsa_private_key: rsa.RSAPrivateKey | None,
        cpabe_user_key: CPABEUserKey,
        cpabe_public_params: CPABEPublicParams,
        cpabe_service: CPABEBackend,
        source_public_key: rsa.RSAPublicKey | None = _REQUIRED,  # type: ignore[assignment]
    ) -> bytes:
        """Decrypt the bundle payload through both cryptographic layers.

        Decryption order:
        0. Verify the source's signature with ``source_public_key``
        1. RSA-AES hybrid decryption (outer layer) to recover CP-ABE ciphertext;
           the immutable header, recomputed from the metadata in hand, is the AEAD
           associated data, so any header modification is detected here
        2. CP-ABE decryption (inner layer) to recover plaintext

        Args:
            rsa_private_key: The destination node's RSA private key (unused, may be
                ``None``, for group bundles).
            cpabe_user_key: The user's CP-ABE attribute-based key.
            cpabe_public_params: CP-ABE public parameters.
            cpabe_service: The CP-ABE service instance for decryption.
            source_public_key: The claimed source's RSA public key; the bundle must
                carry a valid signature from that key. This argument is required.
                Pass ``None`` only to skip source authentication on purpose: anyone
                who knows the destination's public key can then forge a bundle.

        Returns:
            The decrypted plaintext bytes.

        Raises:
            TypeError: If ``source_public_key`` was not passed at all.
            BundleAuthenticationError: If the signature is missing/invalid, or
                the outer layer fails authentication (tampered ciphertext or header).
            BundleDecryptionError: If an inner decryption layer fails.
        """
        if source_public_key is _REQUIRED:
            raise TypeError(
                "decrypt_payload() needs source_public_key: pass the source's RSA public key "
                "to verify its signature, or None to skip source authentication on purpose "
                "(without it anyone who knows your public key can forge a bundle)."
            )
        if self.metadata.mode == "group" and source_public_key is None:
            # A group bundle has no outer AEAD binding its header: the signature is the
            # only thing tying the header to the ciphertext, so it may never be skipped.
            raise BundleAuthenticationError(
                f"Group bundle {self.metadata.bundle_id} must be verified against its source"
            )
        if source_public_key is not None and not self.verify_signature(source_public_key):
            raise BundleAuthenticationError(
                f"Invalid or missing source signature for bundle {self.metadata.bundle_id}"
            )
        if self.metadata.mode == "group":
            return self._decrypt_group(cpabe_user_key, cpabe_public_params, cpabe_service)
        try:
            # Layer 2 (Outer): RSA-AES hybrid decryption
            hybrid_ct = HybridCiphertext.from_dict(self.encrypted_payload)
            # Never trust the AAD stored in the dict, nor the ``authenticated`` flag
            # (both travel with the bundle and could be changed in transit): always
            # recompute the AAD from the header we were handed, so header tampering
            # fails the GCM tag.
            hybrid_ct = dataclasses.replace(hybrid_ct, aad=self.metadata.header_bytes())
            if rsa_private_key is None:
                raise ValueError("a unicast bundle needs the destination's RSA private key")
            cpabe_ct_bytes = hybrid_decrypt(hybrid_ct, rsa_private_key)
        except Exception as e:
            raise BundleAuthenticationError(
                f"RSA-AES decryption failed for bundle {self.metadata.bundle_id}: {e}"
            ) from e

        try:
            # Deserialize the CP-ABE ciphertext
            cpabe_ct = CPABECiphertext.from_bytes(cpabe_ct_bytes)
        except Exception as e:
            raise BundleDecryptionError(
                f"CP-ABE ciphertext deserialization failed for bundle "
                f"{self.metadata.bundle_id}: {e}"
            ) from e

        try:
            # Layer 1 (Inner): CP-ABE decryption
            plaintext = cpabe_service.decrypt(cpabe_ct, cpabe_user_key, cpabe_public_params)
        except CPABEDecryptionError as e:
            raise BundlePolicyError(
                f"CP-ABE decryption failed for bundle {self.metadata.bundle_id}: {e}"
            ) from e

        return plaintext

    def _decrypt_group(
        self,
        cpabe_user_key: CPABEUserKey,
        cpabe_public_params: CPABEPublicParams,
        cpabe_service: CPABEBackend,
    ) -> bytes:
        """CP-ABE decryption of a group bundle (the signature was verified by the caller)."""
        from .utils import base64_to_bytes

        try:
            cpabe_ct = CPABECiphertext.from_bytes(
                base64_to_bytes(self.encrypted_payload["cpabe_ciphertext"])
            )
        except Exception as e:
            raise BundleDecryptionError(
                f"CP-ABE ciphertext deserialization failed for bundle {self.metadata.bundle_id}: {e}"
            ) from e
        try:
            return cpabe_service.decrypt(cpabe_ct, cpabe_user_key, cpabe_public_params)
        except CPABEDecryptionError as e:
            raise BundlePolicyError(
                f"CP-ABE decryption failed for bundle {self.metadata.bundle_id}: {e}"
            ) from e

    def to_dict(self) -> dict[str, object]:
        """Serialize the secure bundle to a dictionary.

        Returns:
            Dictionary representation of the bundle.
        """
        return {
            "metadata": self.metadata.to_dict(),
            "encrypted_payload": self.encrypted_payload,
            "cpabe_policy": self.cpabe_policy,
            "signature": self.signature,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SecureBundle:
        """Deserialize a secure bundle from a dictionary.

        Args:
            data: Dictionary representation of the bundle.

        Returns:
            A SecureBundle instance.
        """
        return cls(
            metadata=BundleMetadata.from_dict(data["metadata"]),
            encrypted_payload=data["encrypted_payload"],
            cpabe_policy=data.get("cpabe_policy"),
            signature=data.get("signature"),
        )


class BundleDecryptionError(Exception):
    """Raised when bundle decryption fails at any layer."""


class BundlePolicyError(BundleDecryptionError):
    """Raised when the CP-ABE layer refuses: the key does not satisfy the policy."""


class BundleAuthenticationError(BundleDecryptionError):
    """Raised when the source signature or the outer-layer authentication fails.

    This means the bundle was forged, or its ciphertext or immutable header was
    modified in transit; it says nothing about policy or key mismatches.
    """


class BundleIntegrityError(BundleDecryptionError):
    """Historical: integrity failure after decryption.

    ``decrypt_payload`` no longer raises it (integrity comes from AES-GCM and the source
    signature, which raise :class:`BundleAuthenticationError`); the class is kept so
    existing ``except`` clauses still work.
    """


class BundleBuilder:
    """Factory for creating secure DTN bundles with layered encryption.

    Handles the full encryption pipeline: CP-ABE inner layer, then RSA-AES
    outer layer, producing a SecureBundle ready for DTN transmission.

    Args:
        cpabe_service: The CP-ABE service for inner-layer encryption.
        cpabe_public_params: CP-ABE public parameters.

    Example:
        >>> builder = BundleBuilder(cpabe_service, public_params)
        >>> bundle = builder.create_secure_bundle(
        ...     payload=b"Hello, DTN!",
        ...     source="node-A",
        ...     destination="node-B",
        ...     dest_public_key=node_b_rsa_pub,
        ...     policy=Policy("role:receiver AND clearance:high"),
        ... )
    """

    def __init__(
        self,
        cpabe_service: CPABEBackend,
        cpabe_public_params: CPABEPublicParams,
    ) -> None:
        """Initialize the BundleBuilder.

        Args:
            cpabe_service: The CP-ABE service for inner-layer encryption.
            cpabe_public_params: CP-ABE public parameters for encryption.
        """
        self._cpabe_service = cpabe_service
        self._cpabe_public_params = cpabe_public_params

    def create_secure_bundle(
        self,
        payload: bytes,
        source: str,
        destination: str,
        dest_public_key: rsa.RSAPublicKey,
        policy: Policy,
        ttl: int = 3600,
        priority: BundlePriority = BundlePriority.NORMAL,
        max_hop_count: int = 32,
        bundle_id: str | None = None,
        creation_time: float | None = None,
        source_private_key: rsa.RSAPrivateKey | None = None,
    ) -> SecureBundle:
        """Create a fully encrypted secure DTN bundle.

        Encryption pipeline:
        1. Encrypt payload with CP-ABE under the given policy (inner layer)
        2. Serialize CP-ABE ciphertext to JSON bytes
        3. Encrypt serialized CP-ABE ciphertext with RSA-AES hybrid (outer layer)
        4. Package into a SecureBundle with metadata

        Args:
            payload: The plaintext data to protect.
            source: Source node identifier.
            destination: Destination node identifier.
            dest_public_key: RSA public key of the destination node.
            policy: CP-ABE access policy for this bundle.
            ttl: Time-to-live in seconds (default 3600).
            priority: Bundle priority level.
            max_hop_count: Maximum hops before bundle is dropped.
            bundle_id: Optional bundle ID. Auto-generated UUID if None.
            creation_time: Optional creation timestamp. Uses current time if None.
            source_private_key: If given, the source signs the bundle (RSA-PSS)
                so destinations can authenticate the sender.

        Returns:
            A SecureBundle with layered encryption applied. The immutable
            header is bound to the outer ciphertext as associated data.

        Raises:
            ValueError: If payload is empty.
        """
        if not payload:
            raise ValueError("Payload must not be empty.")

        if bundle_id is None:
            bundle_id = str(uuid.uuid4())
        if creation_time is None:
            creation_time = current_timestamp()

        # Layer 1 (Inner): CP-ABE encryption under policy
        cpabe_ct = self._cpabe_service.encrypt(payload, self._cpabe_public_params, policy)
        cpabe_ct_bytes = cpabe_ct.to_bytes()

        # Create metadata (the immutable header is authenticated below)
        metadata = BundleMetadata(
            bundle_id=bundle_id,
            source=source,
            destination=destination,
            creation_time=creation_time,
            ttl=ttl,
            priority=priority,
            hop_count=0,
            max_hop_count=max_hop_count,
            is_encrypted=True,
            crypto_layers=["cpabe", "rsa_aes"],
            authenticated=True,
        )

        # Layer 2 (Outer): RSA-AES hybrid encryption, header as associated data
        hybrid_ct = hybrid_encrypt(cpabe_ct_bytes, dest_public_key, aad=metadata.header_bytes())

        bundle = SecureBundle(
            metadata=metadata,
            encrypted_payload=hybrid_ct.to_dict(),
            cpabe_policy=policy.policy_string,
        )
        bundle.metadata.payload_hash = payload_fingerprint(bundle.encrypted_payload)
        if source_private_key is not None:
            bundle.sign(source_private_key)
        return bundle

    def create_group_bundle(
        self,
        payload: bytes,
        source: str,
        group: str,
        policy: Policy,
        source_private_key: rsa.RSAPrivateKey,
        ttl: int = 3600,
        priority: BundlePriority = BundlePriority.NORMAL,
        max_hop_count: int = 32,
        bundle_id: str | None = None,
        creation_time: float | None = None,
    ) -> SecureBundle:
        """Create a bundle addressed to a *group*: everyone whose attributes satisfy ``policy``.

        There is no outer RSA-AES layer, because that layer needs to know the
        recipient. One CP-ABE ciphertext serves every present and future member of the
        group, and relays store and forward it without being able to read it.

        Consequences, on purpose visible here:

        * Confidentiality rests **entirely** on CP-ABE. With the ``simulated`` backend
          (a research stand-in, not cryptography) a group bundle is readable by anyone;
          only the real backend protects it.
        * Nothing but the source signature binds the header (destination, TTL, ...) to
          the ciphertext, so the signature is mandatory and cannot be skipped when
          decrypting.

        Args:
            payload: The plaintext data to protect.
            source: Source node identifier.
            group: Group name; the destination endpoint becomes ``group:<name>``.
            policy: CP-ABE access policy defining the group.
            source_private_key: The source's signing key (required).
            ttl: Time-to-live in seconds.
            priority: Bundle priority level.
            max_hop_count: Maximum hops before the bundle is dropped.
            bundle_id: Optional bundle ID. Auto-generated UUID if None.
            creation_time: Optional creation timestamp.

        Returns:
            A signed group SecureBundle.

        Raises:
            ValueError: If the payload is empty.
        """
        if not payload:
            raise ValueError("Payload must not be empty.")
        if bundle_id is None:
            bundle_id = str(uuid.uuid4())
        if creation_time is None:
            creation_time = current_timestamp()

        from .utils import bytes_to_base64

        cpabe_ct = self._cpabe_service.encrypt(payload, self._cpabe_public_params, policy)
        metadata = BundleMetadata(
            bundle_id=bundle_id,
            source=source,
            destination=f"group:{group}",
            creation_time=creation_time,
            ttl=ttl,
            priority=priority,
            hop_count=0,
            max_hop_count=max_hop_count,
            is_encrypted=True,
            crypto_layers=["cpabe"],
            authenticated=True,
            mode="group",
        )
        bundle = SecureBundle(
            metadata=metadata,
            encrypted_payload={"cpabe_ciphertext": bytes_to_base64(cpabe_ct.to_bytes())},
            cpabe_policy=policy.policy_string,
        )
        bundle.metadata.payload_hash = payload_fingerprint(bundle.encrypted_payload)
        bundle.sign(source_private_key)
        return bundle
