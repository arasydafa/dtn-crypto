# CP-ABE Access Control

> **⚠️ The default CP-ABE backend is a simulation-only stand-in — not secure.**
> The default (`simulated`) backend reproduces the interface and access-control
> *behaviour* of CP-ABE for fast simulation and teaching, but provides **no
> cryptographic enforcement of policies**: the policy key is derived from public
> parameters, and the user key's attribute list is checked by ordinary code.
> Anyone holding the public parameters and a ciphertext can decrypt it, and a
> user can edit their own attribute list. Do not use it to protect real data.
>
> For real access control choose one of the **real backends** (Bethencourt-Sahai-Waters
> CP-ABE, `pip install "dtn-crypto[abe]"`): **`bsw07`** on the BLS12-381 curve (about
> 120-bit security) or **`bsw07-bn254`** on the legacy BN254 curve (about 100-bit); use
> `get_cpabe_service("bsw07")` or `--cpabe-backend bsw07`. They are enforced
> cryptographically and collusion-resistant, but research-grade: CPA-secure only,
> pure-Python and not constant-time, and slow (about 0.05 s to encrypt and 0.3 s to
> decrypt per bundle). So there are two modes: the fast **research simulation** for large
> experiments, and the **real** scheme when the access control itself is what you study.
> The RSA-OAEP + AES-256-GCM layer is standard cryptography.

## Overview

Ciphertext-Policy Attribute-Based Encryption (CP-ABE) enables fine-grained access control over encrypted data. Access policies are embedded in the ciphertext, and users can only decrypt if their attributes satisfy the policy.

## How It Works

1. **Setup** — Initialize the CP-ABE system with a master key and public parameters
2. **Key Generation** — Generate user keys based on their attributes (e.g., `["role:doctor", "dept:emergency"]`)
3. **Encryption** — Encrypt data under an access policy (e.g., `"role:doctor AND dept:emergency"`)
4. **Decryption** — Users with matching attributes can decrypt; others cannot

## Usage

```python
from dtn_crypto import CPABEService, Policy, PolicyAttributeMatcher

cpabe = CPABEService()
mk, pp = cpabe.setup()

# Complex policy with nested boolean expressions
policy = Policy("(role:doctor AND dept:emergency) OR clearance:admin")

# Generate keys for matching attributes
user_key = cpabe.keygen(mk, pp, ["role:doctor", "dept:emergency"])
ct = cpabe.encrypt(b"patient data", pp, policy)
plaintext = cpabe.decrypt(ct, user_key, pp)

# Check if attributes satisfy policy without decryption
matcher = PolicyAttributeMatcher()
assert matcher.evaluate(policy, ["role:doctor", "dept:emergency"]) is True
assert matcher.evaluate(policy, ["role:nurse"]) is False
```

## Policy Syntax

Policies support boolean expressions with AND, OR, and nested parentheses:

| Operator | Example | Meaning |
|---|---|---|
| AND | `role:doctor AND dept:emergency` | Both attributes required |
| OR | `role:admin OR clearance:top` | Either attribute sufficient |
| Nested | `(A AND B) OR (C AND D)` | Complex access rules |

## API Reference

### `CPABEService.setup(key_id=None)`

Initialize the CP-ABE system.

- **Returns**: `tuple[CPABEMasterKey, CPABEPublicParams]`

### `CPABEService.keygen(master_key, public_params, attributes)`

Generate a user key for the given attributes.

- **Parameters**:
  - `attributes` (list[str]) — Attribute strings (e.g., `["role:doctor"]`)
- **Returns**: `CPABEUserKey`

### `CPABEService.encrypt(plaintext, public_params, policy)`

Encrypt data under an access policy.

- **Returns**: `CPABECiphertext`

### `CPABEService.decrypt(cpabe_ct, user_key, public_params)`

Decrypt ciphertext with an attribute-based key.

- **Returns**: `bytes` — Decrypted plaintext

### `PolicyAttributeMatcher.evaluate(policy, attributes)`

Check if attributes satisfy a policy without decrypting.

- **Returns**: `bool`

## Choosing a backend

| | `simulated` (default) | `bsw07` | `bsw07-bn254` |
|---|---|---|---|
| Purpose | Fast **research simulation** | **Real** CP-ABE | Real CP-ABE, legacy curve |
| Policy enforcement | Plain attribute check — **not cryptographic** | Cryptographic (pairing-based) | Cryptographic (pairing-based) |
| Collusion resistance | No | Yes (per-user randomness) | Yes |
| Anyone with public params can decrypt | **Yes** | No | No |
| Security level | none | ~120-bit (BLS12-381) | ~100-bit (BN254) |
| Cost per bundle (measured, identical 8-node run) | encrypt 0.4 ms, decrypt 0.4 ms | encrypt ~54 ms, decrypt ~279 ms | encrypt ~39 ms, decrypt ~370 ms |
| Dependency | none | `py_ecc` (`pip install "dtn-crypto[abe]"`) | `py_ecc` |

```python
from dtn_crypto import Policy, get_cpabe_service

abe = get_cpabe_service("bsw07")  # or "bsw07-bn254", or "simulated" for fast research runs
mk, pp = abe.setup()
key = abe.keygen(mk, pp, ["role:doctor", "dept:er"])
ct = abe.encrypt(b"patient data", pp, Policy("role:doctor AND dept:er"))
abe.decrypt(ct, key, pp)
```

Simulator: `python run_simulation.py --cpabe-backend bsw07 ...` (or `bsw07-bn254`, `simulated`), or `"cpabe_backend": "bsw07"` in the API (limited to `nodes <= 20`, `duration <= 1800`, `message_rate <= 2`).

### How BSW07 is implemented

Bethencourt-Sahai-Waters (IEEE S&P 2007) adapted to an asymmetric (type-3) pairing, on BLS12-381 by default or on BN254 (`alt_bn128`). Policies are AND/OR trees (AND binds tighter than OR) enforced by Shamir secret sharing in the exponent; each user key is blinded by fresh randomness `r`, so two users cannot pool their keys. The pairing result is turned into an AES-256-GCM session key with HKDF, so payloads of any size work; the curve and the policy are authenticated as associated data. Every serialized key, parameter set and ciphertext starts with a curve id byte, so material from the other curve is rejected with a clear error. Deserialized curve points are validated: on-curve, G2 subgroup membership, and (BLS12-381, whose G1 has a large cofactor) G1 subgroup membership; hashing attributes to G1 clears the cofactor. Not supported: attribute revocation, multiple authorities, chosen-ciphertext security. BN254's security was lowered to roughly 100 bits by number-field-sieve advances, which is why BLS12-381 is the default for the real backend.
