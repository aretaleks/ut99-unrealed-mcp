"""
The BSP gate: what the engine's renderer and collision really use in a built .unr, checked and repaired.

The other BSP checks (unrbsp.py, render3d.py) ask whether the right polygons exist and whether points are solid. The game needs
more than that, and each part can be wrong while every polygon is there:

  render boxes   The game skips a whole branch of the BSP when its box is out of view. On CTF-Complex-ED3 the boxes of two rooms
                 came out empty (min +65536, max -65536): lamp band, wall and floor were in the BSP and black in the game.
                 -> repaired in the file: a box that misses visible polygons below its node grows to hold them.
  zone 0         The game doesn't draw a polygon whose zone byte on the viewer's side is 0 ("solid"). The rebuild writes 0 for pieces
                 inside a solid, also when that solid is invisible: on CTF-Complex-ED3 a strip of water was missing where the
                 sheet ran through an invisible step along the rim. In the other base the same pieces had got their zone.
                 -> repaired in the file: the zone of the space the player looks from.
  zone masks     The game skips a branch when its mask lacks the zones in view: a mask must hold every zone below its node.
  hulls          Solid leaves behind a face without a collision hull: players fall or walk through.

`check` reports, `repair` fixes boxes and zone bytes in place (same file size, nothing else touched), `gate` does both and says whether the
map is ready. Calibrated on 51 maps: hulls and masks are clean on all of them; empty boxes hide part of the hedges on
CTF-Azcanize, whose spots nobody had reported. Zones written on a polygon differ from the zone in front of it on liked maps too
(polygons across two zones, Anfractuous), so that is only a warning. A rebuild in UnrealEd makes new boxes, so run the gate again after one.

    python bspcheck.py [--repair] <map.unr> ...
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import numpy as np

import unrbsp

EMPTY = 60000.0  # an empty FBox is (+65536.., -65536..)
SLACK = 2.0


class World:
    """World BSP with the fields the renderer and the collision use."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        m = self.m = unrbsp.world_model(path)
        p, D = m.package, m.package.data
        for e in p.exports:
            if e["size"] <= 0 or p.class_of(e) != "Model":
                continue
            try:
                if len(unrbsp.Model(p, e).nodes) == len(m.nodes):
                    break
            except (ValueError, IndexError, struct.error):
                continue
        p.pos = e["offset"]
        p._ci()
        p.pos += 41
        for _ in range(2):
            n = p._ci()
            p.pos += 12 * n
        self.masks, self.zones, self.plane_next, self.hull, self.box = [], [], [], [], []
        self.mask_pos, self.zone_pos = [], []  # file positions
        for _ in range(p._ci()):
            self.mask_pos.append(p.pos + 16)
            self.masks.append(struct.unpack_from("<Q", D, p.pos + 16)[0])
            p.pos += 25
            r = [p._ci() for _ in range(7)]
            self.plane_next.append(r[4])
            self.hull.append(r[5])
            self.box.append(r[6])
            self.zone_pos.append(p.pos)
            self.zones.append((D[p.pos], D[p.pos + 1]))
            p.pos += 11
        for _ in range(p._ci()):  # surfs
            p._ci()
            p.pos += 4
            for _ in range(6):
                p._ci()
            p.pos += 4
            p._ci()
        for _ in range(p._ci()):  # verts
            p._ci()
            p._ci()
        _shared, nz = struct.unpack_from("<ii", D, p.pos)
        p.pos += 8
        for _ in range(nz):
            p._ci()
            p.pos += 16
        p._ci()  # polys
        for _ in range(p._ci()):  # light map index
            p.pos += 16
            p._ci()
            p._ci()
            p.pos += 12
        n = p._ci()  # light bits
        p.pos += n
        n = p._ci()
        self.box_pos = p.pos  # file position of the first render box
        if max(self.box, default=-1) >= n or p.pos + 25 * n > e["offset"] + e["size"]:
            raise ValueError("render boxes not found where the format puts them")
        self.boxes = np.array([struct.unpack_from("<6f", D, p.pos + 25 * i) for i in range(n)]).reshape(-1, 6)
        self.kids = [[j for j in (nd[6], nd[7], q) if j != -1] for nd, q in zip(m.nodes, self.plane_next)]

    def leaf(self, q) -> tuple[bool, int, int]:
        """(open, zone, last node) at a point."""
        i, out, last, z = 0, True, 0, 0
        while i != -1:
            a, b, c, w, fl, _s, bk, fr = self.m.nodes[i]
            f = a * q[0] + b * q[1] + c * q[2] - w >= 0
            if not fl & 1:
                out = f
            z, last = self.zones[i][1 if f else 0], i
            i = fr if f else bk
        return out, z, last

    def points(self, i: int) -> tuple[np.ndarray, np.ndarray, float] | None:
        """(points on node i's polygon, normal, area), None without a drawn polygon."""
        q = self.m.poly(i)
        if len(q) < 3 or self.m.surf_flags[self.m.nodes[i][5]] & 1:
            return None
        q = np.array(q)
        area = 0.5 * float(np.linalg.norm(sum(np.cross(q[k] - q[0], q[k + 1] - q[0]) for k in range(1, len(q) - 1))))
        c = q.mean(0)
        return np.concatenate([[c], c + .5 * (q - c), c + .9 * (q - c)]), np.array(self.m.nodes[i][:3]), area


def culled(w: World) -> list[dict]:
    """Visible surface outside a render box above it: [{node, box (node carrying it), miss, area, points}]."""
    out, st = [], [(0, ())]
    B, m = w.boxes, w.m
    while st:
        i, anc = st.pop()
        if w.box[i] >= 0:
            anc += (i,)
        s = w.points(i) if anc else None
        if s:
            P, n, area = s
            b = B[[w.box[j] for j in anc]]
            miss = np.maximum((b[None, :, :3] - P[:, None]).max(2), (P[:, None] - b[None, :, 3:]).max(2))  # point x box
            two = m.surf_flags[m.nodes[i][5]] & 0x100
            seen = [k for k in np.flatnonzero(miss.max(1) > SLACK) if not m.solid(*(P[k] + 2 * n)) or two and not m.solid(*(P[k] - 2 * n))]
            if seen:
                for j, c in enumerate(anc):
                    k = [x for x in seen if miss[x, j] > SLACK]
                    if k:
                        out.append(dict(node=i, box=c, miss=float(miss[k, j].max()), area=area * len(k) / len(P), points=P[k]))
        st += [(j, anc) for j in w.kids[i]]
    return out


def unzoned(w: World, only: int | None = None) -> list[dict]:
    """Drawn polygons with zone 0 on a side players see them from: [{node, side, zone (the right one), area, points, hidden}].
    hidden: the polygon lies in solid, but only an invisible surface is in front of it. Otherwise open space is right in front
    and no other polygon is drawn in its place. only: look at this node alone."""
    m = w.m
    if not any(a or b for a, b in w.zones):
        return []  # a map without zones
    ids = [i for i in range(len(m.nodes)) if m.node_polys[i][1] >= 3]
    plane = np.array([m.nodes[i][:4] for i in ids])
    flags = np.array([m.surf_flags[m.nodes[i][5]] for i in ids])
    Q = [np.array(m.outline(i)) for i in ids]
    lo3 = np.array([q.min(0) if len(q) >= 3 else np.full(3, np.inf) for q in Q]).reshape(-1, 3) - 4
    hi3 = np.array([q.max(0) if len(q) >= 3 else np.full(3, -np.inf) for q in Q]).reshape(-1, 3) + 4

    def at(p, tol: float) -> list[int]:
        """indices into ids of polygons that contain point p"""
        out = []
        near = np.flatnonzero(np.abs(plane[:, :3] @ p - plane[:, 3]) < tol)
        for k in near[(lo3[near] <= p).all(1) & (p <= hi3[near]).all(1)]:
            q = Q[k]
            d = np.roll(q, -1, 0) - q
            s = np.cross(d, p - q) @ plane[k, :3] / (np.linalg.norm(d, axis=1) + 1e-9)
            if (s >= -.5).all() or (s <= .5).all():
                out.append(k)
        return out

    def drawn(p, face) -> bool:
        for k in at(p, .6):
            dot = float(plane[k, :3] @ face)
            if abs(dot) > .99 and not flags[k] & 1 and (dot > 0 or flags[k] & 0x100) and w.zones[ids[k]][1 if dot > 0 else 0]:
                return True
        return False

    def seen_from(p, face) -> tuple[int, bool]:
        """(zone, hidden) of the open space that looks at p, zone 0 if none"""
        o, z, _ = w.leaf(p + 1.5 * face)
        if o:
            return (z, False) if z and not m.solid(*(p + .4 * face)) and not drawn(p, face) else (0, False)
        h = next((h for h in (4, 8, 16, 32, 64) if w.leaf(p + h * face)[0]), 0)
        z = w.leaf(p + h * face)[1] if h else 0
        if not z:
            return 0, False
        lo, hi = 1.5, float(h)
        for _ in range(10):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if m.solid(*(p + mid * face)) else (lo, mid)
        skin = at(p + hi * face, .3)
        return (z, True) if skin and all(flags[k] & 1 for k in skin) and not drawn(p, face) else (0, False)

    out = []
    for k, i in enumerate(ids):
        if only not in (None, i):
            continue
        sides = [s for s in ((1, 0) if flags[k] & 0x100 else (1,)) if not w.zones[i][s]]
        s = w.points(i) if sides else None
        if not s or s[2] < 64:
            continue
        q = np.array(m.poly(i))
        P = [*s[0]] + [(b * q[0] + c * q[j] + d * q[j + 1]) for j in range(1, len(q) - 1) for b, c, d in ((.34, .33, .33), (.6, .2, .2), (.2, .6, .2), (.2, .2, .6))]
        for side in sides:
            r = [(z, h, p) for p in P for z, h in [seen_from(p, s[1] if side else -s[1])] if z]
            if r:
                zs = [z for z, _, _ in r]
                out.append(dict(node=i, side=side, zone=max(set(zs), key=zs.count), area=s[2] * len(r) / len(P), points=[p for _, _, p in r],
                                hidden=sum(h for _, h, _ in r) * 2 > len(r)))
    return out


def _unzoned_places(w: World, hidden: bool) -> list[tuple[list, float]]:
    return [(p.tolist(), h["area"] / len(h["points"])) for h in unzoned(w) if h["hidden"] == hidden for p in h["points"]]


def _places(hits: list[tuple[list, float]], reach: float = 384) -> list[tuple[list, float, int]]:
    """Group (point, area) into places: [(point, area, count)], largest first."""
    out, left = [], list(hits)
    while left:
        c = np.array(left[0][0], float)
        near = [np.abs(np.array(p) - c).max() < reach for p, _ in left]
        g = [h for h, k in zip(left, near) if k]
        left = [h for h, k in zip(left, near) if not k]
        out.append(([round(float(v)) for v in np.mean([p for p, _ in g], 0)], sum(a for _, a in g), len(g)))
    return sorted(out, key=lambda x: -x[1])


def mask_faults(w: World) -> list[tuple[list, float]]:
    """Polygons in a zone that a mask above them lacks."""
    bad, order, st, z = [], [], [0], [0] * len(w.m.nodes)
    while st:
        i = st.pop()
        order.append(i)
        st += w.kids[i]
    for i in reversed(order):
        s = w.points(i)
        if s:
            z[i] = 1 << w.zones[i][1] | 1 << w.zones[i][0]
        for j in w.kids[i]:
            z[i] |= z[j]
        if s and z[i] & ~1 & ~w.masks[i]:
            bad.append((s[0][0].tolist(), s[2]))
    return bad


def bare_faults(w: World) -> list[tuple[list, float]]:
    """Visible surfaces with no texture at all: the package wasn't loaded in the build. None on 75 CTF maps."""
    out = []
    for i, nd in enumerate(w.m.nodes):
        s = w.points(i)
        if s and not w.m.surfs[nd[5]][0] and not w.m.surf_flags[nd[5]] & 0x4000001:
            out.append((s[0][0].tolist(), s[2]))
    return out


def warnings(w: World) -> list[str]:
    """Things that are wrong on some maps and harmless on others."""
    zone, water = [], []
    for i, nd in enumerate(w.m.nodes):
        s = w.points(i)
        if not s or s[2] < 256:
            continue
        P, n, area = s
        near = [z for o, z, _ in (w.leaf(p + 1.5 * n) for p in P) if o]
        if near and w.zones[i][1] not in near:
            zone.append((P[0].tolist(), area))
        fl = w.m.surf_flags[nd[5]]
        c = P[0]
        if n[2] < -.9 and nd[4] & 1 and fl & 4 and not fl & 0x100 and not w.m.solid(*(c + [0, 0, 8])) and any(w.m.solid(*(c - [0, 0, k])) for k in range(4, 68, 8)):
            water.append((c.tolist(), area))
    return [f"WARN: surface around {at} ({a:.0f} uu^2) has no zone, the game may not draw it. repair_bsp writes it" for at, a, _ in
            _places(_unzoned_places(w, False))[:5]] + \
           [f"WARN: surface at {at} carries another zone than the space in front of it: can vanish from some views" for at, _, _ in _places(zone)[:5]] + \
           [f"WARN: water sheet at {at} is drawn from below only: nobody standing over it sees it. Make it two-sided" for at, _, _ in _places(water)[:5]]


def hull_faults(w: World) -> list[tuple[list, float]]:
    """Faces with solid behind them whose leaf has no collision hull."""
    bad = []
    for i, nd in enumerate(w.m.nodes):
        s = None if nd[4] & 1 else w.points(i)
        if not s or s[2] < 64 or w.m.solid(*(s[0][0] + 2 * s[1])):
            continue
        o, _z, last = w.leaf(s[0][0] - s[1])
        if not o and w.hull[last] == -1:
            bad.append((s[0][0].tolist(), s[2]))
    return bad


def check(unr: str | Path) -> list[str]:
    """FAIL lines for everything wrong with the built BSP that the design can't show."""
    w = World(unr)
    out = []
    seen: dict = {}
    for h in culled(w):
        for p in h["points"]:
            seen.setdefault(tuple(p.round(1)), h["area"] / len(h["points"]))
    for name, hits, fix in (
            ("black hole: the game skips visible surface", list(seen.items()), "run bspcheck.repair on the built map"),
            ("piece not drawn: it has no zone and lies in an invisible solid", _unzoned_places(w, True),
             "run bspcheck.repair; better, end the invisible brush before the surface"),
            ("surface without a texture", bare_faults(w), "the texture's package wasn't loaded: check its name, or use Package.Group.Name"),
            ("wrong zone mask: surface disappears from some views", mask_faults(w), "move or re-create the zone portal nearby"),
            ("solid without collision: players fall or walk through", hull_faults(w), "move or re-order the brush there")):
        pl = _places(hits)
        out += [f"FAIL: {name} around {at} ({a:.0f} uu^2, {n} points) - {fix}" for at, a, n in pl[:8]]
        if len(pl) > 8:
            out.append(f"FAIL: ... and {len(pl) - 8} more places with this fault")
    return out


def repair(unr: str | Path) -> list[str]:
    """Grow render boxes that miss visible surface and give visible polygons without a zone theirs, in the file. Returns one line
    per place; empty when nothing was wrong."""
    w = World(unr)
    hits, bare = culled(w), unzoned(w)
    if not hits and not bare:
        return []
    need: dict[int, list] = {}
    for h in hits:
        need.setdefault(w.box[h["box"]], []).append(np.array(w.m.poly(h["node"])))
    data = bytearray(w.path.read_bytes())
    for b, polys in need.items():
        P = np.concatenate(polys)
        lo, hi = P.min(0) - 1, P.max(0) + 1
        old = w.boxes[b]
        if (old[:3] <= old[3:]).all():
            lo, hi = np.minimum(lo, old[:3]), np.maximum(hi, old[3:])
        at = w.box_pos + 25 * b
        if not np.allclose(struct.unpack_from("<6f", data, at), old):
            raise ValueError("file and model disagree about the render boxes")
        struct.pack_into("<6fB", data, at, *map(float, lo), *map(float, hi), 1)
    up: dict[int, int] = {j: i for i, k in enumerate(w.kids) for j in k}
    for h in bare:
        data[w.zone_pos[h["node"]] + h["side"]] = h["zone"]
        i = h["node"]
        while i is not None:  # the masks above must let this zone through
            old_mask = struct.unpack_from("<Q", data, w.mask_pos[i])[0]
            struct.pack_into("<Q", data, w.mask_pos[i], old_mask | 1 << h["zone"])
            i = up.get(i)
    tmp = w.path.with_suffix(".bspfix")
    tmp.write_bytes(data)
    v = World(tmp)
    left = len(culled(v)) + len(unzoned(v))
    if left or v.zones == w.zones and bare:
        tmp.unlink()
        raise ValueError(f"{left} faces still not drawn after the repair")
    tmp.replace(w.path)
    seen = {tuple(p.round(1)): h["area"] / len(h["points"]) for h in hits for p in h["points"]}
    return [f"black hole around {at}: {a:.0f} uu^2 the game would have skipped, render boxes corrected" for at, a, _ in _places(list(seen.items()))] + [
        f"piece not drawn around {at}: {a:.0f} uu^2 without a zone, zone written" for at, a, _ in
        _places([(p.tolist(), h["area"] / len(h["points"])) for h in bare for p in h["points"]])]


def gate(unr: str | Path, other: list[str] = ()) -> dict:
    """Repair what can be repaired, then check again. other: FAIL lines of the checks that need the design.
    {"ready": bool, "repaired": [...], "faults": [...]}"""
    fixed, faults, warn = [], [], []
    try:
        fixed = repair(unr)
        faults = check(unr)
        warn = warnings(World(unr))
    except (ValueError, IndexError, struct.error, OSError) as ex:  # an unread BSP is an unchecked one: never pass it
        faults = [f"FAIL: BSP gate could not read or repair the map: {ex}"]
    faults += [x for x in other if x.startswith("FAIL") and x not in faults]
    out = {"ready": not faults, "repaired": fixed, "faults": faults, "warnings": warn}
    if fixed:
        out["note"] = "repaired in the built file: a rebuild in UnrealEd brings these back, run repair_bsp on the map afterwards"
    return out


if __name__ == "__main__":
    fix = "--repair" in sys.argv
    bad = 0
    for f in [a for a in sys.argv[1:] if not a.startswith("--")]:
        done = repair(f) if fix else []
        r = check(f)
        bad += bool(r)
        print(f"{Path(f).name}: {'OK' if not r else 'FAULTS'}", *(f"  fixed: {x}" for x in done), *(f"  {x}" for x in r + warnings(World(f))), sep="\n")
    sys.exit(bool(bad))
