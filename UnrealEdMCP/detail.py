"""
Room dressing: the detail that makes the community's good-looking maps look built instead of generated.

Studied on DM-Closer (pipes, coffered ceilings), CTF-Iztac (carved reliefs, torches, missing bricks), CTF-Anvil
(ribs, girders, layered walls, glass, grates, recessed lights), CTF-Acrony (braced ceilings, bridges, lifts) and
CTF-Nuance99 (wall-integrated light). Measured with render3d.look (GUIDE section 9).

Pure geometry: every function returns [(kind, params), ...] for MapDoc.add; server.py wraps them as tools.
Rules that keep it buildable and playable:
  * detail is semisolid (no world BSP cuts) and pieces only touch, never overlap - overlapping semisolids lose faces
  * the CSG is sampled first (texalign.Space): trims stop at openings and in front of other solids, beams stop at
    columns, carves only go where there is rock behind
  * nothing sticks out more than 16uu below head height, and ledges are bevelled steeper than a player can stand on
"""
from __future__ import annotations

import math
import random

import numpy as np

import flair
import propkit
from flair import _clip, _hull
from mapgen import (PF_AUTOVPAN, PF_MASKED, PF_NOTSOLID, PF_TRANSLUCENT, PF_TWOSIDED, PF_UNLIT, MapDoc, Poly, add, orient_outward)
import texalign

OPEN = 1


class Space(texalign.Space):
    """CSG sampler that also sees invisible solids (fake stair ramps, window blockers): detail inside a fake ramp makes
    UE1 drop the ramp from the BSP."""

    def __init__(self, d: MapDoc):
        super().__init__(d)
        self.hidden = []
        for e in d.elements:
            if e.kind == "brush" and e.params.get("csg") == "semisolid" and int(e.params.get("poly_flags") or 0) & 1:
                loc, polys = d.brush_polys(e)
                if len(polys) < 4:
                    continue
                W = [np.array(p.verts, float) + np.array(loc, float) for p in polys]
                N = np.array([np.cross(w[1] - w[0], w[2] - w[0]) for w in W])
                N /= np.linalg.norm(N, axis=1)[:, None]
                self.hidden.append((N, np.array([n @ w[0] for n, w in zip(N, W)])))

    def state(self, P):
        P = np.asarray(P, float)
        st = np.array(super().state(P))
        for N, D in self.hidden:
            st[((P @ N.T) < D + 6).all(1) & (st == OPEN)] = 2
        return st

CELL = 8  # uu; sampling step along walls (doors sit on the 16 grid)

# Texture roles per theme. Stock packages only. lit = [texture, width, height] of one light fixture image.
THEMES: dict[str, dict] = {
    "tech": {  # DM-Closer / CTF-Acrony
        "trim": "SGTech1.Trim.SG_redbrace", "beam": "SGTech1.Trim.SG_girderRED", "plinth": "SGTech1.Trim.SG_smalltrim1",
        "wainscot": "SGTech1.Walls.SG_lowmetal3", "pilaster": "SGTech1.Trim.SG_girderRED",
        "ceiling": "SGTech1.Base.SG_bluemetalG", "pipe": "SGTech1.Trim.SG_contrim_supp", "collar": "SGTech1.Base.SG_redtrim",
        "grate": "SGTech1.Masked.SG_floorMskd", "deck": "SGTech1.Floors.SG_techfloor1", "glass": "Coret_FX.Glass.SpecGlas",
        "recess": "SGTech1.Walls.SG_bluemetalF", "batter": "SGTech1.Base.SG_bluemetalG", "relief": "SGTech1.Base.BigPlate1a", "rubble": "SGTech1.Base.SG_stone", "bracket": "SGTech1.Base.SG_redtrim",
        "wall_light": ["SGTech1.Lights.SG_spotlampon", 64, 64], "ceiling_light": ["SGTech1.Lights.SGbigspotlights", 64, 128],
        "fixture": "recessed"},
    "industrial": {  # CTF-Anvil
        "trim": "RainFX.Rtrim1b", "beam": "RainFX.Rtrim1", "plinth": "RainFX.Rtrim1a", "wainscot": "Mine.Wall.Brkwall3",
        "pilaster": "RainFX.Rtrim1", "ceiling": "RainFX.ConcreteBase", "pipe": "Mine.Deco.Pipe2",
        "collar": "RainFX.Rmetl2", "grate": "DecayedS.Mask.T-Grate2", "deck": "RainFX.r-plates-g",
        "glass": "Coret_FX.Glass.SpecGlas", "recess": "Mine.Wall.Brkwall3", "relief": "RainFX.Rmetl2", "rubble": "Mine.Base.Mud2", "bracket": "RainFX.Rmetl2",
        "wall_light": ["Mine.Light.lightm8", 32, 64], "ceiling_light": ["Mine.Light.mLight2", 128, 32], "fixture": "recessed"},
    "ancient": {  # CTF-Iztac / CTF-Nuance99
        "trim": "Ancient.Trim.TRIM2C", "beam": "Mine.Floor.Woodmai2", "plinth": "Ancient.Base.STONTSTC",
        "wainscot": "Ancient.Wall.BRIXN1", "pilaster": "Ancient.Base.CRACKS1", "ceiling": "Ancient.Ceiling.Aceilin1",
        "pipe": "Mine.Deco.Pipe2", "collar": "Mine.Base.Rust2", "grate": "DecayedS.Mask.dmesh3m",
        "deck": "Mine.Floor.Woodmai2", "glass": "Coret_FX.Glass.SpecGlas2", "recess": "Ancient.Base.STONTSTK",
        "relief": "Ancient.Base.STONTSTC",
        "rubble": "Ancient.Base.CRUNCHYB", "bracket": "Ancient.Base.STONTSTK",
        "wall_light": ["Ancient.Base.STONTSTC", 32, 64], "ceiling_light": ["SkyCity.Light.LiteBotm", 64, 64], "fixture": "torch"},
    "alien": {  # organic hull (CTF-Broodship-v2 review): ribs, spines and glowing slits; ramps, no stairs
        "trim": "Queen.Pillar.Qbm3", "beam": "Queen.Pillar.Q_spn", "plinth": "Queen.Deco.Q_pips2", "wainscot": "Queen.Wall.Qwl1",
        "pilaster": "Queen.Base.Qbs2", "ceiling": "Queen.Ceiling.Qcl", "pipe": "Queen.Deco.Q_pips2", "collar": "Queen.Pillar.Qbm1",
        "grate": "Skaarj.Mask.Jebwlg2f", "deck": "Queen.Base.Qbbs3", "glass": "Coret_FX.Glass.SpecGlas", "recess": "Queen.Base.Qbs9",
        "batter": "Queen.Base.Qbbs3", "relief": "Queen.Base.Qbbs3", "rubble": "Queen.Base.Qbbs1", "bracket": "Queen.Pillar.Qbm1",
        "wall_light": ["Queen.Light.Qlght", 32, 128], "ceiling_light": ["Queen.Light.Qlgt2", 32, 128], "fixture": "recessed"},
}
FLAME = "HubEffects.TorchFire"
GLOW = "UWindow.WhiteTexture"  # Nuance99's light inlays
TEAM_LIGHT = [[0, 110], [160, 110]]  # hue, saturation: red / blue base light
# Red / blue versions of one stock texture; mirror_map swaps them, so a base built in red comes out blue.
TEAM_PAIRS = [("SGTech1.Pillars.SG_pillarCROSSr", "SGTech1.Pillars.SG_pillarCROSSb"),
              *((f"RainFX.{n}Red", f"RainFX.{n}Blue") for n in ("Twall", "Twall2", "TStep", "Caution")),
              *((f"CTF.{n}_red", f"CTF.{n}_blue") for n in (
                  "Ancient.Anc", "Ancient.Anc2", "Ancient.Anc3", "DecayedS.Dwall", "DecayedS.w100", "Mine.Irnw2", "Mine.Pw1",
                  "NaliCast.Casw", "NaliCast.Wmbr", "PlayrShp.Pnl1", "PlayrShp.Vwall", "Skaarj.Eps", "Skaarj.Ewl",
                  "SkyCity.Sdav", "SkyCity.Shiw", "SkyCity.ston", "Starship.Wall4", "Starship.Wall5")),
              ("CTF.Crypt.C-rst-128-R", "CTF.Crypt.C-rst-128-B"), ("CTF.Crypt.C-st-128-R", "CTF.Crypt.C-st-128-B"),
              ("CTF.Glass.Tglass_R", "CTF.Glass.Tglass_B"),
              ("Ancient.Base.A_bs3", "Ancient.Base.A_bs6"),  # plain red / blue stone
              *((f"Coret_FX.Walls.A_Wal2{k}", f"Coret_FX.Walls.A_Wal1{k}") for k in ("", "a", "b", "crk", "d", "e", "f")),
              ("Coret_FX.Walls.APanel2", "Coret_FX.Walls.APanel1"), ("Coret_FX.Walls.APanel_b", "Coret_FX.Walls.APanel_a"),
              ("UTcrypt.Light.redxlamp13", "UTcrypt.Light.bluxlamp13"),  # CTF-Rune's lamps
              ("UTtech2.Deco.ralScrn1", "UTtech2.Deco.ralScrn2")]
_SWAP = {a.lower(): b for p in TEAM_PAIRS for a, b in (p, p[::-1])}
# What a theme's roles become in a team's base (red version). emblem = wall panel with the team's symbol.
TEAM_ROLES = {"tech": {"pilaster": "SGTech1.Pillars.SG_pillarCROSSr", "belt": "RainFX.TStepRed", "emblem": "CTF.Starship.Wall4_red"},
              "industrial": {"belt": "RainFX.TStepRed", "emblem": "CTF.DecayedS.Dwall_red"},
              "alien": {"belt": "CTF.Skaarj.Ewl_red", "emblem": "CTF.Skaarj.Eps_red"},
              "ancient": {"belt": "Ancient.Base.A_bs3", "recess": "Ancient.Base.A_bs3", "emblem": "CTF.Ancient.Anc_red"}}
# Ten-map test: the same red stripe round every base made maps look alike. Each map carries its team colour somewhere else.
ACCENTS = {"belt": "belt", "plinth": "plinth", "pillars": "pilaster", "wainscot": "wainscot", "cornice": "cornice", "bays": "recess", "banners": "", "lights": ""}
ACCENT_PART = {"plinth": "plinth", "pillars": "pilasters", "wainscot": "wainscot", "cornice": "cornice", "belt": "belt"}  # wall part that shows it
TEAM_CLOTH = {"tech": "RainFX.TwallRed", "alien": "CTF.Skaarj.Ewl_red", "industrial": "RainFX.TwallRed", "ancient": "Ancient.Base.A_bs3"}


WALL_PANELS = {  # framed pictures on a wall: [texture, glows]
    "tech": {"screen": ["UTtech2.Deco.ralScrn2", True],
               "screen_green": ["UTtech2.Deco.ralScrn3", True],
               "screen_red": ["UTtech2.Deco.ralScrn1", True],
               "controls": ["Mine.Panel.MCONTROL", False],
               "machine": ["SGTech1.Deco.SG_Johnpanel", False],
               "vent": ["SGTech1.Deco.SG_latticeE", False]},
    "industrial": {"gauges": ["RainFX.Spanel", False],
                     "dials": ["Mine.Panel.MDIALS1", False],
                     "monitor": ["Mine.Panel.MSCREEN1", False],
                     "vent": ["DecayedS.Deco.DDuct2", False],
                     "wiring": ["DecayedS.Wall.Wirewal6", False]},
    "alien": {"screen": ["Skaarj.Panel.A_a2", True], "organ": ["Queen.Deco.Qv", False], "vent": ["Skaarj.Deco.E_vent3", False],
              "console": ["Skaarj.Panel.Emipnl", True], "slit": ["Skaarj.Deco.Ehlight1", True]},
    "ancient": {"mask": ["Ancient.Deco.az-1A", False],
                  "disc": ["Ancient.Deco.az-3a", False],
                  "rose_window": ["NaliCast.Window.orn2", True],
                  "stained_glass": ["ShaneChurch.Demwin5", True],  # white; with team= the CTF glass pair
                  "stained_glass_red": ["ShaneChurch.Demwin7", True],  # no blue version: neutral areas only
                  "tracery": ["NaliCast.Deco.arch8", False]},
}
# Which detail belongs to which style. [community] Metal beams, pipes, electronics and synthetic light are industrial / tech;
# torches, heavy blocks and carved stone are temple / castle. Anything not listed fits everywhere.
STYLE_ONLY = {
    **{k: ("ancient", v) for k, v in {
        "torch": "'recessed', 'lamp' or 'strip' lights", "brazier": "'ceiling' lamps", "skull": "'chevrons'",
        "fangs": "'chevrons'", "sunburst": "'chevrons'", "corbel": "'cornice' or 'cant'", "arches": "'bays'"}.items()},
    **{k: ("synthetic", v) for k, v in {
        "recessed": "'torch' or 'diamond' (carved glowing stone, as on Nuance99)", "lamp": "'torch'", "strip": "'torch' or 'diamond'",
        "ceiling lamp": "'brazier'", "pipe": "add_ribs (stone) or a 'truss' ceiling (timber)",
        "grate": "a plate deck / add_low_platform", "glass": "add_wall_panel(kind='stained_glass') or a frame without glass",
        "band": "'bays' or 'arches'"}.items()}}


def fits(T: dict, *features: str) -> None:
    """Refuse detail that doesn't belong to the style, naming what to use instead."""
    fam = "ancient" if T["name"] == "ancient" else "synthetic"
    for f in features:
        if f in STYLE_ONLY and STYLE_ONLY[f][0] != fam:
            raise ValueError(f"'{f}' doesn't fit the {T['name']} style ({'temple / castle: torches, heavy blocks, carved stone, timber' if fam == 'ancient' else 'metal beams, pipes, electronics, lamps'}). "
                             f"Use {STYLE_ONLY[f][1]}")


ANCIENT_PK = ("ancient", "castle", "castle1", "castle3", "nalicast", "egypt", "egyptpan", "egyptian", "utcrypt", "crypt", "crypt2",
              "shanechurch")
TECH_PK = ("sgtech1", "uttech1", "uttech2", "uttech3", "skycity", "arenatex", "coret_fx", "starship", "playrshp")


def map_style(d: MapDoc) -> str:
    """The map's own style: set (new_map / set_map_info), else clear from its default texture, else ''."""
    pk = (d.default_texture or "").split(".")[0].lower()
    return getattr(d, "theme", "") or ("ancient" if pk in ANCIENT_PK else "tech" if pk in TECH_PK else
                                       "industrial" if pk in ("rainfx", "mine", "decayeds", "metalmys", "richrig", "xtortion") else "")


def swap_team_texture(name: str) -> str:
    """The other team's version of a texture (also for names without the group); other textures unchanged."""
    if not isinstance(name, str) or "." not in name:
        return name
    k = name.lower()
    if k in _SWAP:
        return _SWAP[k]
    pk, short = k.split(".")[0], k.split(".")[-1]
    return next((b for a, b in _SWAP.items() if a.split(".")[0] == pk and a.split(".")[-1] == short), name)


def swap_team_textures(p: dict) -> None:
    """Swap red and blue textures in element params (surface textures, not actor properties)."""
    for k in ("texture", "top_texture"):
        if p.get(k):
            p[k] = swap_team_texture(p[k])
    if p.get("face_textures"):
        p["face_textures"] = {k: swap_team_texture(v) for k, v in p["face_textures"].items()}
    for t in p.get("polytex") or []:
        if t.get("texture"):
            t["texture"] = swap_team_texture(t["texture"])


def theme_of(d: MapDoc, theme: str = "", wall: str = "", team: int | None = None) -> dict:
    """Texture roles: named theme, else the map's (new_map / set_map_info), else guessed from its textures."""
    own = map_style(d)
    if theme in THEMES and own and (theme == "ancient") != (own == "ancient"):
        raise ValueError(f"this map's style is '{own}': '{theme}' detail would look out of place. For a map that really mixes "
                         "styles, switch with set_map_info(theme=...) before dressing the other area")
    name = theme or own
    if not name:
        pk = (wall or "").split(".")[0].lower()
        name = "ancient" if pk in ANCIENT_PK else "tech" if pk in TECH_PK else "industrial"
    if name not in THEMES:
        raise ValueError(f"theme must be one of {list(THEMES)}")
    T = {**THEMES[name], **getattr(d, "theme_textures", {}), "name": name}
    if "batter" in T and "wainscot" in getattr(d, "theme_textures", {}) and "batter" not in d.theme_textures:
        T["batter"] = T["wainscot"]  # the theme's own plate looked foreign beside the map's walls
    if team is not None:
        accent, own = getattr(d, "accent", ""), getattr(d, "theme_textures", {})
        roles = dict(TEAM_ROLES[name])
        if accent:  # one place for the colour, the rest stays neutral
            col = own.get("team") or (TEAM_CLOTH[name] if accent in ("wainscot", "bays", "banners") else roles["belt"])
            roles = {"emblem": roles["emblem"], "team": col}
            if ACCENTS[accent]:
                roles[ACCENTS[accent]] = own.get("team") or (TEAM_ROLES[name].get(ACCENTS[accent]) or col)
        if own.get("emblem"):
            roles["emblem"] = own["emblem"]
        T.update({k: swap_team_texture(v) if team else v for k, v in roles.items()})
    return T


# --------------------------------------------------------------------------- brushes from geometry
def solid(polys: list[list], csg: str, texture: str, group: str, **kw) -> tuple:
    """Mesh brush from world-space polygons of one convex solid."""
    pts = [p for q in polys for p in q]
    c = [round(sum(p[i] for p in pts) / len(pts)) for i in range(3)]
    loc = [Poly([tuple(round(p[i] - c[i], 4) for i in range(3)) for p in q]) for q in polys]
    cen = tuple(sum(v[i] for p in loc for v in p.verts) / len(pts) for i in range(3))
    return ("brush", dict(shape="mesh", csg=csg, location=c, texture=texture, group=group,
                          polys=[[list(v) for v in p.verts] for p in orient_outward(loc, cen)], **kw))


def loft(a: list, b: list) -> list[list]:
    """Faces of the solid between two matching outlines (end caps + sides)."""
    n = len(a)
    return [list(a), list(b)] + [[a[i], a[(i + 1) % n], b[(i + 1) % n], b[i]] for i in range(n)]


def slab(poly2d: list, z0: float, z1: float, csg: str, texture: str, group: str, **kw) -> tuple:
    return solid(loft([(x, y, z0) for x, y in poly2d], [(x, y, z1) for x, y in poly2d]), csg, texture, group, **kw)


def box(lo, hi, csg: str, texture: str, group: str, **kw) -> tuple:
    return ("brush", dict(shape="box", csg=csg, location=[(lo[i] + hi[i]) / 2 for i in range(3)],
                          size=[hi[i] - lo[i] for i in range(3)], texture=texture, group=group, **kw))


def fit_scale(height: float, vsize: float) -> float:
    """Power-of-two texture scale that shows a trim texture once over `height` (other scales leave seams)."""
    return 2.0 ** max(-2, min(1, round(math.log2(max(height, 1) / max(vsize, 1)))))


def along(brush: tuple, axis, tex_size, size: float, wrap: bool = False) -> tuple:
    """Run a brush's texture along `axis` (beams, girders, pipes): the generator's world alignment would turn it across
    the undersides of beams along Y. size = height one tile should cover. wrap = continue round a pipe instead of
    starting at each face's edge."""
    p = brush[1]
    c = np.array(p["location"], float)
    if "polys" not in p:  # box -> mesh, so faces can carry a mapping
        x, y, z = (v / 2 for v in p.pop("size"))
        V = [(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z), (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)]
        ps = orient_outward([Poly([V[i] for i in f]) for f in
                             ((0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))], (0, 0, 0))
        p["shape"], p["polys"] = "mesh", [[list(v) for v in q.verts] for q in ps]
    a = np.array(axis, float)
    a /= np.linalg.norm(a)
    k = 1 / fit_scale(size, tex_size(p["texture"])[1])
    p["polytex"], top = [], (p.get("face_textures") or {}).get("top")
    for q in p["polys"]:
        Q = np.array(q, float)
        n = np.cross(Q[1] - Q[0], Q[2] - Q[0])
        n /= np.linalg.norm(n)
        if abs(n @ a) > 0.3 or (top and n[2] > 0.7):  # end caps and walked-on decks keep the world alignment
            p["polytex"].append({"texture": top if top and n[2] > 0.7 else p["texture"]})
            continue
        v = np.cross(n, a)  # U x V along the visible normal = not mirrored
        o = Q[np.argmin(Q @ v)]
        if wrap:
            w = np.ptp(Q @ v)
            o = o - v * w * round(math.degrees(math.atan2(*(n[[i for i in range(3) if abs(a[i]) < 0.5]]))) / 45)
        o = o - a * ((o + c) @ a)  # U from the world origin, so pieces of one beam line up
        p["polytex"].append({"texture": p["texture"], "flags": 0, "origin": o.tolist(), "u": (a * k).tolist(),
                             "v": (v * k).tolist(), "pan": [0, 0]})
    p.pop("face_textures", None)
    p["tex_scale"] = 1 / k
    return brush


# --------------------------------------------------------------------------- rooms and walls
class Wall:
    """One straight wall. Points are at(u, s, z): u along it (centre = 0), s out of the wall into the room."""

    def __init__(self, mid, facing: float, length: float, k0: float = 0.0, k1: float = 0.0):
        r = math.radians(facing)
        self.n = (round(math.cos(r), 9), round(math.sin(r), 9))
        self.a = (-self.n[1], self.n[0])
        self.mid, self.facing, self.length, self.k0, self.k1 = mid, facing, length, k0, k1

    def at(self, u, s, z):
        return (self.mid[0] + u * self.a[0] + s * self.n[0], self.mid[1] + u * self.a[1] + s * self.n[1], z)

    def runs(self, sp: Space, z0: float, z1: float, depth: float, min_len: float = 32,
             floor: float | None = None, behind: float = 3) -> list[tuple[float, float]]:
        """Stretches (u0, u1) where the wall is solid and the space in front of it (depth) is free, z0..z1. floor = the room's
        floor: also nothing to stand on below z0 there, so detail made for head height never ends up beside a stair or ledge. behind = rock needed behind the wall."""
        n = max(1, round(self.length / CELL))
        step = self.length / n
        us = -self.length / 2 + (np.arange(n) + 0.5) * step
        zs = np.unique(np.round(np.append(np.arange(z0 + 2, z1 - 2, 24), z1 - 2), 2))
        sb = [-3.0] + [-float(v) for v in np.linspace(3, behind, max(2, round(behind / 24) + 1))[1:]] * (behind > 3)
        ss = (*sb, 1.0, max(1.5, depth - 1))
        P = np.array([self.at(u, s, z) for u in us for s in ss for z in zs])
        st = sp.state(P).reshape(n, len(ss), len(zs))
        wall = (st[:, 0] != OPEN).all(1)
        ok = (st[:, :len(sb)] != OPEN).all((1, 2)) & (st[:, len(sb):] == OPEN).all((1, 2))
        if floor is not None and z0 - floor > 24:
            lz = np.append(np.arange(floor + 26, z0, 16), z0 - 1)  # low steps (<= 24) don't count
            Q = np.array([self.at(u, s, z) for u in us for s in (depth + 4, depth + 24) for z in lz])
            ok &= (sp.state(Q).reshape(n, -1) == OPEN).all(1)
        out, i = [], 0
        while i < n:
            if ok[i]:
                j = i
                while j + 1 < n and ok[j + 1]:
                    j += 1
                a, b = -self.length / 2 + i * step, -self.length / 2 + (j + 1) * step
                # 8uu short of an opening: an end flush with the jamb is coplanar with the carve (dropped polygons)
                a += 8 if i > 0 and not wall[i - 1] else 0
                b -= 8 if j + 1 < n and not wall[j + 1] else 0
                if b - a >= min_len:
                    out.append((round(a, 4), round(b, 4)))
                i = j
            i += 1
        return out

    def trim(self, u0, u1, section, texture, group, tex_scale=1.0, cut=(0.0, 0.0)) -> tuple:
        """Moulding along the wall: section = [(s, z), ...]; mitred where the run ends in a room corner. cut = slope of the free
        ends (1 = 45 degrees: players dodging along the wall slide past instead of catching on it)."""
        e0 = self.k0 if u0 <= -self.length / 2 + 0.01 else cut[0]
        e1 = self.k1 if u1 >= self.length / 2 - 0.01 else cut[1]
        A = [self.at(u0 + e0 * s, s, z) for s, z in section]
        B = [self.at(u1 - e1 * s, s, z) for s, z in section]
        if all(sum(1 for q in section if abs(q[0] - s) < 0.01) == 2 for s, _ in section):
            # upright faces stay flat on whole units, and neighbours round their shared corner alike: no slivers
            A, B = ([(round(x), round(y), z) for x, y, z in P] for P in (A, B))
        # Semisolid, never non-solid: UE1's rebuild may split the space with a non-solid face before a semisolid's own faces, and
        # the open space on the wrong side of it is then built solid (invisible walls). No closed non-solid brushes in detail.
        return solid(loft(A, B), "semisolid", texture, group, tex_scale=tex_scale)

    def panel(self, outline, s0, s1, csg, texture, group, **kw) -> tuple:
        """Extrude an (u, z) outline out of (s > 0) or into (s < 0) the wall."""
        return solid(loft([self.at(u, s0, z) for u, z in outline], [self.at(u, s1, z) for u, z in outline]),
                     csg, texture, group, **kw)

    def lit_face(self, brush: tuple, texture: str, su: float, sv: float, w: float, h: float, u: float, z: float,
                 s: float, flags: int = PF_UNLIT) -> tuple:
        """Give the brush face lying in the plane s = const the light image, fitted once over w x h, unlit."""
        p = brush[1]
        c = p["location"]
        o = self.at(u + w / 2, s, z + h / 2)  # texture U runs to the viewer's right = against the u axis
        m = {"texture": texture, "flags": flags, "origin": [o[i] - c[i] for i in range(3)],
             "u": [-self.a[0] * su / w, -self.a[1] * su / w, 0.0], "v": [0.0, 0.0, -sv / h], "pan": [0, 0]}
        p["polytex"] = [dict(m) if all(abs((v[0] + c[0] - self.mid[0]) * self.n[0]
                                           + (v[1] + c[1] - self.mid[1]) * self.n[1] - s) < 0.05 for v in q)
                        else {"texture": p["texture"]} for q in p["polys"]]
        return brush

    def trim_face(self, brush: tuple, texture: str, u: float, z: float) -> tuple:
        """One mapping from (u, z) for the front and the sides of a trim strip, so strips that meet show no seam or band step."""
        p = brush[1]
        c, o = p["location"], self.at(u, 0, z)
        m = {"texture": texture, "origin": [o[i] - c[i] for i in range(3)], "pan": [0, 0]}
        a, n, up = [-self.a[0], -self.a[1], 0.0], [self.n[0], self.n[1], 0.0], [0.0, 0.0, -1.0]
        out, mid = [], np.mean([v for q in p["polys"] for v in q], axis=0)
        for q in p["polys"]:
            q = np.array(q, float)
            k = np.cross(q[1] - q[0], q[2] - q[1])
            k = k / np.linalg.norm(k)
            k = k if k @ (q.mean(0) - mid) > 0 else -k  # outward
            uu, vv = (a, n) if abs(k[2]) > .5 else (a, up) if abs(k @ np.array(n)) > .5 else (n, up)
            if np.cross(uu, vv) @ k * (np.cross(a, up) @ np.array(n)) < 0:
                uu = [-x for x in uu]  # not mirrored
            out.append(m | {"u": uu, "v": vv})
        p["polytex"] = out
        return brush


def _walls(o: list) -> list[Wall]:
    """Walls of a counter-clockwise outline (may be concave), with the mitre slopes of their corners."""
    n = len(o)
    dirs = [math.atan2(o[(i + 1) % n][1] - o[i][1], o[(i + 1) % n][0] - o[i][0]) for i in range(n)]
    # corner i lies between edge i-1 and edge i; pieces meeting there are cut along the bisector (negative at outer corners,
    # where the pieces have to reach round)
    k = [math.tan(((dirs[i] - dirs[i - 1]) % (2 * math.pi)) / 2) for i in range(n)]
    return [Wall(((o[i][0] + o[(i + 1) % n][0]) / 2, (o[i][1] + o[(i + 1) % n][1]) / 2), math.degrees(dirs[i]) + 90,
                 math.dist(o[i], o[(i + 1) % n]), k0=k[(i + 1) % n], k1=k[i]) for i in range(n)]  # u runs from b to a


RECESS = ("WallBay", "Alcove")


def _recesses(d: MapDoc, room) -> list[tuple]:
    """(z0, z1, outline) of the vertical-walled carves of shape_walls / add_alcove; walls_at matches them to a wall."""
    out = []
    for e in d.elements:
        if e.kind == "brush" and e.params.get("csg") == "subtract" and str(e.params.get("group", "")).startswith(RECESS):
            loc, polys = d.brush_polys(e)
            V = [add(loc, v) for p in polys for v in p.verts]
            z0, z1 = min(v[2] for v in V), max(v[2] for v in V)
            if any(min(abs(v[2] - z0), abs(v[2] - z1)) > 0.1 for v in V) or z1 <= room.z0 or z0 >= room.z1:
                continue
            out.append((z0, z1, _hull([(round(v[0], 3), round(v[1], 3)) for v in V])))
    return out


class Room:
    """A carved space with vertical walls (box, prism, cylinder): convex outline, floor and ceiling height."""

    def __init__(self, d: MapDoc, eid: int):
        e = d.get(eid)
        if e is None or e.kind != "brush" or e.params.get("csg") != "subtract":
            raise ValueError(f"#{eid} is not a carved room (subtract brush)")
        loc, polys = d.brush_polys(e)
        V = [add(loc, v) for p in polys for v in p.verts]
        self.z0, self.z1 = min(v[2] for v in V), max(v[2] for v in V)
        if any(min(abs(v[2] - self.z0), abs(v[2] - self.z1)) > 0.1 for v in V):
            raise ValueError(f"#{eid} has sloped floors or ceilings: only vertical-walled rooms can be dressed")
        self.id, self.outline = eid, _hull([(round(v[0], 3), round(v[1], 3)) for v in V])
        self.sky = bool(int((e.params.get("face_flags") or {}).get("top", 0)) & 0x80)
        ft = e.params.get("face_textures") or {}
        self.wall_texture = ft.get("sides") or e.params.get("texture") or d.default_texture
        self.walls = _walls(self.outline)
        self.recesses = _recesses(d, self)

    def walls_at(self, za: float, zb: float) -> list[Wall]:
        """The walls as they run between two heights: into and round the bays and alcoves (shape_walls, add_alcove) that are
        open over that whole range."""
        o = self.outline
        path = []
        for i, a in enumerate(o):
            b = o[(i + 1) % len(o)]
            path.append(a)
            L = math.dist(a, b)
            t = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
            here = []
            for r0, r1, pts in self.recesses:
                if r0 > za + 0.5 or r1 < zb - 0.5:
                    continue
                on = [k for k, p in enumerate(pts) if abs((p[0] - a[0]) * t[1] - (p[1] - a[1]) * t[0]) < 1
                      and -1 < (p[0] - a[0]) * t[0] + (p[1] - a[1]) * t[1] < L + 1]
                if len(on) == 2:
                    s = [(pts[k][0] - a[0]) * t[0] + (pts[k][1] - a[1]) * t[1] for k in on]
                    k = on[0] if s[0] < s[1] else on[1]  # counter-clockwise from the mouth's near corner round the back
                    here.append((min(s), [pts[(k + j) % len(pts)] for j in range(len(pts))]))
            for _, q in sorted(here, key=lambda h: h[0]):
                path += q
        clean = [p for i, p in enumerate(path) if math.dist(p, path[i - 1]) > 0.5]
        return _walls(clean) if len(clean) > len(o) else self.walls

    @property
    def height(self):
        return self.z1 - self.z0

    def box(self):
        xs, ys = [p[0] for p in self.outline], [p[1] for p in self.outline]
        return min(xs), min(ys), max(xs), max(ys)

    def clip(self, x0, y0, x1, y1) -> list:
        p = self.outline
        for n, dd in (((1, 0), x0), ((-1, 0), -x1), ((0, 1), y0), ((0, -1), -y1)):
            if len(p) >= 3:
                p = _clip(p, n, dd)
        out = []
        for q in p:
            q = (round(q[0], 3), round(q[1], 3))
            if not out or math.dist(q, out[-1]) > 0.05:
                out.append(q)
        if len(out) > 1 and math.dist(out[0], out[-1]) < 0.05:
            out.pop()
        return out if len(out) >= 3 and abs(flair._area(out)) > 32 else []


# --------------------------------------------------------------------------- walls
def wall_trim(d: MapDoc, room: Room, T: dict, parts: list[str], tex_size, wainscot_height: float = 112,
              spacing: float = 384, columns: dict | None = None) -> list[tuple]:
    """Layered walls (Anvil, Closer): pilasters, plinth, wainscot + belt, cornice. Runs stop at openings and other
    solids. columns = {wall index: [u, ...]} puts pilasters under given beam ends."""
    out: list[tuple] = []
    sp = Space(d)
    z0, z1 = room.z0, room.z1
    if "pilasters" in parts:
        for i, w in enumerate(room.walls):
            if w.length < 256:
                continue
            want = (columns or {}).get(i)
            if want is None:
                n = max(1, round(w.length / spacing) - 1)
                want = [w.length * (k + 1) / (n + 1) - w.length / 2 for k in range(n)]
            step = w.length / max(1, round(w.length / CELL))
            free = w.runs(sp, z0, z1, 24, 96)
            for u in want:
                u = round((u + w.length / 2) / step) * step - w.length / 2
                if not any(a + 44 <= u <= b - 44 for a, b in free):
                    continue
                if T["name"] == "ancient":  # heavy blocks, laid wide and narrow in turn
                    n, h = max(2, round((z1 - z0) / 64)), 0
                    zs = [z0 + round((z1 - z0) * v / n / 8) * 8 for v in range(n)] + [z1]
                    for v in range(n):
                        dw, dp = (0, 16) if v % 2 == 0 else (-8, 12)
                        sec = [(u - 40 - dw, 0), (u + 40 + dw, 0), (u + 40 + dw - dp, dp), (u - 40 - dw + dp, dp)]
                        out.append(solid(loft([w.at(a, s, zs[v]) for a, s in sec], [w.at(a, s, zs[v + 1]) for a, s in sec]),
                                         "semisolid", T["pilaster"] if v % 2 else T["relief"], "DetailPilaster"))
                    continue
                sec = [(u - 40, 0), (u + 40, 0), (u + 24, 16), (u - 24, 16)]  # 45 deg flanks: players slide past
                out.append(along(solid(loft([w.at(a, s, z0) for a, s in sec], [w.at(a, s, z1) for a, s in sec]),
                                       "semisolid", T["pilaster"], "DetailPilaster"), (0, 0, 1), tex_size, 48))
    if "buttresses" in parts:  # tall, long walls: piers that stand well out of the wall, wide at the foot (CTF-Aerie: big plain walls)
        for w in room.walls:
            if w.length < 384 or z1 - z0 < 256:
                continue
            n = max(1, round(w.length / max(spacing, 320)) - 1)
            free = w.runs(sp, z0, z1, 72, 192)
            for k in range(n):
                u = round((w.length * (k + 1) / (n + 1)) / 8) * 8 - w.length / 2
                if not any(a + 88 <= u <= b - 88 for a, b in free):
                    continue
                zt, foot = z1 if room.height <= 512 and not room.sky else z0 + round(min(z1 - z0 - 32, 448) / 16) * 16, 56
                lo = [(u - 80, 0), (u + 80, 0), (u + 24, foot), (u - 24, foot)]  # flanks of 45 deg: players slide past
                hi = [(u - 80, 0), (u + 80, 0), (u + 56, 24), (u - 56, 24)]
                zm = z0 + round((zt - z0) * .55 / 16) * 16
                # one solid per stretch: upright, then leaning back to the wall
                top = [(u - 80, 0), (u + 80, 0), (u + 80 - 8, 8), (u - 80 + 8, 8)]
                out.append(solid(loft([w.at(a, s, z0) for a, s in lo], [w.at(a, s, zm) for a, s in lo]), "semisolid", T["relief"], "DetailButtress"))
                out.append(solid(loft([w.at(a, s, zm) for a, s in lo], [w.at(a, s, zt) for a, s in (hi if zt >= z1 else top)]), "semisolid", T["pilaster"], "DetailButtress"))
    if out:
        sp = _space_with(d, out)
    if "panels" in parts:  # raised plates in a second material between the piers, bevelled all round
        got = []
        lo_, hi_ = z0 + wainscot_height + 48, min(z1 - 64, z0 + wainscot_height + 48 + 288)
        if hi_ - lo_ >= 80:
            for w in room.walls:
                for a, b in w.runs(sp, lo_ - 8, hi_ + 8, 24, 176, floor=z0):
                    L = b - a - 48
                    n = max(1, round(L / 288))
                    for i in range(n):
                        u0, u1 = (round((a + 24 + L * (i + t) / n + s) / 8) * 8 for t, s in ((0, 12 * (i > 0)), (1, -12 * (i < n - 1))))
                        if u1 - u0 < 96:
                            continue
                        P0 = [(u0, lo_), (u1, lo_), (u1, hi_), (u0, hi_)]
                        P1 = [(u0 + 16, lo_ + 16), (u1 - 16, lo_ + 16), (u1 - 16, hi_ - 16), (u0 + 16, hi_ - 16)]
                        got.append(solid(loft([w.at(u, 0, z) for u, z in P0], [w.at(u, 16, z) for u, z in P1]), "semisolid", T["recess"], "DetailPlate"))
        out += got
        if got:
            sp = _space_with(d, out)

    def band(za, zb, depth, tex, group, bevel_top=False, bevel_bottom=False, scale=None, sec=None, own=False):
        h = zb - za
        sec = sec or [(0, za), (depth, za), (depth, zb), (0, zb)]
        if bevel_top:  # steeper than 45 deg: nobody can stand on it
            sec = [(0, za), (depth, za), (depth, zb - 2 * depth), (0, zb)]
        if bevel_bottom:
            sec = [(0, za), (depth, za + depth), (depth, zb), (0, zb)]
        W = room.walls if own else room.walls_at(za, zb)  # own = the room's outline only, not round bays and alcoves
        runs = [w.runs(sp, za, zb, depth if own else min(depth, 24), 96 if own else 24, floor=z0) for w in W]
        n = len(W)

        def stub(i, a, b):  # under 64 long, and what it is mitred onto as well: a sliver on a corner between two openings
            if b - a >= 64:
                return False
            L = W[i].length / 2
            near = [q for q in runs[i - 1] if b >= L - 0.01 and q[0] <= 0.01 - W[i - 1].length / 2]
            near += [q for q in runs[(i + 1) % n] if a <= 0.01 - L and q[1] >= W[(i + 1) % n].length / 2 - 0.01]
            return all(q[1] - q[0] < 64 for q in near)
        keep = [[q for q in runs[i] if own or not stub(i, *q)] for i in range(n)]  # CTF-Cenote-v2: UE1 lost the floor beside such a sliver
        runs = keep
        for i, w in enumerate(W):
            for a, b in runs[i]:
                # at a room corner the trim is mitred onto the next wall's; if that wall has an opening right there,
                # stop short, or the mitre's tip would stick into the opening (and into a fake stair ramp)
                if b >= w.length / 2 - 0.01 and not any(q[0] <= 0.01 - W[i - 1].length / 2 for q in runs[i - 1]):
                    b -= 16
                    # (its end is bevelled below like every free end)
                if a <= 0.01 - w.length / 2 and not any(q[1] >= W[(i + 1) % n].length / 2 - 0.01 for q in runs[(i + 1) % n]):
                    a += 16
                if b - a < 16:
                    continue
                if group == "DetailBelt" and b - a < 96 and max(-a, b) < w.length / 2 - 0.01:
                    continue  # no lone fragments between broken bricks, niches and columns
                if depth >= 24 and not own:  # CTF-Voltaic-v2: butted against a flat panel frame, UE1 lost the frame's front
                    a, b = (u - sg * 16 if _against_solid(sp, w, u, sg, 8, (za + zb) / 2) and not _against_solid(sp, w, u, sg, depth, (za + zb) / 2)
                            else u for u, sg in ((a, -1), (b, 1)))
                cut = tuple(0.0 if _against_solid(sp, w, u, sg, depth, (za + zb) / 2) else 1.0 for u, sg in ((a, -1), (b, 1)))
                if b - a < sum(cut) * depth + (128 if depth >= 24 and not own else 8):
                    continue  # both slanted ends would cross each other, or leave a lone wedge
                out.append(w.trim(a, b, sec, tex, group, scale or fit_scale(h, tex_size(tex)[1]), cut))
    H = room.height
    if {"cant", "corbel"} & set(parts) and _has_band(d, room):  # the recessed band already shapes the wall top
        parts = [p for p in parts if p not in ("cant", "corbel")] + ["cornice"]
    if "batter" in parts:  # leaning base (Iztac, Acrony, Command): 24 deep, 4 at the top, so a player's eye never gets inside it
        h = min(176, max(96, round(H * 0.4 / 16) * 16))
        band(z0, z0 + h, 24, T.get("batter", T["wainscot"]), "DetailBatter", scale=1.0, sec=[(0, z0), (24, z0), (4, z0 + h), (0, z0 + h)])
        parts = [p for p in parts if p not in ("plinth", "wainscot", "belt")]
    if H >= 320 and not room.sky and ("corbel" in parts or "cant" in parts):
        if "corbel" in parts:  # courses stepping out under the ceiling
            for n, dep in enumerate((16, 32, 48)):
                band(z1 - 96 + 32 * n, z1 - 64 + 32 * n, dep, T["trim"] if n == 1 else T["relief"], "DetailCorbel", own=True)
        else:  # sloped wall top, like an attic or a vault (Nuance99, Acrony)
            band(z1 - 128, z1, 96, T["ceiling"], "DetailCant", scale=1.0, sec=[(0, z1 - 128), (96, z1), (0, z1)], own=True)
        parts = [p for p in parts if p != "cornice"]
    low = z0
    if "plinth" in parts:
        band(z0, z0 + 16, 12 if "wainscot" in parts else 8, T["plinth"], "DetailPlinth")
        low = z0 + 16
    if "wainscot" in parts and room.height >= wainscot_height + 128:
        top = z0 + wainscot_height
        band(low, top, 8, T["wainscot"], "DetailWainscot", scale=1.0)
        band(top, top + 32, 12, T.get("belt", T["trim"]), "DetailBelt", bevel_top=True)
    elif "belt" in parts and room.height >= 288:
        band(z0 + wainscot_height, z0 + wainscot_height + 32, 8, T.get("belt", T["trim"]), "DetailBelt", bevel_top=True)
    if "cornice" in parts and room.height >= 192 and not room.sky:
        band(z1 - 32, z1, 16, T.get("cornice", T["trim"]), "DetailCornice", bevel_bottom=True)
    return out


def _has_band(d: MapDoc, room: Room) -> bool:
    x0, y0, x1, y1 = room.box()
    return any(e.kind == "brush" and e.params.get("group") == "WallBand" and room.z0 < e.params["location"][2] < room.z1
               and x0 - 100 < e.params["location"][0] < x1 + 100 and y0 - 100 < e.params["location"][1] < y1 + 100 for e in d.elements)


def _against_solid(sp: Space, w: Wall, u: float, sg: int, depth: float, z: float) -> bool:
    """Does a trim end at u butt against something (a pilaster, a column) instead of ending free?"""
    return bool((sp.state(np.array([w.at(u + sg * 5, depth / 2, z)])) != OPEN).any())


def _space_with(d: MapDoc, extra: list[tuple]) -> Space:
    """CSG sampler of the map plus pieces that aren't added yet."""
    t = MapDoc()
    t.elements, t.next_id, t.default_texture = list(d.elements), d.next_id, d.default_texture
    for k, p in extra:
        if k == "brush":
            t.add(k, **p)
    return Space(t)


# --------------------------------------------------------------------------- wall shapes
PATTERNS = ("bays", "arches", "niches", "band", "mixed")


def _unit(w: Wall) -> float:
    """Step along a wall that keeps vertices on the 8uu grid (0 = odd angle: leave such walls alone)."""
    a = w.facing % 90
    if min(a, 90 - a) < 0.01:
        return 8.0
    return 8 * math.sqrt(2) if abs(a - 45) < 0.01 else 0.0


def shape_walls(d: MapDoc, room: Room, pattern: str, depth: float, bay: float, pier: float, top: float | None,
                seed: int, only: list[int] | None = None, texture: str = "", team: int | None = None) -> tuple[list[tuple], list[tuple]]:
    """Carve depth into a room's flat walls. Measured on the pool: recesses 32-128 deep (median 64), wall pieces 64-256 wide,
    two thirds of the wall pieces offset from a neighbour. Only where there is rock behind, clear of openings, stairs and
    cover. Returns (carves, niche spots [(Wall at the back, u, z)] for lights)."""
    if pattern not in PATTERNS:
        raise ValueError(f"pattern must be one of {PATTERNS}")
    rng = random.Random(seed)
    sp, H = Space(d), room.height
    base = d.get(room.id).params
    ft = {k: v for k, v in (base.get("face_textures") or {}).items()}
    T = theme_of(d, "", room.wall_texture, team)
    fits(T, pattern)
    if texture == "auto":  # another material makes the depth readable; arches and niches stay in the wall's own stone
        texture = T["recess"] if pattern in ("bays", "mixed", "band") else ""
    kw = dict(face_textures={**ft, **({"sides": texture} if texture else {})})
    tex = base.get("texture") or ""
    header = 64 if H >= 288 else 48
    zt = room.z0 + top if top else min(room.z1 - header, room.z0 + max(192, round(H * 0.72 / 16) * 16))
    if zt > room.z1 - 32 or zt - room.z0 < 128:
        raise ValueError(f"#{room.id}: the recesses need 128+ of height and a 32+ header under the ceiling (top={zt - room.z0:.0f})")
    out, spots = [], []
    for i, w in enumerate(room.walls):
        g = _unit(w)
        if not g or (only and i not in only):
            continue
        q = lambda v: round(v / g) * g  # noqa: E731
        dep = max(g, q(depth))
        z0 = room.z0 + (64 if pattern == "niches" else round(H * 0.45 / 16) * 16 if pattern == "band" else 0)
        z1 = min(z0 + 144, room.z1 - 48) if pattern == "niches" else room.z1 - header if pattern == "band" else zt
        if z1 - z0 < 80:
            continue
        for a, b in w.runs(sp, z0, z1, 40, 128 + 2 * pier, floor=room.z0, behind=dep + 24):
            a, b = a + w.length / 2, b + w.length / 2  # from the wall's end, which is on the grid
            a, b = math.ceil(a / g - 0.01) * g + q(pier), math.floor(b / g + 0.01) * g - q(pier)
            L = b - a
            if L < 96:
                continue
            if pattern == "band":
                u0, u1, zs = a - w.length / 2, b - w.length / 2, z0 + 1.5 * dep
                sec = [(0, z0), (-dep, zs), (-dep, z1), (0, z1)]  # sill too steep to stand on
                out.append(solid(loft([w.at(u0 - s, s, z) for s, z in sec], [w.at(u1 + s, s, z) for s, z in sec]),
                                 "subtract", tex, "WallBand", **kw))
                continue
            size = 96 if pattern == "niches" else bay
            gap = max(q(pier), g) if pattern != "niches" else max(q(160), g)
            n = max(1, round((L + gap) / (size + gap)))
            if (L - gap * (n - 1)) / n < 96:
                n = max(1, n - 1)
            free = L - gap * (n - 1)
            share = [1.0] * n
            if pattern == "mixed":
                share = [rng.choice((0.6, 1.0, 1.6)) for _ in range(n)]
            elif n >= 3 and n % 2 and pattern != "niches":
                share[n // 2] = 1.5  # a wider middle bay gives the wall a rhythm
            wd = [96.0 if pattern == "niches" else free * v / sum(share) for v in share]
            gap2 = (L - sum(wd)) / (n - 1) if n > 1 else 0
            p = a if n > 1 or pattern != "niches" else a + (L - wd[0]) / 2
            for k in range(n):
                u0, u1 = q(p) - w.length / 2, q(p + wd[k]) - w.length / 2
                p += wd[k] + gap2
                if u1 - u0 < 88:
                    continue
                dk, zk = dep, z1
                if pattern == "mixed":
                    dk = max(g, q(depth * rng.choice((0.5, 1.0, 1.0))))
                    zk = z1 - rng.choice((0, 0, 48, 96)) if z1 - room.z0 >= 288 else z1
                if pattern in ("bays", "mixed"):  # splayed sides: players dodging along the wall slide out again
                    f = min(dk, q((u1 - u0) / 4))
                    P = [w.at(u0, 0, 0)[:2], w.at(u0 + f, -dk, 0)[:2], w.at(u1 - f, -dk, 0)[:2], w.at(u1, 0, 0)[:2]]
                    out.append(slab([(round(x), round(y)) for x, y in P], z0, zk, "subtract", tex, "WallBay", **kw))
                else:  # arch or niche: cut-off upper corners, straight sides
                    c = min(48, (u1 - u0) / 4 // 8 * 8 if g == 8 else 32)
                    dk = min(dep, 4 * g) if pattern == "arches" else dep
                    P = [(u0, z0), (u1, z0), (u1, z1 - c), (u1 - c, z1), (u0 + c, z1), (u0, z1 - c)]
                    out.append(w.panel(P, 0, -dk, "subtract", tex, "WallArch" if pattern == "arches" else "WallNiche", **kw))
                    if pattern == "niches":
                        spots.append((Wall(w.at(0, -dk, 0)[:2], w.facing, w.length), (u0 + u1) / 2, (z0 + z1) / 2))
    return out, spots


ALCOVES = ("octagon", "box", "round", "wedge")


def alcove(d: MapDoc, room: Room, at, width: float, depth: float, height: float, shape: str, sill: float,
           texture: str = "") -> list[tuple]:
    """Extra space growing out of one wall: turns a plain room into a compound one (Iztac's end bays, Nuance99's
    half-octagons, Duku's curves)."""
    if shape not in ALCOVES:
        raise ValueError(f"shape must be one of {ALCOVES}")
    w = min(room.walls, key=lambda w: abs((at[0] - w.mid[0]) * w.n[0] + (at[1] - w.mid[1]) * w.n[1])
            + max(0, abs((at[0] - w.mid[0]) * w.a[0] + (at[1] - w.mid[1]) * w.a[1]) - w.length / 2))
    g = _unit(w)
    if not g:
        raise ValueError("alcoves need a wall along an axis or at 45 degrees")
    q = lambda v: round(v / g) * g  # noqa: E731
    u = (at[0] - w.mid[0]) * w.a[0] + (at[1] - w.mid[1]) * w.a[1] + w.length / 2
    u0 = q(u - width / 2) - w.length / 2
    u1, dep = u0 + q(width), q(depth)
    z0, z1 = room.z0 + sill, room.z0 + sill + height
    if u0 < 16 - w.length / 2 or u1 > w.length / 2 - 16:
        raise ValueError(f"the alcove must stay 16+ inside the wall's ends (wall length {w.length:.0f})")
    if z1 > room.z1 - 16 and abs(z1 - room.z1) > 0.1:
        raise ValueError(f"make the alcove as high as the room ({room.height:.0f}) or at least 16 lower")
    if not any(a <= u0 + 8 and b >= u1 - 8 for a, b in w.runs(Space(d), z0, z1, 32, 64, floor=None, behind=dep + 24)):
        raise ValueError("the wall is not free there, or there is no solid rock behind it (alcove depth + 24)")
    W = u1 - u0
    if shape == "box":
        P = [(u0, 0), (u0, -dep), (u1, -dep), (u1, 0)]
    elif shape == "octagon":
        c = min(q(W * 0.3), dep)
        P = [(u0, 0), (u0, c - dep), (u0 + c, -dep), (u1 - c, -dep), (u1, c - dep), (u1, 0)] if dep > c else \
            [(u0, 0), (u0 + c, -dep), (u1 - c, -dep), (u1, 0)]
    elif shape == "wedge":
        P = [(u0, 0), ((u0 + u1) / 2, -dep), (u1, 0)]
    else:
        P = [(u0 + W / 2 * (1 - math.cos(math.pi * k / 8)), -dep * math.sin(math.pi * k / 8)) for k in range(9)]
    pts = [tuple(round(v) for v in w.at(a, s, 0)[:2]) for a, s in P]
    base = d.get(room.id).params
    ft = {**(base.get("face_textures") or {}), **({"sides": texture} if texture else {})}
    return [slab(pts, z0, z1, "subtract", base.get("texture") or "", "Alcove", face_textures=ft)]


# --------------------------------------------------------------------------- ceilings
CEILINGS = ("beams", "grid", "coffers", "truss")


def ceiling(d: MapDoc, room: Room, T: dict, style: str, tex_size, spacing: float = 256, width: float = 32,
            drop: float = 32, recess: float = 32, lights: bool = True, brightness: int = 160,
            hue: int = 32, saturation: int = 200, team: int | None = None) -> tuple[list[tuple], dict]:
    """Structured ceiling: parallel beams, a beam grid, coffers (grid + recessed cells, some with a light panel) or
    a truss (beams with diagonal braces to the walls). Returns (elements, {"axis", "lines"})."""
    if style not in CEILINGS:
        raise ValueError(f"ceiling style must be one of {CEILINGS}")
    if room.sky:
        raise ValueError(f"#{room.id} has a sky ceiling: no beams under open sky")
    if room.height - drop < 176:
        raise ValueError(f"#{room.id} is {room.height:.0f} high: beams {drop:.0f} deep leave less than 176 clear")
    sp = Space(d)
    x0, y0, x1, y1 = room.box()
    ax = 0 if x1 - x0 <= y1 - y0 else 1  # main beams span the short way
    lo, hi = ((x0, y0), (x1, y1))
    cross = 1 - ax

    def lines(k):
        n = max(1, round((hi[k] - lo[k]) / spacing))
        pitch = (hi[k] - lo[k]) / n
        return [round((lo[k] + pitch * i) / 8) * 8 for i in range(1, n)] or [round((lo[k] + hi[k]) / 16) * 8]
    main = lines(cross)
    out: list[tuple] = []
    zt, zb = room.z1, room.z1 - drop

    def beam(k, c, a, b, zlow):
        """Beam along axis k at cross position c from a to b, split where something is in the way."""
        def rect(p, q):
            r = [0, 0, 0, 0]
            r[k], r[k + 2], r[1 - k], r[3 - k] = p, q, c - width / 2, c + width / 2
            return room.clip(*r)
        n = max(1, round((b - a) / 16))
        st = (b - a) / n
        cs = a + (np.arange(n) + 0.5) * st
        P = []
        for t in cs:
            for off, z in ((0, (zt + zlow) / 2), (width / 2 - 2, zlow + 2), (2 - width / 2, zlow + 2), (0, zt + 4), (0, zt - 1)):
                q = [0.0, 0.0, z]
                q[k], q[1 - k] = t, c + off
                P.append(q)
        s = sp.state(np.array(P)).reshape(n, 5)
        # at a slanted end wall the outer edges are already rock while the middle is open: the outline clips there
        ok = s[:, 0] == OPEN
        blocked = ok & ((s[:, 1] == 2) | (s[:, 2] == 2) | (s[:, 4] == 2))
        ok &= ~blocked
        made = []
        i = 0
        while i < n:
            if ok[i]:
                j = i
                while j + 1 < n and ok[j + 1]:
                    j += 1
                p = rect(a + i * st, a + (j + 1) * st)
                if p:  # at an alcove as high as the room the end would lie flush in its mouth: run 8 past it
                    for end, sg in ((min(v[k] for v in p), -1), (max(v[k] for v in p), 1)):
                        Q = [[0.0, 0.0, zlow + 4] for _ in range(2)]
                        for q_, off in zip(Q, (width / 2 - 2, 2 - width / 2)):
                            q_[k], q_[1 - k] = end + sg * 4, c + off
                        if (i == 0 if sg < 0 else j == n - 1) and (sp.state(np.array(Q)) == OPEN).any():
                            p = [tuple(v[m] + sg * 8 * (m == k and abs(v[k] - end) < 0.1) for m in range(2)) for v in p]
                if p and (j + 1 - i) * st >= 48 and (s[i:j + 1, 3] != OPEN).mean() >= 0.5:
                    made.append(along(slab(p, zlow, zt, "semisolid", T["beam"], "DetailBeam"),
                                      (1, 0, 0) if k == 0 else (0, 1, 0), tex_size, drop))
                i = j
            i += 1
        return made
    for c in main:
        got = beam(ax, c, lo[ax], hi[ax], zb)
        out += got
        if style == "truss" and got:
            out += _braces(room, sp, T, ax, c, width, zb, min(96, (room.height - drop) / 3), tex_size)
    edges = [lo[cross]] + [v for c in main for v in (c - width / 2, c + width / 2)] + [hi[cross]]
    second = lines(ax) if style in ("grid", "coffers") else []
    for c in second:
        for i in range(0, len(edges), 2):
            if edges[i + 1] - edges[i] >= 48:
                out += beam(cross, c, edges[i], edges[i + 1], zt - drop * 0.75)
    if style == "coffers" or lights:
        e2 = [lo[ax]] + [v for c in second for v in (c - width / 2, c + width / 2)] + [hi[ax]]
        tex, lw, lh = T["ceiling_light"]
        cells = [(i, j) for i in range(0, len(edges), 2) for j in range(0, len(e2), 2)]
        for i, j in cells:
            r = [0, 0, 0, 0]
            r[cross], r[cross + 2], r[ax], r[ax + 2] = edges[i], edges[i + 1], e2[j], e2[j + 1]
            m = 16
            r = [r[0] + m, r[1] + m, r[2] - m, r[3] - m]
            if r[2] - r[0] < 80 or r[3] - r[1] < 80:
                continue
            top = zt
            cell = room.clip(*r)
            if not cell:
                continue
            if style == "coffers":
                G = [(x, y, z) for x in np.linspace(r[0] - 12, r[2] + 12, 7) for y in np.linspace(r[1] - 12, r[3] + 12, 7)
                     for z in (zt + 4, zt + recess / 2, zt + recess + 12)]
                whole = abs(flair._area(cell)) > 0.98 * (r[2] - r[0]) * (r[3] - r[1])
                if whole and (sp.state(np.array(G)) != OPEN).all():
                    out.append(box((r[0], r[1], zt - 0), (r[2], r[3], zt + recess), "subtract", T["ceiling"], "DetailCoffer",
                                   face_textures={"sides": T["trim"]}, tex_scale=1.0))
                    top = zt + recess
            if lights and (i // 2 + j // 2) % 2 == 0:
                cx, cy = round((r[0] + r[2]) / 2), round((r[1] + r[3]) / 2)
                spots = [(cx, cy)]
                if style in ("beams", "truss"):  # long bays: a row of fixtures
                    L = r[ax + 2] - r[ax]
                    k = max(1, round(L / 512))
                    spots = []
                    for q in range(k):
                        s_ = [cx, cy]
                        s_[ax] = round(r[ax] + L * (q + 0.5) / k)
                        spots.append(tuple(s_))
                a, b = (lw, lh) if (r[2] - r[0] < r[3] - r[1]) == (lw < lh) else (lh, lw)
                for x, y in spots:
                    fp = [(x + p, y + q) for p in (-a / 2, 0, a / 2) for q in (-b / 2, 0, b / 2)]
                    chk = sp.state(np.array([(*p, zt - 4) for p in fp] + [(*p, top + 6) for p in fp]))
                    if (chk[:9] == OPEN).all() and (chk[9:] != OPEN).all():
                        out += ceiling_light((x, y), top, a, b, T, tex_size, brightness, hue, saturation, team, room.z0)
    return out, {"axis": ax, "lines": main}


def _braces(room, sp, T, ax, c, width, zb, size, tex_size) -> list[tuple]:
    """Diagonal struts from the wall up to a beam, at both ends that meet the wall square (Acrony, Closer)."""
    out = []
    t = width * 0.75
    for w in room.walls:
        if abs(w.n[ax]) < 0.999:
            continue
        u = (c - w.mid[1 - ax]) * w.a[1 - ax]
        if abs(u) > w.length / 2 - width:
            continue
        P = np.array([w.at(u + o, s, z) for o in (-width / 2 + 2, width / 2 - 2)
                      for s, z in ((-3, zb - size - t), (-3, zb - 8), (4, zb - size - t), (size / 2, zb - size / 2 - 8),
                                   (size + t - 4, zb - 4))])
        s = sp.state(P).reshape(2, 5)
        if (s[:, :2] == OPEN).any() or (s[:, 2:] != OPEN).any():
            continue
        sec = [(0, zb - size - t), (size + t, zb), (size, zb), (0, zb - size)]
        out.append(along(solid(loft([w.at(u - width / 2 + 4, q, z) for q, z in sec],
                                    [w.at(u + width / 2 - 4, q, z) for q, z in sec]), "semisolid", T["beam"], "DetailBrace"),
                         (w.n[0], w.n[1], 1), tex_size, t))
    return out


# --------------------------------------------------------------------------- lights with a visible source
def light(at, brightness, radius, hue, saturation, team=None) -> tuple:
    p = dict(location=[round(v) for v in at], brightness=int(brightness), radius=int(radius), hue=int(hue),
             saturation=int(saturation))
    if team is not None:  # mirror_map recolours these for the other team
        p.update(team=int(team), hue=TEAM_LIGHT[team][0], saturation=TEAM_LIGHT[team][1], team_light=True)
    return ("light", p)


def ceiling_light(xy, z, w, h, T, tex_size, brightness=160, hue=32, saturation=200, team=None, floor=None) -> list[tuple]:
    """Lamp housing under a ceiling with a glowing underside, and its light; a hanging brazier in temples and castles."""
    if T["name"] == "ancient":
        return brazier(xy, z, T, tex_size, brightness, 24, 110, team, floor)
    tex = T["ceiling_light"][0]
    b = solid(loft([(xy[0] + a, xy[1] + c, z - 8) for a, c in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))],
                   [(xy[0] + a, xy[1] + c, z) for a, c in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))]),
              "semisolid", T["bracket"], "DetailLamp")
    p = b[1]
    su, sv = tex_size(tex)
    turned = (su > sv) != (w > h) and su != sv
    o = [xy[0] - w / 2 - p["location"][0], xy[1] - h / 2 - p["location"][1], z - 8 - p["location"][2]]
    # one image over the panel; turned by 90 degrees when the panel lies the other way
    U, V = ([0.0, su / h, 0.0], [sv / w, 0.0, 0.0]) if turned else ([su / w, 0.0, 0.0], [0.0, sv / h, 0.0])
    m = {"texture": tex, "flags": PF_UNLIT, "origin": o, "u": U, "v": V, "pan": [0, 0]}
    low = min(v[2] for q in p["polys"] for v in q)
    p["polytex"] = [dict(m) if all(abs(v[2] - low) < 0.05 for v in q) else {"texture": T["bracket"]} for q in p["polys"]]
    return [b, light((xy[0], xy[1], z - 40), brightness, 28, hue, saturation, team)]


def emblem(w: Wall, u: float, z: float, size: float, T: dict, tex_size, team: int, brightness: int = 110) -> list[tuple]:
    """Framed wall panel with the team's symbol and a coloured light on it."""
    h, f, tex = size / 2, 8, T["emblem"]
    sq = lambda a, b, c, d_: [(u + a, z + c), (u + b, z + c), (u + b, z + d_), (u + a, z + d_)]  # noqa: E731
    b = w.panel(sq(-h, h, -h, h), 0, 4, "semisolid", T["bracket"], "DetailEmblem")
    out = [w.lit_face(b, tex, *tex_size(tex), size, size, u, z, 4, flags=0)]
    for r in (sq(-h - f, -h, -h, h), sq(h, h + f, -h, h), sq(-h - f, h + f, h, h + f), sq(-h - f, h + f, -h - f, -h)):
        out.append(w.trim_face(w.panel(r, 0, 8, "semisolid", T["trim"], "DetailEmblem"), T["trim"], u, z))
    return out + [light(w.at(u, 64, z), brightness, 12, 0, 0, team)]


def banner(w: Wall, u: float, z1: float, T: dict, team: int, width: float = 72, tall: float = 176) -> list[tuple]:
    """Cloth in the team's colour hanging from a rod, cut to a point at the bottom."""
    h = width / 2
    return [w.panel([(u - h, z1), (u - h, z1 - tall + h), (u, z1 - tall), (u + h, z1 - tall + h), (u + h, z1)], 0, 4, "semisolid", T["team"], "DetailBanner", tex_scale=1.0),
            w.panel([(u - h - 8, z1), (u + h + 8, z1), (u + h + 8, z1 + 8), (u - h - 8, z1 + 8)], 0, 12, "semisolid", T["trim"], "DetailBanner"),
            light(w.at(u, 72, z1 - tall / 2), 110, 14, 0, 0, team)]


def flame(c, T, tex_size, tall: float = 56) -> list[tuple]:
    """Animated fire standing on c: a camera-facing sprite actor, no brush (fire sheets in the BSP cost invisible walls)."""
    return [("actor", {"class": "Light", "package": FLAME.split(".")[0], "group": "DetailFlame",
                       "location": [round(c[0]), round(c[1]), round(c[2] + tall / 2)],
                       "props": {"bHidden": "False", "bUnlit": "True", "LightType": "LT_None", "Style": "STY_Translucent",
                                 "DrawType": "DT_Sprite", "Texture": f"FireTexture'{FLAME}'",
                                 "DrawScale": f"{tall / tex_size(FLAME)[1]:.6f}"}})]


def brazier(xy, z, T, tex_size, brightness=160, hue=24, saturation=110, team=None, floor: float | None = None) -> list[tuple]:
    """Iron fire bowl hanging on a rod: the temple / castle ceiling light. Its bottom stays at least 176 above the floor."""
    drop = 88 if floor is None else max(72, min(120, (z - floor) * 0.25))
    if floor is not None and z - drop - 16 - floor < 176:
        return []
    x, y, b = xy[0], xy[1], round(z - drop)
    oct_ = lambda R: [(x + round(R * math.cos(math.pi * (k + .5) / 4)), y + round(R * math.sin(math.pi * (k + .5) / 4))) for k in range(8)]  # noqa: E731
    iron = "Mine.Base.Rust2"
    out = [solid(loft([(*p, b - 16) for p in oct_(10)], [(*p, b) for p in oct_(24)]), "semisolid", iron, "DetailFixture")]
    for sx in (1, -1):  # two rods from the rim up, 2 short of the ceiling: touching it would cut its polygons into slivers
        out.append(box([x + 20 * sx - 2, y - 2, b], [x + 20 * sx + 2, y + 2, z - 2], "semisolid", iron, "DetailFixture"))
    return out + flame((x, y, b - 4), T, tex_size, 56) + [light((x, y, b + 24), brightness, 30, hue, saturation, team)]


def marker(xy, z, height: float, T: dict, tex_size, team=None) -> list[tuple]:
    """Tall post that marks a flag stage from afar: a tapered stone pylon with a fire (temple / castle) or a light mast (tech; Command)."""
    x, y, g = xy[0], xy[1], "DetailMarker"
    sq = lambda r, h: [(x - r, y - r, h), (x + r, y - r, h), (x + r, y + r, h), (x - r, y + r, h)]  # noqa: E731
    top = z + height
    if T["name"] == "ancient":
        out = [solid(loft(sq(28, z), sq(28, z + 16)), "semisolid", T["trim"], g), solid(loft(sq(24, z + 16), sq(16, top - 16)), "semisolid", T["relief"], g),
               solid(loft(sq(16, top - 16), sq(28, top)), "semisolid", T["trim"], g)]
        return out + flame((x, y, top - 4), T, tex_size, 72) + [light((x, y, top + 32), 190, 24, 24, 110, team)]
    tex, w, h = T["ceiling_light"]
    return [solid(loft(sq(24, z), sq(16, z + 32)), "semisolid", T["bracket"], g), box([x - 8, y - 8, z + 32], [x + 8, y + 8, top - 40], "semisolid", T["beam"], g),
            box([x - 20, y - 20, top - 40], [x + 20, y + 20, top], "semisolid", tex, g, face_flags={"sides": PF_UNLIT}, face_textures={"top": T["bracket"], "bottom": T["bracket"]},
                tex_scale=round(40 / max(w, h), 4)), light((x, y, top + 24), 190, 24, 150, 60, team)]


# Fluids to look at: surface texture, fall texture, looping sound, light hue / saturation. [data] Command's slime hums with aslime2,
# Anfractuous' lava bubbles, Rune's water runs with Stream2 - all as ambient sounds at the fluid.
LIQUIDS = {"lava": ("GenFluid.lava.Lava2", "GenFluid.lava.Lava1", "AmbAncient.Looping.lava31", 16, 60),
           "slime": ("GenFluid.Water.Goopm", "GenFluid.Water.Goopm", "AmbAncient.Looping.aslime2", 64, 90),
           "water": ("GenFluid.Water.waterpc", "GenFluid.Water.WaterFal", "AmbOutside.Looping.Stream2", 145, 170)}


BARS = "DecayedS.Mask.dmesh3m"  # open bars: the tech / industrial grates hide what is behind them


def sound(at, name: str, radius: int = 32, volume: int = 100, pitch: int = 64) -> tuple:
    """Looping sound; heard up to 25 * (radius + 1) uu."""
    return ("actor", {"class": "AmbientSound", "package": name.split(".")[0], "group": "AmbientSound", "location": [round(v) for v in at],
                      "props": {"AmbientSound": f"Sound'{name}'", "SoundRadius": int(radius), "SoundVolume": int(volume), "SoundPitch": int(pitch)}})


def swirl(x, y, floor_z, hue: int = 200) -> list[tuple]:
    """What makes a portal visible: the spinning translucent sprite Overflow, BrokenLimits and Mesmerize all use, a light and a hum.
    A Teleporter itself is invisible in the game."""
    return [("actor", {"class": "Light", "package": "SpaceFX", "group": "PortalSwirl", "location": [round(x), round(y), round(floor_z + 60)],
                       "props": {"bHidden": "False", "bUnlit": "True", "LightType": "LT_None", "Style": "STY_Translucent", "DrawType": "DT_Sprite",
                                 "Texture": "WetTexture'SpaceFX.worm3f'", "DrawScale": "0.600000"}}),
            light((x, y, floor_z + 84), 150, 8, hue, 60), sound((x, y, floor_z + 60), "AmbModern.Looping.hum1", 8, 128)]


def wall_hug(sp: Space, p, floor_z: float) -> tuple[float, int]:
    """Distance from p to the nearest wall, and how many of 16 directions meet one within 128."""
    t = np.arange(4, 804, 4.0)
    a = np.arange(16) * math.pi / 8
    P = np.stack([p[0] + np.outer(np.cos(a), t), p[1] + np.outer(np.sin(a), t), np.full((16, len(t)), floor_z + 72.0)], -1)
    hit = sp.state(P.reshape(-1, 3)).reshape(16, len(t)) != 1
    dist = np.where(hit.any(1), t[hit.argmax(1)], 804.0)
    return float(dist.min()), int((dist <= 128).sum())


def walk_ahead(sp: Space, foot, yaw: float, reach: int = 1536) -> int:
    """How far a player can run straight on from foot = [x, y, floor z], steps up or down to 24 per 16 included."""
    c, s, z = math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), float(foot[2])
    for t in range(16, reach + 1, 16):
        P = [[foot[0] + c * t - s * w, foot[1] + s * t + c * w] for w in (-20, 0, 20)]
        col = np.array([[*p, z + h] for h in (32, 70) for p in P], float)
        if (sp.state(col) != OPEN).any():
            return t - 16
        h = np.arange(24, -33, -4)
        st = sp.state(np.array([[*P[1], z + v] for v in h], float))
        solid_ = np.flatnonzero(st != OPEN)
        if not len(solid_):
            return t - 16  # an edge
        z += float(h[solid_[0]]) if solid_[0] else 24
    return reach


def arrival_yaw(sp: Space, foot) -> tuple[float, int]:
    """Direction with the longest run from an arrival spot, straight or diagonal first."""
    r = [(walk_ahead(sp, foot, a) * (1.0 if a % 45 == 0 else 0.85), -a, a) for a in np.arange(0, 360, 22.5)]
    a = float(max(r)[2])
    return a, walk_ahead(sp, foot, a)


def portal_faults(d: MapDoc) -> list[str]:
    """[community] Portals: scarce, a short hop that mostly changes height, never next to each other, entries against a wall and never
    loose in a room. [data] 3 of 18 pool maps have them: 1-2 entries per base, 111-670 across, 88-534 up, entries 1300+ apart,
    36-80 from the nearest wall with walls within 128 in 6+ of 16 directions, all one-way."""
    T = [e for e in d.elements if e.kind == "teleporter"]
    by, out, pairs = {e.params.get("tag"): e for e in T}, [], []
    sp = Space(d) if T else None
    for e in T:
        t = by.get(e.params.get("url") or None)
        if t is None:
            continue
        a, b = np.array(e.params["location"], float), np.array(t.params["location"], float)
        pairs.append((e, t, a, b))
        at, run, up = [round(v) for v in a], float(np.hypot(*(b - a)[:2])), float(abs(b[2] - a[2]))
        near, sides = wall_hug(sp, a, a[2] - 40)
        yaw = float(t.params.get("yaw", 0))
        ahead, best = walk_ahead(sp, b - [0, 0, 40], yaw), arrival_yaw(sp, b - [0, 0, 40])
        if ahead < min(512, 0.6 * best[1]):
            out.append(f"Portal exit faces a wall: coming out of #{e.id} at {[round(v) for v in b]} you look along yaw {yaw:.0f} with {ahead:.0f} of floor ahead; yaw {best[0]:.0f} has {best[1]:.0f}")
        if near > 80 or sides < 5:  # a flat wall 80 away fills 5 of the 16 directions, a crate 3
            out.append(f"Portal in the open: #{e.id} at {at}, {near:.0f} from the nearest solid: put the entry against a real wall, not cover (40-80 from it), best in a niche, corner or doorway")
        if run > 800:
            out.append(f"Portal #{e.id} at {at} leads {run:.0f} away: keep the exit within 800, players must know where they come out")
        if up < 80:
            out.append(f"Portal #{e.id} at {at} changes height by only {up:.0f}: a portal is for reaching another level (80+), otherwise use a corridor")
    for i, (e, t, a, _b) in enumerate(pairs):
        for e2, t2, a2, b2 in pairs[i + 1:]:
            if {e.id, t.id} != {e2.id, t2.id} and min(np.linalg.norm(a - a2), np.linalg.norm(a - b2)) < 768:
                out.append(f"Portals side by side: #{e.id} at {[round(v) for v in a]} and #{e2.id} at {[round(v) for v in a2]}: players can't tell which leads where; keep them 768+ apart")
    n = len({frozenset((e.id, t.id)) for e, t, *_ in pairs})
    if n > 4:
        out.append(f"Too many portals: {n} on the map; use at most 1-2 per base")
    return out


def _flow(p: dict, normal, tex: str, size: float, tex_size, flags: int, pick=None) -> None:
    """Texture the faces of a mesh looking along `normal` with a fluid running down: the panned V axis must point UP (Rune, Klondike)."""
    n = np.array(normal, float)
    side = np.array([-n[1], n[0], 0.0])
    su, _sv = tex_size(tex)
    k = su / size
    m = {"texture": tex, "flags": flags, "u": [float(v) * k for v in side], "v": [0.0, 0.0, k], "pan": [0, 0]}
    out = []
    for q in p["polys"]:
        c = np.cross(np.array(q[1], float) - q[0], np.array(q[2], float) - q[0])
        hit = abs(float(c @ n)) > 0.99 * float(np.linalg.norm(c)) and (pick is None or pick(np.mean(np.array(q, float), 0)))
        out.append({**m, "origin": [float(v) for v in np.mean(np.array(q, float), 0) - side * size / 2]} if hit else {"texture": p["texture"]})
    p["polytex"] = out


def liquid_wall(w: Wall, z0: float, width: float, height: float, kind: str, T: dict, tex_size, depth: float = 64) -> list[tuple]:
    """Fluid running down inside the wall behind a flush mesh: seen and heard, never touched."""
    surf, fall, snd, hue, sat = LIQUIDS[kind]
    g, h = "LiquidWall", width / 2
    sq = lambda a, b, c, e: [(a, c), (b, c), (b, e), (a, e)]  # noqa: E731
    hole = w.panel(sq(-h, h, z0, z0 + height), 0, -depth, "subtract", T["recess"], g, face_textures={"bottom": surf})
    p = hole[1]
    back = w.at(0, -depth, 0)
    c = p["location"]
    _flow(p, (*w.n[:2], 0), fall, 128, tex_size, PF_UNLIT | PF_AUTOVPAN,
          lambda q: abs((q[0] + c[0] - back[0]) * w.n[0] + (q[1] + c[1] - back[1]) * w.n[1]) < 1)
    # 4 short at the top: a mesh that closes the hole makes it a zone of its own, which the engine doesn't draw (no portal leads there)
    out = [hole, w.panel(sq(-h, h, z0, z0 + height - 4), -12, -4, "semisolid", BARS, g, poly_flags=PF_MASKED | PF_TWOSIDED)]
    f = 12
    for r in (sq(-h - f, -h, z0, z0 + height), sq(h, h + f, z0, z0 + height), sq(-h - f, h + f, z0 + height, z0 + height + f), sq(-h - f, h + f, z0 - f, z0)):
        out.append(w.panel(r, 0, 8, "semisolid", T["trim"], g, tex_scale=fit_scale(f, tex_size(T["trim"])[1]), wall_base=z0 - f))  # one anchor: no seams between the four
    zm = z0 + height * 0.5
    return out + [light(w.at(0, -depth / 2, zm), 150, 10, hue, sat), light(w.at(0, 48, zm), 90, 12, hue, sat), sound(w.at(0, -depth / 2, z0 + 24), snd)]


def fountain(w: Wall, floor: float, z: float, width: float, kind: str, T: dict, tex_size) -> list[tuple]:
    """Rune's flag room: a spout high on the wall, a thin see-through stream, a low basin (rim 20: walked over, no water zone, no splash)."""
    surf, fall, snd, hue, sat = LIQUIDS[kind]
    g, r, b, dep = "Fountain", width / 2, 64 + width / 2, 112
    sq = lambda a, c, lo, hi: [(a, lo), (c, lo), (c, hi), (a, hi)]  # noqa: E731
    if T["name"] == "ancient":
        out = [w.panel(sq(-r - 16, r + 16, z + 16, z + 64), 0, 24, "semisolid", T["relief"], g), w.panel(sq(-r - 8, r + 8, z, z + 16), 0, 40, "semisolid", T["trim"], g)]
    else:
        k = r + 8
        octo = [(-k * .4, z), (k * .4, z), (k, z + k * .6), (k, z + k * 1.4), (k * .4, z + 2 * k), (-k * .4, z + 2 * k), (-k, z + k * 1.4), (-k, z + k * .6)]
        out = [w.panel([(round(a), round(e)) for a, e in octo], 0, 40, "semisolid", T["pipe"], g)]
    for a, c, s0, s1 in ((-b - 16, b + 16, dep - 16, dep), (-b - 16, -b, 0, dep - 16), (b, b + 16, 0, dep - 16)):
        out.append(w.panel(sq(a, c, floor, floor + 20), s0, s1, "semisolid", T["trim"], g))
    water = [w.at(u, s, floor + 14) for u, s in ((-b, 0), (b, 0), (b, dep - 16), (-b, dep - 16))]
    thin = PF_TRANSLUCENT | PF_TWOSIDED | PF_NOTSOLID
    sheets = [(water, None)]
    zt = z - 2
    sheets.append(([w.at(u, 32, h) for u, h in ((-r, floor + 16), (r, floor + 16), (r, zt), (-r, zt))], (*w.n[:2], 0)))
    for q, n in sheets:
        c = np.round(np.mean(np.array(q, float), 0))
        e = dict(shape="mesh", csg="nonsolid", location=[float(v) for v in c], polys=[[[float(v) for v in np.array(i) - c] for i in q]],
                 texture=surf if n is None else fall, group=g, poly_flags=thin | PF_AUTOVPAN)
        if n is not None:
            _flow(e, n, fall, width, tex_size, 0)
        out.append(("brush", e))
    return out + [light(w.at(0, 72, floor + 72), 120, 12, hue, sat), sound(w.at(0, 48, floor + 40), snd, 24, 110)]


def liquid_fall(w: Wall, z0: float, surface: float, top: float, width: float, kind: str, rock: str, tex_size, depth: float = 64) -> list[tuple]:
    """Lava, slime or water pouring out of the rock and down a channel in the wall into a lake at `surface` (z0 = the lake's bed)."""
    _surf, fall, snd, hue, sat = LIQUIDS[kind]
    g, h, D = "LiquidFall", width / 2, depth
    out = [w.panel([(-h, z0), (h, z0), (h, top), (-h, top)], 0, -D, "subtract", rock, g)]
    # The body reaches 16 into the rock behind and beside the channel: no face of it lies in a plane of the carve
    b0, lip = z0 - 16, top - 24
    body = [(-D - 16, b0), (-D * .3, b0), (-D * .3, top - 88), (-D * .45, top - 48), (-D * .7, lip), (-D - 16, lip)]
    foot = [(-D * .5, b0), (40, b0), (40, surface + 8), (16, surface + 28), (-D * .3 - 2, surface + 88), (-D * .5, surface + 88)]
    k = tex_size(fall)[0] / 256
    side = np.array([-w.n[1], w.n[0], 0.0])
    for sec in (body, foot):
        o = solid(loft([w.at(-h - 16, s, z) for s, z in sec], [w.at(h + 16, s, z) for s, z in sec]), "add", rock, g)
        p = o[1]
        mid, ref = np.array(p["location"], float), np.array(w.at(0, 0, surface), float)
        tex = []
        for q in p["polys"]:
            Q = np.array(q, float) + mid
            n = np.cross(Q[1] - Q[0], Q[2] - Q[0])
            n /= np.linalg.norm(n)
            out_ = float(n[:2] @ np.array(w.n[:2]))
            if out_ < .05 and not (n[2] > .7 and abs(n @ side) < .1):  # back, sides and bed stay rock (all inside it)
                tex.append({"texture": rock})
                continue
            up = np.cross(side, n)
            up *= 1 if up[2] > 0 or (abs(up[2]) < 1e-6 and up[:2] @ np.array(w.n[:2]) < 0) else -1
            # length along the flow from the surface, so the picture runs on over every bend
            c = Q.mean(0)
            a = min((r for r in Q), key=lambda r: r @ up)
            s0 = float((a - ref)[:2] @ np.array(w.n[:2]))
            i = min(range(len(sec)), key=lambda j: abs(sec[j][0] - s0) + abs(sec[j][1] - a[2]))
            run, at = 0.0, 1
            while at < i:
                run += math.dist(sec[at], sec[at + 1])
                at += 1
            run += sec[1][1] - surface
            org = a - up * run
            org = org + side * float((ref - org) @ side)
            tex.append({"texture": fall, "flags": PF_UNLIT | PF_AUTOVPAN, "origin": (org - mid).tolist(), "u": (side * k).tolist(), "v": (up * k).tolist(), "pan": [0, 0]})
        p["polytex"] = tex
        out.append(o)
    # Rock hangs over both upper corners and boulders lie at the foot: without them the fall is an orange rectangle (CTF-Caldera)
    H, rng = top - surface, random.Random(round(width * 7 + top * 3 + w.mid[0] + w.mid[1] * 5))
    lean = rng.choice((-1, 1))
    grid = lambda v: round(v / 8) * 8  # noqa: E731
    for side_, a_, b_ in ((lean, .5, .34), (-lean, .3, .2)):
        P = [(side_ * (h + 24), top + 24), (side_ * grid(h - width * a_), top + 24), (side_ * (h + 24), grid(top - H * b_ - 16))]
        out.append(w.panel(P, -12, 28, "semisolid", rock, g))
    for side_, r in ((lean, 40), (-lean, 28)):
        q = [(side_ * h + x * r, 20 + y * r * .7) for x, y in ((-1, -.5), (-.5, -1), (.5, -1), (1, -.5), (1, .5), (.5, 1), (-.5, 1), (-1, .5))]
        t = surface + r * .7
        foot_, head = ([w.at(side_ * h + (u - side_ * h) * f, 20 + (v - 20) * f, z) for u, v in q] for f, z in ((1.25, z0 - 16), (.6, t)))
        out.append(solid(loft(foot_, head), "add", rock, g))
    n = max(1, round(width / 384))
    for i in range(n):
        u = -h + width * (i + .5) / n
        for f in ((.15, .5, .85) if top - surface > 320 else (.25, .75)):
            out.append(light(w.at(u, 72, surface + (top - surface) * f), 190, 22, hue, sat))
    return out + [sound(w.at(0, 48, surface + 48), snd, 48, 120)]


def wall_panel(w: Wall, u: float, z: float, width: float, height: float, tex: str, glows: bool, T: dict, tex_size,
               hue: int = 160, saturation: int = 120, team=None) -> list[tuple]:
    """Framed picture on a wall (screen, gauges, vent, mask, stained glass), its texture fitted once."""
    f = 12 if T["name"] == "ancient" else 8
    sq = lambda a, b, c, e: [(u + a, z + c), (u + b, z + c), (u + b, z + e), (u + a, z + e)]  # noqa: E731
    x, y = width / 2, height / 2
    out = [w.lit_face(w.panel(sq(-x, x, -y, y), 0, 4, "semisolid", T["bracket"], "DetailPanel"), tex, *tex_size(tex),
                      width, height, u, z, 4, flags=PF_UNLIT if glows else 0)]
    for r_ in (sq(-x - f, -x, -y, y), sq(x, x + f, -y, y), sq(-x - f, x + f, y, y + f), sq(-x - f, x + f, -y - f, -y)):
        out.append(w.panel(r_, 0, 8, "semisolid", T["trim"], "DetailPanel", tex_scale=fit_scale(f, tex_size(T["trim"])[1])))
    if glows:
        out.append(light(w.at(u, 56, z), 80, 10, hue, saturation, team))
    return out


# --------------------------------------------------------------------------- props: cover that isn't a pile of boxes
PROPS = {"ancient": ("rubble", "ruined_wall", "broken_column", "sarcophagus", "altar", "obelisk", "urns", "vases") + propkit.FLOOR["ancient"],
         "synthetic": ("drums", "tank", "generator", "console", "barrier") + propkit.FLOOR["synthetic"]}


VASE_UP = 28  # UnrealShare.Vase stands this far above the floor (its collision height; Iztac, Nuance99)


def doorways(d: MapDoc) -> list[tuple]:
    """Running lanes in front of corridor, door and stair mouths: [(id, (x0, y0), (x1, y1), floor)], 192 deep."""
    sp, out = Space(d), []
    for e in d.elements:
        p = e.params
        if e.kind != "brush" or p.get("csg") != "subtract" or p.get("group") not in (None, "", "Doors", "StairsTunnel"):
            continue
        loc, polys = d.brush_polys(e)
        V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
        lo, hi = V.min(0), V.max(0)
        if min(hi[:2] - lo[:2]) > 512 or hi[2] - lo[2] < 96:
            continue
        c = (lo + hi) / 2
        for k in (0, 1):
            if hi[1 - k] - lo[1 - k] > (1024 if hi[k] - lo[k] <= 256 else 512):  # a wide gate through a wall is an opening too
                continue
            for s, edge in ((-1, lo[k]), (1, hi[k])):
                for f in (lo[2], hi[2] - 288) if p.get("group") == "StairsTunnel" else (lo[2],):
                    q = np.array([c[0], c[1], f + 40])
                    q[k] = edge + s * 24
                    if sp.state(q[None])[0] != OPEN or sp.state((q - [0, 0, 48])[None])[0] == OPEN:
                        continue
                    a, b = lo[:2].copy(), hi[:2].copy()
                    a[k], b[k] = min(edge, edge + s * 192), max(edge, edge + s * 192)
                    out.append((e.id, a, b, float(f)))
    return out


def prop_lanes(d: MapDoc) -> list[tuple]:
    """Where cover is in the way: in front of openings (24 more to each side), and where two passages run into each other (CTF-Sluice: drums and a tank stood
    in such a corner, and the mouths there open only on half their width, so doorways() doesn't see them)."""
    P = []
    for e in d.elements:
        p = e.params
        if e.kind != "brush" or p.get("csg") != "subtract" or p.get("group") not in (None, "", "Doors", "StairsTunnel"):
            continue
        loc, polys = d.brush_polys(e)
        V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
        lo, hi = V.min(0), V.max(0)
        if min(hi[:2] - lo[:2]) <= 640 and hi[2] - lo[2] >= 96:
            P.append((e.id, lo, hi, p.get("room")))
    out = []
    for i, a, b, f in doorways(d):  # CTF-Redgorge: a crate 5 beside the mouth's edge was still in the way: 24 more to each side
        lo, hi = next(((q[1], q[2]) for q in P if q[0] == i), (a, b))
        k = 1 if b[1] <= lo[1] + 1 or a[1] >= hi[1] - 1 else 0
        a, b = a.copy(), b.copy()
        a[1 - k], b[1 - k] = a[1 - k] - 24, b[1 - k] + 24
        out.append((i, a, b, f))
    for n, (i, lo, hi, room) in enumerate(P):
        for _j, lo2, hi2, room2 in P[:n]:
            a, b = np.maximum(lo, lo2), np.minimum(hi, hi2)
            if min(b[:2] - a[:2]) >= 64 and abs(lo[2] - lo2[2]) <= 32 and not (room and room == room2):
                out.append((i, a[:2], b[:2], float(a[2])))
    return out


def in_doorway(d: MapDoc, lo, hi, lanes=None) -> int | None:
    """Id of the opening whose running lane the box lo..hi stands in, if any."""
    for i, a, b, f in prop_lanes(d) if lanes is None else lanes:
        if lo[2] < f + 72 and hi[2] > f + 8 and all(min(hi[k], b[k]) - max(lo[k], a[k]) > min(16, (hi[k] - lo[k]) / 2) for k in (0, 1)):
            return i
    return None


def floor_texture(d: MapDoc, x: float, y: float, z: float) -> str:
    """Texture of the flat floor at (x, y, z), '' if there is none."""
    for e in reversed(d.ordered_brushes()):
        if e.params.get("shape") == "sheet" or d.is_portal(e):
            continue
        loc, polys = d.brush_polys(e)
        for q in polys:
            V = np.array(q.verts, float) + np.array(loc, float)
            if np.ptp(V[:, 2]) > 0.5 or abs(V[0, 2] - z) > 1:
                continue
            E = np.roll(V, -1, 0) - V
            s = E[:, 0] * (y - V[:, 1]) - E[:, 1] * (x - V[:, 0])
            if (s >= -0.1).all() or (s <= 0.1).all():
                return q.texture or d.default_texture or ""
    return ""


def cramped_mouths(d: MapDoc, need: float = 288) -> list[tuple]:
    """Openings that lead straight into a wall: [(id, middle of the mouth, free depth)] (CTF-Voltaic-v2: 192 between a door and a deck)."""
    sp, out = Space(d), []
    for i, a, b, f in doorways(d):
        k = 0 if (b - a)[0] == 192 and (b - a)[1] != 192 else 1
        if (b - a)[0] == (b - a)[1]:
            continue
        inside = sp.state(np.array([[*((a + b) / 2), f + 40]]))[0] == OPEN
        c = (a + b) / 2
        lo_side = c.copy()
        lo_side[k] = a[k] - 16
        s = 1 if sp.state(np.array([[*lo_side, f + 40]]))[0] == OPEN and _in_brush(d, i, lo_side, f + 40) else -1
        edge = a[k] if s == 1 else b[k]
        us = np.linspace(a[1 - k] + 24, b[1 - k] - 24, 7)
        free = []
        for u in us:
            P = np.zeros((int(need // 16), 3))
            P[:, k], P[:, 1 - k], P[:, 2] = edge + s * (8 + 16 * np.arange(len(P))), u, f + 72
            shut = sp.state(P) != OPEN
            for up in range(1, len(P) + 1):  # a floor that climbs is a ramp, not a wall
                hit = np.flatnonzero(shut)
                if not len(hit) or hit[0] < up:
                    break
                P[hit[0]:, 2] += 16
                shut[hit[0]:] = sp.state(P[hit[0]:]) != OPEN
            hit = np.flatnonzero(shut)
            free.append(16 * hit[0] if len(hit) else need)
        if inside and np.mean(np.array(free) < need) > 0.7:
            m = c.copy()
            m[k] = edge + s * 8
            if tunnel_goes_on(d, i, [*m, f + 40]):
                continue
            m[k] = edge
            out.append((i, [round(float(v)) for v in (*m, f)], round(float(np.median(free)))))
    return out


def tunnel_goes_on(d: MapDoc, i: int, p) -> bool:
    """Does opening i, a piece of add_tunnel, run on into another piece of the same tunnel at p? Then what is ahead is a bend."""
    t = d.get(i).params.get("tunnel")
    return bool(t) and any(e.id != i and e.kind == "brush" and e.params.get("tunnel") == t and _in_brush(d, e.id, p[:2], p[2]) for e in d.elements)


def _in_brush(d: MapDoc, i: int, xy, z: float) -> bool:
    loc, polys = d.brush_polys(d.get(i))
    V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
    return bool((V.min(0) <= [*xy, z]).all() and (V.max(0) >= [*xy, z]).all())


def closed_routes(d: MapDoc) -> list[tuple]:
    """Low walls that close a gap players could run through: solid adds too high to jump, open above, both ends against
    something solid, floor on both sides: [(id, centre)] (CTF-Voltaic-v2: a wall from the reactor column to the room's wall)."""
    sp, out = Space(d), []
    for e in d.elements:
        p = e.params
        if e.kind != "brush" or p.get("csg") not in ("add", "semisolid") or p.get("group") or p.get("shape") == "sheet":
            continue
        loc, polys = d.brush_polys(e)
        V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
        lo, hi = V.min(0), V.max(0)
        w = hi - lo
        k = int(w[1] > w[0])  # length runs along axis k
        if not (192 <= w[k] and w[1 - k] <= 256 and 72 <= w[2]):
            continue
        c = (lo + hi) / 2

        def at(u, v, z):
            q = np.array([0.0, 0.0, z])
            q[k], q[1 - k] = u, v
            return q
        z = lo[2] + 48
        ends = sp.state(np.array([at(lo[k] - 12, c[1 - k], z), at(hi[k] + 12, c[1 - k], z)])) != OPEN
        us = np.linspace(lo[k], hi[k], 9)[1:-1]
        side = np.array([(sp.state(np.array([at(u, v, z) for u in us])) == OPEN).mean() for v in (lo[1 - k] - 40, hi[1 - k] + 40)])
        ground = np.array([(sp.state(np.array([at(u, v, lo[2] - 8) for u in us])) != OPEN).mean() for v in (lo[1 - k] - 40, hi[1 - k] + 40)])
        above = sp.state(np.array([at(c[k], c[1 - k], hi[2] + 40)]))[0] == OPEN
        if ends.all() and above and (side > 0.6).all() and (ground > 0.6).all():
            out.append((e.id, c.round().astype(int).tolist()))
    return out


def carved_away(d: MapDoc) -> list[tuple]:
    """Solid 'add' brushes that later carves removed again: [(id, group, centre, open share)]. CTF-Voltaic: the core room was
    carved after its deck, so one half of the map had no deck."""
    sp, out = Space(d), []
    for i, e in enumerate(d.elements):
        if e.kind != "brush" or e.params.get("csg") != "add" or d.is_portal(e) or e.params.get("shape") == "sheet" \
                or e.params.get("group") == "KickerPads":
            continue
        loc, polys = d.brush_polys(e)
        V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
        c = V.mean(0)
        F = [np.array(q.verts, float).mean(0) + loc for q in polys]  # just inside the faces and corners: a house hollowed on purpose
        P = np.concatenate([c + (np.array(F) - c) * 0.97, c + (V - c) * 0.95])  # keeps its shell
        share = float((sp.state(P) == OPEN).mean())
        if share > 0.5:
            out.append((e.id, e.params.get("group") or "", c.round().astype(int).tolist(), round(share, 2)))
    return out


def kick_flight(d: MapDoc, e, sp=None, run: float = 0) -> dict:
    """Flight of a generated kicker through the design: where a standing player lands, how long it takes and how fast it is.
    run = the player's own speed towards the target on a keep_speed pad (400 running, 600 dodging); then any landing at the
    target's level counts."""
    sp = sp or Space(d)
    p, v = np.array(e.params["location"], float), np.array(e.params["velocity"], float)
    if e.params.get("keep_speed"):  # lands wherever the player runs: fly towards the target at running speed
        t = np.array(e.params["target"][:2], float) - p[:2]
        v[:2] = t / max(1.0, np.hypot(*t)) * (run or min(400.0, np.hypot(*t) / max(0.1, e.params.get("time", 1.0))))
    speed, body = float(np.hypot(*v[:2])), np.array([[x, y, z] for x, y in ((0, 0), (17, 0), (-17, 0), (0, 17), (0, -17)) for z in (-38, 0, 38)], float)
    t, hit = 0.0, None
    for _ in range(16):  # older pads: the player stands higher than the kicker
        if (sp.state(p + body) == OPEN).all():
            break
        p[2] += 4
    while t < 5:
        n = p + v * 0.01
        if (sp.state(n + body) != OPEN).any():
            if v[2] < 0 and (sp.state(p + v * [0, 0, 0.01] + body) != OPEN).any():
                break
            hit = hit or n.round().astype(int).tolist()
            if (sp.state(p + v * [0, 0, 0.01] + body) != OPEN).any():
                v[2] = 0.0
            else:
                v[:2] = 0.0
        else:
            p = n
        v[2] -= 9.5
        t += 0.01
    g = np.array(e.params["target"], float)
    return {"time": round(t, 2), "speed": round(speed), "lands": p.round().astype(int).tolist(), "hit": hit,
            "ok": abs(p[2] - 40 - g[2]) < 32 and (run > 0 or float(np.hypot(*(p - g)[:2])) < 128)}


RUN, DODGE = 400.0, 600.0


def _pad_flights(e, vzs, sp) -> list[tuple]:
    """Free flights off a keep_speed pad towards its target, all in one batch: [(vz, player speed, first bump or None, landing or None)]"""
    p0, T = np.array(e.params["location"], float), np.arange(1, 351) * 0.01
    body = np.array([[x, y, z] for x, y in ((0, 0), (17, 0), (-17, 0), (0, 17), (0, -17)) for z in (-38, 0, 38)], float)
    for _ in range(16):  # older pads: the player stands higher than the kicker
        if (sp.state(p0 + body) == OPEN).all():
            break
        p0[2] += 4
    u = np.array(e.params["target"][:2], float) - p0[:2]
    u /= max(1.0, float(np.hypot(*u)))
    runs = [(vz, s) for vz in vzs for s in (RUN, DODGE)]
    C = np.stack([np.c_[p0[0] + u[0] * s * T, p0[1] + u[1] * s * T, p0[2] + vz * T - 475 * T * T] for vz, s in runs])
    free = (sp.state((C[:, :, None] + body).reshape(-1, 3)) == OPEN).reshape(len(runs), len(T), -1).all(2)
    out = []
    for (vz, s), P, ok in zip(runs, C, free):
        if ok.all():
            out.append((vz, s, None, None))
            continue
        k = int(np.argmin(ok))
        q = P[k - 1] if k else p0
        down = P[k, 2] < q[2] and (sp.state(np.array([q[0], q[1], P[k, 2]]) + body) != OPEN).any()
        at = q.round().astype(int).tolist()
        over = None if down else _up_the_shaft(sp, q, u, vz - 950 * T[k], e.params["target"][2], body)
        out.append((vz, s, None, at) if down else (vz, s, None, over) if over else (vz, s, at, None))
    return out


def _up_the_shaft(sp, q, u, vz: float, top: float, body) -> list | None:
    """A pad at the bottom of a shaft (CTF-Caldera): players slide up its wall and steer over the edge. Landing, or None when this is no shaft
    (walls on 3+ sides within 160), they don't come out of it, or can't steer onto the floor. Steering: 400 uu/s^2, UT allows about 700."""
    D = [(math.cos(a), math.sin(a)) for a in np.arange(8) * math.pi / 4]
    # at the head too: that is what meets a shaft that starts above the pad, in the ceiling of a passage (CTF-Glyph)
    wall = [bool((sp.state(np.array([[q[0] + c * r, q[1] + n * r, q[2] + z] for r in range(24, 161, 8) for z in (0, 38)])) != OPEN).any()) for c, n in D[::2]]
    if vz <= 0 or sum(wall) < 3:
        return None
    p, w = np.array(q, float), 0.0
    for _ in range(300):
        up = p + [0, 0, vz * 0.01]
        if (sp.state(up + body) != OPEN).any():
            return p.round().astype(int).tolist() if vz < 0 and abs(p[2] - 40 - top) < 32 else None
        p, vz = up, vz - 9.5
        on = p + [u[0] * (w + 4) * 0.01, u[1] * (w + 4) * 0.01, 0]
        if (sp.state(on + body) == OPEN).all():
            p, w = on, min(400.0, w + 4)
        else:
            w = 0.0
    return None


def _pad_fault(e, s: float, hit, land) -> str:
    who = f"{'dodging' if s == DODGE else 'running'} ({s:.0f} uu/s) they "
    if hit:
        return who + f"bump into something at {hit}"
    if land is None or abs(land[2] - 40 - e.params["target"][2]) >= 32:
        return who + f"land at {land}, not on the target's level"
    return ""


def pad_faults(d: MapDoc, e, sp=None) -> list[str]:
    """What goes wrong for players who run or dodge onto a keep_speed pad towards its target. Most players dodge onto pads
    (community); on the pool maps such pads never hit a ceiling, except on Sprinta (research/kicker_dodge.py)."""
    F = _pad_flights(e, [e.params["velocity"][2]], sp or Space(d))
    return [x for x in (_pad_fault(e, s, hit, land) for _, s, hit, land in F) if x]


def pad_apexes(d: MapDoc, e, sp=None) -> list[int]:
    """Values of apex with which the pad works for running and dodging players."""
    z, apex = e.params["location"][2], list(range(32, 289, 16))
    vzs = [float(np.sqrt(1900 * (max(z, e.params["target"][2] + 40) + a - z))) for a in apex]
    F = _pad_flights(e, vzs, sp or Space(d))
    return [a for k, a in enumerate(apex) if not any(_pad_fault(e, *f[1:]) for f in F[2 * k:2 * k + 2])]


def prop(kind: str, c, yaw: float, T: dict, tex: str = "", accent: str = "", seed: int = 0, count: int = 0,
         free=None) -> list[tuple]:
    """One piece of cover standing at c = (x, y, floor). Upright blocks may be turned freely, tapered shapes stand on
    90 degree steps, so every face stays flat with whole-number corners. free(points) tells whether a rubble block fits."""
    fam = "ancient" if T["name"] == "ancient" else "synthetic"
    if kind not in PROPS[fam]:
        raise ValueError(f"{T['name']} props: {PROPS[fam]}")
    rng, g, z = random.Random(seed), "Prop_" + kind, c[2]
    m = propkit.MATERIAL.get(kind, (T["relief"], T["trim"]))
    tex, accent = tex or m[0], accent or m[1]
    if kind not in ("rubble", "ruined_wall"):
        yaw = round(yaw / 90) * 90
    ca, sa = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    at = lambda x, y: (round(c[0] + x * ca - y * sa), round(c[1] + x * sa + y * ca))  # noqa: E731

    def rect(x, y, w, l, turn=0.0):
        a = math.radians(turn)
        return [at(x + i * w / 2 * math.cos(a) - j * l / 2 * math.sin(a), y + i * w / 2 * math.sin(a) + j * l / 2 * math.cos(a))
                for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]

    def octa(x, y, r):  # chamfered square: scaled copies have parallel edges, so tapers stay planar
        k = round(r * 0.4)
        return [at(x + i, y + j) for i, j in ((-k, -r), (k, -r), (r, -k), (r, k), (k, r), (-k, r), (-r, k), (-r, -k))]

    def up(P, z0, h, t=tex, Q=None):
        return solid(loft([(*p, z + z0) for p in P], [(*p, z + z0 + h) for p in (Q or P)]), "semisolid", t, g)

    def run(sec, x0, x1, t=tex):  # side profile [(y, z)] drawn out along x
        return solid(loft([(*at(x0, y), z + h) for y, h in sec], [(*at(x1, y), z + h) for y, h in sec]), "semisolid", t, g)
    lying = [(-16, 0), (16, 0), (38, 22), (38, 54), (16, 76), (-16, 76), (-38, 54), (-38, 22)]
    out = []
    if kind in propkit.FLOOR[fam]:
        fire = lambda x, y, h: flame((*at(x, y), z + h), T, lambda _: [32, 64], 56) + [light((*at(x, y), z + h + 40), 150, 24, 24, 110)]  # noqa: E731
        return propkit.floor_prop(kind, (up, run, rect, octa), rng, tex, accent, fire)
    if kind == "rubble":  # heap spreading out of a corner: big blocks at the back, small ones in front
        n, put = count or rng.randint(4, 8), []
        for i in range(n):
            f = 1 - i / n
            w, l, h = (8 * round((a + b * f * rng.uniform(.6, 1)) / 8) for a, b in ((32, 64), (32, 48), (16, 56)))
            r = math.hypot(w, l) / 2
            for _ in range(60):
                d, a = r + 16 + rng.uniform(0, 40 + 170 * (1 - f)), math.radians(rng.uniform(-42, 42))
                x, y = d * math.cos(a), d * math.sin(a)
                P = rect(x, y, w, l, rng.uniform(0, 90))
                if all(math.hypot(x - q[0], y - q[1]) > r + q[2] + 4 for q in put) and (not free or free([(*p, z + 4) for p in P])):
                    put.append((x, y, r))
                    out.append(up(P, 0, h, accent if rng.random() < .25 else tex))
                    if i == 0 and min(w, l) >= 56:
                        out.append(up(rect(x, y, 40, 32, rng.uniform(0, 90)), h, 24))
                    break
    elif kind == "ruined_wall":
        n, x = count or rng.randint(3, 5), 0.0
        hs, w = [128], 64
        while len(hs) < n:
            hs.append(max(24, hs[-1] - 8 * rng.randint(2, 6)))
        if rng.random() < .5:
            hs.reverse()
        for i, h in enumerate(hs):
            out.append(up(rect((i - (n - 1) / 2) * w, 0, w, 48), 0, h))
        out.append(up(rect((n / 2 + .2) * w * rng.choice((-1, 1)), 80, 56, 40, rng.uniform(15, 75)), 0, 32))
    elif kind == "broken_column":
        h, k = 8 * rng.randint(9, 15), rng.choice((-.5, .5))
        P = octa(0, 0, 38)
        out += [up(rect(0, 0, 112, 112), 0, 16, accent),
                solid(loft([(*p, z + 16) for p in P], [(*p, z + h + k * (p[0] - c[0])) for p in P]), "semisolid", tex, g)]
        out.append(run([(y + 116, q) for y, q in lying], -56, 40))
    elif kind == "sarcophagus":
        out += [up(rect(0, 0, 192, 112), 0, 16, accent), up(rect(0, 0, 168, 88), 16, 48),
                up(rect(rng.choice((-8, 8)), 12, 184, 96, rng.choice((-7, 6, 8))), 64, 16, accent)]
    elif kind == "altar":
        out += [up(rect(0, 0, 208, 144), 0, 16), up(rect(0, 0, 176, 112), 16, 16),
                up(rect(0, 0, 144, 80), 32, 40, tex, rect(0, 0, 112, 48)), up(rect(0, 0, 144, 80), 72, 16, accent)]
    elif kind == "obelisk":
        out += [up(rect(0, 0, 112, 112), 0, 24, accent), up(rect(0, 0, 72, 72), 24, 144, tex, rect(0, 0, 48, 48)),
                up(rect(0, 0, 48, 48), 168, 32, accent, rect(0, 0, 8, 8))]
    elif kind == "urns":
        for x, y, r in ((0, 0, 30), (68, 20, 24), (18, 70, 20), (-60, 30, 20))[:count or rng.randint(2, 4)]:
            h = r + 10
            out += [up(octa(x, y, r - 10), 0, h, tex, octa(x, y, r)), up(octa(x, y, r), h, round(h * .6), tex, octa(x, y, r - 12)),
                    up(octa(x, y, r - 8), h + round(h * .6), 8, accent)]
    elif kind == "vases":  # the engine's breakable jar, as on Iztac's and Nuance99's shelves
        for x, y in ((0, 0), (44, 10), (14, 46), (-34, 32))[:count or rng.randint(1, 3)]:
            out.append(("actor", {"class": "Vase", "package": "UnrealShare", "group": g, "location": [*at(x, y), z + VASE_UP],
                                  "yaw": rng.randrange(0, 360, 15), "props": {}}))
    elif kind == "drums":
        n = count or rng.randint(3, 5)
        for x, y in ((0, 0), (58, 6), (24, 56), (-34, 50), (84, 60))[:n]:
            out += [up(octa(x, y, 25), 0, 30), up(octa(x, y, 27), 30, 4, accent), up(octa(x, y, 25), 34, 30)]
    elif kind == "tank":
        for z0, h, r, t in ((0, 16, 68, accent), (16, 64, 60, tex), (80, 8, 66, accent), (88, 64, 60, tex), (152, 8, 66, accent)):
            out.append(up(octa(0, 0, r), z0, h, t))
        out.append(up(octa(0, 0, 60), 160, 24, tex, octa(0, 0, 30)))
    elif kind == "generator":
        out += [up(rect(0, 0, 208, 112), 0, 16, accent), up(rect(0, 0, 184, 88), 16, 72),
                up(rect(-48, 0, 72, 64), 88, 32, accent), up(octa(48, 0, 26), 88, 24)]
    elif kind == "console":
        out += [run([(-32, 0), (24, 0), (24, 40), (-32, 40)], -88, 88), run([(-40, 40), (32, 40), (32, 52), (-24, 84), (-40, 84)], -96, 96, accent)]
    else:  # barrier: sloped foot, thin top
        out.append(run([(-32, 0), (32, 0), (32, 8), (14, 32), (10, 80), (-10, 80), (-14, 32), (-32, 8)], -112, 112))
    return out


def room_looks(d: MapDoc, pixels) -> dict:
    """Wall colour per room and what stands in it, counted for one half of the map (x < 0 side, or all without a mirror)."""
    rooms, props = [], {}
    fl = [e.params["location"] for e in d.elements if e.kind == "flag"]
    own = lambda q: len(fl) < 2 or math.dist(q[:2], fl[0][:2]) <= math.dist(q[:2], fl[1][:2]) + 1  # noqa: E731
    seen = []
    for e in d.elements:
        p = e.params
        if e.kind != "brush" or not own(p["location"]):
            continue
        g = p.get("group") or ""
        if g.startswith("Prop_") or g == "Stacks":
            q = next((s for s in seen if s[0] == g and math.dist(s[1][:2], p["location"][:2]) < 260), None)
            if q is None:
                seen.append((g, p["location"]))
                k = g[5:] or "stack" if g.startswith("Prop_") else "stack"
                props[k] = props.get(k, 0) + 1
        elif p.get("csg") == "subtract" and not g:
            loc, polys = d.brush_polys(e)
            V = np.array([v for q in polys for v in q.verts])
            ext = V.max(0) - V.min(0)
            if min(ext[:2]) < 448 or ext[0] * ext[1] < 4e5 or p.get("shape") == "sheet":
                continue
            side = max((q for q in polys if abs(np.cross(np.subtract(q.verts[1], q.verts[0]), np.subtract(q.verts[2], q.verts[0]))[2]) < 1),
                       key=lambda q: len(q.verts), default=None)
            im = pixels(side.texture) if side is not None and side.texture else None
            if im is not None:
                rooms.append((e.id, side.texture, im[0].reshape(-1, 3).mean(0)))
    pairs = [(a, b) for i, a in enumerate(rooms) for b in rooms[:i]]
    near = lambda a, b: bool(np.linalg.norm(np.sqrt(a[2]) - np.sqrt(b[2])) < 0.06)  # noqa: E731
    return {"rooms": len(rooms), "alike": round(sum(near(a, b) for a, b in pairs) / max(1, len(pairs)), 2),
            "groups": {f"#{r[0]}": r[1] for r in rooms}, "props": props}


def is_water(tex: str) -> bool:
    """Water is blue in both bases (Rune): not a team colour."""
    return ".water.w" in tex.lower() or ".water.gwater" in tex.lower()


def enemy_textures(d: MapDoc, colour) -> list[str]:
    """Clearly red surfaces within 1000 of the blue flag and blue ones near the red flag."""
    out = set()
    for f in (e.params for e in d.elements if e.kind == "flag"):
        for e in d.elements:
            p = e.params
            if e.kind == "brush" and math.dist(p["location"][:2], f["location"][:2]) < 1000:
                for t in {p.get("texture"), *(p.get("face_textures") or {}).values(), *(q.get("texture") for q in p.get("polytex") or [])}:
                    if t and not is_water(t) and colour(t) == ("blue", "red")[int(f["team"])]:
                        out.add(f"{t} in the {('red', 'blue')[int(f['team'])]} base (#{e.id})")
    return sorted(out)


def colour_of(rgb) -> str:
    """'red' / 'blue' when a texture says a team's colour by itself (over 10 % clearly red or blue pixels), else ''."""
    c = np.asarray(rgb).reshape(-1, 3)
    r, g, b = c[:, 0], c[:, 1], c[:, 2]
    red = float(((r > .3) & (r > 2.2 * g) & (r > 2.2 * b)).mean())
    blue = float(((b > .18) & (b > 1.5 * r) & (b > 1.35 * g)).mean())
    return "red" if red > .1 and red > 3 * blue else "blue" if blue > .1 and blue > 3 * red else ""


FIXTURES = ("recessed", "lamp", "strip", "diamond", "torch")


def wall_light(w: Wall, u: float, z: float, style: str, T: dict, tex_size, brightness=150, radius=20, hue=32,
               saturation=150, team=None) -> list[tuple]:
    """Fixture on a wall, centred at (u, z), with its light in front."""
    if style not in FIXTURES:
        raise ValueError(f"fixture style must be one of {FIXTURES}")
    out: list[tuple] = []
    g = "DetailFixture"

    def rect(a, b, cu=u, cz=z):
        return [(cu - a / 2, cz - b / 2), (cu + a / 2, cz - b / 2), (cu + a / 2, cz + b / 2), (cu - a / 2, cz + b / 2)]
    if style in ("recessed", "lamp"):
        tex, lw, lh = T["wall_light"]
        su, sv = tex_size(tex)
        if style == "recessed":  # niche with a frame round it (Anvil)
            n = w.panel(rect(lw, lh), 0, -8, "subtract", T["trim"], g)
            out.append(w.lit_face(n, tex, su, sv, lw, lh, u, z, -8))
            f = 8
            for r in ([(u - lw / 2 - f, z - lh / 2), (u - lw / 2, z - lh / 2), (u - lw / 2, z + lh / 2), (u - lw / 2 - f, z + lh / 2)],
                      [(u + lw / 2, z - lh / 2), (u + lw / 2 + f, z - lh / 2), (u + lw / 2 + f, z + lh / 2), (u + lw / 2, z + lh / 2)],
                      rect(lw + 2 * f, f, u, z + lh / 2 + f / 2), rect(lw + 2 * f, f, u, z - lh / 2 - f / 2)):
                out.append(w.trim_face(w.panel(r, 0, 4, "semisolid", T["bracket"], g), T["bracket"], u, z))
        else:
            b = w.panel(rect(lw, lh), 0, 8, "semisolid", T["bracket"], g)
            out.append(w.lit_face(b, tex, su, sv, lw, lh, u, z, 8))
    elif style in ("strip", "diamond"):  # light cut into the wall itself (Nuance99)
        shapes = [rect(8, 96)] if style == "strip" else [
            [(u - 12, z), (u, z - 24), (u + 12, z), (u, z + 24)], rect(8, 40, u, z + 52), rect(8, 40, u, z - 52)]
        su, sv = tex_size(GLOW)
        for q in shapes:
            out.append(w.lit_face(w.panel(q, 0, -8, "subtract", T["relief"], g), GLOW, su, sv, 64, 64, u, z, -8))
    else:  # torch: bracket plate, bowl and fire (Iztac); above head height, 28 deep
        out.append(w.panel(rect(16, 32, u, z - 24), 0, 4, "semisolid", T["bracket"], g))
        lo_ = [(u - 6, 4), (u + 6, 4), (u + 6, 16), (u - 6, 16)]
        hi_ = [(u - 14, 4), (u + 14, 4), (u + 14, 28), (u - 14, 28)]
        out.append(solid(loft([w.at(a, s, z - 20) for a, s in lo_], [w.at(a, s, z - 4) for a, s in hi_]),
                         "semisolid", T["bracket"], g))
        out += flame(w.at(u, 16, z - 6), T, tex_size)
    out.append(light(w.at(u, 32, z + (16 if style == "torch" else 0)), brightness, radius, hue, saturation, team))
    return out


# --------------------------------------------------------------------------- reliefs and broken brickwork
def _mir(ps):
    return ps + [[(-x, y) for x, y in reversed(p)] for p in ps]


# Outlines in a unit frame (x -1..1, y -1..1). raised: [outline, depth share]; carved: cut into the wall.
RELIEFS: dict[str, dict] = {
    "skull": {
        "raised": [([(-.8, .3), (.8, .3), (.8, .6), (.5, 1), (-.5, 1), (-.8, .6)], .75)]
        + [(p, .5) for p in _mir([[(.6, -.1), (.8, -.1), (.8, .1), (.6, .1)]])]
        + [(p, .6) for p in _mir([[(.12, -.45), (.5, -.45), (.8, -.1), (.12, -.1)]])]
        + [([(-.8, .1), (-.15, .1), (-.15, .3), (-.8, .3)], 1.), ([(.15, .1), (.8, .1), (.8, .3), (.15, .3)], 1.),
           ([(-.15, -.1), (.15, -.1), (.15, .3), (-.15, .3)], .85),
           ([(-.5, -.6), (.5, -.6), (.5, -.45), (-.5, -.45)], .7),
           ([(-.5, -1), (.5, -1), (.5, -.85), (-.5, -.85)], .7)]
        + [([(x, -.85), (x + .16, -.85), (x + .16, -.6), (x, -.6)], .55) for x in (-.48, -.28, -.08, .12, .32)],
        "carved": _mir([[(.18, -.08), (.57, -.08), (.57, .08), (.18, .08)]])},
    "fangs": {  # Iztac's pillar face, simplified: slanted eyes, a brow stone and long teeth
        "raised": [], "carved": _mir([[(.25, .55), (.45, .45), (.95, .8), (.7, 1)], [(.3, -.7), (.42, .3), (.18, .3)],
                                      [(.6, -.4), (.72, .3), (.48, .3)]])
        + [[(0, .3), (.14, .45), (0, .65), (-.14, .45)], [(0, -1), (.07, .15), (-.07, .15)]]},
    "chevrons": {"raised": [], "carved": [q for y in (.55, 0, -.55) for q in _mir(
        [[(0, y), (.9, y + .3), (.9, y + .48), (0, y + .18)]])]},
    "sunburst": {"raised": [], "carved": [[(.3, -.12), (.3, .12), (.12, .3), (-.12, .3), (-.3, .12), (-.3, -.12), (-.12, -.3), (.12, -.3)]]
                 + [[(.45 * math.cos(a - .12), .45 * math.sin(a - .12)), (math.cos(a), math.sin(a)),
                     (.45 * math.cos(a + .12), .45 * math.sin(a + .12))] for a in [math.pi / 4 * k for k in range(8)]]},
}


def relief(w: Wall, sp: Space, u, z, width, height, design, depth, T, tex_size, glow: bool, texture="", brightness=120,
           hue=0, saturation=255, team=None) -> list[tuple]:
    if design not in RELIEFS:
        raise ValueError(f"design must be one of {list(RELIEFS)}")
    P = np.array([w.at(u + a * width / 2, s, z + b * height / 2) for a in (-1, 0, 1) for b in (-1, 0, 1)
                  for s in (-depth - 12, 4)])
    st = sp.state(P).reshape(9, 2)
    if (st[:, 0] == OPEN).any():
        raise ValueError(f"The wall behind the relief is not solid over {width:.0f} x {height:.0f}, {depth + 12:.0f} deep")
    if (st[:, 1] != OPEN).any():
        raise ValueError("Something is in front of the relief area (or the point / facing is not on a wall)")
    tex = texture or T["relief"]

    def out2(p):
        # 4uu grid: off-grid cuts leave slivers, and UE1 then drops wall polygons
        q = [(round((u + x * width / 2) / 4) * 4, round((z + y * height / 2) / 4) * 4) for x, y in p]
        return [v for i, v in enumerate(q) if v != q[i - 1]]
    out = []
    su, sv = tex_size(GLOW)
    for p in RELIEFS[design]["carved"]:
        b = w.panel(out2(p), 0, -depth, "subtract", tex, "DetailRelief")
        out.append(w.lit_face(b, GLOW, su, sv, 64, 64, u, z, -depth) if glow else b)
    for p, k in RELIEFS[design]["raised"]:
        out.append(w.panel(out2(p), 0, max(4, round(depth * k)), "semisolid", tex, "DetailRelief"))
    if glow or team is not None:
        out.append(light(w.at(u, 48, z), brightness, 14, hue, saturation, team))
    return out


def broken_bricks(w: Wall, sp: Space, u, z, width, height, brick, density, depth, seed, T, wall_texture, floor_z,
                  rubble: bool) -> list[tuple]:
    """Bricks missing from a running bond (densest in the middle), a few pushed out, loose ones on the floor."""
    rng = random.Random(seed)
    bw, bh = brick
    out: list[tuple] = []
    rows, cols = max(1, int(height // bh)), max(1, int(width // bw))
    z0 = z - rows * bh / 2
    gone = 0
    for r in range(rows):
        for c in range(-1, cols + 1):
            a = u - cols * bw / 2 + c * bw + (bw / 2 if r % 2 else 0)
            mu, mz = a + bw / 2, z0 + (r + .5) * bh
            q = math.hypot((mu - u) / (width / 2), (mz - z) / (height / 2))
            if q > 1:
                continue
            pr = density * (1.3 - q)
            x = rng.random()
            cut = rng.choice((0.5, 0.75, 1.0)) * depth
            P = np.array([w.at(mu + i * bw / 2, s, mz + j * bh / 2) for i in (-1.2, 0, 1.2) for j in (-1.2, 0, 1.2)
                          for s in (-depth - 12, 9)])
            st = sp.state(P).reshape(9, 2)
            if (st[:, 0] == OPEN).any() or (st[:, 1] != OPEN).any():
                continue
            rect = [(a, mz - bh / 2), (a + bw, mz - bh / 2), (a + bw, mz + bh / 2), (a, mz + bh / 2)]
            if x < pr:
                out.append(w.panel(rect, 0, -round(cut), "subtract", T["rubble"], "DetailBrickHole"))
                gone += 1
            elif x > 1 - 0.12 * density:
                out.append(w.panel(rect, 0, 8, "semisolid", wall_texture, "DetailBrickOut"))
    if rubble and gone:
        # loose bricks lie at most 16 high (players step over them) and clear of each other
        placed: list[tuple] = []
        for _ in range(40):
            if len(placed) >= min(5, 1 + gone // 3):
                break
            pu, ps = u + rng.uniform(-.6, .6) * width, rng.uniform(32, 112)
            if any(math.dist((pu, ps), q) < bw * 1.4 for q in placed):
                continue
            h = 16 if bh >= 24 else 8
            x, y, _ = w.at(pu, ps, 0)
            R = bw * .6
            P = np.array([(x + R * i, y + R * j, floor_z + k) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-4, 4, 40)])
            st = sp.state(P).reshape(9, 3)
            if (st[:, 0] == OPEN).any() or (st[:, 1:] != OPEN).any():
                continue
            placed.append((pu, ps))
            out.append(("brush", dict(shape="box", csg="semisolid", location=[round(x), round(y), floor_z + h / 2],
                                      size=[round(bw * .75), round(bh * .75), h], yaw=rng.randrange(0, 180, 5),
                                      texture=wall_texture, group="DetailBrickLoose")))
    return out


# --------------------------------------------------------------------------- pipes, ribs, bridges, floors
def pipe(sp: Space, points: list, radius: float, T: dict, tex_size, joint: float = 256, hangers: bool = True,
         texture: str = "") -> tuple[list[tuple], list[str]]:
    """Octagonal pipe along axis-parallel points: mitred bends, collars every `joint` uu, straps to the ceiling."""
    r = float(round(radius))
    q = float(round(r * math.tan(math.pi / 8)))
    oct8 = lambda R, Q: [(R, -Q), (R, Q), (Q, R), (-Q, R), (-R, Q), (-R, -Q), (-Q, -R), (Q, -R)]  # noqa: E731
    pts = [np.array(p, float) for p in points]
    if len(pts) < 2:
        raise ValueError("a pipe needs at least two points")
    dirs = []
    for a, b in zip(pts, pts[1:]):
        v = b - a
        if (np.abs(v) > 1e-6).sum() != 1:
            raise ValueError(f"Pipe segments must be parallel to an axis: {a.tolist()} -> {b.tolist()}")
        if np.abs(v).sum() < 4 * r:
            raise ValueError(f"Pipe segment {a.tolist()} -> {b.tolist()} is too short for radius {radius}")
        dirs.append(v / np.abs(v).sum())
    if any(abs(float(a @ b)) > 1e-6 for a, b in zip(dirs, dirs[1:])):
        raise ValueError("consecutive pipe segments must turn by 90 degrees (merge straight ones)")
    tex, out, notes = texture or T["pipe"], [], []
    for i, dv in enumerate(dirs):
        k = int(np.argmax(np.abs(dv)))
        o = [j for j in range(3) if j != k]
        a, b = pts[i], pts[i + 1]
        L = float(np.abs(b - a).sum())

        def ring(R, Q, s, turn=None):
            res = []
            for m, n in oct8(R, Q):
                c = np.zeros(3)
                c[o[0]], c[o[1]] = m, n
                t = s if turn is None else s - float(c @ turn)
                res.append(tuple(a + dv * t + c))
            return res
        S = np.array([a + dv * t for t in np.arange(r, L - r, 16)])
        hid = float((sp.state(S) != OPEN).mean()) if len(S) else 0
        if hid > 0.5:
            notes.append(f"segment {i} runs mostly inside solid ({hid:.0%})")
        n = int((L - 2 * r - 32) // joint)
        first = (L - (n - 1) * joint) / 2 if n else 0
        cuts = [round((first + j * joint) / 8) * 8 for j in range(n)]
        # each bend lies in the plane that halves the angle: shift every corner along the pipe
        prev, pt = 0.0, (-dirs[i - 1] if i else None)
        nt = dirs[i + 1] if i + 1 < len(dirs) else None
        for c in cuts + [None]:
            end = L if c is None else c - 8
            out.append(along(solid(loft(ring(r, q, prev, pt), ring(r, q, end, nt if c is None else None)), "semisolid", tex,
                                   "DetailPipe"), dv, tex_size, 8 * q, wrap=True))
            if c is None:
                break
            out.append(solid(loft(ring(r + 4, q + 2, c - 8), ring(r + 4, q + 2, c + 8)), "semisolid", T["collar"], "DetailPipe"))
            if hangers and k != 2:
                m = a + dv * c
                up = np.arange(m[2] + r + 5, m[2] + r + 200, 1.0)
                st = sp.state(np.array([(m[0], m[1], zz) for zz in up]))
                hit = np.flatnonzero(st != OPEN)
                if len(hit) and 4 <= hit[0]:
                    zt = round(float(up[hit[0]]))
                    lo = [m[0] - 4, m[1] - 4, m[2] + r + 4]
                    out.append(box(lo, [m[0] + 4, m[1] + 4, zt], "semisolid", T["collar"], "DetailPipe"))
            prev, pt = c + 8, None
    return out, notes


def ribs(sp: Space, start, end, floor_z, width, height, spacing, style, thickness, depth, T, tex_size,
         lights: bool, brightness, hue, saturation, team) -> tuple[list[tuple], int, float]:
    """Portal frames along a passage (Anvil's metal beams), with lamps between them."""
    L = math.dist(start, end)
    ang = math.degrees(math.atan2(end[1] - start[1], end[0] - start[0]))
    if abs(ang / 90 - round(ang / 90)) > 1e-6:
        raise ValueError("ribs run along +-X or +-Y passages")
    ang = round(ang / 90) * 90
    pr = flair.frame_profile(width, height, thickness, None, style, None, 8, shaped_hole=False)
    if pr["clear_width"] < 160 or pr["clear_height"] < 160:
        raise ValueError(f"Ribs leave only {pr['clear_width']:.0f} x {pr['clear_height']:.0f} clear (>= 160 x 160)")
    r = math.radians(ang)
    f = (round(math.cos(r)), round(math.sin(r)))
    a = (-f[1], f[0])
    n = max(1, round(L / spacing))
    pos = [round((L * (i + .5) / n) / 8) * 8 for i in range(n)]
    out, made = [], 0

    def pt(s, u, z):
        return (start[0] + s * f[0] + u * a[0], start[1] + s * f[1] + u * a[1], z)
    for s in pos:
        w2 = width / 2
        chk = [pt(s + o, k * (w2 + 3), floor_z + z) for o in (-depth / 2 + 1, depth / 2 - 1) for k in (-1, 1)
               for z in (8, height / 2, height - 8)]
        inn = [pt(s + o, k * (w2 - 3), floor_z + z) for o in (-depth / 2 + 1, depth / 2 - 1) for k in (-1, 0, 1)
               for z in (8, height / 2, height - 3)]
        if (sp.state(np.array(chk)) == OPEN).any() or (sp.state(np.array(inn)) != OPEN).any():
            continue  # a side opening or something else here: leave the rib out
        made += 1
        for p in pr["lining"]:
            c, polys = flair.extrude_profile(p, s - depth / 2, s + depth / 2, ang)
            out.append(("brush", dict(shape="mesh", csg="semisolid", location=[start[0] + c[0], start[1] + c[1], floor_z + c[2]],
                                      polys=[[list(v) for v in q.verts] for q in polys],
                                      texture=T["relief"] if T["name"] == "ancient" else T["beam"],
                                      group="DetailRib", wall_base=floor_z)))
    if lights:
        _, lw, lh = T["ceiling_light"]
        for s0, s1 in zip(pos, pos[1:]):
            x, y, _ = pt((s0 + s1) / 2, 0, 0)
            long_x = f[0] != 0
            w, h = (max(lw, lh), min(lw, lh)) if long_x else (min(lw, lh), max(lw, lh))
            if (sp.state(np.array([(x, y, floor_z + height + 4)])) != OPEN).all() and \
                    (sp.state(np.array([(x, y, floor_z + height - 6)])) == OPEN).all():
                out += ceiling_light((round(x), round(y)), floor_z + height, w, h, T, tex_size, brightness, hue, saturation, team, floor_z)
    return out, made, pr["clear_width"]


def bridge(start, end, z, width, T, tex_size, deck: str, edge: str, struts: bool, sp: Space) -> list[tuple]:
    """Walkway with a readable structure: deck, side girders and cross beams underneath, kerb or railing."""
    k = 0 if abs(end[0] - start[0]) > abs(end[1] - start[1]) else 1
    if abs(end[1 - k] - start[1 - k]) > 1e-6:
        raise ValueError("bridges run along X or Y")
    a, b = sorted((start[k], end[k]))
    c, w2 = start[1 - k], width / 2

    def bx(p0, p1, q0, q1, z0, z1, csg, tex, group="DetailBridge", run=None, **kw):
        lo, hi = [0, 0, z0], [0, 0, z1]
        lo[k], hi[k], lo[1 - k], hi[1 - k] = p0, p1, c + q0, c + q1
        b_ = box(lo, hi, csg, tex, group, **kw)
        if run is None:
            return b_
        d_ = [0, 0, 0]
        d_[k if run else 1 - k] = 1
        return along(b_, d_, tex_size, z1 - z0)
    out = []
    if deck == "grate":
        out.append(bx(a, b, -w2 + 16, w2 - 16, z - 8, z, "semisolid", T["grate"], poly_flags=PF_MASKED | PF_TWOSIDED))
    else:
        out.append(bx(a, b, -w2 + 16, w2 - 16, z - 16, z, "semisolid", T["beam"], face_textures={"top": T["deck"]}))
    under = z - (8 if deck == "grate" else 16)
    for s in (-1, 1):
        q = sorted((s * w2, s * (w2 - 16)))
        out.append(bx(a, b, *q, z - 32, z, "semisolid", T["beam"], run=True))
        if edge == "kerb":
            out.append(bx(a, b, *sorted((s * w2, s * (w2 - 8))), z, z + 12, "semisolid", T["trim"], run=True))
        elif edge == "rail":
            r = sorted((s * w2, s * (w2 - 8)))
            out.append(bx(a, b, *r, z + 40, z + 48, "semisolid", T["trim"], run=True))
            n = max(2, round((b - a) / 128) + 1)
            for i in range(n):
                p = min(max(a + (b - a) * i / (n - 1) - 4, a), b - 8)
                out.append(bx(p, p + 8, *r, z, z + 40, "semisolid", T["trim"], tex_scale=0.25))
    n = max(1, round((b - a) / 128) - 1)
    for i in range(n):
        p = round((a + (b - a) * (i + 1) / (n + 1)) / 8) * 8
        out.append(bx(p - 8, p + 8, -w2 + 16, w2 - 16, z - 32, under, "semisolid", T["beam"], run=False))
    if struts:
        for end_, sg in ((a, 1), (b, -1)):
            size = 96
            P = []
            for q in (-w2 + 8, w2 - 8):
                for t, zz in ((-3, z - 32 - size), (-3, z - 40), (4, z - 32 - size), (size / 2, z - 32 - size / 2 - 8)):
                    v = [0, 0, zz]
                    v[k], v[1 - k] = end_ + sg * t, c + q
                    P.append(v)
            s = sp.state(np.array(P)).reshape(2, 4)
            if (s[:, :2] == OPEN).any() or (s[:, 2:] != OPEN).any():
                continue  # no wall to brace against
            for q0, q1 in ((-w2, -w2 + 16), (w2 - 16, w2)):
                def v3(t, zz, q):
                    v = [0, 0, zz]
                    v[k], v[1 - k] = end_ + sg * t, c + q
                    return tuple(v)
                sec = [(0, z - 32 - size - 24), (size + 24, z - 32), (size, z - 32), (0, z - 32 - size)]
                out.append(solid(loft([v3(t, zz, q0) for t, zz in sec], [v3(t, zz, q1) for t, zz in sec]), "semisolid",
                                 T["beam"], "DetailBridge"))
                dv = [0, 0, 1]
                dv[k] = sg
                along(out[-1], dv, tex_size, 24)
    return out
