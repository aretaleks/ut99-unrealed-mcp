"""
Reader for the world BSP of a built UE1 map (.unr), and walk-surface checks against it.

The design-side checks (analysis.py) replay our own CSG; this reads what the engine actually built. It found that
on CTF-Slumgate every invisible fake-stairs ramp was missing from the BSP (a semisolid ramp over semisolid steps
leaves no collision - players walked the 16uu steps and got the step-up view jitter) and that the top step of most
flights had become a hole down to the floor.

Format (package version 69, UT 436-469): UModel = tagged properties, FBox, FSphere, Vectors, Points, Nodes, Surfs,
Verts, ... Collision uses the node tree: front of a node = outside, back = inside, nodes flagged NF_NotCsg
(non-solid brushes) don't change it.
"""
from __future__ import annotations

import math
import struct
from pathlib import Path

import numpy as np

from texpkg import Package

NF_NOTCSG = 0x01
PF_INVISIBLE = 0x01


class Model:
    """The parts of a UModel needed for point tests: node planes and children, surface flags."""

    def __init__(self, pkg: Package, exp: dict):
        p = pkg
        p.pos = exp["offset"]
        if exp["flags"] & 0x02000000:
            raise ValueError("model with a state frame")
        if p.names[p._ci()] != "None":  # world models have no tagged properties
            raise ValueError("model with properties")
        p.pos += 25 + 16  # FBox (min, max, IsValid) + FSphere
        n = p._ci()  # Vectors (normals, texture axes)
        self.vectors = list(struct.iter_unpack("<3f", p.data[p.pos:p.pos + 12 * n]))
        p.pos += 12 * n
        n = p._ci()
        self.points = list(struct.iter_unpack("<3f", p.data[p.pos:p.pos + 12 * n]))
        p.pos += 12 * n
        n = p._ci()
        self.nodes: list[tuple] = []  # (a, b, c, w, flags, iSurf, iBack, iFront)
        self.node_polys: list[tuple[int, int]] = []  # (iVertPool, NumVertices)
        for _ in range(n):
            a, b, c, w = struct.unpack_from("<4f", p.data, p.pos)
            p.pos += 24  # plane + ZoneMask
            flags = p.data[p.pos]
            p.pos += 1
            vp, isurf, iback, ifront, _ipl, _cb, _rb = (p._ci() for _ in range(7))
            nv = p.data[p.pos + 2]
            p.pos += 3 + 8  # iZone[2], NumVertices, iLeaf[2]
            self.nodes.append((a, b, c, w, flags, isurf, iback, ifront))
            self.node_polys.append((vp, nv))
        n = p._ci()
        self.surf_flags: list[int] = []
        self.surfs: list[tuple] = []  # (texture ref, base point, normal, U axis, V axis, panU, panV) - for render3d
        for _ in range(n):
            tex = p._ci()
            self.surf_flags.append(struct.unpack_from("<I", p.data, p.pos)[0])
            p.pos += 4
            base, vn, vu, vv, _lm, _bp = (p._ci() for _ in range(6))
            pan = struct.unpack_from("<2h", p.data, p.pos)
            p.pos += 4
            p._ci()
            self.surfs.append((tex, base, vn, vu, vv, *pan))
        n = p._ci()  # Verts: (pVertex, iSide)
        self.verts = [(p._ci(), p._ci())[0] for _ in range(n)]

    def poly(self, i: int) -> list[tuple[float, float, float]]:
        """Vertices of node i's polygon (empty for nodes without one)."""
        vp, nv = self.node_polys[i]
        return [self.points[self.verts[vp + k]] for k in range(nv)] if nv else []

    def outline(self, i: int, tol: float = 0.6) -> list[tuple[float, float, float]]:
        """poly(i) without near-duplicate vertices: T-junction fixes leave pairs 0.3uu apart that look concave."""
        out: list = []
        for v in self.poly(i):
            if not out or max(abs(v[k] - out[-1][k]) for k in range(3)) > tol:
                out.append(v)
        while len(out) > 1 and max(abs(out[0][k] - out[-1][k]) for k in range(3)) <= tol:
            out.pop()
        return out

    def solid(self, x: float, y: float, z: float) -> bool:
        """True if the point is inside solid (UModel point classification, NotCsg nodes pass through)."""
        nodes = self.nodes
        i, outside = 0, True
        while i != -1:
            a, b, c, w, flags, _s, iback, ifront = nodes[i]
            front = a * x + b * y + c * z - w >= 0
            if not flags & NF_NOTCSG:
                outside = front
            i = ifront if front else iback
        return not outside

    def floor_z(self, x: float, y: float, z_from: float, z_to: float, step: float = 1.0) -> float | None:
        """Height of the first solid below (x, y, z_from), searched down to z_to; None if none (or z_from is solid)."""
        if self.solid(x, y, z_from):
            return None
        z = z_from
        while z > z_to:
            nz = z - step
            if self.solid(x, y, nz):
                lo, hi = nz, z  # refine to 1/16 uu
                for _ in range(5):
                    mid = (lo + hi) / 2
                    if self.solid(x, y, mid):
                        lo = mid
                    else:
                        hi = mid
                return hi
            z = nz
        return None


def world_model(path: str | Path) -> Model:
    """The level's world BSP: the Model export with the most nodes (brush models have none)."""
    pkg = Package(path)
    best = None
    for e in pkg.exports:
        if e["size"] <= 0 or pkg.class_of(e) != "Model":
            continue
        try:
            m = Model(pkg, e)
        except (ValueError, IndexError, struct.error):
            continue
        if best is None or len(m.nodes) > len(best.nodes):
            best = m
            best.package = pkg  # texture references in surfs resolve against it
    if best is None:
        raise ValueError(f"{path}: no world model found")
    return best


# ------------------------------------------------------------------ walk-surface checks for generated maps
def _wedge_samples(e) -> tuple[list[tuple[float, float, float]], float]:
    """Points on the slope of a wedge brush (inner part, three lanes) and its rise per uu."""
    (cx, cy, cz), (sx, sy, sz) = e.params["location"], e.params["size"]
    yaw = math.radians(e.params.get("yaw", 0))
    ux, uy = math.cos(yaw), math.sin(yaw)  # local +X (the high end) in world space
    vx, vy = -uy, ux
    pts = []
    for t in (0.15, 0.3, 0.45, 0.6, 0.75, 0.9):
        for lane in (-0.3, 0.0, 0.3):
            a, b = (t - 0.5) * sx, lane * sy
            pts.append((cx + ux * a + vx * b, cy + uy * a + vy * b, cz - sz / 2 + t * sz))
    return pts, sz / sx


def walk_surface_problems(doc, unr: str | Path) -> list[str]:
    """Compare the built BSP with the walk surfaces the project asks for: every ramp (wedge brush, incl. invisible
    fake-stairs ramps) must collide along its slope, and every stair step must have its top where it should be
    (or a ramp over it) - not a hole."""
    try:
        m = world_model(unr)
    except Exception as ex:  # never fail a build over this check
        return [f"Walk-surface check skipped: {ex}"]
    out = []
    ramps = [e for e in doc.elements if e.kind == "brush" and e.params.get("shape") == "wedge"
             and e.params.get("csg") in ("add", "semisolid")]
    for e in ramps:
        pts, _rise = _wedge_samples(e)
        tol = 3  # a point trace hits the slope plane itself; step tops under a missing ramp are 4-16uu lower
        miss = 0
        for x, y, z in pts:
            f = m.floor_z(x, y, z + 48, z - 64)
            if f is None or abs(f - z) > tol:
                miss += 1
        if miss > len(pts) // 3:
            fake = e.params.get("poly_flags", 0) & PF_INVISIBLE
            what = "invisible fake-stairs ramp" if fake else "ramp"
            hint = ("players walk the steps underneath (step-up view jitter). Steps under a fake ramp must be "
                    "solid adds, not semisolid - re-run add_stairs, or update_element the steps to csg='add'"
                    if fake else "players fall through or bump along it - check overlapping semisolid brushes")
            out.append(f"FAIL: {what} #{e.id} is missing from the built BSP ({miss}/{len(pts)} samples have no "
                       f"slope there) - {hint}")
    steps = [e for e in doc.elements if e.kind == "brush" and e.params.get("shape") == "box"
             and e.params.get("csg") in ("add", "semisolid") and str(e.params.get("group", "")).startswith("Stairs")
             and not str(e.params.get("group", "")).endswith(("Tunnel", "FakeRamp"))]
    holes: dict[str, list[int]] = {}
    for e in steps:
        (cx, cy, cz), (sx, sy, sz) = e.params["location"], e.params["size"]
        top = cz + sz / 2
        for fx, fy in ((0, 0), (-0.3, -0.3), (0.3, 0.3), (-0.3, 0.3), (0.3, -0.3)):
            x, y = cx + fx * sx, cy + fy * sy
            f = m.floor_z(x, y, top + 40, top - 400, 2.0)
            if f is None or f < top - 4:
                holes.setdefault(str(e.params.get("group")), []).append(e.id)
                break
    for grp, ids in holes.items():
        out.append(f"FAIL: stair step(s) #{', #'.join(map(str, ids))} ({grp}) are holes in the built BSP - the "
                   "floor there is lower than the step top. Semisolid steps overlapping other semisolid brushes "
                   "cause this; make the steps solid adds")
    return out


def missing_faces(doc, unr: str | Path, step: float = 32, max_items: int = 8) -> list[str]:
    """Holes: visible surface in the design that has no polygon in the built BSP (UE1 drops polygons where cuts leave
    slivers). Samples every solid brush face on a grid; a sample counts when the space in front of it is open and the
    space behind it is not. Reported per spot, with the detail brush next to it as the likely cause."""
    import texalign  # imports analysis; kept out of the module top to avoid a cycle
    try:
        m = world_model(unr)
    except Exception as ex:  # never fail a build over this check
        return [f"Missing-face check skipped: {ex}"]
    C, N, own, bent = _visible_samples(doc, step)
    if not len(own):
        return []
    idx = [i for i in range(len(m.nodes)) if m.node_polys[i][1] >= 3]
    P = np.array([m.nodes[i][:4] for i in idx])
    hit = np.zeros(len(C), bool)
    for j, i in enumerate(idx):
        c = np.flatnonzero(~hit & (np.abs(C @ P[j, :3] - P[j, 3]) < 0.6 + bent))
        c = c[np.abs(N[c] @ P[j, :3]) > np.where(bent[c] > 0, 0.97, 0.99)]
        if not len(c):
            continue
        V = np.array(m.outline(i))
        if len(V) < 3:
            continue
        E = np.roll(V, -1, 0) - V
        side = np.einsum("ijk,k->ij", np.cross(E[None], C[c][:, None] - V[None]), P[j, :3])
        tol = 0.5 * np.linalg.norm(E, axis=1)
        hit[c[(side >= -tol).all(1) | (side <= tol).all(1)]] = True
    miss = np.flatnonzero(~hit)
    det = [(e.id, e.params["group"], doc.brush_polys(e)) for e in doc.elements
           if e.kind == "brush" and str(e.params.get("group", "")).startswith("Detail")] if len(miss) else []
    boxes = [(i, g, np.array([v for p in ps for v in p.verts]) + np.array(loc)) for i, g, (loc, ps) in det]
    out, left = [], list(miss)
    while left:
        c = C[left[0]]
        grp = [k for k in left if np.abs(C[k] - c).max() < 128]
        left = [k for k in left if k not in set(grp)]
        if len(grp) < 2:
            continue  # single samples are wedge tips
        near = sorted((float(np.linalg.norm(np.maximum(0, np.maximum(b.min(0) - c, c - b.max(0))))), i, g) for i, g, b in boxes)
        cause = f"; nearest detail #{near[0][1]} ({near[0][2]})" if near and near[0][0] < 128 else ""
        out.append(f"FAIL: hole in the built BSP at {[round(float(v)) for v in c]} (face of #{own[grp[0]]}, {len(grp)} samples)"
                   f"{cause} - move or remove a brush there, or put its vertices on a coarser grid")
    return out[:max_items] + ([f"... and {len(out) - max_items} more holes"] if len(out) > max_items else [])


def missing_sheets(doc, unr: str | Path, step: float = 16, max_items: int = 8) -> list[str]:
    """Pieces of visible sheets (water, glass, grates) that the built BSP lacks. missing_faces can't see them: a sheet has open
    space on both sides. A sample counts when the built map is open right before and behind it."""
    m = world_model(unr)
    polys = [(np.array(n[:4]), np.array(m.outline(i), float)) for i, n in enumerate(m.nodes)
             if m.node_polys[i][1] >= 3 and not m.surf_flags[n[5]] & PF_INVISIBLE]
    polys = [(p, q) for p, q in polys if len(q) >= 3]
    plane = np.array([p for p, _ in polys]).reshape(-1, 4)
    out = []
    for e in doc.elements:
        if e.kind != "brush" or e.params.get("csg") != "nonsolid" or (e.params.get("actor_flags") or 0) & PF_INVISIBLE:
            continue
        loc, faces = doc.brush_polys(e)
        for p in faces:
            if (p.flags or 0) & PF_INVISIBLE or (e.params.get("poly_flags") or 0) & PF_INVISIBLE:
                continue
            V = np.array(p.verts, float) + np.array(loc, float)
            nn = sum(np.cross(V[i] - V[0], V[i + 1] - V[0]) for i in range(1, len(V) - 1))
            if np.linalg.norm(nn) < 512:
                continue
            n = nn / np.linalg.norm(nn)
            a = (V[1] - V[0]) / np.linalg.norm(V[1] - V[0])
            b = np.cross(n, a)
            u, v = (V - V[0]) @ a, (V - V[0]) @ b
            gu, gv = np.meshgrid(np.arange(u.min() + 3.3, u.max(), step), np.arange(v.min() + 4.1, v.max(), step), indexing="ij")
            P = V[0] + gu.reshape(-1, 1) * a + gv.reshape(-1, 1) * b
            P = P[_within(V, n, P, -1.0)]
            if not len(P):
                continue
            hit = np.zeros(len(P), bool)
            for k in np.flatnonzero((np.abs(plane[:, :3] @ n) > .999) & (np.abs(plane[:, :3] @ V[0] - plane[:, 3]) < .6)):
                hit |= _within(polys[k][1], plane[k, :3], P, .5)
            miss = [q for q in P[~hit] if all(not m.solid(*(q + s * d * n)) for s in (1, -1) for d in (.5, 2, 6))]
            if len(miss) >= 2:
                c = np.mean(miss, 0)
                out.append(f"FAIL: sheet #{e.id} lacks a piece in the built BSP at {[round(float(x)) for x in c]} ({len(miss)} of {len(P)} "
                           "samples): a brush crosses it there - end that brush before the sheet, or carve first and add the sheet last")
    return out[:max_items] + ([f"FAIL: ... and {len(out) - max_items} more sheets"] if len(out) > max_items else [])


def _within(V, n, P, tol: float) -> np.ndarray:
    """Which points P of a plane lie inside the convex polygon V, grown by tol"""
    E = np.roll(V, -1, 0) - V
    side = np.einsum("ijk,k->ij", np.cross(E[None], P[:, None] - V[None]), n) / (np.linalg.norm(E, axis=1) + 1e-9)
    return (side >= -tol).all(1) | (side <= tol).all(1)


_samples: dict = {}


def _visible_samples(doc, step: float) -> tuple:
    """Points on faces that must be visible: every `step` uu, and every 8 uu round the corners of brushes, where UE1 loses small
    pieces (CTF-Cenote-v2: an 8 uu strip of floor between two stairwells slipped through a 32 uu grid). Kept between the trial
    builds of autofix, which only re-order brushes."""
    import texalign
    key = hash(tuple(sorted(f"{e.id}{e.params}" for e in doc.elements if e.kind == "brush")))
    if key in _samples:
        return _samples[key]
    C, N, own, cut, bent = [], [], [], [], []  # bent: how far a rounded face is off flat; UE1 builds it as triangles
    B = [(e, *doc.brush_polys(e)) for e in doc.elements if e.kind == "brush"
         and e.params.get("csg") in ("semisolid", "add", "subtract") and e.params.get("shape") != "sheet"
         and not ((e.params.get("actor_flags") or 0) | (e.params.get("poly_flags") or 0)) & PF_INVISIBLE]  # nobody sees a hole there
    crowd = {}  # 32 uu cells with corners of two or more brushes nearby
    for e, loc, polys in B:
        for c in {tuple(int((v[i] + loc[i]) // 32) for i in range(3)) for p in polys for v in p.verts}:
            for o in np.ndindex(3, 3, 3):
                crowd.setdefault((c[0] + o[0] - 1, c[1] + o[1] - 1, c[2] + o[2] - 1), set()).add(e.id)
    crowd = {c for c, ids in crowd.items() if len(ids) >= 3}
    for e, loc, polys in B:
        s = -1.0 if e.params["csg"] == "subtract" else 1.0
        for p in polys:
            V = np.array(p.verts, float) + np.array(loc, float)
            nn = sum(np.cross(V[i] - V[0], V[i + 1] - V[0]) for i in range(1, len(V) - 1))
            area = np.linalg.norm(nn) / 2
            if area < 32:
                continue
            n = nn / (2 * area)
            a = (V[1] - V[0]) / np.linalg.norm(V[1] - V[0])
            b = np.cross(n, a)
            u, v = (V - V[0]) @ a, (V - V[0]) @ b
            gu, gv = (np.arange(q.min() + min(step, np.ptp(q)) / 2, q.max(), step) for q in (u, v))
            # off the 8uu grid: on the seam between two brushes the design's state is undefined
            G = np.array([V.mean(0) + 1.37 * a + 2.11 * b] + [V[0] + (x + 1.37) * a + (y + 2.11) * b for x in gu for y in gv])
            fu, fv = np.meshgrid(np.arange(u.min() + 2.6, u.max(), 8), np.arange(v.min() + 3.3, v.max(), 8), indexing="ij")
            F = V[0] + fu.reshape(-1, 1) * a + fv.reshape(-1, 1) * b
            F = F[np.fromiter((tuple(c) in crowd for c in (F // 32).astype(int).tolist()), bool, len(F))]
            G = np.concatenate([G, F])
            E = np.roll(V, -1, 0) - V
            E /= np.linalg.norm(E, axis=1)[:, None]
            side = np.einsum("ijk,k->ij", np.cross(E[None], G[:, None] - V[None]), n)
            G = G[(side > 1.0).all(1)]  # 1uu inside the face: samples on an edge prove nothing
            C.append(G)
            N.append(np.tile(s * n, (len(G), 1)))
            own += [e.id] * len(G)
            off = float(np.abs((V - V[0]) @ n).max())
            bent += [2 * off if off > 0.05 else 0.0] * len(G)
            cut += [s < 0] * len(G)
    if not own:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0, int), np.zeros(0)
    C, N, own, cut = np.concatenate(C), np.concatenate(N), np.array(own), np.array(cut)
    sp = texalign.Space(doc)
    vis = np.zeros(len(C), bool)
    for k in range(0, len(C), 20000):
        c, n = C[k:k + 20000], N[k:k + 20000]
        # .15 as well: the last unit of floor under the toe of a ramp that runs into it isn't visible
        behind = sp.state(c - n)  # a carve only has a face where rock is left behind it, not where a trim crosses its mouth
        # .15 here too: just inside the rim of a sunken slope rock is left 1 below, but the floor itself is cut away
        behind = np.where(cut[k:k + 20000] & (sp.state(c - .15 * n) != 0), 1, behind)
        vis[k:k + 20000] = (sp.state(c + n) == 1) & (sp.state(c + .15 * n) == 1) & np.where(cut[k:k + 20000], behind == 0, behind != 1)
    if len(_samples) > 1:  # a patched map and its original are checked in turn
        _samples.clear()
    _samples[key] = C[vis], N[vis], own[vis], np.array(bent)[vis]
    return _samples[key]


def portal_faces(unr: str | Path) -> list[str]:
    """Visible polygons lying in the plane of a zone portal, under it: the game shows them black or see-through."""
    m = world_model(unr)
    Z, O = [], []
    for i, n in enumerate(m.nodes):
        V = np.array(m.outline(i), float)
        if len(V) >= 3 and not m.surf_flags[n[5]] & 1:
            (Z if m.surf_flags[n[5]] & 0x04000000 else O).append((np.array(n[:4], float), V))
        elif len(V) >= 3 and m.surf_flags[n[5]] & 0x04000000:
            Z.append((np.array(n[:4], float), V))
    if not Z or not O:
        return []
    P, out = np.array([o[0] for o in O]), []
    for z, V in Z:
        s = P[:, :3] @ z[:3]
        for j in np.flatnonzero((np.abs(np.abs(s) - 1) < 1e-3) & (np.abs(P[:, 3] * np.sign(s) - z[3]) < 0.6)):
            a = _overlap(V, O[j][1], z[:3])
            at = O[j][1].mean(0).round().astype(int).tolist()
            if a > 64 and not any(str(at) in x for x in out):
                out.append(f"WARN: zone portal in the plane of a visible face at {at} ({a:.0f} uu^2): can be black or see-through "
                           "in the game. Move the portal 16uu along its normal")
    return out[:8]


def _overlap(P: np.ndarray, Q: np.ndarray, n: np.ndarray) -> float:
    """Shared area of two convex polygons in one plane."""
    a = (P[1] - P[0]) / np.linalg.norm(P[1] - P[0])
    b = np.cross(n, a)
    p, q = np.c_[P @ a, P @ b], np.c_[Q @ a, Q @ b]

    def area(x):
        return 0.5 * float(np.sum(x[:, 0] * np.roll(x[:, 1], -1) - np.roll(x[:, 0], -1) * x[:, 1]))
    if area(q) < 0:
        q = q[::-1]
    for i in range(len(q)):
        c, e = q[i], q[(i + 1) % len(q)] - q[i]
        s = e[0] * (p[:, 1] - c[1]) - e[1] * (p[:, 0] - c[0])
        o = []
        for j in range(len(p)):
            k = (j + 1) % len(p)
            if s[j] >= 0:
                o.append(p[j])
            if s[j] * s[k] < 0:
                o.append(p[j] + (p[k] - p[j]) * s[j] / (s[j] - s[k]))
        if len(o) < 3:
            return 0.0
        p = np.array(o)
    return abs(area(p))
