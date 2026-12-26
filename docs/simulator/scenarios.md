# Scenarios

The simulator includes three presets. They differ in bandwidth, link delay, contact rate, node roles and the CP-ABE policy. **None of them is a model of a real deployment**: contacts in all three are random (probabilistic), not scheduled, and the node counts below are the dashboard's defaults.

## Scenario Comparison

| Scenario | Nodes | Bandwidth | One-way delay | Contacts | CP-ABE policy |
|---|---|---|---|---|---|
| **Disaster** | 10 | 100,000 bps | 0 | random | `role:receiver OR role:responder` |
| **Deep Space** | 8 | 1,000 bps | 20 s | random, sparse | `role:receiver OR role:relay` |
| **Military** | 12 | 50,000 bps | 0 | random | `role:receiver AND clearance:medium` |

## Disaster Recovery

Intermittent links between responders, base stations and volunteers, with a moderate contact rate.

## Deep Space

Low bandwidth (1 kbps), a long link delay and sparse contacts between a ground station, orbiters and rovers. The 20 s delay is a stand-in: real one-way light time is about 1.3 s to the Moon and 3 to 22 minutes to Mars, and real contacts are scheduled by orbital geometry, which this preset does not model. For realistic delays, drive the simulator with a **contact plan** that sets `delay_s` per contact; `scenarios/deep_space_mars_example.json` is an illustrative Earth-Mars relay (made-up windows, a 12-minute delay on the Mars-Earth leg). To get windows and light times computed from orbital geometry, and a plan-based router, see [Orbital Plans and CGR](orbital-plans.md).

## Military Tactical

Attribute-based access control: the policy needs a receiver with at least medium clearance, so some destinations cannot read what reaches them. Those bundles count as delivered and are reported separately as denied by policy. There is no jamming model; the attacker model (blackhole, tamper, forge, insider) is described in [Threat Model and Attacks](attacks.md).

## Contact plans and real traces

Instead of the random contact generator you can drive the simulator with scheduled contacts or a recorded trace.

**Contact plan** (`--contact-plan plan.json`): a list of `{node_a, node_b, start, end}` (or `time` + `duration`) with optional per-contact `bandwidth_bps` and `delay_s` (one-way propagation delay). Node ids are `node-0`…`node-<N-1>`.

**Contact trace** (`--contact-trace file`): imports recorded encounters.

| Format | Layout |
|---|---|
| `one` | `<time> CONN <host_a> <host_b> up\|down` (ONE connectivity events; other event types are ignored; links still up at the end are closed at the last event) |
| `csv` | With a header: columns `node_a`/`id1`, `node_b`/`id2`, `start`, `end` (optional `bandwidth_bps`, `delay_s`); without: `node_a,node_b,start,end` |
| `table` | `node_a node_b start end [ignored...]` separated by whitespace (Haggle/Infocom/CRAWDAD style) |
| `snapshots` | `t node_a node_b [extra...]`: the pair was in contact during the slot of `--trace-resolution` seconds (default 20) that ends at `t` (SocioPatterns style); consecutive slots of a pair are merged into one contact. Detected for 3-column files and for `t a b class_a class_b` files (a label in the fourth column); use `--trace-format snapshots` when the extra columns are numeric. `.gz` and `.zip` inputs are read directly |

Hosts are mapped to `node-0`… in sorted order, times are multiplied by `--trace-time-scale` (e.g. `0.001` for milliseconds) and shifted so the first contact starts at 0. Zero-length, inverted and self-contacts are skipped and counted. `--contact-trace` and `--contact-plan` are mutually exclusive, and the number of nodes comes from the trace.
