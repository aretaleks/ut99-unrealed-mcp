"""Skeleton of every pool map and of generated projects: skeletons.py <folder with <map>/MyLevel.t3d> [project json ...] -> skeletons.json"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import skeleton  # noqa: E402
from mapgen import MapDoc  # noqa: E402
from t3dimport import import_t3d_text  # noqa: E402


def one(p):
    p = Path(p)
    if p.is_dir():
        n = p.name
        d = import_t3d_text((p / "MyLevel.t3d").read_text(encoding="utf-8-sig", errors="replace").replace(f"'{n}.", "'MyLevel."), n)
    else:
        n, d = p.stem, MapDoc.from_json(p.read_text(encoding="utf-8"))
    try:
        return n, skeleton.measure(d)
    except Exception as ex:
        return n, repr(ex)


if __name__ == "__main__":
    L = [p for p in sorted(Path(sys.argv[1]).iterdir()) if (p / "MyLevel.t3d").exists()] + [Path(a) for a in sys.argv[2:]]
    with ProcessPoolExecutor(5) as ex:
        R = dict(ex.map(one, map(str, L)))
    (HERE / "skeletons.json").write_text(json.dumps(R, indent=1), encoding="utf-8")
    for n, s in R.items():
        print(n, json.dumps(s))
