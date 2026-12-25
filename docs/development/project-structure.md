# Project Structure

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


## Module Relationships

```
dtn_crypto ←── simulator/crypto_layer.py ←── simulator/engine.py
                                              ↓
                                        api/simulator.py ←── api/router.py
                                              ↓
                                        frontend/src/hooks/useSimulation.ts
```
