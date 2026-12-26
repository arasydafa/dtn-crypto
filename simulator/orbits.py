"""Contact plans computed from orbital geometry (simplified, stdlib only).

The simulator's own deep-space preset uses random contacts. This module
instead *computes* a plan: when a relay orbiter is above a surface node's
horizon, when it is not hidden behind its planet as seen from Earth, and how
long light takes between Mars and Earth at that moment.

Models, and what they leave out:

* Circular, coplanar orbits. Earth and Mars move on circles around the Sun
  (1.000 and 1.524 AU); the orbiter circles Mars in the planet's equatorial
  plane, taken to be the orbital plane. Real orbits are eccentric and
  inclined, so real light times and windows differ.
* The Earth station is always connected to Earth's own relays; only the
  Mars-orbiter-to-Earth hop is modelled, with a solar-conjunction blackout
  (Sun-Earth-Mars elongation below ``conjunction_deg``).
* A surface node sees the orbiter when its elevation is above a mask angle.
* No ephemerides, atmosphere, antenna patterns or data-rate model.

It is a teaching/test tool for the contact-plan format, not mission
planning software.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

AU_KM = 149_597_870.7
C_KM_S = 299_792.458
MARS_RADIUS_KM = 3389.5
MARS_MU = 42_828.375  # km^3/s^2
MARS_DAY_S = 88_642.66  # sidereal rotation period
EARTH_YEAR_S = 365.256 * 86_400
MARS_YEAR_S = 686.98 * 86_400
MARS_ORBIT_AU = 1.524


@dataclass(frozen=True)
class Window:
    """A time interval, in seconds from the start of the plan."""

    start: float
    end: float


def orbital_period_s(altitude_km: float, radius_km: float = MARS_RADIUS_KM) -> float:
    """Period of a circular orbit at ``altitude_km`` above a body of ``radius_km``."""
    a = radius_km + altitude_km
    return 2 * math.pi * math.sqrt(a**3 / MARS_MU)


def _windows(flags: list[bool], step_s: float) -> list[Window]:
    out: list[Window] = []
    start: float | None = None
    for i, on in enumerate(flags):
        if on and start is None:
            start = i * step_s
        elif not on and start is not None:
            out.append(Window(start, i * step_s))
            start = None
    if start is not None:
        out.append(Window(start, len(flags) * step_s))
    return out


def mars_planet_positions(
    t: float, phase_deg: float = 0.0
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Heliocentric (x, y) in km of Earth and Mars at time ``t``.

    ``phase_deg`` is Mars's lead over Earth at ``t = 0``; 0 puts them in
    opposition (closest), 180 near conjunction (farthest).
    """
    ea = 2 * math.pi * t / EARTH_YEAR_S
    ma = math.radians(phase_deg) + 2 * math.pi * t / MARS_YEAR_S
    earth = (AU_KM * math.cos(ea), AU_KM * math.sin(ea))
    mars = (MARS_ORBIT_AU * AU_KM * math.cos(ma), MARS_ORBIT_AU * AU_KM * math.sin(ma))
    return earth, mars


def earth_mars_light_time_s(t: float, phase_deg: float = 0.0) -> float:
    """One-way light time between Earth and Mars at time ``t``."""
    (ex, ey), (mx, my) = mars_planet_positions(t, phase_deg)
    return math.hypot(mx - ex, my - ey) / C_KM_S


def elongation_deg(t: float, phase_deg: float = 0.0) -> float:
    """Sun-Earth-Mars angle as seen from Earth, in degrees (small = near conjunction)."""
    (ex, ey), (mx, my) = mars_planet_positions(t, phase_deg)
    to_sun = (-ex, -ey)
    to_mars = (mx - ex, my - ey)
    dot = to_sun[0] * to_mars[0] + to_sun[1] * to_mars[1]
    cos = dot / (math.hypot(*to_sun) * math.hypot(*to_mars))
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def _orbiter_rel_mars(t: float, altitude_km: float) -> tuple[float, float]:
    a = MARS_RADIUS_KM + altitude_km
    ang = 2 * math.pi * t / orbital_period_s(altitude_km)
    return a * math.cos(ang), a * math.sin(ang)


def rover_orbiter_windows(
    duration_s: float,
    altitude_km: float = 400.0,
    surface_lon_deg: float = 0.0,
    min_elevation_deg: float = 10.0,
    step_s: float = 10.0,
) -> list[Window]:
    """Passes of the orbiter over a rover on Mars's equator (elevation above the mask)."""
    flags = []
    n = int(duration_s // step_s)
    for i in range(n):
        t = i * step_s
        ox, oy = _orbiter_rel_mars(t, altitude_km)
        ang = math.radians(surface_lon_deg) + 2 * math.pi * t / MARS_DAY_S
        sx, sy = MARS_RADIUS_KM * math.cos(ang), MARS_RADIUS_KM * math.sin(ang)
        # elevation of the orbiter above the rover's local horizon
        vx, vy = ox - sx, oy - sy
        dist = math.hypot(vx, vy)
        sin_el = (vx * sx + vy * sy) / (dist * MARS_RADIUS_KM)
        flags.append(math.degrees(math.asin(max(-1.0, min(1.0, sin_el)))) >= min_elevation_deg)
    return _windows(flags, step_s)


def orbiter_earth_windows(
    duration_s: float,
    altitude_km: float = 400.0,
    phase_deg: float = 0.0,
    conjunction_deg: float = 3.0,
    step_s: float = 10.0,
) -> list[tuple[Window, float]]:
    """Windows when the orbiter can talk to Earth, each with its mean one-way delay.

    The link is down while Mars hides the orbiter from Earth, and during solar conjunction.
    """
    flags = []
    n = int(duration_s // step_s)
    for i in range(n):
        t = i * step_s
        (ex, ey), (mx, my) = mars_planet_positions(t, phase_deg)
        ux, uy = ex - mx, ey - my
        norm = math.hypot(ux, uy)
        ux, uy = ux / norm, uy / norm
        ox, oy = _orbiter_rel_mars(t, altitude_km)
        along = ox * ux + oy * uy
        perp = abs(-ox * uy + oy * ux)
        occulted = along < 0 and perp < MARS_RADIUS_KM
        flags.append(not occulted and elongation_deg(t, phase_deg) >= conjunction_deg)
    wins = _windows(flags, step_s)
    return [
        (w, earth_mars_light_time_s((w.start + w.end) / 2, phase_deg))
        for w in wins
        if w.end > w.start
    ]


def build_mars_relay_plan(
    duration_s: float,
    altitude_km: float = 400.0,
    phase_deg: float = 0.0,
    min_elevation_deg: float = 10.0,
    surface_bandwidth_bps: float = 256_000,
    deep_space_bandwidth_bps: float = 500_000,
) -> list[dict[str, Any]]:
    """Contact plan for ``node-0`` (Mars rover), ``node-1`` (orbiter), ``node-2`` (Earth).

    Returns entries in the format of :func:`simulator.scenarios.parse_contact_plan`.
    """
    plan: list[dict[str, Any]] = []
    for w in rover_orbiter_windows(duration_s, altitude_km, 0.0, min_elevation_deg):
        plan.append(
            {
                "node_a": "node-0",
                "node_b": "node-1",
                "start": round(w.start, 1),
                "end": round(w.end, 1),
                "bandwidth_bps": surface_bandwidth_bps,
                "delay_s": 0.001,
            }
        )
    for w, delay in orbiter_earth_windows(duration_s, altitude_km, phase_deg):
        plan.append(
            {
                "node_a": "node-1",
                "node_b": "node-2",
                "start": round(w.start, 1),
                "end": round(w.end, 1),
                "bandwidth_bps": deep_space_bandwidth_bps,
                "delay_s": round(delay, 1),
            }
        )
    plan.sort(key=lambda e: e["start"])
    return plan
