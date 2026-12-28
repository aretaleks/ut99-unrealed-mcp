"""
How rich do maps look? render3d.look + wall_shapes + team_colours for built maps, the calibration behind rules.look_checks.

    python research/look_pool.py <folder with pool maps as .unr> [more folders or .unr files ...]

Writes research/look_pool.json: {"pool": {map: numbers}, "generated": {...}}. Maps in this install's Maps/ that have a project
in projects/ count as generated. Copy pool maps out of the play install first (see CLAUDE.md), never read them in place.
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import render3d  # noqa: E402

GAME = ROOT.parent


def one(f: str) -> tuple[str, dict]:
    m = render3d.look(f, game_dir=GAME)
    m["walls"] = render3d.wall_shapes(f)
    m["team_colours"] = render3d.team_colours(f, GAME)
    return f, m


if __name__ == "__main__":
    pool = [f for a in sys.argv[1:] for f in (sorted(Path(a).glob("*.unr")) if Path(a).is_dir() else [Path(a)])]
    gen = [GAME / "Maps" / f"{p.stem}.unr" for p in sorted((ROOT / "projects").glob("CTF-*.json"))]
    gen = [f for f in gen if f.exists() and not f.stem.endswith(".patch")]
    out = {"pool": {}, "generated": {}}
    with ProcessPoolExecutor(5) as ex:
        for f, m in ex.map(one, [str(f) for f in pool + gen]):
            out["pool" if Path(f) in pool else "generated"][Path(f).stem] = m
            print(Path(f).stem, m)
    (ROOT / "research" / "look_pool.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
