# Threat Model and Attack Simulation

The simulator can compromise a fraction of the nodes and measure how the protocol's cryptography copes. This turns the project from "encryption works" into "this is what an adversary gets, and what we detect".

## Threat model

A compromised node holds only its **own legitimate keys** (its RSA key pair and its CP-ABE attribute key), follows the contact schedule, and deviates from the protocol as below. It cannot break the primitives. The question is what the design lets it get away with.

| Attack | Behaviour | Expected outcome |
|---|---|---|
| `blackhole` | Accepts bundles it relays, then discards them | Not detectable cryptographically; shows up as lost deliveries (availability) |
| `tamper` | Modifies relayed bundles: flips a ciphertext bit, extends the TTL, or redirects the destination | Always detected at the destination (`tamper_undetected` must be 0) |
| `forge` | Injects bundles claiming another node as the source, encrypted to a real destination | Always rejected by the source signature (`forged_accepted` must be 0) |
| `insider` | A destination whose CP-ABE policy denies it tries to read the bundle anyway | **Succeeds** against the simulated CP-ABE stand-in, **fails** against real `bsw07` |

## What authenticates what

* **Confidentiality** of the payload: RSA-OAEP + AES-256-GCM to the destination, then CP-ABE for the access policy.
* **Header integrity**: the immutable header (bundle id, source, destination, creation time, TTL, priority, maximum hops; *not* the hop count) is bound to the outer ciphertext as AEAD associated data, so a relay cannot change it undetected.
* **Source authentication**: the source signs the header and a digest of the ciphertext with RSA-PSS (SHA-256). RSA encryption alone does not authenticate the sender, since anyone can encrypt to a public key. The destination verifies the signature against the claimed source's public key.

This is the RSA-signature analogue of BPSec's integrity service (RFC 9172). The BPSec default context (RFC 9173, BIB-HMAC-SHA2) needs a pre-shared key per pair, which does not fit a network where every node has a PKI key pair.

Not covered: replay of already-delivered bundles is blocked at the destination by remembering delivered ids, but there is no freshness guarantee beyond the TTL; by default relays do not verify signatures (only destinations do), so tampered bundles still consume bandwidth until they reach their destination (see *Relay verification* below); traffic analysis (the clear header reveals source, destination and size).

## Running it

```bash
python run_simulation.py --nodes 20 --duration 3600 --message-rate 2 --attack tamper --attacker-fraction 0.25
python run_simulation.py --compare --runs 10 --attack forge        # mean ± 95% CI per router
python run_simulation.py --attack insider --cpabe-backend bsw07   # real CP-ABE resists the insider
```

The API accepts `attack` (`blackhole|tamper|forge|insider`) and `attacker_fraction` (0 to 0.5) in `SimulationConfig`; the results appear in `metrics.attacks`.

## Relay verification (optional)

With `--relay-verify` (API `relay_verify`, engine `relay_verify=True`) every honest node checks the source signature of each copy when it receives it and refuses copies that fail: modified ones, forgeries, bundles from an unknown source, unsigned bundles. A relay cannot read the payload, but the signature covers the header and the ciphertext, so it can tell. Compromised nodes never verify. It costs one RSA-PSS verification per receipt, which the simulator does not charge to simulated time. It is *not* BPSec: BPSec defines its own block types and security contexts, and this is only a signature check by this project's own format.

Why it matters: a tampered copy that reaches the destination is rejected there, but on the way it took bandwidth and buffer space, and in the destination's buffer it competed with the genuine copy. In a 30-node run with 20% tampering relays and Epidemic routing (seed 4), delivery went from 55.8% without relay checks to 98.2% with them. With the flag off, results are identical to earlier versions.

### On real contact traces

The 55.8 % to 98.2 % figure above is from a synthetic scenario and is the favourable end. On two real SocioPatterns traces, with 20 % of the nodes tampering (`--attack tamper --attacker-fraction 0.2`), `--relay-verify` helps less, and never hurt:

| Trace (seeds) | Router | Delivered, destination only | Delivered, relays verify | Transfers (off → on) |
|---|---|---|---|---|
| Conference, 3 | Epidemic | 6.2 % | 8.6 % | 34,414 → 33,811 |
| | PRoPHET | 18.7 % | 22.5 % | 25,843 → 24,492 |
| | Spray-and-Wait | 28.6 % | 29.8 % | 14,460 → 13,980 |
| Workplace, 2 | Epidemic | 3.0 % | 3.7 % | 14,898 → 14,020 |
| | PRoPHET | 3.2 % | 3.2 % | 714 → 675 |
| | Spray-and-Wait | 4.3 % | 4.4 % | 8,042 → 7,654 |

Read it with care: only 2 to 3 seeds, so the confidence intervals are wide and several of the differences (Spray-and-Wait, PRoPHET on the workplace) are inside them. The consistent part is the direction: delivery equal or higher and fewer transfers for every router and trace, and no genuine copy was ever refused (`relay_false_positive` stayed 0). The effect is small because, on these sparse proximity traces, the number of contacts, not buffer space, limits delivery. The `cgr` router is left out: it was measured before it started forwarding a single copy (see Routing), so its numbers no longer describe the current code. The other three datasets were not run: with tampering their batches took hours (the primary-school run was stopped after 3.5 hours), which is itself a cost of simulating many forged copies.

## Metrics (`metrics.attacks`, and extra columns in batch tables)

| Counter | Meaning |
|---|---|
| `blackhole` | Bundles silently dropped by a blackhole node |
| `tamper`, `tampered_bundles` | Tampering actions; distinct (bundle, tampering node) pairs |
| `tamper_detected` | Tampered (bundle, node) pairs rejected at a destination |
| `tamper_undetected` | Tampered bundles that were *delivered* (should be 0) |
| `forge`, `forged_detected` | Forged bundles injected; rejected (each counted once) |
| `forged_accepted` | Forgeries that passed verification (should be 0) |
| `insider_attempts`, `breach` | Policy-denied bundles an insider tried to read; how many it read |
| `relay_rejected` | Copies refused by a node's signature check (`--relay-verify`) |
| `tamper_stopped_at_relay`, `forged_stopped_at_relay` | Distinct tampered (bundle, node) pairs / forged bundles refused at a relay |
| `relay_false_positive` | Genuine copies refused at a relay (should be 0) |
| `auth_false_positive` | Authentication failures with no attack behind them (should be 0) |

Attack events appear in the event log as `ATTACK_BLACKHOLE`, `ATTACK_TAMPER`, `ATTACK_FORGE` and `ATTACK_BREACH`; failed verifications at a destination as `INTEGRITY_FAIL` with reason `authentication_fail`, and refusals at a relay as `RELAY_REJECT`.
