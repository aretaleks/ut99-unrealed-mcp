"""Portals and fluids of built maps: python research/portals_fluids.py <map.unr or folder>... [--record]
portals = every teleporter with a destination: distance across, height change, one-way or not, distance to the nearest entry that
leads somewhere else (several teleporters filling one doorway count as one entry). sounds = looping fluid sounds: name, count, radius, volume."""
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kicker_flight import r, vec  # noqa: E402

FLUID = re.compile(r"lava|slime|water|bubb|fall|drip|boil|stream|swmp|fount|sewer", re.I)


def _index(pkg, b: bytes) -> int:
    data, pkg.data, pkg.pos = pkg.data, b + bytes(8), 0
    i = pkg._ci()
    pkg.data = data
    return i


def one(f):
    pk = r.load(Path(f)).pkg
    tele, snd = [], {}
    for e in pk.exports:
        cls = pk.class_of(e).split(".")[-1]
        if e["size"] <= 0 or cls not in ("Teleporter", "VisibleTeleporter", "AmbientSound", "Light") and not cls.endswith("Zone"):
            continue
        q, _ = r._props(pk, e)
        if "Teleporter" in cls:
            tele.append((vec(q["Location"]), pk.names[_index(pk, q["Tag"])].lower(), (q.get("URL") or b" \0")[1:-1].decode("latin1").lower()))
        elif isinstance(q.get("AmbientSound"), int) and "Location" in q and FLUID.search(pk.path_of(q["AmbientSound"])):
            k = snd.setdefault(pk.path_of(q["AmbientSound"]), {"count": 0, "radius": q.get("SoundRadius", 64), "volume": q.get("SoundVolume", 190 if cls == "AmbientSound" else 128)})
            k["count"] += 1
    entries: list = []
    for p, _t, u in tele:
        to = next((x for x in tele if u and x[1] == u), None)
        if to is not None and all(np.linalg.norm(p - x["p"]) > 96 for x in entries):
            entries.append({"p": p, "to": to[0], "one_way": not to[2]})
    out = [{"at": [round(float(v)) for v in x["p"]], "across": round(float(np.hypot(*(x["to"] - x["p"])[:2]))), "up": round(float(x["to"][2] - x["p"][2])),
            "one_way": x["one_way"], "next_entry": round(min((float(np.linalg.norm(x["p"] - y["p"])) for y in entries if y is not x), default=0))} for x in entries]
    return Path(f).stem, {"portals": out, "sounds": snd}


if __name__ == "__main__":
    fs = []
    for a in sys.argv[1:]:
        if not a.startswith("--"):
            fs += sorted(map(str, Path(a).glob("*.unr"))) if Path(a).is_dir() else [a]
    with ProcessPoolExecutor(6) as ex:
        res = dict(ex.map(one, fs))
    for k, v in res.items():
        print(f"{k:26}", v["portals"] or "no portals", "|", v["sounds"])
    if "--record" in sys.argv:
        (Path(__file__).parent / "portals_fluids.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
