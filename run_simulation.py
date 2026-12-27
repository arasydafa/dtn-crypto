# run_simulation.py — CLI entry point for the DTN Crypto Simulator.
# Purpose: Provides command-line interface to run DTN simulations with
#          configurable routing algorithms, scenarios, and parameters.
# Dependencies: simulator, dtn_crypto
# Usage:
#   python run_simulation.py --router epidemic --nodes 10 --duration 3600
#   python run_simulation.py --scenario deepspace --compare
#   python run_simulation.py --config path/to/config.json

"""CLI entry point for the DTN Crypto Simulator.

Run DTN network simulations with hybrid RSA-AES + CP-ABE encryption
using interchangeable routing algorithms.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any

from simulator.batch import (
    export_batch_csv,
    format_batch_table,
    run_batch,
    summarize_batch,
)
from simulator.engine import SimulationEngine, create_router
from simulator.metrics import (
    SimulationMetrics,
    export_comparison_csv,
    print_comparison_table,
)
from simulator.scenarios import get_scenario_config, load_contact_plan, load_custom_config
from simulator.traces import load_contact_trace


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments.

    Args:
        argv: Argument list (defaults to sys.argv[1:]).

    Returns:
        Parsed arguments namespace.
    """
    parser = argparse.ArgumentParser(
        prog="run_simulation",
        description=(
            "DTN Crypto Simulator — Simulate Delay-Tolerant Network "
            "communication with hybrid RSA-AES + CP-ABE encryption."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python run_simulation.py --router epidemic --nodes 10 --duration 3600\n"
            "  python run_simulation.py --scenario deepspace --router prophet\n"
            "  python run_simulation.py --compare --scenario disaster --nodes 15\n"
            "  python run_simulation.py --config scenarios/custom.json\n"
        ),
    )

    parser.add_argument(
        "--router",
        type=str,
        choices=["epidemic", "prophet", "spray", "cgr"],
        default="epidemic",
        help=(
            "Routing algorithm to use (default: epidemic). cgr forwards along the "
            "earliest-arrival route of a contact plan and needs --contact-plan"
        ),
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Run batch simulations (--runs > 1 or --compare) in this many processes (default: 1)",
    )
    parser.add_argument(
        "--nodes",
        type=int,
        default=10,
        help="Number of network nodes (default: 10)",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=3600,
        help="Simulation duration in seconds (default: 3600)",
    )
    parser.add_argument(
        "--scenario",
        type=str,
        choices=["deepspace", "disaster", "military", "custom"],
        default="disaster",
        help="Preset scenario configuration (default: disaster)",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to custom JSON configuration file",
    )
    parser.add_argument(
        "--cpabe-backend",
        type=str,
        choices=["simulated", "bsw07", "bsw07-bn254"],
        default="simulated",
        help=(
            "CP-ABE implementation. 'simulated' (default) is a fast research stand-in that "
            "is NOT secure. 'bsw07' is real pairing-based CP-ABE on BLS12-381 (~120-bit) and "
            "'bsw07-bn254' the same scheme on the legacy BN254 curve (~100-bit); the real "
            "ones need 'pip install dtn-crypto[abe]' and take ~0.5 s per decryption, so "
            "use small runs"
        ),
    )
    parser.add_argument(
        "--contact-trace",
        type=str,
        default=None,
        help=(
            "Real contact trace (ONE 'CONN a b up|down' events, CSV, or 'a b start end' table) "
            "used instead of random contacts; hosts become node-0..node-N-1 and --nodes is ignored"
        ),
    )
    parser.add_argument(
        "--trace-format",
        type=str,
        choices=["auto", "one", "csv", "table", "snapshots"],
        default="auto",
        help=(
            "Format of --contact-trace (default: detect; 3-column 't a b' files are "
            "'snapshots', as in the SocioPatterns datasets)"
        ),
    )
    parser.add_argument(
        "--prophet-aging-interval",
        type=float,
        default=30.0,
        help=(
            "Seconds per PRoPHET ageing step (default: 30). Predictabilities decay by "
            "gamma per step, so on traces with long quiet periods (nights) a larger "
            "interval keeps the contact history"
        ),
    )
    parser.add_argument(
        "--trace-resolution",
        type=float,
        default=20.0,
        help="Slot length in seconds for the 'snapshots' trace format (default: 20)",
    )
    parser.add_argument(
        "--trace-time-scale",
        type=float,
        default=1.0,
        help="Multiplier converting the trace's time unit to seconds, e.g. 0.001 for ms (default: 1)",
    )
    parser.add_argument(
        "--attack",
        type=str,
        choices=["blackhole", "tamper", "forge", "insider"],
        default=None,
        help=(
            "Compromise some nodes with this attack and report detection statistics "
            "(blackhole: drops relayed bundles; tamper: modifies relayed bundles; "
            "forge: injects bundles claiming another source; insider: a destination "
            "tries to read bundles its CP-ABE policy denies)"
        ),
    )
    parser.add_argument(
        "--attacker-fraction",
        type=float,
        default=0.2,
        help="Fraction of nodes compromised when --attack is set (default: 0.2)",
    )
    parser.add_argument(
        "--relay-verify",
        action="store_true",
        help=(
            "Every honest node checks the source signature when it receives a copy and refuses "
            "modified or forged ones (default: only the destination checks)"
        ),
    )
    parser.add_argument(
        "--crypto-cpu-slowdown",
        type=float,
        default=0.0,
        metavar="F",
        help=(
            "Charge simulated time for cryptography: encrypting delays a new bundle, decrypting "
            "delays a delivery. Reference times (simulator/crypto_cost.py, measured on a laptop) "
            "are multiplied by F to model a slower processor (default 0: cryptography is free)"
        ),
    )
    parser.add_argument(
        "--group-bundles",
        action="store_true",
        help=(
            "Every bundle is a group bundle: CP-ABE only, readable by every node whose "
            "attributes satisfy the policy (epidemic or spray router only). Confidentiality then rests "
            "entirely on CP-ABE, so use --cpabe-backend bsw07 for any security claim"
        ),
    )
    parser.add_argument(
        "--contact-plan",
        type=str,
        default=None,
        help=(
            "JSON contact plan (list of {node_a, node_b, start, end[, bandwidth_bps, delay_s]}) "
            "used instead of random contacts, e.g. from orbit predictions"
        ),
    )
    parser.add_argument(
        "--output",
        type=str,
        default="./results/",
        help="Output directory for results (default: ./results/)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for reproducibility (default: 42)",
    )
    parser.add_argument(
        "--message-rate",
        type=float,
        default=1.0,
        help="Message generation rate in messages/minute (default: 1.0)",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Run all 3 routers and output comparison table",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=1,
        help=(
            "Repeat over this many consecutive seeds (seed, seed+1, ...) and report "
            "mean ± 95%% CI. With --compare, all routers share the same seeds (default: 1)"
        ),
    )
    parser.add_argument(
        "--pcap",
        action="store_true",
        help="Enable PCAP capture of BPv7 bundle protocol frames for Wireshark",
    )
    parser.add_argument(
        "--live-udp",
        action="store_true",
        help="Send live UDP packets on localhost (requires --pcap) for real-time Wireshark capture",
    )
    parser.add_argument(
        "--payload-file",
        type=str,
        default=None,
        help="Path to .txt file to use as payload for all bundles (max 1MB)",
    )
    parser.add_argument(
        "--payload-text",
        type=str,
        default=None,
        help="Custom text string to use as payload for all bundles",
    )

    return parser.parse_args(argv)


_MAX_PAYLOAD_SIZE = 1_048_576  # 1 MB


def _load_custom_payload(args: argparse.Namespace) -> bytes | None:
    """Load and validate custom payload from CLI args.

    Args:
        args: Parsed command-line arguments.

    Returns:
        Payload bytes, or None if not specified.

    Raises:
        SystemExit: On validation failure.
    """
    if args.payload_file and args.payload_text:
        print("Error: --payload-file and --payload-text are mutually exclusive.", file=sys.stderr)
        sys.exit(1)

    if args.payload_text:
        payload = args.payload_text.encode("utf-8")
        if len(payload) > _MAX_PAYLOAD_SIZE:
            print(f"Error: payload text exceeds 1MB limit ({len(payload)} bytes).", file=sys.stderr)
            sys.exit(1)
        return payload

    if args.payload_file:
        path = args.payload_file
        if not os.path.isfile(path):
            print(f"Error: file not found: {path}", file=sys.stderr)
            sys.exit(1)
        if not path.lower().endswith(".txt"):
            print("Error: --payload-file only accepts .txt files.", file=sys.stderr)
            sys.exit(1)
        with open(path, "rb") as f:
            payload = f.read()
        if len(payload) > _MAX_PAYLOAD_SIZE:
            print(f"Error: file exceeds 1MB limit ({len(payload)} bytes).", file=sys.stderr)
            sys.exit(1)
        return payload

    return None


def router_options(args: argparse.Namespace) -> dict[str, dict[str, float]]:
    """Per-router constructor options taken from the command line."""
    return {"prophet": {"aging_interval": args.prophet_aging_interval}}


def build_config(args: argparse.Namespace) -> dict | None:
    """Build the scenario config from ``--config`` and ``--contact-plan``.

    Args:
        args: Parsed command-line arguments.

    Returns:
        A config dict, or None when the plain scenario preset should be used.
    """
    config = load_custom_config(args.config) if args.config else None
    if args.contact_plan and args.contact_trace:
        raise ValueError("--contact-plan and --contact-trace are mutually exclusive")
    if args.router == "cgr" and not (args.contact_plan or args.contact_trace):
        raise ValueError(
            "--router cgr needs a known contact plan (--contact-plan or --contact-trace)"
        )
    if args.contact_trace:
        trace = load_contact_trace(
            args.contact_trace,
            fmt=args.trace_format,
            scale=args.trace_time_scale,
            resolution=args.trace_resolution,
        )
        print(
            f"Loaded {len(trace.entries)} contacts between {trace.num_nodes} hosts "
            f"({trace.fmt} format, spanning {trace.span[0]:.0f}-{trace.span[1]:.0f} s"
            + (f", {trace.skipped} unusable rows skipped" if trace.skipped else "")
            + ")",
            file=sys.stderr,
        )
        if trace.span[1] > args.duration:
            print(
                f"Note: the trace runs to {trace.span[1]:.0f} s but --duration is "
                f"{args.duration}; later contacts are ignored.",
                file=sys.stderr,
            )
        if config is None:
            config = get_scenario_config(
                args.scenario, trace.num_nodes, args.duration, args.seed, args.message_rate
            )
        config["params"]["num_nodes"] = trace.num_nodes
        config["contact_plan"] = trace.entries
    if args.contact_plan:
        if config is None:
            config = get_scenario_config(
                args.scenario, args.nodes, args.duration, args.seed, args.message_rate
            )
        config["contact_plan"] = load_contact_plan(args.contact_plan)
    return config


def run_single(args: argparse.Namespace) -> SimulationMetrics:
    """Run a single simulation with the specified configuration.

    Args:
        args: Parsed command-line arguments.

    Returns:
        Computed simulation metrics.
    """
    config = build_config(args)

    custom_payload = _load_custom_payload(args)
    router = create_router(args.router, **router_options(args).get(args.router, {}))

    engine = SimulationEngine(
        router=router,
        num_nodes=args.nodes,
        duration=args.duration,
        scenario=args.scenario,
        seed=args.seed,
        message_rate=args.message_rate,
        config=config,
        output_path=args.output,
        enable_pcap=args.pcap,
        live_udp=args.live_udp,
        custom_payload=custom_payload,
        cpabe_backend=args.cpabe_backend,
        attack=args.attack,
        attacker_fraction=args.attacker_fraction,
        relay_verify=args.relay_verify,
        group_bundles=args.group_bundles,
        crypto_slowdown=args.crypto_cpu_slowdown,
    )

    return engine.run()


def run_comparison(args: argparse.Namespace) -> list[SimulationMetrics]:
    """Run all 3 routers and collect comparison metrics.

    Args:
        args: Parsed command-line arguments.

    Returns:
        List of metrics from all 3 router runs.
    """
    all_metrics: list[SimulationMetrics] = []
    router_names = ["epidemic", "prophet", "spray"] + (
        ["cgr"] if args.contact_plan or args.contact_trace else []
    )

    config = build_config(args)

    custom_payload = _load_custom_payload(args)

    key_pool: list[tuple[Any, Any]] = []  # one set of RSA keys for all routers of this seed
    for router_name in router_names:
        router = create_router(router_name, **router_options(args).get(router_name, {}))

        engine = SimulationEngine(
            router=router,
            num_nodes=args.nodes,
            duration=args.duration,
            scenario=args.scenario,
            seed=args.seed,
            message_rate=args.message_rate,
            config=config,
            output_path=args.output,
            custom_payload=custom_payload,
            cpabe_backend=args.cpabe_backend,
            attack=args.attack,
            attacker_fraction=args.attacker_fraction,
            relay_verify=args.relay_verify,
            group_bundles=args.group_bundles,
            crypto_slowdown=args.crypto_cpu_slowdown,
            rsa_key_pool=key_pool,
        )

        metrics = engine.run()
        all_metrics.append(metrics)

    # Print comparison table
    print_comparison_table(all_metrics)

    # Export comparison CSV
    export_comparison_csv(all_metrics, args.output)

    return all_metrics


def run_batch_mode(args: argparse.Namespace) -> None:
    """Run a multi-seed batch and print mean ± 95% CI per router.

    Args:
        args: Parsed command-line arguments (``--runs`` must be >= 2).
    """
    routers = (
        ["epidemic", "prophet", "spray"]
        + (["cgr"] if args.contact_plan or args.contact_trace else [])
        if args.compare
        else [args.router]
    )
    seeds = list(range(args.seed, args.seed + args.runs))
    config = build_config(args)

    def progress(router: str, done: int, total: int) -> None:
        print(f"\r  [{done}/{total}] {router:<9}", end="", file=sys.stderr, flush=True)

    results = run_batch(
        routers,
        args.scenario,
        seeds,
        nodes=args.nodes,
        duration=args.duration,
        message_rate=args.message_rate,
        config=config,
        progress=progress,
        cpabe_backend=args.cpabe_backend,
        attack=args.attack,
        attacker_fraction=args.attacker_fraction,
        router_params=router_options(args),
        workers=args.workers,
        relay_verify=args.relay_verify,
        group_bundles=args.group_bundles,
        crypto_slowdown=args.crypto_cpu_slowdown,
    )
    print(file=sys.stderr)
    print(format_batch_table(summarize_batch(results), len(seeds)))
    runs_csv, summary_csv = export_batch_csv(results, seeds, args.output, args.scenario)
    print(f"\nWrote {runs_csv}\n      {summary_csv}")


def main(argv: list[str] | None = None) -> int:
    """Main entry point.

    Args:
        argv: Argument list (defaults to sys.argv[1:]).

    Returns:
        Exit code (0 for success).
    """
    args = parse_args(argv)

    if args.runs < 1:
        print("Error: --runs must be >= 1.", file=sys.stderr)
        return 1

    try:
        if args.runs > 1:
            run_batch_mode(args)
        elif args.compare:
            run_comparison(args)
        else:
            run_single(args)
    except KeyboardInterrupt:
        print("\nSimulation interrupted by user.")
        return 1
    except Exception as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
