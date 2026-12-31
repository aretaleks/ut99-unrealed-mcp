"""
Scale the plan of an existing map (x and y; heights stay, so jumps, lifts, steps and doors play as before).

rescale_t3d(text, sx, sy) rewrites a T3D export:
* brushes and movers: rotation, mirroring and pre-pivot are baked into the vertices, then the plan is scaled. A scale
  that differs in x and y doesn't commute with a rotated brush, so it can't be done with MainScale / PostScale.
  Textures are stretched with their faces: everything the author fitted (lamps, trims, arches) stays fitted and no
  seam appears.
* every other actor: the location. Lights reach as far as the longer stretch (with the mean of both, CTF-Complex-ED2 had
  13% dark floor instead of 9%); kickers and triggers get a radius that grows with the plan.
* actors for which keep(name, location) is true stay untouched (sky room).
"""
from __future__ import annotations

import math
import re

import numpy as np

from patch import _brush_matrix, get_prop, set_props, split_t3d

LIGHT_RADIUS = 64  # class default of Light
_POLY = re.compile(r"(Begin Polygon.*?End Polygon)", re.S)
_NUM = r"[-+]?\d+(?:\.\d+)?"


def _v(line: str) -> np.ndarray:
    return np.array([float(x) for x in re.findall(_NUM, line.split(None, 1)[1])[:3]])


def _f(v) -> str:
    return ",".join(f"{x + 0.0:+013.6f}" for x in v)


def _loc(v) -> str:
    return "(" + ",".join(f"{a}={x:.6f}" for a, x in zip("XYZ", v)) + ")"


def _bake(block: str, S: np.ndarray) -> str:
    M, pre, loc = _brush_matrix(block)
    A = S @ M
    Ait = np.linalg.inv(A).T
    mirrored = np.linalg.det(M) < 0
    parts = _POLY.split(block)
    for i, part in enumerate(parts):
        if not part.startswith("Begin Polygon"):
            continue
        head, verts, tail = [], [], []
        for ln in part.split("\n"):
            s, ind = ln.strip(), ln[:len(ln) - len(ln.lstrip())]
            if s.startswith("Vertex "):
                verts.append(f"{ind}Vertex   {_f(A @ (_v(s) - pre))}")
            elif s.startswith("Origin "):
                head.append(f"{ind}Origin   {_f(A @ (_v(s) - pre))}")
            elif s.startswith("Normal "):
                n = Ait @ _v(s)
                head.append(f"{ind}Normal   {_f(n / np.linalg.norm(n))}")
            elif s.startswith("TextureU "):
                head.append(f"{ind}TextureU {_f(Ait @ _v(s))}")
            elif s.startswith("TextureV "):
                head.append(f"{ind}TextureV {_f(Ait @ _v(s))}")
            elif s.startswith("End Polygon"):
                tail.append(ln)
            else:
                head.append(ln)
        if mirrored:  # the baked brush has no negative scale left that would turn its faces round
            verts.reverse()
        parts[i] = "\n".join(head + verts + tail)
    props = {"Location": _loc(S @ loc), "Rotation": None, "PrePivot": None,
             "MainScale": "(SheerAxis=SHEER_ZX)", "PostScale": "(SheerAxis=SHEER_ZX)"}
    if get_prop(block, "BasePos") is not None:  # mover
        props |= {"BasePos": props["Location"], "BaseRot": None}
        for k, val in re.findall(r"^\s*(KeyPos\(\d+\))=(\(.*\))", block, flags=re.M):
            d = {a: float(x) for a, x in re.findall(rf"([XYZ])=({_NUM})", val)}
            props[k] = _loc(S @ np.array([d.get(a, 0.0) for a in "XYZ"]))
        if re.search(r"^\s*KeyRot\(", block, flags=re.M):
            raise ValueError("a mover with turning keys can't be scaled")
    return set_props("".join(parts), props)


def rescale_t3d(text: str, sx: float, sy: float, keep=lambda name, loc: False) -> str:
    S = np.diag([sx, sy, 1.0])
    r = math.sqrt(sx * sy)
    head, blocks, tail = split_t3d(text)
    out = [head]
    for b in blocks:
        t, cls = b["text"], b["cls"]
        loc = get_prop(t, "Location")
        p = np.array([float((re.search(rf"{a}=({_NUM})", loc or "") or [0, 0])[1]) for a in "XYZ"])
        if cls == "LevelInfo" or b["name"] == "Brush0" or keep(b["name"], p):
            pass
        elif "Begin Brush" in t:
            t = _bake(t, S)
        elif loc:
            props = {"Location": _loc(S @ p)}
            if cls == "Light":
                props["LightRadius"] = str(max(0, min(255, round((float(get_prop(t, "LightRadius") or LIGHT_RADIUS) + 1) * max(sx, sy, 1.0) - 1))))  # reach = 25 * (radius + 1), over the longer stretch
            elif cls in ("Kicker", "Trigger"):
                props["CollisionRadius"] = f"{float(get_prop(t, 'CollisionRadius') or 40) * r:.6f}"
            t = set_props(t, props)
        out.append(t)
    out.append(tail)
    return "".join(out)
