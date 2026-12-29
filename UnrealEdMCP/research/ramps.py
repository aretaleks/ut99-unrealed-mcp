"""How ramps are built on real maps, measured on the built BSP: ramps.py <folder with .unr | .unr ...> -> ramps.json
Per ramp (a sloped walkable plane, 12-40 deg, rise 48+, width 96+):
  lip    height of the edge at its foot (0 = flush with the floor in front)
  under  what is below its upper half: 'plank' (open air under it) or 'solid', and how thick a plank is
  front  open floor straight ahead of the foot
  side   open floor beside the foot (the wider side), side2 = the narrower one"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import render3d  # noqa: E402
import unrbsp  # noqa: E402


def ramps(path) -> list[dict]:
    m = unrbsp.world_model(path)
    solid = render3d._solid_test(m)
    G: dict = {}
    for i, n in enumerate(m.nodes):
        if m.node_polys[i][1] < 3 or not .76 < n[2] < .98 or n[4] & unrbsp.NF_NOTCSG:
            continue
        G.setdefault(tuple(round(v, 2) for v in n[:3]) + (round(n[3] / 4),), []).append(np.array(m.poly(i)))
    out = []
    for key, L in G.items():
        while L:  # split pieces of one plane that don't touch
            P = [L.pop()]
            k = 0
            while k < len(P):
                a = P[k]
                near = [q for q in L if (q.min(0) <= a.max(0) + 2).all() and (q.max(0) >= a.min(0) - 2).all()]
                P += near
                L[:] = [q for q in L if not any(q is r for r in near)]
                k += 1
            V = np.vstack(P)
            nx, ny, nz = key[:3]
            h = np.hypot(nx, ny)
            up = np.array([-nx, -ny]) / h  # uphill
            lat = np.array([-up[1], up[0]])
            s, t = V[:, :2] @ up, V[:, :2] @ lat
            rise, width = np.ptp(V[:, 2]), np.ptp(t)
            if rise < 48 or width < 96 or np.ptp(s) < 64:
                continue
            z0, s0, tm, slope = V[:, 2].min(), s.min(), (t.min() + t.max()) / 2, h / nz
            at = lambda ds, dt=0.: up * (s0 + ds) + lat * (tm + dt)  # noqa: E731
            free = lambda q, z: ~solid(np.c_[q, np.full(len(q), z)])  # noqa: E731
            # walkable: air above the middle, not a ceiling or a roof trim
            q = np.array([at(d) for d in np.ptp(s) * np.array([.2, .5, .8])])
            if solid(np.c_[q, z0 + slope * np.ptp(s) * np.array([.2, .5, .8]) + 60]).any():
                continue
            # floor in front of the foot
            f = at(-12)
            zs = z0 + np.arange(40, -72, -1.)
            col = solid(np.c_[np.tile(f, (len(zs), 1)), zs])
            if col[0] or not col.any():
                continue
            lip = float(z0 - zs[np.argmax(col)])
            run = 0
            for d in range(16, 1025, 16):
                if not free(np.array([at(-d)]), z0 + 40)[0] or free(np.array([at(-d)]), z0 - 40)[0]:
                    break
                run = d
            sides = []
            for g in (1, -1):
                r = 0
                for d in range(16, 513, 16):
                    if not free(np.array([at(-32, g * (width / 2 + d))]), z0 + 40)[0]:
                        break
                    r = d
                sides.append(r)
            # under the upper part
            d = np.ptp(s) * .75
            zc = z0 + slope * d - np.arange(2, 400, 2.)
            c = solid(np.c_[np.tile(at(d), (len(zc), 1)), zc])
            j = np.argmax(~c) if (~c).any() else None
            thick = None if j is None or zc[j] < z0 + 8 else 2 * int(j) + 2
            out.append(dict(at=[int(v) for v in at(0)] + [int(z0)], deg=round(float(np.degrees(np.arctan(slope)))), rise=int(rise), width=int(width), lip=round(lip, 1),
                            thick=thick, front=run, side=max(sides), side2=min(sides)))
    return out


def one(p):
    try:
        return Path(p).stem, ramps(p)
    except Exception as ex:
        return Path(p).stem, repr(ex)


if __name__ == "__main__":
    F = [str(q) for a in sys.argv[1:] for q in (sorted(Path(a).glob("*.unr")) if Path(a).is_dir() else [a])]
    with ProcessPoolExecutor(6) as ex:
        R = dict(ex.map(one, F))
    if Path(sys.argv[1]).is_dir():
        (Path(__file__).with_name("ramps.json")).write_text(json.dumps(R, indent=None).replace("], \"", "],\n\""), encoding="utf-8")
    for n, L in R.items():
        if isinstance(L, str):
            print(n, L)
            continue
        L = [r for r in L if -30 < r["lip"] < 30]
        pl = [r["thick"] for r in L if r["thick"]]
        pc = lambda k, q: int(np.percentile([r[k] for r in L], q)) if L else None  # noqa: E731
        print(f"{n:14} n {len(L):3} lip>2: {sum(r['lip'] > 2 for r in L):3}  planks {len(pl):3} thick {sorted(pl)[len(pl) // 2] if pl else '-':>3}  front 10/50% {pc('front', 10)}/{pc('front', 50)} <192: {sum(r['front'] < 192 for r in L)}  widest side 10/50% {pc('side', 10)}/{pc('side', 50)}  deg {pc('deg', 50)} w {pc('width', 50)}")
