# tests/test_bundle_auth.py — Authenticated bundle headers and source signatures.
# Purpose: Verifies that relays cannot modify the immutable header or ciphertext, and that
#          the source cannot be spoofed, without the destination noticing.
# Dependencies: pytest, cryptography
# Usage: pytest tests/test_bundle_auth.py -v

"""Tests for header authentication and source signatures on SecureBundle."""

from __future__ import annotations

import copy
import dataclasses

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from dtn_crypto.bundle import (
    BundleAuthenticationError,
    BundleBuilder,
    BundlePolicyError,
    BundlePriority,
    SecureBundle,
)
from dtn_crypto.cpabe import CPABEService, Policy
from dtn_crypto.rsa_aes import hybrid_encrypt
from dtn_crypto.utils import generate_rsa_keypair


@pytest.fixture(scope="module")
def world():  # type: ignore[no-untyped-def]
    service = CPABEService()
    mk, pp = service.setup()
    src_priv, src_pub = generate_rsa_keypair()
    dst_priv, dst_pub = generate_rsa_keypair()
    evil_priv, _ = generate_rsa_keypair()
    key = service.keygen(mk, pp, ["role:receiver"])
    return {
        "service": service, "pp": pp, "key": key,
        "src_priv": src_priv, "src_pub": src_pub,
        "dst_priv": dst_priv, "dst_pub": dst_pub, "evil_priv": evil_priv,
    }  # fmt: skip


def make(world, **kwargs):  # type: ignore[no-untyped-def]
    builder = BundleBuilder(world["service"], world["pp"])
    return builder.create_secure_bundle(
        payload=b"authentic payload",
        source="node-1",
        destination="node-2",
        dest_public_key=world["dst_pub"],
        policy=Policy("role:receiver"),
        ttl=600,
        priority=BundlePriority.EXPEDITED,
        max_hop_count=9,
        source_private_key=kwargs.pop("signer", world["src_priv"]),
        **kwargs,
    )


def open_(world, bundle, verify=True):  # type: ignore[no-untyped-def]
    return bundle.decrypt_payload(
        world["dst_priv"], world["key"], world["pp"], world["service"],
        source_public_key=world["src_pub"] if verify else None,
    )  # fmt: skip


def test_signed_bundle_roundtrip(world) -> None:  # type: ignore[no-untyped-def]
    bundle = make(world)
    assert bundle.metadata.authenticated and bundle.signature
    assert bundle.verify_signature(world["src_pub"])
    assert open_(world, bundle) == b"authentic payload"


def test_hop_count_may_change_in_transit(world) -> None:  # type: ignore[no-untyped-def]
    bundle = make(world)
    for _ in range(3):
        bundle.metadata.increment_hop()
    assert open_(world, bundle) == b"authentic payload"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("destination", "node-9"),
        ("source", "node-7"),
        ("ttl", 999_999),
        ("creation_time", 1.0),
        ("bundle_id", "replaced"),
        ("priority", BundlePriority.CRITICAL),
        ("max_hop_count", 99),
    ],
)
def test_header_tampering_is_detected_even_without_signature_check(world, field, value) -> None:  # type: ignore[no-untyped-def]
    """The header is AEAD associated data, so relays cannot edit it."""
    bundle = make(world)
    setattr(bundle.metadata, field, value)
    with pytest.raises(BundleAuthenticationError):
        open_(world, bundle, verify=False)
    with pytest.raises(BundleAuthenticationError):  # and the signature check catches it too
        open_(world, bundle, verify=True)


def test_stored_aad_cannot_be_used_to_launder_a_modified_header(world) -> None:  # type: ignore[no-untyped-def]
    bundle = make(world)
    bundle.metadata.ttl = 999_999
    payload = dict(bundle.encrypted_payload)
    import base64

    payload["aad"] = base64.urlsafe_b64encode(bundle.metadata.header_bytes()).decode()
    bundle = dataclasses.replace(bundle, encrypted_payload=payload)
    with pytest.raises(BundleAuthenticationError):
        open_(world, bundle, verify=False)


def test_ciphertext_tampering_is_detected(world) -> None:  # type: ignore[no-untyped-def]
    import base64

    bundle = make(world)
    payload = dict(bundle.encrypted_payload)
    raw = bytearray(base64.urlsafe_b64decode(payload["ciphertext"]))
    raw[0] ^= 1
    payload["ciphertext"] = base64.urlsafe_b64encode(bytes(raw)).decode()
    tampered = dataclasses.replace(bundle, encrypted_payload=payload)
    with pytest.raises(BundleAuthenticationError):
        open_(world, tampered, verify=False)
    with pytest.raises(BundleAuthenticationError):
        open_(world, tampered, verify=True)


def test_spoofed_source_is_rejected(world) -> None:  # type: ignore[no-untyped-def]
    """Anyone can encrypt to the destination claiming to be node-1; only node-1 can sign."""
    forged = make(world, signer=world["evil_priv"])
    with pytest.raises(BundleAuthenticationError):
        open_(world, forged)
    # Without a source key to check against, an unsigned/forged bundle still decrypts:
    # the destination must verify, which is why the simulator always does.
    assert open_(world, forged, verify=False) == b"authentic payload"


def test_missing_signature_is_rejected_when_a_key_is_supplied(world) -> None:  # type: ignore[no-untyped-def]
    unsigned = BundleBuilder(world["service"], world["pp"]).create_secure_bundle(
        payload=b"x",
        source="node-1",
        destination="node-2",
        dest_public_key=world["dst_pub"],
        policy=Policy("role:receiver"),
    )
    assert unsigned.signature is None
    with pytest.raises(BundleAuthenticationError):
        unsigned.decrypt_payload(
            world["dst_priv"], world["key"], world["pp"], world["service"],
            source_public_key=world["src_pub"],
        )  # fmt: skip


def test_signature_cannot_be_moved_to_another_ciphertext(world) -> None:  # type: ignore[no-untyped-def]
    a, b = make(world, bundle_id="same-id"), make(world, bundle_id="same-id")
    swapped = dataclasses.replace(a, encrypted_payload=b.encrypted_payload)
    assert not swapped.verify_signature(world["src_pub"])


def test_policy_failure_is_distinguished_from_authentication_failure(world) -> None:  # type: ignore[no-untyped-def]
    bundle = BundleBuilder(world["service"], world["pp"]).create_secure_bundle(
        payload=b"x",
        source="node-1",
        destination="node-2",
        dest_public_key=world["dst_pub"],
        policy=Policy("role:admin"),
        source_private_key=world["src_priv"],
    )
    with pytest.raises(BundlePolicyError):
        open_(world, bundle)


def test_serialization_preserves_authentication(world) -> None:  # type: ignore[no-untyped-def]
    bundle = make(world)
    restored = SecureBundle.from_dict(copy.deepcopy(bundle.to_dict()))
    assert restored.metadata.authenticated and restored.signature == bundle.signature
    assert open_(world, restored) == b"authentic payload"


def test_bundles_without_header_binding_are_rejected(world) -> None:  # type: ignore[no-untyped-def]
    """A bundle whose ciphertext does not bind its header is not accepted, flag or no flag."""
    import json

    modern = make(world)
    ct = world["service"].encrypt(b"legacy", world["pp"], Policy("role:receiver"))
    hybrid = hybrid_encrypt(json.dumps(ct.to_dict()).encode(), world["dst_pub"])
    legacy_meta = dataclasses.replace(modern.metadata, authenticated=False)
    legacy = SecureBundle(metadata=legacy_meta, encrypted_payload=hybrid.to_dict())
    with pytest.raises(BundleAuthenticationError):
        open_(world, legacy, verify=False)


def test_flipping_the_authenticated_flag_does_not_downgrade(world) -> None:  # type: ignore[no-untyped-def]
    """Regression: with the flag off the AAD check was skipped, so a relay could edit the
    header (source, ttl, ...) of a bundle and the destination still accepted it."""
    bundle = make(world)
    forged = copy.deepcopy(bundle.to_dict())
    forged["metadata"]["authenticated"] = False
    forged["metadata"]["source"] = "mallory"
    forged["metadata"]["ttl"] = 999999
    with pytest.raises(BundleAuthenticationError):
        open_(world, SecureBundle.from_dict(forged), verify=False)


def test_a_stored_aad_is_never_trusted(world) -> None:  # type: ignore[no-untyped-def]
    """The AAD travelling inside the ciphertext dict must not replace the recomputed header."""
    bundle = make(world)
    forged = copy.deepcopy(bundle.to_dict())
    forged["metadata"]["source"] = "mallory"
    forged["encrypted_payload"]["aad"] = bundle.metadata.header_bytes().hex()
    with pytest.raises(BundleAuthenticationError):
        open_(world, SecureBundle.from_dict(forged), verify=False)


def test_omitting_the_source_key_is_an_error_not_a_silent_skip(world) -> None:  # type: ignore[no-untyped-def]
    """Verification is the default: skipping it must be spelled out as source_public_key=None."""
    bundle = make(world)
    with pytest.raises(TypeError, match="source_public_key"):
        bundle.decrypt_payload(world["dst_priv"], world["key"], world["pp"], world["service"])


def test_unauthenticated_metadata_roundtrips_as_false() -> None:
    from dtn_crypto.bundle import BundleMetadata

    meta = BundleMetadata.from_dict(
        {
            "bundle_id": "a", "source": "s", "destination": "d", "creation_time": 1.0,
            "ttl": 5, "priority": 1, "hop_count": 0, "max_hop_count": 3,
            "is_encrypted": True, "crypto_layers": [],
        }
    )  # fmt: skip
    assert meta.authenticated is False


def test_rsa_key_type_is_enforced() -> None:
    assert isinstance(generate_rsa_keypair()[0], rsa.RSAPrivateKey)


def test_wire_size_adds_up_the_raw_fields(world) -> None:  # type: ignore[no-untyped-def]
    """The size on a link is the raw bytes of what must be sent, not JSON/base64 text."""
    import base64

    from dtn_crypto.utils import base64_to_bytes

    bundle = make(world)
    ep = bundle.encrypted_payload
    parts = [
        len(bundle.metadata.header_bytes()),
        4,  # hop count
        *(len(base64_to_bytes(ep[k])) for k in ("encrypted_key", "nonce", "ciphertext")),
        len(base64.urlsafe_b64decode(bundle.signature.encode())),
    ]
    assert bundle.wire_size() == sum(parts) + 4 * 5  # a 4-byte length prefix per variable field


def test_wire_size_counts_the_signature_and_ignores_the_stored_aad(world) -> None:  # type: ignore[no-untyped-def]
    fixed = {"bundle_id": "b" * 36, "creation_time": 1000.0}  # the header must not vary in length
    signed = make(world, **fixed)
    unsigned = make(world, signer=None, **fixed)
    assert unsigned.signature is None
    assert signed.wire_size() - unsigned.wire_size() == 256 + 4, (
        "an RSA-2048 signature plus its prefix"
    )
    with_aad = copy.deepcopy(signed)
    with_aad.encrypted_payload["aad"] = "x" * 5000
    assert with_aad.wire_size() == signed.wire_size()
