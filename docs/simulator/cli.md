# CLI Usage

## Basic Commands

```bash
# Run single simulation with Epidemic routing
python run_simulation.py --router epidemic --nodes 10 --duration 3600

# Run with PRoPHET routing in deep space scenario
python run_simulation.py --router prophet --scenario deepspace --nodes 20

# Spray-and-Wait with military scenario
python run_simulation.py --router spray --scenario military --nodes 15

# Compare all 3 routers side by side
python run_simulation.py --compare --scenario disaster --nodes 15
```

## Custom Configuration

```bash
# Use a custom JSON configuration
python run_simulation.py --config scenarios/custom.json
```

## PCAP Capture

```bash
# Enable PCAP capture for Wireshark
python run_simulation.py --router epidemic --nodes 10 --pcap

# Enable live UDP for real-time Wireshark capture
python run_simulation.py --router epidemic --nodes 10 --pcap --live-udp
```

## Custom Payloads

```bash
# Run with a custom text payload
python run_simulation.py --router epidemic --nodes 10 --payload-text "Hello DTN!"

# Run with a custom file payload (.txt, max 1MB)
python run_simulation.py --router epidemic --nodes 10 --payload-file message.txt
```

## CLI Flags

| Flag | Type | Default | Description |
|---|---|---|---|
| `--router` | string | `epidemic` | Routing algorithm (epidemic, prophet, spray) |
| `--nodes` | int | `10` | Number of nodes |
| `--duration` | int | `3600` | Simulation duration in seconds |
| `--scenario` | string | `disaster` | Preset scenario |
| `--seed` | int | `42` | Random seed |
| `--compare` | flag | `false` | Compare all routers side by side |
| `--pcap` | flag | `false` | Generate PCAP file |
| `--live-udp` | flag | `false` | Enable live UDP packets |
| `--payload-text` | string | `""` | Custom payload text |
| `--payload-file` | string | `""` | Custom payload file path |
| `--config` | string | `""` | Custom JSON config file |
| `--crypto-cpu-slowdown` | float | `0` | Charge simulated time for encrypting and decrypting (see below); 0 = free |

## Cryptography in simulated time

By default cryptography costs nothing in simulated time: a bundle can be forwarded the instant it is created and counts as received the instant it arrives. `--crypto-cpu-slowdown F` (API `crypto_cpu_slowdown`) charges a fixed time instead: a new bundle can be forwarded only after its encryption time, and a delivery (or, for group bundles, a read) completes after the decryption time, which therefore shows up in the latency.

The reference times are in `simulator/crypto_cost.py`, measured once with this library on a laptop (one 38-byte message, a two-attribute policy, pure-Python `py_ecc` for the real backends):

| Backend | Encrypt | Decrypt |
|---|---|---|
| `simulated` | 0.4 ms | 0.4 ms |
| `bsw07` (BLS12-381) | 85 ms | 380 ms |
| `bsw07-bn254` | 55 ms | 575 ms |

`F` multiplies them, so `F = 1` is that laptop and `F = 50` a processor 50 times slower (a flight computer can easily be 10 to 100 times slower). Fixed values rather than each run's measured time keep simulations reproducible. Example, 8 nodes, 900 s, real BSW07, seed 3: average latency 67.3 s with `F = 0`, 67.7 s with `F = 1` and 86.3 s with `F = 50`. Encryption mostly hides in the wait for the next contact; decryption is always on the path to the result.
