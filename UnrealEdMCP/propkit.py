"""More kinds of cover and wall decoration. Review of the ten-map test: the same altar, stone coffin and loose bricks stood on every
ancient map, drums and tanks on every industrial one."""
from __future__ import annotations

import math
import random

WOOD, IRON = "Mine.Floor.Woodmai2", "Mine.Base.Rust2"
BOTH = ("timber", "minecart", "ore", "winch", "crates", "casks")  # mines, docks, cellars: fit old and industrial maps
FLOOR = {"ancient": ("statue", "standing_stones", "well", "gravestones", "bench", "fire_stand", "cart", "shelf", "scaffold", "font", "bell") + BOTH,
         "synthetic": ("pallets", "cable_drum", "pipe_stack", "rack", "energy_cell", "valve", "fan_unit") + BOTH}
WALL = {"ancient": ("shield", "chains", "jar_shelf", "timber_brace", "buttress"),
        "synthetic": ("fuse_box", "cables", "wall_vent", "gauges", "chains")}
# main material where the theme's stone or metal would look wrong
MATERIAL = {k: (WOOD, IRON) for k in ("timber", "winch", "casks", "bench", "cart", "shelf", "scaffold", "minecart")}
MATERIAL.update({"minecart": (IRON, WOOD), "pallets": (WOOD, "RainFX.Crate2"), "crates": ("Mine.Deco.MMCRATE2", "Mine.Deco.MMCRATE3"), "cable_drum": (WOOD, "Metalmys.MysMetl2"),
                 "fire_stand": (IRON, IRON), "ore": ("Mine.Base.Mud2", IRON), "bell": (WOOD, IRON), "pipe_stack": ("Mine.Deco.Pipe2", IRON)})


def floor_prop(kind: str, k, rng: random.Random, tex: str, accent: str, flame) -> list[tuple]:
    """k = the drawing kit of detail.prop: up (upright block), run (profile drawn along x), rect, octa."""
    up, run, rect, octa = k
    wheel = lambda y, r, z=0: [(y + a * r, z + r + b * r) for a, b in ((-.4, -1), (.4, -1), (1, -.4), (1, .4), (.4, 1), (-.4, 1), (-1, .4), (-1, -.4))]  # noqa: E731
    bar = lambda y0, z0, w, h: [(y0, z0), (y0 + w, z0), (y0 + w, z0 + h), (y0, z0 + h)]  # noqa: E731
    o = []
    if kind == "statue":  # hooded figure on a plinth
        o += [up(rect(0, 0, 112, 112), 0, 16, accent), up(rect(0, 0, 80, 80), 16, 40), up(octa(0, 0, 32), 56, 72, tex, octa(0, 0, 20)),
              up(octa(0, 0, 20), 128, 16, tex, octa(0, 0, 30)), up(octa(0, 0, 15), 144, 32, accent, octa(0, 0, 10)),
              up(rect(rng.choice((-34, 34)), 0, 10, 14), 56, 84, accent)]
    elif kind == "standing_stones":
        for i, (x, y) in enumerate(((0, 0), (96, 24), (-88, 40))[:rng.randint(2, 3)]):
            h, w = 16 * rng.randint(5, 9) - 24 * i, rng.choice((56, 64, 72))
            o.append(up(rect(x, y, w, 40), 0, h, tex, rect(x, y, w - 24, 24)))
        o.append(up(rect(20, -64, 72, 40, 90), 0, 24))
    elif kind == "well":
        for a in range(4):
            s = -1 if a % 2 else 1
            o.append(up(rect(56 * s, 0, 24, 136) if a < 2 else rect(0, 56 * s, 88, 24), 0, 48))
        o += [up(rect(0, 0, 88, 88), 0, 20, "GenFluid.water.Water1"), up(rect(-60, 0, 12, 12), 48, 88, accent), up(rect(60, 0, 12, 12), 48, 88, accent),
              run([(-7, 122), (7, 122), (7, 136), (-7, 136)], -54, 54, accent)]
    elif kind == "gravestones":
        for i in range(rng.randint(2, 3)):
            x, h = (i - 1) * 88, 8 * rng.randint(7, 10)
            o += [up(rect(x, 0, 64, 32), 0, 8, accent), up(rect(x, 0, 48, 16), 8, h), up(rect(x, 0, 48, 16), 8 + h, 16, tex, rect(x, 0, 24, 16))]
    elif kind == "bench":
        for i in range(rng.randint(1, 2)):
            y = i * 80
            o += [run(bar(y - 20, 24, 40, 8), -80, 80), run(bar(y + 20, 24, 8, 44), -80, 80)] + [up(rect(s * 64, y, 12, 36), 0, 24, accent) for s in (-1, 1)]
    elif kind == "fire_stand":
        o += [up(octa(0, 0, 26), 0, 8), up(octa(0, 0, 8), 8, 56), up(octa(0, 0, 12), 64, 20, tex, octa(0, 0, 30))] + flame(0, 0, 78)
    elif kind == "cart":  # two wheels, shafts on the ground
        o += [run(bar(-40, 40, 80, 8), -72, 72), run(bar(-40, 48, 6, 28), -72, 72), run(bar(34, 48, 6, 28), -72, 72)]
        o += [up(rect(68, 0, 8, 68), 48, 28)] + [run(wheel(0, 32), s * 52 - 5, s * 52 + 5, accent) for s in (-1, 1)]
        o += [up(rect(-20, 0, 40, 44), 48, 24, "Mine.Deco.MMCRATE2")]
    elif kind == "shelf":  # stands against a wall: the open side is -y
        o += [up(rect(s * 84, 0, 8, 40), 0, 144) for s in (-1, 1)] + [run(bar(-20, z, 40, 6), -80, 80) for z in (8, 56, 104)]
        for z in (14, 62, 110):
            for x in rng.sample((-56, -28, 0, 28, 56), 3):
                o.append(up(rect(x, 0, 16, 24), z, rng.choice((16, 24, 28)), rng.choice((accent, "Ancient.Base.STONTSTK"))))
    elif kind == "scaffold":
        o += [up(rect(sx * 88, sy * 40, 12, 12), 0, 176) for sx in (-1, 1) for sy in (-1, 1)] + [run(bar(-48, 128, 96, 8), -112, 112)]
        o += [run(bar(s * 40 - 4, 64, 8, 8), -82, 82) for s in (-1, 1)] + [up(rect(-40, 0, 40, 40), 136, 32, "Mine.Deco.MMCRATE2")]
    elif kind == "font":
        o += [up(octa(0, 0, 44), 0, 12, accent), up(octa(0, 0, 18), 12, 36), up(octa(0, 0, 18), 48, 20, tex, octa(0, 0, 40)), up(octa(0, 0, 40), 68, 8, accent),
              up(octa(0, 0, 30), 76, 2, "GenFluid.water.Water1")]
    elif kind == "bell":
        o += [up(rect(s * 64, 0, 16, 16), 0, 152) for s in (-1, 1)] + [run(bar(-10, 152, 20, 16), -84, 84), up(octa(0, 0, 36), 64, 16, accent), up(octa(0, 0, 36), 80, 56, accent, octa(0, 0, 16)),
              up(octa(0, 0, 6), 136, 16, accent)]
    elif kind == "timber":  # stacked beams
        for z, ys in ((0, (-44, -14, 16)), (28, (-30, 2)), (56, (-14,))):
            o += [run(bar(y, z, 28, 28), -96 + rng.choice((-12, 0, 8)), 96 + rng.choice((-8, 0, 12))) for y in ys]
    elif kind == "minecart":
        o += [run(bar(s * 28 - 4, 0, 8, 8), -112, 112, IRON) for s in (-1, 1)]
        o += [up(rect(0, 0, 88, 56), 14, 12, accent), up(rect(0, 0, 96, 60), 26, 48, tex, rect(0, 0, 112, 76)), up(rect(0, 0, 96, 60), 74, 16, "Mine.Base.Mud2", rect(0, 0, 40, 24))]
    elif kind == "ore":
        o.append(up(octa(0, 0, 80), 0, 40, tex, octa(0, 0, 36)))
        for x, y, r in ((70, 40, 24), (-64, -50, 28), (-20, 78, 20)):
            o.append(up(octa(x, y, r), 0, r, tex, octa(x, y, r - 12)))
    elif kind == "winch":
        o += [up(rect(s * 56, 0, 12, 72), 0, 72, tex, rect(s * 56, 0, 12, 24)) for s in (-1, 1)] + [run(wheel(0, 22, 40), -48, 48, "Metalmys.MysMetl2"), run(wheel(0, 32, 30), 64, 72, accent)]
    elif kind == "crates":
        b = rng.choice((56, 64, 72))
        o += [up(rect(0, 0, b, b), 0, b), up(rect(b + 14, 6, b - 8, b - 8), 0, b - 8, accent)]
        if rng.random() < .6:
            o.append(up(rect(rng.choice((0, 16)), 2, 48, 48, rng.choice((0, 15, 30))), b, 48, accent))
        else:
            o.append(up(rect(8, b + 12, 40, 56), 0, 40))
    elif kind == "casks":
        for i in range(rng.randint(2, 3)):
            o.append(run(wheel(i * 68 - 68, 32), -44, 44))
            o += [run(wheel(i * 68 - 68, 33, -1), x - 3, x + 3, accent) for x in (-28, 28)]
        if len(o) == 9:
            o.append(run(wheel(-34, 30, 58), -40, 40))
    elif kind == "pallets":
        for i in range(rng.randint(2, 4)):
            t = rng.choice((0, 0, 4, -5))
            o.append(up(rect(0, 0, 112, 96, t), i * 18, 14))
            o += [up(rect(0, y, 104, 12), i * 18 + 14, 4) for y in (-36, 36)]
        o.append(up(rect(-8, 4, 72, 64), len(o) // 3 * 18, 48, accent))
    elif kind == "cable_drum":
        o += [run(wheel(0, 48), -36, -28), run(wheel(0, 48), 28, 36), run(wheel(0, 30, 18), -28, 28, accent)]
        if rng.random() < .6:
            o += [up(octa(112, 8, 44), 0, 8), up(octa(112, 8, 26), 8, 40, accent), up(octa(112, 8, 44), 48, 8)]
    elif kind == "pipe_stack":
        o += [run(wheel(y, 20, z), -104 + d, 104 + d) for y, z, d in ((-42, 0, 0), (0, 0, 8), (42, 0, -8), (-21, 35, 6), (21, 35, -6))]
        o += [up(rect(x, s * 68, 8, 8), 0, 56, accent) for x in (-64, 64) for s in (-1, 1)]
    elif kind == "rack":
        for i in range(rng.randint(2, 3)):
            x = i * 60 - 60
            o += [up(rect(x, 0, 56, 56), 0, 8, accent), up(rect(x, 0, 56, 48), 8, 128), up(rect(x, -26, 40, 4), 32, 80, "UTtech1.Deco.bmBox2")]
    elif kind == "energy_cell":
        o += [up(octa(0, 0, 44), 0, 24, accent), up(octa(0, 0, 28), 24, 80, "Coret_FX.Glass.SpecGlas"), up(octa(0, 0, 44), 104, 16, accent, octa(0, 0, 32))]
        o += [up(rect(a, b, 10, 10), 24, 80, tex) for a, b in ((-34, 0), (34, 0), (0, 34), (0, -34))]
    elif kind == "valve":
        o += [run(wheel(0, 20, 12), -112, 112), up(octa(0, 0, 28), 0, 72), up(octa(0, 0, 10), 72, 24, accent), up(octa(0, 0, 32), 96, 8, "RainFX.TStepRed")]
        o += [up(octa(s * 88, 0, 28), 0, 60, accent) for s in (-1, 1)]
    else:  # fan_unit
        o += [up(rect(0, 0, 144, 112), 0, 8, accent), up(rect(0, 0, 136, 104), 8, 64), up(octa(0, 0, 48), 72, 12, accent), up(octa(0, 0, 38), 84, 2, "Metalmys.MysMetl2"),
              run([(-52, 72), (-40, 72), (-40, 88), (-52, 88)], -60, 60, accent)]
    return o


def wall_prop(kind: str, w, z: float, T: dict, rng: random.Random, g: str) -> list[tuple]:
    """Decoration on a wall, at most 16 deep below head height."""
    sq = lambda a, b, c, d: [(a, c), (b, c), (b, d), (a, d)]  # noqa: E731
    p = lambda q, s0, s1, t: w.panel(q, s0, s1, "semisolid", t, g, tex_scale=1.0)  # noqa: E731
    o = []
    if kind == "shield":  # shield over two crossed staves
        o += [p([(-60, z - 44), (-52, z - 50), (58, z + 46), (50, z + 52)], 0, 4, WOOD), p([(52, z - 50), (60, z - 44), (-50, z + 52), (-58, z + 46)], 4, 8, WOOD),
              p([(-32, z + 36), (-32, z - 8), (0, z - 48), (32, z - 8), (32, z + 36)], 8, 14, T.get("team") or IRON), p([(-10, z - 6), (0, z - 16), (10, z - 6), (0, z + 8)], 14, 18, T["trim"])]
    elif kind == "chains":
        for u in (-40, 0, 40)[:rng.randint(2, 3)]:
            n = rng.randint(3, 5)
            o.append(p(sq(u - 8, u + 8, z + 60, z + 76), 0, 12, IRON))
            o += [p([(u - 6, z + 58 - 22 * i), (u, z + 40 - 22 * i), (u + 6, z + 58 - 22 * i)], 2, 6 + 3 * (i % 2), IRON) for i in range(n)]
    elif kind == "jar_shelf":
        o += [p(sq(-72, 72, z, z + 6), 0, 28, WOOD)] + [w.panel(sq(u - 4, u + 4, z - 20, z), 0, 16, "semisolid", WOOD, g) for u in (-52, 52)]
        for u in rng.sample((-52, -26, 0, 26, 52), 3):
            h = rng.choice((18, 24, 30))
            o.append(p([(u - 7, z + 6), (u + 7, z + 6), (u + 10, z + 6 + h * .6), (u + 5, z + 6 + h), (u - 5, z + 6 + h), (u - 10, z + 6 + h * .6)], 5, 23, T["relief"]))
    elif kind == "timber_brace":
        o += [p(sq(-72, -56, z - 88, z + 88), 0, 12, WOOD), p(sq(56, 72, z - 88, z + 88), 0, 12, WOOD), p(sq(-56, 56, z + 72, z + 88), 0, 12, WOOD), p([(-56, z - 80), (-44, z - 80), (56, z + 60), (56, z + 72), (44, z + 72), (-56, z - 68)], 0, 8, WOOD)]
    elif kind == "buttress":
        o += [p(sq(-40, 40, z - 88, z - 24), 0, 16, T["relief"]), p(sq(-32, 32, z - 24, z + 56), 0, 12, T["relief"]), p([(-32, z + 56), (32, z + 56), (0, z + 88)], 0, 12, T["trim"])]
    elif kind == "fuse_box":
        o += [p(sq(-28, 28, z - 40, z + 40), 0, 12, T["relief"]), p(sq(-22, 22, z - 34, z + 34), 12, 14, "UTtech1.Deco.bmBox2"), p(sq(-14, -6, z + 40, z + 104), 0, 8, T["pipe"]), p(sq(8, 14, z + 40, z + 104), 0, 6, T["pipe"])]
    elif kind == "cables":
        for i, dz in enumerate((0, 12, 24)):
            o.append(p(sq(-104 + 12 * i, 104, z + dz, z + dz + 6), 2, 8, "Metalmys.MysMetl2"))
        o += [p(sq(u - 6, u + 6, z - 6, z + 36), 0, 10, T["collar"]) for u in (-64, 0, 64)]
    elif kind == "wall_vent":
        o += [p(sq(-48, 48, z + 26, z + 34), 0, 10, T["trim"]), p(sq(-48, 48, z - 34, z - 26), 0, 10, T["trim"]), p(sq(-48, -40, z - 26, z + 26), 0, 10, T["trim"]), p(sq(40, 48, z - 26, z + 26), 0, 10, T["trim"])]
        o += [p(sq(-40, 40, z - 24 + 14 * i, z - 16 + 14 * i), 0, 6, "Metalmys.MysMetl2") for i in range(4)]
    else:  # gauges
        o += [p(sq(-60, 60, z - 28, z - 20), 0, 8, T["pipe"])]
        for u, r in ((-36, 16), (4, 20), (42, 14)):
            o += [p([(u + r * math.cos(a), z + r * math.sin(a)) for a in (.39 + .785 * k for k in range(8))], 0, 8, T["relief"]), p(sq(u - 3, u + 3, z - 20, z - r + 2), 0, 6, T["pipe"])]
    return o
