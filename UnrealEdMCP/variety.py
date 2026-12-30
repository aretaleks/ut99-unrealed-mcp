"""What a set of map projects has in common (ten-map test: every map used the same recipe)."""
from __future__ import annotations

from collections import Counter

import skeleton
import stands
from mapgen import MapDoc


def fingerprint(d: MapDoc) -> dict:
    B = [e.params for e in d.elements if e.kind == "brush"]
    group = lambda p: str(p.get("group") or "")  # noqa: E731
    floors = Counter()
    for p in B:
        if p.get("csg") == "subtract" and group(p) in ("", "Rooms") and p.get("shape") in ("box", "prism", "cylinder"):
            h = p["size"][2] if p["shape"] == "box" else p["height"]
            floors[round(p["location"][2] - h / 2)] += 1
    tun = [p for p in B if group(p) == "StairsTunnel"]
    ramps = [p for p in B if (p.get("shape") == "wedge" or group(p) == "Ramps") and not int(p.get("poly_flags") or 0) & 1]
    tex = Counter(t for p in B if p.get("csg") == "subtract" for t in {p.get("texture"), *(p.get("face_textures") or {}).values()} if t)
    design = {p["design"] for p in B if p.get("design") and group(p) != "Mass"} or ({"stepped stage"} if any(group(p) == "FlagStage" for p in B) else {"none"})
    plans = Counter(str(p["room"]).rstrip("0123456789") for p in B if p.get("room"))
    props = Counter(group(p) for p in B if group(p).startswith(("Prop_", "Wall_")) or group(p) in ("Stacks", "DetailBrickHole", "DetailBrickLoose"))
    ways = {"stairs": len(tun), "ramps": len(ramps), "lifts": sum(e.kind == "mover" for e in d.elements), "kickers": sum(e.kind == "kicker" for e in d.elements),
            "portals": sum(e.kind == "teleporter" and bool(e.params.get("url")) for e in d.elements),
            "planks": sum(group(p) == "Planks" for p in B), "force fields": sum(group(p) == "ForceField" for p in B)}
    kick = [e.params for e in d.elements if e.kind == "kicker"]
    return {"flag stand": sorted(design), "bouncers": sorted({f"{k.get('pad') or 'old pad'} {'up' if k.get('keep_speed') else 'to a target'}" for k in kick}), "lifts": sorted({f"{e.params.get('design') or 'plate'} {min(e.params['size'][:2]):.0f}x{max(e.params['size'][:2]):.0f}" for e in d.elements if e.kind == "mover"}),
            "big shapes": sorted({p["design"] for p in B if group(p) == "Mass" and p.get("design")}), "sky": sorted({p.get("sky_design") or p.get("texture") for p in B if group(p) == "SkyBox" and p.get("csg") == "subtract"}), "team colour": d.accent or "belt", "theme": d.theme,
            "floor levels": [z for z, n in floors.most_common(5)], "ways up": {k: v for k, v in ways.items() if v},
            "stair widths": sorted({round(min(p["size"][:2])) for p in tun}), "room plans": dict(plans), "plain rectangles": stands.plain_rooms(d)["share"],
            "wall details": sorted({group(p)[6:] for p in B if group(p).startswith("Detail")}), "props": sorted(k.replace("Prop_", "") for k in props),
            "main textures": [t for t, _ in tex.most_common(4)]}


def compare(docs: dict[str, MapDoc]) -> dict:
    F = {n: fingerprint(d) for n, d in docs.items()}
    rep = []
    for key in next(iter(F.values())):
        c = Counter()
        for f in F.values():
            v = f[key]
            c.update({str(x) for x in (v if isinstance(v, (list, dict)) else [v]) if x not in ("", None)} if key != "plain rectangles" else [])
        for v, n in c.most_common():
            if n > max(1, len(F) / 3) and key != "theme":
                rep.append(f"{key}: {v} in {n} of {len(F)}")
    if len(F) > 2 and sum("kickers" in f["ways up"] for f in F.values()) < len(F) / 3:
        rep.append(f"ways up: bouncers on only {sum('kickers' in f['ways up'] for f in F.values())} of {len(F)} (played maps 17 of 28)")
    K = {n: s for n, d in docs.items() if (s := skeleton.measure(d))}
    N = list(K)
    pairs = sorted((round(skeleton.distance(K[a], K[b]), 2), a, b) for i, a in enumerate(N) for b in N[i + 1:])
    same = [f"SKELETON: {a} and {b} are built alike ({v}; pool maps differ by 0.55 or more, typically 1.5)" for v, a, b in pairs if v < skeleton.ALIKE]
    return {"repeated": same + rep, "skeletons": K, "maps": F}
