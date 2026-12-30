"""From how much of the floor round a flag stand can the flag be shot at directly? (CTF-Caldera review: "on Command there are elements to
cover the flag stand so that there are no direct shots"). Result: flag_cover.json.

    python research/flag_cover.py <play install> [more .unr files]

Reads the competitive versions of the played maps straight from the play install (read-only, no UCC)."""
import json
import re
import struct
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import render3d  # noqa: E402
import stands  # noqa: E402
import texpkg  # noqa: E402
import unrbsp  # noqa: E402
from ways_up import props  # noqa: E402

HERE = Path(__file__).parent


def measure(job: tuple) -> tuple:
    name, f = job
    try:
        p = texpkg.Package(Path(f))
        flags = {}
        for e in p.exports:
            if p.class_of(e).lower() == "flagbase":
                P = props(p, e)
                loc = next((struct.unpack("<3f", v) for k, _, v in P if k == "Location"), None)
                if loc:
                    flags[next((v[0] for k, _, v in P if k == "Team"), 0)] = loc
        solid = render3d._solid_test(unrbsp.world_model(f))
        return name, {t: stands.flag_seen(lambda Q: ~solid(Q), [x, y, z - 64]) for t, (x, y, z) in sorted(flags.items())}
    except Exception as ex:  # noqa: BLE001
        return name, {"error": f"{type(ex).__name__}: {ex}"}


def main(game: Path, more: list[str]) -> None:
    played = json.loads((HERE / "fragmath_maps.json").read_text(encoding="utf-8"))
    base = lambda n: re.sub(r"[^a-z0-9]", "", n.lower())  # noqa: E731
    cache = dict(line.strip().split("=", 1) for line in (game / "Cache/cache.ini").read_text(errors="replace").splitlines() if "=" in line)
    jobs = []
    for m in played["maps"]:
        files = [(f, game / "Cache" / f"{g}.uxx") for g, f in cache.items() if f.lower().endswith(".unr") and base(f[:-4]).startswith(base(m))]
        files += [(f.name, f) for f in (game / "Maps").glob("*.unr") if base(f.stem).startswith(base(m))]
        files = [(n, f) for n, f in files if f.exists()]
        if files:
            jobs.append((m, str(max(files, key=lambda q: q[1].stat().st_mtime)[1])))
    with ProcessPoolExecutor(4) as ex:
        out = dict(ex.map(measure, jobs))
        extra = dict(ex.map(measure, [(Path(f).stem, f) for f in more]))
    (HERE / "flag_cover.json").write_text(json.dumps({"played": out}, indent=1), encoding="utf-8")
    for m, v in [*out.items(), *extra.items()]:
        print(f"{m:28} {v}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
