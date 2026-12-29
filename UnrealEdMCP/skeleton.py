"""The skeleton of a CTF map: how high the flag stands, how the floor rises and falls on the way to the middle, and which lanes
lead there. Two maps with other textures, props and room shapes still play and feel alike when this is the same."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

import metrics
from analysis import Voxels
from mapgen import MapDoc

CUTS = (0.2, 0.35, 0.5)  # share of the way from the red to the blue flag
ZONES = {"flag room": (0, .14), "base": (.14, .36), "mid": (.36, .64)}


def _lanes(cells: np.ndarray, p: np.ndarray, cut: float, r: float) -> list[np.ndarray]:
    """Separate passages through the cut: connected groups of floor cells close to it."""
    sel = cells[np.abs(p - cut) < .02]
    left = {tuple(c) for c in sel.tolist()}
    out = []
    while left:
        stack = [left.pop()]
        got = [stack[0]]
        while stack:
            x, y, z = stack.pop()
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-2, -1, 0, 1, 2):
                        n = (x + dx, y + dy, z + dz)
                        if n in left:
                            left.remove(n)
                            stack.append(n)
                            got.append(n)
        a = np.array(got)
        if len(a) * r * r >= 192 * 192 and max(np.ptp(a[:, 0]), np.ptp(a[:, 1])) * r >= 128:
            out.append(a)
    return out


def measure(doc: MapDoc, res: float = 32) -> dict | None:
    """All heights in uu relative to the flag's floor; lanes sorted from one side of the flag line to the other (as seen from the red
    flag: left negative)."""
    fl = metrics.flags_of(doc)
    if 0 not in fl or 1 not in fl:
        return None
    keys = np.array([e.params["location"] for e in doc.elements if e.kind == "playerstart"] + [f.tolist() for f in fl.values()], float)
    vox = Voxels(doc, res=res, max_cells=12_000_000, components=False, bounds=(keys.min(0) - [3072, 3072, 2048], keys.max(0) + [3072, 3072, 2048]))
    hz = [(e.params["pit_bounds"][0], e.params["pit_bounds"][1], e.params.get("pit_top", e.params["location"][2] + 64))
          for e in doc.elements if e.kind == "zone" and e.params.get("pit_bounds") and e.params.get("type") in ("lava", "slime", "kill")]
    W = metrics.Walk(vox, hz)
    try:
        W.add_movement(doc)
    except Exception:  # odd movers of community maps
        pass
    f = [W.nearest(fl[t], below=6) for t in (0, 1)]
    if None in f:
        return None
    return from_walk(vox, fl, f, W.dijkstra(f[0])[0], W.dijkstra(f[1])[0])


def from_walk(vox, fl: dict, f: list, d0: dict, d1: dict) -> dict:
    """measure() on a walk that map_metrics has already done: flags, their floor cells and the distances from both."""
    r = vox.r
    axis = (fl[1] - fl[0])[:2]
    L = float(np.hypot(*axis))
    ax = axis / L
    both = [c for c in d0 if c in d1]
    walked = len(both) > .5 * max(len(d0), len(d1)) and f[1] in d0
    C = np.array(both if walked else list(set(d0) | set(d1)))
    P = vox.lo + (C + .5) * r
    if walked:
        a, b = (np.array([d[tuple(c)] for c in C.tolist()]) for d in (d0, d1))
        p = a / np.maximum(a + b, 1e-6)
    else:  # one-way bases (Command): straight along the flag line
        p = np.clip((P[:, :2] - fl[0][:2]) @ ax / L, 0, 1)
    z = P[:, 2] - r / 2
    z0 = [float(vox.lo[2] + c[2] * r) for c in f]
    h = z - np.where(p < .5, z0[0], z0[1])
    low, high = np.percentile(z, 4), np.percentile(z, 96)
    side = (P[:, 1] - fl[0][1]) * ax[0] - (P[:, 0] - fl[0][0]) * ax[1]
    m = np.minimum(p, 1 - p)
    prof = {k: [round(float(v) / 16) * 16 for v in np.percentile(h[(m >= a_) & (m < b_ + 1e-9)], (10, 50, 90))] if ((m >= a_) & (m < b_)).any() else None
            for k, (a_, b_) in {**ZONES, "mid": (.36, .5)}.items()}
    lanes = {}
    ix = {tuple(c): i for i, c in enumerate(C.tolist())}
    for c in CUTS:
        G = []
        for g in _lanes(C, p, c, r):
            i = [ix[tuple(q)] for q in g.tolist()]
            G.append([round(float(np.median(side[i])) / 64) * 64, round(float(np.median(h[i])) / 32) * 32])
        lanes[str(c)] = sorted(G)
    cols: dict = {}
    for x, y, zc in C.tolist():
        cols.setdefault((x, y), []).append(zc)
    stacked = sum(1 for v in cols.values() if (max(v) - min(v)) * r >= 128) / len(cols)
    ext = [float(np.ptp(P[:, :2] @ ax)), float(np.ptp(side))]
    return {"flag above lowest floor": round((z0[0] - low) / 16) * 16, "height span": round((high - low) / 16) * 16,
            "floor below the flag": round(float((h < -48).mean()), 2), "floor above the flag": round(float((h > 48).mean()), 2),
            "heights (10/50/90 %)": prof, "lanes [side, height]": lanes, "floors above each other": round(stacked, 2),
            "length / width": round(ext[0] / max(ext[1], 1), 2)}


def vector(s: dict) -> np.ndarray:
    """Numbers for comparing two skeletons, each scaled so that 1 is a clearly noticeable difference."""
    pr = s["heights (10/50/90 %)"]
    v = [s["flag above lowest floor"] / 160, s["height span"] / 256, s["floor below the flag"] / .25, s["floor above the flag"] / .25]
    v += [x / 160 for k in ("base", "mid") for x in (pr[k] or [0, 0, 0])]
    for g in s["lanes [side, height]"].values():
        hs = [h for _, h in g] or [0]
        v += [len(g) / 1.5, (max(hs) - min(hs)) / 192]
    return np.array(v + [s["floors above each other"] / .15, s["length / width"] / .5])


def distance(a: dict, b: dict) -> float:
    return float(np.sqrt(np.mean((vector(a) - vector(b)) ** 2)))


ALIKE = .6  # closest pair of the 16 pool maps 0.55 (Overflow - Talya), median nearest 0.89; Perihelion - Longhaul 0.32

# How the most-played maps are put together. `like`: pool maps measured in research/skeletons.json
SKELETONS = {
    "high flag": {"like": ["Iztac"], "plan": "Flag on a stage or balcony 320-448 above the halls, the highest floor of the base. Attackers climb the whole way; "
                  "a grab ends with a drop, not with the same stairs. No gate and no separate base room: the flag hall is the first of a row of tall halls, "
                  "small side rooms hang on both sides at other heights (left and right differ)."},
    "deck over depth": {"like": ["Acrony", "Nuance99"], "plan": "Long and narrow (length 2.7-3.2 x width). A lower level runs under most of the map, bridges and decks cross "
                        "250-400 above it, and the flag stands in between. Lanes lie above each other instead of side by side; "
                        "lifts, kickers and drops link them every ~800."},
    "climb to the middle": {"like": ["Rune", "Entropic", "Klondike"], "plan": "Flag on the lowest floor; the ground rises to a middle 220-450 higher. Two storeys in the base: the way out "
                            "is up, the way home is down. The middle is the top of the map, with a low passage under it."},
    "two storeys": {"like": ["Duku", "BrokenLimits"], "plan": "A flat ground floor from flag to flag and an upper floor 320-416 above it, over ring-shaped rooms "
                    "(a room with a solid or open core). Both floors run all the way; short links in every room. Rooms chain along a bent line."},
    "wide front": {"like": ["Command", "Grudge", "PryXon"], "plan": "Nearly as wide as long, both halves of a base mirrored. 5-7 ways out side by side at different heights "
                   "(centre high, flanks low or the other way round); the outer lanes bypass the middle completely."},
    "sunken middle": {"like": ["Overflow", "Talya"], "plan": "Flag and base high, the middle 160-380 lower with 5-6 separate passages through it: a pit floor, ledges along it, "
                      "a bridge over it and outer corridors. Most of the map lies below the flag."},
    "stacked knot": {"like": ["Anfractuous", "Sprinta"], "plan": "Span 540-900. Rooms above tunnels: at 1000 from the flag there are 4-6 exits, half of them ~190 above and half ~190 below it, "
                     "and high and low lanes swap sides on the way."},
    "ring": {"like": ["Rankin"], "plan": "The middle is a block or hall with lanes all round it and over it (7 passages at the centre line, up to 192 above and 700 below), "
             "reached by only three ways out of the base."},
}


def pool() -> dict:
    """Measured skeletons of the pool maps, by short name."""
    f = Path(__file__).resolve().parent / "research" / "skeletons.json"
    return {n[4:].split("-")[0]: s for n, s in json.loads(f.read_text(encoding="utf-8")).items() if isinstance(s, dict)}


def nearest(s: dict, others: dict) -> tuple[str, float]:
    return min(((n, round(distance(s, o), 2)) for n, o in others.items()), key=lambda t: t[1])


def plans(made: dict) -> list[dict]:
    """The catalogue, farthest from the skeletons already made first."""
    ref = pool()
    out = []
    for n, k in SKELETONS.items():
        L = [ref[x] for x in k["like"] if x in ref]
        near = nearest(L[0], made) if made and L else None
        out.append({"skeleton": n, "like": k["like"], "plan": k["plan"], "closest map already made": near,
                    "numbers": {x: {q: v for q, v in ref[x].items() if q != "length / width"} | {"length / width": ref[x]["length / width"]} for x in k["like"][:1] if x in ref}})
    return sorted(out, key=lambda q: -(q["closest map already made"] or ("", 0))[1])
