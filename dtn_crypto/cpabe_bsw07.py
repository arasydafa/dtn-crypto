# cpabe_bsw07.py — Real pairing-based CP-ABE (Bethencourt-Sahai-Waters 2007).
# Purpose: An optional drop-in backend for CPABEService whose access policies are
#          enforced cryptographically: a ciphertext can only be opened with a key
#          whose attributes satisfy the policy, and colluding users cannot combine keys.
# Dependencies: cryptography, py_ecc (install with: pip install "dtn-crypto[abe]")
# Usage:
#   from dtn_crypto.cpabe import get_cpabe_service
#   service = get_cpabe_service("bsw07")          # BLS12-381 (~120-bit); "bsw07-bn254" is the legacy curve
#   mk, pp = service.setup()
#   key = service.keygen(mk, pp, ["role:doctor", "dept:er"])
#   ct = service.encrypt(b"data", pp, Policy("role:doctor AND dept:er"))
#   pt = service.decrypt(ct, key, pp)

"""Bethencourt-Sahai-Waters ciphertext-policy ABE on a pairing-friendly curve.

This is a *real* CP-ABE construction (BSW07, "Ciphertext-Policy Attribute-Based
Encryption", IEEE S&P 2007), adapted to an asymmetric (type-3) pairing
``e: G1 x G2 -> GT``. Policies are monotone AND/OR trees, enforced with
Shamir secret sharing in the exponent; per-user randomness makes keys
collusion-resistant. A random session key is derived (HKDF) from a GT element
and used with AES-256-GCM, so the payload can be arbitrarily large.

Two curves are available, selected by name:

* ``bls12-381`` (default): about 120-bit security.
* ``bn254`` (``alt_bn128``): the legacy curve. Advances in number-field-sieve attacks
  lowered its security to roughly 100 bits; kept for comparison and compatibility.

Limitations — read before relying on it:

* BSW07 is only secure against *chosen-plaintext* attacks in the generic-group
  model; a CCA-secure scheme would need a transform (the AES-GCM layer
  authenticates the payload, but not the ABE components).
* ``py_ecc`` is a pure-Python reference implementation: it is **not
  constant-time** and is slow (a fraction of a second per decryption). Use this
  backend for research and small simulations, not for protecting production
  data against side-channel adversaries.
* Hashing attributes to G1 uses try-and-increment with cofactor clearing, not
  the constant-time RFC 9380 map.
* There is no attribute revocation and a single trusted key authority.

The serialized containers reuse :class:`CPABEMasterKey`, :class:`CPABEPublicParams`,
:class:`CPABEUserKey` and :class:`CPABECiphertext`, storing group elements in
their byte fields. Every serialized blob starts with a one-byte curve id so a
key or ciphertext from the other curve is rejected with a clear error.
"""

from __future__ import annotations

import importlib
import os
import re
import secrets
from dataclasses import dataclass
from functools import cache, lru_cache
from hashlib import sha256
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

try:
    import py_ecc  # noqa: F401
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError(
        "The BSW07 CP-ABE backend needs py_ecc. Install it with: pip install 'dtn-crypto[abe]'"
    ) from exc

from .cpabe import (
    CPABECiphertext,
    CPABEDecryptionError,
    CPABEMasterKey,
    CPABEPublicParams,
    CPABEUserKey,
    Policy,
    PolicyParseError,
)

_SCALAR_LEN = 32
_HKDF_INFO = b"dtn-crypto bsw07 session key v2"
_H2C_DOMAIN = b"dtn-crypto-bsw07-H1:"
_ATTR_RE = re.compile(r"^\w+:\w+$")

DEFAULT_CURVE = "bls12-381"
CURVE_NAMES = ("bls12-381", "bn254")

# ---------------------------------------------------------------------------
# Curve abstraction: group element (de)serialization with validation of untrusted input
# ---------------------------------------------------------------------------


class _Curve:
    """The py_ecc functions and encodings of one pairing curve."""

    def __init__(self, name: str, module: str, curve_id: int, g1_cofactor: int) -> None:
        self.name = name
        self.id = curve_id
        m: Any = importlib.import_module(module)
        self.m = m
        self.p: int = m.field_modulus
        self.r: int = m.curve_order  # prime order of G1, G2 and GT (the "Zp" of the scheme)
        self.h1 = g1_cofactor
        self.fq_len = (self.p.bit_length() + 7) // 8
        self.g1_len = 2 * self.fq_len
        self.g2_len = 4 * self.fq_len
        self.gt_len = 12 * self.fq_len
        self.g1_gen, self.g2_gen = m.G1, m.G2
        # Elements are cached per attribute: hashing needs a square root and a cofactor multiplication.
        self.hash_to_g1 = lru_cache(maxsize=1024)(self._hash_to_g1)

    # -- encoding ---------------------------------------------------------

    def _fq(self, value: int) -> bytes:
        return int(value).to_bytes(self.fq_len, "big")

    @staticmethod
    def _coeff(c: object) -> int:
        return int(getattr(c, "n", c))  # type: ignore[call-overload]

    def g1_to_bytes(self, point: tuple) -> bytes:  # type: ignore[type-arg]
        x, y = self.m.normalize(point)
        return self._fq(x.n) + self._fq(y.n)

    def g1_from_bytes(self, data: bytes) -> tuple:  # type: ignore[type-arg]
        if len(data) != self.g1_len:
            raise ValueError("bad G1 element length")
        x = int.from_bytes(data[: self.fq_len], "big")
        y = int.from_bytes(data[self.fq_len :], "big")
        if x >= self.p or y >= self.p:
            raise ValueError("G1 coordinate out of range")
        point = (self.m.FQ(x), self.m.FQ(y), self.m.FQ.one())
        if not self.m.is_on_curve(point, self.m.b):
            raise ValueError("G1 point not on curve")
        if self.h1 != 1 and not self.m.is_inf(self.m.multiply(point, self.r)):
            raise ValueError("G1 point not in the prime-order subgroup")
        return point

    def g2_to_bytes(self, point: tuple) -> bytes:  # type: ignore[type-arg]
        x, y = self.m.normalize(point)
        return b"".join(self._fq(self._coeff(c)) for c in (*x.coeffs, *y.coeffs))

    def g2_from_bytes(self, data: bytes) -> tuple:  # type: ignore[type-arg]
        if len(data) != self.g2_len:
            raise ValueError("bad G2 element length")
        n = self.fq_len
        ints = [int.from_bytes(data[i : i + n], "big") for i in range(0, self.g2_len, n)]
        if any(v >= self.p for v in ints):
            raise ValueError("G2 coordinate out of range")
        point = (self.m.FQ2(ints[:2]), self.m.FQ2(ints[2:]), self.m.FQ2.one())
        if not self.m.is_on_curve(point, self.m.b2):
            raise ValueError("G2 point not on curve")
        if not self.m.is_inf(self.m.multiply(point, self.r)):  # G2 has a cofactor on both curves
            raise ValueError("G2 point not in the prime-order subgroup")
        return point

    def gt_to_bytes(self, element: object) -> bytes:
        return b"".join(self._fq(self._coeff(c)) for c in element.coeffs)  # type: ignore[attr-defined]

    def gt_from_bytes(self, data: bytes) -> Any:
        if len(data) != self.gt_len:
            raise ValueError("bad GT element length")
        n = self.fq_len
        return self.m.FQ12(
            [int.from_bytes(data[i : i + n], "big") for i in range(0, self.gt_len, n)]
        )

    # -- hashing / randomness / KDF ------------------------------------------

    def _hash_to_g1(self, attribute: str) -> tuple:  # type: ignore[type-arg]
        """Hash an attribute to G1: try-and-increment, then clear the cofactor."""
        counter = 0
        while True:
            seed = (
                _H2C_DOMAIN
                + self.name.encode()
                + attribute.encode("utf-8")
                + counter.to_bytes(4, "big")
            )
            # 512 bits of hash output reduced mod p keep the bias negligible for p up to 381 bits.
            x = (
                int.from_bytes(
                    sha256(seed + b"\x00").digest() + sha256(seed + b"\x01").digest(), "big"
                )
                % self.p
            )
            rhs = (pow(x, 3, self.p) + int(self.m.b.n)) % self.p
            y = pow(rhs, (self.p + 1) // 4, self.p)  # p = 3 (mod 4) on both curves
            if y * y % self.p == rhs:
                if y & 1:  # canonical sign so the map is deterministic
                    y = self.p - y
                point = (self.m.FQ(x), self.m.FQ(y), self.m.FQ.one())
                if self.h1 != 1:
                    point = self.m.multiply(point, self.h1)
                    if self.m.is_inf(point):
                        counter += 1
                        continue
                return point
            counter += 1

    def rand_scalar(self) -> int:
        return 1 + secrets.randbelow(self.r - 1)

    def derive_key(self, gt_element: object) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_HKDF_INFO).derive(
            self.gt_to_bytes(gt_element)
        )


@cache
def _get_curve(name: str) -> _Curve:
    if name == "bls12-381":
        return _Curve(
            "bls12-381", "py_ecc.optimized_bls12_381", 2, 0x396C8C005555E1568C00AAAB0000AAAB
        )
    if name == "bn254":
        return _Curve("bn254", "py_ecc.optimized_bn128", 1, 1)
    raise ValueError(f"Unknown curve '{name}'. Available: {', '.join(CURVE_NAMES)}")


# ---------------------------------------------------------------------------
# Access trees
# ---------------------------------------------------------------------------


@dataclass
class _Leaf:
    attribute: str
    index: int  # position among the tree's leaves (depth-first, left to right)


@dataclass
class _Gate:
    threshold: int  # 1 for OR, len(children) for AND
    children: list[_Leaf | _Gate]


def _tokenize(expression: str) -> list[str]:
    return re.findall(r"\(|\)|[^\s()]+", expression)


def parse_policy(policy_string: str) -> _Leaf | _Gate:
    """Parse an AND/OR/parentheses policy into an access tree.

    AND binds tighter than OR, as in :class:`PolicyAttributeMatcher`.

    Args:
        policy_string: Policy such as ``"(role:a OR role:b) AND clearance:c"``.

    Returns:
        The root of the access tree.

    Raises:
        PolicyParseError: If the policy is malformed.
    """
    tokens = _tokenize(policy_string.strip().lower())
    pos = 0
    leaf_count = 0

    def peek() -> str | None:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> str:
        nonlocal pos
        if pos >= len(tokens):
            raise PolicyParseError("Unexpected end of policy expression.")
        pos += 1
        return tokens[pos - 1]

    def parse_or() -> _Leaf | _Gate:
        terms = [parse_and()]
        while peek() == "or":
            take()
            terms.append(parse_and())
        return terms[0] if len(terms) == 1 else _Gate(1, terms)

    def parse_and() -> _Leaf | _Gate:
        factors = [parse_factor()]
        while peek() == "and":
            take()
            factors.append(parse_factor())
        return factors[0] if len(factors) == 1 else _Gate(len(factors), factors)

    def parse_factor() -> _Leaf | _Gate:
        nonlocal leaf_count
        token = take()
        if token == "(":
            node = parse_or()
            if take() != ")":
                raise PolicyParseError("Unmatched parenthesis in policy expression.")
            return node
        if token in (")", "and", "or"):
            raise PolicyParseError(f"Unexpected '{token}' in policy expression.")
        if not _ATTR_RE.match(token):
            raise PolicyParseError(f"Invalid attribute format: '{token}'. Expected 'key:value'.")
        leaf = _Leaf(token, leaf_count)
        leaf_count += 1
        return leaf

    if not tokens:
        raise PolicyParseError("Policy string must not be empty.")
    root = parse_or()
    if pos != len(tokens):
        raise PolicyParseError(f"Unexpected '{tokens[pos]}' in policy expression.")
    return root


def _leaves(node: _Leaf | _Gate) -> list[_Leaf]:
    if isinstance(node, _Leaf):
        return [node]
    return [leaf for child in node.children for leaf in _leaves(child)]


def _satisfied(node: _Leaf | _Gate, attributes: set[str]) -> bool:
    if isinstance(node, _Leaf):
        return node.attribute in attributes
    return sum(_satisfied(c, attributes) for c in node.children) >= node.threshold


def _share_secret(node: _Leaf | _Gate, secret: int, shares: dict[int, int], r: int) -> None:
    """Shamir-share ``secret`` down the tree; leaf shares land in ``shares``."""
    if isinstance(node, _Leaf):
        shares[node.index] = secret
        return
    coefficients = [secret] + [secrets.randbelow(r) for _ in range(node.threshold - 1)]
    for i, child in enumerate(node.children, start=1):
        value = 0
        for power, coeff in enumerate(coefficients):
            value = (value + coeff * pow(i, power, r)) % r
        _share_secret(child, value, shares, r)


def _lagrange_at_zero(i: int, indices: list[int], r: int) -> int:
    numerator, denominator = 1, 1
    for j in indices:
        if j != i:
            numerator = numerator * (-j) % r
            denominator = denominator * (i - j) % r
    return numerator * pow(denominator, -1, r) % r


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------


class BSW07CPABEService:
    """Pairing-based CP-ABE with the same interface as :class:`CPABEService`.

    Args:
        curve: ``"bls12-381"`` (default, ~120-bit) or ``"bn254"`` (legacy, ~100-bit).

    Example:
        >>> service = BSW07CPABEService()
        >>> mk, pp = service.setup()
        >>> key = service.keygen(mk, pp, ["role:doctor", "dept:er"])
        >>> ct = service.encrypt(b"secret", pp, Policy("role:doctor AND dept:er"))
        >>> service.decrypt(ct, key, pp)
        b'secret'
    """

    def __init__(self, curve: str = DEFAULT_CURVE) -> None:
        self._c = _get_curve(curve)
        self.curve = curve

    # -- setup ---------------------------------------------------------------

    def setup(self, key_id: str | None = None) -> tuple[CPABEMasterKey, CPABEPublicParams]:
        """Generate the master key and public parameters.

        Args:
            key_id: Optional identifier for this key set. Auto-generated if None.

        Returns:
            ``(master_key, public_params)``. The master key holds ``beta`` and
            ``g2^alpha``; the public parameters hold ``g1^beta`` and
            ``e(g1, g2)^alpha``. Both start with the curve id byte.
        """
        c, m = self._c, self._c.m
        if key_id is None:
            key_id = os.urandom(8).hex()
        alpha, beta = c.rand_scalar(), c.rand_scalar()
        g2_alpha = m.multiply(c.g2_gen, alpha)
        h1 = m.multiply(c.g1_gen, beta)
        egg_alpha = (
            m.final_exponentiate(m.pairing(c.g2_gen, c.g1_gen, final_exponentiate=False)) ** alpha
        )
        tag = bytes([c.id])
        master = CPABEMasterKey(
            master_secret=tag + beta.to_bytes(_SCALAR_LEN, "big") + c.g2_to_bytes(g2_alpha),
            key_id=key_id,
        )
        public = CPABEPublicParams(
            public_seed=tag + c.g1_to_bytes(h1) + c.gt_to_bytes(egg_alpha), key_id=key_id
        )
        return master, public

    def _check_curve(self, blob: bytes, what: str) -> None:
        if not blob or blob[0] != self._c.id:
            raise ValueError(f"{what}: wrong curve (this service uses {self.curve})")

    # -- keygen ---------------------------------------------------------------

    def keygen(
        self,
        master_key: CPABEMasterKey,
        public_params: CPABEPublicParams,
        attributes: list[str],
        user_id: str | None = None,
    ) -> CPABEUserKey:
        """Issue a decryption key for an attribute set.

        Args:
            master_key: The authority's master key.
            public_params: The public parameters.
            attributes: The user's attributes (``"key:value"``).
            user_id: Optional user identifier.

        Returns:
            A key whose ``key_material`` is ``curve id || D || (D_j || D'_j) for each
            attribute`` in the order of the (sorted) ``attributes`` list.

        Raises:
            ValueError: If the attribute list is empty, an attribute is malformed, or the
                keys belong to a different curve or system.
        """
        c, m = self._c, self._c.m
        if not attributes:
            raise ValueError("Attributes list must not be empty.")
        normalized = sorted({a.strip().lower() for a in attributes})
        for attribute in normalized:
            if not _ATTR_RE.match(attribute):
                raise ValueError(f"Invalid attribute format: '{attribute}'. Expected 'key:value'.")
        if master_key.key_id != public_params.key_id:
            raise ValueError("Master key and public parameters belong to different systems.")
        self._check_curve(master_key.master_secret, "The master key")
        if user_id is None:
            user_id = os.urandom(8).hex()

        secret = master_key.master_secret[1:]
        beta = int.from_bytes(secret[:_SCALAR_LEN], "big")
        g2_alpha = c.g2_from_bytes(secret[_SCALAR_LEN:])
        r = c.rand_scalar()
        # D = g2^((alpha + r) / beta)
        d = m.multiply(m.add(g2_alpha, m.multiply(c.g2_gen, r)), pow(beta, -1, c.r))
        g1_r = m.multiply(c.g1_gen, r)

        parts = [bytes([c.id]), c.g2_to_bytes(d)]
        for attribute in normalized:
            r_j = c.rand_scalar()
            d_j = m.add(g1_r, m.multiply(c.hash_to_g1(attribute), r_j))  # g1^r * H(j)^r_j
            d_j_prime = m.multiply(c.g2_gen, r_j)  # g2^r_j
            parts += [c.g1_to_bytes(d_j), c.g2_to_bytes(d_j_prime)]
        return CPABEUserKey(
            user_id=user_id,
            attributes=normalized,
            key_material=b"".join(parts),
            key_id=master_key.key_id,
        )

    # -- encrypt --------------------------------------------------------------

    def encrypt(
        self,
        plaintext: bytes,
        public_params: CPABEPublicParams,
        policy: Policy,
    ) -> CPABECiphertext:
        """Encrypt under an access policy.

        Args:
            plaintext: Data to encrypt (non-empty).
            public_params: The public parameters.
            policy: The access policy.

        Returns:
            A ciphertext only keys satisfying ``policy`` can open.

        Raises:
            ValueError: If plaintext is empty or the parameters belong to another curve.
            PolicyParseError: If the policy is malformed (checked at encryption time).
        """
        c, m = self._c, self._c.m
        if not plaintext:
            raise ValueError("Plaintext must not be empty.")
        tree = parse_policy(policy.policy_string)
        self._check_curve(public_params.public_seed, "The public parameters")
        seed = public_params.public_seed[1:]
        h1 = c.g1_from_bytes(seed[: c.g1_len])
        egg_alpha = c.gt_from_bytes(seed[c.g1_len :])

        s = c.rand_scalar()
        shares: dict[int, int] = {}
        _share_secret(tree, s, shares, c.r)

        parts = [bytes([c.id]), c.g1_to_bytes(m.multiply(h1, s))]  # C = h^s
        for leaf in _leaves(tree):
            q = shares[leaf.index]
            parts += [
                c.g2_to_bytes(m.multiply(c.g2_gen, q)),  # C_y  = g2^q_y(0)
                c.g1_to_bytes(m.multiply(c.hash_to_g1(leaf.attribute), q)),  # C'_y = H(att)^q_y(0)
            ]

        session_key = c.derive_key(egg_alpha**s)
        nonce = os.urandom(12)
        aad = self._aad(public_params.key_id, policy)
        ciphertext = AESGCM(session_key).encrypt(nonce, plaintext, aad)
        return CPABECiphertext(
            policy=policy,
            encrypted_key=b"".join(parts),
            nonce=nonce,
            ciphertext=ciphertext,
            key_id=public_params.key_id,
        )

    # -- decrypt --------------------------------------------------------------

    def decrypt(
        self,
        cpabe_ct: CPABECiphertext,
        user_key: CPABEUserKey,
        public_params: CPABEPublicParams,
    ) -> bytes:
        """Decrypt with an attribute key.

        Args:
            cpabe_ct: The ciphertext.
            user_key: The user's key.
            public_params: The public parameters.

        Returns:
            The plaintext.

        Raises:
            CPABEDecryptionError: If the key does not satisfy the policy, the
                key or ciphertext is malformed or from another curve, or the data
                was tampered with.
        """
        c, m = self._c, self._c.m
        if user_key.key_id != cpabe_ct.key_id:
            raise CPABEDecryptionError(
                f"Key ID mismatch: user key '{user_key.key_id}' vs ciphertext '{cpabe_ct.key_id}'."
            )
        try:
            tree = parse_policy(cpabe_ct.policy.policy_string)
        except PolicyParseError as exc:
            raise CPABEDecryptionError(f"Malformed policy: {exc}") from exc
        if not _satisfied(tree, set(user_key.attributes)):
            raise CPABEDecryptionError(
                f"Policy not satisfied. Policy: '{cpabe_ct.policy}', "
                f"User attributes: {user_key.attributes}"
            )

        leaves = _leaves(tree)
        try:
            d, components = self._parse_key(user_key)
            ct_c, leaf_parts = self._parse_ciphertext(cpabe_ct, len(leaves))
        except ValueError as exc:
            raise CPABEDecryptionError(f"Malformed key or ciphertext: {exc}") from exc

        def leaf_value(leaf: _Leaf) -> Any:
            d_j, d_j_prime = components[leaf.attribute]
            c_y, c_y_prime = leaf_parts[leaf.index]
            # e(D_j, C_y) / e(C'_y, D'_j) = e(g1, g2)^(r * q_y(0)); the two Miller
            # loops share one final exponentiation.
            miller = m.pairing(c_y, d_j, final_exponentiate=False) * m.pairing(
                d_j_prime, m.neg(c_y_prime), final_exponentiate=False
            )
            return m.final_exponentiate(miller)

        def combine(node: _Leaf | _Gate) -> Any:
            if isinstance(node, _Leaf):
                return leaf_value(node) if node.attribute in components else None
            results: list[tuple[int, Any]] = []
            for i, child in enumerate(node.children, start=1):
                if len(results) == node.threshold:
                    break
                value = combine(child)
                if value is not None:
                    results.append((i, value))
            if len(results) < node.threshold:
                return None
            indices = [i for i, _ in results]
            total = None
            for i, value in results:
                term = value ** _lagrange_at_zero(i, indices, c.r)
                total = term if total is None else total * term
            return total

        a = combine(tree)
        if a is None:  # defensive: _satisfied() and combine() should agree
            raise CPABEDecryptionError("Policy not satisfied.")
        e_cd = m.final_exponentiate(m.pairing(d, ct_c, final_exponentiate=False))  # e(C, D)
        session_key = c.derive_key(e_cd / a)  # e(g1, g2)^(alpha * s)
        try:
            return AESGCM(session_key).decrypt(
                cpabe_ct.nonce,
                cpabe_ct.ciphertext,
                self._aad(cpabe_ct.key_id, cpabe_ct.policy),
            )
        except InvalidTag as exc:
            raise CPABEDecryptionError("Decryption failed: invalid key or tampered data.") from exc

    # -- helpers --------------------------------------------------------------

    def _aad(self, key_id: str, policy: Policy) -> bytes:
        return f"{key_id}|{self.curve}|{policy.policy_string.strip().lower()}".encode()

    def _parse_key(self, user_key: CPABEUserKey) -> tuple[tuple, dict[str, tuple[tuple, tuple]]]:  # type: ignore[type-arg]
        c = self._c
        material = user_key.key_material
        attributes = user_key.attributes
        self._check_curve(material, "The key")
        if len(set(attributes)) != len(attributes):
            raise ValueError("duplicate attributes in key")
        expected = 1 + c.g2_len + len(attributes) * (c.g1_len + c.g2_len)
        if len(material) != expected:
            raise ValueError("key material does not match its attribute list")
        d = c.g2_from_bytes(material[1 : 1 + c.g2_len])
        components: dict[str, tuple[tuple, tuple]] = {}
        offset = 1 + c.g2_len
        for attribute in attributes:
            d_j = c.g1_from_bytes(material[offset : offset + c.g1_len])
            d_j_prime = c.g2_from_bytes(material[offset + c.g1_len : offset + c.g1_len + c.g2_len])
            components[attribute] = (d_j, d_j_prime)
            offset += c.g1_len + c.g2_len
        return d, components

    def _parse_ciphertext(
        self, ct: CPABECiphertext, leaf_count: int
    ) -> tuple[tuple, list[tuple[tuple, tuple]]]:  # type: ignore[type-arg]
        c = self._c
        data = ct.encrypted_key
        self._check_curve(data, "The ciphertext")
        if len(data) != 1 + c.g1_len + leaf_count * (c.g2_len + c.g1_len):
            raise ValueError("ciphertext components do not match its policy")
        top = c.g1_from_bytes(data[1 : 1 + c.g1_len])
        leaves = []
        offset = 1 + c.g1_len
        for _ in range(leaf_count):
            c_y = c.g2_from_bytes(data[offset : offset + c.g2_len])
            c_y_prime = c.g1_from_bytes(data[offset + c.g2_len : offset + c.g2_len + c.g1_len])
            leaves.append((c_y, c_y_prime))
            offset += c.g2_len + c.g1_len
        return top, leaves
