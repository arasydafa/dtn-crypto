# Scenarios

The simulator includes three pre-configured scenarios modeling real-world DTN deployments.

## Scenario Comparison

| Scenario | Nodes | Bandwidth | Contact Pattern | Use Case |
|---|---|---|---|---|
| **Disaster** | 10 | 100,000 bps | Random mobility | Post-disaster mesh |
| **Deep Space** | 8 | 1,000 bps | Scheduled orbital | Interplanetary comms |
| **Military** | 12 | 50,000 bps | Formation-based | Tactical networks |

## Disaster Recovery

Simulates node failures, intermittent links, and priority message routing in environments where infrastructure is damaged or destroyed.

- **Bandwidth**: 100,000 bps
- **Contact pattern**: Random mobility-based
- **Default router**: Epidemic (maximum delivery probability)
- **Message rate**: High (1.0 msg/min)

## Deep Space

Models interplanetary communication with high delays (minutes to hours), rare contact opportunities between nodes, and critical data integrity requirements.

- **Bandwidth**: 1,000 bps
- **Contact pattern**: Scheduled orbital windows
- **Default router**: PRoPHET (leverages predictable orbital patterns)
- **Message rate**: Low (0.5 msg/min)

## Military Tactical

Enforces CP-ABE policy-based access control with attribute-based decryption rights. Supports secure multi-hop routing in contested environments.

- **Bandwidth**: 50,000 bps
- **Contact pattern**: Formation-based with jamming
- **Default router**: Spray-and-Wait (limits exposure)
- **Message rate**: Medium (0.8 msg/min)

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
