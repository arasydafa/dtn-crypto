# cpabe_bsw07.py — Real pairing-based CP-ABE (Bethencourt-Sahai-Waters 2007).
# Purpose: An optional drop-in backend for CPABEService whose access policies are
#          enforced cryptographically: a ciphertext can only be opened with a key
#          whose attributes satisfy the policy, and colluding users cannot combine keys.
# Dependencies: cryptography, py_ecc (install with: pip install "dtn-crypto[abe]")
# Usage:
#   from dtn_crypto.cpabe import get_cpabe_service
#   service = get_cpabe_service("bsw07")          # same interface as CPABEService
#   mk, pp = service.setup()
#   key = service.keygen(mk, pp, ["role:doctor", "dept:er"])
#   ct = service.encrypt(b"data", pp, Policy("role:doctor AND dept:er"))
#   pt = service.decrypt(ct, key, pp)

"""Bethencourt-Sahai-Waters ciphertext-policy ABE on the BN128 pairing curve.

This is a *real* CP-ABE construction (BSW07, "Ciphertext-Policy Attribute-Based
Encryption", IEEE S&P 2007), adapted to an asymmetric (type-3) pairing
``e: G1 x G2 -> GT``. Policies are monotone AND/OR trees, enforced with
Shamir secret sharing in the exponent; per-user randomness makes keys
collusion-resistant. A random session key is derived (HKDF) from a GT element
and used with AES-256-GCM, so the payload can be arbitrarily large.

Limitations — read before relying on it:

* BSW07 is only secure against *chosen-plaintext* attacks in the generic-group
  model; a CCA-secure scheme would need a transform (the AES-GCM layer
  authenticates the payload, but not the ABE components).
* BN128 (alt_bn128) offers roughly 100 bits of security today, not 128.
* ``py_ecc`` is a pure-Python reference implementation: it is **not
  constant-time** and is slow (about 0.2 s per decryption leaf). Use this
  backend for research and small simulations, not for protecting production
  data against side-channel adversaries.
* There is no attribute revocation and a single trusted key authority.

The serialized containers reuse :class:`CPABEMasterKey`, :class:`CPABEPublicParams`,
:class:`CPABEUserKey` and :class:`CPABECiphertext`, storing group elements in
their byte fields.
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from hashlib import sha256

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

try:
    from py_ecc.optimized_bn128 import (
        FQ,
        FQ2,
        FQ12,
        G1,
        G2,
        add,
        b,
        b2,
        curve_order,
        field_modulus,
        final_exponentiate,
        is_inf,
        is_on_curve,
        multiply,
        neg,
        normalize,
        pairing,
    )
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

_P = field_modulus
_R = curve_order  # prime order of G1, G2 and GT (the "Zp" of the scheme)
_G1_LEN = 64
_G2_LEN = 128
_GT_LEN = 12 * 32
_HKDF_INFO = b"dtn-crypto bsw07 session key v1"
_H2C_DOMAIN = b"dtn-crypto-bsw07-H1:"
_ATTR_RE = re.compile(r"^\w+:\w+$")

# ---------------------------------------------------------------------------
# Group element (de)serialization — with validation of untrusted input
# ---------------------------------------------------------------------------


def _int_bytes(value: int) -> bytes:
    return int(value).to_bytes(32, "big")


def _coeff(c: object) -> int:
    return int(getattr(c, "n", c))  # type: ignore[call-overload]


def _g1_to_bytes(point: tuple) -> bytes:  # type: ignore[type-arg]
    x, y = normalize(point)
    return _int_bytes(x.n) + _int_bytes(y.n)


def _g1_from_bytes(data: bytes) -> tuple:  # type: ignore[type-arg]
    if len(data) != _G1_LEN:
        raise ValueError("bad G1 element length")
    x, y = int.from_bytes(data[:32], "big"), int.from_bytes(data[32:], "big")
    if x >= _P or y >= _P:
        raise ValueError("G1 coordinate out of range")
    point = (FQ(x), FQ(y), FQ.one())
    if not is_on_curve(point, b):  # G1 has cofactor 1: on-curve implies in-group
        raise ValueError("G1 point not on curve")
    return point


def _g2_to_bytes(point: tuple) -> bytes:  # type: ignore[type-arg]
    x, y = normalize(point)
    return b"".join(_int_bytes(_coeff(c)) for c in (*x.coeffs, *y.coeffs))


def _g2_from_bytes(data: bytes) -> tuple:  # type: ignore[type-arg]
    if len(data) != _G2_LEN:
        raise ValueError("bad G2 element length")
    ints = [int.from_bytes(data[i : i + 32], "big") for i in range(0, _G2_LEN, 32)]
    if any(v >= _P for v in ints):
        raise ValueError("G2 coordinate out of range")
    point = (FQ2(ints[:2]), FQ2(ints[2:]), FQ2.one())
    if not is_on_curve(point, b2):
        raise ValueError("G2 point not on curve")
    if not is_inf(multiply(point, _R)):  # G2 has a cofactor: check subgroup membership
        raise ValueError("G2 point not in the prime-order subgroup")
    return point


def _gt_to_bytes(element: object) -> bytes:
    return b"".join(_int_bytes(_coeff(c)) for c in element.coeffs)  # type: ignore[attr-defined]


def _gt_from_bytes(data: bytes) -> FQ12:
    if len(data) != _GT_LEN:
        raise ValueError("bad GT element length")
    return FQ12([int.from_bytes(data[i : i + 32], "big") for i in range(0, _GT_LEN, 32)])


def _hash_to_g1(attribute: str) -> tuple:  # type: ignore[type-arg]
    """Hash an attribute string to G1 (try-and-increment; G1 has cofactor 1)."""
    counter = 0
    while True:
        digest = sha256(_H2C_DOMAIN + attribute.encode("utf-8") + counter.to_bytes(4, "big"))
        x = int.from_bytes(digest.digest(), "big") % _P
        rhs = (pow(x, 3, _P) + 3) % _P
        y = pow(rhs, (_P + 1) // 4, _P)  # p = 3 (mod 4)
        if y * y % _P == rhs:
            if y & 1:  # canonical sign so the map is deterministic
                y = _P - y
            return (FQ(x), FQ(y), FQ.one())
        counter += 1


def _rand_scalar() -> int:
    return 1 + secrets.randbelow(_R - 1)


def _derive_key(gt_element: object) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_HKDF_INFO).derive(
        _gt_to_bytes(gt_element)
    )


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


def _share_secret(node: _Leaf | _Gate, secret: int, shares: dict[int, int]) -> None:
    """Shamir-share ``secret`` down the tree; leaf shares land in ``shares``."""
    if isinstance(node, _Leaf):
        shares[node.index] = secret
        return
    coefficients = [secret] + [secrets.randbelow(_R) for _ in range(node.threshold - 1)]
    for i, child in enumerate(node.children, start=1):
        value = 0
        for power, coeff in enumerate(coefficients):
            value = (value + coeff * pow(i, power, _R)) % _R
        _share_secret(child, value, shares)


def _lagrange_at_zero(i: int, indices: list[int]) -> int:
    numerator, denominator = 1, 1
    for j in indices:
        if j != i:
            numerator = numerator * (-j) % _R
            denominator = denominator * (i - j) % _R
    return numerator * pow(denominator, -1, _R) % _R


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------


class BSW07CPABEService:
    """Pairing-based CP-ABE with the same interface as :class:`CPABEService`.

    Example:
        >>> service = BSW07CPABEService()
        >>> mk, pp = service.setup()
        >>> key = service.keygen(mk, pp, ["role:doctor", "dept:er"])
        >>> ct = service.encrypt(b"secret", pp, Policy("role:doctor AND dept:er"))
        >>> service.decrypt(ct, key, pp)
        b'secret'
    """

    def setup(self, key_id: str | None = None) -> tuple[CPABEMasterKey, CPABEPublicParams]:
        """Generate the master key and public parameters.

        Args:
            key_id: Optional identifier for this key set. Auto-generated if None.

        Returns:
            ``(master_key, public_params)``. The master key holds ``beta`` and
            ``g2^alpha``; the public parameters hold ``g1^beta`` and
            ``e(g1, g2)^alpha``.
        """
        if key_id is None:
            key_id = os.urandom(8).hex()
        alpha, beta = _rand_scalar(), _rand_scalar()
        g2_alpha = multiply(G2, alpha)
        h1 = multiply(G1, beta)
        egg_alpha = final_exponentiate(pairing(G2, G1, final_exponentiate=False)) ** alpha
        master = CPABEMasterKey(
            master_secret=_int_bytes(beta) + _g2_to_bytes(g2_alpha), key_id=key_id
        )
        public = CPABEPublicParams(
            public_seed=_g1_to_bytes(h1) + _gt_to_bytes(egg_alpha), key_id=key_id
        )
        return master, public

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
            A key whose ``key_material`` is ``D || (D_j || D'_j) for each
            attribute`` in the order of the (sorted) ``attributes`` list.

        Raises:
            ValueError: If the attribute list is empty or an attribute is malformed.
        """
        if not attributes:
            raise ValueError("Attributes list must not be empty.")
        normalized = sorted({a.strip().lower() for a in attributes})
        for attribute in normalized:
            if not _ATTR_RE.match(attribute):
                raise ValueError(f"Invalid attribute format: '{attribute}'. Expected 'key:value'.")
        if master_key.key_id != public_params.key_id:
            raise ValueError("Master key and public parameters belong to different systems.")
        if user_id is None:
            user_id = os.urandom(8).hex()

        beta = int.from_bytes(master_key.master_secret[:32], "big")
        g2_alpha = _g2_from_bytes(master_key.master_secret[32:])
        r = _rand_scalar()
        # D = g2^((alpha + r) / beta)
        d = multiply(add(g2_alpha, multiply(G2, r)), pow(beta, -1, _R))
        g1_r = multiply(G1, r)

        parts = [_g2_to_bytes(d)]
        for attribute in normalized:
            r_j = _rand_scalar()
            d_j = add(g1_r, multiply(_hash_to_g1(attribute), r_j))  # g1^r * H(j)^r_j
            d_j_prime = multiply(G2, r_j)  # g2^r_j
            parts += [_g1_to_bytes(d_j), _g2_to_bytes(d_j_prime)]
        return CPABEUserKey(
            user_id=user_id,
            attributes=normalized,
            key_material=b"".join(parts),
            key_id=master_key.key_id,
        )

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
            ValueError: If plaintext is empty.
            PolicyParseError: If the policy is malformed (checked at encryption time).
        """
        if not plaintext:
            raise ValueError("Plaintext must not be empty.")
        tree = parse_policy(policy.policy_string)
        h1 = _g1_from_bytes(public_params.public_seed[:_G1_LEN])
        egg_alpha = _gt_from_bytes(public_params.public_seed[_G1_LEN:])

        s = _rand_scalar()
        shares: dict[int, int] = {}
        _share_secret(tree, s, shares)

        parts = [_g1_to_bytes(multiply(h1, s))]  # C = h^s
        for leaf in _leaves(tree):
            q = shares[leaf.index]
            parts += [
                _g2_to_bytes(multiply(G2, q)),  # C_y  = g2^q_y(0)
                _g1_to_bytes(multiply(_hash_to_g1(leaf.attribute), q)),  # C'_y = H(att)^q_y(0)
            ]

        session_key = _derive_key(egg_alpha**s)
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
                key or ciphertext is malformed, or the data was tampered with.
        """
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
            key_parts = self._parse_key(user_key)
            c, leaf_parts = self._parse_ciphertext(cpabe_ct, len(leaves))
        except ValueError as exc:
            raise CPABEDecryptionError(f"Malformed key or ciphertext: {exc}") from exc

        d, components = key_parts

        def leaf_value(leaf: _Leaf) -> FQ12:
            d_j, d_j_prime = components[leaf.attribute]
            c_y, c_y_prime = leaf_parts[leaf.index]
            # e(D_j, C_y) / e(C'_y, D'_j) = e(g1, g2)^(r * q_y(0)); the two Miller
            # loops share one final exponentiation.
            miller = pairing(c_y, d_j, final_exponentiate=False) * pairing(
                d_j_prime, neg(c_y_prime), final_exponentiate=False
            )
            return final_exponentiate(miller)

        def combine(node: _Leaf | _Gate) -> FQ12 | None:
            if isinstance(node, _Leaf):
                return leaf_value(node) if node.attribute in components else None
            results: list[tuple[int, FQ12]] = []
            for i, child in enumerate(node.children, start=1):
                if len(results) == node.threshold:
                    break
                value = combine(child)
                if value is not None:
                    results.append((i, value))
            if len(results) < node.threshold:
                return None
            indices = [i for i, _ in results]
            total: FQ12 | None = None
            for i, value in results:
                term = value ** _lagrange_at_zero(i, indices)
                total = term if total is None else total * term
            return total

        a = combine(tree)
        if a is None:  # defensive: _satisfied() and combine() should agree
            raise CPABEDecryptionError("Policy not satisfied.")
        e_cd = final_exponentiate(pairing(d, c, final_exponentiate=False))  # e(C, D)
        session_key = _derive_key(e_cd / a)  # e(g1, g2)^(alpha * s)
        try:
            return AESGCM(session_key).decrypt(
                cpabe_ct.nonce,
                cpabe_ct.ciphertext,
                self._aad(cpabe_ct.key_id, cpabe_ct.policy),
            )
        except InvalidTag as exc:
            raise CPABEDecryptionError("Decryption failed: invalid key or tampered data.") from exc

    # -- helpers -----------------------------------------------------------

    @staticmethod
    def _aad(key_id: str, policy: Policy) -> bytes:
        return f"{key_id}|{policy.policy_string.strip().lower()}".encode()

    @staticmethod
    def _parse_key(
        user_key: CPABEUserKey,
    ) -> tuple[tuple, dict[str, tuple[tuple, tuple]]]:  # type: ignore[type-arg]
        material = user_key.key_material
        attributes = user_key.attributes
        if len(set(attributes)) != len(attributes):
            raise ValueError("duplicate attributes in key")
        expected = _G2_LEN + len(attributes) * (_G1_LEN + _G2_LEN)
        if len(material) != expected:
            raise ValueError("key material does not match its attribute list")
        d = _g2_from_bytes(material[:_G2_LEN])
        components: dict[str, tuple[tuple, tuple]] = {}
        offset = _G2_LEN
        for attribute in attributes:
            d_j = _g1_from_bytes(material[offset : offset + _G1_LEN])
            d_j_prime = _g2_from_bytes(material[offset + _G1_LEN : offset + _G1_LEN + _G2_LEN])
            components[attribute] = (d_j, d_j_prime)
            offset += _G1_LEN + _G2_LEN
        return d, components

    @staticmethod
    def _parse_ciphertext(
        ct: CPABECiphertext, leaf_count: int
    ) -> tuple[tuple, list[tuple[tuple, tuple]]]:  # type: ignore[type-arg]
        data = ct.encrypted_key
        if len(data) != _G1_LEN + leaf_count * (_G2_LEN + _G1_LEN):
            raise ValueError("ciphertext components do not match its policy")
        c = _g1_from_bytes(data[:_G1_LEN])
        leaves = []
        offset = _G1_LEN
        for _ in range(leaf_count):
            c_y = _g2_from_bytes(data[offset : offset + _G2_LEN])
            c_y_prime = _g1_from_bytes(data[offset + _G2_LEN : offset + _G2_LEN + _G1_LEN])
            leaves.append((c_y, c_y_prime))
            offset += _G2_LEN + _G1_LEN
        return c, leaves
