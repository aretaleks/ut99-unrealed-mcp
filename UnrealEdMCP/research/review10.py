"""Numbers behind the review of the ten maps Blockhouse to Skyline, on built maps: review10.py <folder or .unr ...> -> review10.json
pits: size, drop to the fluid, lights over it; open: share of the front of each flag stand that is free for 900+ (stands.flag_open);
colour: render3d.tones; jags: short steps in the edges of raised floors (floors.py; don't separate maps by number: Iztac has 150)."""
import json
import struct
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import floors  # noqa: E402
import render3d as r3  # noqa: E402
import stands  # noqa: E402
import ucc  # noqa: E402

LIQ = ("lava", "slime", "goop", "gren", "acid", "water", "ooze")


def one(p):
    try:
        return Path(p).stem, measure(p)
    except Exception as ex:
        import traceback
        return Path(p).stem, repr(ex) + traceback.format_exc()[-600:]


def measure(p) -> dict:
    sc = r3.load(p)
    m, solid = sc.model, r3._solid_test(sc.model)
    out = {}
    # flag stands
    fl = []
    for e in sc.pkg.exports:
        if e["size"] > 0 and sc.pkg.class_of(e) == "FlagBase":
            q, _ = r3._props(sc.pkg, e)
            fl.append(np.array(struct.unpack("<3f", q["Location"][:12])))
    out["open"] = list(stands.flag_open(solid, dict(enumerate(fl[:2]))).values()) if len(fl) >= 2 else None
    # pits
    G = {}
    names = {}
    for i in range(len(m.nodes)):
        if m.node_polys[i][1] < 3 or abs(m.nodes[i][2]) < .99:
            continue
        s = m.nodes[i][5]
        t = m.surfs[s][0]
        if t not in names:
            names[t] = sc.pkg.path_of(t).lower() if t else ""
        if any(k in names[t] for k in LIQ) and not m.surf_flags[s] & 0x80:
            G.setdefault((round(m.nodes[i][3] * m.nodes[i][2]), names[t]), []).append(np.array(m.poly(i)))
    pits = []
    for (z, n), L in G.items():
        while L:
            P = [L.pop()]
            k = 0
            while k < len(P):
                near = [q for q in L if (q.min(0) <= P[k].max(0) + 2).all() and (q.max(0) >= P[k].min(0) - 2).all()]
                P += near
                L[:] = [q for q in L if not any(q is r for r in near)]
                k += 1
            V = np.vstack(P)
            lo, hi = V.min(0), V.max(0)
            sz = sorted((hi - lo)[:2])
            if sz[0] < 48:
                continue
            c = (lo + hi) / 2
            rim = [m.floor_z(x, y, z + 400, z - 8, 8) for x, y in ((lo[0] - 24, c[1]), (hi[0] + 24, c[1]), (c[0], lo[1] - 24), (c[0], hi[1] + 24))]
            rim = [r - z for r in rim if r is not None]
            li = sc.lights
            near = li[np.linalg.norm(li[:, :3] - [c[0], c[1], z + 40], axis=1) < li[:, 3] + max(sz) / 2] if len(li) else []
            pits.append(dict(tex=n, at=[int(v) for v in c[:2]] + [int(z)], size=[int(v) for v in sz], drop=int(min(rim)) if rim else None, lights=len(near)))
    out["pits"] = pits
    out["colour"] = r3.tones(sc, ucc.GAME_DIR)
    # jags
    lv = {}
    for i, n in enumerate(m.nodes):
        if m.node_polys[i][1] >= 3 and n[2] > .999 and not n[4] & 1 and not m.surf_flags[n[5]] & 0x4000009:
            lv.setdefault(round(n[3]), []).append(np.array(m.poly(i)))
    J = []
    for z, P in lv.items():
        if len(P) < 2500:
            J += floors.jags(P, z, lambda q: ~solid(q))
    near = [j for j in J if fl and min(np.linalg.norm(np.array(j["at"]) - f) for f in fl) < 5000]
    out["jags"] = near
    return out


if __name__ == "__main__":
    F = [str(q) for a in sys.argv[1:] for q in (sorted(Path(a).glob("*.unr")) if Path(a).is_dir() else [a])]
    with ProcessPoolExecutor(5) as ex:
        R = dict(ex.map(one, F))
    if Path(sys.argv[1]).is_dir():
        Path(__file__).with_name("review10.json").write_text(json.dumps(R), encoding="utf-8")
    for n, r in R.items():
        if isinstance(r, str):
            print(n, r)
            continue
        print(f"{n:14} open {r['open']} colour {r['colour']} jags {len(r['jags'])}")
        for q in r["pits"][:5]:
            print("      ", q)
