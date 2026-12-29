"""Skies after the played maps (research/skies.json): what a sky room holds decides the look, not only its ceiling texture.
Four kinds on the pool: flat room with clouds, a moon and a ridge of landscape cards round the camera (Duku, BrokenLimits, Rune, Klondike);
stars with planets and nebulas (PryXon); a skyline of towers (Sprinta); six matching pictures on a cube (Iztac, Grudge, Entropic, Nuance99:
custom textures, not available in stock). Command, Talya, Rankin and Overflow have no sky room at all."""
from __future__ import annotations

import math
import random

from mapgen import PF_AUTOUPAN, PF_AUTOVPAN, PF_MASKED, PF_TRANSLUCENT, PF_TWOSIDED, PF_UNLIT, MapDoc

RIDGE = {"rock": [f"SkyBox.2nd.Lnd2_{k}" for k in ("1", "2", "3", "4", "1b", "2", "3", "4")],
         "brown": [f"DavidMSky.Lnd2_{k}" for k in ("1d", "2d", "3d", "4d", "1bd", "2d", "3d", "4d")]}
# sprites: (texture, yaw, pitch, size in degrees, "glow" = translucent | "cut" = masked)
SKIES = {
    "night": dict(sky="GenFluid.Sky.Ntskyt", clouds="sky.Cloud3", ridge="rock", sprites=[("DavidMSky.Moon", 40, 48, 13, "glow")],
                  light=(150, 120), note="stars, thin clouds, moon, rock ridge (Duku, BrokenLimits)"),
    "day": dict(sky="GenFluid.Sky.Skytst10", scale=2, ridge="rock", light=(32, 225), note="blue with white clouds, rock ridge"),
    "overcast": dict(sky="ZacPackSky.clouds.clouds3", ridge="rock", light=(150, 215), note="grey rain clouds (Klondike, Rune)"),
    "dusk": dict(sky="sky.cloudbase025", ridge="brown", sprites=[("sky.Sun_01", 200, 38, 26, "glow")], light=(24, 110), note="orange evening, low sun, brown ridge"),
    "red": dict(sky="ShaneSky.pansky1", ridge="brown", sprites=[("ShaneSky.moon-3", 300, 50, 16, "glow")], light=(4, 110), note="dark red clouds, red moon: hell, lava, mines"),
    "storm": dict(sky="ZacPackSky.clouds.clouds1", clouds="sky.Cloud2a", ridge="rock", light=(165, 130), note="heavy blue-violet clouds in two layers"),
    "space": dict(sky="ShaneSky.STARS", cube=1024, sprites=[("DavidMSky.planet", 35, 42, 38, "glow"), ("DavidMSky.nebula", 200, 40, 40, "glow"), ("SpaceFX.newneb1", 290, 25, 55, "glow"),
                  ("SpaceFX.nebula3", 120, 60, 22, "glow")], light=(150, 170), note="stars, planet and nebulas on every side, also below (PryXon)"),
    "mars": dict(sky="DavidMSky.stars", cube=1024, sprites=[("DavidMSky.mars", 215, 48, 46, "glow"), ("ShaneSky.moon-4", 60, 40, 12, "glow"), ("ShaneSky.pantileb", 330, 45, 70, "glow")],
                 light=(20, 150), note="stars with a big ochre planet close by"),
    "islands": dict(sky="GenFluid.Sky.pSky2", scale=2, floor="GenFluid.Sky.pSky2", sprites=[(f"JWSky.SkyCity.r_{k}", y, p, s, "cut") for k, y, p, s in
                    ((11, 20, 30, 24), (2, 80, 42, 14), (4, 140, 28, 22), (6, 205, 44, 16), (9, 260, 30, 26), (10, 320, 42, 15))], light=(150, 225),
                    note="floating rocks in a bright sky"),
    "city": dict(sky="GenFluid.Sky.Skyblu", floor="GenFluid.Sky.Skyblu", city=True, sprites=[("sky.THEMOON_02", 75, 58, 11, "glow")], light=(160, 160), note="night skyline of lit towers (Sprinta)"),
}
FITS = {"ancient": ("night", "day", "overcast", "dusk", "red", "storm", "islands"), "industrial": ("overcast", "city", "dusk", "storm", "red", "night"),
        "tech": ("space", "city", "mars", "storm", "night"), "alien": ("mars", "red", "space", "storm")}


def _quad(d: MapDoc, c, verts, tex, mode, right, down, tw, th, w, h, design):
    k = [round(v) for v in c]
    loc = [[round(v[i] - k[i], 4) for i in range(3)] for v in verts]
    return d.add("brush", shape="mesh", csg="nonsolid", location=k, polys=[loc], texture=tex, group="SkyBox", sky_design=design,
                 poly_flags=PF_TWOSIDED | PF_UNLIT | (PF_MASKED if mode == "cut" else PF_TRANSLUCENT),
                 polytex=[{"texture": tex, "flags": 0, "origin": loc[0], "u": [x * tw / w for x in right], "v": [x * th / h for x in down], "pan": [0, 0]}])


def build(d: MapDoc, design: str, middle, tex_size, width: float = 6144, height: float = 384, seed: int = 0, turn: float = 0) -> tuple[list, list]:
    """(elements, camera position). middle = centre of the sky room; turn = degrees the moon, planets and towers are turned by."""
    q = SKIES[design]
    c = [float(v) for v in middle]
    if q.get("cube"):
        size, cam = [q["cube"]] * 3, c
    else:
        size, cam = [width, width, height], [c[0], c[1], c[2] - height / 2 + 32]
    pan = 0 if q.get("cube") else PF_AUTOUPAN
    faces = {} if q.get("cube") else {"bottom": q.get("floor") or "SkyBox.grd"}
    els = [d.add("brush", shape="box", csg="subtract", location=c, size=size, texture=q["sky"], face_textures=faces, group="SkyBox", sky_design=design,
                 poly_flags=PF_UNLIT, face_flags={"top": pan}, tex_scale=float(q.get("scale", 1)))]
    if q.get("clouds"):
        els.append(d.add("brush", shape="sheet", csg="nonsolid", location=[c[0], c[1], c[2] + height / 2 - 64], width=width - 64, height=width - 64, axis="z",
                         poly_flags=PF_TRANSLUCENT | PF_TWOSIDED | PF_UNLIT | PF_AUTOVPAN, texture=q["clouds"], group="SkyBox", sky_design=design))
    floor = c[2] - size[2] / 2

    def card(tex, yaw, dist, side, w, h, z0):  # upright, facing the camera
        a = math.radians(yaw)
        f, r = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
        m = [cam[0] + f[0] * dist + r[0] * side, cam[1] + f[1] * dist + r[1] * side]
        e = [(m[0] + s * r[0] * w / 2, m[1] + s * r[1] * w / 2, z) for s, z in ((-1, z0 + h), (1, z0 + h), (1, z0), (-1, z0))]
        tw, th = tex_size(tex)
        els.append(_quad(d, (m[0], m[1], z0 + h / 2), e, tex, "cut", (r[0], r[1], 0), (0, 0, -1), tw, th, w, h, design))
    for i, tex in enumerate(RIDGE.get(q.get("ridge"), [])):  # two cards a side, 256 from the camera
        card(tex, 90 * (i // 2), 256, -128 if i % 2 == 0 else 128, 256, 128, floor)
    for i, (tex, yaw, pitch, deg, mode) in enumerate(q.get("sprites", [])):
        a, b = math.radians(yaw + turn), math.radians(pitch)
        f = (math.cos(a) * math.cos(b), math.sin(a) * math.cos(b), math.sin(b))
        r, u = (-math.sin(a), math.cos(a), 0), (-math.cos(a) * math.sin(b), -math.sin(a) * math.sin(b), math.cos(b))
        dist = 340 + 8 * i if q.get("cube") else min(1200, 200 / math.sin(math.radians(min(85, pitch + deg / 2))))
        w = 2 * dist * math.tan(math.radians(deg / 2))
        m = [cam[k] + f[k] * dist for k in range(3)]
        e = [[m[k] + s * r[k] * w / 2 + t * u[k] * w / 2 for k in range(3)] for s, t in ((-1, 1), (1, 1), (1, -1), (-1, -1))]
        tw, th = tex_size(tex)
        els.append(_quad(d, m, e, tex, mode, r, [-v for v in u], tw, th, w, w, design))
    if q.get("city"):
        rng = random.Random(seed)
        for ring, (dist, n, h0, h1) in enumerate(((448, 9, 72, 208), (800, 12, 160, 304))):
            for i in range(n):
                a = math.radians(turn + 360 * (i + .5 * ring + rng.uniform(-.15, .15)) / n)
                w = [16 * rng.randint(5, 9), 16 * rng.randint(5, 9)]
                h = 16 * rng.randint(h0 // 16, h1 // 16)
                p = [cam[0] + 16 * round(dist * math.cos(a) / 16), cam[1] + 16 * round(dist * math.sin(a) / 16)]
                els.append(d.add("brush", shape="box", csg="add", location=[p[0], p[1], floor + h / 2], size=[*w, h], group="SkyBox", sky_design=design, poly_flags=PF_UNLIT,
                                 texture=rng.choice(["City.Win-blue", "City.Win-blue2", "City.Win-gray", "City.Win-gren", "City.Win-gren2"]), tex_scale=0.5))
    return els, cam
