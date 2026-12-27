# Changelog

All notable changes to the DTN Crypto Simulator project.

## [Unreleased]

### Changed
- **`cgr` is now single-copy** (the holder drops a bundle once the next hop accepted it, as CGR does) and a lot faster on dense traces (bounded search, cached routes; a 30,000 s primary-school run went from over 100 s to about 20 s). Results on the small Mars plan are unchanged; on the conference trace with 20 % tampering relays it delivered about 30-34 % against about 19-20 % when it kept every copy, with 11 k instead of 28 k transfers. It is an oracle (it knows all future contacts), so treat it as a reference

### Added
- Relay-side signature checks evaluated on two real traces (conference, workplace; tamper 20 %): equal or higher delivery and fewer transfers for every router, but a much smaller effect than in the synthetic scenario; see `docs/simulator/attacks.md`
- `cgr` router now models transmission time, contact capacity and the queue ahead on each contact (urgent bundles first, reservations released when a transfer is refused); still not the CCSDS specification
- Group bundles can also be carried by Spray-and-Wait (a limited number of copies, no direct-delivery phase); PRoPHET and CGR still refuse them
- **Cryptography in simulated time** (opt-in `--crypto-cpu-slowdown F`, API `crypto_cpu_slowdown`, UI field): fixed reference encrypt/decrypt times per CP-ABE backend, scaled by F, delay when a new bundle can be forwarded and when a delivery completes. Off by default, results unchanged when off. See `docs/simulator/cli.md`

## [0.4.0] - 2026-12-27

### Changed
- **Web UI results no longer contradict themselves**: bundles the CP-ABE policy withheld are shown as "unreadable (policy)" *under* Delivered (they are part of it), a Readable chip shows the share the destinations could actually read, the bundle inspector no longer prints the plaintext of a bundle its destination could not read, and the "Overhead" chip is now "Copies/delivery"
- Settings the server would reject are flagged next to the control before Run (real CP-ABE limits with an "Apply limits" button; CGR without a contact plan)
- Fixed a layout bug that made the page taller than the window and scroll the top bar away; Ctrl+R / Ctrl+S no longer fire while typing in a field

### Added
- Group bundles can also be carried by Spray-and-Wait (a limited number of copies, no direct-delivery phase); PRoPHET and CGR still refuse them
- Web UI: replay is a time slider (Space plays/pauses, Home/End jump) and the charts, gauge and event log follow the replay position instead of showing the end state; clicking an event-log row opens its bundle; the latency chart is plotted against simulated delivery time; graph nodes can be focused with Tab and opened with Enter
- Web UI: compromised nodes are drawn with a red ring on the graph, the status line shows the share of simulated time elapsed while a run streams, and the Run button becomes Cancel while running
- **Web UI: run history and baseline comparison.** The last 8 runs are kept; pin one and every later run shows its differences (ratio, readable share, latency, copies per delivery). The results bar says which settings produced the numbers and dims them when the sidebar has changed since. New Random seed field
- **Group bundles** (`BundleBuilder.create_group_bundle`, `--group-bundles`, API `group_bundles`): CP-ABE only, addressed to everyone whose attributes satisfy a policy; mandatory signature, signed `mode` flag, separate `metrics.group` reach family, epidemic router only. See `docs/crypto/bundles.md`
- API: `policy_denied` per bundle and `attack` per node in the result; web UI: a "Relays verify signatures" option with a "Stopped at relay" chip, and a "Compromised" badge in the node inspector
- **Optional relay-side signature checks** (`--relay-verify`, API `relay_verify`): honest nodes refuse modified or forged copies on receipt instead of leaving it to the destination; new `relay_rejected`, `tamper_stopped_at_relay`, `forged_stopped_at_relay`, `relay_false_positive` counters and `RELAY_REJECT` events. Off by default, results unchanged when off
- `--workers N` (and `run_batch(workers=N)`) runs batch simulations in parallel processes with identical results

## [0.3.0] - 2026-12-26

### Added
- **Contact plans and the `cgr` router in the API and web UI**: `contact_plan` in `POST /simulate` (validated, 422 on bad node ids or windows), a Contact plan section in the sidebar (paste JSON, including the output of `make_orbital_plan.py`)
- **Orbital contact plans** (`simulator/orbits.py`, `scripts/make_orbital_plan.py`): a Mars relay plan computed from simplified circular orbits (rover passes, planet occultation, solar conjunction, Earth-Mars light time as per-contact delay), and a small contact-plan router `cgr` (earliest arrival, not the CCSDS CGR specification). See `docs/simulator/orbital-plans.md`
- **Compact binary CP-ABE ciphertext** (`CPABECiphertext.to_bytes()/from_bytes()`): about 40% smaller than the JSON form inside the encrypted layer (bundles about 860 B instead of 950 B for a short message); the JSON form is still accepted when reading
- References page with verified citations (`docs/references.md`), `THIRD_PARTY_NOTICES.md` and `CITATION.cff`
- **Five real datasets supported and evaluated** (SocioPatterns conference, hospital, office, primary school, high school): labelled-column slot files are auto-detected, `.zip` archives are read, `scripts/fetch_real_traces.py` fetches all of them, and `docs/simulator/real-traces.md` reports paired results and caveats (the best router differs between traces)
- **Real-data trace support**: new `snapshots` trace format (SocioPatterns `t a b` slot files, consecutive slots merged), gzip input, `--trace-resolution`, `scripts/fetch_real_traces.py` and real-data tests (skipped unless the dataset is fetched). Parsing the real Hypertext 2009 dataset exposed that the earlier formats rejected it entirely
- **BLS12-381 for the real CP-ABE backend** (default `bsw07`; `bsw07-bn254` keeps the old curve): G1 subgroup checks and cofactor clearing, a curve id byte on all serialized material, selectable in the CLI, API and UI next to the fast research simulation
- Tidier charts panel: the delivery ratio is a ring gauge with a delivered/in-transit/expired/dropped breakdown, all chart cards share one height (the 3-column layout never applied because of a stray `}` in the class name), Network Statistics is compact, and the graph refits when its canvas is resized
- README demo: replay GIF and dark/light screenshots (`docs/assets/`)
- **Responsive UI**: below 768 px the sidebar is a drawer (closed by default, closes on Run), the header collapses to icons, the results strip scrolls horizontally under the toolbar, and the legend/speed selector are hidden; checked at 390 px and 768 px
- **Node inspector is a docked side panel** (like the bundle inspector) instead of a blocking modal, so other nodes stay clickable
- **UI/UX overhaul**: replay bar (play/pause, scrub, speed) to step through a finished run on the graph; always-visible results strip with security outcomes (tampering caught, forgeries rejected, policy breaches); scenarios first in the sidebar with payload/presets collapsed; graph auto-fits the canvas; readable role rings on the dark theme; first-run empty state; clearer event-log filters. Frontend unit tests (vitest) in CI
- **Web UI controls** for the CP-ABE backend and simulated attacks (with a compromised-node slider), an Attack Activity panel, and ATTACK_* / rejection events in the event log
- **Contact-trace import** (`--contact-trace`, ONE/CSV/table formats, `--trace-format`, `--trace-time-scale`) with a synthetic sample trace
- **Attack simulation** (`--attack blackhole|tamper|forge|insider`, API `attack`/`attacker_fraction`): compromised-node behaviours with ground-truth detection metrics (`metrics.attacks`), reported in batch tables
- **Authenticated bundles**: the immutable header is bound to the outer ciphertext as AEAD associated data and the source signs header + ciphertext (RSA-PSS); destinations verify the claimed source. New `BundleAuthenticationError`/`BundlePolicyError`
- **Real CP-ABE backend** (`bsw07`): Bethencourt-Sahai-Waters on **BLS12-381 (~120-bit)** by default, or on the legacy BN254 curve (~100-bit) as `bsw07-bn254`, via the optional `abe` extra, selectable with `get_cpabe_service("bsw07")`, `--cpabe-backend` and the API's `cpabe_backend` field; cryptographically enforced and collusion-resistant (research-grade, slow). The default backend remains the fast, non-secure stand-in
- Contact plans (`--contact-plan`, per-contact `bandwidth_bps`/`delay_s`) and a scenario-level `propagation_delay_s` (20 s in `deepspace`)
- BPv7 bundle fragmentation in PCAP captures for payloads over 60 kB
- `--runs N` batch mode: repeat over consecutive seeds and report mean ± 95% CI per router (paired seeds), with per-run and summary CSV export
- `MAX_CONCURRENT_SIMULATIONS` and `DTN_RESULTS_DIR` settings; WebSocket origin check
- Simulator invariant tests (`tests/test_simulator.py`)

### Changed
- Performance: node buffers are indexed by bundle id (about 5x faster runs), batches share RSA keys between runs (about a third less time), JSON export is about 20x faster, and the charts panel loads on demand (first bundle 539 kB to 327 kB)
- **Continuous forwarding**: bundles created or received while a contact is up are forwarded immediately (previously they waited for the next contact start). In-flight copies are tracked to avoid duplicate sends, and PRoPHET gains a `plan()` step that does not re-update predictabilities. On the preset scenarios average latency drops by roughly 40-50% and delivery ratio rises slightly
- **Simulation results change** (more faithful): a contact now carries at most bandwidth × duration bytes per direction, `max_hop_count` is enforced, delivered bundles are evicted from the destination and never accepted twice, expiry purges every node's copy, and Spray-and-Wait tokens are only spent on successful transfers
- Bundle ids are deterministic per run (same seed, same ids)
- Each API run writes to its own directory; `pcap_file` is the real path
- CP-ABE is documented as a simulation-only stand-in

### Fixed
- **PCAP bundles are more faithful BPv7**: one bundle keeps its creation timestamp and sequence number across hops (it used to look like a new bundle on every hop), the creation time is the bundle's and not the hop's, timestamps follow simulated time instead of the wall clock (captures reproduce), the primary block carries a valid CRC-16, and the bundle id travels in a private-use extension block instead of being prepended to the payload text
- **A malformed policy could be accepted by the simulated CP-ABE backend**: `role:a OR OR role:b` evaluated as `role:a OR role:b` (empty parts were dropped, and evaluation stopped at the first satisfied alternative before reaching the bad part). Both policy parsers are now cross-checked by tests on 400 random policies
- Bundle size on the link is now computed from raw field bytes (`SecureBundle.wire_size()`, header and signature included, duplicate AAD excluded) instead of the length of a JSON text
- Result exports (JSON, CSV, API, CLI) name the CP-ABE backend and flag the insecure simulated one; `--prophet-aging-interval` exposes PRoPHET's ageing step; mypy runs in CI
- **Scenario docs described features that do not exist** (scheduled orbital windows, default routers per scenario, jamming). They now describe what the presets do: random contacts, a 20 s stand-in delay for Deep Space, and the CP-ABE policy of each. Added an illustrative Earth-Mars contact plan (`scenarios/deep_space_mars_example.json`, 12-minute delay) with a test
- **Delivery ratios were understated**: a bundle that reached its destination but whose CP-ABE policy the destination did not satisfy was counted as undelivered (13 of 63 military and 10 of 63 disaster bundles in the default presets). It now counts as delivered and is reported separately (`policy_denied_bundles`, `readable_ratio`). Absolute ratios rise (conference trace: Epidemic 0.055 to 0.087, PRoPHET 0.143 to 0.235, Spray-and-Wait 0.227 to 0.353); the ranking of the routers on all five real traces is unchanged, and the tables in `docs/simulator/real-traces.md` were regenerated
- Housekeeping: GitHub URLs pointed at the wrong organisation; test counts and the project tree in the docs were stale; coverage and the 80% gate now cover `simulator/` and `api/` as well as `dtn_crypto/`; removed an unused root `index.html` (a 976-line page that loaded scripts from a CDN) and unused Vite template assets
- **Header authentication could be downgraded** through the library: `decrypt_payload` skipped the AES-GCM header binding whenever the bundle's own `authenticated` flag said so, so a relay could flip the flag and edit the source or TTL. The header is now always recomputed and bound, and the flag is never trusted. Bundles created without header binding are rejected
- `decrypt_payload` now **requires** `source_public_key` (pass `None` to skip source authentication on purpose); omitting it raises `TypeError` instead of silently skipping the signature check. In the simulator, a bundle naming an unknown source is refused instead of decrypted unverified
- `payload_hash` was an unkeyed SHA-256 of the **plaintext** in clear metadata, which let anyone confirm a guessed message. It is now a fingerprint of the encrypted payload (display only); integrity comes from AES-GCM and the signature
- `bundle_drop_rate` could exceed 1: a bundle dropped at its source was also counted as expired. Outcomes are now exclusive (delivery ratio was never affected)
- Charts used dark-theme colours on the light theme (heavy black grid lines) and now follow the theme
- d3-zoom exceptions (`Could not resolve relative length`) when the graph was fitted while the SVG had no layout
- Frontend builds from a clean checkout: `@omega-os/ui` is vendored (`frontend/vendor/`) instead of pointing at a sibling folder, so `npm ci`, the Docker image and CI work; the 24 `no-explicit-any` lint errors in the graph are fixed and a frontend CI job lints and builds
- Re-offering of rejected or swallowed bundles: a destination that discards a forged/tampered copy, or a blackhole that swallowed one, was offered the same bundle again and again during a contact (175k events for a 10-node run); nodes now remember refused (bundle, sender) pairs and swallowed bundles
- `publish.yml` no longer publishes to PyPI on tags (the project is proprietary); it is manual and needs a typed confirmation
- PCAP captures carried plaintext for encrypted bundles, and a payload over ~64 kB crashed the run
- Transfers were stamped at contact start; they are now stamped when the bundle arrives (transmission time + propagation delay)
- WebSocket handler hanging when a simulation raised; frontend stuck in "running" after a dropped connection
- `integrity_failures` metric always 0
- Docker build (tracked `uv.lock`, no editable project install); hard-coded `localhost:8000` API URL

## [0.2.0] - 2026-08-24

### Added
- Node inspector modal with 4 tabs (Overview, Buffer, Routing, Contacts)
- Real-time node state streaming via NODE_UPDATE WebSocket events
- Bundle priority support (Bulk/Normal/Expedited/Critical) with priority-based buffer replacement
- Role-based node classification from CP-ABE attributes
- PRoPHET predictability visualization in routing tab
- Spray-and-Wait token distribution view
- Contact timeline visualization
- Enhanced tooltip with live forwarded/dropped counts
- Buffer inspection with bundle details
- MkDocs documentation site with Material theme
- CONTRIBUTING.md guide
- Comprehensive JSDoc for all TypeScript exports

### Changed
- Node click now opens full-screen modal instead of right-side panel
- Bundle inspector shows priority badge and remaining hops
- Sidebar includes priority selector dropdown
- WebSocket event list expanded to include NODE_UPDATE

### Fixed
- Bundle priority field missing from API response
- Remaining hops not tracked in bundle details

## [0.1.0] - 2026-08-01

### Added
- Hybrid RSA-AES + CP-ABE encryption library
- DTN network simulator with 3 routing algorithms
- 3 preset scenarios (deep space, disaster, military)
- FastAPI backend with REST and WebSocket endpoints
- React + TypeScript web dashboard with D3.js visualization
- BPv7 PCAP capture for Wireshark
- SHA-256 bundle integrity verification
- Transmission timing simulation
- Custom payload support (text and file upload)
- Bundle path visualization and timing waterfall
- Crypto key management panel
