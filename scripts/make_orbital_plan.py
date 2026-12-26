#!/usr/bin/env python3
"""Write a Mars-relay contact plan computed from orbital geometry (see simulator/orbits.py)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from simulator.orbits import build_mars_relay_plan


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--duration", type=float, default=86_400, help="seconds (default one day)")
    p.add_argument("--altitude-km", type=float, default=400.0, help="orbiter altitude above Mars")
    p.add_argument(
        "--phase-deg",
        type=float,
        default=0.0,
        help="Mars lead over Earth at t=0 (0 = opposition/closest, 180 = near conjunction)",
    )
    p.add_argument("--min-elevation-deg", type=float, default=10.0)
    p.add_argument("--output", default="scenarios/mars_relay_computed.json")
    args = p.parse_args()
    plan = build_mars_relay_plan(
        args.duration, args.altitude_km, args.phase_deg, args.min_elevation_deg
    )
    doc = {
        "_comment": (
            "Computed from simplified circular coplanar orbits (simulator/orbits.py): "
            "node-0 Mars rover, node-1 orbiter, node-2 Earth. Not mission planning data."
        ),
        "contacts": plan,
    }
    Path(args.output).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    print(f"{len(plan)} contacts -> {args.output}")


if __name__ == "__main__":
    main()
