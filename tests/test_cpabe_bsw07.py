# tests/test_cpabe_bsw07.py — Tests for the real BSW07 CP-ABE backend.
# Purpose: Verifies correctness AND the security properties the simulated stand-in lacks:
#          cryptographic policy enforcement, collusion resistance, input validation.
# Dependencies: pytest, py_ecc (skipped when the 'abe' extra is not installed)
# Usage: pytest tests/test_cpabe_bsw07.py -v

"""Tests for the pairing-based CP-ABE backend."""

from __future__ import annotations

import dataclasses
import hashlib
import hmac

import pytest

pytest.importorskip("py_ecc")

from cryptography.hazmat.primitives.asymmetric import rsa

from dtn_crypto.bundle import BundleBuilder, BundleDecryptionError
from dtn_crypto.cpabe import (
    CPABE_BACKENDS,
    CPABECiphertext,
    CPABEDecryptionError,
    CPABEPublicParams,
    CPABEService,
    CPABEUserKey,
    Policy,
    PolicyParseError,
    get_cpabe_service,
)
from dtn_crypto.cpabe_bsw07 import BSW07CPABEService, _Gate, _get_curve, _Leaf, parse_policy

BACKENDS = ["bsw07", "bsw07-bn254"]  # BLS12-381 (default, ~120-bit) and the legacy BN254 curve


@pytest.fixture(scope="module", params=BACKENDS)
def abe(request):  # type: ignore[no-untyped-def]
    """The whole security suite runs against both curves."""
    service = get_cpabe_service(request.param)
    mk, pp = service.setup(key_id="test-authority")
    keys = {
        "doctor_er": service.keygen(mk, pp, ["role:doctor", "dept:er"]),
        "nurse": service.keygen(mk, pp, ["role:nurse", "dept:er"]),
        "admin": service.keygen(mk, pp, ["role:admin"]),
        "top": service.keygen(mk, pp, ["clearance:top"]),
    }
    return service, mk, pp, keys


# --- correctness -----------------------------------------------------------


@pytest.mark.parametrize(
    ("policy", "key"),
    [
        ("role:doctor", "doctor_er"),
        ("role:doctor AND dept:er", "doctor_er"),
        ("role:nurse OR role:doctor", "doctor_er"),
        ("role:nurse OR role:doctor", "nurse"),
        ("(role:nurse OR role:doctor) AND dept:er", "nurse"),
        ("role:admin OR (role:doctor AND dept:er)", "doctor_er"),
        ("ROLE:Doctor and Dept:ER", "doctor_er"),  # case-insensitive, like the matcher
        ("role:doctor AND role:doctor", "doctor_er"),  # repeated attribute -> two leaves
    ],
)
def test_authorized_key_decrypts(abe, policy: str, key: str) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, keys = abe
    ct = service.encrypt(b"top secret bytes \x00\xff", pp, Policy(policy))
    assert service.decrypt(ct, keys[key], pp) == b"top secret bytes \x00\xff"


def test_large_payload(abe) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, keys = abe
    data = bytes(range(256)) * 400  # ~100 kB: hybrid, not limited by the group size
    ct = service.encrypt(data, pp, Policy("role:admin"))
    assert service.decrypt(ct, keys["admin"], pp) == data


def test_encryption_is_randomized(abe) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, _ = abe
    a = service.encrypt(b"same", pp, Policy("role:admin"))
    b = service.encrypt(b"same", pp, Policy("role:admin"))
    assert a.encrypted_key != b.encrypted_key and a.ciphertext != b.ciphertext


def test_serialization_roundtrip(abe) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, keys = abe
    ct = CPABECiphertext.from_dict(
        service.encrypt(b"wire", pp, Policy("role:doctor AND dept:er")).to_dict()
    )
    key = CPABEUserKey.from_dict(keys["doctor_er"].to_dict())
    pp2 = CPABEPublicParams.from_dict(pp.to_dict())
    assert service.decrypt(ct, key, pp2) == b"wire"


# --- policy enforcement is cryptographic -----------------------------------


@pytest.mark.parametrize(
    ("policy", "key"),
    [
        ("role:admin", "doctor_er"),
        ("role:doctor AND clearance:top", "doctor_er"),
        ("role:admin OR clearance:top", "doctor_er"),
        ("role:doctor AND dept:icu", "doctor_er"),
    ],
)
def test_unauthorized_key_is_rejected(abe, policy: str, key: str) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, keys = abe
    ct = service.encrypt(b"nope", pp, Policy(policy))
    with pytest.raises(CPABEDecryptionError):
        service.decrypt(ct, keys[key], pp)


def test_editing_the_attribute_list_does_not_grant_access(abe) -> None:  # type: ignore[no-untyped-def]
    """The stand-in only checks key.attributes; here the key material must back every claim."""
    service, _, pp, keys = abe
    ct = service.encrypt(b"admin only", pp, Policy("role:admin"))
    forged = dataclasses.replace(keys["nurse"], attributes=["dept:er", "role:admin", "role:nurse"])
    with pytest.raises(CPABEDecryptionError):
        service.decrypt(ct, forged, pp)
    # Swapping an attribute *name* while keeping the component count is caught too.
    renamed = dataclasses.replace(keys["nurse"], attributes=["dept:er", "role:admin"])
    with pytest.raises(CPABEDecryptionError):
        service.decrypt(ct, renamed, pp)


def test_public_parameters_alone_cannot_decrypt(abe) -> None:  # type: ignore[no-untyped-def]
    """Re-using the stand-in's attack (derive the key from public parameters) fails."""
    service, _, pp, _ = abe
    ct = service.encrypt(b"secret", pp, Policy("role:admin AND clearance:top"))
    policy_key = hmac.new(
        pp.public_seed,
        b"cpabe-policy:" + ct.policy.policy_string.lower().encode(),
        hashlib.sha256,
    ).digest()
    assert len(ct.encrypted_key) != len(policy_key)  # nothing to XOR away
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    with pytest.raises(InvalidTag):
        AESGCM(policy_key).decrypt(ct.nonce, ct.ciphertext, None)


def test_collusion_resistance(abe) -> None:  # type: ignore[no-untyped-def]
    """Alice (admin) and Bob (top) must not be able to pool keys to open admin AND top."""
    service, _, pp, keys = abe
    alice, bob = keys["admin"], keys["top"]
    ct = service.encrypt(b"needs both", pp, Policy("role:admin AND clearance:top"))
    for key in (alice, bob):
        with pytest.raises(CPABEDecryptionError):
            service.decrypt(ct, key, pp)

    c = service._c  # curve parameters: element lengths differ between curves
    first = 1 + c.g2_len  # curve id byte, then D

    def pair(key: CPABEUserKey) -> bytes:
        return key.key_material[first : first + c.g1_len + c.g2_len]

    d_part = alice.key_material[:first]
    pooled = dataclasses.replace(
        alice,
        attributes=["clearance:top", "role:admin"],  # sorted order
        key_material=d_part + pair(bob) + pair(alice),
    )
    with pytest.raises(CPABEDecryptionError):
        service.decrypt(ct, pooled, pp)


def test_other_authority_cannot_decrypt(abe) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, _ = abe
    mk2, pp2 = service.setup(key_id="test-authority")  # same id, different secrets
    foreign = service.keygen(mk2, pp2, ["role:admin"])
    ct = service.encrypt(b"x", pp, Policy("role:admin"))
    with pytest.raises(CPABEDecryptionError):
        service.decrypt(ct, foreign, pp)
    other_id = service.keygen(*service.setup(key_id="another"), ["role:admin"])
    with pytest.raises(CPABEDecryptionError, match="Key ID mismatch"):
        service.decrypt(ct, other_id, pp)


# --- integrity / validation ------------------------------------------------


def test_tampered_payload_is_rejected(abe) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, keys = abe
    ct = service.encrypt(b"integrity", pp, Policy("role:admin"))
    bad = dataclasses.replace(ct, ciphertext=ct.ciphertext[:-1] + bytes([ct.ciphertext[-1] ^ 1]))
    with pytest.raises(CPABEDecryptionError):
        service.decrypt(bad, keys["admin"], pp)


def test_policy_is_bound_to_the_ciphertext(abe) -> None:  # type: ignore[no-untyped-def]
    """Swapping in an easier policy string must not let a weaker key through."""
    service, _, pp, keys = abe
    ct = service.encrypt(b"x", pp, Policy("role:admin AND clearance:top"))
    swapped = dataclasses.replace(ct, policy=Policy("role:admin"))
    with pytest.raises(CPABEDecryptionError):
        service.decrypt(swapped, keys["admin"], pp)


def test_tampered_components_are_rejected(abe) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, keys = abe
    ct = service.encrypt(b"x", pp, Policy("role:admin"))
    data = bytearray(ct.encrypted_key)
    data[5] ^= 0xFF  # corrupt C: now (almost certainly) off the curve
    with pytest.raises(CPABEDecryptionError):
        service.decrypt(dataclasses.replace(ct, encrypted_key=bytes(data)), keys["admin"], pp)
    with pytest.raises(CPABEDecryptionError):
        service.decrypt(
            dataclasses.replace(ct, encrypted_key=ct.encrypted_key[:-1]), keys["admin"], pp
        )


def test_off_curve_points_are_rejected(abe) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, keys = abe
    ct = service.encrypt(b"x", pp, Policy("role:admin"))
    tag = bytes([service._c.id])  # keep the curve id so the *point validation* is what rejects it
    zeros = dataclasses.replace(ct, encrypted_key=tag + b"\x00" * (len(ct.encrypted_key) - 1))
    with pytest.raises(CPABEDecryptionError, match="Malformed"):
        service.decrypt(zeros, keys["admin"], pp)
    bad_key = dataclasses.replace(
        keys["admin"], key_material=tag + b"\x01" * (len(keys["admin"].key_material) - 1)
    )
    with pytest.raises(CPABEDecryptionError):
        service.decrypt(ct, bad_key, pp)


@pytest.mark.parametrize(
    "policy",
    [
        "role:a AND",
        "(role:a",
        "role:a)",
        "",
        "   ",
        "role a",
        "role:a AND OR role:b",
        "AND role:a",
        "()",
    ],
)
def test_malformed_policies_are_rejected_at_encryption(abe, policy: str) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, _ = abe
    with pytest.raises((PolicyParseError, ValueError)):
        service.encrypt(b"x", pp, Policy(policy))


def test_input_validation(abe) -> None:  # type: ignore[no-untyped-def]
    service, mk, pp, _ = abe
    with pytest.raises(ValueError):
        service.encrypt(b"", pp, Policy("role:a"))
    with pytest.raises(ValueError):
        service.keygen(mk, pp, [])
    with pytest.raises(ValueError):
        service.keygen(mk, pp, ["not-an-attribute"])


def test_policy_parser_precedence() -> None:
    tree = parse_policy("a:1 OR b:2 AND c:3")
    assert isinstance(tree, _Gate) and tree.threshold == 1  # OR at the root
    assert isinstance(tree.children[0], _Leaf)
    and_gate = tree.children[1]
    assert isinstance(and_gate, _Gate) and and_gate.threshold == 2
    assert [c.index for c in and_gate.children] == [1, 2]  # type: ignore[union-attr]


@pytest.mark.parametrize("curve", ["bls12-381", "bn254"])
def test_hash_to_g1_is_deterministic_distinct_and_in_the_subgroup(curve: str) -> None:
    c = _get_curve(curve)
    m = c.m
    h = c.hash_to_g1("role:admin")
    assert m.is_on_curve(h, m.b)
    assert m.is_inf(m.multiply(h, c.r)), (
        "cofactor must be cleared: the point has to lie in the r-torsion"
    )
    assert m.normalize(h) == m.normalize(c.hash_to_g1("role:admin"))
    assert m.normalize(h) != m.normalize(c.hash_to_g1("role:user"))


def test_bls_g1_points_outside_the_subgroup_are_rejected() -> None:
    """BLS12-381's G1 has a large cofactor: on-curve is not enough, subgroup membership is checked."""
    c = _get_curve("bls12-381")
    m = c.m
    x = 1
    while True:  # first on-curve point found by try-and-increment, WITHOUT clearing the cofactor
        rhs = (pow(x, 3, c.p) + 4) % c.p
        y = pow(rhs, (c.p + 1) // 4, c.p)
        if y * y % c.p == rhs:
            point = (m.FQ(x), m.FQ(y), m.FQ.one())
            if not m.is_inf(m.multiply(point, c.r)):
                break
        x += 1
    blob = x.to_bytes(c.fq_len, "big") + y.to_bytes(c.fq_len, "big")
    with pytest.raises(ValueError, match="subgroup"):
        c.g1_from_bytes(blob)


def test_curves_are_not_interchangeable() -> None:
    a, b = get_cpabe_service("bsw07"), get_cpabe_service("bsw07-bn254")
    mk, pp = a.setup(key_id="same-id")
    key = a.keygen(mk, pp, ["role:x"])
    ct = a.encrypt(b"x", pp, Policy("role:x"))
    with pytest.raises(ValueError, match="wrong curve"):
        b.keygen(mk, pp, ["role:x"])
    with pytest.raises(ValueError, match="wrong curve"):
        b.encrypt(b"x", pp, Policy("role:x"))
    with pytest.raises(CPABEDecryptionError, match="wrong curve"):
        b.decrypt(ct, key, pp)


def test_default_backend_uses_the_stronger_curve() -> None:
    assert get_cpabe_service("bsw07").curve == "bls12-381"
    assert get_cpabe_service("bsw07-bn254").curve == "bn254"
    assert BSW07CPABEService().curve == "bls12-381"
    with pytest.raises(ValueError):
        BSW07CPABEService("secp256k1")


# --- integration -----------------------------------------------------------


def test_factory() -> None:
    assert isinstance(get_cpabe_service("simulated"), CPABEService)
    assert isinstance(get_cpabe_service("bsw07"), BSW07CPABEService)
    assert isinstance(get_cpabe_service("bsw07-bn254"), BSW07CPABEService)
    assert set(CPABE_BACKENDS) == {"simulated", "bsw07", "bsw07-bn254"}
    with pytest.raises(ValueError):
        get_cpabe_service("nope")


def test_bundle_builder_with_real_abe(abe) -> None:  # type: ignore[no-untyped-def]
    service, _, pp, keys = abe
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    builder = BundleBuilder(service, pp)
    bundle = builder.create_secure_bundle(
        payload=b"layered",
        source="a",
        destination="b",
        dest_public_key=private.public_key(),
        policy=Policy("role:doctor AND dept:er"),
    )
    assert (
        bundle.decrypt_payload(private, keys["doctor_er"], pp, service, source_public_key=None)
        == b"layered"
    )
    with pytest.raises(BundleDecryptionError):
        bundle.decrypt_payload(private, keys["nurse"], pp, service, source_public_key=None)


def test_simulated_backend_is_not_secure() -> None:
    """Characterization test: documents why the stand-in must never protect real data."""
    service = CPABEService()
    _, pp = service.setup()
    ct = service.encrypt(b"secret", pp, Policy("role:admin AND clearance:top"))
    policy_key = hmac.new(
        pp.public_seed,
        b"cpabe-policy:" + ct.policy.policy_string.lower().encode(),
        hashlib.sha256,
    ).digest()
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    sym = bytes(a ^ b for a, b in zip(ct.encrypted_key, policy_key, strict=True))
    assert AESGCM(sym).decrypt(ct.nonce, ct.ciphertext, None) == b"secret"


def test_simulation_with_real_abe_records_real_costs(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import contextlib
    import io

    from simulator.engine import SimulationEngine, create_router

    def run(backend: str):  # type: ignore[no-untyped-def]
        with contextlib.redirect_stdout(io.StringIO()):
            engine = SimulationEngine(
                router=create_router("epidemic"),
                num_nodes=4,
                duration=600,
                scenario="disaster",
                seed=4,
                message_rate=1.0,
                output_path=str(tmp_path / backend),
                verbose=False,
                cpabe_backend=backend,
            )
            return engine.run()

    simulated, real = run("simulated"), run("bsw07")
    assert real.delivered_bundles > 0
    assert real.total_bundles == simulated.total_bundles  # same workload and contacts
    # Real pairings are orders of magnitude slower than the HMAC stand-in.
    assert real.avg_decrypt_overhead_ms > 20 * simulated.avg_decrypt_overhead_ms
