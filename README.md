# dtn-crypto

**Hybrid RSA-AES + CP-ABE encryption library, DTN network simulator, and web-based visualization for Delay-Tolerant Networks.**

dtn-crypto provides layered cryptographic protection for DTN bundle payloads, combining RSA-AES hybrid encryption for confidentiality with Ciphertext-Policy Attribute-Based Encryption (CP-ABE) for fine-grained access control. It includes a discrete-event network simulator with three routing algorithms, authenticated bundles (AES-GCM with the header bound as associated data, plus a source signature), simulated transmission timing, custom payload support, and a responsive React + TypeScript web dashboard with Wireshark-compatible PCAP bundle protocol capture.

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

---

## Demo

![Replaying a simulation: bundles spreading across the network, with a compromised relay tampering with traffic](docs/assets/replay.gif)

*Replaying a finished run on the graph (epidemic routing, 10 nodes, 20% of the nodes tamper with the bundles they relay; ring gauge, charts and results strip update with the run). The results strip shows that every modified bundle that reached a destination was rejected.*

| Dark theme | Light theme |
|---|---|
| ![Dark theme](docs/assets/screenshot-dark.jpg) | ![Light theme](docs/assets/screenshot-light.jpg) |

---

## Table of Contents

- [Background](#background)
- [Features](#features)
- [Architecture](#architecture)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [Cryptography Library](#cryptography-library)
- [DTN Simulator](#dtn-simulator)
- [Web UI and PCAP Capture](#web-ui-and-pcap-capture)
- [API Reference](#api-reference)
- [Running Tests](#running-tests)
- [Project Structure](#project-structure)
- [Contributing](#contributing)
- [Acknowledgements](#acknowledgements)
- [License](#license)
- [Citation](#citation)
- [References and Third-Party Notices](#references-and-third-party-notices)

---

## Background

dtn-crypto grew out of the author's D4 (applied bachelor's) final project, *Implementation of a Cryptographic System in Delay Tolerant Network (DTN) Architecture for Deep Space Communication*. That project set out to design, implement and analyse the impact of hybrid AES-RSA encryption and Ciphertext-Policy Attribute-Based Encryption (CP-ABE) in a DTN architecture for deep-space communication, using a custom Python library for DTN and CP-ABE written by the author. This repository continues that work: it adds a real pairing-based CP-ABE backend, an attacker model, a more faithful link model and replay of real contact traces. Related research on attribute-based encryption in delay-tolerant networks is listed in [docs/references.md](docs/references.md).

---

## Features

### Cryptography
- **Hybrid RSA-AES encryption** -- RSA-OAEP key wrapping + AES-256-GCM bulk encryption
- **CP-ABE policy-based access control** -- Boolean attribute policies (AND/OR/nested); default is a simulation-only stand-in; optional real BSW07 backend, see the note above
- **DTN bundle wrapping** -- Two-layer encryption in a serializable bundle format
- **Full key lifecycle** -- Generation, serialization (PEM), and deserialization
- **Authenticated bundles** -- The immutable header is bound to the ciphertext (AES-GCM associated data) and the source signs the bundle (RSA-PSS); forged or modified bundles are rejected at the destination
- **Typed** -- Type annotations on every function
- **Minimal dependencies** -- Only `cryptography` for production use

### Simulator
- **3 routing algorithms** -- Epidemic, PRoPHET (probabilistic with predictability aging + transitivity), Spray-and-Wait (binary mode)
- **Discrete-event simulation** -- heapq priority queue for chronological event processing
- **Crypto integration** -- Real RSA-AES hybrid encryption plus CP-ABE (simulated by default, real with `--cpabe-backend bsw07`) on every bundle
- **3 preset scenarios** -- Deep space (simplified), disaster relief, military operations; contact plans and real traces for anything more realistic
- **Metrics collection** -- JSON + CSV export, comparison tables across routers
- **Custom configurations** -- JSON config files for arbitrary scenarios
- **Transmission timing** -- Simulated per-hop timing based on link bandwidth

### Web UI
- **Real-time web dashboard** -- React + TypeScript SPA with D3.js network graph + Chart.js metrics
- **4 graph layouts** -- Force-directed, circular, grid, tree (switchable without restarting simulation)
- **WebSocket live streaming** -- Events stream in real-time during simulation
- **Event type filters** -- Filter event log by CONTACT, CREATE, TRANSFER, DELIVER, EXPIRE, DROP, INTEGRITY
- **Node inspector** -- Click any node to view crypto credentials, bundle buffer, and statistics
- **Bundle inspector** -- View path timeline, per-hop timing, and content stages
- **Network statistics panel** -- Research-oriented metrics (delivery ratio, avg latency, hop distribution, crypto overhead)
- **Latency chart tooltips** -- Hover to see exact values with axis labels
- **Path highlighting** -- Selected bundle's path highlighted on the network graph
- **Responsive design** -- Adapts from desktop to mobile

### Infrastructure
- **UV package manager** -- Fast Python dependency management with lockfile
- **Hatchling build backend** -- Modern Python packaging
- **Docker support** -- Multi-stage production build + dev hot-reload
- **Security hardening** -- CORS allowlist, security headers, SPA path containment, error sanitization

---

## Architecture

```
+-----------------------------------------------------------+
|                     DTN Secure Bundle                      |
|                                                            |
|  +-----------------------------------------------------+  |
|  |  Layer 2 (Outer): RSA-AES Hybrid Encryption         |  |
|  |  - RSA-OAEP wraps ephemeral AES-256 session key     |  |
|  |  - AES-256-GCM encrypts inner layer ciphertext      |  |
|  |  - Destination-specific: only dest node can unwrap   |  |
|  |                                                      |  |
|  |  +------------------------------------------------+  |  |
|  |  |  Layer 1 (Inner): CP-ABE Encryption            |  |  |
|  |  |  - Policy-based symmetric key encryption       |  |  |
|  |  |  - AES-256-GCM encrypts plaintext payload      |  |  |
|  |  |  - Only users with matching attributes decrypt  |  |  |
|  |  |                                                |  |  |
|  |  |  +------------------------------------------+  |  |  |
|  |  |  |  Plaintext Payload (application data)    |  |  |  |
|  |  |  +------------------------------------------+  |  |  |
|  |  +------------------------------------------------+  |  |
|  +-----------------------------------------------------+  |
|                                                            |
|  Metadata: bundle_id, src, dst, TTL, priority, hop_count,  |
|           payload_hash (SHA-256 of the ciphertext, display)  |
+-----------------------------------------------------------+
```

```
System Architecture:

+-------------------+    WebSocket/REST     +------------------+
|   Web Browser     | <------------------> |  FastAPI Server   |
|   React + TS SPA  |                       |  (api/)           |
|   D3.js + Charts  |                       +--------+---------+
+-------------------+                                |
  (frontend/dist)                                    v
  served by FastAPI                         +--------+---------+
                                            | Simulation Engine|
                                            |  (simulator/)    |
                                            +--------+---------+
                                                     |
                                    +----------------+----------------+
                                    |                |                |
                              +-----v-----+   +-----v-----+   +-----v-----+
                              | Epidemic   |   | PRoPHET   |   | Spray &   |
                              | Router     |   | Router    |   | Wait      |
                              +-----------+   +-----------+   +-----------+
                                    |
                              +-----v-----+
                              |  Crypto   |   dtn_crypto (RSA-AES + CP-ABE)
                              |  Layer    |   + authenticated bundles
                              +-----+-----+
                                    |
                              +-----v-----+
                              | PCAP      |   BPv7 frames -> Wireshark
                              | Logger    |
                              +-----------+
```

---

## Installation

> The web UI uses the OmegaOS design system, vendored as `frontend/vendor/omega-os-ui-*.tgz` so a plain `npm ci` works. To update it: run `npm pack` in the omega-os repo, copy the tarball into `frontend/vendor/`, point `frontend/package.json` at it and run `npm install`.

### Prerequisites

- Python 3.11+
- Node.js 20+ (for frontend)
- [UV](https://docs.astral.sh/uv/) (recommended) or pip

### Using UV (Recommended)

```bash
# Clone the repository
git clone https://github.com/arasydafa/dtn-crypto.git
cd dtn-crypto

# Install UV (if not installed)
pip install uv

# Install all dependencies (crypto + simulator + API)
uv sync --extra simulator

# Install with dev dependencies (tests + lint)
uv sync --extra simulator --extra dev
```

### Using pip

```bash
git clone https://github.com/arasydafa/dtn-crypto.git
cd dtn-crypto

# Install with all features
pip install -e ".[simulator,dev]"
```

### Docker

```bash
# Production build
docker compose --profile production build
docker compose --profile production up

# Development with hot-reload
docker compose --profile dev up app-dev

# Access at http://localhost:8000
```

### Frontend Development

```bash
cd frontend
npm install

# Development with hot-reload (port 5173)
npm run dev

# Build for production
npm run build
```

---

## Quick Start

### Python API

```python
from dtn_crypto import CPABEService, Policy, BundleBuilder, generate_rsa_keypair

# Setup crypto systems
cpabe = CPABEService()
master_key, public_params = cpabe.setup()
priv_key, pub_key = generate_rsa_keypair()  # the destination's RSA keys
src_priv, src_pub = generate_rsa_keypair()  # the source's signing keys
user_key = cpabe.keygen(master_key, public_params, ["role:receiver"])

# Create and encrypt a secure DTN bundle
builder = BundleBuilder(cpabe, public_params)
bundle = builder.create_secure_bundle(
    payload=b"Hello from deep space!",
    source="mars-rover",
    destination="earth-station",
    dest_public_key=pub_key,
    policy=Policy("role:receiver"),
    source_private_key=src_priv,
)

# Decrypt at destination, verifying the source's signature
plaintext = bundle.decrypt_payload(
    priv_key, user_key, public_params, cpabe, source_public_key=src_pub
)
assert plaintext == b"Hello from deep space!"
```

### Web Dashboard

```bash
# Start the server
uv run uvicorn api.app:app --reload --port 8000

# Open http://localhost:8000 in your browser
```

### CLI Simulation

```bash
# Run simulation with Epidemic routing
uv run python run_simulation.py --router epidemic --nodes 10 --duration 3600

# Compare all 3 routers
uv run python run_simulation.py --compare --scenario disaster --nodes 15

# Enable PCAP capture for Wireshark
uv run python run_simulation.py --router epidemic --nodes 10 --pcap
```

---

## Cryptography Library

### Hybrid RSA-AES Encryption

```python
from dtn_crypto import hybrid_encrypt, hybrid_decrypt, generate_rsa_keypair

priv_key, pub_key = generate_rsa_keypair()
ciphertext = hybrid_encrypt(b"secret message", pub_key)
plaintext = hybrid_decrypt(ciphertext, priv_key)
```

### CP-ABE Attribute-Based Access Control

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

### Authenticated Bundles

```python
from dtn_crypto import BundleAuthenticationError, generate_rsa_keypair

src_priv, src_pub = generate_rsa_keypair()  # the source node's signing key

bundle = builder.create_secure_bundle(
    payload=b"critical telemetry data",
    source="sensor-1",
    destination="ground-station",
    dest_public_key=pub_key,
    policy=Policy("role:operator"),
    source_private_key=src_priv,  # the source signs the bundle (RSA-PSS)
)

# A fingerprint of the *encrypted* payload, for display and logs (not a security control)
print(bundle.metadata.payload_hash)

# Decryption verifies the signature and that the header was not modified in transit
try:
    plaintext = bundle.decrypt_payload(priv_key, user_key, pp, cpabe, source_public_key=src_pub)
except BundleAuthenticationError:
    print("Forged, or modified in transit!")
```

`source_public_key` is required: pass the source's key to verify its signature, or `None` to skip source authentication on purpose (anyone who knows the destination's public key can then forge a bundle). The header is always recomputed from the bundle's metadata and used as AES-GCM associated data, so changing the source, TTL or priority fails decryption. Integrity comes from AES-GCM and the signature; `payload_hash` is only a fingerprint of the ciphertext (an unkeyed hash of the plaintext in clear metadata would let anyone confirm a guessed message).

---

## DTN Simulator

### Routing Algorithms

| Algorithm | Strategy | Key Parameters |
|---|---|---|
| **Epidemic** | Flood-based replication to all contacts | Buffer size limit |
| **PRoPHET** | Probabilistic routing with predictability aging (`gamma^k`) and transitivity (`beta * P(a,b) * P(b,c)`) | P_init, gamma, beta |
| **Spray-and-Wait** | Binary spray mode with `floor(n/2)` token splitting, then wait for direct delivery | L (initial copies) |
| **CGR** (small version) | Needs a known contact plan: forwards along the earliest-arrival route, not the CCSDS specification | none |

### Preset Scenarios

| Scenario | Description | Bandwidth |
|---|---|---|
| `deepspace` | Low bandwidth, a 20 s link delay (a stand-in) and sparse random contacts; not an orbital model, see [scenarios](docs/simulator/scenarios.md) for realistic light-time delays | 1,000 bps |
| `disaster` | Post-disaster mesh network with mobile nodes | 100,000 bps |
| `military` | Tactical military network with CP-ABE policy enforcement | 50,000 bps |

### Threat Model and Attack Simulation

Compromise a fraction of the nodes (`--attack blackhole|tamper|forge|insider`, `--attacker-fraction 0.2`) and the run reports what the adversary achieved and what the protocol detected. Bundle headers are bound to the ciphertext and signed by the source, so tampering and forgery are detected at the destination; an `insider` can read policy-denied bundles only under the simulated CP-ABE stand-in, not under real `bsw07`. See [docs/simulator/attacks.md](docs/simulator/attacks.md).

### Statistical Batch Runs

A single seed says little: results vary a lot with the random contact schedule. Use `--runs` to repeat over consecutive seeds and report each metric as mean ± 95% confidence interval (Student-t). With `--compare`, all routers use the *same* seeds, so they face identical contacts and workloads (a paired comparison). Add `--workers N` to run the simulations in N processes; the results are identical, only faster.

```bash
python run_simulation.py --compare --runs 10 --scenario disaster --nodes 20 --duration 3600
# Writes results/batch_disaster_runs.csv (one row per router and seed)
#        results/batch_disaster_summary.csv (mean, std, CI per metric)
```

Reported metrics: delivery ratio (a bundle counts as delivered when it reaches its destination; ones the destination's CP-ABE policy then refuses to open are also reported as `policy_denied_bundles`, with a separate `readable_ratio`), average latency, drop rate, transfers, overhead ratio (extra copies per delivered bundle), and encrypt/decrypt time.

### Link Model and Contact Plans

Each contact is a serial link per direction. Bundles are sent back to back at the link rate (`link_bandwidth_bps`) and must be fully transmitted before the contact ends, so a contact carries at most `bandwidth × duration` bytes per direction. A bundle reaches the receiver after its transmission time plus the one-way **propagation delay** (`propagation_delay_s`, e.g. light-time; 20 s in the `deepspace` preset). Transfers are timestamped when they *arrive*, and a bundle that arrives after another copy (or after its TTL) is discarded.

Instead of random contacts you can supply a **contact plan** (scheduled contacts, as used by space DTNs), with optional per-contact `bandwidth_bps` and `delay_s`:

```json
{"contacts": [
  {"node_a": "node-0", "node_b": "node-1", "start": 60, "end": 360, "bandwidth_bps": 100000, "delay_s": 0.01},
  {"node_a": "node-1", "node_b": "node-2", "start": 600, "end": 1200, "bandwidth_bps": 8000, "delay_s": 180}
]}
```

```bash
python run_simulation.py --nodes 4 --duration 3600 --contact-plan scenarios/contact_plan_example.json
```

Node ids are `node-0` … `node-<N-1>`. Contacts after the simulation duration are dropped, and a contact that outlasts it is clipped. Forwarding is continuous: bundles are offered when a contact starts, and again whenever a node creates or receives a bundle while a contact is up, so a bundle can cross several links of an overlapping window. In-flight copies are tracked so the same bundle is never sent to a peer twice.

To compute a plan from orbital geometry instead of writing one by hand, `scripts/make_orbital_plan.py` builds a Mars relay (rover, orbiter, Earth) from simplified circular orbits, with the Earth-Mars light time as each contact's delay, and `--router cgr` routes over it. A ready one-day plan is in `scenarios/mars_relay_computed.json`. It is a teaching tool, not mission planning; see [Orbital Plans and CGR](docs/simulator/orbital-plans.md).

```bash
python run_simulation.py --nodes 3 --duration 86400 --message-rate 0.2 \
    --contact-plan scenarios/mars_relay_computed.json --router cgr
```

### Real Contact Traces

Evaluate routing on real encounters instead of random contacts. `--contact-trace` accepts ONE connectivity events (`<time> CONN <a> <b> up|down`), CSV, whitespace tables (`node_a node_b start end`, as in the Haggle/Infocom/CRAWDAD contact datasets) and per-slot snapshots (`t a b`, as in the SocioPatterns datasets; consecutive slots are merged into contacts). `.gz` files are read directly. Hosts become `node-0`…`node-N-1` (sorted, numerically when all ids are numbers) and times are shifted to start at 0.

```bash
python run_simulation.py --contact-trace scenarios/sample_trace_one.txt --duration 7200 --compare --runs 10
python run_simulation.py --contact-trace haggle.txt --trace-format table --trace-time-scale 1 ...
```

`scenarios/sample_trace_one.txt` is a small **synthetic** trace (two communities, 8 hosts) for trying the feature; it is not a real dataset. For **real** ones run `python scripts/fetch_real_traces.py`, which downloads five SocioPatterns face-to-face datasets (a conference, a hospital ward, an office, a primary school and a high school; 75-327 people, 1-11 days, 20 s resolution; about 1.3 MB) into the git-ignored `data/` folder. They are third-party data (Creative Commons, non-commercial; the script prints the papers to cite) and are deliberately not stored in this repository:

```bash
python run_simulation.py --contact-trace data/ht2009_contact_list.dat.gz --duration 86400 --compare
```
 With a fixed trace, `--runs` varies only the message workload (seeds), so the confidence intervals reflect workload variability, not mobility variability; use several traces to capture that. Details, results on five real datasets (where the best router differs from trace to trace) and the caveats are in [docs/simulator/real-traces.md](docs/simulator/real-traces.md) and [docs/simulator/scenarios.md](docs/simulator/scenarios.md).

### Custom Configuration

```bash
# Use a custom JSON configuration
uv run python run_simulation.py --config scenarios/custom.json

# Run with a custom text payload
uv run python run_simulation.py --router epidemic --nodes 10 --payload-text "Hello DTN!"

# Run with a custom file payload (.txt, max 1MB)
uv run python run_simulation.py --router epidemic --nodes 10 --payload-file message.txt
```

---

## Web UI and PCAP Capture

### Web Dashboard Features

- **Network Graph**: D3.js visualization with 4 layout modes (force, circular, grid, tree)
- **Real-time Streaming**: WebSocket events during simulation
- **Event Filters**: Filter by CONTACT, CREATE, TRANSFER, DELIVER, EXPIRE, DROP, INTEGRITY
- **Node Inspector**: Click nodes to view RSA keys, CP-ABE attributes, bundle buffer
- **Bundle Inspector**: View path timeline, per-hop timing, plaintext/encrypted content
- **Metrics Panel**: Delivery ratio, latency chart, crypto overhead, hop distribution
- **Network Statistics**: Research-oriented stats (total bundles, transfers, unique pairs, integrity failures)
- **Responsive Layout**: Adapts from desktop to mobile

### REST API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/simulate` | Run a simulation and get results |
| `GET` | `/scenarios` | List available preset scenarios |
| `GET` | `/health` | Health check |
| `WebSocket` | `/ws/live` | Real-time event streaming |

#### POST /simulate

```bash
curl -X POST http://localhost:8000/simulate \
  -H "Content-Type: application/json" \
  -d '{
    "router": "epidemic",
    "nodes": 10,
    "duration": 3600,
    "scenario": "disaster",
    "seed": 42,
    "message_rate": 1.0,
    "enable_pcap": false,
    "payload_text": "Hello DTN!"
  }'
```

#### WebSocket /ws/live

```javascript
const ws = new WebSocket("ws://localhost:8000/ws/live");
ws.onopen = () => {
    ws.send(JSON.stringify({
        router: "prophet",
        nodes: 15,
        duration: 1800,
        scenario: "military"
    }));
};
ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    // data.type: "CONTACT_START", "BUNDLE_TRANSFER", "DELIVER", "FINAL_RESULT", etc.
    console.log(data);
};
```

### Wireshark / PCAP Bundle Protocol Capture

The simulator generates Wireshark-readable PCAP files containing BPv7 (Bundle Protocol version 7) encoded frames per RFC 9171.

#### Generating a PCAP file

```bash
uv run python run_simulation.py --router epidemic --nodes 10 --pcap
# Output: results/bundles_epidemic.pcap
```

#### Real-time Wireshark Capture

```bash
uv run python run_simulation.py --router epidemic --nodes 10 --pcap --live-udp
# In Wireshark: capture on loopback interface, filter: udp.port == 4556
```

#### Viewing in Wireshark

1. Open the `.pcap` file in Wireshark
2. Right-click any UDP packet -> **Decode As** -> select **BPv7**
3. Expand the **"Bundle Protocol Version 7"** tree to inspect bundle fields
4. Each frame represents one bundle transfer between nodes

---

## API Reference

### `dtn_crypto.utils`

| Function | Parameters | Returns | Description |
|---|---|---|---|
| `generate_rsa_keypair` | `key_size: int = 2048` | `tuple[RSAPrivateKey, RSAPublicKey]` | Generate RSA key pair (min 2048-bit) |
| `generate_aes_key` | `key_size: int = 256` | `bytes` | Generate random AES key (128/192/256-bit) |
| `serialize_private_key` | `private_key, password=None` | `bytes` | Serialize RSA private key to PEM |
| `serialize_public_key` | `public_key` | `bytes` | Serialize RSA public key to PEM |
| `bytes_to_base64` | `data: bytes` | `str` | Encode bytes to URL-safe base64 |
| `base64_to_bytes` | `data: str` | `bytes` | Decode URL-safe base64 to bytes |

### `dtn_crypto.rsa_aes`

| Function / Class | Parameters | Returns | Description |
|---|---|---|---|
| `hybrid_encrypt` | `plaintext, public_key, aad=None` | `HybridCiphertext` | RSA-AES hybrid encryption |
| `hybrid_decrypt` | `hybrid_ct, private_key` | `bytes` | RSA-AES hybrid decryption |

### `dtn_crypto.cpabe`

| Function / Class | Parameters | Returns | Description |
|---|---|---|---|
| `CPABEService.setup` | `key_id=None` | `tuple[MasterKey, PublicParams]` | Initialize CP-ABE system |
| `CPABEService.keygen` | `master_key, public_params, attributes` | `UserKey` | Generate user key for attributes |
| `CPABEService.encrypt` | `plaintext, public_params, policy` | `Ciphertext` | Encrypt under access policy |
| `CPABEService.decrypt` | `ct, user_key, public_params` | `bytes` | Decrypt with attribute-based key |
| `Policy` | `policy_string: str` | -- | Access policy expression |
| `PolicyAttributeMatcher.evaluate` | `policy, attributes` | `bool` | Check if attributes satisfy policy |

### `dtn_crypto.bundle`

| Function / Class | Parameters | Returns | Description |
|---|---|---|---|
| `BundleBuilder.create_secure_bundle` | `payload, source, destination, dest_public_key, policy` | `SecureBundle` | Create dual-layer encrypted bundle |
| `SecureBundle.decrypt_payload` | `rsa_priv, cpabe_key, params, service, source_public_key` | `bytes` | Verify the source signature, decrypt both layers (`source_public_key=None` skips verification on purpose) |
| `BundleAuthenticationError` | -- | -- | Raised when the signature or the AES-GCM header/ciphertext authentication fails |

---

## Running Tests

```bash
# Run all tests
uv run pytest

# Run with coverage
uv run pytest --cov=dtn_crypto --cov-report=term-missing

# Run specific test modules
uv run pytest tests/test_rsa_aes.py -v
uv run pytest tests/test_cpabe.py -v
uv run pytest tests/test_bundle.py -v
uv run pytest tests/test_pcap.py -v
uv run pytest tests/test_api.py -v

# Lint with ruff
uv run ruff check api/ simulator/ dtn_crypto/
```

### Test Coverage

The suite covers the cryptography library, the simulator and the API; coverage is measured over `dtn_crypto`, `simulator` and `api` with an 80% gate (about 92% at the time of writing). Run `pytest --collect-only -q` for the current number of tests. Tests that need the real SocioPatterns datasets are skipped unless you have fetched them (`python scripts/fetch_real_traces.py`).

---|---|---|
| `dtn_crypto` | 60 | RSA-AES, CP-ABE, bundles, SHA-256 integrity |
| `simulator/pcap_logger` | 19 | PCAP + BPv7 encoding |
| `api/` | 23 | REST + WebSocket + payload/integrity |
| **Total** | **129** | |

---

## Project Structure

```
dtn-crypto/
+-- dtn_crypto/              # Cryptography library
|   +-- __init__.py          # Public API
|   +-- utils.py             # Key generation, PEM serialization
|   +-- rsa_aes.py           # RSA-OAEP + AES-256-GCM hybrid encryption
|   +-- cpabe.py             # CP-ABE: policy parser, simulated backend, backend selection
|   +-- cpabe_bsw07.py       # Real BSW07 CP-ABE (BLS12-381 / BN254, via py_ecc)
|   +-- bundle.py            # Dual-layer encrypted, authenticated DTN bundles
+-- simulator/               # DTN network simulator
|   +-- models.py            # Node, SimBundle, ContactEvent, SimEvent
|   +-- engine.py            # Discrete-event simulation engine
|   +-- crypto_layer.py      # Crypto integration (sign, encrypt, verify, decrypt)
|   +-- attacks.py           # Attacker model (blackhole, tamper, forge, insider)
|   +-- batch.py             # Repeated runs, confidence intervals, paired seeds
|   +-- traces.py            # Contact-trace import (ONE, CSV, table, snapshots)
|   +-- metrics.py           # Metrics collection + JSON/CSV export
|   +-- scenarios.py         # Preset scenarios, contact plans
|   +-- pcap_logger.py       # BPv7 PCAP writer for Wireshark
|   +-- routers/
|       +-- base.py          # Abstract router interface
|       +-- epidemic.py      # Epidemic routing (flood)
|       +-- prophet.py       # PRoPHET routing (probabilistic)
|       +-- spray.py         # Spray-and-Wait (binary mode)
+-- api/                     # FastAPI backend
|   +-- app.py               # App, CORS, security headers, SPA serving
|   +-- router.py            # Route definitions (REST + WebSocket)
|   +-- simulator.py         # Async simulation wrapper
|   +-- schemas.py           # Pydantic request/response models
|   +-- config.py            # Limits and settings
|   +-- scenarios.py         # Scenario info wrapper
+-- frontend/                # React + TypeScript SPA (Vite)
|   +-- src/
|   |   +-- App.tsx          # Main app (layout, graph state)
|   |   +-- types/index.ts   # TypeScript interfaces
|   |   +-- api/client.ts    # REST + WebSocket client
|   |   +-- hooks/           # useSimulation (state, WS/REST), useReplay (replay bar)
|   |   +-- components/      # Sidebar, NetworkGraph, MetricsPanel, NodeInspector,
|   |   |                    # BundleInspector, ReplayBar, SummaryBar, EventLog, ...
|   |   +-- components/charts/  # Delivery gauge, latency, crypto, status, hop charts
|   |   +-- __tests__/       # Vitest unit tests
|   +-- dist/                # Built output (served by FastAPI)
|   +-- package.json
|   +-- vite.config.ts
+-- tests/                   # pytest suite (run `pytest --collect-only -q` for the count)
|   +-- test_rsa_aes.py, test_cpabe.py, test_cpabe_bsw07.py   # crypto
|   +-- test_bundle.py, test_bundle_auth.py                   # bundles, signatures
|   +-- test_simulator.py, test_attacks.py, test_batch.py     # simulator
|   +-- test_traces.py, test_real_traces.py                   # trace import (real data optional)
|   +-- test_engine_integrity.py, test_pcap.py, test_api.py
+-- scripts/fetch_real_traces.py   # Downloads the SocioPatterns datasets into data/
+-- scenarios/               # Example scenario, contact plan and trace files
+-- docs/                    # MkDocs site
+-- run_simulation.py        # CLI entry point
+-- pyproject.toml           # Hatchling build
+-- Dockerfile               # Multi-stage production build
+-- docker-compose.yml       # Production + dev services
+-- uv.lock                  # Dependency lockfile
```

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated allowed origins for CORS and WebSocket connections (the server's own origin is always allowed) |
| `MAX_CONCURRENT_SIMULATIONS` | `2` | Simulations run in parallel; further requests get HTTP 429 / a "busy" WebSocket error |
| `DTN_RESULTS_DIR` | `./results` | Parent directory for per-run output (PCAP files are kept in `run-<id>/`) |
| `HOST` | `127.0.0.1` | Server bind address |
| `PORT` | `8000` | Server port |

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for detailed guidelines on:

- Setting up the development environment
- Code style (ruff, type hints, Google-style docstrings)
- Running tests and coverage
- Submitting pull requests

---

## Acknowledgements

The D4 final project this work grew out of was supervised by Prof. Amang Sudarsono and Prof. Mieke Yuliana. Prof. Amang's research on attribute-based encryption in delay-tolerant networks is cited in [docs/references.md](docs/references.md). The real contact traces used in the evaluation come from the [SocioPatterns](https://www.sociopatterns.org) collaboration.

---

## License

Copyright (c) 2024-2026 Arasy Dafa Sulistya Kurniawan. **All rights reserved.** This is proprietary software originating from academic (D4) research; no permission is granted to use, copy, modify or distribute it without the copyright holder's written consent. The source is publicly readable, but this is **not** open-source software. See [LICENSE](LICENSE) for details.

---

## Citation

If you use dtn-crypto in academic research, please cite:

```bibtex
@software{dtn_crypto,
  title     = {dtn-crypto: Hybrid RSA-AES + CP-ABE Encryption for Delay-Tolerant Networks},
  author    = {Arasy Dafa Sulistya Kurniawan},
  year      = {2026},
  url       = {https://github.com/arasydafa/dtn-crypto},
  note      = {All rights reserved},
  keywords  = {DTN, cryptography, RSA, AES, CP-ABE, delay-tolerant networks, bundle protocol},
  abstract  = {A Python library providing layered cryptographic protection for
               DTN bundle payloads using hybrid RSA-AES encryption for
               confidentiality and CP-ABE for fine-grained attribute-based
               access control in disconnected, multi-hop network environments,
               along with a network simulator and real-time web dashboard.}
}
```

---

## References and Third-Party Notices

The algorithms and data behind this project, with verified citations, are listed in [docs/references.md](docs/references.md). Open-source components and the SocioPatterns datasets (not redistributed here) are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). GitHub's "Cite this repository" button reads [CITATION.cff](CITATION.cff).
