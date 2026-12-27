# Orbital Contact Plans and Plan-Based Routing

Deep-space links are scheduled, not random. `simulator/orbits.py` computes a contact plan for a Mars relay from orbital geometry, and the `cgr` router forwards along the route that reaches the destination soonest.

!!! warning "A teaching tool, not mission planning"
    The geometry is simplified on purpose (see *Limits*). Do not read the windows or delays as predictions for a real mission.

## Generate a plan

```bash
python scripts/make_orbital_plan.py --duration 172800 --output scenarios/mars_relay_computed.json
python run_simulation.py --nodes 3 --duration 172800 --message-rate 0.2 \
    --contact-plan scenarios/mars_relay_computed.json --compare --runs 5
```

A one-day plan generated with the defaults is checked in as `scenarios/mars_relay_computed.json`.

Nodes: `node-0` a Mars rover on the equator, `node-1` an orbiter (400 km, about 118 min period), `node-2` the Earth station.

| Option | Meaning |
|---|---|
| `--altitude-km` | Orbiter altitude above Mars |
| `--phase-deg` | Mars's lead over Earth at t=0: 0 is opposition (closest, about 4 min one-way), 180 is near solar conjunction (about 21 min) |
| `--min-elevation-deg` | Rover-to-orbiter mask angle |

What is computed:

- **Rover passes**: the orbiter is above the rover's horizon (elevation above the mask). About 12 passes a day.
- **Orbiter-to-Earth windows**: the link is down while Mars hides the orbiter from Earth, and during solar conjunction (Sun-Earth-Mars angle under 3 degrees). Each window carries the Earth-Mars light time at its midpoint as `delay_s`.

## The `cgr` router

`--router cgr` runs an earliest-arrival search (Dijkstra over contact windows plus propagation delay) for every bundle and forwards it only to the peer that is the first hop of the best route. It needs a known plan (`--contact-plan` or `--contact-trace`); with `--compare` it is added as a fourth router when a plan is given.

It is a small relative of Contact Graph Routing, not the CCSDS specification: it keeps no route lists, applies no anti-loop rules, and treats contacts as undirected. It does model what a contact can carry: a contact is a serial link per direction, a bundle needs `size * 8 / bandwidth` seconds of it, and bytes already committed to a contact queue ahead of later bundles. A contact that cannot finish sending a bundle before it ends is not used for it, a busy contact delays routes through it, and the most urgent (then oldest) bundles are handled first. Reservations are released when a transfer is refused. Like CGR proper it forwards a **single copy**: once the next hop has accepted a bundle the holder drops its own, and a refused transfer leaves it with the bundle. It also knows the whole plan in advance, which no other router here does: on a real trace it is an oracle (on the conference trace without attackers it delivered 62 % of the bundles with 10.7 k transfers, seed 42, where the best opportunistic router delivers about a third), so compare it with the others as a reference, not as a like-for-like. The search only looks at contacts that can still matter and routes are cached until their first hop departs or a link they use gains a reservation (tested against an uncached search), which brought a dense trace from over 100 s to about 20 s for 30,000 simulated seconds.

On the three-node Mars chain all routers deliver about the same share of bundles (5 seeds, 2 days): the topology has one path, so flooding finds it too. The difference is in transfers (`cgr` 703 vs 786 for Epidemic, about 10% fewer). Expect `cgr` to matter on larger plans with several alternative routes. With the links throttled to 1.5 kbps and 3 messages a minute (4 seeds, one day), the capacity model changes little on this chain: 11.9 % delivered against 11.7 % without it (inside the noise), against 10.9 % for Epidemic, with 687 transfers against 739. Do not read that as a win; it shows the model is consistent, not that it pays off on a single path.

## Limits

- Earth and Mars on circular, coplanar orbits (1.000 and 1.524 AU); the orbiter circles Mars in that plane. Real orbits are eccentric and inclined.
- Only the Mars-orbiter-to-Earth hop is modelled, not Earth's relays or the Deep Space Network schedule.
- No antenna patterns, data-rate model, atmosphere, or ephemerides.
- Bundle sizes and link rates are the simulator's, not a mission's.
