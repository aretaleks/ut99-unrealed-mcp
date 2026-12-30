"""Bouncer pads: how a kicker looks, by the kind of place and by the way it throws (user: bouncers were rare and all looked alike).

Shapes come from played maps (research/kicker_pads.json) and stay flat: 4-10 high plates, domes and stones up to 24, never a block.
A pad that throws towards a target has a shape that points there; one that only throws up is round, so players can tell them apart."""
from __future__ import annotations

import math

from detail import loft, slab, solid
from mapgen import PF_TRANSLUCENT, PF_TWOSIDED, PF_UNLIT

G = "KickerPads"
PLACES = ("futuristic", "alien", "industrial", "city", "ancient", "castle", "cave")
STEAM = "HubEffects.Steam1"
WHITE, FIRE = "UWindow.WhiteTexture", "GenFluid.lava.Lava1"
# way: 'target' points at the target, 'up' is for pads that keep the player's speed, 'any' fits both
DESIGNS: dict[str, dict] = {
    # futuristic / alien
    "emitter": dict(way="up", places=("futuristic",), shape="hexring", rim="UTtech1.Base.metals5", centre="SkyCity.Light.LiteBotm", hue=128),
    "chevrons": dict(way="target", places=("futuristic", "industrial", "city"), shape="chevrons", rim="UTtech1.Base.metals5", centre="ArenaTex.RING", glow=WHITE, hue=30),
    "launchpad": dict(way="any", places=("futuristic", "city"), shape="corners", rim="Mine.Base.MCMETL", centre="City.lpad_a00", hue=30),
    "starplate": dict(way="up", places=("futuristic", "city"), shape="star", rim="UTtech1.Base.metals5", rim2="Mine.Base.MCMETL", centre="ArenaTex.RING", hue=85),
    "maw": dict(way="up", places=("alien",), shape="petals", rim="Queen.Pillar.Qbm1", centre="Skaarj.Deco.E_vent3", hue=85),
    "membrane": dict(way="up", places=("alien",), shape="dome", rim="Queen.Deco.Q_pips2", centre="Queen.Light.Qlgt2", hue=85),
    "tongue": dict(way="target", places=("alien",), shape="springboard", rim="Queen.Pillar.Qbm1", centre="Queen.Deco.Q_pips2", glow="Queen.Light.Qlgt2", hue=85),
    "spine": dict(way="target", places=("alien",), shape="chevrons", rim="Queen.Deco.Q_pips2", centre="Skaarj.Deco.E_vent3", glow="Queen.Light.Qlgt2", hue=85),
    # industrial / city
    "fan": dict(way="up", places=("industrial", "city"), shape="shaft", rim="RainFX.Rmetl2", centre="RichRig.Wall.rigfan", hue=40, column=STEAM),
    "helipad": dict(way="up", places=("industrial", "city"), shape="disc", rim="RainFX.Rmetl2", centre="RichRig.Floor.helipad", hue=40),
    "tailgate": dict(way="target", places=("industrial", "city"), shape="springboard", rim="RainFX.Rtrim1", centre="RainFX.r-plates-g", glow=WHITE, hue=40),
    "steamer": dict(way="any", places=("industrial", "city"), shape="corners", rim="RainFX.Rtrim1", centre="DecayedS.Deco.DVent", hue=128, column=STEAM),
    # ancient / castle / cave
    "sundisc": dict(way="up", places=("ancient",), shape="tiers", rim="Ancient.Base.STONTSTC", centre="Ancient.Deco.az-3a", hue=30),
    "compass": dict(way="up", places=("ancient", "castle"), shape="star", rim="Ancient.Base.STONTSTC", rim2="Mine.Base.Rust2", centre="Ancient.Deco.DCRL", hue=30),
    "glyphs": dict(way="target", places=("ancient",), shape="chevrons", rim="Ancient.Base.STONTSTC", centre="Ancient.Deco.DCRL", glow=FIRE, hue=24),
    "runestone": dict(way="any", places=("ancient", "castle"), shape="corners", rim="Ancient.Base.STONTSTK", centre="SkyCity.Deco.runeSgn3", hue=110),
    "gatestone": dict(way="target", places=("castle", "cave"), shape="chevrons", rim="Ancient.Base.STONTSTK", centre="Mine.Floor.Woodmai2", glow=FIRE, hue=30),
    "boards": dict(way="any", places=("castle", "cave"), shape="frame", rim="Mine.Floor.Woodmai2", centre="Ancient.Deco.DCRL", hue=30),
    "catapult": dict(way="target", places=("castle", "cave", "ancient"), shape="springboard", rim="Mine.Base.Rust2", centre="Mine.Floor.Woodmai2", glow=FIRE, hue=30),
    "geyser": dict(way="up", places=("cave",), shape="stones", rim="GenEarth.Rock.Rock8c", centre="GenFluid.lava.Lava2a", hue=22, column=STEAM),
}
TOP = {"hexring": 8, "chevrons": 6, "corners": 6, "star": 10, "petals": 6, "dome": 20, "springboard": 9, "shaft": 0, "disc": 6, "tiers": 10, "frame": 4, "stones": 4}  # height at the middle


def pick(place: str, targeted: bool, used: list[str], own: list[tuple[str, bool]]) -> str:
    """Design for this place that recent maps used least (used = names, latest map first); one map keeps one design per kind of pad."""
    for n, t in own:
        if n in DESIGNS and t == targeted:
            return n
    way = "target" if targeted else "up"
    fit = [n for n, x in DESIGNS.items() if place in x["places"] and x["way"] in (way, "any")]
    return max(fit, key=lambda n: (used.index(n) if n in used else 99, DESIGNS[n]["way"] == way))


def build(name: str, x: float, y: float, z: float, yaw: float, tex_size, rim: str = "", centre: str = "", free: float = 999.0) -> list[tuple]:
    """Brushes of the pad on the floor at z. yaw = where it throws. free = open floor in front of it."""
    D = DESIGNS[name]
    rim, ctr, shape = rim or D["rim"], centre or D["centre"], D["shape"]
    a = math.radians(yaw)
    c, s = math.cos(a), math.sin(a)
    at = lambda u, v: (round(x + u * c - v * s), round(y + u * s + v * c))  # noqa: E731
    ring = lambda r, n, k=0.5: [at(r * math.cos(2 * math.pi * (i + k) / n), r * math.sin(2 * math.pi * (i + k) / n)) for i in range(n)]  # noqa: E731
    b = z - 16  # everything reaches into the floor: no face in its plane

    def top(P, h, width, tex=ctr, flags=PF_UNLIT, side=rim):  # plate whose top shows one picture, centred
        return slab(P, b, z + h, "semisolid", side, G, face_textures={"top": tex, "sides": side}, face_flags={"top": flags}, face_fit={"top": [width, *tex_size(tex)]})

    def turned(P, h, width):  # the same with the picture turned along with the pad
        o = top(P, h, width)
        p, k = o[1], tex_size(ctr)[0] / width
        L, half = p["location"], width / 2
        p["polytex"] = [{"texture": ctr, "flags": PF_UNLIT, "u": [c * k, s * k, 0], "v": [-s * k, c * k, 0], "pan": [0, 0],
                         "origin": [x - (c - s) * half - L[0], y - (s + c) * half - L[1], z + h - L[2]]} if min(v[2] for v in q) > 0 else {"texture": rim}
                        for q in p["polys"]]
        for q in ("face_textures", "face_flags", "face_fit"):
            p.pop(q)
        return o

    def plain(P, h, tex=rim, flags=0):
        return slab(P, b, z + h, "semisolid", tex, G, face_flags={"top": flags} if flags else {})
    if shape == "disc":
        return [plain(ring(68, 16), 3), top(ring(58, 16), 6, 116)]
    if shape == "hexring":  # six bars round a light
        o, i = ring(80, 6), ring(58, 6)
        return [plain([o[k], o[(k + 1) % 6], i[(k + 1) % 6], i[k]], 8) for k in range(6)] + [top(ring(50, 12), 4, 100)]
    if shape == "star":
        sq = lambda t: [at(76 * math.cos(math.radians(t + 90 * k)), 76 * math.sin(math.radians(t + 90 * k))) for k in range(4)]  # noqa: E731
        return [plain(sq(0), 4, D.get("rim2", rim)), plain(sq(45), 7), top(ring(42, 8), 10, 84)]
    if shape == "tiers":
        return [plain(ring(84, 12), 4), plain(ring(68, 12), 7), top(ring(54, 12), 10, 108)]
    if shape == "corners":  # square light between four corner blocks (TurboB1, W00tamitsu)
        q = lambda u, v, r: [at(u - r, v - r), at(u + r, v - r), at(u + r, v + r), at(u - r, v + r)]  # noqa: E731
        cut = lambda su, sv: [at(su * 74, sv * 40), at(su * 74, sv * 74), at(su * 40, sv * 74), at(su * 56, sv * 56)][::su * sv]  # noqa: E731
        return [turned(q(0, 0, 52), 6, 104)] + [plain(cut(i, j), 9) for i in (1, -1) for j in (1, -1)]
    if shape == "frame":  # Nuance99: four boards
        o, i = [at(u, v) for u, v in ((-80, -80), (80, -80), (80, 80), (-80, 80))], [at(u, v) for u, v in ((-54, -54), (54, -54), (54, 54), (-54, 54))]
        return [plain([o[k], o[(k + 1) % 4], i[(k + 1) % 4], i[k]], 8) for k in range(4)] + [turned([at(u, v) for u, v in ((-48, -48), (48, -48), (48, 48), (-48, 48))], 4, 96)]
    if shape == "chevrons":  # plate with a point, arrows ahead of it
        out = [plain([at(-72, -56), at(36, -56), at(76, 0), at(36, 56), at(-72, 56)], 4), top(ring(44, 8, .5), 6, 88)]
        for k in range(2):
            u = 60 + k * 36
            if u + 58 > free:
                break
            for q in (1, -1):
                out.append(plain([at(u, q * 56), at(u + 16, q * 56), at(u + 56, 0), at(u + 40, 0)][::q], 4, D.get("glow", ctr), PF_UNLIT))
        return out
    if shape == "springboard":  # board rising towards the target
        out = []
        for v0, v1, tex, up in ((-60, -48, rim, 3), (-46, 46, ctr, 0), (48, 60, rim, 3)):
            A = [(*at(-80, v0), b), (*at(76, v0), b), (*at(76, v0), z + 20 + up), (*at(-80, v0), z - 4 + up)]
            B = [(*at(-80, v1), b), (*at(76, v1), b), (*at(76, v1), z + 20 + up), (*at(-80, v1), z - 4 + up)]
            out.append(solid(loft(A, B), "semisolid", tex, G))
        zs = lambda u: z - 4 + 24 * (u + 80) / 156  # noqa: E731
        for u in (-44, 0):  # two glowing arrows on the board
            for q in (1, -1):
                P = [(u, q * 38), (u + 14, q * 38), (u + 52, 0), (u + 38, 0)][::q]
                out.append(solid(loft([(*at(*p), zs(p[0]) - 6) for p in P], [(*at(*p), zs(p[0]) + 2) for p in P]), "semisolid", D["glow"], G, face_flags={"top": PF_UNLIT}))
        return out
    if shape == "dome":
        return [solid(loft([(*p, b) for p in ring(80, 12)], [(*p, z + 8) for p in ring(80, 12)]), "semisolid", rim, G),
                solid(loft([(*p, z - 4) for p in ring(72, 12)], [(*p, z + 20) for p in ring(36, 12)]), "semisolid", ctr, G, face_flags={"top": PF_UNLIT, "sides": PF_UNLIT})]
    if shape == "petals":
        out = [top(ring(50, 8), 6, 100)]
        for k in range(8):
            t = 2 * math.pi * k / 8
            P = [(56, -13), (84, -7), (84, 7), (56, 13)]
            out.append(plain([at(u * math.cos(t) - v * math.sin(t), u * math.sin(t) + v * math.cos(t)) for u, v in P], 10 if k % 2 else 7))
        return out
    if shape == "stones":  # uneven stones round a glowing crack
        out = [top(ring(48, 7, 0), 4, 96)]
        for k in range(7):
            t, w, h = 2 * math.pi * (k + .1 * (k % 3)) / 7, (22, 27, 19, 25, 30, 20, 24)[k], (12, 20, 9, 16, 11, 18, 8)[k]
            P = [(54, -w), (78, -w * .8), (86, w * .2), (74, w * .9), (54, w * .8)]
            out.append(plain([at(u * math.cos(t) - v * math.sin(t), u * math.sin(t) + v * math.cos(t)) for u, v in P], h))
        return out
    if shape == "shaft":  # fan in a shallow round well with a raised rim
        o, i = ring(76, 8), ring(56, 8)  # the rim hangs over the well by 4, its faces never lie in the carve's
        well = slab(ring(60, 8), z - 12, z + 8, "subtract", rim, G, face_textures={"bottom": ctr, "sides": rim}, face_flags={"bottom": PF_UNLIT}, face_fit={"bottom": [112, *tex_size(ctr)]})
        return [well] + [plain([o[k], o[(k + 1) % 8], i[(k + 1) % 8], i[k]], 6) for k in range(8)]
    raise ValueError(shape)


def column(x: float, y: float, z: float, tex: str) -> list[tuple]:
    """Steam over the pad (PryXon, NIXLE), visible from afar."""
    return [("brush", dict(shape="sheet", csg="nonsolid", location=[x, y, z + 112], width=96, height=208, axis=ax, texture=tex,
                           poly_flags=PF_TRANSLUCENT | PF_TWOSIDED, group=G)) for ax in ("x", "y")]
