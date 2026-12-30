"""Flag stands, room outlines, planks, tunnels and force fields measured on the liked maps (review of the ten-map test, batch 1:
two flag stands felt the same, every room was a rectangle, every climb a stair)."""
from __future__ import annotations

import math

import numpy as np

import detail
import walkways
from detail import loft, slab, solid
from mapgen import PF_NOTSOLID, PF_TRANSLUCENT, PF_TWOSIDED, PF_UNLIT, MapDoc

RUN = 2.2  # length of a main ramp per unit of height: 24 deg (pool: 20-28)
DIRS = {"east": (1, 0), "north": (0, 1), "west": (-1, 0), "south": (0, -1)}

# What the flag stands of the liked maps are (seen from above, research/flag_rooms.py):
DESIGNS = {
    "walk": "Duku: the flag stands in the back of a raised walk that runs round three sides of a lower pit",
    "ramp": "Nuance99: a deep platform across the whole back, a wide ramp falling away in front, narrow side ramps going up to ledges",
    "ledge": "Iztac / Anfractuous: a cut-cornered ledge jutting from the back wall off centre, a diagonal ramp down, a column in front",
    "pier": "after Talya: a raised back half, a walk leading forward from it beside a screen, lower ground in both front corners",
    "ruin": "Rune: a hall split by broken walls in front of and behind the flag, a raised terrace along one side",
    "cradle": "own design: an eight-sided dish under curved claws",
    "prow": "own design: a ship's bow pointing at the attackers",
    "pillars": "Acrony: a platform between two heavy leaning pillars, ramps falling off its sides and a tapering one in front",
}


class Frame:
    """u = from the back wall towards the attackers, v = to the left of that, both from the middle of the back wall."""

    def __init__(self, lo, hi, facing: str):
        if facing not in DIRS:
            raise ValueError(f"facing: {list(DIRS)} (where the flag looks: away from the back wall)")
        self.d = DIRS[facing]
        self.l = (-self.d[1], self.d[0])
        mid = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2]
        k = 0 if self.d[0] else 1
        self.D, self.W = hi[k] - lo[k], hi[1 - k] - lo[1 - k]
        mid[k] = lo[k] if self.d[k] > 0 else hi[k]
        self.o = mid

    def xy(self, u, v):
        return (self.o[0] + self.d[0] * u + self.l[0] * v, self.o[1] + self.d[1] * u + self.l[1] * v)


def g16(v: float) -> float:
    return round(v / 16) * 16


def stand(d: MapDoc, room: "detail.Room", design: str, facing: str, h: float, T: dict, floor: str, edge: str, side: int = 1) -> tuple[list, tuple, dict]:
    """Items, flag spot (x, y, floor z) and the levels doors can use. side = 1 / -1 swaps left and right."""
    pts = np.array(room.outline, float)
    F = Frame(pts.min(0), pts.max(0), facing)
    z, D, W, g = room.z0, F.D, F.W, "FlagStage"
    base, top, out = z - 16, z + h, []
    run = g16(math.ceil(RUN * h / 16) * 16)
    if side not in (1, -1):
        raise ValueError("side is 1 or -1")

    def plate(uv, zt=top, tex=floor):
        out.append(slab([F.xy(u, v * side) for u, v in uv], base, zt, "add", edge, g, face_textures={"top": tex}, tex_scale=1.0))

    def rect(u0, u1, v0, v1, zt=top):
        plate([(u0, v0), (u1, v0), (u1, v1), (u0, v1)], zt)

    def ramp(low, high, za, zb):
        out.append(walkways.ramp([F.xy(u, v * side) for u, v in low], [F.xy(u, v * side) for u, v in high], za, zb, floor, edge, g, base=base, route="main"))

    def pillar(u, v, r0, r1, tex=None):
        q = lambda r, zz: [(*F.xy(u + a * r, v * side + b * r), zz) for a, b in ((-1, -.45), (-.45, -1), (.45, -1), (1, -.45), (1, .45), (.45, 1), (-.45, 1), (-1, .45))]  # noqa: E731
        # straight shaft on a wider base: a taper turns every side by another angle and the texture steps at each corner
        out.append(solid(loft(q(r0, z - 16), q(r0, top + 48)), "add", tex or T["relief"], "FlagPillar"))
        out.append(solid(loft(q(r1, z), q(r1, room.z1 + 16)), "add", tex or T["relief"], "FlagPillar"))
    B, w2 = 16, W / 2 + 16  # into the walls: no face in a wall's plane
    need = {"walk": (832, 864), "ramp": (384 + run + 192, 832), "ledge": (352 + run + 256, 832), "pier": (896, 896), "ruin": (832, 768), "pillars": (896, 1200),
            "cradle": (g16(2 * (400 + run * .6)), g16(2 * (400 + run * .6))), "prow": (944, 2 * (240 + run) + 64)}[design]
    if D < need[0] or W < need[1]:
        raise ValueError(f"'{design}' needs a room {need[0]:.0f} deep (along {facing}) and {need[1]} wide; this one is {D:.0f} x {W:.0f}")
    if design == "walk":
        b, s, c = 272, 240, 96
        rect(-B, b, -w2, w2)
        for sg in (1, -1):
            v = [sg * (W / 2 - s), sg * w2]
            rect(b, D + B, min(v), max(v))
            tri = [(b, sg * (W / 2 - s)), (b + c, sg * (W / 2 - s)), (b, sg * (W / 2 - s - c))]
            plate(tri if sg < 0 else tri[::-1])
        ramp([(b + run, -W / 2 + s), (b + run, -W / 2 + s + 192)], [(b, -W / 2 + s), (b, -W / 2 + s + 192)], z, top)
        e = W / 2 - s
        ramp([(D - 208, e - run), (D + B, e - run)], [(D - 208, e), (D + B, e)], z, top) if e * 2 - run >= 256 and D - 208 - b - run > 0 else None
        spot, lev = (128, 0), {"back, both sides and the ends of the front wall": top, "middle of the front wall": z}
    elif design == "ramp":
        b, s, up = 384, 208, 96
        rect(-B, b, -w2, w2)
        ramp([(b + run, -W / 2 + s), (b + run, W / 2 - s)], [(b, -W / 2 + s), (b, W / 2 - s)], z, top)
        # CTF-Blockhouse: nothing between the flag and a wide door. A wall on the platform's edge, players pass on both sides
        out.append(slab([F.xy(*q) for q in ((b - 48, -112), (b, -96), (b, 96), (b - 48, 112))], base, top + 176, "add", T["relief"], "FlagScreen"))
        r2 = g16(up * RUN)
        for sg in (1, -1):
            v = sorted((sg * (W / 2 - s), sg * w2))
            if sg > 0:
                ramp([(b, v[0]), (b, v[1])], [(b + r2, v[0]), (b + r2, v[1])], top, top + up)
                rect(b + r2, D + B, *v, zt=top + up)
            else:  # the other side stays level and ends in a drop: two sides that play differently
                rect(b, D - 288, *v)
        spot, lev = (160, 0), {"back and rear half of the sides": top, "front wall, middle": z, f"front wall, {'left' if side > 0 else 'right'} end": top + up}
    elif design == "ledge":
        p, a, c, vc = 352, g16(W * .27), 160, -g16(W * .13)
        plate([(-B, vc - a), (p - c, vc - a), (p, vc - a + c), (p, vc + a - c), (p - c, vc + a), (-B, vc + a)])
        k = g16(run / math.sqrt(2) + 8)
        ramp([(p + k, vc + a - c + k), (p - c + k, vc + a + k)], [(p, vc + a - c), (p - c, vc + a)], z, top)
        pillar(p + 144, vc - 32, 56, 40)
        spot, lev = (144, vc), {"back wall behind the ledge": top, "everything else": z}
        if vc + a + k > W / 2 - 64:
            raise ValueError("the diagonal ramp would end in the side wall: a wider room or a lower ledge")
    elif design == "pier":
        w, uf, sh = 112, 288, 192
        rect(-B, uf + w, -w2, w2)  # raised right to the back wall: a walk behind the flag that ends at the wall is a dead end (CTF-Stormrig)
        rect(uf + w, D + B, sh - w, sh + w)
        # a way up out of both corners: nobody may get stuck down there
        for a, b in ((-W / 2, -W / 2 + 208), (W / 2 - 208, W / 2)):
            ramp([(uf + w + run, a), (uf + w + run, b)], [(uf + w, a), (uf + w, b)], z, top)
        scr = lambda v0, v1, u, hh: out.append(slab([F.xy(*q) for q in ((u, v0 * side), (u + 48, v0 * side), (u + 48, v1 * side), (u, v1 * side))], base, z + hh, "add", T["relief"], "FlagScreen"))  # noqa: E731
        scr(-w - 48, sh - w - 16, uf + w + 200, h + 176)  # what faces the flag: the front walk is shifted beside it
        spot, lev = (uf, 0), {"back wall, rear of both side walls and the shifted front walk": top, "front corners": z}
    elif design == "ruin":
        uf = g16(D * .5)
        t = 224
        rect(-B, D * .62, W / 2 - t, w2)
        ramp([(g16(D * .62) + run, W / 2 - t), (g16(D * .62) + run, W / 2)], [(D * .62, W / 2 - t), (D * .62, W / 2)], z, top)

        def wall(u, v0, v1, hs):
            n = len(hs)
            for i, hh in enumerate(hs):
                a, b = v0 + (v1 - v0) * i / n, v0 + (v1 - v0) * (i + 1) / n
                j = 8 * (i % 2)
                out.append(slab([F.xy(*q) for q in ((u + j, a * side), (u + 56 + j, a * side), (u + 56 + j, b * side), (u + j, b * side))], base, z + hh, "add", T["relief"], "FlagScreen"))
        wall(uf + 176, -160, 160, (200, 264, 232, 136))
        wall(uf - 232, -w2, -96, (248, 296, 168, 72))
        spot, lev = (uf, 0), {"the terrace side, rear half": top, "everything else": z}
    elif design == "cradle":
        a, c = 160, g16(D / 2 - (64 if D > 2 * (160 + run) + 384 else 0))
        ring = lambda q, zz: [(*F.xy(c + q * math.cos(k), q * math.sin(k)), zz) for k in np.arange(8) * math.pi / 4 + math.pi / 8]  # noqa: E731
        k8 = 1 / math.cos(math.pi / 8)
        out.append(solid(loft(ring((a + run * (1 + walkways.BURY / h)) * k8, z - walkways.BURY), ring(a * k8, top)), "add", floor, g, tex_scale=1.0, route="main"))
        import mass
        yaw = math.degrees(math.atan2(F.d[1], F.d[0]))
        out += mass.build("claws", F.xy(c, 0), z, min(room.z1 - 32, top + 288), yaw, 2 * (a + g16(run * .6)), 0, 56, 4, T["relief"], T["trim"])
        spot, lev = (c, 0), {"all doors": z}
    elif design == "prow":
        a, tip, p = 240, 592, 240
        plate([(-B, -a), (p, -a), (tip, -56), (tip, 56), (p, a), (-B, a)])
        ramp([(p - 224, a + run), (p, a + run)], [(p - 224, a), (p, a)], z, top)
        ramp([(p - 224, -a - run), (p, -a - run)], [(p - 224, -a), (p, -a)], z, top)
        ramp([(tip + run, -56), (tip + run, 56)], [(tip, -56), (tip, 56)], z, top) if D > tip + run + 256 else None
        out.append(slab([F.xy(*q) for q in ((tip - 208, -40), (tip - 160, -56), (tip - 160, 56), (tip - 208, 40))], base, top + 88, "add", T["relief"], "FlagScreen"))
        spot, lev = (176, 0), {"back wall beside the platform and all other doors": z}
    else:  # pillars
        u0, a = 256, g16(W * .24)
        u1 = u0 + 320
        rect(u0, u1, -a, a)
        ramp([(u1 + run, -a + 80), (u1 + run, a - 80)], [(u1, -a), (u1, a)], z, top)
        room_l = W / 2 - a
        if room_l < run + 64:
            raise ValueError("no room for the side ramps: a wider room or a lower platform")
        ramp([(u0, a + run), (u1 - 64, a + run)], [(u0, a), (u1 - 64, a)], z, top)
        ramp([(u0 + 64, -a - run), (u1, -a - run)], [(u0 + 64, -a), (u1, -a)], z, top)
        for sg in (1, -1):
            pillar(u1 - 96, sg * (a - 72), 80, 56)
        spot, lev = ((u0 + u1) / 2 - 48, 0), {"all doors": z}
    zf = z if design == "ruin" else top
    return out, (*F.xy(spot[0], spot[1] * side), zf), lev


# ---------------------------------------------------------------- room outlines
SHAPES = ("L", "T", "cross", "octagon", "hexagon", "trapezoid", "apse", "round", "bent")


def outline(kind: str, lo, hi, turn: int = 0, cut: float = 0.4) -> list[list[tuple[float, float]]]:
    """Convex floor plans that together make the room. turn = quarter turns; cut = how much of the rectangle is cut away."""
    if kind not in SHAPES:
        raise ValueError(f"shape: {SHAPES}")
    if not 0.15 <= cut <= 0.6:
        raise ValueError("cut is 0.15-0.6")
    X, Y = hi[0] - lo[0], hi[1] - lo[1]
    if turn % 2:
        X, Y = Y, X
    c, m = cut, min(X, Y)
    r = lambda a, b, e, f: [(a, b), (e, b), (e, f), (a, f)]  # noqa: E731
    if kind == "L":
        P = [r(0, 0, X, Y * (1 - c)), r(0, Y * (1 - c), X * (1 - c), Y)]
    elif kind == "T":
        P = [r(0, Y * c, X, Y), r(X * c / 2, 0, X * (1 - c / 2), Y * c)]
    elif kind == "cross":
        a, b = X * c / 2, Y * c / 2
        P = [r(a, 0, X - a, Y), r(0, b, a, Y - b), r(X - a, b, X, Y - b)]
    elif kind == "octagon":
        q = m * .2929
        P = [[(q, 0), (X - q, 0), (X, q), (X, Y - q), (X - q, Y), (q, Y), (0, Y - q), (0, q)]]
    elif kind == "hexagon":
        q = min(X * c, Y / 2)
        P = [[(q, 0), (X - q, 0), (X, Y / 2), (X - q, Y), (q, Y), (0, Y / 2)]]
    elif kind == "trapezoid":
        P = [[(0, 0), (X, 0), (X - X * c * .6, Y), (X * c * .4, Y)]]
    elif kind == "apse":  # square front, half octagon at the back (Duku, Nuance99)
        q = min(X * .2929, Y * .5)
        P = [[(0, 0), (X, 0), (X, Y - q), (X - q, Y), (q, Y), (0, Y - q)]]
    elif kind == "round":  # half circle at the back (Anfractuous)
        R = min(X / 2, Y * .6)
        P = [[(0, 0), (X, 0)] + [(X / 2 + X / 2 * math.cos(t), Y - R + R * math.sin(t)) for t in np.linspace(0, math.pi, 9)]]
    else:  # bent: two halves that lean against each other
        s = Y * c * .8
        P = [[(0, 0), (X / 2, s), (X / 2, Y), (0, Y - s)], [(X / 2, s), (X, 0), (X, Y - s), (X / 2, Y)]]
    out = []
    for poly in P:
        q = []
        for x, y in poly:
            t = turn % 4
            x, y = ((x, y), (Y - y, x), (X - x, Y - y), (y, X - x))[t]
            q.append((lo[0] + round(x / 16) * 16, lo[1] + round(y / 16) * 16))
        q = [p for i, p in enumerate(q) if p != q[i - 1]]
        area = sum(q[i - 1][0] * q[i][1] - q[i][0] * q[i - 1][1] for i in range(len(q)))
        out.append(q if area > 0 else q[::-1])
    return out


# ---------------------------------------------------------------- planks (Rankin, Duku)
def planks(foot, top, boards: int, width: float, texture: str) -> tuple[list, dict]:
    """Loose boards leaning on a ledge. Rankin: three 27 wide and 14 apart, 353 long, 212 up (37 deg)."""
    a, b = np.array(foot, float), np.array(top, float)
    run, rise = float(np.hypot(*(b - a)[:2])), float(b[2] - a[2])
    if run < 1 or rise < 48:
        raise ValueError("planks lead up to a ledge at least 48 higher")
    slope, tot = math.degrees(math.atan2(rise, run)), boards * width + (boards - 1) * 10
    if not 18 <= slope <= 42:
        raise ValueError(f"planks are {slope:.0f} deg: 18-42 (Rankin 37, Duku 27); foot {rise / math.tan(math.radians(35)):.0f} from the ledge gives 35")
    if tot > 160 or not 1 <= boards <= 4:
        raise ValueError("planks are a narrow bonus route: at most 160 wide together, 1-4 boards")
    ax = (b - a)[:2] / run
    n = np.array([-ax[1], ax[0]])
    out = []
    for i in range(boards):
        c = -tot / 2 + width / 2 + i * (width + 10)
        j = (0, 10, 4, 14)[i % 4]  # not all the same length
        e = []
        for s in (c - width / 2, c + width / 2):
            f = a[:2] + n * s - ax * j
            e.append((tuple(f), tuple(b[:2] + n * s)))
        out.append(walkways.ramp([q[0] for q in e], [q[1] for q in e], a[2], b[2], texture, texture, "Planks", thick=14, csg="semisolid"))
    return out, {"slope": slope, "width": tot}


# ---------------------------------------------------------------- tunnels (Nuance99)
def section(profile: str, w: float, h: float) -> list[tuple[float, float]]:
    """Cross section (across, up), from the floor's right corner round to the left one."""
    if profile == "cut":  # flat ceiling, cut upper corners: Nuance99's low passages
        c = round(min(w * .28, h * .4) / 8) * 8
        return [(w / 2, 0), (w / 2, h - c), (w / 2 - c, h), (-w / 2 + c, h), (-w / 2, h - c), (-w / 2, 0)]
    if profile == "vault":
        s = h - min(w / 2, h * .5)
        return [(w / 2, 0)] + [(w / 2 * math.cos(t), s + (h - s) * math.sin(t)) for t in np.linspace(0, math.pi, 7)] + [(-w / 2, 0)]
    if profile == "lean":  # walls leaning in: a mine or a crypt
        return [(w / 2, 0), (w / 2 - w * .14, h), (-w / 2 + w * .14, h), (-w / 2, 0)]
    if profile == "hex":  # narrow floor and ceiling, walls bulging out half way up: alien hull
        c = round(min(w * .16, 64) / 8) * 8
        return [(w / 2 - c, 0), (w / 2, h * .4), (w / 2 - c * 1.75, h), (-w / 2 + c * 1.75, h), (-w / 2, h * .4), (-w / 2 + c, 0)]
    raise ValueError("profile: 'cut', 'vault', 'hex' or 'lean'")


def tunnel(points, width: float, height: float, profile: str, texture: str, faces: dict, group: str) -> list[tuple]:
    """Carves between [x, y, floor z] points, mitred at the bends. A piece may slope only where the tunnel runs straight on."""
    sec = section(profile, width, height)
    ring = [[(*(p[:2] + m * k * s), p[2] + zz) for s, zz in sec] for p, m, k in walkways.rings(points, width)]
    base = min(p[2] for p in points)  # one anchor for all pieces: a climb of 192 shifted the wall texture by half a tile where slope and level meet
    return [solid(loft(a, b), "subtract", texture, group, face_textures=faces, tex_scale=1.0, wall_base=base) for a, b in zip(ring, ring[1:])]


# ---------------------------------------------------------------- force fields (Klondike)
def force_field(lo, hi, axis: int, texture: str) -> list[tuple]:
    """Klondike's (since RE4): a see-through grid sheet, two-sided and unlit, and a row of triggers that react to shots
    (TT_Shoot, so instagib beams stop there) while players run through. axis = the sheet's normal, 0 = x, 1 = y."""
    c = [(lo[i] + hi[i]) / 2 for i in range(3)]
    w, h = hi[1 - axis] - lo[1 - axis], hi[2] - lo[2]
    out = [("brush", dict(shape="sheet", csg="nonsolid", location=c, width=w, height=h, axis="xy"[axis],
                          poly_flags=PF_TRANSLUCENT | PF_NOTSOLID | PF_TWOSIDED | PF_UNLIT, texture=texture, tex_scale=1.0, group="ForceField"))]
    n = max(2, math.ceil((w - 24) / 16) + 1)
    for i in range(n):
        q = list(c)
        q[1 - axis] = lo[1 - axis] + 12 + (w - 24) * i / (n - 1)
        out.append(("actor", {"class": "Trigger", "group": "ForceField", "location": [round(v, 2) for v in q],
                              "props": {"TriggerType": "TT_Shoot", "Event": '"Block"', "CollisionRadius": "16.000000", "CollisionHeight": f"{h / 2:.6f}"}}))
    return out


def fields(d: MapDoc) -> list[tuple]:
    """(lo, hi) of every force field, 16 thick."""
    out = []
    for e in d.elements:
        p = e.params
        if e.kind == "brush" and p.get("group") == "ForceField":
            k, c = "xy".index(p["axis"]), p["location"]
            half = [p["width"] / 2, p["width"] / 2, p["height"] / 2]
            half[k] = 16
            out.append((np.array(c) - half, np.array(c) + half))
    return out


def flag_open(solid_at, flags: dict, far: float = 900) -> dict:
    """Share of the front of each flag stand (120 deg towards the other flag) that is open for more than `far` at eye or head height.
    Played maps .10-.76; CTF-Blockhouse, called too open, .88 (research/review10.py)."""
    out, R = {}, np.arange(32, far + 1, 16.0)
    for t, f in flags.items():
        f, g = np.array(f, float), np.array(flags[1 - t], float)
        A = math.atan2(g[1] - f[1], g[0] - f[0]) + np.radians(np.arange(-60, 61, 3))
        free = np.zeros(len(A), bool)
        for h in (-16, 46):  # the flag's location is 64 above its floor
            Q = np.stack([np.outer(np.cos(A), R) + f[0], np.outer(np.sin(A), R) + f[1], np.full((len(A), len(R)), f[2] + h)], -1)
            free |= ~np.asarray(solid_at(Q.reshape(-1, 3))).reshape(len(A), -1).any(1)
        out[t] = round(float(free.mean()), 2)
    return out


def flag_view(d: MapDoc, solid_at, flags: dict, reach: float = 4800, step: float = 20) -> dict:
    """Longest free line at eye height from the flag stand (the flag and 64 round it): [distance, bearing, from]."""
    out, ff = {}, fields(d)
    A = np.radians(np.arange(0, 360, 3.0))
    s = np.arange(12, reach, step)
    for t, f in flags.items():
        best = [0, 0, None]
        for dx, dy in ((0, 0), (64, 0), (-64, 0), (0, 64), (0, -64)):
            p = np.array(f, float) + [dx, dy, 4]
            if solid_at(p[None])[0]:
                continue
            Q = p + np.stack([np.outer(np.cos(A), s), np.outer(np.sin(A), s), np.zeros((len(A), len(s)))], -1)
            hit = np.asarray(solid_at(Q.reshape(-1, 3))).reshape(len(A), len(s))
            for lo, hi in ff:
                hit |= ((Q > lo) & (Q < hi)).all(-1)
            L = np.where(hit.any(1), s[hit.argmax(1)], reach)
            i = int(L.argmax())
            if L[i] > best[0]:
                best = [round(float(L[i])), round(float(np.degrees(A[i]))), [round(float(v)) for v in p]]
        out[t] = best
    return out


def connector_rooms(d: MapDoc) -> list[tuple]:
    """Bare rectangular boxes, 288-768 each way, between two or three openings, with nothing built in them and one floor level:
    [(id, width, depth)] (CTF-Broodship-v2: "pointless looking rectangular small connecting rooms")."""
    B = []
    for e in d.elements:
        p = e.params
        if e.kind != "brush" or p.get("shape") not in ("box", "prism", "mesh", "cylinder", "wedge") or int(p.get("poly_flags") or 0) & 0x04000001:
            continue
        loc, polys = d.brush_polys(e)
        V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
        B.append((e, V.min(0), V.max(0), V))
    out = []
    for e, lo, hi, V in B:
        p, (w, h) = e.params, hi[:2] - lo[:2]
        if p.get("csg") != "subtract" or p.get("group") not in (None, "", "Rooms") or p.get("room") or not (288 <= min(w, h) and max(w, h) <= 768 and w * h <= 400_000):
            continue
        if np.ptp(np.sort(np.unique(V.round(), axis=0)[:, 2])[:4]) > 8:  # a sloping passage (add_tunnel) changes the level: that is its purpose
            continue
        H = np.array(detail._hull([(round(a, 1), round(b, 1)) for a, b, _ in V]))
        if 1 - abs(sum(H[i - 1][0] * H[i][1] - H[i][0] * H[i - 1][1] for i in range(len(H)))) / 2 / (w * h) > .06:
            continue
        touch = [(f, a, b) for f, a, b, _ in B if f is not e and (a <= hi + 1).all() and (lo <= b + 1).all()]
        big = any(f.params.get("csg") == "subtract" and (np.minimum(b, hi) - np.maximum(a, lo))[:2].min() > 128 for f, a, b in touch)
        built = any(f.params.get("csg") in ("add", "semisolid") and not str(f.params.get("group") or "").startswith(("Detail", "Stairs", "Ramps", "Door", "Wall_", "Prop_"))
                    and (np.minimum(b, hi) - np.maximum(a, lo)).min() > 32 for f, a, b in touch)
        doors = sum(f.params.get("csg") == "subtract" and not str(f.params.get("group") or "").startswith("Detail") for f, a, b in touch)
        if not big and not built and 2 <= doors <= 4:
            out.append((e.id, round(w), round(h)))
    return out


def plain_rooms(d: MapDoc) -> dict:
    """Rooms (448+ carves) whose plan is one rectangle, corner cuts under a quarter of the short side not counted, and that aren't
    part of a room joined from several carves."""
    R = []
    for e in d.elements:
        p = e.params
        if e.kind != "brush" or p.get("csg") != "subtract" or p.get("group") not in (None, "", "Rooms") or p.get("shape") not in ("box", "prism", "cylinder"):
            continue
        loc, polys = d.brush_polys(e)
        V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
        lo, hi = V.min(0), V.max(0)
        if min(hi[:2] - lo[:2]) < 448:
            continue
        H = np.array(detail._hull([(round(a, 1), round(b, 1)) for a, b, _ in V]))
        ar = abs(sum(H[i - 1][0] * H[i][1] - H[i][0] * H[i - 1][1] for i in range(len(H)))) / 2
        ext = hi - lo
        R.append((e.id, lo, hi, 1 - ar / (ext[0] * ext[1]), str(p.get("room") or "")))
    plain = []
    for i, lo, hi, miss, joined in R:
        if miss > .06 or joined:
            continue
        if any(j != i and hi2[2] > lo[2] + 64 and lo2[2] < hi[2] - 64 and
               max(0, min(hi[0], hi2[0]) - max(lo[0], lo2[0]) + .1) * max(0, min(hi[1], hi2[1]) - max(lo[1], lo2[1]) + .1) > 448 * 448 * .5
               for j, lo2, hi2, *_ in R):
            continue  # two big carves run into each other: not one rectangle any more
        plain.append(i)
    return {"rooms": len(R), "plain": plain, "share": round(len(plain) / max(1, len(R)), 2)}


def flag_seen(open_, flag, cell: float = 48) -> dict[str, float | None]:
    """Share of the floor 600-1000, 1000-1500 and 1500-2400 away from which the flag is in plain sight. open_(points) -> bool array;
    flag = [x, y, floor of the stand]. The highest floor within 320 up or down counts at each spot."""
    fx, fy, fz = flag
    g = np.arange(-2400, 2401, cell)
    P = np.stack(np.meshgrid(fx + g, fy + g, indexing="ij"), -1).reshape(-1, 2)
    d = np.hypot(P[:, 0] - fx, P[:, 1] - fy)
    P, d = P[(d >= 600) & (d < 2400)], d[(d >= 600) & (d < 2400)]
    zs = np.arange(fz + 384, fz - 337, -16)
    col = open_(np.c_[np.repeat(P, len(zs), 0), np.tile(zs + 8, len(P))]).reshape(len(P), -1)  # 720 high columns, top first
    stand = ~col[:, 5:] & col[:, 4:-1] & col[:, 3:-2] & col[:, 2:-3] & col[:, 1:-4] & col[:, :-5]  # solid under 80 of air
    has = stand.any(1)
    z = zs[5:][np.argmax(stand, 1)] + 16
    E, d = np.c_[P, z + 64.0][has], d[has]
    T, see = np.array([fx, fy, fz + 48.0]), np.ones(len(E), bool)
    for t in np.linspace(0.01, 0.99, 150):
        j = np.flatnonzero(see)
        see[j] = open_(E[j] + (T - E[j]) * t)
    return {f"{a}-{b}": round(float(see[(d >= a) & (d < b)].mean()), 2) if ((d >= a) & (d < b)).any() else None for a, b in ((600, 1000), (1000, 1500), (1500, 2400))}
