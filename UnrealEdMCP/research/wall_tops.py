"""How walls meet the ceiling: wall_tops.py <folder or .unr ...> -> wall_tops.json (folder run)
From places players stand, 24 directions, at the wall in view: the ceiling height 8 to 256 straight out of the wall is compared with the room's.
  joined   share of the wall with something between wall and ceiling (32+ lower beside the wall, still 160+ above the floor)
  sloped / square   share where that is slanted (braces, attics, haunches) or stepped (jetties, beams, corbels)
  depth / drop      how far it reaches into the room and how far down the wall (median, 90th percentile)
  deep     share of the wall with a piece reaching 96+ into the room (the look check)
  pieces   width along the wall of the pieces (median): under ~160 single braces and frames, more is continuous"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import render3d as r3  # noqa: E402
from tops import tops  # noqa: E402

def one(p):
    sc = r3.load(p)
    return Path(p).stem, tops(r3._solid_test(sc.model), r3._spots(sc, 40, 0))


if __name__ == "__main__":
    F = [str(q) for a in sys.argv[1:] for q in (sorted(Path(a).glob("*.unr")) if Path(a).is_dir() else [a])]
    R = {}
    with ProcessPoolExecutor(7) as ex:
        for n, r in ex.map(one, F):
            R[n] = r
            print(f"{n:16} {r}", flush=True)
    if Path(sys.argv[1]).is_dir():
        Path(__file__).with_name("wall_tops.json").write_text(json.dumps(R, indent=1), encoding="utf-8")
