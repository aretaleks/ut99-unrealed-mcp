"""Structure between wall and ceiling, after Overflow, Acrony, BrokenLimits, Grudge and Cybrosis][ (research/wall_tops.py). On played maps it
reaches 72-256 into the room (median 160); generated trims stopped at 24-72, so walls looked flat however many trims they had."""
from __future__ import annotations

import math

import numpy as np

from detail import OPEN, Room, Space, loft, solid
from mapgen import MapDoc

KINDS = {
    "frames": "Overflow: piers up the wall, a slanted knee and a beam across the ceiling to the other wall, one solid-looking frame",
    "braces": "BrokenLimits, Acrony: slanted struts from the wall up to the ceiling, open behind",
    "attic": "Grudge: the upper wall slopes in like a roof, in a second material, with rafters on it",
    "jetty": "Grudge, Cybrosis][: the upper wall hangs forward as a band in a second material, carried on brackets",
}
CLEAR = 176  # free height kept under every piece


OUT = np.array([8, 24, 40, 56, 72, 96, 128, 160, 192, 256.0])


def tops(solid, spots, dirs: int = 24) -> dict:
    A = np.arange(dirs) * 2 * np.pi / dirs
    D = np.c_[np.cos(A), np.sin(A)]
    H = np.arange(16, 1025, 16.0)
    R = np.arange(16, 1401, 8.0)
    rows, wide = [], []
    for x, y, z in spots:
        P = np.concatenate([np.c_[np.array([x, y]) + d * R[:, None], np.full(len(R), z)] for d in D])
        s = solid(P).reshape(dirs, -1)
        W = np.where(s.any(1), R[np.argmax(s, 1)], 0)
        # exact distance along two rays 2 degrees apart: the wall's direction there
        F = np.arange(-10, 40, 1.0)
        E = np.stack([np.c_[np.cos(A + e), np.sin(A + e)] for e in (-.0175, 0, .0175)])
        t = solid(np.concatenate([np.c_[np.array([x, y]) + E[e, i] * (W[i] + F)[:, None], np.full(len(F), z)] for i in range(dirs) for e in range(3)])).reshape(dirs, 3, -1)
        X = np.where(t.any(2), W[:, None] + F[np.argmax(t, 2)], np.nan)
        for i, d in enumerate(D):
            if not s[i].any() or np.isnan(X[i]).any():
                continue
            w = X[i, 1]
            q = E[2, i] * X[i, 2] - E[0, i] * X[i, 0]
            nrm = np.array([q[1], -q[0]]) / max(np.hypot(*q), 1e-6)
            nrm = nrm if nrm @ d > 0 else -nrm
            if nrm @ d < .4:  # an edge or a corner, no wall
                continue
            if w < 288:
                continue

            def drop(q, out):  # ceiling height above eye level over points `out` from the wall
                c = solid(np.concatenate([np.c_[np.tile(q - d * o, (len(H), 1)), z + H] for o in out])).reshape(len(out), -1)
                return np.where(c.any(1), H[np.argmax(c, 1)], 1040.0)
            base = np.array([x, y]) + d * (w - 1)
            d = nrm  # straight out of the wall from here on
            c = drop(base, OUT)
            top = c[-1]
            if top > 1000 or top < 128 or c[0] < 96:  # sky or shaft, low passage, a ledge or door head
                rows.append((0, 0, 0, 0) if 128 <= top <= 1000 else None)
                continue
            low = top - c
            if low[0] < 32:
                rows.append((0, 0, 0, 0))
                continue
            k = int(np.argmax(low < 16)) if (low < 16).any() else len(OUT) - 1
            mid = low[:k + 1]
            sloped = len(np.unique(mid)) >= 3 and (np.diff(mid) <= 0).all() and np.abs(np.diff(mid)).max() < .8 * low[0]
            rows.append((1, int(sloped), OUT[k], low[0]))
            u, run = np.array([-d[1], d[0]]), 0
            for sg in (1, -1):
                for t in np.arange(16, 400, 16):
                    if drop(base + sg * t * u, [8])[0] > top - 24:
                        break
                    run += 16
            wide.append(run + 16)
    T = np.array([r for r in rows if r is not None], float)
    if not len(T):
        return {}
    J = T[T[:, 0] > 0]
    pc = lambda v, q: round(float(np.percentile(v, q))) if len(v) else None  # noqa: E731
    return {"walls": len(T), "joined": round(float(T[:, 0].mean()), 2), "sloped": round(float(T[:, 1].mean()), 2), "square": round(float((T[:, 0] - T[:, 1]).mean()), 2),
            "depth": [pc(J[:, 2], 50), pc(J[:, 2], 90)], "drop": [pc(J[:, 3], 50), pc(J[:, 3], 90)], "pieces": pc(np.array(wide), 50),
            "deep": round(float(((T[:, 0] > 0) & (T[:, 2] >= 96)).mean()), 2)}


def _g8(v: float) -> float:
    return round(v / 8) * 8


def _bar(w, u: float, half: float, prof: list, tex: str, csg: str = "semisolid") -> tuple:
    """Upright slice of the wall section: prof = convex [(out, z), ...], from u - half to u + half."""
    return solid(loft([w.at(u - half, s, z) for s, z in prof], [w.at(u + half, s, z) for s, z in prof]), csg, tex, "DetailTop")


def _spans(sp: Space, w, z_low: float, z1: float, reach: float, least: float) -> list[tuple[float, float]]:
    """Stretches of the wall where everything from z_low to the ceiling is free `reach` deep, the wall and the ceiling are there, and
    players keep CLEAR below."""
    n = max(1, round(w.length / 8))
    us = -w.length / 2 + (np.arange(n) + .5) * w.length / n
    S = np.arange(4, reach + 8, max(12, reach / 8))
    Z = np.r_[np.arange(z_low - CLEAR, z1 - 2, 24), z1 - 2]
    st = sp.state(np.array([w.at(u, s, z) for u in us for s in S for z in Z])) == OPEN
    ok = st.reshape(n, -1).all(1)
    ok &= (sp.state(np.array([w.at(u, -3, z) for u in us for z in (z_low + 4, (z_low + z1) / 2, z1 - 4)])) != OPEN).reshape(n, 3).all(1)
    ok &= (sp.state(np.array([w.at(u, s, z1 + 3) for u in us for s in S])) != OPEN).reshape(n, -1).all(1)
    out, i, step = [], 0, w.length / n
    while i < n:
        j = i
        while j < n and ok[j]:
            j += 1
        if j > i and (j - i) * step >= least:
            out.append((-w.length / 2 + i * step, -w.length / 2 + j * step))
        i = max(j, i + 1)
    return out


def _backed(sp: Space, w, u: float, half: float, za: float, zb: float) -> bool:
    """Is there wall behind the whole piece? In front of a doorway the space is just as free, but the piece would stand in the way."""
    P = np.array([w.at(u + q, -3, z) for q in np.linspace(-half, half, 5) for z in np.arange(za + 4, zb, 16)])
    return bool((sp.state(P) != OPEN).all())


def build(d: MapDoc, room: Room, kind: str, T: dict, reach: float = 0, drop: float = 0, spacing: float = 320, only: list[int] | None = None,
          texture: str = "", beam: str = "") -> tuple[list[tuple], list[str]]:
    if kind not in KINDS:
        raise ValueError(f"kind: {list(KINDS)}")
    if room.sky:
        raise ValueError(f"#{room.id} has a sky ceiling: nothing to join the walls to")
    x0, y0, x1, y1 = room.box()
    short, H = min(x1 - x0, y1 - y0), room.height
    reach = _g8(reach or max(96, min(192, short * .2)))
    drop = _g8(drop or max(96, min({"attic": 192, "jetty": 144}.get(kind, 208), H - 16 - CLEAR)))
    if not 64 <= reach <= 256 or reach * 2 + 96 > short:
        raise ValueError(f"reach is 64-256 and must leave 96+ between both sides: #{room.id} is {short:.0f} across")
    if H - drop < CLEAR + 16 or drop < 64:
        raise ValueError(f"#{room.id} is {H:.0f} high: {CLEAR + 16} must stay free under the pieces and they need 64+ of height")
    sp, z0, z1 = Space(d), room.z0, room.z1
    zk, out, notes = z1 - drop, [], []
    walls = [(i, w) for i, w in enumerate(room.walls) if not only or i in only]
    if kind in ("attic", "jetty"):
        skin = texture or T["recess"]
        rib = beam or T["beam"]
        for _i, w in walls:
            for a, b in _spans(sp, w, zk, z1, reach, 192):
                # mitred where it reaches a corner of the room, slanted at a free end
                sec = [(0, zk), (reach, z1), (0, z1)] if kind == "attic" else [(0, zk), (reach * .5, zk), (reach * .5, z1), (0, z1)]
                out_ = reach if kind == "attic" else reach * .5
                ends = []
                for at, corner, k in ((a, a <= .01 - w.length / 2 + 8, w.k0), (b, b >= w.length / 2 - 8.01, w.k1)):
                    ends.append(k if corner and k > 0 else 0.0)
                a, b = (-w.length / 2 if ends[0] else a), (w.length / 2 if ends[1] else b)
                if b - a - sum(ends) * out_ < 96:
                    continue
                A, B = [w.at(a + ends[0] * s, s, z) for s, z in sec], [w.at(b - ends[1] * s, s, z) for s, z in sec]
                # solid, not semisolid (frames too): two semisolids meeting face to face came out partly hollow in the built BSP, and no build check saw it
                out.append(solid(loft(A, B), "add", skin, "DetailTop", tex_scale=1.0))
                lo, hi = a + ends[0] * out_ + 24, b - ends[1] * out_ - 24
                n = max(1, round((hi - lo) / (spacing if kind == "attic" else min(spacing, 192))))
                for k in range(n):
                    u = _g8((lo + (hi - lo) * (k + .5) / n) + w.length / 2) - w.length / 2
                    if kind == "attic":  # rafter: stands 16 proud of the slope, foot on the wall below it
                        out.append(_bar(w, u, 16, [(0, zk - 16 * drop / reach), (reach + 16, z1), (0, z1)], rib))
                    elif _backed(sp, w, u, 20, zk - 60, zk):  # bracket under the hanging wall, not in the top of a doorway
                        out.append(_bar(w, u, 12, [(0, zk - 56), (8, zk - 56), (reach * .5 - 8, zk - 16), (reach * .5 - 8, zk), (0, zk)], rib))
        if not out:
            notes.append(f"#{room.id}: no free stretch of wall")
        return out, notes
    skin, across = texture or (T["relief"] if kind == "frames" else T["beam"]), 0 if x1 - x0 <= y1 - y0 else 1
    half, t = (32, 40) if kind == "frames" else (20, 40)
    made = 0
    for _i, w in walls:
        sq = max(abs(w.n[0]), abs(w.n[1])) > .999
        if kind == "frames" and (not sq or abs(w.n[across]) < .5):
            continue  # frames span the short way
        spans = _spans(sp, w, zk, z1, reach, 2 * half + 32)
        n = max(1, round(w.length / spacing))
        for k in range(n):
            u = _g8(w.length * (k + .5) / n) - w.length / 2
            if not any(a + half + 8 <= u <= b - half - 8 for a, b in spans):
                continue
            made += 1
            if kind == "braces":
                out.append(_bar(w, u, half, [(0, zk), (reach, z1), (reach - t, z1), (0, zk + t * drop / reach)], skin))
                continue
            G = np.array([w.at(u + q, s, z) for q in (-half - 8, 0, half + 8) for s in (6, 40) for z in np.arange(z0 + 4, zk, 24)])
            if (sp.state(G) == OPEN).all() and _backed(sp, w, u, half + 24, z0, zk):  # a pier to the floor where nothing is in the way, 45 degree flanks
                foot = [(u - half - 24, 0), (u + half + 24, 0), (u + half, 24), (u - half, 24)]
                out.append(solid(loft([w.at(q, s, z0) for q, s in foot], [w.at(q, s, zk) for q, s in foot]), "add", skin, "DetailTop"))
            out.append(_bar(w, u, half, [(0, zk), (24, zk), (reach, z1 - t), (reach, z1), (0, z1)], skin, "add"))
            # the beam to the other side, from the first of both walls only if a knee waits over there as well
            s = np.arange(reach + 4, 2400, 8.0)
            free = sp.state(np.array([w.at(u, q, z1 - t / 2) for q in s])) == OPEN
            far = float(s[np.argmin(free)]) - 4 if not free.all() else 0
            opposite = next((v for v in room.walls if v.n[0] * w.n[0] + v.n[1] * w.n[1] < -.999 and abs((v.mid[0] - w.mid[0]) * w.n[0] + (v.mid[1] - w.mid[1]) * w.n[1] - far) < 12), None)
            end = _g8(far)
            if opposite is not None:
                p = w.at(u, far, 0)
                v = (p[0] - opposite.mid[0]) * opposite.a[0] + (p[1] - opposite.mid[1]) * opposite.a[1]
                on = [q for q in walls if q[1] is opposite]
                knee = on and any(_g8(opposite.length * (m + .5) / max(1, round(opposite.length / spacing))) - opposite.length / 2 == v for m in range(max(1, round(opposite.length / spacing)))) \
                    and any(a + half + 8 <= v <= b - half - 8 for a, b in _spans(sp, opposite, zk, z1, reach, 2 * half + 32))
                if knee:
                    end = _g8(far) - reach
                    if w.n[across] < 0:
                        continue  # built from the other wall
            P = np.array([w.at(u + q, s_, z) for q in (-half + 2, half - 2) for s_ in np.arange(reach + 4, end - 2, 24) for z in (z1 - t - 2, z1 - 4, z1 - t - CLEAR)]) if end - reach > 32 else None
            if P is not None and (sp.state(P) == OPEN).all():
                out.append(_bar(w, u, half, [(reach, z1 - t), (end, z1 - t), (end, z1), (reach, z1)], skin, "add"))
    if not made:
        notes.append(f"#{room.id}: no free place for {kind}")
    return out, notes
