"""What makes a flag room distinct: python research/flag_rooms.py <map.unr or folder>... [--record]
Looks from the flag at every floor spot within 1100uu it can see (built BSP, 32uu grid, all storeys).
other_level = share of that floor 32+ above or below the flag's own floor; steps = heights (32uu classes) holding 4%+ of it;
fill = seen floor plan / its bounding box (a plain box is near 1); ceilings = heights (64uu classes) holding 8%+ of the ceiling."""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kicker_flight import r, vec  # noqa: E402
from metrics import flag_room_levels  # noqa: E402


def one(f):
    sc = r.load(Path(f))
    out = {}
    for e in sc.pkg.exports:
        if e["size"] > 0 and sc.pkg.class_of(e).split(".")[-1] == "FlagBase":
            q, _ = r._props(sc.pkg, e)
            v = flag_room_levels(r._solid_test(sc.model), vec(q["Location"]))
            out["blue" if q.get("Team") else "red"] = v
    return Path(f).stem, out


if __name__ == "__main__":
    fs = []
    for a in sys.argv[1:]:
        if not a.startswith("--"):
            fs += sorted(map(str, Path(a).glob("*.unr"))) if Path(a).is_dir() else [a]
    with ProcessPoolExecutor(6) as ex:
        res = {k: v for k, v in ex.map(one, fs) if v}
    for k, v in sorted(res.items(), key=lambda x: -(x[1].get("red") or {"other_level": 0})["other_level"]):
        print(f"{k:26}", v.get("red"), "| blue", (v.get("blue") or {}).get("other_level"))
    if "--record" in sys.argv:
        (Path(__file__).parent / "flag_rooms.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
