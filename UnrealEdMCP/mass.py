"""Big structural shapes that break up open rooms (CTF-Longhaul-v2: "feels a bit empty, not necessarily to be filled with props, but
geometrical features that cover excess openness"; CTF-Broodship-v2: bare cuboids in the middle). Convex pieces, semisolid."""
from __future__ import annotations

import math

import numpy as np

from detail import loft, solid

KINDS = {
    "ribcage": "pairs of curved ribs growing out of both long walls and meeting under the ceiling (alien hulls, caves, crypts)",
    "claws": "a ring of 3-8 curved claws round a spot, leaning in over it (a flag, a lift, a hole in the floor)",
    "flare": "eight-sided column, wide at floor and ceiling, narrow in the middle",
    "blade": "sloping wall: long at the foot, short at the top; hides a view and is never a cuboid",
    "arch": "wall with a passage through it, leaning legs and cut upper corners",
    "bulkhead": "mass hanging from the ceiling with cut lower corners: closes the open volume over a room, players run under it",
    "tower": "truss tower of four posts with crossed braces; see-through",
    "pylon": "battered block with four leaning sides (Egypt, castles)",
}
GROUP = "Mass"


class _F:
    """x = along, y = across, turned by yaw round `at`."""

    def __init__(self, at, yaw):
        self.at, a = at, math.radians(yaw)
        self.c, self.s = round(math.cos(a), 9), round(math.sin(a), 9)

    def p(self, x, y, z):
        return (round(self.at[0] + x * self.c - y * self.s, 3), round(self.at[1] + x * self.s + y * self.c, 3), round(z, 3))


def _elev(F, prof, y0, y1, tex, trim=None):
    """Outline [(x, z)] in the elevation, from y0 to y1."""
    return solid(loft([F.p(x, y0, z) for x, z in prof], [F.p(x, y1, z) for x, z in prof]), "semisolid", tex, GROUP, tex_scale=1.0, design=trim or "")


def _curve(F, pts, t0, t1, w, tex):
    """Curved rib through [(x, z)], t0 thick at the foot and t1 at the tip, w wide. Both long edges stay parallel to y, so all faces are flat."""
    P = np.array(pts, float)
    d = np.gradient(P, axis=0)
    n = np.c_[-d[:, 1], d[:, 0]] / np.hypot(*d.T)[:, None]
    n[0] = (np.sign(n[0][0]) or 1.0, 0)  # foot flat on the floor
    out = []
    ring = []
    for i, (p, m) in enumerate(zip(P, n)):
        t = (t0 + (t1 - t0) * i / (len(P) - 1)) / 2
        a, b = p - m * t, p + m * t
        ring.append([F.p(a[0], -w / 2, a[1]), F.p(b[0], -w / 2, b[1]), F.p(b[0], w / 2, b[1]), F.p(a[0], w / 2, a[1])])
    for a, b in zip(ring, ring[1:]):
        out.append(solid(loft(a, b), "semisolid", tex, GROUP, tex_scale=1.0))
    return out


def build(kind: str, at, z0: float, *a, **k) -> list[tuple]:
    out = _build(kind, at, z0, *a, **k)
    for _, p in out:
        p["wall_base"] = z0  # pieces of one shape share the height their texture starts at
    return out


def _build(kind: str, at, z0: float, z1: float, yaw: float, length: float, width: float, thickness: float, count: int, tex: str, trim: str) -> list[tuple]:
    if kind not in KINDS:
        raise ValueError(f"kind: {list(KINDS)}")
    F, H = _F(at, yaw), z1 - z0
    b, t = z0 - 16, z1 + 16  # into floor and ceiling: no face in their planes
    if H < 160:
        raise ValueError("160+ between floor_z and top_z")
    if kind == "flare":
        R, r = max(length, 96) / 2, max(length, 96) / 2 * .55
        ring = lambda q, z: [F.p(q * math.cos(a), q * math.sin(a), z) for a in np.arange(8) * math.pi / 4 + math.pi / 8]  # noqa: E731
        lv = [(b, R), (z0 + 32, R), (z0 + H * .36, r), (z1 - H * .3, r), (t, R * 1.15)]
        return [solid(loft(ring(q0, a), ring(q1, c)), "semisolid", trim if i == 2 else tex, GROUP, tex_scale=1.0) for i, ((a, q0), (c, q1)) in enumerate(zip(lv, lv[1:]))]
    if kind == "pylon":
        k = min(H * .16, length * .2, thickness * .25)
        ring = lambda e, z: [F.p(sx * (length / 2 - e), sy * (thickness / 2 - e), z) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]  # noqa: E731
        cap = z1 - 24
        return [solid(loft(ring(0, b), ring(k, cap)), "semisolid", tex, GROUP, tex_scale=1.0),
                solid(loft(ring(k - 12, cap), ring(k - 12, z1)), "semisolid", trim, GROUP, tex_scale=1.0)]
    if kind == "blade":
        k = min(length * .28, H * .7)
        x = length / 2
        foot = 16
        return [_elev(F, [(-x, b), (x, b), (x, z0 + foot), (x - k, z1), (-x + k * .45, z1), (-x, z0 + H * .45)], -thickness / 2, thickness / 2, tex),
                _elev(F, [(-x - 8, b), (x + 8, b), (x + 8, z0 + foot - 4), (-x - 8, z0 + foot - 4)], -thickness / 2 - 8, thickness / 2 + 8, trim)]
    if kind == "bulkhead":
        x, c = length / 2, min(length * .22, H * .6)
        return [_elev(F, [(-x, t), (-x, z0 + c), (-x + c, z0), (x - c, z0), (x, z0 + c), (x, t)], -thickness / 2, thickness / 2, tex),
                _elev(F, [(-x + c + 8, z0 - 8), (x - c - 8, z0 - 8), (x - c - 8, z0 + 8), (-x + c + 8, z0 + 8)], -thickness / 2 + 16, thickness / 2 - 16, trim)]
    if kind == "arch":
        w = width / 2
        h = min(max(208, H * .5), 288)
        if w < 112 or length < width + 128:
            raise ValueError("the passage (width) is 224+ and the wall (length) at least 128 longer")
        if H < h + 64:
            raise ValueError(f"an arch needs {h + 64:.0f} of height")
        x, c = length / 2, 56
        y = thickness / 2
        out = [_elev(F, [(s * w, b), (s * x, b), (s * x, z0 + h), (s * (w + 24), z0 + h), (s * (w + 24), z0 + h * .55)][::s], -y, y, tex) for s in (1, -1)]
        out.append(_elev(F, [(-x, z0 + h), (x, z0 + h), (x, t), (-x, t)], -y, y, tex))
        out += [_elev(F, [(s * (w + 24), z0 + h - c), (s * (w + 24), z0 + h), (s * (w + 24 - c), z0 + h)][::s], -y - 8, y + 8, trim) for s in (1, -1)]
        return out
    if kind == "tower":
        x, y, p = length / 2, max(width, 64) / 2, 12
        out = []
        for sx in (1, -1):
            for sy in (1, -1):
                c = [(sx * x + a * p, sy * y + q * p) for a, q in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
                out.append(solid(loft([F.p(*q, b) for q in c], [F.p(*q, t) for q in c]), "semisolid", tex, GROUP, tex_scale=1.0))
        n = max(1, round(H / 224))
        h = H / n

        def bar(p0, p1, w):  # flat bar between the inner sides of two posts
            (x0, y0, a), (x1, y1, c) = p0, p1
            u = np.array([x1 - x0, y1 - y0]) / math.hypot(x1 - x0, y1 - y0)
            v = np.array([-u[1], u[0]]) * 4
            end = lambda X, Y, Z: [F.p(X + s * v[0], Y + s * v[1], Z + k * w) for s, k in ((-1, -1), (1, -1), (1, 1), (-1, 1))]  # noqa: E731
            out.append(solid(loft(end(x0, y0, a), end(x1, y1, c)), "semisolid", trim, GROUP, tex_scale=1.0))
        for i in range(n):
            lo, hi = z0 + i * h + 24, z0 + (i + 1) * h - 24
            up = i % 2 == 0  # one brace a side and storey, turning: crossing bars would cut each other
            for s in (1, -1):
                bar((-x + p, s * y, lo if up else hi), (x - p, s * y, hi if up else lo), 7)
                bar((s * x, -y + p, hi if up else lo), (s * x, y - p, lo if up else hi), 7)
        return out
    if kind == "claws":  # length = diameter at the feet
        R, n, out = length / 2, max(3, min(8, count)), []
        if R < 128:
            raise ValueError("claws stand on a ring 256+ across (length)")
        for i in range(n):
            a = yaw + 360 * (i + .5) / n
            G = _F(at, a)
            pts = [(R * (1 + .10 * math.sin(math.pi * q)) if q < .5 else R * (1.10 - .75 * (q - .5) / .5 * (q - .5) / .5), z0 - 16 + (H + 16) * q) for q in np.linspace(0, 1, 6)]
            out += _curve(G, pts, thickness, max(12, thickness * .3), max(20, thickness * .6), tex)
        return out
    # ribcage: length along the room, width = wall to wall
    out, W = [], width / 2
    n = max(2, count or round(length / 320))
    for i in range(n):
        x = -length / 2 + length * (i + .5) / n
        for s in (1, -1):
            G = _F(F.p(x, 0, 0)[:2], yaw + 90 * s)
            r = W + 8
            pts = [(r - thickness * .25 - (r - 40) * (1 - math.cos(q)), z0 - 16 + (H + 8) * math.sin(q)) for q in np.linspace(0, math.pi / 2, 7)]
            out += _curve(G, pts, thickness, thickness * .5, max(24, thickness * .7), tex)
    return out
