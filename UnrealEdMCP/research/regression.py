"""
Regression test of the checks against the reviewed generated maps in UnrealEdMCP/examples/.

Each example is a map a player reviewed; examples/expected.json records what the checks must say about it (the
review's findings, and things that must NOT be flagged, e.g. Sludgeline's mid). Run it after changing metrics.py,
rules.py, server.py lint or the generator, before opening a pull request:

    python research/regression.py            # compare with examples/expected.json
    python research/regression.py --record   # rewrite expected.json from the current results (only on purpose)
    python research/regression.py Aerie Cenote   # only these maps (names or parts of them), with --record too

Exit code 1 if any recorded expectation changed.
"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import autofix  # noqa: E402
import detail  # noqa: E402
import metrics  # noqa: E402
import render3d  # noqa: E402
import rules  # noqa: E402
import ucc  # noqa: E402
from mapgen import MapDoc  # noqa: E402

EX = Path(__file__).resolve().parents[1] / "examples"
EXPECTED = EX / "expected.json"
# checks tied to the reviews (status per map is recorded; other checks are informational here)
CHECKS = ["no spawns in the flag room", "no spawns with line of sight to own flag", "spawns don't face a wall",
          "spawns look along an attacking path", "no line of sight to enemy spawns", "no spawn clusters",
          "no plain placeholder blocks", "no big empty rooms", "flags stand on the floor", "no knife edges between carves",
          "raised walkways climbable from both ends", "flag rooms have more than one level", "no long view from the flag stand", "portal exits look along a way out", "flag-room exits leave on different heights", "flag-room exits differ in width", "prefer shorter sightlines", "no shooting from base to base",
          "rooms, not one big hall", "no hiding pockets near the flags",
          "ramps: gentle on main routes, landings before walls", "ramps are slabs, flush with floor and platforms", "flag stand isn't wide open", "enough light", "flag room has many entrances", "open volume is shaped", "floors above each other", "heights differ over the map"]


LINT = {"coplanar faces (missing polygons)": "Coplanar faces", "knife edges": "Knife edge", "flag height": "uu above the floor",
        "fake ramp over semisolid steps": "Fake-stairs ramp", "sky steps": "Sky step at", "cube skybox": "Sky room #",
        "props in doorways": "Prop in the way",
        "slow kicker": "Slow kicker", "kicker misses": "misses its target", "pad fails runners or dodgers": "fails: ", "cover at a kicker": "crowds kicker",
        "carved-away solid": "is carved away",
        "doubled lift": "Doubled lift", "doubled kicker": "Doubled kicker", "invisible lift": "Invisible lift", "cramped opening": "Cramped: opening",
        "closed route": "Closed route", "portals side by side": "Portals side by side", "portal far or flat": "Portal #", "portal in the open": "Portal in the open", "rectangular rooms": "Rectangular rooms", "pointless small rooms": "Pointless small rooms",
        "passage blocked": "Passage blocked", "covered opening": "Covered opening", "jagged edges": "Jagged platform edges", "bare walls": "Bare walls", "hazard pits": "Hazard pit #",
        "ramp step": "Step at a ramp", "floating wedge": "Floating wedge", "massive ramp": "Massive ramp", "block landing": "Block landing"}


def one(f: Path) -> tuple[str, dict]:
    doc = MapDoc.from_json(f.read_text(encoding="utf-8"))
    kept, plain = {}, doc.brush_polys  # nothing changes the map here: work out each brush once (half of the time went there)
    doc.brush_polys = lambda e: kept[id(e)] if id(e) in kept else kept.setdefault(id(e), plain(e))
    order, plain_order = [], doc.ordered_brushes
    doc.ordered_brushes = lambda: list(order or order.extend(plain_order()) or order)
    st = {c["check"]: c["status"] for c in rules.evaluate(metrics.compute(doc))}
    res = {c: st[c] for c in CHECKS if c in st}
    # build-time lint (missing polygons, knife edges, sunk flags): found or not
    import server  # imported late: it starts nothing, but pulls in the MCP package
    lint = server._lint(doc)
    for key, pat in LINT.items():
        res[f"lint: {key}"] = "FOUND" if any(pat in x for x in lint) else "none"
    res["lint: portal on a visible face"] = "FOUND" if any(autofix.portal_on_face(doc, e) for e in doc.elements if doc.is_portal(e)) else "none"
    # looks that can be told from the model: same walls everywhere, same cover everywhere, red pictures in the blue base
    looks = detail.room_looks(doc, lambda t: render3d.named(ucc.GAME_DIR, t))
    res.update({c["check"]: c["status"] for c in rules.room_checks(looks)})
    res["look: enemy colours"] = "FOUND" if detail.enemy_textures(doc, lambda t: render3d.named_colour(ucc.GAME_DIR, t)) else "none"
    return f.stem, res


def run(only: list[str]) -> dict:
    out = {}
    with ProcessPoolExecutor(max(2, min(10, (os.cpu_count() or 8) - 6))) as ex:  # maps are independent; the spare cores keep the machine usable
        for name, res in ex.map(one, sorted((f for f in EX.glob("CTF-*.json") if not only or any(n.lower() in f.stem.lower() for n in only)), key=lambda f: -f.stat().st_size)):
            out[name] = res
            print(name, {c: s for c, s in res.items() if s != "PASS"}, flush=True)
    return out


if __name__ == "__main__":
    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    res = run(only)
    if "--record" in sys.argv:
        if only:
            res = json.loads(EXPECTED.read_text(encoding="utf-8")) | res
        EXPECTED.write_text(json.dumps(res, indent=1), encoding="utf-8")
        print(f"recorded {EXPECTED}")
        sys.exit(0)
    exp = json.loads(EXPECTED.read_text(encoding="utf-8"))
    exp = {m: v for m, v in exp.items() if not only or m in res}
    diffs = [(m, c, exp[m].get(c), res.get(m, {}).get(c)) for m in exp for c in exp[m]
             if res.get(m, {}).get(c) != exp[m].get(c)]
    for m, c, a, b in diffs:
        print(f"CHANGED {m}: '{c}' expected {a}, now {b}")
    print("OK - all recorded expectations hold" if not diffs else f"{len(diffs)} expectation(s) changed")
    sys.exit(1 if diffs else 0)
