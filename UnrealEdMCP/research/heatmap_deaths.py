"""Where players die, compared with where there is floor: python research/heatmap_deaths.py <dir with the pool .unr files>
Uses research/heatmap_deaths.json (one pick-up match per map, so single cells are noisy; read the totals)."""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kicker_flight import r, vec  # noqa: E402

DATA = json.loads((Path(__file__).parent / "heatmap_deaths.json").read_text(encoding="utf-8"))["maps"]


def one(a):
    name, f = a
    H = np.zeros((36, 48))
    for k, s in DATA[name]["rows"].items():
        H[int(k), :len(s)] = [int(c, 36) for c in s]
    sc = r.load(Path(f))
    fl = {}
    for e in sc.pkg.exports:
        if e["size"] > 0 and sc.pkg.class_of(e).split(".")[-1] == "FlagBase":
            q, _ = r._props(sc.pkg, e)
            fl[int(q.get("Team", 0) or 0)] = vec(q["Location"])
    R, B = fl[0], fl[1]
    d, L = (B - R)[:2], float(np.hypot(*(B - R)[:2]))
    F, m = np.zeros((36, 48)), sc.model
    for i, n in enumerate(m.nodes):  # floor area per cell, sampled every 32uu
        if n[2] < 0.7 or m.surf_flags[n[5]] & 1:
            continue
        V = np.array(m.outline(i), float)
        if len(V) < 3:
            continue
        g = np.stack(np.meshgrid(np.arange(V[:, 0].min() // 32 * 32 + 16, V[:, 0].max(), 32), np.arange(V[:, 1].min() // 32 * 32 + 16, V[:, 1].max(), 32)), -1).reshape(-1, 2)
        if not len(g):
            continue
        E = np.roll(V, -1, 0) - V
        s = E[None, :, 0] * (g[:, None, 1] - V[None, :, 1]) - E[None, :, 1] * (g[:, None, 0] - V[None, :, 0])
        g = g[(s >= -1).all(1) | (s <= 1).all(1)]
        z = (n[3] - g @ np.array(n[:2])) / n[2]
        g = g[[not m.solid(x, y, h + 40) for (x, y), h in zip(g, z)]] - R[:2]
        u, w = (g @ d) / L / L, (g[:, 0] * d[1] - g[:, 1] * d[0]) / L / L
        for a_, b_ in zip(((u + 0.4) / 0.05).astype(int), ((w + 1.2) / 0.05).astype(int)):
            if 0 <= a_ < 36 and 0 <= b_ < 48:
                F[a_, b_] += 1024
    flip = F[:, ::-1]
    F = max((F, flip), key=lambda q: H[q > 0].sum())
    ax = H.sum(1) / H.sum()
    u = np.arange(36) * 0.05 - 0.375
    big = F > 0.35 * (0.05 * L) ** 2
    dens = H[big] / F[big]
    order = np.argsort(-dens)
    area = np.cumsum(F[big][order]) / F[big].sum()
    return name, {"flag_distance": round(L), "on_floor": round(float(H[F > 0].sum() / H.sum()), 2),
                  "flag_rooms": round(float(ax[(u < 0.15) | (u > 0.85)].sum()), 2), "middle_third": round(float(ax[(u > 1 / 3) & (u < 2 / 3)].sum()), 2),
                  "floor_without_deaths": round(float(F[big & (H == 0)].sum() / F[big].sum()), 2),
                  "half_of_deaths_on": round(float(area[np.searchsorted(np.cumsum(H[big][order]) / H[big].sum(), 0.5)]), 2)}


if __name__ == "__main__":
    pool = {p.stem: p for p in Path(sys.argv[1]).glob("*.unr")}
    jobs = [(n, str(next(p for s, p in pool.items() if s.startswith("-".join(n.split("-")[:2]))))) for n in DATA]
    with ProcessPoolExecutor(6) as ex:
        for n, v in ex.map(one, jobs):
            print(f"{n:22}", v)
