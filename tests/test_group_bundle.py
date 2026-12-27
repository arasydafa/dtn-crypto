"""Group bundles: CP-ABE only, addressed to everyone whose attributes satisfy a policy."""

from __future__ import annotations

import copy
import json

import pytest

from dtn_crypto.bundle import (
    BundleAuthenticationError,
    BundleBuilder,
    BundleMetadata,
    BundlePolicyError,
    SecureBundle,
)
from dtn_crypto.cpabe import CPABEService, Policy
from dtn_crypto.utils import generate_rsa_keypair


@pytest.fixture(scope="module")
def world():  # type: ignore[no-untyped-def]
    service = CPABEService()
    mk, pp = service.setup()
    src_priv, src_pub = generate_rsa_keypair()
    return {
        "service": service,
        "pp": pp,
        "medic": service.keygen(mk, pp, ["role:medic", "zone:a"]),
        "medic_b": service.keygen(mk, pp, ["role:medic", "zone:b"]),
        "clerk": service.keygen(mk, pp, ["role:clerk"]),
        "src_priv": src_priv,
        "src_pub": src_pub,
    }


def group(world, **kw):  # type: ignore[no-untyped-def]
    return BundleBuilder(world["service"], world["pp"]).create_group_bundle(
        b"ward alert",
        "node-0",
        "medics",
        Policy("role:medic"),
        world["src_priv"],
        **kw,
    )


def read(world, bundle, who, src_pub=None):  # type: ignore[no-untyped-def]
    return bundle.decrypt_payload(
        None, world[who], world["pp"], world["service"],
        source_public_key=world["src_pub"] if src_pub is None else src_pub,
    )  # fmt: skip


def test_every_member_reads_the_same_ciphertext_and_others_cannot(world) -> None:  # type: ignore[no-untyped-def]
    b = group(world)
    assert b.metadata.mode == "group" and b.metadata.destination == "group:medics"
    assert b.metadata.crypto_layers == ["cpabe"] and set(b.encrypted_payload) == {
        "cpabe_ciphertext"
    }
    assert read(world, b, "medic") == b"ward alert"
    assert read(world, b, "medic_b") == b"ward alert"
    with pytest.raises(BundlePolicyError):
        read(world, b, "clerk")


def test_the_signature_cannot_be_skipped_for_a_group_bundle(world) -> None:  # type: ignore[no-untyped-def]
    b = group(world)
    with pytest.raises(BundleAuthenticationError):
        b.decrypt_payload(
            None, world["medic"], world["pp"], world["service"], source_public_key=None
        )


def test_the_mode_flag_is_signed_so_it_cannot_be_switched(world) -> None:  # type: ignore[no-untyped-def]
    b = group(world)
    as_unicast = copy.deepcopy(b)
    as_unicast.metadata.mode = "unicast"
    assert not as_unicast.verify_signature(world["src_pub"])
    with pytest.raises(BundleAuthenticationError):
        read(world, as_unicast, "medic")


@pytest.mark.parametrize("field, value", [("ttl", 99999), ("destination", "group:clerks")])
def test_header_changes_are_caught(world, field, value) -> None:  # type: ignore[no-untyped-def]
    b = group(world)
    setattr(b.metadata, field, value)
    with pytest.raises(BundleAuthenticationError):
        read(world, b, "medic")


def test_a_modified_ciphertext_is_caught(world) -> None:  # type: ignore[no-untyped-def]
    b = group(world)
    ct = b.encrypted_payload["cpabe_ciphertext"]
    b.encrypted_payload["cpabe_ciphertext"] = ct[:-4] + (
        "AAAA" if not ct.endswith("AAAA") else "BBBB"
    )
    with pytest.raises(BundleAuthenticationError):
        read(world, b, "medic")


def test_a_wrong_source_key_is_rejected(world) -> None:  # type: ignore[no-untyped-def]
    _, other_pub = generate_rsa_keypair()
    with pytest.raises(BundleAuthenticationError):
        read(world, group(world), "medic", src_pub=other_pub)


def test_serialization_keeps_the_mode(world) -> None:  # type: ignore[no-untyped-def]
    b = group(world)
    back = SecureBundle.from_dict(json.loads(json.dumps(b.to_dict())))
    assert back.metadata.mode == "group" and read(world, back, "medic") == b"ward alert"


def test_unicast_headers_are_byte_identical_to_before() -> None:
    meta = BundleMetadata(bundle_id="b", source="s", destination="d", creation_time=1.5)
    assert meta.header_bytes() == (
        b'{"bundle_id":"b","creation_time":1.5,"destination":"d","max_hop_count":32,'
        b'"priority":1,"source":"s","ttl":3600}'
    )


def test_a_group_bundle_is_smaller_on_the_wire_than_a_unicast_one(world) -> None:  # type: ignore[no-untyped-def]
    _, dst_pub = generate_rsa_keypair()
    uni = BundleBuilder(world["service"], world["pp"]).create_secure_bundle(
        b"ward alert", "node-0", "node-1", dst_pub, Policy("role:medic"),
        source_private_key=world["src_priv"],
    )  # fmt: skip
    assert group(world).wire_size() < uni.wire_size()
