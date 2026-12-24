#!/usr/bin/env python3
"""Download public real-world contact traces into ./data/ (git-ignored).

The datasets are NOT part of this repository: they are third-party data from the
SocioPatterns collaboration (www.sociopatterns.org) under Creative Commons licences
(non-commercial; see each dataset page). Run this script to fetch them for your own
evaluation, and cite the papers listed below if you publish results:

    python scripts/fetch_real_traces.py            # all datasets (~1.3 MB)
    python scripts/fetch_real_traces.py --list     # show what would be downloaded
    python scripts/fetch_real_traces.py hospital   # only datasets whose name contains "hospital"

Then, for example:

    python run_simulation.py --contact-trace data/ht2009_contact_list.dat.gz \
        --duration 86400 --compare --runs 5
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

BASE = "https://www.sociopatterns.org/assets/data/"
ACK = "Please also acknowledge the SocioPatterns collaboration (www.sociopatterns.org)."

DATASETS: dict[str, dict[str, object]] = {
    "ht2009_contact_list.dat.gz": {
        "size": 67463,
        "title": "ACM Hypertext 2009 conference (113 attendees, 2.5 days)",
        "citation": (
            "L. Isella et al., What's in a crowd? Analysis of face-to-face behavioral "
            "networks, J. Theor. Biol. 271, 166-180 (2011)."
        ),
    },
    "hospital_lyon_contacts.dat.gz": {
        "size": 107986,
        "title": "Hospital ward, Lyon (75 patients and health-care workers, 4 days)",
        "citation": (
            "P. Vanhems et al., Estimating Potential Infection Transmission Routes in "
            "Hospital Wards Using Wearable Proximity Sensors, PLoS ONE 8(9), e73970 (2013)."
        ),
    },
    "workplace_InVS_tij.dat.zip": {
        "size": 30331,
        "title": "Office building, France (92 workers, ~2 weeks, 2013)",
        "citation": (
            "M. Genois et al., Data on face-to-face contacts in an office building suggest "
            "a low-cost vaccination strategy based on community linkers, Network Science "
            "3, 326 (2015)."
        ),
    },
    "primaryschool.csv.gz": {
        "size": 476062,
        "title": "Primary school (242 children and teachers, 2 days)",
        "citation": (
            "V. Gemmetto et al., Mitigation of infectious disease at school: targeted class "
            "closure vs school closure, BMC Infectious Diseases 14:695 (2014); J. Stehle et "
            "al., High-Resolution Measurements of Face-to-Face Contact Patterns in a "
            "Primary School, PLoS ONE 6(8), e23176 (2011)."
        ),
    },
    "HighSchool2013_proximity_net.csv.gz": {
        "size": 653252,
        "title": "High school, Marseilles, 2013 (327 students, 5 days)",
        "citation": "R. Mastrandrea et al., PLoS ONE 10(9), e0136497 (2015).",
    },
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("only", nargs="*", help="substrings of dataset file names to fetch")
    parser.add_argument("--list", action="store_true", help="list the datasets and exit")
    args = parser.parse_args(argv)

    chosen = {
        name: meta
        for name, meta in DATASETS.items()
        if not args.only or any(o.lower() in name.lower() for o in args.only)
    }
    if args.list:
        for name, meta in chosen.items():
            print(f"{name:40} {meta['size']:>8} bytes  {meta['title']}")
        return 0

    target = Path(__file__).resolve().parent.parent / "data"
    target.mkdir(exist_ok=True)
    for name, meta in chosen.items():
        path = target / name
        if path.exists() and path.stat().st_size == meta["size"]:
            print(f"already present: {path.name}")
            continue
        print(f"downloading {BASE + name} ...")
        with urllib.request.urlopen(BASE + name, timeout=60) as response:
            payload = response.read()
        if len(payload) != meta["size"]:
            print(
                f"unexpected size {len(payload)} (expected {meta['size']}); not saving",
                file=sys.stderr,
            )
            return 1
        path.write_bytes(payload)
        print(
            f"saved {path.name} ({len(payload)} bytes, sha256 {hashlib.sha256(payload).hexdigest()[:16]}...)"
        )
        print(f"  cite: {meta['citation']} {ACK}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
