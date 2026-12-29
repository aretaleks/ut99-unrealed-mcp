"""How alike the ways out of a flag room are: python research/flag_exits.py <map.unr or folder>... [--record]
Walks the built BSP on a 32uu grid from each flag (steps up to 32, any drop; no lifts, pads or portals).
levels = floor heights (48+ apart) the exits leave on.
exits = separate openings crossed 800uu of walking away: [bearing from the attack axis, width, floor against the flag's floor, further walk to mid].
twins = share of exits that have a twin (width within 25%, floor within 32, walk to mid within 15%).
mirror = share of the base's floor (2000uu round the flag) that has a counterpart left <-> right of the flag."""
import json
import sys
from collections import deque
from heapq import heappop, heappush
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kicker_flight import r, vec  # noqa: E402
from metrics import exit_levels  # noqa: E402

ST, RING = 32, 800


def floors(solid, lo, hi):
    """{(i, j): [floor z, ...]} of every spot with 80 of headroom."""
    xs, ys, zs = (np.arange(a + ST / 2 + 0.3, b, s) for a, b, s in ((lo[0], hi[0], ST), (lo[1], hi[1], ST), (lo[2], hi[2], 16)))
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    xy = np.c_[X.ravel(), Y.ravel()]
    S = np.array([solid(np.c_[xy, np.full(len(xy), z)]) for z in zs])
    out = {}
    for k in range(1, len(zs) - 5):
        for n in np.flatnonzero(S[k - 1] & ~S[k:k + 5].any(0)):
            out.setdefault((int(n) // len(ys), int(n) % len(ys)), []).append(float(zs[k]))
    return out


def walk(fl, start):
    dist, q, done = {start: 0.0}, [(0.0, start)], set()
    while q:
        _, c = heappop(q)
        if c in done:
            continue
        done.add(c)
        i, j, z = c
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            if di and dj and not ((i + di, j) in fl and (i, j + dj) in fl):
                continue
            v = dist[c] + ST * (1.4142 if di and dj else 1)
            for z2 in fl.get((i + di, j + dj), ()):
                n = (i + di, j + dj, z2)
                if v < dist.get(n, 1e9) and z2 - z <= 32 and (z - z2 <= 32 or not any(abs(o - z) <= 32 for o in fl[(i + di, j + dj)])):
                    dist[n] = v
                    heappush(q, (v, n))
    return dist


def one(f):
    sc = r.load(Path(f))
    F = {}
    for e in sc.pkg.exports:
        if e["size"] > 0 and sc.pkg.class_of(e).split(".")[-1] == "FlagBase":
            q, _ = r._props(sc.pkg, e)
            F[1 if q.get("Team") else 0] = vec(q["Location"])
    if len(F) < 2:
        return Path(f).stem, None
    C = sc.centre[(sc.flags & 0x80) == 0]
    lo, hi = np.percentile(C, 1, 0) - 256, np.percentile(C, 99, 0) + 256
    ctr = (F[0] + F[1]) / 2
    lo, hi = np.maximum(lo, ctr - [4600, 4600, 1400]), np.minimum(hi, ctr + [4600, 4600, 1400])
    fl = floors(r._solid_test(sc.model), lo, hi)
    cell = lambda p: (int((p[0] - lo[0]) // ST), int((p[1] - lo[1]) // ST))  # noqa: E731
    D, start = {}, {}
    for t in (0, 1):
        i, j = cell(F[t])
        near = [(abs(z - F[t][2] + 64) + 40 * (abs(a) + abs(b)), (i + a, j + b, z)) for a in range(-2, 3) for b in range(-2, 3) for z in fl.get((i + a, j + b), ())]
        start[t] = min(near)[1]
        D[t] = walk(fl, start[t])
    out = {}
    for t in (0, 1):
        d, e = D[t], D[1 - t]
        ax = F[1 - t][:2] - F[t][:2]
        k = int(abs(ax[1]) > abs(ax[0]))  # attack axis: x or y
        sg = 1 if ax[k] > 0 else -1
        ring = {c for c, v in d.items() if RING <= v < RING + 3 * ST}
        beyond = {c for c, v in d.items() if v >= RING}
        ex = []
        while ring:
            q, comp = [ring.pop()], []
            while q:
                c = q.pop()
                comp.append(c)
                for a in (-1, 0, 1):
                    for b in (-1, 0, 1):
                        for z in fl.get((c[0] + a, c[1] + b), ()):
                            n = (c[0] + a, c[1] + b, z)
                            if n in ring and abs(z - c[2]) <= 32:
                                ring.discard(n)
                                q.append(n)
            P = np.array(comp, float)
            if len(comp) < 9:
                continue
            m = P.mean(0)
            rel = np.array([m[0] * ST + ST / 2 + lo[0] - F[t][0], m[1] * ST + ST / 2 + lo[1] - F[t][1]])
            fwd, side = rel[k] * sg, rel[1 - k]
            width = float(np.hypot(np.ptp(P[:, 0]) + 1, np.ptp(P[:, 1]) + 1)) * ST  # rough: extent of the ring piece
            dist, q2, mid = {c: 0 for c in comp}, deque(comp), None  # on to mid without going back through the flag room
            while q2 and mid is None:
                c = q2.popleft()
                if c in e and e[c] <= d[c]:
                    mid = dist[c]
                    break
                for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    for z in fl.get((c[0] + a, c[1] + b), ()):
                        n = (c[0] + a, c[1] + b, z)
                        if n in beyond and n not in dist and z - c[2] <= 32:
                            dist[n] = dist[c] + ST
                            q2.append(n)
            ex.append([round(float(np.degrees(np.arctan2(side, fwd)))), round(width), round(float(m[2] - start[t][2])), mid])
        same = lambda a, b: min(a[1], b[1]) > .75 * max(a[1], b[1]) and abs(a[2] - b[2]) <= 32 and (a[3] is None) == (b[3] is None) and (a[3] is None or min(a[3], b[3]) > .85 * max(a[3], b[3]))  # noqa: E731
        tw = sum(any(same(a, b) for b in ex if b is not a) for a in ex)
        near = [c for c in d if np.hypot(c[0] - start[t][0], c[1] - start[t][1]) * ST < 2000]
        best = 0.0
        for off in range(-6, 7):
            s2 = 2 * start[t][1 - k] + off
            hit = sum(any(abs(z - c[2]) <= 32 for z in fl.get((s2 - c[0], c[1]) if k else (c[0], s2 - c[1]), ())) for c in near)
            best = max(best, hit / max(1, len(near)))
        out["red" if t == 0 else "blue"] = {"exits": sorted(ex), "levels": exit_levels([x[2] for x in ex]), "twins": round(tw / max(1, len(ex)), 2), "mirror": round(best, 2)}
    return Path(f).stem, out


if __name__ == "__main__":
    fs = []
    for a in sys.argv[1:]:
        if not a.startswith("--"):
            fs += sorted(map(str, Path(a).glob("*.unr"))) if Path(a).is_dir() else [a]
    with ProcessPoolExecutor(6) as ex:
        res = {k: v for k, v in ex.map(one, fs) if v}
    for k, v in sorted(res.items(), key=lambda x: x[1]["red"]["mirror"]):
        print(f"{k:26} levels {v['red']['levels']} {v['blue']['levels']} mirror {v['red']['mirror']} {v['blue']['mirror']} twins {v['red']['twins']} {v['blue']['twins']}", v["red"]["exits"])
    if "--record" in sys.argv:
        (Path(__file__).parent / "flag_exits.json").write_text(json.dumps(res), encoding="utf-8")
