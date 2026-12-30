"""Tight spots: floor gaps too narrow to run through and sharp solid corners, measured on the world BSP of a built map."""
from __future__ import annotations

import numpy as np

CELL = 16.0


def _grow(a: np.ndarray, r: float) -> np.ndarray:
    """Dilation by a disc of radius r cells."""
    n = int(r)
    out = np.zeros_like(a)
    X, Y = a.shape
    for dx in range(-n, n + 1):
        h = int(np.sqrt(max(0.0, r * r - dx * dx)))
        src = a[max(0, -dx):X - max(0, dx)]
        c = np.cumsum(np.pad(src, ((0, 0), (h + 1, h))), axis=1, dtype=np.int32)
        out[max(0, dx):X - max(0, -dx)] |= (c[:, 2 * h + 1:] - c[:, :Y]) > 0
    return out


def _label(a: np.ndarray) -> np.ndarray:
    lab = np.zeros(a.shape, np.int32)
    n = 0
    for s in zip(*np.nonzero(a)):
        if lab[s]:
            continue
        n += 1
        lab[s] = n
        st = [s]
        while st:
            x, y = st.pop()
            for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1), (x + 1, y + 1), (x - 1, y - 1), (x + 1, y - 1), (x - 1, y + 1)):
                if 0 <= p[0] < a.shape[0] and 0 <= p[1] < a.shape[1] and a[p] and not lab[p]:
                    lab[p] = n
                    st.append(p)
    return lab


def slots(free: np.ndarray, width: float, cell: float = CELL, own: np.ndarray | None = None) -> list[tuple]:
    """Gaps under `width` in a floor plan: strips a disc of that width doesn't fit in, touching wider floor at two separate places.
    own: cells of the floor in question; strips mostly on the steps and floors beside it belong to another level."""
    f = np.pad(free, 1)
    r = width / cell / 2
    core = ~_grow(~f, r - 0.01)
    wide = _grow(core, r + 0.5) & f
    thin = _label(f & ~wide)
    mine = None if own is None else np.pad(own, 1)
    out = []
    for k in range(1, thin.max() + 1):
        t = thin == k
        if t.sum() < 6 or mine is not None and mine[t].mean() < 0.5:
            continue
        x, y = np.nonzero(t)
        x0, x1, y0, y1 = max(0, x.min() - 2), x.max() + 3, max(0, y.min() - 2), y.max() + 3
        s = t[x0:x1, y0:y1]
        c = _label(_grow(s, 1.5) & wide[x0:x1, y0:y1])
        ends = [np.argwhere(c == j).mean(0) for j in range(1, c.max() + 1) if (c == j).sum() >= 2]
        gap = max((float(np.linalg.norm(a - b)) for i, a in enumerate(ends) for b in ends[:i]), default=0.0)
        if gap * cell >= 48:
            out.append((float(x.mean() - 1), float(y.mean() - 1), int(t.sum())))
    return out


def slots_of(solid, lo, hi, levels, width: float) -> list[dict]:
    """Slots on the floors at `levels`. solid(points) -> bool array."""
    gx, gy = np.arange(lo[0] + 7.3, hi[0], CELL), np.arange(lo[1] + 7.3, hi[1], CELL)
    P = np.stack(np.meshgrid(gx, gy, indexing="ij"), -1).reshape(-1, 2)
    out = []
    for z in levels:
        at = lambda h, Q: solid(np.c_[Q, np.full(len(Q), z + h)])  # noqa: E731, B023
        free = np.zeros(len(P), bool)
        i = np.flatnonzero(~at(28, P))
        i = i[~at(70, P[i])]
        i = i[at(-4, P[i]) | at(-20, P[i]) | at(20, P[i])]
        free[i] = True
        own = free.copy()
        # the same downwards: the deck a step below (its top 21-44 lower)
        j = np.flatnonzero(~free)
        j = j[~at(-20, P[j])]
        j = j[at(-44, P[j])]
        j = j[~at(28, P[j])]
        j = j[~at(70, P[j])]
        step = np.zeros(len(P), bool)
        step[i] = ~at(-4, P[i]) & at(-20, P[i])
        if len(j) and step.any():
            low = np.zeros(len(P), bool)
            low[j] = True
            lab = _label(low.reshape(len(gx), len(gy)))
            near = _grow(step.reshape(lab.shape), 1.5)
            free |= np.isin(lab, np.setdiff1d(np.unique(lab[near]), [0])).ravel()
        # a floor 28-44 higher is still walkable when a step leads up to it (CTF-Caldera's terrace, two steps of 16)
        j = np.flatnonzero(~free)
        j = j[at(28, P[j])]
        j = j[~at(44, P[j])]
        j = j[~at(86, P[j])]
        step = np.zeros(len(P), bool)
        step[i] = at(12, P[i])
        if len(j) and step.any():
            up = np.zeros(len(P), bool)
            up[j] = True
            lab = _label(up.reshape(len(gx), len(gy)))
            near = _grow(step.reshape(lab.shape), 1.5)
            free |= np.isin(lab, np.setdiff1d(np.unique(lab[near]), [0])).ravel()
        for x, y, n in slots(free.reshape(len(gx), len(gy)), width, own=own.reshape(len(gx), len(gy))):
            out.append({"at": [round(gx[0] + x * CELL), round(gy[0] + y * CELL), round(z)], "area": round(n * CELL * CELL)})
    return out


def floor_levels(m, share: float = 0.03) -> list[float]:
    """Heights that carry at least `share` of the flat floor of a built map."""
    area: dict = {}
    for i, n in enumerate(m.nodes):
        if n[2] > 0.99 and not m.surf_flags[n[5]] & 1:
            V = np.array(m.outline(i), float)
            if len(V) >= 3:
                a = 0.5 * abs(np.sum(V[:, 0] * np.roll(V[:, 1], -1) - np.roll(V[:, 0], -1) * V[:, 1]))
                area[round(float(n[3]) / 8) * 8] = area.get(round(float(n[3]) / 8) * 8, 0) + a
    t = sum(area.values())
    return sorted(z for z, a in area.items() if a > share * t)


def slots_of_model(m, width: float) -> list[dict]:
    import render3d
    V = np.concatenate([np.array(m.outline(i), float) for i, n in enumerate(m.nodes) if abs(n[2]) > 0.99 and len(m.outline(i)) >= 3])
    return slots_of(render3d._solid_test(m), V.min(0), V.max(0), floor_levels(m), width)


def wedges(m, limit: float = 60, high: float = 96, side: float = 48) -> list[dict]:
    """Solid corners sharper than `limit` degrees between two upright faces (players see a blade)."""
    E: dict = {}
    for i, n in enumerate(m.nodes):
        if abs(n[2]) > 0.02 or m.surf_flags[n[5]] & 0x04000009:
            continue
        V = np.array(m.outline(i), float)
        if len(V) < 3:
            continue
        nn = np.array(n[:2], float)
        for k in range(len(V)):
            a, b = V[k], V[(k + 1) % len(V)]
            if np.hypot(*(a - b)[:2]) > 1 or abs(a[2] - b[2]) < 24:
                continue
            q = V[:, :2] - a[:2]
            j = int(np.argmax(np.hypot(*q.T)))
            L = float(np.hypot(*q[j]))
            if L > 4:
                E.setdefault((round(a[0] / 2), round(a[1] / 2)), []).append((min(a[2], b[2]), max(a[2], b[2]), q[j] / L, L, nn))
    out = []
    for key, F in E.items():
        best, zs = None, []
        for i, p in enumerate(F):
            for q in F[:i]:
                z = min(p[1], q[1]) - max(p[0], q[0])
                ang = float(np.degrees(np.arccos(np.clip(p[2] @ q[2], -1, 1))))
                if z < 16 or not 4 < ang <= limit or p[2] @ q[4] > -1e-3 or q[2] @ p[4] > -1e-3:
                    continue
                zs.append((max(p[0], q[0]), min(p[1], q[1]), max(p[3], q[3])))
                best = min(best or 180, ang)
        if best and sum(b - a for a, b, _ in set(zs)) >= high and max(s for *_, s in zs) >= side:
            at = [key[0] * 2, key[1] * 2, round(min(z[0] for z in zs))]
            if not any(np.hypot(o["at"][0] - at[0], o["at"][1] - at[1]) < 24 for o in out):
                out.append({"at": at, "angle": round(best)})
    return out


def problems(unr, lifts=(), pits=()) -> list[str]:
    """Build report: sharp corners and gaps too narrow to run through. Pool maps have some of both: WARN.
    lifts: [(location, size)] - their recesses are empty in the BSP, but the plate fills them.
    pits: [(bounds, surface z)] - nobody runs on the bed of a lava pit or lake (rock columns in CTF-Caldera's lakes)."""
    import unrbsp
    m = unrbsp.world_model(unr)
    W = wedges(m, 50)
    out = [f"WARN: sharp corner ({w['angle']} deg) at {w['at']}: move the door off the chamfer, or make the chamfer smaller" for w in W[:8]]
    S = [s for s in slots_of_model(m, 192) if s["area"] >= 4000
         and not any(abs(s["at"][0] - c[0]) < z[0] / 2 + 48 and abs(s["at"][1] - c[1]) < z[1] / 2 + 48 for c, z in lifts)
         and not any(b[0][0] <= s["at"][0] <= b[1][0] and b[0][1] <= s["at"][1] <= b[1][1] and s["at"][2] < top - 24 for b, top in pits)]
    out += [f"WARN: gap under 192 wide at {s['at']} ({s['area']} uu^2): widen it to 256+ (320 round pillars) or close it" for s in S[:8]]
    return out
