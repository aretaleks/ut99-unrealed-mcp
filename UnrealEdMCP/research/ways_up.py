"""Which played maps have lifts, bouncers and portals (calibration for how often a generated map should get them; result: ways_up.json).

    python research/ways_up.py <play install>

Reads the competitive versions straight from the play install's Cache (read-only, no UCC). Lift = a Mover with a key 48+ higher or
lower that moves mostly up and down. Bouncer = Kicker, UTJumpPad, swJumpPad. Portal = Teleporter with a URL."""
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import texpkg  # noqa: E402

HERE = Path(__file__).parent


def props(p: texpkg.Package, e: dict) -> list[tuple]:
    """(name, array index, raw bytes) of an actor's tagged properties."""
    p.pos, end, out = e["offset"], e["offset"] + e["size"], []
    if e["flags"] & 0x02000000:  # state frame
        node = p._ci()
        p._ci()
        p.pos += 12
        if node:
            p._ci()
    while p.pos < end:
        name = p.names[p._ci()]
        if name == "None":
            break
        info = p.data[p.pos]
        p.pos += 1
        kind, st, arr = info & 15, info >> 4 & 7, info & 128
        if kind == 10:
            p._ci()
        size = {0: 1, 1: 2, 2: 4, 3: 12, 4: 16}.get(st)
        if size is None:
            n = {5: 1, 6: 2, 7: 4}[st]
            size = int.from_bytes(p.data[p.pos:p.pos + n], "little")
            p.pos += n
        i = 0
        if arr and kind != 3:
            i = p.data[p.pos]
            p.pos += 1
        out.append((name, i, p.data[p.pos:p.pos + size]))
        p.pos += size
    return out


def main(game: Path) -> None:
    played = json.loads((HERE / "fragmath_maps.json").read_text(encoding="utf-8"))
    base = lambda n: re.sub(r"[^a-z0-9]", "", n.lower())  # noqa: E731
    out = {}
    cache = dict(line.strip().split("=", 1) for line in (game / "Cache/cache.ini").read_text(errors="replace").splitlines() if "=" in line)
    for m in played["maps"]:
        files = [(f, game / "Cache" / f"{g}.uxx") for g, f in cache.items() if f.lower().endswith(".unr") and base(f[:-4]).startswith(base(m))]
        files += [(f.name, f) for f in (game / "Maps").glob("*.unr") if base(f.stem).startswith(base(m))]
        files = [(n, f) for n, f in files if f.exists()]
        if not files:
            continue
        name, f = max(files, key=lambda q: q[1].stat().st_mtime)
        p = texpkg.Package(f)
        n = {"lifts": 0, "bouncers": 0, "portals": 0}
        for e in p.exports:
            c = p.class_of(e).lower()
            if c in ("kicker", "utjumppad", "swjumppad"):
                n["bouncers"] += 1
            elif c in ("teleporter", "visibleteleporter"):
                n["portals"] += any(k == "URL" and len(v) > 2 for k, _, v in props(p, e))
            elif c.endswith("mover") or c == "mover":
                keys = [struct.unpack("<3f", v) for k, _, v in props(p, e) if k == "KeyPos" and len(v) == 12]
                n["lifts"] += any(abs(z) >= 48 and abs(z) > 2 * (abs(x) + abs(y)) for x, y, z in keys)
        out[m] = {"file": name, **n}
    share = {k: f"{sum(v[k] > 0 for v in out.values())} of {len(out)}" for k in ("lifts", "bouncers", "portals")}
    share["neither lift nor bouncer"] = f"{sum(not v['lifts'] and not v['bouncers'] for v in out.values())} of {len(out)}"
    (HERE / "ways_up.json").write_text(json.dumps({"maps with at least one": share, "maps": out}, indent=1), encoding="utf-8")
    print(json.dumps(share, indent=1))
    for m, v in out.items():
        print(f"{m:28} {v}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
