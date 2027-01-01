"""
Textured perspective views of a built map (.unr), drawn in software (numpy) from its world BSP.

UCC can't render, and the wireframe previews don't show whether a room looks bland. This reads what the engine really
built (unrbsp.py): every polygon with its texture, alignment and flags, plus the light actors. It is an
approximation: lights have no shadows, meshes (decorations, flags) and movers are not drawn, sky surfaces are flat
blue. Good for judging shape, proportion, texture choice and lighting rhythm; not for judging the final light.
"""
from __future__ import annotations

import io
import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import bspcheck
import detail
import unrbsp
from mapgen import (PF_FAKEBACKDROP, PF_INVISIBLE, PF_MASKED, PF_PORTAL, PF_TRANSLUCENT, PF_TWOSIDED, PF_UNLIT)
from texpkg import Package

PF_MODULATED = 0x40
_packages: dict[str, Package | None] = {}
_textures: dict[tuple, tuple | None] = {}
_scenes: dict[tuple, "Scene"] = {}


# ------------------------------------------------------------------ reading
def _props(pkg: Package, exp: dict) -> tuple[dict, int]:
    """Tagged properties of an object as {name: int | bytes} (last value wins) and the position after them."""
    d = pkg.data
    pkg.pos = exp["offset"]
    if exp["flags"] & 0x02000000:  # RF_HasStack: actors carry a state frame first
        node = pkg._ci()
        pkg._ci()
        pkg.pos += 12
        if node:
            pkg._ci()
    out: dict = {}
    while True:
        name = pkg.names[pkg._ci()]
        if name == "None":
            return out, pkg.pos
        info = d[pkg.pos]
        pkg.pos += 1
        ptype, stype, arr = info & 0x0F, (info >> 4) & 7, info & 0x80
        if ptype == 10:
            pkg._ci()
        size = {0: 1, 1: 2, 2: 4, 3: 12, 4: 16}.get(stype)
        if size is None:
            if stype == 5:
                size = d[pkg.pos]
                pkg.pos += 1
            elif stype == 6:
                size = struct.unpack_from("<H", d, pkg.pos)[0]
                pkg.pos += 2
            else:
                size = pkg._i32()
        if ptype == 3:  # bool: the value is the array bit
            out[name] = 1 if arr else 0
            continue
        if arr:
            b = d[pkg.pos]
            pkg.pos += 1
            if b & 0x80:
                pkg.pos += 1 if not b & 0x40 else 3
        start = pkg.pos
        if ptype == 5:
            out[name] = pkg._ci()
        elif ptype == 1:
            out[name] = d[start]
        elif ptype == 2:
            out[name] = struct.unpack_from("<i", d, start)[0]
        else:
            out[name] = d[start:start + size]
        pkg.pos = start + size


def _load_texture(pkg: Package, exp: dict) -> tuple | None:
    """(RGB float array, opaque mask) of a palettized texture's top mip; None if it can't be decoded."""
    props, pos = _props(pkg, exp)
    if props.get("Format", 0) != 0 or props.get("Palette", 0) <= 0:
        return None
    pkg.pos = pos
    n = pkg._ci()
    if n < 1:
        return None
    if pkg.version >= 63:
        pkg.pos += 4
    size = pkg._ci()
    raw = np.frombuffer(pkg.data, np.uint8, size, pkg.pos)
    pkg.pos += size
    w, h = pkg._i32(), pkg._i32()
    if w * h != size:
        return None
    _, ppos = _props(pkg, pkg.exports[props["Palette"] - 1])
    pkg.pos = ppos
    pal = np.frombuffer(pkg.data, np.uint8, 4 * pkg._ci(), pkg.pos).reshape(-1, 4)[:, :3].astype(np.float32) / 255
    idx = np.minimum(raw.reshape(h, w), len(pal) - 1)
    return pal[idx], idx != 0


def _find_package(game_dir: Path, name: str) -> Package | None:
    key = name.lower()
    if key not in _packages:
        _packages[key] = None
        for sub, ext in (("Textures", ".utx"), ("System", ".u"), ("Maps", ".unr")):
            f = game_dir / sub / (name + ext)
            if f.exists():
                try:
                    _packages[key] = Package(f)
                except (ValueError, IndexError, struct.error, OSError):
                    pass
                break
    return _packages[key]


def texture(game_dir: Path, pkg: Package, ref: int) -> tuple | None:
    """Pixels for a texture reference of a map (import from a package, or embedded)."""
    if not ref:
        return None
    path = pkg.path_of(ref)
    key = (str(pkg.path), path)
    if key in _textures:
        return _textures[key]
    out = None
    try:
        if ref > 0:
            out = _load_texture(pkg, pkg.exports[ref - 1])
        else:
            src = _find_package(game_dir, path.split(".")[0])
            nm = path.split(".")[-1].lower()
            if src is not None:
                for e in src.exports:
                    if e["name"].lower() == nm and src.class_of(e).endswith("Texture"):
                        out = _load_texture(src, e)
                        if out is not None:
                            break
    except (IndexError, struct.error, ValueError, KeyError):
        out = None
    _textures[key] = out
    return out


def named(game_dir: Path, name: str) -> tuple | None:
    """Pixels of 'Package.Group.Name' (or 'Package.Name')."""
    key = ("", name.lower())
    if key not in _textures:
        _textures[key] = None
        pkg = _find_package(game_dir, name.split(".")[0])
        for e in pkg.exports if pkg else ():
            if e["name"].lower() == name.split(".")[-1].lower() and pkg.class_of(e).endswith("Texture"):
                try:
                    _textures[key] = _load_texture(pkg, e)
                except (IndexError, struct.error, ValueError, KeyError):
                    pass
                if _textures[key] is not None:
                    break
    return _textures[key]


def named_colour(game_dir: Path, name: str) -> str:
    t = named(game_dir, name)
    return detail.colour_of(t[0]) if t is not None else ""


def grain(im: tuple | None) -> float:
    """Fine contrast of a texture: how much it differs from itself blurred over 9 texels. Calm stone 0.02-0.05, busy 0.07+."""
    if im is None:
        return 0.0
    g = b = im[0] @ np.array([.3, .59, .11], np.float32)
    for ax in (0, 1):
        b = sum(np.roll(b, i, ax) for i in range(-4, 5)) / 9
    return float((g - b).std())


def _hsv(h: int, s: int) -> np.ndarray:
    """UT light colour: hue 0-255, saturation 255 = white."""
    x = h / 255 * 6
    rgb = np.clip([abs(x - 3) - 1, 2 - abs(x - 2), 2 - abs(x - 4)], 0, 1)
    k = s / 255
    return np.array(rgb, np.float32) * (1 - k) + k


def _lights(pkg: Package) -> np.ndarray:
    """Every actor that emits light: rows of x, y, z, reach, r, g, b."""
    rows = []
    for e in pkg.exports:
        if e["size"] <= 0 or not e["flags"] & 0x02000000:
            continue
        try:
            p, _ = _props(pkg, e)
        except (IndexError, struct.error, KeyError):
            continue
        cls = pkg.class_of(e)
        is_light = cls.endswith("Light") or cls == "Spotlight"
        if "Location" not in p or not (is_light or p.get("LightType", 0)) or p.get("LightEffect") == 12:
            continue
        b, r = p.get("LightBrightness", 64 if is_light else 0), p.get("LightRadius", 64 if is_light else 0)
        if not b or not r:
            continue
        loc = struct.unpack("<3f", p["Location"][:12])
        col = _hsv(p.get("LightHue", 0), p.get("LightSaturation", 255)) * b / 255
        rows.append([*loc, 25 * (r + 1), *col])
    return np.array(rows, np.float32).reshape(-1, 7)


def _never_drawn(unr) -> set[int]:
    """Nodes under an empty render box or without a zone: the game never draws them, so pictures show the hole players see."""
    try:
        w = bspcheck.World(unr)
    except (ValueError, IndexError, struct.error):
        return set()
    out, st = set(), [(0, False)]
    while st:
        i, off = st.pop()
        off = off or w.box[i] >= 0 and w.boxes[w.box[i]][0] > w.boxes[w.box[i]][3]
        if off:
            out.add(i)
        st += [(j, off) for j in w.kids[i]]
    return out | {h["node"] for h in bspcheck.unzoned(w)}


class Scene:
    """World BSP of a built map with per-node arrays for fast culling."""

    def __init__(self, unr: Path):
        self.path = unr
        self.model = m = unrbsp.world_model(unr)
        self.pkg = m.package
        self.lights = _lights(self.pkg)
        skipped = _never_drawn(unr)
        nodes = [i for i in range(len(m.nodes)) if len(m.outline(i)) >= 3 and i not in skipped
                 and not m.surf_flags[m.nodes[i][5]] & (PF_INVISIBLE | PF_PORTAL)]
        self.nodes = np.array(nodes, int)
        self.plane = np.array([m.nodes[i][:4] for i in nodes], float).reshape(-1, 4)
        self.surf = np.array([m.nodes[i][5] for i in nodes], int)
        self.flags = np.array([m.surf_flags[k] for k in self.surf], np.int64)
        self.polys = [np.array(m.outline(i), float) for i in nodes]
        self.centre = np.array([p.mean(0) for p in self.polys]).reshape(-1, 3)
        self.radius = np.array([np.sqrt(((p - c) ** 2).sum(1).max()) for p, c in zip(self.polys, self.centre)])
        # surface identity: same plane + same texture = one continuous surface to the eye
        key = np.column_stack([np.round(self.plane[:, :3] * 50), np.round(self.plane[:, 3] / 2),
                               [m.surfs[k][0] for k in self.surf]])
        self.ident = np.unique(key, axis=0, return_inverse=True)[1].reshape(-1)
        self.tex = np.array([m.surfs[k][0] for k in self.surf], int)


def load(unr: str | Path) -> Scene:
    f = Path(unr)
    key = (str(f.resolve()), f.stat().st_mtime)
    if key not in _scenes:
        _scenes.clear()
        _scenes[key] = Scene(f)
    return _scenes[key]


# ------------------------------------------------------------------ drawing
def _clip_near(P: np.ndarray, f: np.ndarray, near: float) -> np.ndarray:
    d = P @ f - near
    if (d >= 0).all():
        return P
    out = []
    for i in range(len(P)):
        a, b, da, db = P[i], P[(i + 1) % len(P)], d[i], d[(i + 1) % len(P)]
        if da >= 0:
            out.append(a)
        if (da >= 0) != (db >= 0):
            out.append(a + (b - a) * (da / (da - db)))
    return np.array(out)


class Camera:
    def __init__(self, eye, yaw, pitch, fov, width, height):
        self.eye = np.asarray(eye, float)
        y, p = math.radians(yaw), math.radians(pitch)
        self.f = np.array([math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), math.sin(p)])
        self.r = np.array([-math.sin(y), math.cos(y), 0.0])  # UE1 is left-handed: +Y is to the right of +X
        self.u = np.array([-math.sin(p) * math.cos(y), -math.sin(p) * math.sin(y), math.cos(p)])
        self.w, self.h = width, height
        self.foc = width / 2 / math.tan(math.radians(fov) / 2)
        X, Y = np.meshgrid(np.arange(width) + 0.5 - width / 2, height / 2 - np.arange(height) - 0.5)
        self.rays = self.f + (X[..., None] * self.r + Y[..., None] * self.u) / self.foc

    def visible(self, sc: Scene) -> np.ndarray:
        """Indices of nodes that face the camera and touch its view cone, nearest first."""
        side = self.eye @ sc.plane[:, :3].T - sc.plane[:, 3]
        ok = (side > 0.01) | ((sc.flags & PF_TWOSIDED != 0) & (side < -0.01))
        c = sc.centre - self.eye
        z, x, y = c @ self.f, c @ self.r, c @ self.u
        tx, ty = self.w / 2 / self.foc, self.h / 2 / self.foc
        R = sc.radius
        ok &= (z > -R) & (np.abs(x) - z * tx < R * math.hypot(1, tx)) & (np.abs(y) - z * ty < R * math.hypot(1, ty))
        idx = np.flatnonzero(ok)
        return idx[np.argsort((z - R)[idx])]

    def cover(self, sc: Scene, i: int, zb: np.ndarray):
        """(window slices, mask of pixels this node wins against the z-buffer, depth) or None."""
        n, w = sc.plane[i, :3], sc.plane[i, 3]
        side = n @ self.eye - w
        P = _clip_near(sc.polys[i] - self.eye, self.f, 1.0)
        if len(P) < 3:
            return None
        dep = P @ self.f
        sx, sy = P @ self.r / dep * self.foc + self.w / 2, self.h / 2 - P @ self.u / dep * self.foc
        x0, x1 = max(0, int(sx.min())), min(self.w, int(sx.max()) + 2)
        y0, y1 = max(0, int(sy.min())), min(self.h, int(sy.max()) + 2)
        if x0 >= x1 or y0 >= y1:
            return None
        gx, gy = np.arange(x0, x1) + 0.5, np.arange(y0, y1)[:, None] + 0.5
        sx2, sy2 = np.roll(sx, -1), np.roll(sy, -1)
        # even-odd, not "inside every edge": BSP polygons are concave by up to 0.2uu, which would draw as a black crack
        inside = np.zeros((y1 - y0, x1 - x0), bool)
        for ax, ay, bx, by in zip(sx, sy, sx2, sy2):
            if ay != by:
                inside ^= ((ay > gy) != (by > gy)) & (gx < (bx - ax) * (gy - ay) / (by - ay) + ax)
        if not inside.any():
            return None
        sl = (slice(y0, y1), slice(x0, x1))
        with np.errstate(divide="ignore", invalid="ignore"):
            t = -side / (self.rays[sl] @ n)
        win = inside & (t > 0) & (t < zb[sl] - 1e-4)
        return (sl, win, t) if win.any() else None


def _texels(sc: Scene, cam: Camera, i: int, sl, win, t, game_dir: Path):
    """(RGB, opaque mask or None) for the pixels a node covers."""
    m, k = sc.model, sc.surf[i]
    tex, base, _vn, vu, vv, pu, pv = m.surfs[k]
    num = int(win.sum())
    if sc.flags[i] & PF_FAKEBACKDROP:
        return np.broadcast_to(np.array([0.30, 0.42, 0.62], np.float32), (num, 3)), None
    img = texture(game_dir, sc.pkg, tex)
    if img is None:  # procedural (fire, water) or unknown format
        fire = "fire" in sc.pkg.ref_name(tex).lower()
        c = [1.0, 0.6, 0.2] if fire else [0.5, 0.45, 0.5]
        return np.broadcast_to(np.array(c, np.float32), (num, 3)), None
    W = cam.rays[sl][win] * t[win][:, None] + cam.eye - np.array(m.points[base])
    h, w = img[1].shape
    iu = np.floor(W @ np.array(m.vectors[vu]) + pu).astype(int) % w
    iv = np.floor(W @ np.array(m.vectors[vv]) + pv).astype(int) % h
    return img[0][iv, iu], img[1][iv, iu]


def gbuffer(sc: Scene, cam: Camera, game_dir: Path):
    """Opaque pass: depth and visible node per pixel (-1 = nothing), and the texture colour."""
    zb = np.full((cam.h, cam.w), np.inf)
    ids = np.full((cam.h, cam.w), -1, int)
    col = np.zeros((cam.h, cam.w, 3), np.float32)
    late = []
    for i in cam.visible(sc):
        fl = sc.flags[i]
        if fl & (PF_TRANSLUCENT | PF_MODULATED):
            late.append(i)
            continue
        got = cam.cover(sc, i, zb)
        if got is None:
            continue
        sl, win, t = got
        c, op = _texels(sc, cam, i, sl, win, t, game_dir)
        if fl & PF_MASKED and op is not None:
            q = np.argwhere(win)[op]
            win = np.zeros_like(win)
            win[q[:, 0], q[:, 1]] = True
            c = c[op]
        zb[sl][win], ids[sl][win], col[sl][win] = t[win], i, c
    return zb, ids, col, late


def view(unr: str | Path, eye, yaw: float = 0, pitch: float = 0, fov: float = 90, width: int = 960,
         height: int = 600, game_dir: Path | None = None, gain: float = 1.6, ambient: float = 0.12) -> Image.Image:
    """Picture from `eye` (world coordinates), looking along yaw (0 = +X, 90 = +Y) and pitch (up = positive)."""
    sc = load(unr)
    game_dir = game_dir or Path(unr).resolve().parents[1]
    cam = Camera(eye, yaw, pitch, fov, width, height)
    zb, ids, col, late = gbuffer(sc, cam, game_dir)
    hit = ids >= 0
    if hit.any():
        W = (cam.rays[hit] * zb[hit][:, None] + cam.eye).astype(np.float32)
        k = ids[hit]
        N = sc.plane[k, :3].astype(np.float32)
        N *= np.where((N * (cam.eye - W)).sum(1) < 0, -1, 1)[:, None].astype(np.float32)
        lum = np.full((len(W), 3), ambient, np.float32)
        lo, hi = W.min(0), W.max(0)
        for lx in sc.lights:
            if ((lx[:3] + lx[3] < lo) | (lx[:3] - lx[3] > hi)).any():
                continue
            d = lx[:3] - W
            d2 = np.einsum("ij,ij->i", d, d)
            near = np.flatnonzero(d2 < lx[3] ** 2)
            if not len(near):
                continue
            dist = np.sqrt(d2[near]) + 1e-3
            fall = (1 - dist / lx[3]) * np.clip(np.einsum("ij,ij->i", d[near], N[near]) / dist, 0, 1)
            lum[near] += fall[:, None] * lx[4:7]
        full = (sc.flags[k] & (PF_UNLIT | PF_FAKEBACKDROP)) != 0
        col[hit] = np.where(full[:, None], col[hit], col[hit] * np.minimum(lum * gain, 1.7))
    for i in late[::-1]:  # translucent / modulated surfaces, far to near
        got = cam.cover(sc, i, zb)
        if got is None:
            continue
        sl, win, t = got
        c, _ = _texels(sc, cam, i, sl, win, t, game_dir)
        if sc.flags[i] & PF_TRANSLUCENT:
            col[sl][win] = 1 - (1 - np.clip(col[sl][win], 0, 1)) * (1 - c)
        else:
            col[sl][win] = col[sl][win] * c * 2
    return Image.fromarray((np.clip(col, 0, 1) ** 0.75 * 255).astype(np.uint8))


# ------------------------------------------------------------------ how a map looks, in numbers
def _spots(sc: Scene, n: int, seed: int = 0) -> list:
    """Eye positions where players are: spawns and flags, then lights near them, dropped to the floor."""
    pkg, base = sc.pkg, []
    for e in pkg.exports:
        if e["size"] > 0 and pkg.class_of(e) in ("PlayerStart", "FlagBase"):
            try:
                p, _ = _props(pkg, e)
                base.append(struct.unpack("<3f", p["Location"][:12]))
            except (IndexError, struct.error, KeyError):
                pass
    if not base:
        return []
    B = np.array(base)
    rng = np.random.default_rng(seed)
    L = sc.lights[:, :3]
    if len(L):  # not the lights of the sky room
        L = L[np.array([np.linalg.norm(B - q, axis=1).min() < 1500 for q in L])]
    cand = [tuple(q) for q in rng.permutation(B)[:n // 2]] + [tuple(q) for q in rng.permutation(L)]
    out = []
    for x, y, z in cand:
        if len(out) >= n:
            break
        fz = sc.model.floor_z(x, y, z, z - 1024, 16)
        if fz is not None and not sc.model.solid(x, y, fz + 64):
            out.append((x, y, fz + 64))
    return out


def _lab(c):
    c = np.asarray(c, float)
    c = np.where(c > .04045, ((c + .055) / 1.055) ** 2.4, c / 12.92)
    x = c @ np.array([[.4124, .2126, .0193], [.3576, .7152, .1192], [.1805, .0722, .9505]]) / [.9505, 1, 1.089]
    f = np.where(x > .008856, np.cbrt(np.maximum(x, 0)), 7.787 * x + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def tones(sc: Scene, game_dir: Path, spots: int = 14) -> dict:
    """How much brightness and lit colour change within a view and from view to view (tones), and how strongly patterned the surfaces
    are (pattern). CTF-Hullbreach: everything blue and riveted, "too monotone, hard on the eyes"."""
    mean, gr, T, G, li = {}, {}, [], [], sc.lights
    if not len(li):
        return {}
    for j, eye in enumerate(_spots(sc, spots, 0)):
        for a in (0, 120, 240):
            zb, ids, _, _ = gbuffer(sc, Camera(eye, a + 37 * j, 8, 100, 60, 40), game_dir)
            ok = ids >= 0
            if ok.mean() < .5 or np.median(zb[ok]) < 96:
                continue
            k = ids[ok]
            k = k[(sc.flags[k] & PF_FAKEBACKDROP) == 0]
            if not len(k):
                continue
            n, c = np.unique(k, return_counts=True)
            C, g = [], 0.0
            for i, cc in zip(n, c):
                t = int(sc.tex[i])
                if t not in mean:
                    im = texture(game_dir, sc.pkg, t)
                    mean[t] = np.array([.3] * 3) if im is None else (im[0] / (255 if im[0].max() > 2 else 1)).reshape(-1, 3).mean(0)
                    gr[t] = 0.0 if im is None else grain(im) / max(float(mean[t].mean()), .08)
                w = np.clip(1 - np.linalg.norm(li[:, :3] - sc.centre[i], axis=1) / li[:, 3], 0, 1)
                L = (w[:, None] * li[:, 4:7]).sum(0) + .05 * li[:, 4:7].max()
                C.append(mean[t] * L / max(L.max(), 1e-6))
                g += cc * gr[t]
            C, w = _lab(np.clip(np.array(C), 0, 1)), c / c.sum()
            mu = w @ C
            T.append([*np.sqrt(w @ (C - mu) ** 2), mu[1], mu[2]])
            G.append(g / c.sum())
    if not T:
        return {}
    T = np.array(T)
    return {"tones": round(float(T[:, 0].mean() + np.hypot(T[:, 1], T[:, 2]).mean() + np.hypot(*T[:, 3:].std(0))), 1), "pattern": round(float(np.mean(G)), 2)}


def look(unr: str | Path, spots: int = 24, seed: int = 0, game_dir: Path | None = None) -> dict:
    """What players see, measured on small views (3 directions from each of `spots` places):
    textures per view, relief (how often neighbouring pixels lie on different surfaces), blank (share of the view
    taken by the largest single wall / ceiling surface), ceiling_flat (share of the visible ceiling that is one plane),
    fixtures (views with a visible light source surface), lights_with_fixture, coloured_lights."""
    sc = load(unr)
    game_dir = game_dir or Path(unr).resolve().parents[1]
    rows, ceil, ctex, harsh = [], [], [], []
    busy = {}
    for t in {int(t) for t in sc.tex}:
        im = texture(game_dir, sc.pkg, t)
        busy[t] = im is not None and min(im[0].shape[:2]) <= 128 and grain(im) > 0.06
    busy = {t for t, b in busy.items() if b}
    for j, eye in enumerate(_spots(sc, spots, seed)):
        for a in (0, 120, 240):
            cam = Camera(eye, a + 37 * j, 8, 100, 96, 64)
            zb, ids, _, _ = gbuffer(sc, cam, game_dir)
            ok = ids >= 0
            if ok.mean() < 0.5 or np.median(zb[ok]) < 96:  # nose against a wall
                continue
            k = np.where(ok, ids, 0)
            su = np.where(ok, sc.ident[k], -1)
            sky = (sc.flags[k] & PF_FAKEBACKDROP) != 0
            nz = sc.plane[k, 2]
            pix = ids.size
            tn, c = np.unique(sc.tex[k][ok & ~sky], return_counts=True)
            harsh.append((sum(int(n) for t, n in zip(tn, c) if int(t) in busy) / max(c.sum(), 1)))
            wall = su[ok & ~sky & (nz < 0.7)]
            big = np.unique(wall, return_counts=True)[1].max() if len(wall) else 0
            edge = ((su[:, 1:] != su[:, :-1]).mean() + (su[1:] != su[:-1]).mean()) / 2
            unl = ok & ~sky & ((sc.flags[k] & PF_UNLIT) != 0)
            rows.append(((c > 0.015 * pix).sum(), edge, big / pix, unl.mean() > 0.0008))
            cp = ok & ~sky & (nz < -0.3)
            if cp.mean() > 0.06:
                ceil.append(np.unique(su[cp], return_counts=True)[1].max() / cp.sum())
                ctex.append((np.unique(sc.tex[k][cp], return_counts=True)[1] > 0.04 * cp.sum()).sum())
    if not rows:
        return {"error": "no viewpoints (needs PlayerStarts)"}
    R = np.array(rows, float)
    U = sc.centre[((sc.flags & PF_UNLIT) != 0) & ((sc.flags & PF_FAKEBACKDROP) == 0)]
    L = sc.lights
    lit = np.mean([np.linalg.norm(U - q, axis=1).min() < 144 for q in L[:, :3]]) if len(U) and len(L) else 0.0
    tint = np.mean((L[:, 4:7].min(1) < 0.75 * L[:, 4:7].max(1))) if len(L) else 0.0
    return {"views": len(R), "textures_per_view": round(float(R[:, 0].mean()), 1),
            "relief": round(float(R[:, 1].mean()), 3), "blank": round(float(R[:, 2].mean()), 2), "harsh": round(float(np.mean(harsh)), 2),
            "ceiling_flat": round(float(np.mean(ceil)), 2) if ceil else None,
            "ceiling_textures": round(float(np.mean(ctex)), 1) if ctex else None,
            "views_with_light_fixture": round(float(R[:, 3].mean()), 2),
            "lights_with_fixture": round(float(lit), 2), "coloured_lights": round(float(tint), 2), **tones(sc, game_dir)}


def team_colours(unr: str | Path, game_dir: Path | None = None, radius: float = 1000) -> dict | None:
    """How differently the two bases are coloured within `radius` of the flags: red minus blue share of the light and of the
    surface textures at the red flag, minus the same at the blue flag. 0 = identical bases. None without two flags."""
    sc = load(unr)
    game_dir = game_dir or Path(unr).resolve().parents[1]
    fl = {}
    for e in sc.pkg.exports:
        if e["size"] > 0 and sc.pkg.class_of(e) == "FlagBase":
            p, _ = _props(sc.pkg, e)
            if "Location" in p:
                fl[int(p.get("Team", 0) or 0)] = np.array(struct.unpack("<3f", p["Location"][:12]))
    if not {0, 1} <= set(fl):
        return None

    def redness(c) -> float:
        return float((c[0] - c[2]) / max(c.sum(), 1e-6))
    li, tx, wrong = [], [], {}
    for t in (0, 1):
        q = sc.lights[np.linalg.norm(sc.lights[:, :3] - fl[t], axis=1) < radius] if len(sc.lights) else sc.lights
        li.append(redness(q[:, 4:7].sum(0)) if len(q) else 0.0)
        tot = np.zeros(3)
        for i in np.flatnonzero(np.linalg.norm(sc.centre - fl[t], axis=1) < radius):
            if ".sky" in sc.pkg.path_of(int(sc.tex[i])).lower() and sc.flags[i] & PF_UNLIT:
                continue  # the sky room lies right above the flag
            im = texture(game_dir, sc.pkg, int(sc.tex[i]))
            if im is not None:
                if not detail.is_water(sc.pkg.path_of(int(sc.tex[i]))) and detail.colour_of(im[0]) == ("blue", "red")[t] and sc.flags[i] & PF_FAKEBACKDROP == 0:
                    wrong.setdefault(f"{sc.pkg.path_of(int(sc.tex[i]))} at the {('red', 'blue')[t]} flag", [round(v) for v in sc.centre[i]])
                tot += im[0].reshape(-1, 3).mean(0) * sc.radius[i] ** 2
        tx.append(redness(tot))
    return {"light": round(li[0] - li[1], 2), "textures": round(tx[0] - tx[1], 3), "enemy_colours": wrong}


def contact_sheet(unr: str | Path, game_dir: Path | None = None, n: int = 9, w: int = 480, h: int = 320) -> Image.Image:
    """Views from places where players are, each in its most open direction, labelled with the camera."""
    sc = load(unr)
    game_dir = game_dir or Path(unr).resolve().parents[1]
    cells = []
    for eye in _spots(sc, n):
        best = max(range(0, 360, 45), key=lambda a: _open_depth(sc, eye, a, game_dir))
        im = view(unr, eye, best, 8, 100, w, h, game_dir)
        ImageDraw.Draw(im).text((4, 4), f"eye {[round(v) for v in eye]} yaw {best}", fill=(255, 255, 0))
        cells.append(im)
    sheet = Image.new("RGB", (3 * w, -(-len(cells) // 3) * h or h))
    for i, im in enumerate(cells):
        sheet.paste(im, ((i % 3) * w, (i // 3) * h))
    return sheet


def _open_depth(sc: Scene, eye, yaw: float, game_dir: Path) -> float:
    zb, ids, _, _ = gbuffer(sc, Camera(eye, yaw, 0, 90, 24, 16), game_dir)
    return float(np.median(np.where(ids >= 0, zb, 0)))


def png(img: Image.Image) -> bytes:
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


# ------------------------------------------------------------------ wall shapes
def _solid_test(model):
    """Vectorised UModel point classification: solid(points) -> bool array."""
    N = np.array([n[:4] for n in model.nodes], float)
    csg = np.array([not n[4] & unrbsp.NF_NOTCSG for n in model.nodes])
    back, front = np.array([n[6] for n in model.nodes]), np.array([n[7] for n in model.nodes])

    def solid(P):
        P = np.asarray(P, float)
        node, out, live = np.zeros(len(P), int), np.ones(len(P), bool), np.arange(len(P))
        while len(live):
            k = node[live]
            f = (N[k, :3] * P[live]).sum(1) - N[k, 3] >= 0
            c = csg[k]
            out[live[c]] = f[c]
            node[live] = np.where(f, front[k], back[k])
            live = live[node[live] != -1]
        return ~out
    return solid


def _slice(solid, eye, z: float, rays: int = 240, reach: float = 1536, step: float = 8) -> np.ndarray:
    """Distance to the first wall in every direction of the horizontal plane at height z (inf = beyond reach, 0 = inside)."""
    a = np.arange(rays) * 2 * np.pi / rays
    D = np.c_[np.cos(a), np.sin(a), np.zeros(rays)]
    o = np.array([eye[0], eye[1], z], float)
    t = np.arange(0, reach, step)
    hit = solid((o + D[:, None] * t[None, :, None]).reshape(-1, 3)).reshape(rays, -1)
    first = np.where(hit.any(1), hit.argmax(1), -1)
    hi = np.where(first >= 0, t[first], np.inf)
    lo = np.maximum(hi - step, 0)
    ok = np.flatnonzero(first > 0)
    for _ in range(5):
        mid = (lo[ok] + hi[ok]) / 2
        s = solid(o + D[ok] * mid[:, None])
        hi[ok], lo[ok] = np.where(s, mid, hi[ok]), np.where(s, lo[ok], mid)
    return hi


def _runs(d: np.ndarray) -> list[tuple[float, float]]:
    """Straight wall pieces (length, direction in degrees 0-180) seen in one slice."""
    n = len(d)
    a = np.arange(n) * 2 * np.pi / n
    P = np.c_[np.cos(a), np.sin(a)] * np.where(np.isfinite(d), d, 0)[:, None]
    out, cur = [], None  # cur = [start, last, unit direction]
    for i in range(n + 1):
        k = i % n
        if cur is not None:
            v = P[k] - cur[1]
            L = float(np.hypot(*v))
            grazing = L > 6 * max(d[k], 1) * 2 * np.pi / n + 24 if np.isfinite(d[k]) else True
            if not np.isfinite(d[k]) or grazing or (cur[2] is not None and abs(np.cross(cur[2], v)) > 2.5 + 0.03 * L):
                w = cur[1] - cur[0]
                if np.hypot(*w) > 4:
                    out.append((float(np.hypot(*w)), float(np.degrees(np.arctan2(w[1], w[0])) % 180)))
                cur = None if not np.isfinite(d[k]) else [P[k] if grazing else cur[1], P[k], None if grazing else v / max(L, 1e-6)]
            else:
                w = P[k] - cur[0]
                cur = [cur[0], P[k], w / max(np.hypot(*w), 1e-6)]
        elif np.isfinite(d[k]):
            cur = [P[k], P[k], None]
    return out


def wall_shapes(unr: str | Path, spots: int = 24, seed: int = 0) -> dict:
    """How the walls round the players are built, from horizontal slices of the BSP at body height and above:
    flat_run (length-weighted median length of straight wall pieces), long_flat (share of the wall length in pieces of
    512+ without a break), breaks (corners, jogs, buttresses per 1000uu of wall), profile (share of the walls whose surface
    moves by 20-256uu between 48 and 208 above the floor: battered, stepped, corbelled, niches, ledges), angled (share of
    the wall length that isn't parallel to an axis), room_sides (straight pieces of the surrounding outline), offset (share of
    the wall pieces 48+ wide with a parallel neighbour 16-200uu in front or behind: bays, buttresses, jogs)."""
    sc = load(unr)
    solid = _solid_test(sc.model)
    R, prof, sides = [], [], []
    for eye in _spots(sc, spots, seed):
        f = eye[2] - 64
        S = [_slice(solid, eye, f + h) for h in (48, 128, 208)]
        if (S[0] <= 0).any():
            continue
        r = _runs(S[0])
        R += r
        sides.append(sum(1 for q in r if q[0] >= 24))
        ok = np.isfinite(S[0]) & np.isfinite(S[2]) & (S[2] > 0) & np.isfinite(S[1])
        if ok.sum() > 40:
            dv = np.max([np.abs(q[ok] - S[0][ok]) for q in S[1:]], 0)
            prof.append(float(((dv >= 20) & (dv <= 256)).mean()))  # trims are thinner
    if not R:
        return {"spots": 0}
    L, A = np.array(R).T
    o = np.argsort(L)
    med = L[o][np.searchsorted(np.cumsum(L[o]), L.sum() / 2)]
    off = np.minimum(A % 90, 90 - A % 90)
    return {"spots": len(sides), "flat_run": round(float(med)), "long_flat": round(float(L[L >= 512].sum() / L.sum()), 2),
            "breaks": round(float(1000 * len(L) / L.sum()), 1), "profile": round(float(np.mean(prof)), 2) if prof else None,
            "angled": round(float(L[off > 5].sum() / L.sum()), 2), "room_sides": round(float(np.median(sides)), 1), "offset": _offset_walls(sc)}


def _offset_walls(sc: Scene) -> float:
    rows = []
    for (a, b, c, _), V in zip(sc.plane, sc.polys):
        if abs(c) < 0.05 and np.ptp(V[:, 2]) >= 96 and np.ptp(V @ np.array([-b, a, 0])) >= 48:
            rows.append((a, b, *V.mean(0)))
    A = np.array(rows)
    if not len(A):
        return 0.0
    n = 0
    for q in A:
        near = A[(A[:, :2] @ q[:2] > 0.999) & (np.linalg.norm(A[:, 2:] - q[2:], axis=1) < 500)]
        off = np.abs((near[:, 2:4] - q[2:4]) @ q[:2])
        n += bool(((off >= 16) & (off <= 200)).any())
    return round(n / len(A), 2)


def invisible_solid(doc, unr, n: int = 150000, seed: int = 1, max_items: int = 5) -> list[str]:
    """Places the design leaves open but the engine built solid (players and shots stop at nothing). The probe points of the
    verification build are too sparse for it: this samples every carved space of the final file."""
    B = []
    for e in doc.elements:
        if e.kind == "brush" and e.params.get("csg") == "subtract":
            loc, polys = doc.brush_polys(e)
            V = np.array([v for p in polys for v in p.verts], float) + np.array(loc, float)
            B.append((V.min(0), V.max(0)))
    if not B:
        return []
    lo, hi = np.array([b[0] for b in B]), np.array([b[1] for b in B])
    vol = np.prod(hi - lo, axis=1)
    rng = np.random.default_rng(seed)
    k = rng.choice(len(B), n, p=vol / vol.sum())
    P = lo[k] + rng.random((n, 3)) * (hi - lo)[k]
    P = P[_solid_test(unrbsp.world_model(unr))(P)]  # few points are left: only these need the design's answer
    if not len(P):
        return []
    sp = detail.Space(doc)
    inside = np.ones(len(P), bool)
    for off in ((0, 0, 0), (2, 0, 0), (-2, 0, 0), (0, 2, 0), (0, -2, 0), (0, 0, 2), (0, 0, -2)):  # not just a rounded face
        inside &= sp.state(P + np.array(off, float)) == detail.OPEN
    P = P[inside]
    cells: dict = {}
    for p in P:
        cells.setdefault(tuple((p // 256).astype(int)), []).append(p)
    big = sorted((c for c in cells.values() if len(c) >= 3), key=len, reverse=True)
    out = [f"FAIL: invisible solid around {np.mean(c, 0).round().astype(int).tolist()} ({len(c)} samples): the engine built open "
           "space solid. Usually a closed non-solid brush next to semisolid detail: make it semisolid or an actor"
           for c in big[:max_items]]
    return out + ([f"... and {len(big) - max_items} more places with invisible solid"] if len(big) > max_items else [])
