"""Ramps and walkways, and the checks on them. A ramp between two platforms is a sloped slab as thick as the platforms, flush with
them on top and underneath (DM-Deck16][: 12-16 thick, 22-25 deg). Reviews of Skyline, Stormrig, Whiteout and Foxkeep: wedge blocks
hanging in the air, landing blocks, an 8 high step at the foot, ramps starting right beside a wall."""
from __future__ import annotations

import math

import numpy as np

from detail import OPEN, Space, loft, solid
from mapgen import MapDoc

BURY = 16  # how far the slope runs on below the floor at its foot: no step, and no knife edge exactly on the floor (BSP holes)
PLANK = 16
THICKEST = 64  # a deck deeper than this counts as solid ground
FRONT = 256  # free floor wanted before the foot and beyond the top of a main ramp
RAMP_GROUPS = ("Ramps", "FlagStage", "Planks", "Walkway")


def ramp(low, high, z0: float, z1: float, tex: str, side: str, group: str, thick: float | None = None, foot: str = "floor",
         base: float | None = None, bury: float = BURY, csg: str = "add", **kw) -> tuple:
    """Ramp between two level edges [(x, y), (x, y)]: z0 along `low`, z1 along `high`. thick = plank of that thickness (measured
    upright, like the decks it joins), None = solid down to `base`. foot: 'floor' = runs on into the floor, 'edge' = meets a platform's edge."""
    rise, ends = z1 - z0, []
    for (x0, y0), (x1, y1) in zip(low, high):
        at = lambda t, z: (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, z)  # noqa: E731
        f = -bury / rise
        if thick:
            E = [at(0, z0), at(1, z1), at(1, z1 - thick), at(0, z0 - thick)] if foot == "edge" else \
                [at(f, z0 - bury), at(1, z1), at(1, z1 - thick), at((thick - bury) / rise, z0 - bury)]
        elif base is None or base >= z0 - bury:
            E = [at(f, z0 - bury), at(1, z1), at(1, z0 - bury)]
        else:
            E = [at(f, z0 - bury), at(1, z1), at(1, base), at(f, base)]
        ends.append(E)
    return solid(loft(ends[0], ends[1]), csg, side or tex, group, face_textures={"top": tex} if tex else {}, tex_scale=1.0, **kw)


def deck(sp: Space, p, z: float) -> float | None:
    """Thickness of the floor at p = (x, y), surface z: 0 = no floor there, None = more than THICKEST."""
    h = np.arange(2, THICKEST + 6, 2.0)
    s = sp.state(np.c_[np.tile(p, (len(h), 1)), z - h]) != OPEN
    return None if s.all() else float(h[np.argmin(s)] - 2)


def hollow(sp: Space, high, up, z0: float, z1: float) -> bool:
    """Is anything open under the raised floor behind the top edge, down to the foot's level? Then a ramp up to it must be a slab:
    a massive back is fine only where the raised area is solid all the way down."""
    P = np.array(high, float)
    mid, up = P.mean(0), np.array(up, float)
    q = np.array([mid + (p - mid) * .8 + up * t for p in (mid, *P) for t in (8, 40, 96)])
    q = q[sp.state(np.c_[q, np.full(len(q), z1 - 4)]) != OPEN]
    if not len(q):
        return False
    h = np.arange(z0 + 4, z1 - 4, 12.0)
    return bool((sp.state(np.array([[*p, z] for p in q for z in h])) == OPEN).any()) if len(h) else False


def fit(sp: Space, low, high, z0: float, z1: float) -> dict:
    """What a ramp there joins: {'thick': plank thickness or None for solid, 'foot': 'floor' | 'edge', 'bury', 'notes'}."""
    L, H = np.array(low, float), np.array(high, float)
    a, b = L.mean(0), H.mean(0)
    run = float(np.hypot(*(b - a)))
    up = (b - a) / run
    top, before, after = deck(sp, b + up * 8, z1), deck(sp, a - up * 8, z0), deck(sp, a + up * min(24, run / 4), z0)
    ground = np.array([deck(sp, a + (b - a) * t, z0) != 0 for t in np.linspace(.1, .95, 12)])
    notes = []
    for name, P, sg, z, mid in (("top", H, 1, z1, top), ("foot", L, -1, z0, before)):
        c = [deck(sp, q + (P.mean(0) - q) * .06 + up * sg * 8, z) != 0 for q in P]
        if mid != 0 and not all(c):
            notes.append(f"WARNING: at the {name} one corner sticks out past the platform: end it on a straight edge, or join them with a level piece (add_walkway)")
        elif mid == 0:
            notes.append(f"WARNING: no floor at the {name} (z={z:.0f}) yet")
    edge = before != 0 and after == 0
    if ground.all() and not edge and not hollow(sp, high, up, z0, z1):
        t = None
    else:
        t = min([v for v in (top, before if edge else None) if v] or [PLANK])
        t = max(8, min(THICKEST, t))
    return {"thick": t, "foot": "edge" if edge else "floor", "hollow": hollow(sp, high, up, z0, z1) or not ground.all(), "bury": min(BURY, max(4, (before or 99) - 4)), "notes": notes}


def rings(points, width: float, what: str = "tunnel") -> list[tuple]:
    """[(point, across, factor)] of a path of [x, y, z] points, mitred at the bends. A piece may slope only where the path runs straight on."""
    P = [np.array(p, float) for p in points]
    ax = []
    for a, b in zip(P, P[1:]):
        L = float(np.hypot(*(b - a)[:2]))
        if L < 64:
            raise ValueError(f"{what} pieces are 64+ long")
        if abs(b[2] - a[2]) / L > .58:
            raise ValueError(f"a {what} slopes 30 deg at most")
        ax.append((b - a)[:2] / L)
    cuts = []
    for i in range(len(P)):
        if i in (0, len(P) - 1):
            t = ax[0] if i == 0 else ax[-1]
            cuts.append((np.array([-t[1], t[0]]), 1.0))
            continue
        turn = float(ax[i - 1] @ ax[i])
        if turn < -.01:
            raise ValueError(f"a {what} bends 90 deg at most at one point")
        if turn < .999 and abs(P[i][2] - P[i - 1][2]) + abs(P[i + 1][2] - P[i][2]) > 0.5:
            raise ValueError(f"point {i}: the pieces beside a bend must be level; add a straight point first and slope there")
        m = np.array([-ax[i - 1][1] - ax[i][1], ax[i - 1][0] + ax[i][0]])
        m /= np.linalg.norm(m)
        cuts.append((m, 1 / float(m @ np.array([-ax[i][1], ax[i][0]]))))
    eat = [0.0] + [width / 2 * math.tan(math.acos(max(-1.0, min(1.0, float(ax[i - 1] @ ax[i])))) / 2) for i in range(1, len(P) - 1)] + [0.0]
    for i, (a, b) in enumerate(zip(P, P[1:])):
        if float(np.hypot(*(b - a)[:2])) < eat[i] + eat[i + 1] + 32:  # the inner side of the corner would turn inside out
            raise ValueError(f"piece {i} is too short for the bends at its ends: at least {eat[i] + eat[i + 1] + 32:.0f} long at this width")
    return [(p, m, k) for p, (m, k) in zip(P, cuts)]


def tuck(sp: Space, p, out, width: float, z: float, reach: float = 160) -> float | None:
    """How far a level deck that ends at p must run on along `out` until both its corners lie inside the platform it meets: 0 if they
    do already, None if they never do (a corner would hang past the edge, CTF-Foxkeep)."""
    out = np.array(out, float)
    n = np.array([-out[1], out[0]]) * (width / 2 - 2)
    for t in np.arange(0, reach + 1, 8.0):
        q = np.array(p, float) + out * (t + 4)
        if (sp.state(np.array([[*(q + s * n), z - 4] for s in (-1, 0, 1)])) != OPEN).all():
            return float(t)
    return None


def walkway(sp: Space, points, width: float, thick: float, tex: str, side: str, group: str = "Walkway", csg: str = "add") -> tuple[list, list]:
    """Items and notes: level decks and plank ramps of one thickness along the points."""
    P = [list(map(float, p)) for p in points]
    notes, feet = [], [None, None]
    for e, (i, j) in enumerate(((0, 1), (len(P) - 1, len(P) - 2))):
        out = np.array(P[i][:2]) - P[j][:2]
        out /= np.hypot(*out)
        name = f"point {i}"
        if abs(P[i][2] - P[j][2]) < .5:
            t = tuck(sp, P[i][:2], out, width, P[i][2])
            if t is None:
                raise ValueError(f"{name}: no platform takes the whole end of the walkway at z={P[i][2]:.0f}: a corner would hang past its edge. "
                                 "Move the point so the walkway runs onto the platform, or meet a straight edge squarely")
            P[i][:2] = [float(v) for v in np.array(P[i][:2]) + out * t]
        elif P[i][2] < P[j][2]:
            f = fit(sp, _across(P[i], -out, width), _across(P[j], -out, width), P[i][2], P[j][2])
            feet[e] = f
            if deck(sp, np.array(P[i][:2]) + out * 8, P[i][2]) == 0:
                raise ValueError(f"{name}: no floor in front of the foot at z={P[i][2]:.0f}")
            notes += [n for n in f["notes"] if "at the foot" in n]
        elif any(deck(sp, np.array(q) + (np.array(P[i][:2]) - q) * .06 + out * 8, P[i][2]) == 0 for q in _across(P[i], out, width)):
            raise ValueError(f"{name}: the top of the ramp isn't flush with a straight platform edge at z={P[i][2]:.0f}")
    R, items = rings(P, width, "walkway"), []
    pts = lambda r: [tuple(float(v) for v in r[0][:2] + r[1] * r[2] * s * width / 2) for s in (1, -1)]  # noqa: E731
    for i, (a, b) in enumerate(zip(R, R[1:])):
        za, zb = a[0][2], b[0][2]
        if abs(za - zb) < .5:
            A, B = pts(a), pts(b)
            items.append(solid(loft([(*A[0], za), (*B[0], za), (*B[0], za - thick), (*A[0], za - thick)], [(*A[1], za), (*B[1], za), (*B[1], za - thick), (*A[1], za - thick)]),
                               csg, side or tex, group, face_textures={"top": tex} if tex else {}, tex_scale=1.0))
            continue
        lo, hi, e = (a, b, 0) if za < zb else (b, a, 1)
        f = feet[e] if (e == 0 and i == 0) or (e == 1 and i == len(R) - 2) else None
        items.append(ramp(pts(lo), pts(hi), min(za, zb), max(za, zb), tex, side, group, thick=thick, foot=f["foot"] if f else "edge",
                          bury=f["bury"] if f else BURY, csg=csg, route="main"))
    return items, notes


def _across(p, d, width):
    n = np.array([-d[1], d[0]]) * width / 2
    return [tuple(np.array(p[:2]) + n), tuple(np.array(p[:2]) - n)]


# ---------------------------------------------------------------- reading ramps back
def ramps(d: MapDoc, sp: Space | None = None) -> list[dict]:
    """Every sloped walking surface the tools built: id, foot and top (middle of the edge), up direction, width, slope, lip at the foot
    and whether a wedge hangs in the air."""
    sp, out = sp or Space(d), []
    for e in d.elements:
        p = e.params
        if e.kind != "brush" or p.get("csg") not in ("add", "semisolid") or not (
                p.get("shape") == "wedge" or p.get("shape") == "mesh" and (p.get("route") or p.get("group") in RAMP_GROUPS)):
            continue
        loc, polys = d.brush_polys(e)
        W = [np.array(q.verts, float) + np.array(loc, float) for q in polys]
        mid = np.vstack(W).mean(0)
        zlow = min(v[:, 2].min() for v in W)
        for V in W:
            n = np.cross(V[1] - V[0], V[2] - V[1])
            n /= max(np.linalg.norm(n), 1e-9)
            n = n if n @ (V.mean(0) - mid) > 0 else -n
            if not .7 < n[2] < .985:
                continue
            up = -n[:2] / np.hypot(*n[:2])
            s, lat = V[:, :2] @ up, np.array([-up[1], up[0]])
            z0, z1 = V[:, 2].min(), V[:, 2].max()
            ends = [V[V[:, 2] < z0 + 1], V[V[:, 2] > z1 - 1]]
            if len(ends[0]) < 2 or len(ends[1]) < 2:
                continue
            a, b = (q[:, :2].mean(0) for q in ends)
            L = float(np.ptp(s))
            T = np.arange(0, 1, 4 / max(L, 4))
            free = sp.state(np.c_[a + (b - a) * T[:, None], z0 + (z1 - z0) * T + 1.5]) == OPEN
            if not free.any():
                continue
            t = float(T[np.argmax(free)]) if not free[0] else 0.0
            foot, zf = a + (b - a) * t, z0 + (z1 - z0) * t
            zs = zf + np.arange(20, -73, -1.0)
            col = sp.state(np.c_[np.tile(foot - up * 12, (len(zs), 1)), zs]) != OPEN
            lip = float(zf - zs[np.argmax(col)]) if col.any() and not col[0] else None
            back = z1 - zlow > 40 and zlow < z0 + 1 and _own_bottom_flat(W, b - up * 8, zlow)  # solid down to its foot
            under = a + (b - a) * np.array([.4, .55, .7, .85, .97])[:, None]
            air = bool(back and (sp.state(np.c_[under, np.full(5, zlow - 4)]) == OPEN).mean() > .5)
            out.append(dict(id=e.id, group=p.get("group") or "", route=p.get("route") or ("bonus" if p.get("group") == "Planks" else "main"), foot=[*map(float, foot), float(zf)],
                            top=[*map(float, b), float(z1)], up=up, lat=lat, deg=math.degrees(math.atan2(z1 - z0, max(L, 1))), rise=float(z1 - zf),
                            width=float(np.ptp(ends[0][:, :2] @ lat)), lip=lip,
                            wedge=air, massive=bool(back and not air and z1 - zf > 40 and hollow(sp, ends[1][:, :2], up, zf, z1))))
    return out


def _own_bottom_flat(W, q, zlow) -> bool:
    """Is the brush's lowest level face right under q? (A plank's isn't: its underside slopes along.)"""
    for V in W:
        if np.ptp(V[:, 2]) < .5 and abs(V[0, 2] - zlow) < .5:
            E = np.roll(V, -1, 0) - V
            s = E[:, 0] * (q[1] - V[:, 1]) - E[:, 1] * (q[0] - V[:, 0])
            if (s >= -.1).all() or (s <= .1).all():
                return True
    return False


def room_at(sp: Space, r: dict, need: float = FRONT) -> tuple[float, float]:
    """Free run before the foot and beyond the top (a wall, or floor missing by more than a jump, ends it)."""
    got = []
    for p, dr in ((r["foot"], -r["up"]), (r["top"], r["up"])):
        T = np.arange(16, need + 1, 16.0)
        h = np.array([30.0, 60.0] + [-float(v) for v in range(2, 67, 8)])
        # just before and just after each step: a point exactly where the carves of room and doorway meet reads as closed
        s = np.logical_and(*(sp.state(np.array([[*(np.array(p[:2]) + dr * (t + o)), p[2] + v] for t in T for v in h])) == OPEN for o in (-.7, .7))).reshape(len(T), len(h))
        stop = ~s[:, :2].all(1) | s[:, 2:].all(1)
        run = float(T[np.argmax(stop) - 1]) if stop.any() and stop.argmax() else 0.0 if stop.any() else float(T[-1])
        got.append(run)
    return got[0], got[1]


def shape_faults(d: MapDoc, sp: Space | None = None, R: list | None = None) -> list[str]:
    """Steps at the foot, wedges hanging in the air, blocks for landings."""
    sp, out = sp or Space(d), []
    R = ramps(d, sp) if R is None else R
    at = lambda p: [round(float(v)) for v in p]  # noqa: E731
    seen = set()
    for r in R:
        if r["lip"] is not None and 2 < r["lip"] < 20 and r["group"] != "Planks" and ("l", r["id"]) not in seen:
            seen.add(("l", r["id"]))
            out.append(f"Step at a ramp: #{r['id']} starts {r['lip']:.0f} above the floor at {at(r['foot'])}. The slope has to run into the floor "
                       "(add_stairs(style='ramp') and add_walkway do that)")
        if r["wedge"] and ("w", r["id"]) not in seen:
            seen.add(("w", r["id"]))
            out.append(f"Floating wedge: ramp #{r['id']} at {at(r['top'])} hangs in the air as a wedge block. Between two platforms a ramp is a slab as "
                       "thick as they are, flush on top and underneath: add_walkway")
        if r["massive"] and ("m", r["id"]) not in seen:
            seen.add(("m", r["id"]))
            out.append(f"Massive ramp: #{r['id']} at {at(r['top'])} is solid to the ground, but the floor it leads to is open underneath. A solid back is right only "
                       "where the raised area is solid all the way down; otherwise a slab: add_walkway, or add_stairs(style='ramp')")
    ends = [(p, r) for r in R if r["group"] != "FlagStage" for p in (r["foot"], r["top"])]
    for e in d.elements:
        p = e.params
        if e.kind != "brush" or p.get("csg") not in ("add", "semisolid") or p.get("shape") == "sheet" or not ends or p.get("group") in ("FlagStage", "Stairs"):
            continue
        loc, polys = d.brush_polys(e)
        V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
        lo, hi = V.min(0), V.max(0)
        w = hi - lo
        if not (96 <= w[2] and 96 <= min(w[:2]) and max(w[:2]) <= 448):
            continue
        near = [r["id"] for q, r in ends if r["id"] != e.id and abs(q[2] - hi[2]) < 3 and (np.array(q[:2]) > lo[:2] - 6).all() and (np.array(q[:2]) < hi[:2] + 6).all()]
        if len(set(near)) < 2:
            continue
        c = (lo + hi) / 2
        side = [np.array([c[0] + sx * (w[0] / 2 + 8), c[1] + sy * (w[1] / 2 + 8), hi[2] - 60]) for sx, sy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        if (sp.state(np.array(side)) == OPEN).sum() >= 1:
            out.append(f"Block landing: #{e.id} at {at(c)} is a {w[2]:.0f} high block between ramps #{sorted(set(near))}. Make flights and landing one "
                       "add_walkway: a slab, open underneath")
    return out
