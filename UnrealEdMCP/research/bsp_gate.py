"""
Does the BSP gate (bspcheck.py, server._gated) catch and repair what it should?

Takes built maps (default: the five smallest of work/built_maps.json, or names / files given), works on copies in a temp folder:
  1. the map as built passes;
  2. render boxes emptied, as the engine did on CTF-Complex-ED3 -> found, repaired, found clean again, only the boxes changed;
  3. a render box cut in half -> the same;
  4. a surface without a texture, a face without its collision hull, a zone missing from a mask -> found, never "ready";
  5. a truncated file -> never "ready";
  6. the build loop tries other BSP settings and keeps the best, and a map with a fault left is NOT READY.

    python research/bsp_gate.py [map ...]
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bspcheck  # noqa: E402

MAPS = ROOT.parent / "Maps"


def visible(w) -> list[tuple[float, int]]:
    """(area, node) of faces with open space in front, largest first."""
    out = []
    for i in range(len(w.m.nodes)):
        s = w.points(i)
        if s and not w.m.nodes[i][4] & 1 and not w.m.solid(*(s[0][0] + 2 * s[1])):
            out.append((s[2], i))
    return sorted(out, reverse=True)


def box_over(w, node: int) -> int:
    """The lowest node that carries a render box over this one."""
    best, st = -1, [(0, -1)]
    while st:
        i, b = st.pop()
        b = i if w.box[i] >= 0 else b
        if i == node:
            return b
        st += [(j, b) for j in w.kids[i]]
    return best


def one(src: Path) -> list[str]:
    with tempfile.TemporaryDirectory() as t:
        return _one(src, Path(t))


def _one(src: Path, tmp: Path) -> list[str]:
    bad = []
    f = tmp / "test.unr"
    raw = src.read_bytes()
    f.write_bytes(raw)
    before = bspcheck.gate(f)
    if not before["ready"]:
        return [f"{src.stem}: not ready as built: {before['faults'][:2]}"]
    clean = f.read_bytes()
    w = bspcheck.World(f)
    vis = visible(w)
    n = next(i for _, i in vis if box_over(w, i) >= 0)
    b = w.box[box_over(w, n)]
    at = w.box_pos + 25 * b
    lo, hi = w.boxes[b][:3], w.boxes[b][3:]
    for what, vals in (("emptied box", [65536.0] * 3 + [-65536.0] * 3), ("halved box", [*lo, lo[0] + 1, hi[1], hi[2]])):
        d = bytearray(clean)
        struct.pack_into("<6f", d, at, *map(float, vals))
        f.write_bytes(d)
        found = [x for x in bspcheck.check(f) if "black hole" in x]
        g = bspcheck.gate(f)
        new = f.read_bytes()
        end = w.box_pos + 25 * len(w.boxes)
        if not found:
            bad.append(f"{src.stem}: {what} not found")
        if not g["ready"] or not g["repaired"] or bspcheck.check(f):
            bad.append(f"{src.stem}: {what} not repaired: {g['faults'][:2]}")
        if len(new) != len(clean) or new[:w.box_pos] != clean[:w.box_pos] or new[end:] != clean[end:]:
            bad.append(f"{src.stem}: {what}: the repair touched more than the render boxes")
    f.write_bytes(clean)

    def broken(what, change):
        v = bspcheck.World(f)
        change(v)
        keep, bspcheck.World = bspcheck.World, lambda _p: v
        try:
            if not any(what in x for x in bspcheck.check(f)):
                bad.append(f"{src.stem}: '{what}' not found")
        finally:
            bspcheck.World = keep

    def no_texture(v):
        s = v.m.nodes[n][5]
        v.m.surfs[s] = (0, *v.m.surfs[s][1:])

    def no_hull(v):
        v.hull = [-1] * len(v.hull)

    def no_mask(v):
        for i in range(len(v.masks)):
            v.masks[i] = 0
    broken("without a texture", no_texture)
    broken("without collision", no_hull)
    broken("wrong zone mask", no_mask)
    f.write_bytes(clean[:len(clean) // 2])
    if bspcheck.gate(f)["ready"]:
        bad.append(f"{src.stem}: a truncated file passes")
    return bad


def loop() -> list[str]:
    """server._gated and server._verdict with a faked build."""
    import server
    bad = []
    gate = bspcheck.gate
    try:
        for faults, builds, setting, ready in (([0], 1, None, True), ([2, 0], 2, server.BSP_ALTERNATIVES[0], True),
                                               ([3, 2, 1, 2], 5, server.BSP_ALTERNATIVES[1], False), ([1, 1, 1, 1], 5, None, False)):
            bsp, made = {"mode": "good", "balance": 15, "portal_bias": 70}, []
            by = {json.dumps(bsp | a, sort_keys=True): k for a, k in zip(({}, *server.BSP_ALTERNATIVES), faults)}

            def build():
                made.append(json.dumps(bsp, sort_keys=True))
                return {"ok": True}
            bspcheck.gate = lambda _o, _x=(): (lambda k: {"ready": not k, "faults": ["FAIL: x"] * k})(by[made[-1]])
            r = server._gated(build, Path("x"), bsp, list)
            v = server._verdict(r)
            if len(made) != builds or r["bsp"].get("settings") != setting or v["ready"] != ready or len(r["bsp"]["faults"]) != min(faults):
                bad.append(f"build loop: faults {faults} -> {len(made)} builds, {r['bsp']}, {v}")
        if server._verdict({})["ready"] or server._verdict({"bsp": {"ready": True, "faults": []}}, False)["ready"]:
            bad.append("verdict: ready without a build or with a failed verification")
    finally:
        bspcheck.gate = gate
    return bad


if __name__ == "__main__":
    names = sys.argv[1:]
    if names:
        files = [Path(a) if Path(a).exists() else MAPS / f"{Path(a).stem}.unr" for a in names]
    else:
        reg = ROOT / "work" / "built_maps.json"
        files = sorted((Path(p) for p in json.loads(reg.read_text()) if Path(p).exists()), key=lambda p: p.stat().st_size)[:5]
    problems = loop()
    with ProcessPoolExecutor(6) as ex:
        for src, r in zip(files, ex.map(one, files)):
            print(src.stem, "OK" if not r else r, flush=True)
            problems += r
    print("OK - the gate finds, repairs and refuses" if not problems else "\n".join(problems))
    sys.exit(bool(problems))
