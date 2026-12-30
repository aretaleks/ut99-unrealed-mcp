"""Layout faults that players run into, found on the project before the build (reviews of Redgorge, Coolant, Aerie, Foxkeep):
cover standing in a passage, openings with a ceiling or wall right behind them, jagged platform edges, long bare walls, big dark pits."""
from __future__ import annotations

import numpy as np

import detail
import floors
from detail import OPEN, Space, tunnel_goes_on
from mapgen import MapDoc

COVER = ("Prop_", "Spire", "Stacks", "Mass")  # groups of free-standing pieces ('' = plain blocks count too)
CLEAR = 256  # free width beside a piece of cover in a passage


def _box(d, e):
    loc, polys = d.brush_polys(e)
    V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
    return V.min(0), V.max(0)


def blocked_passages(d: MapDoc, sp: Space | None = None, ids: set | None = None) -> list[tuple]:
    """Cover in a door, tunnel or stair opening that leaves less than 256 (or 3/4 of a narrower passage) beside it:
    [(cover id, group, passage id, free width, place)]. ids: look at these brushes only."""
    sp, out = sp or Space(d), []
    E = [e for e in d.elements if e.kind == "brush" and e.params.get("shape") != "sheet"]
    solids = [(e, *_box(d, e)) for e in E if e.params.get("csg") in ("add", "semisolid") and str(e.params.get("group") or "").startswith(COVER)
              and (ids is None or e.id in ids)]
    if not solids:
        return []
    mouths = None  # slow (every opening is probed), so only looked up once a piece really touches a passage: add_prop asks for each spot
    halls = [_box(d, e) for e in E if e.params.get("csg") == "subtract" and str(e.params.get("group") or "") in ("", "Rooms")]
    halls = [(a, b) for a, b in halls if min(b[:2] - a[:2]) > 448]
    for e in E:
        g = str(e.params.get("group") or "")
        if e.params.get("csg") != "subtract" or not (g in ("", "Doors") or "Tunnel" in g):
            continue
        lo, hi = _box(d, e)
        if not any((np.minimum(hi + [0, 0, 96], b) - np.maximum(lo, a) >= (16, 16, 32)).all() for _, a, b in solids):
            continue
        # a stairwell that comes up through the floor of a hall: whatever stands over the hole counts too (Redgorge: a spire)
        well = any(-8 < hi[2] - a[2] <= 96 and lo[2] < a[2] - 48 and (np.minimum(hi, b) - np.maximum(lo, a) > 64)[:2].all() for a, b in halls)
        if mouths is None and not (well or "Tunnel" in g):
            mouths = {i for i, *_ in detail.doorways(d)}
        if not (well or e.id in mouths or "Tunnel" in g):
            continue
        hi = hi + [0, 0, 96 if well else 0]
        k = int(hi[0] - lo[0] > hi[1] - lo[1])  # across the passage
        w = hi[k] - lo[k]
        if w > 448 or hi[2] - lo[2] < 96:
            continue
        for s, a, b in solids:
            p, q = np.maximum(lo, a), np.minimum(hi, b)
            if (q - p < (16, 16, 32)).any() or max(p[k] - lo[k], hi[k] - q[k]) >= min(CLEAR, .75 * w):
                continue
            G = np.stack(np.meshgrid(*[np.linspace(p[j] + 2, q[j] - 2, 5) for j in range(3)], indexing="ij"), -1).reshape(-1, 3)
            if (sp.state(G) != OPEN).mean() > .2:
                out.append((s.id, str(s.params.get("group") or "block"), e.id, round(float(max(p[k] - lo[k], hi[k] - q[k]))), ((p + q) / 2).round().astype(int).tolist()))
    return out


def covered_openings(d: MapDoc, sp: Space | None = None) -> list[tuple]:
    """Openings whose upper half is shut right behind them by a lower ceiling or a beam (CTF-Coolant: a 256 high door onto a room
    96 high): [(id, hidden share, place)]."""
    sp, out = sp or Space(d), []
    M = []  # holes through a wall, seen from both sides; a tall passage that ends at a lower room just has a lintel
    for e in d.elements:
        if e.kind != "brush" or e.params.get("csg") != "subtract" or e.params.get("shape") == "sheet" or e.params.get("group") not in (None, "", "Doors"):
            continue
        lo, hi = _box(d, e)
        k = int(hi[1] - lo[1] < hi[0] - lo[0])
        if hi[k] - lo[k] <= 160 and 128 <= hi[1 - k] - lo[1 - k] <= 1024 and hi[2] - lo[2] >= 128:
            M += [(e.id, lo, hi, k, s) for s in (-1, 1)]
    for i, lo, hi, k, s in M:
        c, f, edge = (lo + hi) / 2, lo[2], hi[k] if s > 0 else lo[k]
        top = min(hi[2], f + 320)
        G = np.array([[u, z] for u in np.linspace(lo[1 - k] + 12, hi[1 - k] - 12, 7) for z in np.linspace(f + (top - f) / 2, top - 6, 6)])

        def at(off):
            P = np.zeros((len(G), 3))
            P[:, k], P[:, 1 - k], P[:, 2] = edge + s * off, G[:, 0], G[:, 1]
            return sp.state(P) == OPEN
        inside = at(-6)
        if inside.sum() < 20:
            continue
        shut = (~at(12) | ~at(48))[inside].mean()
        if .3 < shut < .95:  # shut all over is a niche
            m3 = np.zeros(3)
            m3[k], m3[1 - k], m3[2] = edge + s * 8, c[1 - k], f + 40
            if tunnel_goes_on(d, i, m3):
                continue
            m3[k], m3[2] = edge, f
            out.append((i, round(float(shut), 2), m3.round().astype(int).tolist()))
    return out


def jagged_edges(d: MapDoc, sp: Space | None = None) -> list[dict]:
    """Short steps in the outline of raised floors, where decks of different width or angle meet: [{at, len, ids}]."""
    sp, lv = sp or Space(d), {}
    for e in d.elements:
        p = e.params
        g = str(p.get("group") or "")
        if e.kind != "brush" or p.get("shape") == "sheet" or g.startswith(("Prop_", "Stacks", "Spire", "Mass", "Kicker", "Lift", "Sky", "FlagPillar", "FlagScreen", "Stairs")):
            continue
        sub = p.get("csg") == "subtract"
        loc, polys = d.brush_polys(e)
        for q in polys:
            V = np.array(q.verts, float) + np.array(loc, float)
            n = np.cross(V[1] - V[0], V[2] - V[1])
            if np.ptp(V[:, 2]) > .5 or np.ptp(V[:, :2], axis=0).min() < 24 or abs(n[2]) < 1:
                continue
            H = [v[2] for r in polys for v in r.verts]
            if abs(V[0, 2] - loc[2] - (min(H) if sub else max(H))) < 1:
                lv.setdefault(round(float(V[0, 2])), []).append((e.id, sub, V))
    out = []
    for z, L in lv.items():
        if sum(not s for _, s, _ in L) == 0:
            continue
        for j in floors.jags([v for _, _, v in L], z, lambda P: sp.state(P) == OPEN, 64):
            at = np.array(j["at"][:2], float)
            ids = [i for i, s, v in L if not s and (v[:, :2].min(0) - 24 <= at).all() and (v[:, :2].max(0) + 24 >= at).all()]
            if ids:
                out.append(j | {"ids": ids})
    return out


def bare_walls(d: MapDoc, sp: Space | None = None, length: float = 640, height: float = 256) -> list[tuple]:
    """Flat stretches of wall with nothing standing out or set back above head height: [(room id, length, height, place)]."""
    sp, out = sp or Space(d), []
    for e in d.elements:
        p = e.params
        if e.kind != "brush" or p.get("csg") != "subtract" or p.get("group") not in (None, "", "Rooms"):
            continue
        try:
            r = detail.Room(d, e.id)
        except (ValueError, KeyError, IndexError):
            continue
        x0, y0, x1, y1 = r.box()
        if min(x1 - x0, y1 - y0) < 448 or r.height < height + 64:
            continue
        for w in r.walls:
            for a, b in w.runs(sp, r.z0 + 160, min(r.z1 - 40, r.z0 + 160 + max(96, height - 128)), 14, length):
                out.append((e.id, round(b - a), round(r.height), [round(v) for v in w.at((a + b) / 2, 0, r.z0 + 200)]))
    return out


def hazard_pits(d: MapDoc) -> list[str]:
    """Pits players can fall into that are too big, too deep to read, or dark."""
    out, L = [], [e for e in d.elements if e.kind == "light"]
    for z in d.elements:
        p = z.params
        if z.kind != "zone" or p.get("type") not in ("lava", "slime") or not p.get("pit_bounds") or p.get("vista"):
            continue
        a, b = np.array(p["pit_bounds"][0], float), np.array(p["pit_bounds"][1], float)
        top = p.get("pit_top", 0)
        # The largest hole left between the covers: covers run right across
        cov = [_box(d, e) for e in d.elements if e.kind == "brush" and e.params.get("group") == "PitCover"]
        cov = [(lo, hi) for lo, hi in cov if abs(hi[2] - top) < 2 and (hi[:2] > a + 1).all() and (lo[:2] < b - 1).all()]
        k = int(b[1] - a[1] > b[0] - a[0])
        cuts = sorted([(a[k], a[k])] + [(max(lo[k], a[k]), min(hi[k], b[k])) for lo, hi in cov] + [(b[k], b[k])])
        gap, end = 0.0, a[k]
        for u, v in cuts:
            gap, end = max(gap, u - end), max(end, v)
        size, at = gap * (b[1 - k] - a[1 - k]), [round(float(v)) for v in (*(a + b) / 2, top)]
        drop = p.get("pit_drop", 0)
        near = [e for e in L if (np.array(e.params["location"][:2]) > a - 32).all() and (np.array(e.params["location"][:2]) < b + 32).all()
                and top - drop - 160 < e.params["location"][2] < top + 32]
        bad = []
        if size > PIT_OPEN * 1.05:
            bad.append(f"a hole of {gap:.0f} x {b[1 - k] - a[1 - k]:.0f} (keep open pieces under ~256 x 448: cover='auto' lays hatched steel over the rest)")
        if drop > 144:
            bad.append(f"the fluid is {drop:.0f} down (128 is enough to keep players in)")
        if len(near) < max(1, (b - a).prod() / 180000):
            bad.append("no light in the pit's own colour inside it")
        if bad:
            out.append(f"Hazard pit #{z.id} at {at}: " + "; ".join(bad))
    return out


PIT_OPEN = 256 * 448


def lint(d: MapDoc) -> list[str]:
    sp, out = Space(d), []
    seen = set()
    for i, g, j, free, at in blocked_passages(d, sp):
        if (g, j) not in seen:
            seen.add((g, j))
            out.append(f"Passage blocked: {g} #{i} stands in opening #{j} at {at} and leaves {free} beside it. Move it off the opening")
    for i, s, at in covered_openings(d, sp)[:6]:
        out.append(f"Covered opening: {s:.0%} of the upper half of #{i} at {at} is shut right behind it by a lower ceiling or a beam. Make the opening no higher "
                   "than the lower of the two rooms, or raise that ceiling")
    J = jagged_edges(d, sp)
    if J:
        out.append(f"Jagged platform edges: {len(J)} short steps where decks meet, " + ", ".join(f"{j['at']} (#{'/#'.join(map(str, j['ids'][:3]))}, {j['len']} long)" for j in J[:5])
                   + ". Give decks that meet the same width, or run the narrower one into the middle of a straight edge (add_walkway / add_bridge push their ends in)")
    B = bare_walls(d, sp)
    if len(B) >= BARE:
        out.append(f"Bare walls: {len(B)} flat stretches of 640+ without anything standing out, " + ", ".join(f"#{i} {n} long at {at}" for i, n, _, at in sorted(B, key=lambda q: -q[1])[:5])
                   + ". shape_walls, dress_room(walls=['buttresses', 'panels', ...]), add_mass or a balcony along them")
    return out + hazard_pits(d)[:6]


BARE = 4  # CTF-Aerie, "a bit bland": four, two of them 1400 long; reviewed maps nobody called bland have 0-2
