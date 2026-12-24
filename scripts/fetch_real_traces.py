#!/usr/bin/env python3
"""Download public real-world contact traces into ./data/ (git-ignored).

The datasets are NOT part of this repository: they are third-party data under their own
licences (SocioPatterns: CC BY-NC-SA 3.0, non-commercial, share-alike, cite the paper).
Run this script to fetch them for your own evaluation:

    python scripts/fetch_real_traces.py

Then, for example:

    python run_simulation.py --contact-trace data/ht2009_contact_list.dat.gz \
        --duration 86400 --compare --runs 5
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

DATASETS = {
    "ht2009_contact_list.dat.gz": {
        "url": "https://www.sociopatterns.org/assets/data/ht2009_contact_list.dat.gz",
        "size": 67463,
        "sha256": None,  # filled in below by the first successful download (printed for pinning)
        "citation": (
            "L. Isella, J. Stehle, A. Barrat, C. Cattuto, J.-F. Pinton, W. Van den Broeck, "
            "What's in a crowd? Analysis of face-to-face behavioral networks, "
            "J. Theor. Biol. 271, 166-180 (2011). Data: SocioPatterns, ACM Hypertext 2009 "
            "(113 attendees, 2.5 days, 20 s resolution), CC BY-NC-SA 3.0."
        ),
    },
}


def main() -> int:
    target = Path(__file__).resolve().parent.parent / "data"
    target.mkdir(exist_ok=True)
    for name, meta in DATASETS.items():
        path = target / name
        if path.exists() and path.stat().st_size == meta["size"]:
            print(f"already present: {path}")
            continue
        print(f"downloading {meta['url']} ...")
        with urllib.request.urlopen(meta["url"], timeout=60) as response:
            payload = response.read()
        if len(payload) != meta["size"]:
            print(
                f"unexpected size {len(payload)} (expected {meta['size']}); not saving",
                file=sys.stderr,
            )
            return 1
        path.write_bytes(payload)
        print(
            f"saved {path} ({len(payload)} bytes, sha256 {hashlib.sha256(payload).hexdigest()[:16]}...)"
        )
        print(f"Please cite: {meta['citation']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
