# PCAP Capture

The simulator generates Wireshark-readable PCAP files containing BPv7 (Bundle Protocol version 7) encoded frames per RFC 9171.

## Generating a PCAP File

```bash
# Via CLI
python run_simulation.py --router epidemic --nodes 10 --pcap

# Output: results/bundles.pcap
```

## Real-time Wireshark Capture

```bash
# Start simulation with live UDP packets
python run_simulation.py --router epidemic --nodes 10 --pcap --live-udp

# In Wireshark: capture on loopback interface, filter: udp.port == 4556
```

## Viewing in Wireshark

1. Open the generated `.pcap` file in Wireshark
2. Right-click any UDP packet → **Decode As** → select **BPv7**
   (or set UDP port 4556 to decode as BPv7 in Edit → Preferences → Protocols → BPv7)
3. Expand the **"Bundle Protocol Version 7"** tree to inspect:
   - Bundle version (7)
   - Bundle processing control flags
   - Source / Destination endpoint IDs (`dtn://nodeX/`)
   - Creation timestamp and sequence number
   - Bundle lifetime
   - Payload block content
4. Each frame represents one bundle transfer between nodes during the simulation

## PCAP Technical Details

| Property | Value |
|---|---|
| **Protocol** | BPv7 over UDP port 4556 |
| **Encoding** | CBOR (RFC 8949) as specified by RFC 9171 |
| **Frame structure** | Ethernet II → IPv4 → UDP → BPv7 CBOR bundle |
| **Node addressing** | Deterministic IP (10.0.X.X) and MAC mapping per node |
| **Endpoint IDs** | DTN scheme URIs (`dtn://node-X/`) |
| **Primary block** | CRC-16 X-25 (RFC 9171 CRC type 1), valid |
| **Bundle identity** | One bundle keeps one creation timestamp and sequence number on every hop |
| **Time** | Simulated time 0 is anchored at 2026-01-01T00:00:00Z; creation timestamps and packet times follow simulated time, so a capture is reproducible |
| **Simulator bundle id** | Carried in a private-use extension block (type 192); the payload is untouched |

## Enabling via Web UI

In the web dashboard, PCAP capture is controlled by the `enable_pcap` field in `SimulationConfig`. When enabled, the PCAP file path is returned in the `SimulationResult.pcap_file` field.

## What is captured

The capture shows what is on the wire: for encrypted bundles the BPv7 payload block carries the **ciphertext** (the serialized RSA-AES/CP-ABE envelope), never the plaintext. A UDP datagram holds at most 65,507 bytes, so payloads larger than 60,000 bytes are sent as **BPv7 bundle fragments** (RFC 9171, bundle-is-a-fragment flag, fragment offset and total application data unit length in the primary block), all sharing one creation timestamp and sequence number. One large transfer therefore appears as several packets.
