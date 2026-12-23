# CP-ABE Access Control

> **⚠️ The default CP-ABE backend is a simulation-only stand-in — not secure.**
> The default (`simulated`) backend reproduces the interface and access-control
> *behaviour* of CP-ABE for fast simulation and teaching, but provides **no
> cryptographic enforcement of policies**: the policy key is derived from public
> parameters, and the user key's attribute list is checked by ordinary code.
> Anyone holding the public parameters and a ciphertext can decrypt it, and a
> user can edit their own attribute list. Do not use it to protect real data.
>
> For real access control use the **`bsw07` backend** (Bethencourt-Sahai-Waters
> CP-ABE on BN128 pairings, `pip install "dtn-crypto[abe]"`,
> `get_cpabe_service("bsw07")` or `--cpabe-backend bsw07`). It is enforced
> cryptographically and collusion-resistant, but it is research-grade: CPA-secure
> only, ~100-bit security (BN128), pure-Python and not constant-time, and slow
> (about 0.04 s to encrypt and 0.4 s to decrypt per bundle). The RSA-OAEP +
> AES-256-GCM layer is standard cryptography.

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

| | `simulated` (default) | `bsw07` |
|---|---|---|
| Policy enforcement | Plain attribute check — **not cryptographic** | Cryptographic (pairing-based) |
| Collusion resistance | No | Yes (per-user randomness) |
| Anyone with public params can decrypt | **Yes** | No |
| Cost per bundle (measured, 8-node disaster run) | encrypt 0.04 ms, decrypt 0.5 ms | encrypt ~39 ms, decrypt ~370 ms |
| Dependency | none | `py_ecc` (`pip install "dtn-crypto[abe]"`) |

```python
from dtn_crypto import Policy, get_cpabe_service

abe = get_cpabe_service("bsw07")  # or "simulated"
mk, pp = abe.setup()
key = abe.keygen(mk, pp, ["role:doctor", "dept:er"])
ct = abe.encrypt(b"patient data", pp, Policy("role:doctor AND dept:er"))
abe.decrypt(ct, key, pp)
```

Simulator: `python run_simulation.py --cpabe-backend bsw07 ...`, or `"cpabe_backend": "bsw07"` in the API (limited to `nodes <= 20`, `duration <= 1800`, `message_rate <= 2`).

### How BSW07 is implemented

Bethencourt-Sahai-Waters (IEEE S&P 2007) adapted to the asymmetric BN128 pairing. Policies are AND/OR trees (AND binds tighter than OR) enforced by Shamir secret sharing in the exponent; each user key is blinded by fresh randomness `r`, so two users cannot pool their keys. The pairing result is turned into an AES-256-GCM session key with HKDF, so payloads of any size work; the policy is authenticated as associated data. Deserialized curve points are validated (on-curve, and G2 subgroup membership). Not supported: attribute revocation, multiple authorities, chosen-ciphertext security.
