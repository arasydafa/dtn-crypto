# Bundle Format & Integrity

## Overview

Every DTN bundle in the simulator is encrypted in two layers, its header is bound to the ciphertext, and the source signs it, so forged or modified bundles are rejected at the destination.

## Bundle Structure

```
+-----------------------------------------------------+
|  Layer 2 (Outer): RSA-AES Hybrid Encryption         |
|  - RSA-OAEP wraps ephemeral AES-256 session key     |
|  - AES-256-GCM encrypts inner layer ciphertext      |
|  +-------------------------------------------------+ |
|  |  Layer 1 (Inner): CP-ABE Encryption            | |
|  |  - Policy-based symmetric key encryption       | |
|  |  - AES-256-GCM encrypts plaintext payload      | |
|  |  +------------------------------------------+  | |
|  |  |  Plaintext Payload (application data)    |  | |
|  |  +------------------------------------------+  | |
|  +-------------------------------------------------+ |
+-----------------------------------------------------+
```

## Metadata

| Field | Type | Description |
|---|---|---|
| `bundle_id` | UUID | Unique identifier |
| `source` | string | Source node ID |
| `destination` | string | Destination node ID |
| `creation_time` | float | Simulation timestamp |
| `ttl` | int | Time-to-live in seconds |
| `priority` | int | Priority level (0-3) |
| `hop_count` | int | Current hop count |
| `max_hop_count` | int | Maximum allowed hops |
| `payload_hash` | string | SHA-256 fingerprint of the *encrypted* payload (display only) |

## Authenticated Bundles

Two mechanisms protect a bundle against relays and forgers:

* **Header binding.** The immutable header (bundle id, source, destination, creation time, TTL, priority, hop limit) is the AES-GCM *associated data* of the outer layer. At the destination it is recomputed from the bundle's metadata, never read from the bundle, so changing any header field makes decryption fail. `hop_count` is excluded because every hop changes it. The `authenticated` flag is informational and is never trusted: flipping it does not skip the check.
* **Source signature.** The source signs the header and a digest of the ciphertext with RSA-PSS. The destination verifies it with the source's public key, which stops anyone who merely knows the destination's public key from fabricating a bundle.

```python
from dtn_crypto import BundleAuthenticationError, BundleBuilder, generate_rsa_keypair, Policy

src_priv, src_pub = generate_rsa_keypair()

bundle = builder.create_secure_bundle(
    payload=b"critical telemetry data",
    source="sensor-1",
    destination="ground-station",
    dest_public_key=pub_key,
    policy=Policy("role:operator"),
    source_private_key=src_priv,
)

try:
    plaintext = bundle.decrypt_payload(priv_key, user_key, pp, cpabe, source_public_key=src_pub)
except BundleAuthenticationError:
    print("Forged, or modified in transit!")
```

`source_public_key` is a required argument. Pass `None` only to skip source authentication on purpose.

`payload_hash` is a SHA-256 fingerprint of the *encrypted* payload, useful for display and logs. It is not a security control, and it is deliberately not a hash of the plaintext: an unkeyed plaintext hash in clear metadata would let anyone holding the bundle confirm a guessed message.

## Priority Levels

| Level | Name | Description |
|---|---|---|
| 0 | Bulk | Lowest priority, delay-tolerant data |
| 1 | Normal | Standard priority (default) |
| 2 | Expedited | High priority, time-sensitive |
| 3 | Critical | Highest priority, mission-critical |

When a node's buffer is full, the lowest-priority bundle is evicted if the new bundle has higher priority.

## API Reference

### `BundleBuilder(cpabe_service, cpabe_public_params)`

Factory for creating secure bundles.

### `BundleBuilder.create_secure_bundle(payload, source, destination, dest_public_key, policy, ttl=3600, priority=BundlePriority.NORMAL)`

Create a dual-layer encrypted bundle with SHA-256 hash.

### `SecureBundle.decrypt_payload(rsa_private_key, cpabe_user_key, cpabe_public_params, cpabe_service)`

Decrypt both crypto layers and verify integrity.
