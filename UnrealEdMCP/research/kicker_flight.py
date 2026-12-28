"""Flight and placement of the kickers on built maps: python research/kicker_flight.py <dir with .unr files> [--record]
Simulates each kick (gravity 950, 100 steps a second) on the map's own BSP from the kicker to the landing."""
import json
import struct
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import render3d as r  # noqa: E402


def vec(b, d=None):
    return np.array(struct.unpack("<3f", b[:12])) if isinstance(b, (bytes, bytearray)) and len(b) >= 12 else d


def reach(m, p, d, far=1500, step=16):
    for k in range(1, int(far / step)):
        if m.solid(*(p + d * k * step)):
            return k * step
    return far


def one(f):
    sc = r.load(Path(f))
    m, pkg, out = sc.model, sc.pkg, []
    for e in pkg.exports:
        if e["size"] <= 0 or pkg.class_of(e).split(".")[-1] != "Kicker":
            continue
        q, _ = r._props(pkg, e)
        p, v = vec(q.get("Location")), vec(q.get("KickVelocity"))
        if p is None or v is None or v[2] <= 0:
            continue
        pos, vel, t = p.copy(), v.copy(), 0.0
        while t < 6:
            n = pos + vel * 0.01
            if m.solid(n[0], n[1], n[2] - (39 if vel[2] < 0 else -39)):
                if vel[2] < 0:
                    break
                vel[2] = 0
            elif m.solid(n[0] + 17 * np.sign(vel[0]), n[1], n[2]) or m.solid(n[0], n[1] + 17 * np.sign(vel[1]), n[2]):
                vel[:2] = 0
            else:
                pos = n
            vel[2] -= 9.5
            t += 0.01
        h = float(np.hypot(*v[:2]))
        eye = p + [0, 0, 20]
        walls = [reach(m, eye, np.array([np.cos(a), np.sin(a), 0])) for a in np.arange(0, 2 * np.pi, np.pi / 8)]
        back = reach(m, eye, -np.array([v[0], v[1], 0]) / h) if h > 50 else None
        out.append({"at": p.round().tolist(), "h": round(h), "vz": round(float(v[2])), "kill": bool(q.get("bKillVelocity", False)),
                    "time": round(t, 2), "rise": round(float(pos[2] - p[2])), "dist": round(float(np.hypot(*(pos - p)[:2]))),
                    "over": round(float(v[2] ** 2 / 1900 - max(0, pos[2] - p[2]))), "wall": min(walls), "back": back})
    return Path(f).stem, out


if __name__ == "__main__":
    fs = sorted(map(str, Path(sys.argv[1]).glob("*.unr")))
    with ProcessPoolExecutor(6) as ex:
        res = {k: v for k, v in ex.map(one, fs) if v}
    for k, v in res.items():
        print(k, len(v))
        for x in v[:12]:
            print("   ", x)
    A = [x for v in res.values() for x in v]
    for key in ("h", "vz", "time", "rise", "dist", "over", "wall"):
        print(key, np.percentile([x[key] for x in A], [10, 25, 50, 75, 90]).round(2).tolist())
    if "--record" in sys.argv:
        (Path(__file__).parent / "kicker_flight.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
