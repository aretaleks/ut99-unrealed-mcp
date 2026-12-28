"""Tight spots of built maps: python research/passages.py <dir with .unr files> [--record]
slots = floor gaps narrower than `width` that players can run through between two wider areas (behind a pillar, beside a stair).
wedges = solid corners sharper than 60 degrees, at least 96 high with sides of 48+."""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tight  # noqa: E402
import unrbsp  # noqa: E402


def one(f):
    m = unrbsp.world_model(f)
    return Path(f).stem, {"slots": {w: tight.slots_of_model(m, w) for w in (128, 192, 256)}, "wedges": tight.wedges(m)}


if __name__ == "__main__":
    fs = sorted(map(str, Path(sys.argv[1]).glob("*.unr")))
    with ProcessPoolExecutor(6) as ex:
        res = dict(ex.map(one, fs))
    for k, v in res.items():
        print(f"{k:28}", "slots", {w: len(s) for w, s in v["slots"].items()}, "wedges", {a: sum(x["angle"] <= a for x in v["wedges"]) for a in (30, 46, 60)})
    if "--record" in sys.argv:
        out = {k: {"slots": {w: len(s) for w, s in v["slots"].items()}, "wedges": len(v["wedges"])} for k, v in res.items()}
        (Path(__file__).parent / "passages.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
