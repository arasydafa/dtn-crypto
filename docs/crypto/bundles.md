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

## Size on the Wire

The simulator times each transfer by the bundle's size on the link, `SecureBundle.wire_size()`: the raw bytes of the canonical header (131 B for the example below), the hop count (4 B), the RSA-wrapped session key (256 B for RSA-2048), the GCM nonce (12 B), the ciphertext (which holds the inner CP-ABE ciphertext and the GCM tag) and the signature (256 B), plus a 4-byte length prefix per variable field. The associated data is not counted because it is recomputed from the header.

For a 38-byte message with a two-attribute policy this is about 860 bytes. Earlier versions measured the length of the JSON text of the ciphertext dictionary (about 970 bytes): close in total, but for the wrong reasons, since it counted a duplicate copy of the associated data and left out the header and the signature. The inner CP-ABE ciphertext is serialized in a compact binary form (`CPABECiphertext.to_bytes()`: a version byte and five length-prefixed fields, about 160 bytes here instead of 250 as JSON). The older JSON form is still accepted when reading. Bundles sized with the JSON inner layer measured about 950 bytes, so results from earlier versions shift by roughly 10% in transfer time on very slow links.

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

## Group bundles

A normal ("unicast") bundle is encrypted to one destination node (RSA-AES) and then to a policy (CP-ABE). A **group bundle** drops the first layer: `BundleBuilder.create_group_bundle(...)` produces a single CP-ABE ciphertext addressed to `group:<name>`, which every node whose attributes satisfy the policy can read, now or later, and which relays carry without being able to read it. This is the use CP-ABE was designed for: one ciphertext for recipients the sender does not know.

What changes, and what it costs:

- **Confidentiality rests entirely on CP-ABE.** With the `simulated` backend (a research stand-in that is not cryptography) a group bundle is readable by anyone who holds it; the simulator's insider attack shows this (every attempt succeeds). Only the real `bsw07` backends keep ineligible nodes out (the same attack then reads nothing).
- **The signature is the only thing binding the header to the ciphertext**, since there is no outer AEAD. It is mandatory: `decrypt_payload(..., source_public_key=None)` is refused for a group bundle. The bundle's `mode` is part of the signed header, so it cannot be switched between unicast and group in transit; unicast headers are byte-identical to before.
- **Smaller on the wire**: no RSA-wrapped key, no outer nonce and tag.

```python
bundle = builder.create_group_bundle(
    b"ward alert", "node-0", "medics", Policy("role:medic"), source_private_key
)
plaintext = bundle.decrypt_payload(None, medic_key, pp, service, source_public_key=src_pub)
```

In the simulator, `--group-bundles` (API `group_bundles`, engine `group_bundles=True`) makes every bundle a group bundle. Only routers that do not route towards a destination node can carry them: Epidemic (floods to everyone) and Spray-and-Wait (a limited number of copies, so reach is bounded by it; there is no direct-delivery phase because there is no destination). PRoPHET and CGR are refused, since they would need the eligible set as an oracle. The `forge` attack is not combined with them. Which nodes are eligible is ground truth held by the simulator at creation; routers never see it, and only eligible nodes spend a decryption. Eligible nodes read a bundle once and keep relaying it until its TTL. Results are a separate family, `metrics.group`: `eligible_total`, `eligible_reached`, `reach_ratio`, `bundles_fully_delivered`, `avg_first_read_s`, `avg_last_read_s`. They are not folded into the delivery ratio, which counts unicast bundles only.
