"""Speed-keeping pads (bKillVelocity=False) used by players who run (400) or dodge (600) onto them:
python research/kicker_dodge.py <dir with .unr files> [--record]
Flies 16 directions at both speeds on the built BSP and counts ceiling bumps, wall bumps and landings on a higher floor."""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kicker_flight import r, vec  # noqa: E402


def fly(m, p, vel):
    """(landing point, seconds, height of a ceiling bump or None, seconds at the first wall bump or None)"""
    pos, vel, t, ceil, wall = p.copy(), np.array(vel, float), 0.0, None, None
    while t < 6:
        n = pos + vel * 0.01
        if m.solid(n[0], n[1], n[2] - (39 if vel[2] < 0 else -39)) and not m.solid(pos[0], pos[1], n[2]):
            if vel[2] < 0:
                break
            ceil = ceil or round(float(n[2] - p[2]))
            vel[2] = 0
        elif np.hypot(*vel[:2]) and (m.solid(n[0] + 17 * np.sign(vel[0]), n[1], n[2]) or m.solid(n[0], n[1] + 17 * np.sign(vel[1]), n[2])):
            wall = wall or round(t, 2)
            vel[:2] = 0
        else:
            pos = n
        vel[2] -= 9.5
        t += 0.01
    return pos, t, ceil, wall


def one(f):
    sc = r.load(Path(f))
    m, pkg, out = sc.model, sc.pkg, []
    for e in pkg.exports:
        if e["size"] <= 0 or pkg.class_of(e).split(".")[-1] != "Kicker":
            continue
        q, _ = r._props(pkg, e)
        p, v = vec(q.get("Location")), vec(q.get("KickVelocity"))
        if p is None or v is None or v[2] <= 0 or q.get("bKillVelocity", False):
            continue
        row = {"at": p.round().tolist(), "vz": round(float(v[2])), "h": round(float(np.hypot(*v[:2])))}
        for s in (400, 600):
            F = [fly(m, p, [v[0] + s * np.cos(a), v[1] + s * np.sin(a), v[2]]) for a in np.arange(16) * np.pi / 8]
            up = [x for x in F if x[0][2] - p[2] > 64]
            row[s] = {"ceiling": sum(x[2] is not None for x in F), "wall": sum(x[3] is not None for x in F), "up": len(up),
                      "up_clean": sum(x[3] is None and x[2] is None for x in up), "time": round(float(np.median([x[1] for x in F])), 2)}
        out.append(row)
    return Path(f).stem, out


if __name__ == "__main__":
    fs = sorted(map(str, Path(sys.argv[1]).glob("*.unr")))
    with ProcessPoolExecutor(6) as ex:
        res = {k: v for k, v in ex.map(one, fs) if v}
    for k, v in res.items():
        print(k, len(v))
        for x in v[:8]:
            print("   ", x)
    if "--record" in sys.argv:
        (Path(__file__).parent / "kicker_dodge.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
