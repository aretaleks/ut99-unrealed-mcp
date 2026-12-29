"""Outlines of raised floors: short steps in the edge of a platform (Aerie, Foxkeep) that players catch on and that look unfinished.
Works on any list of level convex polygons: floor faces of a built BSP or the top faces of a project's brushes."""
from __future__ import annotations

import math

import numpy as np

JAG = (6, 112)  # length of an edge piece between an outer and an inner corner that reads as a jag


def _exposed(P: list[np.ndarray]) -> list[tuple]:
    """Edge pieces of counter-clockwise polygons (x, y) that no other polygon covers from outside: (start, end)."""
    out = []
    lo, hi = np.array([p.min(0) for p in P]), np.array([p.max(0) for p in P])
    for i, p in enumerate(P):
        near = [j for j in np.flatnonzero((lo <= hi[i] + 1).all(1) & (hi >= lo[i] - 1).all(1)) if j != i]
        for a, b in zip(p, np.roll(p, -1, 0)):
            L = float(np.hypot(*(b - a)))
            if L < 1:
                continue
            u = (b - a) / L
            o = a + np.array([u[1], -u[0]]) * .5  # just outside
            cover = []
            for j in near:
                q = P[j]
                e = np.roll(q, -1, 0) - q
                # inside q: cross(e, x - q) >= 0 for x = o + u t
                c0 = e[:, 0] * (o[1] - q[:, 1]) - e[:, 1] * (o[0] - q[:, 0])
                c1 = e[:, 0] * u[1] - e[:, 1] * u[0]
                t0, t1 = 0., L
                for k0, k1 in zip(c0, c1):
                    if abs(k1) < 1e-9:
                        if k0 < 0:
                            t0, t1 = 1., 0.
                            break
                    elif k1 > 0:
                        t0 = max(t0, -k0 / k1)
                    else:
                        t1 = min(t1, -k0 / k1)
                if t1 - t0 > .5:
                    cover.append((t0, t1))
            t = 0.
            for c0, c1 in sorted(cover):
                if c0 - t > 1.5:
                    out.append((a + u * t, a + u * c0))
                t = max(t, c1)
            if L - t > 1.5:
                out.append((a + u * t, a + u * L))
    return out


def outline(P: list[np.ndarray]) -> list[dict]:
    """Edges of the union, straight pieces joined: start, end, length, turn at each end (degrees, + = outer corner)."""
    S = [[np.array(a), np.array(b)] for a, b in _exposed(P)]
    d = lambda s: (s[1] - s[0]) / max(np.hypot(*(s[1] - s[0])), 1e-9)  # noqa: E731
    joined = True
    while joined:
        joined = False
        A = np.array([s[0] for s in S]) if S else np.zeros((0, 2))
        for i, s in enumerate(S):
            for j in np.flatnonzero(np.abs(A - s[1]).max(1) < 2.5):
                if j != i and float(d(s) @ d(S[j])) > .9995:
                    s[1] = S[j][1]
                    S.pop(j)
                    joined = True
                    break
            if joined:
                break
    if not S:
        return []
    A, B = np.array([s[0] for s in S]), np.array([s[1] for s in S])
    out = []
    for i, s in enumerate(S):
        u = d(s)
        turn = []
        for near, end in ((np.abs(B - s[0]).max(1) < 3, 0), (np.abs(A - s[1]).max(1) < 3, 1)):
            near[i] = False
            js = np.flatnonzero(near)
            if len(js) != 1:
                turn.append(None)
                continue
            v = d(S[js[0]])
            p, q = (v, u) if end == 0 else (u, v)
            turn.append(math.degrees(math.atan2(p[0] * q[1] - p[1] * q[0], p @ q)))
        out.append({"a": s[0], "b": s[1], "len": float(np.hypot(*(s[1] - s[0]))), "turn": turn, "u": u})
    return out


def jags(P: list, z: float, is_open, drop: float = 40) -> list[dict]:
    """Short pieces of the outline of the floor at height z with an outer corner at one end and an inner one at the other,
    where the edge falls `drop` or more. is_open(points) -> bool array."""
    Q = []
    for p in P:
        p = np.asarray(p, float)[:, :2]
        a = sum(p[i - 1][0] * p[i][1] - p[i][0] * p[i - 1][1] for i in range(len(p)))
        if abs(a) > 200:
            Q.append(p if a > 0 else p[::-1])
    out = []
    for s in outline(Q):
        t0, t1 = s["turn"]
        if not JAG[0] <= s["len"] <= JAG[1] or t0 is None or t1 is None or min(abs(t0), abs(t1)) < 25 or t0 * t1 > 0:
            continue
        n = np.array([s["u"][1], -s["u"][0]])
        m = (s["a"] + s["b"]) / 2 + n * 6
        if is_open(np.array([[*m, z + 8], [*m, z + 60], [*m, z - 8], [*m, z - drop]])).all():
            out.append({"at": [round(float(v)) for v in m] + [round(z)], "len": round(s["len"])})
    return out
