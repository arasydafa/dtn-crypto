# api/config.py — Runtime configuration for the DTN Simulator API.
# Purpose: Environment-driven settings shared by the app and routes.
# Dependencies: none
# Usage: from api.config import ALLOWED_ORIGINS, MAX_CONCURRENT_SIMULATIONS

"""Environment-driven API configuration."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

ALLOWED_ORIGINS: list[str] = [
    o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()
]

# Each simulation is CPU-heavy (RSA key generation per node); cap parallel runs.
MAX_CONCURRENT_SIMULATIONS: int = max(1, int(os.getenv("MAX_CONCURRENT_SIMULATIONS", "2")))

# Parent directory for per-run output (PCAP files are kept here).
RESULTS_DIR: str = os.getenv("DTN_RESULTS_DIR", "./results")


def is_origin_allowed(origin: str | None, host: str | None) -> bool:
    """Decide whether a browser ``Origin`` may open a WebSocket.

    CORS does not apply to WebSockets, so the server must check explicitly.
    Allowed: no Origin header (non-browser clients), an origin on the CORS
    allowlist, or the same origin as the ``Host`` header (the container serves
    the UI itself).

    Args:
        origin: Value of the ``Origin`` header, if any.
        host: Value of the ``Host`` header, if any.

    Returns:
        True if the connection should be accepted.
    """
    if not origin:
        return True
    if origin in ALLOWED_ORIGINS:
        return True
    return bool(host) and urlsplit(origin).netloc == host
