"""What the sky rooms of the played maps hold: python research/skies.py <folder with <Map>/MyLevel.t3d exports> -> research/skies.json"""
import json
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402


def one(path: str) -> tuple[str, dict]:
    from t3dimport import import_t3d_text
    t = Path(path).read_text(errors="replace")
    rooms, B = [], []
    d = import_t3d_text(t, "x")
    for e in d.elements:
        if e.kind == "brush":
            loc, q = d.brush_polys(e)
            V = np.array([v for a in q for v in a.verts], float) + np.array(loc, float)
            B.append((e.params.get("csg"), V.min(0), V.max(0), q))
    for b in re.findall(r"Begin Actor Class=SkyZoneInfo Name=\S+(.*?)End Actor", t, re.S):
        m = re.search(r"^\s*Location=\(([^)]*)\)", b, re.M)
        k = dict(re.findall(r"([XYZ])=([-\d.]+)", m[1])) if m else {}
        s = np.array([float(k.get(c, 0)) for c in "XYZ"])
        room = min((x for x in B if x[0] == "subtract" and (x[1] <= s).all() and (s <= x[2]).all()), key=lambda x: np.prod(x[2] - x[1]), default=None)
        if room:
            inside = [x for x in B if x is not room and (x[1] >= room[1] - 8).all() and (x[2] <= room[2] + 8).all()]
            rooms.append({"size": (room[2] - room[1]).round().tolist(), "camera_above_floor": round(float(s[2] - room[1][2])),
                          "room_textures": sorted({p.texture for p in room[3] if p.texture}), "pieces": len(inside),
                          "piece_textures": dict(Counter(tx for x in inside for tx in {p.texture for p in x[3] if p.texture}).most_common(12))})
    return Path(path).parent.name, {"sky_rooms": rooms}


if __name__ == "__main__":
    with ProcessPoolExecutor(5) as ex:
        res = dict(ex.map(one, map(str, sorted(Path(sys.argv[1]).glob("*/MyLevel.t3d")))))
    (Path(__file__).parent / "skies.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print({k: len(v["sky_rooms"]) for k, v in res.items()})
