"""
UnrealEd (UT99 v469) map-building MCP server.

Claude describes geometry (CSG brushes), zones (+ zone portals), lights and player starts.
The server keeps the map as a JSON project, renders wireframe previews, writes T3D for
UnrealEd's File > Import, and can build a finished .unr headlessly through UCC.exe.
"""
from __future__ import annotations

import json
import math
import random
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.fastmcp import FastMCP, Image  # noqa: E402

import ucc  # noqa: E402
import analysis  # noqa: E402
import autofix  # noqa: E402
import bspcheck  # noqa: E402
import metrics as mmetrics  # noqa: E402
import pads
import propkit
import skeleton
import stands
import faults
import variety
import tops
import walkways
import rules  # noqa: E402
import texalign  # noqa: E402
import texpkg  # noqa: E402
import tight
import unrbsp  # noqa: E402
import patch as pmode  # noqa: E402
import review as mreview  # noqa: E402
import layout as mlayout  # noqa: E402
import assets as massets  # noqa: E402
import flair  # noqa: E402
import mass  # noqa: E402
import skies  # noqa: E402
import detail  # noqa: E402
import render3d  # noqa: E402
import mapgen  # noqa: E402
from t3dimport import import_t3d  # noqa: E402
from mapgen import PF_AUTOUPAN, PF_AUTOVPAN, PF_FAKEBACKDROP, PF_UNLIT, PF_INVISIBLE, PORTAL_FLAGS, PF_PORTAL, PF_TWOSIDED, PF_NOTSOLID, PF_TRANSLUCENT, MapDoc, ZONE_CLASSES  # noqa: E402
from preview import render  # noqa: E402

HERE = Path(__file__).resolve().parent
PROJECTS = HERE / "projects"
OUTPUT = HERE / "output"
PROJECTS.mkdir(exist_ok=True)
OUTPUT.mkdir(exist_ok=True)

INSTRUCTIONS = """
Builds Unreal Tournament (UT99 v469) maps as BSP/CSG brushes. Workflow:
new_map -> add geometry/zones/lights/spawns (prefer `batch` for many ops) -> preview (look at it!) ->
analyze_map (fast zoning check: sealed regions, portals that don't seal + leak paths, actors in solid) -> fix ->
build_map (verification build with probe points; automatically fixes zone bleeding / BSP errors with the classic
UnrealEd remedies - portal re-create/re-order/enlarge/nudge, geometry-preserving brush reordering, BSP settings -
then the final build). Report applied fixes to the user. export_t3d gives a file for UnrealEd File > Import.
BSP hygiene: keep every vertex on the grid, avoid slivers and near-coplanar overlapping faces, prefer semisolid for
detail (pillars, trim) so it doesn't cut the BSP, and make zone portals cover their opening completely.

World model: the world starts SOLID. 'subtract' brushes carve playable space; 'add' brushes put solid back
(pillars, platforms, steps); 'semisolid' = solid detail that doesn't cut BSP (good for pillars/trim);
brush ORDER MATTERS (later brushes apply on top of earlier ones), so carve rooms first, then add detail.
Units: Unreal units (uu). Z is up. Player: collision radius 17, height 78 (eye ~ 66); max step-up 24;
normal jump ~ 64; jump-boots/dodge-jump ~ 100. Comfortable corridor >= 192 wide x 192 tall; instagib arenas are big
and open (rooms 1024-3072 across, 384-1024 tall) with long sightlines and multiple height levels. Keep coordinates on
a 16uu grid (the server snaps to the map grid). Brushes that only touch must share exact coordinates.

Zones: a ZONE is a region fully sealed off by solid geometry and ZONE PORTAL sheets. Put a portal sheet across
every opening between two zones (corridor cross-section, doorway, top of a lava pit) - it must cover the opening
completely (edges flush with or extending into walls). Then put exactly one zone actor (add_zone) inside each sealed
region. add_corridor(portal=True) and add_hazard_pit do this for you. Max 63 zones per map.

Look: bare boxes look bland. After all geometry, finish every room with dress_room (vary walls, ceiling and fixtures per
room), add a few of add_ribs / add_pipe / add_bridge / add_lift / add_grate_floor / add_low_platform / add_relief /
add_broken_bricks to fit the theme, and give each base its team colour (tint_base, dress_room(team=...)) before
mirror_map, which swaps red and blue. After build_map, look at the result with render_view.
Lights: radius is the UT LightRadius byte; real reach ~ 25*(radius+1) uu. saturation 255 = white, 0 = fully
coloured; hue 0=red, 32=orange/yellow, 80=green, 128=cyan, 160=blue, 200=purple. Brightness 0-255.
Typical: brightness 150-220, radius 20-48, placed ~64uu below ceilings; zones can also have ambient light.
Textures are 'Package.Name' or 'Package.Group.Name' (see list_texture_packages / list_textures).
iCTF (InstaGib CTF, 5v5, 15 min): new_map(gametype='ctf'), build one base half incl. add_flag + 8+ spawns,
mirror_map for the other team, then map_metrics to score against community rules (load the ictf-map-design skill
for the design guide).
EXISTING maps: open_existing_map(path, new_name) = patch mode. The original export is kept verbatim; change its actors
with list_actors / remove_actors / move_actors / set_actor_properties, add new elements with the normal tools (new
brushes without a texture inherit the original's texture + alignment), build_map verifies against the author's own
build and saves under the new name (never over the original).
"""

mcp = FastMCP("unrealed", instructions=INSTRUCTIONS)

STATE: dict = {"doc": None, "name": None, "patch": None}


# ---------------------------------------------------------------- helpers
def doc() -> MapDoc:
    if STATE["doc"] is None:
        raise RuntimeError("No map open. Call new_map or open_map first.")
    return STATE["doc"]


def save():
    if STATE.get("patch") is not None:
        STATE["patch"].overlay = STATE["doc"]
        STATE["patch"]._bdoc_combined = None
        (PROJECTS / f"{STATE['name']}.patch.json").write_text(STATE["patch"].to_json(), encoding="utf-8")
    elif STATE["doc"] is not None:
        (PROJECTS / f"{STATE['name']}.json").write_text(STATE["doc"].to_json(), encoding="utf-8")


def patch_project() -> "pmode.PatchProject | None":
    return STATE.get("patch")


def whole() -> MapDoc:
    """The complete map for previews and checks: the project, or in patch mode original + edits combined."""
    pp = patch_project()
    return pp.combined_doc() if pp is not None else doc()


def _safe_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_\-\[\]]+", name):
        raise ValueError("Map name may only contain letters, digits, _ - [ ]")
    return name


def _faces(csg: str, floor, walls, ceiling) -> dict:
    ft = {}
    up, down = ("bottom", "top") if csg == "subtract" else ("top", "bottom")
    if floor:
        ft[up] = floor
    if ceiling:
        ft[down] = ceiling
    if walls:
        ft["sides"] = walls
    return ft


def _box_minmax(mn, mx):
    d = doc()
    a = [d.snap(v) for v in mn]
    b = [d.snap(v) for v in mx]
    lo = [min(a[i], b[i]) for i in range(3)]
    hi = [max(a[i], b[i]) for i in range(3)]
    if any(hi[i] - lo[i] <= 0 for i in range(3)):
        raise ValueError(f"Box has zero size after snapping: min={lo} max={hi}")
    return [(lo[i] + hi[i]) / 2 for i in range(3)], [hi[i] - lo[i] for i in range(3)]


def _desc(e) -> str:
    p = e.params
    if e.kind == "brush":
        s = p["shape"]
        loc = [round(v) for v in p["location"]]
        extra = ""
        if s in ("box", "wedge"):
            sz = p["size"]
            mn = [round(loc[i] - sz[i] / 2) for i in range(3)] if not p.get("yaw") else None
            mx = [round(loc[i] + sz[i] / 2) for i in range(3)] if not p.get("yaw") else None
            extra = f" min={mn} max={mx}" if mn else f" center={loc} size={sz} yaw={p.get('yaw')}"
        elif s == "cylinder":
            extra = f" center={loc} r={p['radius']} h={p['height']} sides={p.get('sides', 8)}"
        elif s == "sheet":
            extra = f" center={loc} {p['width']}x{p['height']} normal={p['axis']} yaw={p.get('yaw', 0)}"
        else:
            extra = f" center={loc}"
        kind = "zone-portal" if p.get("poly_flags", 0) & PF_PORTAL else p.get("csg")
        grp = f" group={p['group']}" if p.get("group") else ""
        tex = f" tex={p.get('texture')}" if p.get("texture") else ""
        return f"#{e.id} {kind} {s}{extra}{grp}{tex}"
    rest = {k: v for k, v in p.items() if k != "location"}
    return f"#{e.id} {e.kind} at {[round(v) for v in p['location']]} {json.dumps(rest) if rest else ''}"


def _added(*els) -> str:
    save()
    return "Added: " + "; ".join(_desc(e) for e in els)


# ---------------------------------------------------------------- map management
@mcp.tool()
def new_map(name: str, title: str = "", author: str = "Claude", default_texture: str = "", grid: float = 16,
            gametype: str = "ctf", theme: str = "", accent: str = "") -> str:
    """Start a new map project. name = file name without extension, e.g. 'CTF-Foundry' (iCTF) or 'DM-Foundry'.
    gametype: 'ctf' (default; needs add_flag for both teams) or 'dm'.
    default_texture is used for any surface without an explicit texture (e.g. 'Ancient.A_bs3').
    theme: 'tech', 'industrial', 'ancient' or 'alien' (organic hull or hive: ramps instead of stairs, round rooms, ribs) = the texture roles the detail tools (dress_room, add_pipe, add_ribs ...)
    use; empty = guessed from the textures.
    accent: where the bases carry their team colour: 'belt' | 'plinth' | 'pillars' | 'wainscot' | 'cornice' | 'bays' | 'banners' | 'lights'
    (lights and emblems only). Empty = one that the latest projects don't use: the same coloured stripe in every map looks generated."""
    if theme and theme not in detail.THEMES:
        raise ValueError(f"theme must be one of {list(detail.THEMES)}")
    if accent and accent not in detail.ACCENTS:
        raise ValueError(f"accent must be one of {list(detail.ACCENTS)}")
    name = _safe_name(name)
    if (PROJECTS / f"{name}.json").exists():
        return f"Project '{name}' already exists - use open_map('{name}') or choose another name."
    m = MapDoc(title or name, author, grid)
    m.default_texture = default_texture
    if gametype not in ("ctf", "dm"):
        raise ValueError("gametype must be 'ctf' or 'dm'")
    m.gametype = gametype
    m.theme = theme
    m.accent = accent or _fresh_accent()
    STATE.update(doc=m, name=name, patch=None)
    save()
    return f"New map '{name}' created (grid {grid}, team colour on: {m.accent}). {_ways_note()}"


def _ways_up(n: int = 8) -> list[dict]:
    """Lifts and bouncers of the n latest map projects, newest first, without the open one."""
    out = []
    for f in sorted(PROJECTS.glob("*.json"), key=lambda f: -f.stat().st_mtime):
        if f.stem == STATE.get("name") or f.name.endswith(".patch.json"):
            continue
        try:
            els = json.loads(f.read_text(encoding="utf-8"))["elements"]
        except (ValueError, OSError, KeyError, TypeError):
            continue
        K = [e["params"] for e in els if e["kind"] == "kicker"]
        out.append({"lifts": sum(e["kind"] == "mover" for e in els), "target": sum(not k.get("keep_speed") for k in K),
                    "up": sum(bool(k.get("keep_speed")) for k in K), "pads": [k["pad"] for k in K if k.get("pad")]})
        if len(out) == n:
            break
    return out


def _ways_note() -> str:
    """What the last maps used to get up, against the played maps (research/ways_up.json): 28 of 34 generated maps had lifts, 4 had bouncers."""
    W = _ways_up()
    if len(W) < 3:
        return ""
    lift, kick = sum(w["lifts"] > 0 for w in W), sum(w["target"] + w["up"] > 0 for w in W)
    t, u = sum(w["target"] > 0 for w in W), sum(w["up"] > 0 for w in W)
    tip = ["no lift on this map: ramps, planks, drops or a bouncer instead"] if lift > len(W) / 2 else []
    tip += ["give it bouncers" + (" that only throw up (keep_speed=True)" if t > u else " that throw at a target" if u > t else "")] if kick < len(W) / 2 else []
    return (f"Ways up on your last {len(W)} maps: lifts on {lift}, bouncers on {kick} (throwing at a target {t}, straight up {u}). Played maps: lifts 15 of 28, bouncers "
            "17 of 28, neither 5 of 28." + (" So: " + "; ".join(tip) + "." if tip else ""))


def _fresh_accent() -> str:
    """The team accent that was used longest ago in the latest projects."""
    used = []
    for f in sorted(PROJECTS.glob("*.json"), key=lambda f: -f.stat().st_mtime)[:8]:
        try:
            used.append(json.loads(f.read_text(encoding="utf-8")).get("accent") or "belt")
        except (ValueError, OSError, AttributeError):
            continue
    return max(detail.ACCENTS, key=lambda a: used.index(a) if a in used else 99)


@mcp.tool()
def open_map(name: str) -> str:
    """Open an existing map project (a generated map, or a patch project made by open_existing_map)."""
    f = PROJECTS / f"{_safe_name(name)}.json"
    fp = PROJECTS / f"{name}.patch.json"
    if fp.exists():
        pp = pmode.PatchProject.from_json(fp.read_text(encoding="utf-8"))
        STATE.update(doc=pp.overlay, name=name, patch=pp)
        return get_map()
    if not f.exists():
        return f"No project '{name}'. Existing: {list_maps()}"
    STATE.update(doc=MapDoc.from_json(f.read_text(encoding="utf-8")), name=name, patch=None)
    return get_map()


@mcp.tool()
def list_maps() -> str:
    """List saved map projects (patch projects of existing maps are marked)."""
    out = []
    for f in sorted(PROJECTS.glob("*.json")):
        if f.name.endswith(".patch.json"):
            try:
                src = Path(json.loads(f.read_text(encoding="utf-8"))["source"]).stem
            except (OSError, ValueError, KeyError):
                src = "?"
            out.append(f"{f.name[:-11]} (patch of {src})")
        else:
            out.append(f.stem)
    return ", ".join(out) or "(none)"


@mcp.tool()
def get_map() -> str:
    """Describe the open map: settings, bounds and every element with its id. In patch mode: the original, the
    edits to its actors, and the new elements (ids >= 100001)."""
    pp = patch_project()
    if pp is not None:
        _, blocks, _, _ = pp.base()
        cls: dict[str, int] = {}
        for b in blocks:
            cls[b["cls"]] = cls.get(b["cls"], 0) + 1
        top = ", ".join(f"{n} {c}" for c, n in sorted(cls.items(), key=lambda x: -x[1])[:10])
        lines = [f"Patch project '{STATE['name']}' of {pp.source} (the original is never modified).",
                 f"Original: {len(blocks)} actors ({top}). Use list_actors to find them by class / position.",
                 f"Removed: {pp.removed or 'none'}",
                 f"Changed: {json.dumps(pp.props) if pp.props else 'none'}",
                 f"Baseline (unmodified rebuild): {json.dumps(pp.baseline) if pp.baseline else 'not run'}",
                 f"{len(pp.overlay.elements)} new elements:"]
        lines += [_desc(e) for e in pp.overlay.elements]
        return "\n".join(lines)
    d = doc()
    b = d.bounds()
    lines = [
        f"Map '{STATE['name']}' title='{d.title}' author='{d.author}' grid={d.grid} default_texture='{d.default_texture}'",
        f"Bounds: {[[round(v) for v in b[0]], [round(v) for v in b[1]]] if b else 'empty'}",
        f"{len(d.elements)} elements:",
    ]
    lines += [_desc(e) for e in d.elements]
    return "\n".join(lines)


@mcp.tool()
def set_map_info(title: str | None = None, author: str | None = None, default_texture: str | None = None, grid: float | None = None,
                 theme: str | None = None, theme_textures: dict | None = None, accent: str | None = None) -> str:
    """Change title / author / default texture / snapping grid (0 disables snapping).
    theme = texture roles for the detail tools ('tech', 'industrial', 'ancient'); theme_textures overrides single
    roles, e.g. {"trim": "Pkg.Name", "beam": ...} (roles: trim, beam, plinth, wainscot, pilaster, ceiling, pipe, collar,
    grate, deck, glass, relief, rubble, bracket; team = the red accent texture and emblem = the red emblem, both with a blue pair in
    detail.TEAM_PAIRS). accent = where the bases carry their colour (see new_map)."""
    d = doc()
    if accent is not None:
        if accent not in ("", *detail.ACCENTS):
            raise ValueError(f"accent must be one of {list(detail.ACCENTS)}")
        d.accent = accent
    if theme is not None:
        if theme and theme not in detail.THEMES:
            raise ValueError(f"theme must be one of {list(detail.THEMES)}")
        d.theme = theme
    if theme_textures is not None:
        bad = [k for k in theme_textures if k not in (*detail.THEMES["tech"], "team", "emblem") or k in ("wall_light", "ceiling_light", "fixture")]
        if bad:
            raise ValueError(f"unknown texture roles {bad}")
        d.theme_textures = {**d.theme_textures, **theme_textures}
    if title is not None:
        d.title = title
    if author is not None:
        d.author = author
    if default_texture is not None:
        d.default_texture = default_texture
    if grid is not None:
        d.grid = grid
    save()
    return "ok"


# ---------------------------------------------------------------- geometry
@mcp.tool()
def add_box(
    min: list[float],
    max: list[float],
    csg: str = "subtract",
    texture: str = "",
    floor_texture: str = "",
    wall_texture: str = "",
    ceiling_texture: str = "",
    group: str = "",
    tex_scale: float = 1.0,
    sky: list[str] | None = None,
) -> str:
    """Axis-aligned box brush from world min corner [x,y,z] to max corner [x,y,z].
    csg: 'subtract' (carve a room/space), 'add' (solid block/platform), 'semisolid' (solid detail), 'nonsolid'.
    floor/wall/ceiling textures override `texture` for those faces (as seen by a player).
    sky=['ceiling'] (or 'walls') makes those faces show the skybox (FakeBackdrop) - needs add_skybox once."""
    c, s = _box_minmax(min, max)
    e = doc().add(
        "brush", shape="box", csg=csg, location=c, size=s, texture=texture,
        face_textures=_faces(csg, floor_texture, wall_texture, ceiling_texture), group=group, tex_scale=tex_scale,
        face_flags=_sky_flags(csg, sky),
    )
    return _added(e)


def _sky_flags(csg: str, sky) -> dict:
    out = {}
    for f in sky or []:
        key = {"ceiling": "top" if csg == "subtract" else "bottom", "floor": "bottom" if csg == "subtract" else "top",
               "walls": "sides"}.get(f)
        if not key:
            raise ValueError("sky faces must be 'ceiling', 'walls' or 'floor'")
        out[key] = PF_FAKEBACKDROP
    return out


def _round_outline(x0, y0, x1, y1, corner: str, size: float, segments: int, each: dict | None = None) -> list[list[float]]:
    """Convex rectangle outline with square / chamfered / rounded corners (counter-clockwise, integer coords).
    each = {"se" | "ne" | "nw" | "sw": size} overrides single corners (+X = east, +Y = north)."""
    if each:
        bad = set(each) - {"se", "ne", "nw", "sw"}
        if bad:
            raise ValueError(f"corners: se, ne, nw, sw - not {sorted(bad)}")
        sz = [min(each.get(k, size if corner != "square" else 0), x1 - x0, y1 - y0) for k in ("se", "ne", "nw", "sw")]
        W, H = x1 - x0, y1 - y0
        if sz[0] + sz[3] > W or sz[1] + sz[2] > W or sz[0] + sz[1] > H or sz[2] + sz[3] > H:
            raise ValueError("the corner cuts overlap: two corners on one side may take at most that side's length")
        n = max(2, segments) if corner == "round" else 1
        pts = []
        for s, (sx, sy), (px, py), a0 in zip(sz, ((-1, 1), (-1, -1), (1, -1), (1, 1)), ((x1, y0), (x1, y1), (x0, y1), (x0, y0)),
                                             (-90, 0, 90, 180)):
            for k in range(n + 1):
                a = math.radians(a0 + 90 * k / n)
                p = [round(px + sx * s + s * math.cos(a)), round(py + sy * s + s * math.sin(a))]
                if not pts or p != pts[-1]:
                    pts.append(p)
        if pts[0] == pts[-1]:
            pts.pop()
        return pts
    if corner == "square" or size <= 0:
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    size = min(size, (x1 - x0) / 2, (y1 - y0) / 2)
    pts = []
    corners = [((x1 - size, y0 + size), -90), ((x1 - size, y1 - size), 0), ((x0 + size, y1 - size), 90),
               ((x0 + size, y0 + size), 180)]
    n = 1 if corner == "chamfer" else max(2, segments)
    for (cx, cy), a0 in corners:
        for k in range(n + 1):
            a = math.radians(a0 + 90 * k / n)
            p = [round(cx + size * math.cos(a)), round(cy + size * math.sin(a))]
            if not pts or p != pts[-1]:
                pts.append(p)
    if pts[0] == pts[-1]:
        pts.pop()
    return pts


@mcp.tool()
def add_room(min: list[float], max: list[float], corner: str = "chamfer", corner_size: float = 128, segments: int = 4,
             csg: str = "subtract", texture: str = "", floor_texture: str = "", wall_texture: str = "",
             ceiling_texture: str = "", group: str = "", sky: list[str] | None = None,
             corners: dict | None = None, shape: str = "", turn: int = 0, cut: float = 0.4) -> str:
    """Room (or block) from min to max with shaped corners - breaks up rectangular geometry for a more natural look.
    corner: 'square' | 'chamfer' (45 deg cut, like the hexagonal outlines players like) | 'round' (arc of `segments`
    faces per corner; 4-6 segments = 15-22 deg each, like Command's corridor corners). corner_size = cut length /
    radius in uu. sky=['ceiling'] for an open-sky room.
    corners = {"ne": 256, "sw": 64, "se": 0} sizes single corners (+X = east, +Y = north): four equal chamfers on every
    room is what makes generated maps look generic. Cut one big corner, leave another square, and add add_alcove bays.
    shape = a floor plan that isn't a rectangle (use one for most big rooms, another one each time): 'L' | 'T' | 'cross' (made of several
    carves, dress each id), 'octagon' | 'hexagon' | 'trapezoid' | 'apse' (half-octagon back, Duku / Nuance99) | 'round' (round back,
    Anfractuous) | 'bent' (two halves leaning against each other). turn = quarter turns counter-clockwise (0: apse / round back and the
    trapezoid's narrow side to the north, the L's missing corner north-east, the T's stem south); cut = share cut away (0.15-0.6).
    Doors go on the straight walls."""
    c, s = _box_minmax(min, max)
    if shape:
        plans = stands.outline(shape, [c[0] - s[0] / 2, c[1] - s[1] / 2], [c[0] + s[0] / 2, c[1] + s[1] / 2], turn, cut)
        els = [_prism(q, c[2] - s[2] / 2, c[2] + s[2] / 2, csg, texture, _faces(csg, floor_texture, wall_texture, ceiling_texture), group) for q in plans]
        for e in els:
            e.params["face_flags"] = _sky_flags(csg, sky)
            e.params["room"] = f"{shape}{els[0].id}"
        return _added(*els)
    x0, y0, x1, y1 = c[0] - s[0] / 2, c[1] - s[1] / 2, c[0] + s[0] / 2, c[1] + s[1] / 2
    pts = _round_outline(x0, y0, x1, y1, corner, corner_size, segments, corners)
    d = doc()
    cx, cy = d.snap(c[0]), d.snap(c[1])
    e = d.add("brush", shape="prism", csg=csg, location=[cx, cy, c[2]], points=[[p[0] - cx, p[1] - cy] for p in pts],
              height=s[2], texture=texture, face_textures=_faces(csg, floor_texture, wall_texture, ceiling_texture),
              group=group, face_flags=_sky_flags(csg, sky))
    return _added(e)


@mcp.tool()
def add_arc_corridor(center: list[float], inner_radius: float, outer_radius: float, start_angle: float,
                     end_angle: float, floor_z: float, height: float = 256, segment_deg: float = 15,
                     csg: str = "subtract", texture: str = "", floor_texture: str = "", wall_texture: str = "",
                     ceiling_texture: str = "", group: str = "") -> str:
    """Curved corridor / rounded corner: ring sector around center [x,y] between the radii, from start_angle to
    end_angle (degrees, 0 = +X, 90 = +Y, counter-clockwise), built from convex segments of ~segment_deg (15 deg like
    Command's corners; vertices on whole units, shared exactly between segments). Use it to round corridor
    corners and stair areas. Width = outer - inner (keep 256-512)."""
    d = doc()
    span = end_angle - start_angle
    n = max(1, int(math.ceil(abs(span) / segment_deg)))
    pts_in, pts_out = [], []
    for k in range(n + 1):
        a = math.radians(start_angle + span * k / n)
        pts_in.append([round(center[0] + inner_radius * math.cos(a)), round(center[1] + inner_radius * math.sin(a))])
        pts_out.append([round(center[0] + outer_radius * math.cos(a)), round(center[1] + outer_radius * math.sin(a))])
    ft = _faces(csg, floor_texture, wall_texture, ceiling_texture)
    els = []
    for k in range(n):
        quad = [pts_in[k], pts_out[k], pts_out[k + 1], pts_in[k + 1]]
        cx = round(sum(p[0] for p in quad) / 4)
        cy = round(sum(p[1] for p in quad) / 4)
        els.append(d.add("brush", shape="prism", csg=csg, location=[cx, cy, floor_z + height / 2],
                         points=[[p[0] - cx, p[1] - cy] for p in quad], height=height, texture=texture,
                         face_textures=ft, group=group or "ArcCorridor"))
    save()
    return f"Added {len(els)} arc segments #{els[0].id}-#{els[-1].id} ({abs(span) / n:.1f} deg each)"


@mcp.tool()
def add_skybox(texture: str = "", width: float = 6144, height: float = 384, pan: str = "u", unlit: bool = True,
               tex_scale: float = 1.0, clouds: str = "", location: list[float] | None = None, design: str = "", turn: float = 0) -> str:
    """Sealed sky room far away from the map with a SkyZoneInfo; every surface flagged sky (add_box/add_room
    sky=[...]) shows it. Built like Duku's: a FLAT, WIDE room (width x width x height) with the sky camera just
    above its floor, so looking up you see one ceiling - its walls stay within ~6 deg of the horizon, below what
    roof openings show (a cube showed its edges and corners overhead: CTF-Slumgate). pan: 'u' | 'v' | 'none' -
    moving sky. tex_scale: 1 keeps a 128px texture at ~20 deg per tile overhead, as on Duku. clouds: optional
    translucent, panning texture for a second layer under the ceiling (Duku: GenFluid.Sky.Skytst7), for depth.
    UnrealEd's 3D view draws sky faces with their own texture, not the sky: check the sky in-game.
    Typical textures: GenFluid.sky.Ntskyt (Duku), SkyBox.Effects.NCld (clouds), SkyBox.Effects.nebula,
    GenFluid.cloud1/cloud2. One skybox per map.
    design = a finished sky after the played maps; without texture and design you get the fitting one your latest maps used least:
      'night' stars, moon, ridge (Duku) | 'day' blue, white clouds | 'overcast' (Klondike) | 'dusk' orange, low sun | 'red' dark red, red moon
      'storm' two layers | 'space' planet and nebulas all round (PryXon) | 'mars' big ochre planet | 'islands' floating rocks | 'city' skyline (Sprinta)
    turn = degrees its moon, planets or towers are turned by: put them where the sky openings look. Match the outdoor lights to the returned hue."""
    d = doc()
    if any(e.kind == "zone" and e.params.get("type") == "sky" for e in d.elements):
        return "Map already has a skybox"
    if not texture:
        design = design or _fresh_sky(detail.map_style(d))
        if design not in skies.SKIES:
            raise ValueError(f"design must be one of {list(skies.SKIES)}")
        cube = skies.SKIES[design].get("cube")
        b = d.bounds()
        mid = location or [0, 0, (b[1][2] if b else 0) + (cube or height) / 2 + 512]
        els, cam = skies.build(d, design, d.snapv(mid), _tex_size, width, height, turn=turn)
        els.append(d.add("zone", type="sky", name="Sky", location=cam))
        hue, sat = skies.SKIES[design]["light"]
        return _added(*els) + f" | sky '{design}': {skies.SKIES[design]['note']}; outdoor lights: hue {hue}, saturation {sat}"
    if height > width / 12:
        raise ValueError("Keep the sky room flat (height <= width / 12): taller rooms show their walls and corners")
    if location is None:
        b = d.bounds()
        top = b[1][2] if b else 0
        location = [0, 0, top + height / 2 + 512]  # close above the map: keeps the analysis grid small
    flags = (PF_UNLIT if unlit else 0) | {"u": PF_AUTOUPAN, "v": PF_AUTOVPAN, "none": 0}[pan]
    c = d.snapv(location)
    box = d.add("brush", shape="box", csg="subtract", location=c, size=[width, width, height], texture=texture,
                poly_flags=flags, tex_scale=tex_scale, group="SkyBox")
    floor = c[2] - height / 2
    els = [box]
    if clouds:  # translucent two-sided non-solid sheet, a little below the ceiling (Duku: PolyFlags 780)
        cf = PF_TRANSLUCENT | PF_TWOSIDED | (PF_UNLIT if unlit else 0) | {"u": PF_AUTOUPAN, "v": PF_AUTOVPAN, "none": PF_AUTOUPAN}[pan]
        els.append(d.add("brush", shape="sheet", csg="nonsolid", location=[c[0], c[1], c[2] + height / 2 - 64],
                         width=width - 64, height=width - 64, axis="z", poly_flags=cf, texture=clouds,
                         tex_scale=tex_scale, group="SkyBox"))
    els.append(d.add("zone", type="sky", name="Sky", location=[c[0], c[1], floor + 32]))
    return _added(*els)


@mcp.tool()
def add_window(min: list[float], max: list[float], group: str = "", glass: bool = False, frame: float = 0,
               theme: str = "") -> str:
    """See-through opening that players cannot pass (Anfractuous-style): carves the opening (e.g. through a wall
    into a lava / slime / sky vista beyond the playable area) and fills it with an invisible semisolid blocker
    (PolyFlags 33, as in Anfractuous). The area behind should be carved separately and stay unreachable.
    glass=True (CTF-Anvil): a visible translucent pane instead; it blocks players and shots, so it can also sit between
    two playable rooms to let them see each other. frame = width of a metal frame round the opening (e.g. 16)."""
    d = doc()
    c, s = _box_minmax(min, max)
    if glass or frame:
        return _glass_window(d, c, s, glass, frame, group, theme)
    hole = d.add("brush", shape="box", csg="subtract", location=c, size=s, group=group or "Windows")
    blk = d.add("brush", shape="box", csg="semisolid", location=c, size=s, poly_flags=PF_INVISIBLE,
                group=(group or "Windows") + "Blocker")
    return _added(hole, blk)


def _glass_window(d: MapDoc, c, s, glass: bool, frame: float, group: str, theme: str) -> str:
    T = detail.theme_of(d, theme)
    if glass:
        detail.fits(T, "glass")
    # the wall's thickness runs along the axis with open space at both ends
    ends = detail.Space(d).state(np.array([[c[i] + sg * (s[i] / 2 + 8) * (i == j) for i in range(3)]
                                           for j in (0, 1) for sg in (-1, 1)])) == 1
    k = 0 if ends[:2].all() and not ends[2:].all() else 1 if ends[2:].all() and not ends[:2].all() else int(s[0] > s[1])
    if 2 * frame + 32 > min(s[1 - k], s[2]):
        raise ValueError("frame is too wide for this opening")
    g = group or "Windows"
    els = [d.add("brush", shape="box", csg="subtract", location=c, size=s, group=g)]
    lo, hi = [c[i] - s[i] / 2 for i in range(3)], [c[i] + s[i] / 2 for i in range(3)]

    def bx(a, b, z0, z1, thick, csg, tex, **kw):
        q0, q1 = [0, 0, z0], [0, 0, z1]
        q0[k], q1[k], q0[1 - k], q1[1 - k] = c[k] - thick / 2, c[k] + thick / 2, a, b
        kind, p = detail.box(q0, q1, csg, tex, g, **kw)
        els.append(d.add(kind, **p))
    a, b, f = lo[1 - k], hi[1 - k], frame
    if f:
        sc = detail.fit_scale(f, _tex_size(T["trim"])[1])
        # 8 proud of the wall on both sides: flush faces would be coplanar with the rooms' walls (dropped polygons)
        bx(a, a + f, lo[2], hi[2], s[k] + 16, "semisolid", T["trim"], tex_scale=sc)
        bx(b - f, b, lo[2], hi[2], s[k] + 16, "semisolid", T["trim"], tex_scale=sc)
        bx(a + f, b - f, lo[2], lo[2] + f, s[k] + 16, "semisolid", T["trim"], tex_scale=sc)
        bx(a + f, b - f, hi[2] - f, hi[2], s[k] + 16, "semisolid", T["trim"], tex_scale=sc)
    if glass:
        bx(a + f, b - f, lo[2] + f, hi[2] - f, 4, "semisolid", T["glass"], poly_flags=PF_TRANSLUCENT)
    else:
        bx(a + f, b - f, lo[2] + f, hi[2] - f, s[k], "semisolid", "", poly_flags=PF_INVISIBLE)
    return _added(*els)


# Frame textures that stand out from the wall (the user: most community frames differ from the wall around them).
# The first one that isn't the wall's own texture is used.
FRAME_TEXTURES = {
    "ancient": ["Ancient.Base.STONTSTC", "Ancient.Base.CRACKS1"],  # pale carved stone against coloured A_bs walls
    "tech": ["Metalmys.MysMetl2", "UTtech1.Base.metals5"],  # dark plated metal / worn metal trim
}


def _wall_texture_at(d: MapDoc, pt: list[float]) -> str:
    """Wall texture of the last carve (subtract box / mesh) whose bounding box holds pt."""
    for e in reversed(d.elements):
        if e.kind != "brush" or e.params.get("csg") != "subtract" or e.params.get("group") == "DoorFrames":
            continue
        loc, polys = d.brush_polys(e)
        vs = [mapgen.add(loc, v) for poly in polys for v in poly.verts]
        if all(min(v[i] for v in vs) <= pt[i] <= max(v[i] for v in vs) for i in range(3)):
            ft = e.params.get("face_textures") or {}
            return ft.get("sides") or ft.get("walls") or e.params.get("texture") or d.default_texture
    return d.default_texture


def _frame_texture(d: MapDoc, wall: str) -> str:
    if getattr(d, "theme", ""):  # the map's own style decides, not the package of one wall (metal frames in a crypt)
        theme = "ancient" if d.theme == "ancient" else "tech"
    else:
        theme = "ancient" if (wall or d.default_texture or "").split(".")[0].lower() in ANCIENT_PACKAGES else "tech"
    own = [t for t in [(d.theme_textures or {}).get(k) for k in ("frame", "pilaster", "trim")] if t]  # its own palette first
    return next(t for t in own + FRAME_TEXTURES[theme] if t.lower() != (wall or "").lower())


@mcp.tool()
def add_door_frame(center: list[float], floor_z: float, width: float = 256, height: float = 288, facing: float = 0,
                   wall_thickness: float = 64, style: str = "chamfer", corner: float | None = None,
                   thickness: float = 32, face_width: float | None = None, depth: float = 16, protrude: str = "both",
                   carve: bool = True, portal: bool = False, segments: int = 8, texture: str = "",
                   lining_texture: str = "", group: str = "DoorFrames") -> str:
    """Entrance frame (gate / door frame) around an opening through a wall, like Duku, Iztac and BrokenLimits.
    center = [x,y] in the middle of the wall's thickness; facing = direction of travel through the opening (deg,
    0 = +X, 90 = +Y; use 0/90/180/270 on grid walls); wall_thickness = the wall's depth along `facing`.
    width x height = the hole through the wall. The frame lines the hole (`thickness` on the sides and top, so the
    clear opening is width - 2*thickness by height - thickness) and stands out `depth` from each wall face with a
    face `face_width` wide (default = thickness). style: 'chamfer' (cut top corners, `corner` = cut length),
    'round' (arch; `corner` = corner radius, default a full semicircle), 'square' (posts and lintel).
    carve=True carves the hole in the frame's shape (rooms on both sides must already be carved, the wall between
    them solid). carve=False frames an existing rectangular width x height hole (corridor mouth, add_box door).
    protrude: 'both', '+' (only the face on the `facing` side) or '-'. portal=True adds a zone portal in the hole.
    Pieces are semisolid. texture (default: a texture that stands out from the wall it sits in - pale carved
    stone on ancient maps, dark plated metal on others; pass the wall's own texture for a frame cut into the wall)
    and lining_texture (inside of the passage, default = texture). Add frames after the rooms: a later carve would
    cut the protruding faces."""
    d = doc()
    if protrude not in ("both", "+", "-"):
        raise ValueError("protrude must be 'both', '+' or '-'")
    width, height = 2 * round(width / 2), round(height)
    cx, cy = d.snap(center[0]), d.snap(center[1])
    if carve and wall_thickness <= 0:
        raise ValueError("carve=True needs wall_thickness > 0")
    pr = flair.frame_profile(width, height, thickness, face_width, style, corner, segments, shaped_hole=carve)
    cw, ch = pr["clear_width"], pr["clear_height"]
    if cw < 128 or ch < 128:
        raise ValueError(f"Clear opening {cw:.0f} x {ch:.0f} is too small to pass (needs >= 128 x 128): widen the "
                         "hole or use a thinner frame")
    half = wall_thickness / 2
    els = []
    if not texture:
        a = math.radians(facing)
        off = half + depth + 16
        wall = _wall_texture_at(d, [cx - math.cos(a) * off, cy - math.sin(a) * off, floor_z + 32])             if protrude != "+" else _wall_texture_at(d, [cx + math.cos(a) * off, cy + math.sin(a) * off, floor_z + 32])
        texture = _frame_texture(d, wall)

    def put(poly2d, s0, s1, csg, tex):
        c, polys = flair.extrude_profile(poly2d, s0, s1, facing)
        return d.add("brush", shape="mesh", csg=csg, location=[cx + c[0], cy + c[1], floor_z + c[2]],
                     polys=[[list(v) for v in p.verts] for p in polys], texture=tex, group=group,
                     wall_base=floor_z)
    if carve:
        els.append(put(pr["hole"], -half, half, "subtract", ""))
    if wall_thickness > 0:
        els += [put(p, -half, half, "semisolid", lining_texture or texture) for p in pr["lining"]]
    spans = ([(-half - depth, -half)] if protrude in ("both", "-") else []) + \
            ([(half, half + depth)] if protrude in ("both", "+") else [])
    for s0, s1 in spans:
        els += [put(p, s0, s1, "semisolid", texture) for p in pr["ring"]]
    if portal:
        els.append(_quad_portal([cx, cy, floor_z + height / 2], width, height, facing))
    note = "" if cw >= 192 and ch >= 160 else \
        f" NOTE: clear opening {cw:.0f} x {ch:.0f} is narrow for a main route (>= 192 wide, 160 high)."
    return _added(*els) + f" | clear opening {cw:.0f} x {ch:.0f}, texture {texture}.{note}"


@mcp.tool()
def add_stack(center: list[float], floor_z: float, count: int = 0, size: list[float] | None = None,
              sizes: list[list[float]] | None = None, max_offset: float = 0.15, max_rotation: float = 15,
              yaw: float = 0, seed: int | None = None, texture: str = "", top_texture: str = "",
              csg: str = "semisolid", group: str = "Stacks") -> str:
    """Stack of crates / boxes / bricks (Klondike's crates, Rune's bricks, November's boxes): `count` boxes
    (1-5) on top of each other, each resting fully on the one below, shifted by up to max_offset x its footprint
    and turned by up to +-max_rotation deg against it, so the pile looks hand-placed, not generated.
    size = [x,y,z] of every box (default 64 cube) or sizes = one per level from the bottom (e.g. a big crate
    with a smaller one on top). Styles: neat / tech (max_offset 0.05, max_rotation 0-5), stored crates (0.15, 15),
    messy / ruined (0.3, 35). count=1 with a rotation = a single turned crate or brick. Vary count, sizes and
    seed between stacks; group several stacks and singles into a cluster. Same seed = same pile.
    count defaults to one box per entry of sizes, or 3. Refused in doorway lanes, on spawns and beside kickers.
    At most two stacks per half: other rooms get other cover (add_prop)."""
    d = doc()
    count = int(count) or (len(sizes) if sizes else 3)
    if not 1 <= int(count) <= 5:
        raise ValueError("count must be 1-5")
    if not 0 <= max_offset <= 0.35:
        raise ValueError("max_offset must be 0-0.35 (fraction of the box below; more falls off)")
    if csg not in ("add", "semisolid"):
        raise ValueError("csg must be 'semisolid' (default, doesn't cut the BSP) or 'add'")
    lv = sizes or [size or [64, 64, 64]]
    if any(len(s) != 3 or min(s) < 8 for s in lv):
        raise ValueError("box sizes are [x,y,z], each >= 8")
    cx, cy = d.snap(center[0]), d.snap(center[1])
    if seed is None:
        seed = int(abs(cx) * 7 + abs(cy) * 13 + abs(floor_z) * 3 + count)
    lay = flair.stack_layout(int(count), [list(map(float, s)) for s in lv], max_offset, max_rotation, yaw, seed)
    w = max(math.hypot(*b["size"][:2]) for b in lay) / 2 * 0.8
    bad = _spot_taken(d, np.array([cx - w, cy - w, floor_z]), np.array([cx + w, cy + w, floor_z + lay[0]["size"][2]]), detail.prop_lanes(d))
    if bad:
        raise ValueError(f"the stack would stand {bad}")
    els = []
    for k, b in enumerate(lay):
        ft = {"top": top_texture} if top_texture else {}
        els.append(d.add("brush", shape="box", csg=csg, location=[cx + b["offset"][0], cy + b["offset"][1],
                                                                   floor_z + b["z"] + b["size"][2] / 2],
                         size=b["size"], yaw=b["yaw"], texture=texture, face_textures=ft, group=group))
    top = lay[-1]["z"] + lay[-1]["size"][2]
    return _added(*els) + f" | {count} high, top at z={floor_z + top:.0f} (seed {seed})"


@mcp.tool()
def add_prop(kind: str, center: list[float], floor_z: float, yaw: float = 0, seed: int = 0, count: int = 0, texture: str = "",
             accent: str = "", theme: str = "") -> str:
    """A piece of cover or decoration that says where you are. Use DIFFERENT kinds in different rooms, not add_stack everywhere:
    ancient: 'rubble' (heap of 4-8 blocks in a corner: center = the corner point, yaw = direction into the room),
    'ruined_wall' (stepped remains, 190-320 long in the direction of yaw), 'broken_column' (stump and
    fallen drum), 'sarcophagus' (lid askew), 'altar', 'obelisk' (200 high), 'urns' (2-4 solid jars, decoration), 'vases' (1-3 of the game's
    breakable jars, as on Iztac: on a shelf, ledge or in a corner);
    'statue', 'standing_stones', 'well', 'gravestones', 'bench', 'fire_stand', 'cart', 'shelf' (yaw: its back to the wall), 'scaffold', 'font', 'bell';
    tech / industrial: 'drums' (3-5), 'tank' (184 high), 'generator', 'console', 'barrier', 'pallets', 'cable_drum', 'pipe_stack', 'rack',
    'energy_cell', 'valve', 'fan_unit';
    any of them: 'timber', 'minecart', 'ore', 'winch', 'crates', 'casks'.
    The result says which kinds the latest maps already have: take others. Altars, sarcophagi, rubble and drums have been on nearly every map.
    center = [x,y] on the floor. seed varies shape and arrangement, count the number of blocks / pieces. texture = main material,
    accent = base, lid, bands. A prop in the running lane of a doorway (192 in front of it and 24 to each side) or in a passage is refused. Place props off the running line: corners, beside doors, against pillars; one landmark per room.
    Add them before dress_room, so trims stop at them."""
    d = doc()
    T = detail.theme_of(d, theme)
    sp = detail.Space(d)
    free = lambda P: bool((sp.state(np.array(P, float)) == 1).all())  # noqa: E731
    els = detail.prop(kind, (d.snap(center[0]), d.snap(center[1]), float(floor_z)), yaw, T, texture, accent, seed, count, free)
    lanes = detail.prop_lanes(d)
    for e in list(els):
        V = np.array([v for q in e[1]["polys"] for v in q], float) if e[0] == "brush" else np.array([[-14, -14, -20], [14, 14, 20]], float)
        W = V + np.array(e[1]["location"], float)
        lo, hi = W.min(0), W.max(0)
        bad = _spot_taken(d, lo, hi, lanes)
        if bad and kind == "rubble":
            els.remove(e)  # the heap just gets smaller there
            continue
        if bad:
            raise ValueError(f"the {kind} would stand {bad}")
        P = V * 0.96 + np.array(e[1]["location"], float)
        if kind != "rubble" and not free(P):
            raise ValueError(f"no room for the {kind} there: it would stick into a wall, step or other cover")
    trial = MapDoc()
    trial.elements, trial.next_id, trial.default_texture = list(d.elements), d.next_id, d.default_texture
    mine = {trial.add(k, **p).id for k, p in els if k == "brush"}
    hit = faults.blocked_passages(trial, None, mine)
    if hit:
        raise ValueError(f"the {kind} would stand in opening #{hit[0][2]} and leave only {hit[0][3]} beside it")
    if not els:
        raise ValueError("no block fits: center must be the corner of the room, yaw must point into the room")
    note = ""
    if kind not in ("rubble", "vases"):  # a strip behind it that players get stuck in or hide in
        B = np.concatenate([np.array([v for q in e[1]["polys"] for v in q], float) + np.array(e[1]["location"], float) for e in els if e[0] == "brush"])
        lo, hi, mid = B.min(0), B.max(0), (B.min(0) + B.max(0)) / 2
        for k in (0, 1):
            for sg, edge in ((-1, lo[k]), (1, hi[k])):
                Q = np.tile([mid[0], mid[1], floor_z + 40], (11, 1))
                Q[:, k] = edge + sg * (8 + 16 * np.arange(11))
                hit = np.flatnonzero(sp.state(Q) != 1)
                if len(hit) and hit[0] > 0:
                    note += f" WARNING: leaves a {16 * hit[0]:.0f} wide slot to the {'west east south north'.split()[2 * k + (sg > 0)]}: push it against the wall or keep 192+"
    P = np.array([[center[0], center[1], floor_z - 6]])
    if kind != "rubble" and (sp.state(P) == 1).any():
        raise ValueError("there is no floor under it at floor_z")
    old = _recent_props()
    if "Prop_" + kind in old:
        fam = detail.PROPS["ancient" if T["name"] == "ancient" else "synthetic"]
        fresh = [k for k in fam if "Prop_" + k not in old]
        note += f" NOTE: '{kind}' is on {', '.join(old['Prop_' + kind][:3])} already; not used lately: {fresh or 'none'}"
    return _brief(_put(els)) + note


def _recent_props(n: int = 5) -> dict[str, list[str]]:
    """Decoration groups of the latest other projects: {group: [map, ...]}."""
    out: dict[str, list[str]] = {}
    files = [f for f in sorted(PROJECTS.glob("*.json"), key=lambda f: -f.stat().st_mtime) if f.stem != STATE["name"] and ".patch" not in f.name]
    for f in files[:n]:
        for g in set(re.findall(r'"group": "(Prop_\w+|DetailBrickLoose)"', f.read_text(encoding="utf-8"))):
            out.setdefault(g, []).append(f.stem)
    return out


@mcp.tool()
def add_wall_prop(kind: str, center: list[float], facing: float, seed: int = 0, team: int | None = None, theme: str = "") -> str:
    """Small decoration on a wall, instead of broken bricks and reliefs everywhere. ancient: 'shield' (team = its colour), 'chains', 'jar_shelf',
    'timber_brace', 'buttress'; tech / industrial: 'fuse_box', 'cables', 'wall_vent', 'gauges', 'chains'.
    center = [x,y,z] on the wall surface (z 120-200 above the floor), facing = direction the wall looks. Use 2-3 kinds per map, others than last time."""
    d = doc()
    T = detail.theme_of(d, theme, team=_team(team))
    fam = "ancient" if T["name"] == "ancient" else "synthetic"
    if kind not in propkit.WALL[fam]:
        raise ValueError(f"{T['name']} wall props: {propkit.WALL[fam]}")
    w, sp = _wall_at(center, facing), detail.Space(d)
    els = propkit.wall_prop(kind, w, center[2], T, random.Random(seed), "Wall_" + kind)
    V = np.concatenate([np.array([v for q in e[1]["polys"] for v in q], float) + np.array(e[1]["location"], float) for e in els if e[0] == "brush"])
    a = (V[:, :2] - np.array(w.mid)) @ np.array(w.a[:2])
    u0, u1, z0, z1 = a.min(), a.max(), V[:, 2].min(), V[:, 2].max()
    G = np.array([w.at(u, s, z) for u in np.linspace(u0 + 1, u1 - 1, 7) for z in np.linspace(z0 + 1, z1 - 1, 5) for s in (-4, 20)])
    st = sp.state(G).reshape(-1, 2)
    if (st[:, 0] == 1).any() or (st[:, 1] != 1).any():
        raise ValueError(f"the {kind} needs a flat free piece of wall {u1 - u0:.0f} wide, z {z0:.0f} to {z1:.0f}")
    return _brief(_put(els))


@mcp.tool()
def add_puddle(min_xy: list[float], max_xy: list[float], floor_z: float, depth: float = 16, texture: str = "",
               pan: str = "u") -> str:
    """Cosmetic water puddle like Rune: a shallow recess (<= 24 deep, below knee) with a translucent, panning water
    sheet - NO water zone, so there are no splash sounds (community rule) and no swimming. texture: a water
    texture (e.g. from Liquids / GenFluid)."""
    if depth > 24:
        raise ValueError("Puddles must be <= 24uu deep (below knee). Deeper water must not be on any route.")
    d = doc()
    c, s = _box_minmax([min_xy[0], min_xy[1], floor_z - depth], [max_xy[0], max_xy[1], floor_z])
    rec = d.add("brush", shape="box", csg="subtract", location=c, size=s, group="Puddles")
    flags = PF_TRANSLUCENT | PF_TWOSIDED | {"u": PF_AUTOUPAN, "v": PF_AUTOVPAN, "none": 0}[pan]
    sheet = d.add("brush", shape="sheet", csg="nonsolid", location=[c[0], c[1], floor_z - 4], width=s[0],
                  height=s[1], axis="z", poly_flags=flags, texture=texture, group="Puddles")
    return _added(rec, sheet)


@mcp.tool()
def add_corridor(
    start: list[float],
    end: list[float],
    floor_z: float,
    width: float = 256,
    height: float = 256,
    portal: bool = False,
    texture: str = "",
    floor_texture: str = "",
    wall_texture: str = "",
    ceiling_texture: str = "",
    group: str = "",
) -> str:
    """Subtract a straight corridor between two [x,y] points (any direction) at floor height floor_z.
    Endpoints should sit on the walls of the rooms it connects (or slightly inside them).
    portal=True places a zone portal across the corridor at its midpoint so the two ends are separate zones."""
    d = doc()
    (x0, y0), (x1, y1) = start[:2], end[:2]
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length <= 0:
        raise ValueError("start and end are the same point")
    ft = _faces("subtract", floor_texture, wall_texture, ceiling_texture)
    els = []
    if abs(dx) < 1e-6 or abs(dy) < 1e-6:  # axis-aligned -> exact box
        hw = width / 2
        mn = [min(x0, x1) - (hw if abs(dx) < 1e-6 else 0), min(y0, y1) - (hw if abs(dy) < 1e-6 else 0), floor_z]
        mx = [max(x0, x1) + (hw if abs(dx) < 1e-6 else 0), max(y0, y1) + (hw if abs(dy) < 1e-6 else 0), floor_z + height]
        c, s = _box_minmax(mn, mx)
        els.append(d.add("brush", shape="box", csg="subtract", location=c, size=s, texture=texture, face_textures=ft, group=group))
        yaw = 0.0 if abs(dy) < 1e-6 else 90.0
    else:
        # Diagonal: build from grid-snapped corner points (no rotated, off-grid vertices -> fewer BSP errors)
        yaw = math.degrees(math.atan2(dy, dx))
        px, py = -dy / length * width / 2, dx / length * width / 2
        corners = [[x0 + px, y0 + py], [x1 + px, y1 + py], [x1 - px, y1 - py], [x0 - px, y0 - py]]
        els.append(_prism(corners, floor_z, floor_z + height, "subtract", texture, ft, group))
    if portal:
        c = [(x0 + x1) / 2, (y0 + y1) / 2, floor_z + height / 2]
        if yaw in (0.0, 90.0):
            els.append(d.add("brush", shape="sheet", csg="add", location=c, width=width, height=height,
                             axis="x" if yaw == 0.0 else "y", poly_flags=PORTAL_FLAGS, group=group or "ZonePortals"))
        else:
            els.append(_quad_portal(c, width, height, yaw))
    return _added(*els)


def _prism(points, z_min, z_max, csg, texture, face_textures, group):
    d = doc()
    pts = [[d.snap(p[0]), d.snap(p[1])] for p in points]
    pts = [p for i, p in enumerate(pts) if p != pts[i - 1]]
    area = abs(sum(pts[i - 1][0] * p[1] - p[0] * pts[i - 1][1] for i, p in enumerate(pts))) / 2
    if len(pts) < 3 or area < 1 or z_max - z_min <= 0:  # CTF-Terminus: 12 wide rails became planes, and the engine built the hall round them solid
        raise ValueError(f"the prism has no width or height after snapping to the {d.grid} grid: {points}, z {z_min} to {z_max}. Make it at least one grid step wide")
    cx = d.snap(sum(p[0] for p in pts) / len(pts))
    cy = d.snap(sum(p[1] for p in pts) / len(pts))
    return d.add("brush", shape="prism", csg=csg, location=[cx, cy, (z_min + z_max) / 2],
                 points=[[p[0] - cx, p[1] - cy] for p in pts], height=z_max - z_min, texture=texture,
                 face_textures=face_textures, group=group)


def _quad_portal(center, width, height, yaw):
    """Vertical portal across an opening facing direction `yaw`, corners snapped to the grid."""
    d = doc()
    r = math.radians(yaw)
    px, py = -math.sin(r) * width / 2, math.cos(r) * width / 2
    c = d.snapv(center)
    a = [d.snap(c[0] + px) - c[0], d.snap(c[1] + py) - c[1]]
    b = [d.snap(c[0] - px) - c[0], d.snap(c[1] - py) - c[1]]
    h = height / 2
    verts = [[a[0], a[1], -h], [a[0], a[1], h], [b[0], b[1], h], [b[0], b[1], -h]]
    return d.add("brush", shape="quad", csg="add", location=list(c), verts=verts, poly_flags=PORTAL_FLAGS,
                 group="ZonePortals")


@mcp.tool()
def add_cylinder(center: list[float], z_min: float, z_max: float, radius: float, sides: int = 8, csg: str = "add",
                 texture: str = "", floor_texture: str = "", wall_texture: str = "", ceiling_texture: str = "",
                 group: str = "") -> str:
    """Vertical n-sided cylinder (pillar if csg='add'/'semisolid', round room or shaft if 'subtract').
    center = [x,y]. Use 8-16 sides for pillars, 16-32 for round rooms."""
    d = doc()
    e = d.add("brush", shape="cylinder", csg=csg, location=[d.snap(center[0]), d.snap(center[1]), (z_min + z_max) / 2],
              radius=radius, height=z_max - z_min, sides=int(sides), texture=texture,
              face_textures=_faces(csg, floor_texture, wall_texture, ceiling_texture), group=group)
    return _added(e)


@mcp.tool()
def add_prism(points: list[list[float]], z_min: float, z_max: float, csg: str = "subtract", texture: str = "",
              floor_texture: str = "", wall_texture: str = "", ceiling_texture: str = "", group: str = "") -> str:
    """Extrude a CONVEX 2D polygon (world [x,y] points, in order around the edge) vertically from z_min to z_max.
    Use for angled rooms, hexagonal arenas, chamfered corners, diagonal walls. Non-convex shapes must be split
    into several convex prisms."""
    e = _prism(points, z_min, z_max, csg, texture, _faces(csg, floor_texture, wall_texture, ceiling_texture), group)
    return _added(e)


@mcp.tool()
def add_ramp(min: list[float], max: list[float], rises_toward: str = "+x", csg: str = "add", texture: str = "",
             group: str = "", route: str = "main") -> str:
    """Wedge/ramp filling the box min..max, low edge on one side rising to full height toward `rises_toward`
    ('+x','-x','+y','-y'). csg='add' = solid ramp to walk up inside a room; 'subtract' = sloped tunnel cut.
    route='main' (default): ramps on main passages - slope must be <= 30 deg (pool maps: 20-30 deg), width
    256-448. route='bonus': optional shortcut / dodge ramp / plank to reach a spot quickly - may be steep
    (<= 45 deg) but keep it narrow (<= 256, pool steep ramps are mostly 32-128 wide) and never the only way.
    Leave >= 256uu of free floor beyond the top (and in front of the bottom) before any wall, so players can
    steer off the ramp - map_metrics checks this."""
    c, s = _box_minmax(min, max)
    yaw = {"+x": 0, "+y": 90, "-x": 180, "-y": 270}[rises_toward]
    size = [s[0], s[1], s[2]] if yaw in (0, 180) else [s[1], s[0], s[2]]
    slope = math.degrees(math.atan2(size[2], size[0]))
    if route not in ("main", "bonus"):
        raise ValueError("route must be 'main' or 'bonus'")
    if route == "main" and size[2] > 192:
        raise ValueError(f"Main-route ramp climbs {size[2]:.0f}uu in one incline - huge ramps are death traps nobody "
                         "uses. Split the climb into flights of <= 128-192uu with flat landings (>= 256uu) between them, "
                         "change direction between flights, or use add_kicker / add_teleporter for elevated paths.")
    if route == "main" and slope > 30.5:
        raise ValueError(f"Main-route ramp is {slope:.1f} deg (> 30). Make it longer: length >= {size[2] / math.tan(math.radians(30)):.0f}uu "
                         f"for height {size[2]:.0f}, or use route='bonus' for a narrow optional dodge ramp.")
    if slope > 45.5:
        raise ValueError(f"{slope:.1f} deg is too steep to walk up (max ~45)")
    note = ""
    if route == "bonus" and size[1] > 256:
        note = f" WARNING: bonus ramp is {size[1]:.0f}uu wide - bonus/dodge ramps should be narrow (<= 256)."
    if route == "main" and size[1] > 512:
        note = f" WARNING: main ramp is {size[1]:.0f}uu wide - oversized paths; 256-448 is typical."
    e = doc().add("brush", shape="wedge", csg=csg, location=c, size=size, yaw=yaw, texture=texture, group=group, route=route)
    if csg != "subtract":
        note += "".join(" WARNING: " + q for q in walkways.shape_faults(doc()) if f"#{e.id} " in q)
    return _added(e) + f" slope {slope:.1f} deg.{note}"


@mcp.tool()
def add_stairs(start: list[float], floor_z: float, direction: str = "+x", steps: int = 8, step_height: float = 16,
               step_depth: float = 32, width: float = 256, mode: str = "add", headroom: float = 256,
               texture: str = "", group: str = "", fake_ramp: bool = True, wall_texture: str = "",
               ceiling_texture: str = "", style: str = "", under: str = "auto") -> str:
    """Straight staircase (the default in ancient and industrial maps; tech and alien maps get a ramp, as on DM-Deck16][, unless style="stairs". A mix is fine), or with style='ramp' a plain ramp of the same size (texture = its surface): use ramps for some of the climbs
    on every map, not a stair each time (caves, industry, ruins; Duku, Nuance99). start = [x,y] centre of the bottom edge of the first step, going up toward
    direction ('+x','-x','+y','-y'). mode='add': solid steps placed inside an existing open space;
    mode='subtract': carve ONE stair tunnel through solid (flat ceiling `headroom` above the top step, over the
    whole flight) and put solid steps inside it - so the flight is complete wherever it starts (per-step carves left
    jagged ceilings and flights cut off at the wall on CTF-Tenement). step_height must be <= 24.
    fake_ramp=True (default) adds "fake stairs" like Duku: an invisible semisolid ramp through the step edges, so
    players glide up smoothly while seeing stairs. Slope = atan(step_height/step_depth) must be <= 30 deg
    (16/32 = 27 deg, as on Duku). texture = the steps; a carved
    tunnel's walls and ceiling take wall_texture / ceiling_texture (default: the map's default texture, not the steps').
    A ramp runs into the floor without a step. under='auto': solid only where the raised floor is itself solid all the way down, else a plank as thick as the
    deck it joins ('plank' | 'solid' force it). Two flights with a landing, or a ramp between two platforms: add_walkway. Leave >= 256uu of free floor beyond the top and in front of the bottom."""
    d = doc()
    if step_height > 24:
        raise ValueError("step_height > 24 cannot be walked up in UT")
    if step_depth % 8:  # 28 deep steps left holes in the BSP under both flights of two maps
        raise ValueError("step_depth must be a multiple of 8 (32 is the usual one): other sizes put the ramp off the grid and leave holes in the BSP")
    slope = math.degrees(math.atan2(step_height, step_depth))
    if steps * step_height > 192:
        raise ValueError(f"One flight climbs {steps * step_height:.0f}uu - split it into flights of <= 128-192uu with "
                         "landings (>= 256uu) between them, or use add_kicker / add_teleporter.")
    if slope > 30.5:
        raise ValueError(f"Stairs are {slope:.1f} deg - main routes must be <= 30 deg (e.g. 16 high x 32 deep = 27 deg)")
    vx, vy = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}[direction]
    px, py = -vy, vx
    els = []
    if mode != "add":
        # the tunnel starts one step BEFORE the first riser: a riser flush with the tunnel's open end is a coplanar
        # add/subtract face pair, and UE1 then drops the riser polygon (black strip - CTF-Derelict)
        a = (start[0] - vx * step_depth, start[1] - vy * step_depth)
        b = (start[0] + vx * (steps * step_depth + 16), start[1] + vy * (steps * step_depth + 16))
        xs = [a[0] + px * width / 2, a[0] - px * width / 2, b[0] + px * width / 2, b[0] - px * width / 2]
        ys = [a[1] + py * width / 2, a[1] - py * width / 2, b[1] + py * width / 2, b[1] - py * width / 2]
        c, s = _box_minmax([min(xs), min(ys), floor_z], [max(xs), max(ys), floor_z + steps * step_height + headroom])
        els.append(d.add("brush", shape="box", csg="subtract", location=c, size=s, texture=texture,
                         face_textures=_faces("subtract", texture, wall_texture or d.default_texture,
                                              ceiling_texture or wall_texture or d.default_texture),
                         group=(group or "Stairs") + "Tunnel"))
    # carve mode: a 16uu floor-level landing before the first riser, so the riser never lies on the wall plane of
    # the room the stairwell opens from (flights usually start at a doorway)
    lead = 16 if mode != "add" else 0
    style = style or ("ramp" if detail.map_style(d) in ("tech", "alien") else "stairs")  # DM-Deck16][: no stairs at all, ramps of 21-27 deg
    if style not in ("stairs", "ramp") or under not in ("auto", "plank", "solid"):
        raise ValueError("style is 'stairs' or 'ramp', under is 'auto', 'plank' or 'solid'")
    if style == "ramp":
        ends = [[(start[0] + vx * v + q * px * width / 2, start[1] + vy * v + q * py * width / 2) for q in (1, -1)] for v in (lead, lead + steps * step_depth)]
        zt = floor_z + steps * step_height
        f = walkways.fit(detail.Space(d), *ends, floor_z, zt)
        if under == "solid" and f["hollow"]:
            raise ValueError("under='solid' only where the raised floor is solid all the way down: there is open space under it. Use a plank")
        if under != "auto":
            f["thick"] = None if under == "solid" else f["thick"] or walkways.PLANK
        els += _put([walkways.ramp(*ends, floor_z, zt, texture, wall_texture or texture, group or "Ramps", thick=f["thick"], foot=f["foot"], bury=f["bury"], route="main")])
        r = next((q for q in walkways.ramps(d) if q["id"] == els[-1].id), None)
        if r:
            a, b = walkways.room_at(detail.Space(d), r)
            f["notes"] += [f"WARNING: only {v:.0f} free {w} (256 wanted): players bump into it. Turn or move the ramp" for v, w in ((a, "in front of the foot"), (b, "beyond the top")) if v < 192]
        save()
        kind = f"{f['thick']:.0f} thick plank" if f["thick"] else "solid"
        return f"Added ramp #{els[-1].id} ({slope:.0f} deg, {kind}); top at z={zt}" + "".join("; " + n for n in f["notes"])
    for i in range(int(steps)):
        a = (start[0] + vx * (lead + i * step_depth), start[1] + vy * (lead + i * step_depth))
        b = (start[0] + vx * (lead + (i + 1) * step_depth), start[1] + vy * (lead + (i + 1) * step_depth))
        top = floor_z + (i + 1) * step_height
        xs = [a[0] + px * width / 2, a[0] - px * width / 2, b[0] + px * width / 2, b[0] - px * width / 2]
        ys = [a[1] + py * width / 2, a[1] - py * width / 2, b[1] + py * width / 2, b[1] - py * width / 2]
        zlo, zhi = floor_z, top
        c, s = _box_minmax([min(xs), min(ys), zlo], [max(xs), max(ys), zhi])
        # Under a fake ramp the steps must be SOLID adds (as on Duku): a semisolid ramp over semisolid steps is
        # dropped from the BSP (CTF-Slumgate: no ramp collision -> step-up view jitter, and top steps became
        # holes). Without a ramp, semisolid steps don't cut the world BSP (fewer cuts = fewer BSP holes).
        els.append(d.add("brush", shape="box", csg="add" if fake_ramp else "semisolid", location=c, size=s,
                         texture=texture, group=group or "Stairs"))
    msg = ""
    if fake_ramp:
        # Ramp plane through the step nosings: from the floor one step-depth before the stairs up to the last nosing.
        s0, s1 = lead - step_depth, lead + (steps - 1) * step_depth
        ends = [(start[0] + vx * t, start[1] + vy * t) for t in (s0, s1)]
        xs = [p[0] + q * px * width / 2 for p in ends for q in (1, -1)]
        ys = [p[1] + q * py * width / 2 for p in ends for q in (1, -1)]
        c, sz = _box_minmax([min(xs), min(ys), floor_z], [max(xs), max(ys), floor_z + steps * step_height])
        yaw = {"+x": 0, "+y": 90, "-x": 180, "-y": 270}[direction]
        size = sz if yaw in (0, 180) else [sz[1], sz[0], sz[2]]
        r = d.add("brush", shape="wedge", csg="semisolid", location=c, size=size, yaw=yaw, poly_flags=PF_INVISIBLE,
                  route="main", group=(group or "Stairs") + "FakeRamp")
        msg = f"; invisible fake-stairs ramp #{r.id} ({slope:.0f} deg)"
    save()
    return f"Added {len(els)} step brushes #{els[0].id}-#{els[-1].id}; top surface at z={floor_z + steps * step_height}{msg}"


@mcp.tool()
def add_walkway(points: list[list[float]], width: float = 256, thickness: float = 16, texture: str = "", edge_texture: str = "") -> str:
    """Ramps and level decks as one slab of one thickness, open underneath (DM-Deck16][: 12-16 thick, 22-25 deg): the way to join platforms at
    different heights, and to build a climb in two flights. points = [[x, y, z], ...], z = walking height; two points of different height make a ramp, equal
    heights a deck. Bends are mitred; the pieces beside a bend must be level, so a turn needs a landing. Take the thickness of the platforms it
    joins: the slab is then flush with them on top and underneath. A lower end on a floor runs into it without a step. A level end is pushed on until both
    corners are inside the platform; it is refused if a corner would hang past the edge. Build the platforms first. 192-448 wide, ramps <= 30 deg and
    <= 192 high per flight, landings 192+ long, 256 free before the foot and beyond the top, 128+ of clear height wherever players go under it."""
    if not 128 <= width <= 512 or not 8 <= thickness <= 64:
        raise ValueError("width is 128-512, thickness 8-64")
    if len(points) < 2 or any(len(p) != 3 for p in points):
        raise ValueError("points: at least two [x, y, z]")
    d = doc()
    P = [d.snapv(p) for p in points]
    for a, b in zip(P, P[1:]):
        if abs(b[2] - a[2]) > 192:
            raise ValueError(f"one flight climbs {abs(b[2] - a[2]):.0f}: 192 at most, with a landing between flights")
    sp = detail.Space(d)
    T = detail.theme_of(d, "")
    items, notes = walkways.walkway(sp, P, width, thickness, texture or T["deck"], edge_texture or T["trim"])
    els = _put(items)
    sp, mine = detail.Space(d), {e.id for e in els}
    R = [r for r in walkways.ramps(d, sp) if r["id"] in mine]
    for r, end in [(r, k) for r in R for k in (0, 1)]:
        v = walkways.room_at(sp, r)[end]
        if v < 192:
            notes.append(f"WARNING: only {v:.0f} free {('in front of the foot', 'beyond the top')[end]} of #{r['id']} (256 wanted)")
    for a, b in zip(P, P[1:]):
        q = np.array([np.array(a) + (np.array(b) - a) * t for t in np.linspace(.08, .92, 12)])
        if (sp.state(q + [0, 0, 60]) != 1).any() or (sp.state(q + [0, 0, 110]) != 1).any():
            notes.append(f"WARNING: something solid stands over the piece {a} - {b}")
    return _brief(els, "; ".join(notes))


@mcp.tool()
def add_zone_portal(center: list[float], width: float, height: float, normal: str = "x", yaw: float = 0) -> str:
    """Zone portal sheet (green in UnrealEd). normal: 'x' or 'y' = vertical sheet facing that axis (doorways),
    'z' = horizontal sheet (pit/liquid surfaces; width along X, height along Y). yaw rotates it around Z
    for diagonal openings. It must completely cover the opening between the two zones."""
    d = doc()
    if normal in ("x", "y") and yaw % 90:
        # vertical sheet whose normal is rotated by yaw from +X (normal 'y' == yaw+90)
        return _added(_quad_portal(center, width, height, yaw + (90 if normal == "y" else 0)))
    if yaw % 90:
        raise ValueError("Horizontal (normal='z') portals cannot be rotated; use an axis-aligned sheet")
    if yaw % 180:  # 90 / 270: swap the axis instead of rotating vertices
        normal = {"x": "y", "y": "x"}.get(normal, normal)
        if normal == "z":
            width, height = height, width
    e = d.add("brush", shape="sheet", csg="add", location=d.snapv(center), width=width, height=height,
              axis=normal, poly_flags=PORTAL_FLAGS, group="ZonePortals")
    return _added(e)


@mcp.tool()
def add_hazard_pit(min_xy: list[float], max_xy: list[float], floor_z: float, depth: float = 96, type: str = "lava",
                   name: str = "", texture: str = "", surface_texture: str = "", damage_per_sec: int | None = None,
                   instant_kill: bool = False, surface_pan: str = "v", drop: float | None = None,
                   railing: float = 0, railing_texture: str = "", sound: bool = True,
                   cover: str = "auto", vista: bool = False) -> str:
    """Hazard pit cut into the floor at floor_z (min_xy..max_xy): a sheer air drop of `drop` uu, then `depth` uu of
    fluid sealed by a zone portal at the fluid surface, with a hazard zone actor in the fluid.
    type: lava | slime | water | kill | normal.
    Community rules: lava/slime are NEVER on a route - punishers for falling off ledges/bridges or misdodges, or
    vistas - and there is no escape. Preferred: damage over time like Command (class default 40/s ~ 2.5 s to die);
    vary per map up to Acrony's 300/s (damage_per_sec). instant_kill=True (bKillZone) only if you want it.
    Lava/slime are swimmable water zones, so without instant kill the surface must sit well below the rim:
    drop defaults to 128uu, enough that players can't swim/jump out, and shallow enough to see the glow - or add a `railing` (height in uu, e.g. 64) around the
    rim like Command: escape is blocked when drop + railing >= 128. type='kill' = fluid-less fall-out kill area
    (instant, like Klondike's 'Outside' vacuum zones). Water zones are silent and never on a route - use
    add_puddle for walkable water. surface_texture makes the portal a visible, panning (surface_pan) fluid surface.
    Pits players can reach stay small and bright: cover='auto' lays hatched steel (flush with the floor, walkable) across lava and slime pits larger
    than about 256 x 448, so no open piece is longer than 256; 'none' leaves it open. Lights in the fluid's colour go inside. vista=True: out of the
    players' reach, any size, no cover.
    sound: lava and slime bubble (Command, Anfractuous); one emitter per ~768 of pit."""
    d = doc()
    deadly = type in ("lava", "slime")
    if drop is None:
        drop = max(0, 128 - railing) if deadly and not instant_kill else 0
    if deadly and not instant_kill and drop + railing < 128:
        raise ValueError("Without instant_kill, lava/slime are swimmable: the way out must be >= 128uu above the fluid "
                         "surface (drop + railing >= 128), e.g. drop=128, or drop=64 with railing=64 (Command style).")
    if cover not in ("auto", "none"):
        raise ValueError("cover is 'auto' or 'none'")
    if deadly and not surface_texture:
        surface_texture = detail.LIQUIDS[type][0]
    surf = floor_z - drop
    c, s = _box_minmax([min_xy[0], min_xy[1], surf - depth], [max_xy[0], max_xy[1], floor_z])
    if deadly and not texture and detail.floor_texture(d, c[0], c[1], floor_z).lower() == (d.default_texture or "").lower():
        texture = detail.theme_of(d, "")["trim"]  # walls in the floor's own texture hide the hole (CTF-Crucible)
    pit = d.add("brush", shape="box", csg="subtract", location=c, size=s, texture=texture, group="Pits")
    flags = PORTAL_FLAGS
    if surface_texture:
        flags = (PF_PORTAL | PF_TWOSIDED | PF_NOTSOLID | PF_TRANSLUCENT | (PF_UNLIT if deadly else 0)
                 | {"u": PF_AUTOUPAN, "v": PF_AUTOVPAN, "none": 0}[surface_pan])
    portal = d.add("brush", shape="sheet", csg="add", location=[c[0], c[1], d.snap(surf)], width=s[0], height=s[1],
                   axis="z", poly_flags=flags, texture=surface_texture, group="ZonePortals")
    zp = {"type": type, "name": name or f"{type.title()}Pit", "location": [c[0], c[1], surf - depth / 2],
          "pit_bounds": [[c[0] - s[0] / 2, c[1] - s[1] / 2], [c[0] + s[0] / 2, c[1] + s[1] / 2]],
          "pit_top": floor_z, "pit_depth": depth + drop, "pit_drop": drop, "instant_kill": instant_kill}
    if vista:
        zp["vista"] = True
    if damage_per_sec is not None:
        zp["damage_per_sec"] = damage_per_sec
    z = d.add("zone", **zp)
    els, note = [pit, portal, z], ""
    if deadly:  # dark pits read as black holes (CTF-Coolant)
        _, _, _, hue, sat = detail.LIQUIDS[type]
        nx, ny = max(1, round(s[0] / 256)), max(1, round(s[1] / 256))
        els += _put([detail.light((c[0] + s[0] * ((i + .5) / nx - .5), c[1] + s[1] * ((j + .5) / ny - .5), surf + min(48, max(16, drop / 2))), 210, 14, hue, sat)
                     for i in range(nx) for j in range(ny)])
        k = int(s[1] > s[0])  # covers lie across the longer side
        if cover == "auto" and not vista and s[0] * s[1] > faults.PIT_OPEN and s[k] > 256:
            T, g, L = detail.theme_of(d, ""), 160, s[k]
            n = math.ceil((L - 256) / (256 + g))
            open_ = round((L - n * g) / (n + 1) / 16) * 16
            items = []
            for i in range(n):
                p0 = c[k] - L / 2 + (i + 1) * open_ + i * g
                p1 = p0 + g
                bx = lambda a, b, q0, q1, z0, z1, *t, **kw: detail.box([a, q0, z0] if k == 0 else [q0, a, z0], [b, q1, z1] if k == 0 else [q1, b, z1], "semisolid", *t, **kw)  # noqa: E731
                q0, q1 = c[1 - k] - s[1 - k] / 2, c[1 - k] + s[1 - k] / 2
                items += [bx(p0 + 16, p1 - 16, q0, q1, floor_z - 8, floor_z, T["grate"] if T["name"] != "ancient" else detail.BARS, "PitCover", poly_flags=mapgen.PF_MASKED | PF_TWOSIDED),
                          bx(p0, p0 + 16, q0, q1, floor_z - 24, floor_z, T["trim"], "PitCover"), bx(p1 - 16, p1, q0, q1, floor_z - 24, floor_z, T["trim"], "PitCover")]
            els += _put(items)
            note = f"; {n} hatched steel cover(s) {g} wide, open pieces {open_:.0f} long"
        elif not vista and s[0] * s[1] > faults.PIT_OPEN:
            note = "; WARNING: a large open pit: cover='auto', or vista=True if nobody can reach it"
    if sound and deadly:
        nx, ny = max(1, round(s[0] / 768)), max(1, round(s[1] / 768))
        els += _put([detail.sound((c[0] + s[0] * ((i + .5) / nx - .5), c[1] + s[1] * ((j + .5) / ny - .5), surf + 16), detail.LIQUIDS[type][2])
                     for i in range(nx) for j in range(ny)])
    if railing > 0:  # thin semisolid railing on the rim, outside the pit edge
        x0, y0, x1, y1 = c[0] - s[0] / 2, c[1] - s[1] / 2, c[0] + s[0] / 2, c[1] + s[1] / 2
        t = 16
        for mn, mx in (([x0 - t, y0 - t], [x1 + t, y0]), ([x0 - t, y1], [x1 + t, y1 + t]),
                       ([x0 - t, y0], [x0, y1]), ([x1, y0], [x1 + t, y1])):
            cc, ss = _box_minmax(mn + [floor_z], mx + [floor_z + railing])
            els.append(d.add("brush", shape="box", csg="semisolid", location=cc, size=ss, texture=railing_texture,
                             group="PitRailing"))
    dps = "instant kill" if instant_kill or type == "kill" else f"{damage_per_sec or 40} dmg/s"
    return _added(*els) + f" ({dps}, fluid surface {drop:.0f}uu below the rim{f', {railing:.0f}uu railing' if railing else ''}){note}"


# ---------------------------------------------------------------- actors
@mcp.tool()
def add_zone(location: list[float], type: str = "normal", name: str = "", ambient_brightness: int | None = None,
             ambient_hue: int | None = None, ambient_saturation: int | None = None, damage_per_sec: int | None = None,
             extra: dict | None = None) -> str:
    """Zone info actor; place exactly one inside each sealed zone, well away from walls.
    type: normal | lava | slime | water | nitrogen | pressure | kill. name becomes ZoneName (used for stats / HUD).
    extra: raw ZoneInfo properties, e.g. {"bFogZone": "True", "ZoneGravity": "(Z=-400)"}."""
    if type not in ZONE_CLASSES:
        raise ValueError(f"type must be one of {list(ZONE_CLASSES)}")
    p = {"type": type, "name": name, "location": list(location)}
    for k, v in (("ambient_brightness", ambient_brightness), ("ambient_hue", ambient_hue),
                 ("ambient_saturation", ambient_saturation), ("damage_per_sec", damage_per_sec), ("extra", extra)):
        if v is not None:
            p[k] = v
    return _added(doc().add("zone", **p))


@mcp.tool()
def add_light(location: list[float], brightness: int = 180, radius: int = 32, hue: int = 0, saturation: int = 255) -> str:
    """Point light. radius is LightRadius (reach ~ 25*(radius+1) uu). saturation 255 = white."""
    return _added(doc().add("light", location=list(location), brightness=brightness, radius=radius, hue=hue,
                            saturation=saturation))


@mcp.tool()
def add_player_start(x: float, y: float, floor_z: float, yaw: float = 0, team: int = 0) -> str:
    """Player spawn standing on the floor at floor_z. yaw in degrees: 0=+X, 90=+Y, 180=-X, 270=-Y.
    Keep >= 64uu from walls. Facing matters (community rule): never stare at a wall, look along a path toward the
    enemy base (or perpendicular), never back at the own flag, no sight of enemy spawns. Once flags and geometry
    exist, orient_spawns() sets every facing from the actual layout."""
    return _added(doc().add("playerstart", location=[x, y, floor_z + 40], yaw=yaw, team=team))


@mcp.tool()
def orient_spawns(ids: list[int] | None = None, only_bad: bool = False, step: int = 15) -> str:
    """Set each spawn's facing from the actual layout (needs both flags). Tries every `step` degrees and picks the
    view that looks down a walkable path toward the enemy flag (any attacking route - odd angles are fine) with a
    long free view (never a wall < 256uu ahead), preferring 45-degree multiples; keeps the current yaw when it is
    already about as good. only_bad=True only touches spawns that face a wall, look back toward their own base or
    have no attacking path in view. Works on generated projects and in patch mode (original PlayerStarts get a new
    Rotation). Pool convention it follows: research/spawn_orientation.json. Portal exits are turned too, along a route to either flag."""
    pp = patch_project()
    d = whole()
    if pp is not None:
        _, _, _, idx = pp.base()
    res = mmetrics.best_spawn_yaws(d, ids=ids, step=step)
    changed = []
    for r in res:
        bad_now = r["old"]["view_ahead"] < 256 or (r["old"]["attack_progress"] is None) or r["old"]["attack_progress"] <= 0
        if not r["changed"] or (only_bad and not bad_now):
            continue
        if pp is not None and r["actor"] and r["actor"] in idx:
            blk = pp.current_block(r["actor"])
            rot = pmode.get_prop(blk, "Rotation") or "()"
            parts = {k: v for k, v in re.findall(r"(Pitch|Yaw|Roll)=(-?\d+)", rot)}
            parts["Yaw"] = str(int(round(r["new_yaw"] * 65536 / 360)) % 65536)
            pp.set(r["actor"], {"Rotation": "(" + ",".join(f"{k}={parts[k]}" for k in ("Pitch", "Yaw", "Roll") if k in parts) + ")"})
        else:
            e = doc().get(r["id"])
            if e is None:
                continue
            e.params["yaw"] = r["new_yaw"]
        changed.append(r)
    save()
    lines = [f"{len(changed)} of {len(res)} spawns and portal exits re-oriented."]
    for r in changed:
        lines.append(f"  {r['actor'] or '#' + str(r['id'])} (team {r['team']}): yaw {r['old_yaw']} -> {r['new_yaw']}; "
                     f"view {r['old']['view_ahead']} -> {r['new']['view_ahead']}uu, attack progress "
                     f"{r['old']['attack_progress']} -> {r['new']['attack_progress']}")
    return "\n".join(lines)


GRAVITY = 950.0


# Kicker pad designs measured on 21 community CTF maps with 197 kickers (research/kicker_pads.json). None is a
# block: pads are thin (4-8uu, pedestals <= 29), round or octagonal or framed, with a glowing (unlit) or marked
# centre, usually a coloured light right above, sometimes a steam / smoke column.
KICKER_PADS = {
    # Duku (158 square plate, 91 recess), Entropic (119 / 83 octagon); centre: Spirit's round light
    "ring": {"width": 160, "inner": 96, "height": 8, "recess": 4, "sides": 8,
             "rim": "UTtech1.Base.metals5", "center": "SkyCity.Light.LiteBotm"},
    # Inca (104 16-gon "jumpad"), Spirit (128), Sprinta (128); centre: a round target
    "disc": {"width": 112, "height": 6, "sides": 16, "rim": "UTtech1.Base.metals5", "center": "Mine.Switch.Ring"},
    # SpiritRedux (130 octagon, 29 high, target texture), Overflow (96 "Pad"): ArenaTex.RING is an octagonal pad
    "pedestal": {"width": 128, "height": 24, "sides": 8, "rim": "UTtech1.Base.metals5", "center": "ArenaTex.RING"},
    # w00t family / ]STORM[ (square 96-128 frame, unlit inlay 2uu below the floor); Naos' sqAb light
    "inset": {"width": 128, "inner": 104, "height": 16, "sides": 4, "rim": "Mine.Base.MCMETL",
              "center": "Atropos.Lights.sqAb"},
}
# Ancient / castle / Egyptian maps: carved discs instead of tech plates (Iztac, Inca)
KICKER_CENTER_ANCIENT = {"disc": "Ancient.Deco.az-3a", "pedestal": "Ancient.Deco.DCRL"}
ANCIENT_PACKAGES = {"ancient", "egypt", "egyptpan", "egyptian", "egyptsoc", "nalicast", "queen", "skycity"}


def _tex_size(tex: str) -> list[int]:
    """[USize, VSize] of a stock texture 'Package.Name' (128 x 128 if the package isn't found)."""
    try:
        sz = texpkg.TextureSizes(ucc.GAME_DIR, ucc.WORK, packages={tex.split(".")[0]}).size(tex)
    except Exception:
        sz = None
    return list(sz) if sz else [128, 128]


@mcp.tool()
def add_kicker(x: float, y: float, floor_z: float, target: list[float], apex: float = 40, pad: str | bool = "",
               pad_texture: str = "", center_texture: str = "", light: bool = True, light_hue: int | None = None,
               light_saturation: int = 160, beam_texture: str = "", keep_speed: bool = False, place: str = "") -> str:
    """Bouncer / jump pad (UT Kicker, as on Duku; Nuance uses jump pads): launches players from [x,y] at floor_z so
    they land on target [x,y,floor_z]. apex = extra height of the arc above the higher end: keep it low (32-64), a high arc is
    slow and makes the player an easy target. A pad cancels the player's own speed, so it must throw at 450+ uu/s sideways:
    that needs about 450 distance for a rise of 192 (the tool warns and names the distance).
    keep_speed=True = the other community type (Duku, Nuance99, Sprinta): only height, players keep running and steer.
    Two ledges on opposite sides of one spot: ONE keep_speed pad between them, never two pads side
    by side. Most players DODGE onto a pad (600 uu/s, not 400) and keep that speed: the flight is checked at both speeds for
    ceilings, walls and the landing, and the tool names the apex values that work. Keep apex low and ledges 288+ deep. No two kickers within 600 (pool: 625 or more); refused.
    Place pads beside the running line with a wall behind and a free view of the target, no cover within 144, aimed the way
    the player goes on (into a passage, not at a wall). Use kickers
    (or add_teleporter) to reach elevated paths quickly instead of long ramps. The KickVelocity is solved for UT
    gravity (950) with bKillVelocity=True, so the landing is predictable.
    Use both kinds: some maps with pads that throw at a target, some with keep_speed pads, some with one of each. Played maps: 5 of 8 only
    throw up, 2 only at a target, 1 both; 20 of 21 generated maps only threw at a target.
    pad = design, never a block. Empty = the one your last maps used least among those that fit the place and the kind of pad; one map keeps one
    design per kind. Pads that throw at a target point there (chevrons, a rising board); the others are round.
    place = 'futuristic' | 'alien' | 'industrial' | 'city' | 'ancient' | 'castle' | 'cave' (empty = from the theme and the floor's texture):
      futuristic: emitter, starplate (up), chevrons (target), launchpad (both)
      alien:      maw, membrane (up), tongue, spine (target)
      industrial: fan, helipad (up), chevrons, tailgate (target), steamer (both)
      city:       fan, helipad, starplate (up), chevrons, tailgate (target), launchpad, steamer (both)
      ancient:    sundisc, compass (up), glyphs, catapult (target), runestone (both)
      castle:     compass (up), catapult, gatestone (target), boards, runestone (both)
      cave:       geyser (up), catapult, gatestone (target), boards (both)
    Older ones, by name only: 'ring' (Duku, Entropic), 'disc' (Inca, Spirit), 'pedestal' (Overflow), 'inset' (w00t); False = no pad.
    pad_texture = rim / body, center_texture = the glowing (unlit) middle: one finished picture (a pad graphic, light, target, carved disc) that stands
    out from the floor; one tile is fitted to the pad. light=True puts a coloured light just above it; light_hue empty = the design's.
    beam_texture (e.g. 'HubEffects.Steam1') adds a translucent column over the pad (PryXon smoke, NIXLE steam); geyser, fan and steamer bring one."""
    d = doc()
    if place and place not in pads.PLACES:
        raise ValueError(f"place must be one of {pads.PLACES}")
    style = "none" if pad is False or pad in (None, "none") else _fresh_pad(d, x, y, floor_z, place, not keep_speed) if pad in (True, "") else pad
    if style not in KICKER_PADS and style not in pads.DESIGNS and style != "none":
        raise ValueError(f"pad must be one of {[*pads.DESIGNS, *KICKER_PADS]} or 'none'")
    new = pads.DESIGNS.get(style)
    if new and new["way"] == ("up" if not keep_speed else "target"):
        raise ValueError(f"'{style}' is a pad that " + ("throws at a target: its shape points there. With keep_speed=True take a round one: " if keep_speed else
                         "only throws up (keep_speed=True). For a target take: ")
                         + ", ".join(n for n, q in pads.DESIGNS.items() if q["way"] in ("any", "up" if keep_speed else "target")))
    P = KICKER_PADS.get(style, {})
    stand = {"ring": P.get("recess", 0), "disc": P.get("height", 0), "pedestal": P.get("height", 0)}.get(style, 0) or (pads.TOP[new["shape"]] if new else 0)
    light_hue = (new or {}).get("hue", 30) if light_hue is None else light_hue
    x, y = d.snap(x), d.snap(y)  # the kicker stands on the middle of its pad, which is on the grid
    twin = _same_way_up(d, "kicker", [x, y, floor_z], target[2])
    if twin:
        raise ValueError(twin)
    s0 = [x, y, floor_z + stand + 40]
    t0 = [target[0], target[1], target[2] + 40]
    top = max(s0[2], t0[2]) + apex
    vz = math.sqrt(2 * GRAVITY * (top - s0[2]))
    T = vz / GRAVITY + math.sqrt(2 * (top - t0[2]) / GRAVITY)
    vel = [0.0, 0.0, vz] if keep_speed else [(t0[0] - s0[0]) / T, (t0[1] - s0[1]) / T, vz]
    els = [d.add("kicker", location=s0, target=list(target), velocity=[round(v, 2) for v in vel], apex=apex, pad=style)]
    if keep_speed:
        els[0].params.update(keep_speed=True, time=round(T, 3))
    cx, cy = d.snap(x), d.snap(y)
    ancient = (d.default_texture or "").split(".")[0].lower() in ANCIENT_PACKAGES
    rim = pad_texture or P.get("rim", "")
    ctr = center_texture or (KICKER_CENTER_ANCIENT.get(style) if ancient else None) or P.get("center", "")
    csz = _tex_size(ctr) if ctr else [128, 128]

    def cyl(width, z0, z1, csg, faces, flags=None, fit=None):
        n = P["sides"]
        r = width / 2 / math.cos(math.pi / n)  # width across flats
        return d.add("brush", shape="cylinder", csg=csg, location=[cx, cy, (z0 + z1) / 2], radius=r, height=z1 - z0,
                     sides=n, texture=rim, face_textures=faces, face_flags=flags or {}, group="KickerPads",
                     face_fit={fit: [width] + csz} if fit else {})
    if new:
        yaw = math.degrees(math.atan2(t0[1] - y, t0[0] - x))
        sp, free = detail.Space(whole()), 0.0
        while free < 200 and (sp.state(np.array([[x + (free + 8) * math.cos(math.radians(yaw)), y + (free + 8) * math.sin(math.radians(yaw)), floor_z + h] for h in (-8, 24)])) == 1).tolist() == [False, True]:
            free += 8
        if new["shape"] == "shaft" and (sp.state(np.array([[x + i, y + j, floor_z - 40] for i in (-60, 0, 60) for j in (-60, 0, 60)])) == 1).any():
            raise ValueError(f"'{style}' sinks 12 into the floor: it needs 40 of rock below")
        els += _put(pads.build(style, x, y, floor_z, yaw, _tex_size, pad_texture, center_texture, free))
        beam_texture = beam_texture or new.get("column", "")
    if style == "ring":  # plate, then a shallow recess with a glowing floor (its bottom face) - Duku's construction
        els.append(cyl(P["width"], floor_z, floor_z + P["height"], "add", {"top": rim, "sides": rim}))
        els.append(cyl(P["inner"], floor_z + P["recess"], floor_z + P["height"] + 16, "subtract",
                       {"bottom": ctr, "sides": rim}, {"bottom": PF_UNLIT}, fit="bottom"))
    elif style in ("disc", "pedestal"):
        els.append(cyl(P["width"], floor_z, floor_z + P["height"], "semisolid", {"top": ctr, "sides": rim},
                       {"top": PF_UNLIT}, fit="top"))
    elif style == "inset":  # framed recess in the floor, glowing inlay 2uu below the floor (no coplanar faces)
        els.append(cyl(P["width"], floor_z - P["height"], floor_z + 16, "subtract", {"bottom": rim, "sides": rim}))
        els.append(cyl(P["inner"], floor_z - P["height"], floor_z - 2, "add", {"top": ctr, "sides": rim},
                       {"top": PF_UNLIT}, fit="top"))
    pad_top = floor_z + max(stand, 0)
    if beam_texture:
        for ax in ("x", "y"):
            els.append(d.add("brush", shape="sheet", csg="nonsolid", location=[cx, cy, pad_top + 112], width=96,
                             height=208, axis=ax, texture=beam_texture, poly_flags=PF_TRANSLUCENT | PF_TWOSIDED,
                             group="KickerPads"))
    if light:
        els.append(d.add("light", location=[cx, cy, pad_top + 56], brightness=200, radius=6, hue=int(light_hue),
                         saturation=int(light_saturation)))
    h = math.hypot(*vel[:2])
    world = whole()  # patch mode: original + edits; the overlay alone is solid rock everywhere
    f, note = detail.kick_flight(world, els[0]), ""
    if not keep_speed and h < KICK_SPEED:
        note += (f" WARNING: slower than running, an easy target: put the pad at least {KICK_SPEED * T:.0f} from the target, lower "
                 "apex, or keep_speed=True")
    if keep_speed:
        bad = detail.pad_faults(world, els[0])
        if bad:
            fit = detail.pad_apexes(world, els[0])
            note += " WARNING: " + "; ".join(bad) + (f". These apex values work: {fit}" if fit else
                ". No apex works for both speeds: a dodge flies half as far again, so make the ledge deeper, move the pad, or clear the way")
    elif not f["ok"]:
        note += f" WARNING: the player lands at {f['lands']}, not on the target" + (f"; bumps into something at {f['hit']}" if f["hit"] else "")
    return _added(*els) + f" (flight {T:.2f}s, " + ("keeps the player's speed" if keep_speed else f"horizontal {h:.0f}uu/s") + f", apex {top - 40:.0f})" + note


@mcp.tool()
def add_teleporter(a: list[float], b: list[float], two_way: bool = False, yaw_a: float | None = None, yaw_b: float | None = None,
                   name: str = "TP", hue: int = 200, remake: bool = False) -> str:
    """Portal from floor spot a=[x,y,floor_z] to b=[x,y,floor_z], marked by a spinning swirl, a light and a hum. yaw_* = the direction
    a player faces after arriving there; leave it out and it becomes the direction with the longest way ahead. A yaw that faces a wall or
    a blind end is refused (CTF-Bergfried). Only on some maps, and then 1 (at most 2) per base: a short hop to another level, as on
    Overflow (niche under the balcony -> the bridge right above it) and BrokenLimits. Refused: exits over 800 away, under 80 of height
    difference, portals within 768 of each other (confusing), entries loose in the room: a goes 40-80 from a wall, best in its own
    niche (add_alcove), corner or doorway off the running line, never in the middle of a room; keep
    128 clear round the arrival spot. remake=True keeps the portals of an original map as they are."""
    d = doc()
    ta, tb = f"{name}A", f"{name}B"
    if any(e.kind == "teleporter" and e.params.get("tag") in (ta, tb) for e in d.elements):
        raise ValueError(f"teleporter name '{name}' already used")
    sp = detail.Space(d)
    yaw_a, yaw_b = (detail.arrival_yaw(sp, q)[0] if y is None else y for q, y in ((a, yaw_a), (b, yaw_b)))
    ea = d.add("teleporter", location=[a[0], a[1], a[2] + 40], tag=ta, url=tb, yaw=yaw_a)
    eb = d.add("teleporter", location=[b[0], b[1], b[2] + 40], tag=tb, url=ta if two_way else "", yaw=yaw_b)
    bad = [] if remake else detail.portal_faults(d)
    sp = detail.Space(d)
    for p in (a, b):
        q = np.array([[p[0] + r * math.cos(t), p[1] + r * math.sin(t), p[2] + h] for r in (0, 40) for t in np.arange(0, 6.2, .785) for h in (24, 76)])
        if (sp.state(q) != 1).any():
            bad.append(f"no room to stand at {p}")
        elif (sp.state(np.array([[p[0], p[1], p[2] - 6]], float)) == 1).any():
            bad.append(f"no floor under {p}")
    if bad:
        d.elements = [e for e in d.elements if e not in (ea, eb)]
        raise ValueError("; ".join(bad))
    els = _put(detail.swirl(*a, hue=hue) + (detail.swirl(*b, hue=hue) if two_way else []))
    return _added(ea, eb, *els)


@mcp.tool()
def add_liquid_wall(center: list[float], facing: float, floor_z: float, width: float = 128, height: float = 160, kind: str = "lava",
                    theme: str = "") -> str:
    """Lava, slime or water running down inside the wall behind a flush mesh, glowing and bubbling: seen and heard, never reached.
    center = [x,y,z of its middle] on the wall, facing = where the wall looks. Needs 80 of rock behind the wall. One or two spots per
    map, where the style allows: lava / water in temples and mines, slime in industrial or tech maps. Before dress_room."""
    d = doc()
    T = detail.theme_of(d, theme)
    if kind not in detail.LIQUIDS:
        raise ValueError(f"kind: {list(detail.LIQUIDS)}")
    w, z0 = _wall_at(center, facing), center[2] - height / 2
    if not 64 <= width <= 384 or not 64 <= height <= 384 or z0 - 12 < floor_z + 4:
        raise ValueError("width and height are 64-384, and its lower edge must be 16+ above the floor")
    _need_wall(d, w, width / 2 + 12, z0 - 12, z0 + height + 12, 72, 9)
    return _brief(_put(detail.liquid_wall(w, z0, width, height, kind, T, _tex_size)))


@mcp.tool()
def add_lake(min_xy: list[float], max_xy: list[float], surface_z: float, bed_z: float, type: str = "lava", name: str = "",
             damage_per_sec: int | None = None, surface_texture: str = "", surface_pan: str = "v", sound: bool = True) -> str:
    """Lava, slime or water lake over the whole floor of a cave or yard that is already carved down to bed_z (CTF-Command: decks and walks
    stand in one big slime lake). Give the rectangle round the cave: the surface may run on into the rock. Unlike add_hazard_pit it doesn't
    dig a hole, so the shore has the cave's own shape and decks may stand over the fluid.
    Rules it checks: every floor players can stand on beside or over the lake is 128+ above surface_z (no way out by swimming), and nothing else
    is open at the height of the surface inside the rectangle. Kerbs along the walks (add_box, 32-48 high) are how Command keeps players in.
    One lake per cave; caves whose lakes lie at different heights must not touch below the higher surface. Build decks, walks and pillars first."""
    d = doc()
    if type not in detail.LIQUIDS:
        raise ValueError(f"type: {list(detail.LIQUIDS)}")
    if surface_z - bed_z < 48:
        raise ValueError("the bed must be 48+ below the surface")
    sf = d.snap(surface_z)
    c, s = _box_minmax([min_xy[0], min_xy[1], bed_z], [max_xy[0], max_xy[1], sf])
    x0, y0, x1, y1 = c[0] - s[0] / 2, c[1] - s[1] / 2, c[0] + s[0] / 2, c[1] + s[1] / 2
    X, Y = np.meshgrid(np.arange(x0 + 17, x1, 32), np.arange(y0 + 17, y1, 32), indexing="ij")
    X, Y = X.ravel(), Y.ravel()
    zs = np.concatenate([[sf - 8, sf + 8], np.arange(sf + 12, sf + 120, 12), np.arange(sf + 120, sf + 220, 12)])
    P = np.stack([np.repeat(X, len(zs)), np.repeat(Y, len(zs)), np.tile(zs, len(X))], 1)
    st = (detail.Space(d).state(P) == 1).reshape(-1, len(zs))
    wet = st[:, 0] & st[:, 1]
    if not wet.any():
        raise ValueError("nothing is open at this height: carve the cave down to bed_z first")
    out = []
    for j in range(2, len(zs)):
        if not 48 < zs[j] - sf < 128:  # lower than that nobody jumps out from it either (the swell of a fall)
            continue
        low = ~st[:, j - 1] & st[:, j:j + 7].all(1)  # solid with a player's height of air above it
        out += [[round(float(X[i])), round(float(Y[i])), round(float(zs[j]) - 6)] for i in np.flatnonzero(low)]
    deadly = type in ("lava", "slime")
    flags = (PF_PORTAL | PF_TWOSIDED | PF_NOTSOLID | PF_TRANSLUCENT | (PF_UNLIT if deadly else 0) | {"u": PF_AUTOUPAN, "v": PF_AUTOVPAN, "none": 0}[surface_pan])
    portal = d.add("brush", shape="sheet", csg="add", location=[c[0], c[1], sf], width=s[0], height=s[1], axis="z", poly_flags=flags,
                   texture=surface_texture or detail.LIQUIDS[type][0], group="ZonePortals", tex_scale=2.0)
    W = np.c_[X[wet], Y[wet]]
    # the zone actor and the lights go where the lake is widest: far from everything solid
    far = lambda q: float(np.min(np.hypot(*(np.c_[X[~wet], Y[~wet]] - q).T))) if (~wet).any() else 999.0  # noqa: E731
    pick = W[:: max(1, len(W) // 300)]
    at = max(pick, key=far)
    zp = {"type": type, "name": name or f"{type.title()} Lake", "location": [float(at[0]), float(at[1]), (sf + bed_z) / 2], "pit_bounds": [[x0, y0], [x1, y1]],
          "pit_top": sf, "pit_depth": sf - bed_z, "pit_drop": 0, "vista": True, "lake": True}
    if damage_per_sec is not None:
        zp["damage_per_sec"] = damage_per_sec
    els = [portal, d.add("zone", **zp)]
    _, _, snd, hue, sat = detail.LIQUIDS[type]

    def spread(gap):  # points over the water, `gap` apart
        got = []
        for q in sorted(pick.tolist(), key=lambda q: (q[0] // gap, q[1])):
            if all(math.hypot(q[0] - r[0], q[1] - r[1]) >= gap for r in got) and far(q) > 40:
                got.append(q)
        return got
    if deadly:
        els += _put([detail.light((*q, sf + 56), 170, 22, hue, sat) for q in spread(448)])
    if sound:
        els += _put([detail.sound((*q, sf + 16), snd, 40) for q in spread(1100)])
    note = f"; WARNING: floor less than 128 above the fluid, players can climb out at {out[:4]} ({len(out)} spots): raise it, lower the lake, or fence it off" if out and deadly else ""
    return _brief(els, note)


@mcp.tool()
def add_liquid_fall(center: list[float], facing: float, surface_z: float, bed_z: float, top_z: float, width: float = 256, kind: str = "lava",
                    depth: float = 64, texture: str = "") -> str:
    """Big fall of lava, slime or water: pours out of a hole in the rock and runs down a channel in the wall into a lake or pit below, with a
    rounded lip, a swell at its foot, light and sound. For cave walls and facades that players see but can't walk up to: over an add_lake, or over the open
    pit of add_hazard_pit. center = [x, y] on the wall (vertical there from bed_z to top_z), facing = where the wall looks (0 / 90 / 180 / 270),
    surface_z = the fluid's surface, bed_z = its bed, top_z = the upper edge of the hole. Needs depth + 32 of rock behind the wall. texture = the
    channel's rock (default: the wall's). Vary widths (128-640) and heights; 2-4 falls in view at most. add_liquid_wall is the small one behind bars for rooms."""
    d = doc()
    if kind not in detail.LIQUIDS:
        raise ValueError(f"kind: {list(detail.LIQUIDS)}")
    if facing % 90:
        raise ValueError("facing is 0, 90, 180 or 270: a fall on a slanted wall gets corners off the grid (holes in the BSP)")
    if not 96 <= width <= 768 or top_z - surface_z < 160 or not 48 <= depth <= 128:
        raise ValueError("width is 96-768, the fall at least 160 high, depth 48-128")
    w = _wall_at(center, facing)
    sp = detail.Space(d)
    P = np.array([w.at(u, s, z) for u in np.linspace(-width / 2 - 14, width / 2 + 14, 9) for z in np.linspace(surface_z + 12, top_z + 12, 9) for s in (-4, -depth - 28, 4)])
    st = sp.state(P).reshape(-1, 3) == 1
    if st[:, :2].any():
        raise ValueError(f"needs {depth + 32:.0f} of solid rock behind the wall over the whole width and height (open at {P.reshape(-1, 3, 3)[st[:, :2].any(1)][0][0].round().tolist()})")
    if not st[:, 2].all():
        raise ValueError(f"something stands in front of the wall, or the wall isn't at `center` (solid at {P.reshape(-1, 3, 3)[~st[:, 2]][0][2].round().tolist()})")
    return _brief(_put(detail.liquid_fall(w, bed_z, surface_z, top_z, width, kind, texture or _wall_texture_at(d, w.at(0, 0, (surface_z + top_z) / 2)), _tex_size, depth)))


@mcp.tool()
def add_fountain(center: list[float], facing: float, floor_z: float, height: float = 208, width: float = 32, kind: str = "water",
                 theme: str = "") -> str:
    """Thin waterfall from a spout on the wall into a low basin, as in Rune's flag rooms (stone spout; a pipe on tech / industrial
    maps). center = [x,y] on the wall, facing = where the wall looks, height = of the spout above the floor. Cosmetic: no water zone,
    no splash; players walk over the 20-high rim. Stands 112 into the room and 160+ wide: keep it off the running line. Goes well
    with add_relief(design='skull') above the spout and a shallow add_puddle channel. One per base at most. Before dress_room."""
    d = doc()
    T = detail.theme_of(d, theme)
    if kind not in ("water", "slime"):
        raise ValueError("kind is water or slime (lava players could walk into would have to kill: use add_liquid_wall)")
    if not 128 <= height <= 512 or not 16 <= width <= 96:
        raise ValueError("height is 128-512, width 16-96")
    w = _wall_at([center[0], center[1], floor_z], facing)
    h = width / 2 + 80
    _need_wall(d, w, h, floor_z + 2, floor_z + height + 72, 4, 40)
    Q = np.array([w.at(u, s, z) for u in np.linspace(-h, h, 7) for s in (4, 60, 110) for z in (floor_z + 4, floor_z + 60, floor_z - 6)])
    st = detail.Space(d).state(Q).reshape(-1, 3)
    if (st[:, :2] != 1).any() or (st[:, 2] == 1).any():
        raise ValueError(f"the basin needs plain open floor, {2 * h:.0f} wide and 112 deep, in front of the wall")
    lo, hi = Q.min(0), Q.max(0)
    bad = _spot_taken(d, lo, hi, detail.prop_lanes(d))
    if bad:
        raise ValueError(f"the basin would stand {bad}")
    return _brief(_put(detail.fountain(w, floor_z, floor_z + height, width, kind, T, _tex_size)))


def _need_wall(d: MapDoc, w, half: float, z0: float, z1: float, behind: float, front: float) -> None:
    P = np.array([w.at(u, s, z) for u in np.linspace(-half + 1, half - 1, 7) for z in np.linspace(z0 + 1, z1 - 1, 7) for s in (-3, -behind, 3, front)])
    st = detail.Space(d).state(P).reshape(-1, 4)
    if (st[:, :2] == 1).any() or (st[:, 2:] != 1).any():
        raise ValueError(f"needs a flat, free piece of wall {2 * half:.0f} x {z1 - z0:.0f} with {behind:.0f} of rock behind it (place it before dress_room)")


@mcp.tool()
def add_flag(team: int, x: float, y: float, floor_z: float, yaw: float = 0) -> str:
    """CTF flag base (FlagBase) standing on the floor at floor_z. team 0 = red, 1 = blue. One per team.
    The actor goes 64uu above the floor - where a FlagBase stands on it (pool median 65; 32 sank it into the
    ground on CTF-Tenement)."""
    d = doc()
    if team not in (0, 1):
        raise ValueError("team must be 0 (red) or 1 (blue)")
    old = [e for e in d.elements if e.kind == "flag" and int(e.params.get("team", 0)) == team]
    if old:
        return f"Team {team} already has flag #{old[0].id} - remove or move it instead"
    return _added(d.add("flag", location=[x, y, floor_z + 64], yaw=yaw, team=team))


def _mirror_params(p: dict, mode: str, c: list[float], colours: bool = True) -> dict:
    p = json.loads(json.dumps(p))
    if colours:
        detail.swap_team_textures(p)  # red accents become blue ones

    def pt(v):
        v = list(v)
        if mode in ("mirror_x", "rotate180"):
            v[0] = 2 * c[0] - v[0]
        if mode in ("mirror_y", "rotate180"):
            v[1] = 2 * c[1] - v[1]
        return v

    def rel(v):  # direction / brush-local offset
        v = list(v)
        if mode in ("mirror_x", "rotate180"):
            v[0] = -v[0]
        if mode in ("mirror_y", "rotate180"):
            v[1] = -v[1]
        return v

    def yaw(a):
        return {"mirror_x": 180 - a, "mirror_y": -a, "rotate180": a + 180}[mode] % 360

    reflect = mode != "rotate180"
    if "location" in p:
        p["location"] = pt(p["location"])
    if "yaw" in p and p["yaw"]:
        p["yaw"] = yaw(p["yaw"])
    elif "yaw" in p and mode != "mirror_y":
        p["yaw"] = yaw(0)
    if "team" in p and int(p["team"]) in (0, 1):
        p["team"] = 1 - int(p["team"])
        if p.get("team_light") and colours:  # base light changes colour with the team
            p["hue"] = detail.TEAM_LIGHT[p["team"]][0]
        if "ambient_hue" in p and p.get("team_light") and colours:
            p["ambient_hue"] = detail.TEAM_LIGHT[p["team"]][0]
    if "points" in p:
        p["points"] = [rel(q + [0])[:2] for q in p["points"]]
    if "target" in p:
        p["target"] = pt(p["target"])
    if "velocity" in p:
        p["velocity"] = rel(p["velocity"])
    for key in ("tag", "url"):
        if p.get(key):
            p[key] = (re.sub(r"Red|Blue", lambda m: {"Red": "Blue", "Blue": "Red"}[m.group(0)], p[key])
                      if re.search(r"Red|Blue", p[key]) else p[key] + "M")
    if "verts" in p:
        p["verts"] = [rel(v) for v in p["verts"]]
    if "polys" in p:
        p["polys"] = [[rel(v) for v in (poly[::-1] if reflect else poly)] for poly in p["polys"]]
    if "polytex" in p:  # copied asset mapping: reflect with the geometry (text on signs reads mirrored in mirror modes)
        for t in p["polytex"]:
            for k in ("origin", "u", "v"):
                if k in t:
                    t[k] = rel(t[k])
    if "pit_bounds" in p:
        (a0, b0), (a1, b1) = p["pit_bounds"]
        q0, q1 = pt([a0, b0, 0]), pt([a1, b1, 0])
        p["pit_bounds"] = [[min(q0[0], q1[0]), min(q0[1], q1[1])], [max(q0[0], q1[0]), max(q0[1], q1[1])]]
    sw = {"Red": "Blue", "Blue": "Red", "red": "blue", "blue": "red", "RED": "BLUE", "BLUE": "RED"}
    for key in ("name", "group"):
        if p.get(key):
            p[key] = re.sub(r"Red|Blue|red|blue|RED|BLUE", lambda m: sw[m.group(0)], p[key])
    return p


def _canon_params(p):
    """Comparable form of element params: numbers rounded (0 == 0.0 == -0.0), and point lists that describe one
    shape (prism outline, brush verts / polygons) compared as sets - mirroring a centred prism lists the same
    corners in another order (CTF-Slumgate: centred prisms, zones and kickers were duplicated)."""
    def num(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return v
        r = round(float(v), 3)
        return 0.0 if r == 0 else r

    def walk(v, key=None):
        if isinstance(v, dict):
            return {k: walk(x, k) for k, x in v.items() if k != "polytex"}
        if isinstance(v, list):
            out = [walk(x) for x in v]
            if key in ("points", "verts"):
                return sorted(out, key=json.dumps)
            if key == "polys":
                return sorted((sorted(q, key=json.dumps) for q in out), key=json.dumps)
            return out
        return num(v)
    return json.dumps(walk(p), sort_keys=True)


@mcp.tool()
def mirror_map(mode: str = "mirror_x", center: list[float] | None = None, ids: list[int] | None = None) -> str:
    """Build the other team's half: copies elements (default: all) through the map centre, swapping teams
    (flags, spawns) and Red<->Blue in zone names. mode: 'mirror_x' (reflect across the plane x=center.x - bases
    left/right), 'mirror_y' (across y=center.y), 'rotate180' (point symmetry around the centre - avoids left/right
    handedness differences). Elements that map onto themselves (centred on the plane) are not duplicated.
    Workflow: build the red half (x < center.x for mirror_x) including its flag and spawns, then mirror once."""
    d = doc()
    c = list(center or [0, 0, 0])
    if mode not in ("mirror_x", "mirror_y", "rotate180"):
        raise ValueError("mode must be mirror_x, mirror_y or rotate180")
    src = [e for e in d.elements if ids is None or e.id in ids]
    added, skipped = [], []

    def canon(kind, p):  # a pad that only throws up has no direction: `target` just names a ledge (CTF-Glyph: the pad in the middle was doubled)
        return kind, _canon_params({k: v for k, v in p.items() if k != "target"} if kind == "kicker" and p.get("keep_speed") else p)
    present = {canon(x.kind, x.params) for x in d.elements}
    for e in src:
        np_ = _mirror_params(e.params, mode, c)
        same = _mirror_params(e.params, mode, c, colours=False)
        same.update({k: e.params[k] for k in ("team",) if k in e.params and e.kind in ("light", "zone")})
        # maps onto itself (whatever its team colour), or its mirror copy already exists
        if canon(e.kind, np_) in present or canon(e.kind, same) in present:
            skipped.append(e.id)
            continue
        if e.kind == "flag" and any(x.kind == "flag" and int(x.params.get("team", 0)) == np_["team"] for x in d.elements):
            skipped.append(e.id)
            continue
        added.append(d.add(e.kind, **np_))
    # mirrored brushes keep their CSG order relative to each other (appended in the same order)
    save()
    alone = set()
    for e in added:  # a red picture with no blue version would stay red in the blue base
        for tex in {e.params.get("texture"), *(e.params.get("face_textures") or {}).values(), *(t.get("texture") for t in e.params.get("polytex") or [])}:
            if tex and detail.swap_team_texture(tex) == tex and render3d.named_colour(ucc.GAME_DIR, tex):
                alone.add(f"{tex} ({render3d.named_colour(ucc.GAME_DIR, tex)}, e.g. #{e.id})")
    warn = f"; WARNING: no other-team version, now in both bases: {sorted(alone)}" if alone else ""
    return warn[2:] + "; " * bool(warn) + f"Mirrored {len(added)} elements (#{added[0].id}-#{added[-1].id}){'; skipped (on the mirror plane / already present): ' + str(skipped) if skipped else ''}" if added else "Nothing mirrored"


# ---------------------------------------------------------------- editing
@mcp.tool()
def remove_elements(ids: list[int]) -> str:
    """Delete elements by id."""
    d = doc()
    gone = [i for i in ids if d.remove(i)]
    save()
    return f"Removed {gone}; not found {[i for i in ids if i not in gone]}"


@mcp.tool()
def move_elements(ids: list[int], offset: list[float]) -> str:
    """Translate elements by [dx,dy,dz]."""
    d = doc()
    moved = []
    for i in ids:
        e = d.get(i)
        if e:
            e.params["location"] = [e.params["location"][k] + offset[k] for k in range(3)]
            moved.append(i)
    save()
    return f"Moved {moved}"


@mcp.tool()
def update_element(id: int, changes: dict) -> str:
    """Overwrite raw parameters of one element (e.g. {"texture": "Ancient.GRENMRBL"}, {"brightness": 220},
    {"csg": "semisolid"}). Use get_map to see current values."""
    e = doc().get(id)
    if not e:
        return f"No element #{id}"
    e.params.update(changes)
    save()
    return _desc(e)


@mcp.tool()
def batch(operations: list[dict]) -> str:
    """Run many operations in one call. Each item: {"op": "<tool name>", ...that tool's arguments}.
    Allowed ops: add_box, add_corridor, add_cylinder, add_prism, add_ramp, add_stairs, add_zone_portal,
    add_hazard_pit, add_zone, add_light, add_player_start, add_flag, remove_elements, move_elements, update_element,
    add_room, add_arc_corridor, add_window, add_puddle, add_kicker, add_teleporter, add_door_frame, add_stack,
    dress_room, add_light_fixture, add_pipe, add_ribs, add_relief, add_broken_bricks, add_grate_floor, add_low_platform,
    add_bridge, add_lift, join_ceiling, tint_base, add_team_emblem, shape_walls, add_alcove,
    add_wall_panel.
    Stops at the first error and reports which operation failed (earlier ones are kept)."""
    out = []
    for n, op in enumerate(operations):
        op = dict(op)
        name = op.pop("op", None)
        fn = BATCHABLE.get(name)
        if not fn:
            out.append(f"[{n}] unknown op {name!r} - stopped")
            break
        try:
            out.append(f"[{n}] {fn(**op)}")
        except Exception as ex:  # noqa: BLE001
            out.append(f"[{n}] {name} FAILED: {ex} - stopped")
            break
    save()
    return "\n".join(out)


# ---------------------------------------------------------------- textures
@mcp.tool()
def list_texture_packages(filter: str = "") -> str:
    """Texture packages (.utx) installed in the game's Textures folder, optionally filtered by substring."""
    pk = ucc.list_texture_packages(filter)
    return f"{len(pk)} packages: " + ", ".join(pk)


@mcp.tool()
def list_textures(package: str) -> str:
    """Texture names inside a package, as usable 'Package.Group.Name' strings."""
    t = ucc.list_textures(package)
    return f"{len(t)} textures: " + ", ".join(t)


# ---------------------------------------------------------------- output
@mcp.tool()
def preview(view: str = "top", labels: bool = True, focus: list[float] | None = None, radius: float = 0) -> Image:
    """Wireframe image of the map, coloured like UnrealEd (orange subtract, blue add, pink semisolid,
    green zone portals, yellow lights with reach circles, red player starts, cyan zones). view: top | front | side.
    Element ids are drawn next to everything. After analyze_map/build_map, leak paths (magenta) and points where
    the engine built the wrong thing (red X) are overlaid. focus=[x,y,z] + radius zooms to a region.
    Patch mode (existing map): zooms to the edits by default (radius 1536 around them); the original is drawn
    dimmed and unlabelled, new and changed elements bright with ids, removed brushes as red X."""
    pp = patch_project()
    d = whole()
    bounds = highlight = None
    markers = dict(STATE.get("markers") or {})
    if pp is not None:
        _, _, _, idx = pp.base()
        highlight = {e.id for e in pp.overlay.elements} | {idx[n] + 1 for n in pp.props if n in idx}
        boxes = pp.edit_boxes(pad=0)
        bd = pp.base_doc()
        rem = [e for e in bd.elements if e.kind == "brush" and e.params.get("group") in pp.removed]
        markers["points"] = list(markers.get("points", [])) + [
            list((np.array([v for q in e.params["polys"] for v in q]).mean(0) + np.array(e.params["location"])))
            for e in rem]
        if focus is None and boxes:
            lo = np.min([b[0] for b in boxes], 0)
            hi = np.max([b[1] for b in boxes], 0)
            focus, radius = list((lo + hi) / 2), radius or float(max(hi - lo) / 2 + 1536)
    if focus is not None:
        r = radius or 2048
        c = np.array(focus, float)
        bounds = (tuple(c - r), tuple(c + r))
    return Image(data=render(d, view, labels=labels, markers=markers, bounds=bounds, highlight=highlight), format="png")


@mcp.tool()
def export_t3d(path: str = "") -> str:
    """Write the map as T3D (for UnrealEd: File > Import, then Build > Build All). Default: UnrealEdMCP/output/<name>.t3d"""
    f = Path(path) if path else OUTPUT / f"{STATE['name']}.t3d"
    pp = patch_project()
    if pp is not None:
        f.write_text(pp.compose(), encoding="latin-1", errors="replace", newline="")
        return (f"Wrote {f} (original + edits). In UnrealEd open the ORIGINAL map first (so its embedded textures "
                f"load), then File > Import this file, then Build All, and save under a new name.")
    f.write_text(doc().to_t3d(), encoding="ascii", errors="replace", newline="")
    pk = sorted(doc().texture_packages())
    note = f" Load these texture packages in UnrealEd before importing so textures resolve: {pk}" if pk else ""
    return f"Wrote {f}.{note}"


@mcp.tool()
def analyze_map(engine_check: bool = False) -> str:
    """Check zoning before building. Voxelises the map and flood-fills the open space with zone portals as walls:
    reports the sealed regions the map is supposed to have, zone actors per region, portals that do not seal their
    opening (with the leak path), zone actors in solid, regions without a zone actor.
    engine_check=True additionally test-builds with UCC and compares hundreds of probe points with what the engine
    actually built (detects zone bleeding and BSP errors: invisible walls, holes). Leak paths / bad points are
    drawn by `preview`.
    Patch mode (existing map): the voxel check runs on original + edits; engine_check=True runs the patch
    verification (author's zones kept, no zone merges, edits built as designed) - same as build_map's."""
    pp = patch_project()
    if pp is not None:
        if engine_check:
            return json.dumps(pmode.verify(pp), indent=1, default=str)
        vox = analysis.Voxels(whole())
        rep = vox.report()
        STATE["markers"] = {"paths": vox.leak_paths, "points": []}
        return json.dumps({"design": _clean_design(rep)}, indent=1, default=str)
    d = doc()
    if engine_check:
        r = autofix.verify(d)
        rep = r["design"]
        vox = r.get("vox")
        out = {"design": _clean_design(rep), "engine": {k: r.get(k) for k in ("score", "issues", "culprit_portals", "engine_log", "probes")}}
        STATE["markers"] = {"paths": [p for p in vox.leak_paths] if vox else [], "points": r.get("bad_points", [])}
    else:
        vox = analysis.Voxels(d)
        rep = vox.report()
        out = {"design": _clean_design(rep)}
        STATE["markers"] = {"paths": vox.leak_paths, "points": []}
    return json.dumps(out, indent=1, default=str)


def _clean_design(rep: dict) -> dict:
    return {"voxel_size": rep["voxel_size"], "sealed_regions": rep["regions"],
            "zone_actors_per_region": {str(k): v for k, v in rep["region_zone_actors"].items()},
            "problems": rep["problems"], "notes": rep["notes"]}


@mcp.tool()
def build_map(filename: str = "", lighting: bool = True, paths: str = "define", overwrite: bool = False,
              auto_fix: bool = True, max_fix_attempts: int = 8, accept_issues: bool = False) -> str:
    """Build headlessly with UCC and save to the game's Maps folder (filename defaults to '<map name>.unr').
    Pipeline: design check (voxel zoning) -> verification build with probe points -> if the engine produced
    zone bleeding or BSP errors and auto_fix=True, automatically try the classic fixes (re-create / re-order the
    culprit zone portal, enlarge it into solid, nudge it; reorder brushes in geometry-preserving ways; other BSP
    settings), keeping only changes that verifiably help and saving them into the project -> final build with
    lighting and paths -> report zones, spawns and remaining problems.
    Design problems (e.g. two zone actors in one sealed region) stop the build: fix the map, they can't be tweaked away.
    For CTF maps, run map_metrics afterwards to check gameplay rules.
    paths: 'define' (connect existing nav points), 'build' (469 auto-places PathNodes for bots), 'none'.
    Close the map in UnrealEd first if it is open there.
    Patch mode (existing map): verification first (two test builds; see analyze_map), then the final build
    on top of the loaded original, saved under the patch project's name - never over the original. If the
    verification finds new problems the final build is skipped unless accept_issues=True."""
    if patch_project() is not None:
        return _build_patch(filename, lighting, paths, overwrite, accept_issues)
    d = doc()
    fn = filename or f"{STATE['name']}.unr"
    if not fn.lower().endswith(".unr"):
        fn += ".unr"
    out = (ucc.GAME_DIR / "Maps" / _safe_name(fn[:-4])).with_suffix(".unr")
    if out.exists() and not overwrite and str(out) not in _built_registry():
        return f"{out} exists and was not created by this tool. Pass overwrite=True to replace it."
    report: dict = {}
    covered = _cover_sky_steps(d)
    if covered:
        save()
        report["sky_steps_covered"] = covered
    cleared = autofix.clear_portals(d)
    if cleared:
        save()
        report["portals_on_faces"] = cleared
    best, vres, applied, history = autofix.autofix(d, max_fix_attempts if auto_fix else 0)
    vox = vres.get("vox")
    STATE["markers"] = {"paths": vox.leak_paths if vox else [], "points": vres.get("bad_points", [])}
    report["design"] = _clean_design(vres["design"])
    if not vres.get("ok"):
        report["error"] = vres.get("error")
        return json.dumps(report, indent=1, default=str)
    if vres["design"]["problems"]:
        report["stopped"] = "Design problems must be fixed first (see design.problems; preview shows leak paths)."
        return json.dumps(report, indent=1, default=str)
    report["verification"] = {"remaining_issues": vres["issues"], "score": vres["score"], "attempts": history}
    if applied:
        STATE["doc"] = d = best
        save()
        report["verification"]["applied_fixes_saved_to_project"] = applied
    t3d = OUTPUT / f"{STATE['name']}.t3d"
    def final():
        t3d.write_text(d.to_t3d(), encoding="ascii", errors="replace", newline="")
        return ucc.build(t3d, out, d.texture_packages(), light=lighting, paths=paths, bsp=d.bsp)
    res = _gated(final, out, d.bsp, lambda: unrbsp.walk_surface_problems(d, out) + unrbsp.missing_faces(d, out, max_items=50) + unrbsp.missing_sheets(d, out) + render3d.invisible_solid(d, out), auto_fix)
    if res.get("bsp", {}).get("settings"):
        save()
    res.pop("probe_results", None)
    if res.get("ok"):
        _built_registry(add=str(out))
        res["problems"] = res.get("problems", []) + _lint(d) + unrbsp.walk_surface_problems(d, out)
        res["problems"] += unrbsp.portal_faces(out)
        if not getattr(d, "base", None):
            res["problems"] += tight.problems(out, [(e.params["location"], e.params["size"]) for e in d.elements if e.kind == "mover"],
                                             [(e.params["pit_bounds"], e.params["pit_top"]) for e in d.elements if e.kind == "zone" and e.params.get("pit_bounds") and e.params.get("pit_top") is not None])
        try:
            tx = texalign.check_mapdoc(d, ucc.GAME_DIR, ucc.WORK, max_items=100000)
            split = _split_asset_textures(d, tx)  # prefabs copied with add_asset keep their source's alignment
            gen = {k: tx[k] - split.get(k, 0) for k in ("seams", "corner_steps", "distorted")}
            res["textures"] = gen | {"mirrored": tx["mirrored"], "walls_aligned_share": tx["wall_base"]["share_aligned"],
                                     "note": "run check_textures for locations" if any(gen.values()) else "clean"}
            if any(split.values()):
                res["textures"]["from_copied_assets"] = split
        except Exception as ex:  # never fail a build over the texture report
            res["textures"] = {"error": str(ex)}
        try:
            if any(e.kind == "playerstart" for e in d.elements):
                res["look"] = _look(out)
                res["look"]["checks"] += rules.room_checks(detail.room_looks(d, lambda t: render3d.named(ucc.GAME_DIR, t)))
        except Exception as ex:  # same for the look report
            res["look"] = {"error": str(ex)}
    report["final_build"] = res
    return json.dumps(_verdict(res, not vres["score"]) | report, indent=1, default=str)


BSP_ALTERNATIVES = ({"balance": 50}, {"portal_bias": 100}, {"mode": "optimal"})


def _gated(build, out: Path, bsp: dict, design_faults, retry: bool = True) -> dict:
    """Build, then the BSP gate (bspcheck.gate + design_faults()). Faults that can't be repaired in the file: build again with
    other BSP settings and keep the best. The build report gets "bsp": ready, repaired, faults, warnings."""
    start, best, res = dict(bsp), None, {}
    for alt in ({}, *(BSP_ALTERNATIVES if retry else ())):
        bsp.clear()
        bsp.update(start | alt)
        res = build()
        if not res.get("ok"):
            break
        res["bsp"] = g = bspcheck.gate(out, design_faults())
        if best is None or len(g["faults"]) < best[0]:
            best = (len(g["faults"]), alt)
        if g["ready"]:
            break
    if best and best[1] != alt:  # the last try wasn't the best one
        bsp.clear()
        bsp.update(start | best[1])
        res = build()
        if res.get("ok"):
            res["bsp"] = bspcheck.gate(out, design_faults())
    if best and best[1] and res.get("ok"):
        res["bsp"]["settings"] = best[1]
    return res


def _verdict(res: dict, verified: bool = True) -> dict:
    """First line of a build report. A map with a BSP fault is never ready."""
    g = res.get("bsp") or {"ready": False, "faults": ["no build"]}
    if g["ready"] and verified:
        return {"ready": True}
    return {"ready": False, "NOT READY": g["faults"][:8] or ["the verification build left issues, see verification"]}


def _patch_faults(pp, out: Path) -> list[str]:
    """Design checks of a patched map, without the faults the author's own build already has at the same place."""
    def faults(d, f):
        return [x for x in unrbsp.missing_faces(d, f, max_items=50) + unrbsp.missing_sheets(d, f, max_items=50) + render3d.invisible_solid(d, f, max_items=50) if x.startswith("FAIL")]
    mine = faults(pp.combined_doc(), out)
    old = faults(pp.base_doc(), Path(pp.source)) if mine else []
    if not old or len(old) > 12:  # a base that isn't the plain export of the source (a scaled plan) can't excuse anything
        return mine

    def at(x):
        m = re.search(r"(?:at|around) \[([^\]]+)\]", x)
        return np.array([float(v) for v in m.group(1).split(",")]) if m else np.full(3, np.nan)
    return [x for x in mine if not any(np.abs(at(x) - at(o)).max() < 128 for o in old)]


@mcp.tool()
def repair_bsp(path: str, new_name: str = "") -> str:
    """Check a built map for BSP faults the game shows as black holes or missing collision, and repair the black holes. Run it on a
    map after 'Build All' in UnrealEd (a rebuild there makes the faulty data again), or on any map that shows a black area.
    path: map name or file. Only maps this tool built are repaired in place; for others give new_name, the original stays as it is."""
    src = _resolve_map(path)
    if isinstance(src, str):
        return src
    if new_name:
        out = (ucc.GAME_DIR / "Maps" / _safe_name(new_name.removesuffix(".unr"))).with_suffix(".unr")
        if out.exists():
            return f"{out} exists. Choose another name."
        out.write_bytes(src.read_bytes())
        _built_registry(add=str(out))
    elif str(src.resolve()) in {str(Path(f).resolve()) for f in _built_registry()}:
        out = src
    else:
        faults = bspcheck.check(src)
        return json.dumps({"ready": not faults, "faults": faults, "warnings": bspcheck.warnings(bspcheck.World(src)),
                           "note": "read only: pass new_name for a repaired copy"}, indent=1)
    return json.dumps({"map": str(out)} | bspcheck.gate(out), indent=1)


def _metrics_report(d: MapDoc, detail: bool) -> str:
    m = mmetrics.compute(d)
    checks = rules.evaluate(m)
    out = {"summary": rules.summary(checks), "checks": checks}
    keep = ("flag_dist_straight", "flag_dist_walk", "routes", "walk_area_kuu2", "height_range", "floor_levels",
            "corridor_width_median", "narrow_spots_pct", "sightline_median", "sightline_p90", "sightline_p99",
            "long_sightlines_pct", "flag_entrances", "level_change_walk_median", "spawns", "spawns_per_team",
            "spawn_to_own_flag", "spawn_to_enemy_flag", "spawn_forwardness", "movement_links",
            "headroom_median", "headroom_over_640_pct", "dead_end_pct_near_flags", "isovist_median_Muu2",
            "free_structures_near_flags")
    out["metrics"] = {k: m.get(k) for k in keep}
    if detail:
        out["spawn_details"] = m.get("spawn_details")
    return json.dumps(out, indent=1, default=str)


@mcp.tool()
def map_metrics(detail: bool = False) -> str:
    """Score the open CTF map against iCTF community rules and the ranges of community-liked pool maps
    (Klondike, Command, Duku, Iztac, Anfractuous, Nuance99, Rune, Acrony): spawns (not in flag room / no flag
    line of sight / forward / 8+ per team), openness, size, flag distance, cross-map sightlines, number of levels,
    elevation access, flag-room entrances. Walk model includes kickers, teleporters, lifts. detail=True adds
    per-spawn distances. Needs both flags (add_flag). Takes ~5-20 s."""
    return _metrics_report(whole(), detail)


@mcp.tool()
def analyze_existing_map(path: str, detail: bool = False) -> str:
    """Measure any existing map (.unr or exported .t3d) with the same metrics and rules - e.g. compare your own
    work, or study a pool map. A .unr is exported headlessly to T3D first (read-only; the file is not changed)."""
    got = _export_existing(path)
    if isinstance(got, str):
        return got
    return _metrics_report(import_t3d(got[0]), detail)


# ---------------------------------------------------------------- patch mode (editing existing maps)
def _resolve_map(path: str) -> Path | str:
    p = Path(path)
    if not p.exists():
        cand = ucc.GAME_DIR / "Maps" / (path if path.lower().endswith(".unr") else path + ".unr")
        if not cand.exists():
            return f"Not found: {path}"
        p = cand
    return p


@mcp.tool()
def open_existing_map(path: str, new_name: str, verify: bool = True) -> str:
    """Start editing an EXISTING map (patch mode). path: a map name from Maps\\, or a .unr path. new_name: the
    project / output map name, e.g. 'CTF-Nuance99-RE1' - must differ from the original, which is never modified.
    The map is exported headlessly and kept verbatim; edits are recorded on top of it:
    remove_actors / restore_actors / move_actors / set_actor_properties change original actors (find them with
    list_actors); the normal geometry tools (add_box, add_room, add_light, add_player_start, ...) add NEW elements
    (ids >= 100001). New brushes without an explicit texture take texture and alignment from the matching faces of
    the original, so they continue its texturing seamlessly. preview / analyze_map / map_metrics / check_textures
    work on original + edits; build_map verifies, then builds on top of the loaded original (embedded textures,
    sounds and scripts are kept) and saves Maps\\<new_name>.unr.
    verify=True first checks the map survives an UNMODIFIED rebuild (baseline; ~10-30 s): if it doesn't, edits
    can't be judged against it - say so to the user."""
    src = _resolve_map(path)
    if isinstance(src, str):
        return src
    new_name = _safe_name(new_name)
    if new_name.lower() == src.stem.lower():
        return "new_name must differ from the original map's name (the original is never overwritten)."
    if (PROJECTS / f"{new_name}.patch.json").exists() or (PROJECTS / f"{new_name}.json").exists():
        return f"Project '{new_name}' already exists - open_map('{new_name}') or choose another name."
    work = ucc.WORK / "patch" / new_name
    if src.suffix.lower() != ".unr":  # e.g. a Cache .uxx: UCC only exports .unr files
        import shutil
        work.mkdir(parents=True, exist_ok=True)
        dst = work / "source" / (src.stem + ".unr")
        dst.parent.mkdir(exist_ok=True)
        shutil.copy2(src, dst)
        src = dst
    base = pmode.export_source(src, work)
    pp = pmode.PatchProject(new_name, str(src.resolve()), str(base.resolve()), src.stem)
    gt_note = None
    li = pp.actor("LevelInfo0")
    if new_name.upper().startswith("CTF-") and li and not pmode.get_prop(li["text"], "DefaultGameType"):
        # Without it, UnrealEd's Play Map (and 'open <map>' without ?game=) starts DeathMatch: no flags.
        pp.props["LevelInfo0"] = {"DefaultGameType": "Class'Botpack.CTFGame'"}
        gt_note = ("Set LevelInfo0.DefaultGameType=Botpack.CTFGame (the original had none, so Play Map "
                   "started DeathMatch without flags).")
    if verify:
        pp.baseline = pmode.baseline(pp)
    STATE.update(doc=pp.overlay, name=new_name, patch=pp)
    save()
    out = [get_map()] + ([gt_note] if gt_note else [])
    if pp.baseline and not pp.baseline.get("survives_rebuild", pp.baseline["clean"]):
        out.append("WARNING: even an UNMODIFIED headless rebuild differs from the original (zones merge or many "
                   "actors change zone - see baseline), with every BSP setting tried. Edits can't be verified "
                   "reliably against this map: tell the user before editing.")
    elif pp.baseline and pp.baseline["bsp"] != {"mode": "good", "balance": 15, "portal_bias": 70}:
        out.append(f"Note: this map only rebuilds like the original with BSP settings {pp.baseline['bsp']} "
                   "(chosen automatically and used for all builds of this project).")
    return "\n".join(out)


@mcp.tool()
def list_actors(cls: str = "", near: list[float] | None = None, radius: float = 1024, csg: str = "",
                limit: int = 60) -> str:
    """Patch mode: find actors of the original map. cls filters by class (e.g. 'Brush', 'Light', 'PlayerStart',
    'ZoneInfo', 'Mover'; substring match), near=[x,y,z] + radius by position, csg ('subtract'/'add'/'semisolid'/
    'portal') for brushes. Brushes show their bounds and textures. Removed / changed actors are marked."""
    pp = patch_project()
    if pp is None:
        return "Not in patch mode - use open_existing_map first."
    bd = pp.base_doc()
    rows = []
    info = {}
    for e in bd.elements:
        if e.kind == "brush":
            pts = np.array([v for q in e.params["polys"] for v in q], float) + np.array(e.params["location"], float)
            kind = "portal" if e.params.get("poly_flags", 0) & PF_PORTAL else e.params.get("csg")
            tex = sorted({t["texture"] for t in e.params.get("polytex", []) if t.get("texture")})
            info[e.params["group"]] = (pts.min(0), pts.max(0), kind, tex)
    _, blocks, _, _ = pp.base()
    for b in blocks:
        if cls and cls.lower() not in b["cls"].lower():
            continue
        blk = pp.actor(b["name"])["text"]
        loc = np.array(pmode._vec(pmode.get_prop(blk, "Location")))
        if b["cls"] == "Brush":
            if b["name"] not in info:
                continue
            lo, hi, kind, tex = info[b["name"]]
            if csg and kind != csg:
                continue
            centre = (lo + hi) / 2
        else:
            if csg:
                continue
            centre = loc
        if near is not None and np.linalg.norm(centre - np.array(near, float)) > radius:
            continue
        st = " REMOVED" if b["name"] in pp.removed else " CHANGED" if b["name"] in pp.props else ""
        if b["cls"] == "Brush":
            rows.append((np.linalg.norm(centre - np.array(near, float)) if near is not None else 0,
                         f"{b['name']} {kind} min={[round(v) for v in lo]} max={[round(v) for v in hi]} tex={tex[:3]}{st}"))
        else:
            rows.append((np.linalg.norm(centre - np.array(near, float)) if near is not None else 0,
                         f"{b['name']} ({b['cls']}) at {[round(v) for v in loc]}{st}"))
    rows.sort(key=lambda r: r[0])
    return f"{len(rows)} actors" + (f" (showing {limit})" if len(rows) > limit else "") + ":\n" + \
        "\n".join(r[1] for r in rows[:limit])


@mcp.tool()
def remove_actors(names: list[str]) -> str:
    """Patch mode: delete actors of the original map (brushes, lights, spawns, ...) by name (see list_actors).
    Undo with restore_actors. Removing a subtract brush fills its space; removing an add brush opens it."""
    pp = patch_project()
    if pp is None:
        return "Not in patch mode."
    pp.remove(names)
    save()
    return f"Removed {names}."


@mcp.tool()
def restore_actors(names: list[str]) -> str:
    """Patch mode: undo remove_actors / move_actors / set_actor_properties for these original actors."""
    pp = patch_project()
    if pp is None:
        return "Not in patch mode."
    pp.restore(names)
    save()
    return f"Restored {names} to the original."


@mcp.tool()
def move_actors(names: list[str], delta: list[float]) -> str:
    """Patch mode: move original actors by delta [dx,dy,dz]. Brushes move with their textures."""
    pp = patch_project()
    if pp is None:
        return "Not in patch mode."
    pp.move(names, delta)
    save()
    return f"Moved {names} by {delta}."


@mcp.tool()
def set_actor_properties(name: str, properties: dict) -> str:
    """Patch mode: set top-level properties of an original actor as T3D text, e.g.
    {"LightBrightness": "200"}, {"Location": "(X=0.000000,Y=64.000000,Z=-128.000000)"}, {"DamagePerSec": "300"}.
    A value of null deletes the property (back to the class default)."""
    pp = patch_project()
    if pp is None:
        return "Not in patch mode."
    pp.set(name, {k: (None if v is None else str(v)) for k, v in properties.items()})
    save()
    return f"{name}: {properties}"


@mcp.tool()
def review_map(path: str = "", rebuild_check: bool = False, max_findings: int = 40) -> str:
    """Read-only audit of an existing map (map name, .unr or exported .t3d) - or, with no path in patch mode, of
    original + edits. One list of findings, most severe first, each with location, actors and a fix hint:
    * from the AUTHOR'S build (zones/leaves stored on every actor): zone leaks (zones that share a zone - wrong zone
      names, stats, damage), spawns / flags / nav points in solid, spawns in hazard zones;
    * spawns: fewer than 8 per team, overlapping spawns (telefrags), spawns clipping geometry;
    * teleporters pointing nowhere, LevelInfo game type;
    * iCTF gameplay rules (as map_metrics), texture seams / corner steps against the pool's ranges;
    * rebuild_check=True (+10-60 s): does the map survive an unmodified headless rebuild (needed for patch-mode edits)?
    Takes ~10-20 s without the rebuild check."""
    pp = patch_project()
    if not path and pp is not None:
        text = pp.compose()
        sizes = texpkg.TextureSizes(ucc.GAME_DIR, ucc.WORK, packages=pp.packages(), map_file=Path(pp.source))
        r = mreview.review(text, STATE["name"], sizes, pp.baseline if rebuild_check else None)
        r["note"] = "patch mode: findings are for original + edits; zone/solid findings come from the ORIGINAL build"
    else:
        if not path:
            return "Give a map name or path (or open_existing_map first to review original + edits)."
        got = _export_existing(path)
        if isinstance(got, str):
            return got
        t3d, unr = got
        rebuild = None
        if rebuild_check and unr is not None:
            base = pmode.export_source(unr, ucc.WORK / "review" / unr.stem)
            tmp = pmode.PatchProject(f"_review_{unr.stem}", str(unr.resolve()), str(base.resolve()), unr.stem)
            rebuild = pmode.baseline(tmp)
            got = _export_existing(path)  # the baseline used the export folder; export again
            t3d, unr = got
        r = mreview.review_file(t3d, unr, rebuild)
    r["findings"] = r["findings"][:max_findings]
    return mreview.summary(r, max_findings) + "\n\n" + json.dumps(
        {k: r[k] for k in ("counts", "stats", "textures", "rebuild") if k in r}, indent=1, default=str)


def _layout_for(path: str) -> dict | str:
    """Layout spec of a map path / name, or (no path) of the open project or patch project. Cached per source."""
    cache = STATE.setdefault("layouts", {})
    if path:
        got = _export_existing(path)
        if isinstance(got, str):
            return got
        t3d, unr = got
        key = str((unr or t3d).resolve()) + str((unr or t3d).stat().st_mtime)
        if key not in cache:
            text = t3d.read_text(encoding="utf-8-sig", errors="replace")
            if unr is not None:
                text = text.replace(f"'{unr.stem}.", "'MyLevel.")
            from t3dimport import import_t3d_text
            cache[key] = mlayout.extract(import_t3d_text(text, (unr or t3d).stem))
        return cache[key]
    if STATE["doc"] is None:
        return "Give a map name or path, or open a project."
    d = whole()
    if patch_project() is None:  # a generated project: give it the same shape as an imported map
        from t3dimport import import_t3d_text
        d = import_t3d_text(d.to_t3d(), STATE["name"])
    return mlayout.extract(d)


@mcp.tool()
def extract_layout(path: str = "") -> str:
    """Layout spec of an existing map (name / .unr / .t3d), or with no path of the open project: the basis for a
    remake and for comparing a remake with its original. Regions = the author's zones (sealed by zone portals) with
    floor area, footprint, floor height levels and headroom; connections between regions (position, width, height);
    flags; spawns per team with their region; kickers / teleporters / lifts; hazards; symmetry (mirror_x / mirror_y /
    rotate180 + centre, i.e. what mirror_map needs). Look at layout_image too - regions of maps with few or leaking
    zones span several rooms."""
    sp = _layout_for(path)
    if isinstance(sp, str):
        return sp
    return json.dumps(mlayout.public(sp), indent=1, default=str)


@mcp.tool()
def layout_image(path: str = "", layer: str = "top") -> Image:
    """Floor height map from above of an existing map (or, with no path, the open project): every walkable floor
    coloured by height, region (zone) outlines and names with their median floor height, connections (white circles),
    spawns (triangles) and flags (squares), 1024uu grid. layer='top' shows the highest floor of each spot,
    'lower' the floor underneath where floors are stacked. Use it as the reference when remaking a map, and to
    compare the remake with the original."""
    sp = _layout_for(path)
    if isinstance(sp, str):
        raise ValueError(sp)
    return Image(data=mlayout.render(sp, layer), format="png")


def _assets_for(path: str) -> dict | str:
    cache = STATE.setdefault("assets", {})
    got = _export_existing(path)
    if isinstance(got, str):
        return got
    t3d, unr = got
    key = str((unr or t3d).resolve()) + str((unr or t3d).stat().st_mtime)
    if key not in cache:
        text = t3d.read_text(encoding="utf-8-sig", errors="replace")
        full = {}
        if unr is not None:
            text = text.replace(f"'{unr.stem}.", "'MyLevel.")
            try:
                full = texpkg.Package(unr).imported_textures()
            except Exception:
                full = {}
        cache[key] = massets.extract(text, (unr or t3d).stem, full)
    return cache[key]


@mcp.tool()
def extract_assets(path: str) -> str:
    """What an existing map offers for reuse when making a map "like" it (or remaking it): decorations (non-gameplay
    actors such as barrels, fans, plants: class, count, properties), prefabs (clusters of touching detail brushes -
    pipes, neon signs, fire escapes, fans, crates, railings - with size, textures, special flags and a label; similar
    copies are listed once with a count) and special surfaces (unlit / translucent / masked textures: neon, glass,
    grates, posters). Place them with add_asset. Use the source's look - its assets and texture set - not its layout."""
    a = _assets_for(path)
    if isinstance(a, str):
        return a
    return json.dumps(massets.public(a), indent=1, default=str)


@mcp.tool()
def add_asset(source: str, asset: str, location: list[float], yaw: float = 0, texture: str = "",
              size: list[float] | None = None) -> str:
    """Copy an asset listed by extract_assets(source) into the open map:
    * 'prefab:N' - its brushes with their original textures and texture alignment; the prefab's base centre lands
      on `location` (z = the floor it should stand on, or the wall height for wall-mounted signs), rotated by yaw.
      Textures embedded in the source map (MyLevel - they exist only there) are replaced by `texture`, or by the
      prefab's most used packaged texture; the result lists the substitutions.
    * 'deco:<Class>' - the decoration actor with its properties (mesh, skin, scale) at `location`, facing `yaw`.
    * 'surface:<Package.Texture>' - that texture on a flat panel: size=[width, height] (default: its typical size),
      centred on `location`, facing yaw (0 = facing +X); e.g. a neon sign or poster on a wall. Unlit / translucent /
      masked flags are kept.
    Mirror_map copies assets too (in mirror modes, text on signs reads mirrored - use rotate180 or place signs per
    side). Assets are decoration: check map_metrics afterwards if one blocks a route."""
    a = _assets_for(source)
    if isinstance(a, str):
        return a
    d = doc()
    if asset.startswith("prefab:"):
        replaced: dict = {}
        els = [d.add("brush", **params)
               for params in massets.place_prefab(a, asset, location, yaw, fallback=texture, replaced=replaced)]
        note = ""
        if replaced:  # MyLevel textures of the source map don't exist in this map
            note = " | textures embedded in the source map replaced: " + ", ".join(
                f"{k} -> {v}" for k, v in replaced.items()) + " (pass texture= to choose)"
        return _added(*els) + note
    if asset.startswith("deco:"):
        cls = asset[5:]
        g = next((x for x in a["decorations"] if x["class"] == cls), None)
        if g is None:
            return f"No decoration {cls} in {source}"
        pkg = ""
        got = _export_existing(source)
        if not isinstance(got, str) and got[1] is not None:
            try:
                pkg = texpkg.Package(got[1]).imported_classes().get(cls.lower(), "")
            except Exception:
                pkg = ""
        params = {"class": cls, "props": g["props"], "location": list(location), "yaw": yaw}
        if pkg and pkg.lower() not in ("engine", "core", "myLevel".lower()):
            params["package"] = pkg  # code package to load at build time (e.g. Botpack for barrel3)
        return _added(d.add("actor", **params))
    if asset.startswith("surface:"):
        tex = asset[8:]
        g = next((x for x in a["surfaces"] if x["texture"] == tex), None)
        if g is None:
            return f"No special surface {tex} in {source}"
        w, h = (size or g["typical_size"])[:2]
        flags = 0
        for bit, name in massets.SPECIAL.items():
            if name in g["flags"]:
                flags |= bit
        e = d.add("brush", shape="sheet", csg="nonsolid", location=list(location), width=float(w), height=float(h),
                  axis="x", yaw=yaw, texture=tex, poly_flags=flags | 0x100, group="Asset_surface")
        return _added(e)
    return "asset must be 'prefab:N', 'deco:<Class>' or 'surface:<Package.Texture>' (see extract_assets)"


@mcp.tool()
def align_textures(kinds: list[str] | None = None, near: list[float] | None = None, radius: float = 0,
                   max_fixes: int = 500) -> str:
    """Patch mode: fix texture seams and corner steps on the ORIGINAL map's own brushes (geometry untouched).
    kinds: ["seams", "corner_steps"] (default both). Seams: each group of touching coplanar faces with the same
    texture gets the mapping of its largest face. Corner steps: the smaller wall is shifted vertically so its
    horizontal bands continue the larger wall's. near=[x,y,z] + radius limits it to one area. Undo per brush with
    restore_actors. Reports seams / steps before and after. Klondike: 457 -> 10 seams, 4 -> 0 steps."""
    pp = patch_project()
    if pp is None:
        return "Not in patch mode - open_existing_map first."
    sizes = texpkg.TextureSizes(ucc.GAME_DIR, ucc.WORK, packages=pp.packages(), map_file=Path(pp.source))
    r = pmode.align_textures(pp, sizes, tuple(kinds or ("seams", "corner_steps")), near, radius, max_fixes)
    save()
    return json.dumps(r, indent=1, default=str)


def _build_patch(filename: str, lighting: bool, paths: str, overwrite: bool, accept_issues: bool) -> str:
    pp = patch_project()
    fn = filename or f"{STATE['name']}.unr"
    if not fn.lower().endswith(".unr"):
        fn += ".unr"
    out = (ucc.GAME_DIR / "Maps" / _safe_name(fn[:-4])).with_suffix(".unr")
    if out.resolve() == Path(pp.source).resolve() or out.stem.lower() == Path(pp.source).stem.lower():
        return "Refusing to overwrite the original map. Choose another filename."
    if out.exists() and not overwrite and str(out) not in _built_registry():
        return f"{out} exists and was not created by this tool. Pass overwrite=True to replace it."
    report: dict = {}
    try:
        report["verification"] = v = pmode.verify(pp)
    except RuntimeError as ex:
        return json.dumps({"verification_error": str(ex)}, indent=1)
    if not v["ok"] and not accept_issues:
        report["stopped"] = ("The edits introduce problems (see verification). Fix them, or pass accept_issues=True "
                             "to build anyway.")
        return json.dumps(report, indent=1, default=str)
    res = _gated(lambda: pmode.build(pp, out, light=lighting, paths=paths), out, pp.bsp, lambda: unrbsp.walk_surface_problems(STATE["doc"], out) + _patch_faults(pp, out))
    if res.get("bsp", {}).get("settings"):
        save()
    res.pop("probe_results", None)
    if res.get("ok"):
        _built_registry(add=str(out))
        walk = unrbsp.walk_surface_problems(STATE["doc"], out)  # ramps / stairs added in this patch
        if walk:
            res["problems"] = res.get("problems", []) + walk
        try:
            td = pmode.texture_delta(pp, max_items=3)
            res["textures"] = {"new_problems": td["counts"], "examples": td["new_seams"][:3] + td["new_corner_steps"][:3]}
        except Exception as ex:
            res["textures"] = {"error": str(ex)}
    report["final_build"] = res
    return json.dumps(_verdict(res, v["ok"]) | report, indent=1, default=str)


def _export_existing(path: str) -> tuple[Path, Path | None] | str:
    """(exported .t3d, source .unr or None) for a map name / .unr / .t3d path. The .unr is never modified."""
    p = Path(path)
    if not p.exists():
        cand = ucc.GAME_DIR / "Maps" / (path if path.lower().endswith(".unr") else path + ".unr")
        if not cand.exists():
            return f"Not found: {path}"
        p = cand
    if p.suffix.lower() != ".unr":
        return p, None
    out = ucc.WORK / "analyze_export"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*.t3d"):
        f.unlink()
    ucc._run(["batchexport", str(p), "Level", "t3d", str(out)], timeout=300)
    t = out / "MyLevel.t3d"
    if not t.exists():
        return "Export failed (missing dependencies?)"
    return t, p


def _pool_texture_ranges() -> dict:
    try:
        pool = json.loads((Path(__file__).parent / "research" / "texalign_pool.json").read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for k in ("seams_per100", "corner_steps_per100", "distorted_per100", "wall_base_share"):
        vals = sorted(v[k] for v in pool.values() if v.get(k) is not None)
        if vals:
            out[k] = {"min": vals[0], "median": vals[len(vals) // 2], "max": vals[-1]}
    return out


def _split_asset_textures(d, r: dict) -> dict:
    """Map texture-check items to project element ids (in place) and count the seams / corner steps / distortions
    that lie entirely inside one prop: generated ones (round rims a few uu deep) or prefabs copied with add_asset. Those keep the source map's own alignment
    (CTF-Slumgate: all 18 seams were inside DOM-Condemned's lamp, dumpster and grates), so the generated-geometry
    target of 0 seams / 0 steps excludes them. Needs uncapped lists (max_items large)."""
    order = [e.id for e in d.ordered_brushes()]
    assets = {e.id for e in d.elements if "polytex" in e.params or e.params.get("group") == "Mass" and e.params.get("design") in ("claws", "ribcage", "cradle") or str(e.params.get("group", "")).startswith(("Asset_", "Prop_", "Wall_"))}
    for key in ("seam_list", "corner_step_list", "corner_pan_list", "distorted_list", "wall_base_list"):
        for it in r.get(key, []):  # T3D brush names -> project element ids
            names = it.get("brushes") or [it.get("brush")]
            it["element_ids"] = [order[int(n[5:]) - 1] for n in names
                                 if n and n.startswith("Brush") and n[5:].isdigit() and 0 < int(n[5:]) <= len(order)]
            it.pop("ids", None), it.pop("id", None)

    def n_in_assets(key):
        return sum(1 for it in r.get(key, []) if it["element_ids"] and set(it["element_ids"]) <= assets)
    return {"seams": n_in_assets("seam_list"), "corner_steps": n_in_assets("corner_step_list"),
            "distorted": n_in_assets("distorted_list")}


@mcp.tool()
def check_textures(path: str = "", max_items: int = 12) -> str:
    """Texture alignment check. No path: the open project (as it will be built). With path: an existing map
    (map name, .unr or exported .t3d; read-only). Only faces visible after CSG count. Reports
    seams (coplanar touching faces, same texture, mapping offset/rotated -> visible break), band steps where walls
    meet at a corner, distorted mappings (stretched/skewed/odd scale/tilted), mirrored faces, and walls whose
    texture doesn't start at their bottom edge - each with world location and brush (project element id for
    projects). Existing maps are compared with the community pool's ranges (pool maps are far from perfect: there
    the useful question is whether an EDIT adds new problems - compare before/after). Generated maps should be
    0 seams / 0 steps. Takes ~1 s for projects, 5-60 s for big existing maps."""
    if not path and patch_project() is not None:
        td = pmode.texture_delta(patch_project(), max_items)
        return ("Patch mode: only problems the EDITS add count (the original's own are listed under 'before').\n"
                + json.dumps(td, indent=1, default=str))
    if not path:
        d = doc()
        r = texalign.check_mapdoc(d, ucc.GAME_DIR, ucc.WORK, 100000)
        split = _split_asset_textures(d, r)
        for key in ("seam_list", "corner_step_list", "corner_pan_list", "distorted_list", "wall_base_list"):
            r[key] = r[key][:max_items]
        r["copied_assets"] = split
        if any(split.values()):
            r["note"] = ("counts above include problems inside prefabs copied with add_asset (the source author's own "
                         "alignment): " + json.dumps(split) + " - the 0 seams / 0 steps target is for the generated "
                         "geometry, i.e. the counts minus these")
    else:
        got = _export_existing(path)
        if isinstance(got, str):
            return got
        t3d, unr = got
        sizes = texpkg.TextureSizes(ucc.GAME_DIR, ucc.WORK, map_file=unr)
        r = texalign.check(import_t3d(t3d), sizes, max_items)
        for key in ("seam_list", "corner_step_list", "corner_pan_list", "distorted_list", "wall_base_list"):
            for it in r[key]:
                it.pop("ids", None), it.pop("id", None)
        r["pool_reference"] = _pool_texture_ranges()
    return texalign.summary(r) + "\n\n" + json.dumps(r, indent=1, default=str)


@mcp.tool()
def reorder_elements(ids: list[int], position: str = "last") -> str:
    """Change brush (CSG) order - the classic fix for BSP errors. position: 'first' | 'last' | 'before:<id>' |
    'after:<id>'. Careful: moving a subtract past an overlapping add (or vice versa) changes the geometry.
    Zone portals are always emitted after all other brushes regardless."""
    d = doc()
    els = [d.get(i) for i in ids]
    if any(e is None for e in els):
        return "unknown id"
    for e in els:
        d.elements.remove(e)
    if position == "first":
        d.elements[0:0] = els
    elif position == "last":
        d.elements += els
    else:
        how, ref = position.split(":")
        r = d.get(int(ref))
        k = d.elements.index(r) + (1 if how == "after" else 0)
        d.elements[k:k] = els
    save()
    return "Brush order now: " + " ".join(f"#{e.id}" for e in d.ordered_brushes())


@mcp.tool()
def set_bsp_options(mode: str | None = None, balance: int | None = None, portal_bias: int | None = None) -> str:
    """UnrealEd Build Options for the BSP: mode 'good' (default) | 'optimal' | 'lame'; balance 0-100 (default 15,
    tree balance vs. fewer cuts); portal_bias 0-100 (default 70)."""
    d = patch_project() or doc()
    if mode is not None:
        d.bsp["mode"] = mode
    if balance is not None:
        d.bsp["balance"] = balance
    if portal_bias is not None:
        d.bsp["portal_bias"] = portal_bias
    save()
    return json.dumps(d.bsp)


SKY_COVER_GROUP = "SkyStepCover"


def _cover_sky_steps(d: MapDoc) -> list[str]:
    """Hide wall strips between two sky ceilings of different heights (CTF-Slumgate: a brick 'beam' floating in
    the sky, visible from one side only). Each strip gets a thin semisolid block in front of it with sky on every
    face, so the step disappears into the sky. A block (not a carve) adds no open space, so zoning can't change.
    Recomputed on every build; returns what changed."""
    old = [e for e in d.elements if e.params.get("group") == SKY_COVER_GROUP]
    for e in old:
        d.remove(e.id)
    want = []
    for s in analysis.sky_steps(d):
        nx, ny = s["normal"]
        a, b = s["a"], s["b"]
        pts = [a, b, [b[0] + 16 * nx, b[1] + 16 * ny], [a[0] + 16 * nx, a[1] + 16 * ny]]
        pts = [[d.snap(p[0]), d.snap(p[1])] for p in pts]
        if len({tuple(p) for p in pts}) < 3:
            continue
        cx = d.snap(sum(p[0] for p in pts) / 4)
        cy = d.snap(sum(p[1] for p in pts) / 4)
        z0, z1 = s["z"]
        want.append(dict(shape="prism", csg="semisolid", location=[cx, cy, (z0 + z1) / 2],
                         points=[[p[0] - cx, p[1] - cy] for p in pts], height=z1 - z0, texture="",
                         face_flags={"top": PF_FAKEBACKDROP, "bottom": PF_FAKEBACKDROP, "sides": PF_FAKEBACKDROP},
                         group=SKY_COVER_GROUP, covers=f"wall of #{s['wall_of']} above sky ceiling of #{s['above']}"))
    same = len(want) == len(old) and all(w == {k: v for k, v in o.params.items()} for w, o in zip(want, old))
    if same:  # unchanged: put the old elements back with their ids
        d.elements += old
        return []
    for w in want:
        d.add("brush", **w)
    return [f"{w['covers']}: {w['height']:.0f}uu sky step at z={w['location'][2] - w['height'] / 2:.0f}" for w in want] or \
        ([f"removed {len(old)} sky-step cover(s) no longer needed"] if old else [])


def _clear_of(d: MapDoc, a, b) -> bool:
    """True if a face plane of brush b has all of brush a on its outside (a lamp above a stair ramp doesn't overlap it)."""
    la, pa = d.brush_polys(a)
    V = np.array([v for p in pa for v in p.verts], float) + np.array(la, float)
    lb, pb = d.brush_polys(b)
    C = np.array([v for p in pb for v in p.verts], float).mean(0) + np.array(lb, float)
    for p in pb:
        w = np.array(p.verts, float) + np.array(lb, float)
        n = np.cross(w[1] - w[0], w[2] - w[0])
        n /= np.linalg.norm(n)
        s = 1 if n @ (w[0] - C) >= 0 else -1
        if (s * ((V - w[0]) @ n) >= -1).all():
            return True
    return False


def _spot_taken(d: MapDoc, lo, hi, lanes) -> str:
    """Why cover with the bounds lo..hi must not stand there, or ''."""
    for x in d.elements:
        r = {"playerstart": 64, "flag": 64, "kicker": PAD_CLEAR}.get(x.kind)
        if r and abs(x.params["location"][2] - lo[2]) < 128:
            q = np.array(x.params["location"], float)
            if np.linalg.norm(np.maximum(0, np.maximum(lo - q, q - hi))[:2]) < r:
                return f"on or beside {x.kind} #{x.id}: keep {r} clear"
    door = detail.in_doorway(d, lo, hi, lanes)
    return "" if door is None else (f"in the way in front of opening #{door}: players run there. Put it in a corner, beside the door "
                                    "or against a pillar")


LIFT_RAISED = 8  # the plate shows above the floor (pool lifts: 4-40 above it, or in a shaft)
LIFT_TOPS = {"tech": ("ShaneChurch.Woodf2", "UTtech1.Base.metals5"), "ancient": ("ShaneChurch.Woodf2", "Ancient.Walls.Tilesa"),
             "alien": ("Queen.Floor.Q_pth", "Queen.Ceiling.Qcl")}  # Acrony's deck
LIFT_DESIGNS = ("plate", "grate", "planks", "octagon", "piston")
LIFT_WOOD = ("Mine.Floor.Woodmai2", "ShaneChurch.Woodf2")


def _fresh_sky(theme: str) -> str:
    """The sky among those that fit the style that the latest projects used least."""
    fit = skies.FITS.get(theme, tuple(skies.SKIES))
    n = dict.fromkeys(fit, 0)
    for k, f in enumerate(sorted(PROJECTS.glob("*.json"), key=lambda f: -f.stat().st_mtime)[:12]):
        if f.stem != STATE["name"]:
            for u in set(re.findall(r'"sky_design": "(\w+)"', f.read_text(encoding="utf-8"))) & set(n):
                n[u] += 12 - k
    return min(fit, key=lambda q: n[q])


def _place_of(d: MapDoc, x: float, y: float, z: float) -> str:
    """Kind of place for a pad: the map's theme, narrowed down by its textures and the floor under the pad."""
    floor = (detail.floor_texture(d, x, y, z) or "").lower()
    if floor.startswith("genearth.") or re.search(r"rok|rock|dirt|mud|sand|cave", floor):
        return "cave"
    theme, pack = detail.theme_of(d)["name"], {t.split(".")[0].lower() for t in (floor, d.default_texture or "")}
    if theme == "ancient":
        return "castle" if pack & {"castle1", "castle3", "castle", "nalicast", "shanechurch"} else "ancient"
    if theme == "industrial":
        return "city" if pack & {"city", "slums", "decayeds", "noxxpack", "jwsky"} else "industrial"
    return "alien" if theme == "alien" else "futuristic"


def _fresh_pad(d: MapDoc, x: float, y: float, z: float, place: str, targeted: bool) -> str:
    own = [(e.params.get("pad", ""), not e.params.get("keep_speed")) for e in d.elements if e.kind == "kicker"]
    return pads.pick(place or _place_of(d, x, y, z), targeted, [p for w in _ways_up(10) for p in w["pads"]], own)


def _fresh_lift(theme: str) -> str:
    """The lift design that this project and the latest ones used least, among those that fit the style."""
    fit = {"ancient": ("planks", "octagon", "piston", "plate"), "alien": ("octagon", "piston", "grate"), "tech": ("grate", "piston", "octagon", "plate")}.get(
        theme, ("grate", "planks", "plate", "piston", "octagon"))
    n = dict.fromkeys(fit, 0)
    for e in doc().elements:
        if e.kind == "mover" and e.params.get("design") in n:
            return e.params["design"]  # one family per map; ask for another by name
    for k, f in enumerate(sorted(PROJECTS.glob("*.json"), key=lambda f: -f.stat().st_mtime)[:10]):
        if f.stem == STATE["name"]:
            continue
        try:
            used = {e["params"].get("design") or "plate" for e in json.loads(f.read_text(encoding="utf-8"))["elements"] if e["kind"] == "mover"}
        except (ValueError, OSError, KeyError, TypeError):
            continue
        for u in used & set(n):
            n[u] += 10 - k
    return min(fit, key=lambda q: n[q])


def _same_way_up(d: MapDoc, kind: str, at, top_z: float, skip: int = -1) -> str:
    """Another lift or pad doing the same job close by, or '' (CTF-Voltaic-v2: two lifts to one deck, two pads side by side)."""
    sp = None
    for x in d.elements:
        if x.kind not in ("mover", "kicker") or x.id == skip:
            continue
        p = x.params
        q = np.array(p["location"], float)
        top = p["target"][2] if x.kind == "kicker" else p.get("jump_to") or q[2] + p["size"][2] / 2 + p["travel"]
        dist = float(np.hypot(q[0] - at[0], q[1] - at[1]))
        if x.kind == kind == "kicker" and dist < 600 and abs(q[2] - at[2]) < 128:
            return f"kicker #{x.id} is only {dist:.0f} away: use one keep_speed pad between the two targets instead"
        if x.kind == kind == "mover" and dist < 900 and abs(top - top_z) < 64 and abs(q[2] - at[2]) < 96:
            sp = sp or detail.Space(d)
            t = np.linspace(0, 1, 40)[:, None]
            line = (1 - t) * np.array([[at[0], at[1], at[2] + 56]]) + t * np.array([[q[0], q[1], at[2] + 56]])
            if (sp.state(line) == 1).all():
                return f"lift #{x.id}, {dist:.0f} away in the same room, already leads to that level: keep one"
    return ""


def _layout_lint(d: MapDoc) -> list[str]:
    """CTF-Voltaic-v2 review: doubled or invisible ways up, doors into walls, needless walls."""
    out = []
    for e in d.elements:
        p = e.params
        if e.kind == "mover":
            q, h = p["location"], p["size"][2] / 2
            floor = p.get("floor", q[2] + h)
            twin = _same_way_up(d, "mover", [q[0], q[1], floor], p.get("jump_to") or q[2] + h + p["travel"], e.id)
            if twin:
                out.append(f"Doubled lift #{e.id} at {[round(v) for v in q]}: {twin}")
            x = [q[0] - p["size"][0] / 2 - 8, q[0] + p["size"][0] / 2 + 8]
            around = {detail.floor_texture(d, a, q[1], floor) for a in x} | {detail.floor_texture(d, a, q[1], floor + 4) for a in x}
            if q[2] + h - floor < 4 and p.get("top_texture") in around:
                out.append(f"Invisible lift #{e.id} at {[round(v) for v in q]}: flush with the floor and in its texture. Rebuild it with add_lift")
        elif e.kind == "kicker":
            twin = _same_way_up(d, "kicker", p["location"], p["target"][2], e.id)
            if twin:
                out.append(f"Doubled kicker #{e.id} at {[round(v) for v in p['location']]}: {twin}")
    for i, at, depth in detail.cramped_mouths(d)[:6]:
        out.append(f"Cramped: opening #{i} at {at} leads into a wall {depth} ahead: leave 320+ in front of it")
    for i, at in detail.closed_routes(d)[:6]:
        out.append(f"Closed route: wall #{i} at {at} blocks a gap players could run through (open above, floor on both sides). "
                   "Remove it unless it breaks a long sightline, then use a pillar")
    cn = stands.connector_rooms(d)
    if len(cn) >= 6:
        out.append(f"Pointless small rooms: {len(cn)} bare boxes only join two others ({', '.join(f'#{i} {w}x{h}' for i, w, h in cn[:8])}). Join the "
                   "neighbours directly, bend one add_tunnel through, or give the room its own plan, level or purpose")
    pr = stands.plain_rooms(d)
    if pr["rooms"] >= 5 and pr["share"] > PLAIN_ROOMS:
        out.append(f"Rectangular rooms: {len(pr['plain'])} of {pr['rooms']} big rooms are plain rectangles (#{', #'.join(map(str, pr['plain'][:8]))}). "
                   "Give most of them another plan: add_room(shape='L' | 'T' | 'octagon' | 'apse' | 'bent' ...), uneven corners or an alcove")
    return out


PLAIN_ROOMS = 0.5
PAD_CLEAR = 144  # cover to the middle of a kicker (pad radius 80 + a player's width on each side)
KICK_SPEED = 450  # slower sideways than this, a player who loses their own speed is an easy target (running 400, dodging 600)


def _kicker_lint(d: MapDoc) -> list[str]:
    """CTF-Voltaic review: slow, high arcs make bouncing players easy targets; one pad's landing deck was missing; a crate stood beside it."""
    out, sp = [], None
    cover = [(e, *_bounds_of(d, e)) for e in d.elements if e.kind == "brush"
             and (str(e.params.get("group") or "").startswith("Prop_") or e.params.get("group") == "Stacks")]
    for e in d.elements:
        if e.kind != "kicker":
            continue
        sp = sp or detail.Space(d)
        f, at = detail.kick_flight(d, e, sp), [round(v) for v in e.params["location"]]
        if not e.params.get("keep_speed") and f["speed"] < KICK_SPEED:
            out.append(f"Slow kicker #{e.id} at {at}: {f['speed']} uu/s sideways, {f['time']} s in the air, slower than running (400). "
                       "Move the pad further from its target, lower apex, or keep_speed=True")
        if e.params.get("keep_speed"):
            out += [f"Pad #{e.id} at {at} fails: {b}" for b in detail.pad_faults(d, e, sp)]
        elif not f["ok"]:
            out.append(f"Kicker #{e.id} at {at} misses its target {e.params['target']}: lands at {f['lands']}"
                       + (f", bumps into something at {f['hit']}" if f["hit"] else ""))
        q = np.array(e.params["location"], float)
        for c, lo, hi in cover:
            if abs(lo[2] - q[2]) < 128 and np.linalg.norm(np.maximum(0, np.maximum(lo - q, q - hi))[:2]) < PAD_CLEAR:
                out.append(f"Cover #{c.id} crowds kicker #{e.id} at {at}: keep {PAD_CLEAR} clear round the pad")
                break
    return out


def _bounds_of(d: MapDoc, e) -> tuple:
    loc, polys = d.brush_polys(e)
    V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
    return V.min(0), V.max(0)


def _props_in_doorways(d: MapDoc) -> list[str]:
    """CTF-Cenote-v2: jars on the corner between two doorways got in the way of players running through."""
    out, lanes, seen = [], None, set()
    for e in d.elements:
        g = str(e.params.get("group") or "")
        if e.kind != "brush" or not (g.startswith("Prop_") or g == "Stacks"):
            continue
        lanes = detail.prop_lanes(d) if lanes is None else lanes
        loc, polys = d.brush_polys(e)
        V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
        door = detail.in_doorway(d, V.min(0), V.max(0), lanes)
        if door is not None and (g, door) not in seen:
            seen.add((g, door))
            out.append(f"Prop in the way: #{e.id} ({g}) at {[round(v) for v in loc]} stands in the running lane of opening #{door}. "
                       "Move it to a corner, beside the door or against a pillar")
    return out[:8]


def _lint(d: MapDoc) -> list[str]:
    """Checks the engine can't report: spawns hovering over hazard pits, missing spawns/zones/lights."""
    out = []
    pits = [e for e in d.elements if e.kind == "zone" and e.params.get("pit_bounds")
            and e.params.get("type") in ("lava", "slime", "kill")]
    starts = [e for e in d.elements if e.kind == "playerstart"]
    sp = None
    for ps in starts:
        x, y = ps.params["location"][:2]
        for pit in pits:
            (x0, y0), (x1, y1) = pit.params["pit_bounds"]
            if x0 - 24 <= x <= x1 + 24 and y0 - 24 <= y <= y1 + 24:
                sp = sp or detail.Space(d)  # a deck over the hazard (oil rig, bridge) is a floor like any other
                feet = ps.params["location"][2] - 40
                q = np.array([[x + a, y + b, feet - h] for a, b in ((0, 0), (40, 0), (-40, 0), (0, 40), (0, -40)) for h in (6, 14, 22)], float)
                if (sp.state(q).reshape(5, 3) != 1).any(axis=1).all():
                    continue
                out.append(f"PlayerStart #{ps.id} is above/at the edge of hazard pit #{pit.id} ({pit.params.get('name')})")
    if d.gametype == "ctf":
        teams = [int(e.params.get("team", 0)) for e in d.elements if e.kind == "flag"]
        if sorted(teams) != [0, 1]:
            out.append(f"CTF map needs exactly one flag per team (have teams {sorted(teams)})")
        for t in (0, 1):
            n = sum(1 for e in starts if int(e.params.get("team", 0)) == t)
            if n < 8:
                out.append(f"Team {t} has {n} PlayerStarts - iCTF wants 8+ per team (more spawns = less spawn-camping of carriers)")
    elif len(starts) < 12:
        out.append(f"Only {len(starts)} PlayerStarts - DM maps usually want 12-16+ spread around the map")
    try:  # CTF-Derelict: visible coplanar solid/carve faces -> missing polygons the probe check can't see
        cf = analysis.coplanar_faces(d)
        vert = [o for o in cf["coplanar_list"] if abs(o["normal"][2]) < 0.5]
        for o in vert[:6]:
            out.append(f"Coplanar faces at {o['at']}: a visible face of #{o['solid_brush']} ({o['solid_csg']}) lies on a "
                       f"face of carve #{o['subtract_brush']} - UE1 may drop the polygon (black strip). Move one by "
                       ">= 16uu or extend the carve past it")
    except Exception:
        pass
    out += walkways.shape_faults(d) + faults.lint(d)
    out += _props_in_doorways(d) + _kicker_lint(d) + _layout_lint(d) + detail.portal_faults(d)
    for i, g, at, share in detail.carved_away(d)[:6]:
        out.append(f"Solid #{i}{f' ({g})' if g else ''} at {at} is carved away ({share:.0%}): a carve later in the list removes it. "
                   "Move it after that carve (reorder_elements) or build it after the room")
    # CTF-Slumgate: an invisible semisolid brush (fake-stairs ramp) over semisolid brushes is dropped from the BSP
    # (built map: no ramp collision -> step-up view jitter, top steps turned into holes). Solid add steps work.
    def _bbox(e):
        try:
            loc, polys = d.brush_polys(e)
            pts = np.array([v for p in polys for v in p.verts], float) + np.array(loc, float)
            return pts.min(0) + 1, pts.max(0) - 1  # shrunk 1uu: brushes that only touch don't count
        except Exception:
            return None
    invis = [e for e in d.elements if e.kind == "brush" and e.params.get("csg") == "semisolid"
             and e.params.get("poly_flags", 0) & PF_INVISIBLE]
    semis = [e for e in d.elements if e.kind == "brush" and e.params.get("csg") == "semisolid"
             and not e.params.get("poly_flags", 0) & PF_INVISIBLE]
    for r in invis:
        rb = _bbox(r)
        if not rb:
            continue
        under = [s.id for s in semis if (sb := _bbox(s)) and all(sb[0][i] < rb[1][i] and rb[0][i] < sb[1][i] for i in range(3))
                 and not _clear_of(d, s, r)]
        if under:
            out.append(f"Fake-stairs ramp #{r.id} (invisible semisolid) overlaps semisolid brush(es) #{', #'.join(map(str, under[:6]))}"
                       f"{' ...' if len(under) > 6 else ''} - UE1 drops the ramp from the BSP, players walk the steps (view "
                       "jitter). Make the steps csg='add' (add_stairs does this now)")
    # CTF-Slumgate: a cube skybox shows its edges and corners overhead; Duku's sky room is 3840 x 3072 x 384
    for e in d.elements:
        if e.kind == "brush" and e.params.get("group") == "SkyBox" and e.params.get("shape") == "box" and e.params.get("csg", "subtract") == "subtract" \
                and e.params.get("sky_design") not in ("space", "mars"):  # stars all round: no edges to see
            sx, sy, sz = e.params["size"]
            if sz > min(sx, sy) / 8:
                out.append(f"Sky room #{e.id} is {sx:.0f} x {sy:.0f} x {sz:.0f}: too tall for its width, so its walls "
                           "and corners show through sky openings. Rebuild it with add_skybox (flat: e.g. 6144 x 6144 x 384)")
    try:  # CTF-Slumgate: wall strip between two sky ceilings (build_map covers these; lint shows what's left)
        for s in analysis.sky_steps(d)[:6]:
            out.append(f"Sky step at {s['a']}-{s['b']} z={s['z']}: the wall of #{s['wall_of']} above the sky ceiling of "
                       f"#{s['above']} shows as a floating zero-thickness wall - build_map covers it with a sky block")
    except Exception:
        pass
    try:  # CTF-Tenement lessons: knife edges between carves, flags sunk into the floor
        ke = mmetrics.knife_edges(d)
        for sp_ in ke["knife_edge_spots"][:6]:
            out.append(f"Knife edge at {sp_['at']}: carves #{sp_['brushes'][0]} and #{sp_['brushes'][1]} leave a "
                       f"{sp_['angle_deg']} deg wall wedge - keep doors on straight wall spans or extend the carve over the corner")
        import texalign as _ta
        sp = _ta.Space(d)
        for f in (e for e in d.elements if e.kind == "flag"):
            loc = np.array(f.params["location"], float)
            col = loc - np.array([[0, 0, dz] for dz in range(0, 202, 2)], float)
            solid = np.flatnonzero((sp.state(col + [0, 0, 0.5]) != 1) & (sp.state(col - [0, 0, 0.5]) != 1))  # joints of stacked carves are open
            gap = int(solid[0] * 2) if len(solid) else None
            if gap is not None and not 48 <= gap <= 96:
                out.append(f"Flag #{f.id} is {gap}uu above the floor - a FlagBase stands on the floor at floor + 64")
    except Exception:
        pass
    if not any(e.kind == "light" for e in d.elements) and not any(e.kind == "zone" and e.params.get("ambient_brightness") for e in d.elements):
        out.append("No lights - the map will be pitch black")
    return out


# ---------------------------------------------------------------- detail (detail.py)
def _put(items: list) -> list:
    d = doc()
    return [d.add(k, **p) for k, p in items]


def _brief(els: list, note: str = "") -> str:
    save()
    if not els:
        return "Nothing added" + (f": {note}" if note else "")
    n: dict[str, int] = {}
    for e in els:
        g = e.params.get("group") or e.kind
        n[g] = n.get(g, 0) + 1
    return (f"Added #{els[0].id}-#{els[-1].id}: " + ", ".join(f"{v} {k}" for k, v in n.items())
            + (f" | {note}" if note else ""))


def _team(team) -> int | None:
    if team in (None, -1, ""):
        return None
    if int(team) not in (0, 1):
        raise ValueError("team must be 0 (red), 1 (blue) or empty")
    return int(team)


@mcp.tool()
def join_ceiling(ids: list[int], kind: str, reach: float = 0, drop: float = 0, spacing: float = 320, walls: list[int] | None = None,
                 texture: str = "", beam_texture: str = "", theme: str = "") -> str:
    """Big structure that ties the walls to the ceiling, the strongest cure for flat walls (Overflow, Acrony, BrokenLimits, Grudge, Cybrosis][).
    On played maps it reaches 72-256 into the room, median 160; trims of 16-48 don't count. ids = carved rooms with a closed ceiling. kind:
      'frames'  piers up the wall, a slanted knee and a beam across the ceiling to the other wall (Overflow): halls, flag rooms, the middle
      'braces'  slanted struts from wall to ceiling, open behind (BrokenLimits, Acrony)
      'attic'   the upper wall slopes in like a roof, second material, with rafters (Grudge): castles, docks, wood; also plated for tech
      'jetty'   the upper wall hangs forward on brackets in a second material (Grudge's timber floors, Cybrosis][' panel band)
    reach / drop = how far into the room and down the wall (0 = by room size; played maps: drop 64-416, median 160). walls = indices of single walls. texture = the big faces,
    beam_texture = rafters and brackets. Vary it: another kind per big room, some rooms none. 'frames' and 'braces' are single pieces and cover little wall;
    'attic' and 'jetty' run along it and are what lifts the look check "walls reach into the room at the top".
    Order: after carves, doors, decks and shape_walls, BEFORE dress_room (which then ends its beams and trims at the pieces; with 'frames' use
    dress_room(ceiling='none')). 176 stay free below every piece; places without that are left out."""
    d = doc()
    els, notes = [], []
    for i in ids:
        r = detail.Room(d, i)
        T = detail.theme_of(d, theme, r.wall_texture)
        got, n = tops.build(d, r, kind, T, reach, drop, spacing, walls, texture, beam_texture)
        els += _put(got)
        notes += n
    return _brief(els, "; ".join(notes))


@mcp.tool()
def dress_room(ids: list[int], theme: str = "", walls: list[str] | None = None, ceiling: str = "beams",
               fixtures: str = "auto", spacing: float = 384, wainscot_height: float = 112, team: int | None = None,
               brightness: int = 150, light_hue: int = 32, light_saturation: int = 180) -> str:
    """Finish carved rooms so they look built, not generated: layered walls, a structured ceiling, lights with a visible
    source. ids = rooms (add_room / add_box / add_prism / add_cylinder carves). Run it after ALL carves, doors, frames,
    stairs and platforms: it samples the geometry, so trims stop at openings and beams stop at columns.
    walls: any of 'pilasters' (under the beam ends), 'plinth' (16 high), 'wainscot' (lower wall in a second material
    with a bevelled belt on top, Anvil), 'belt' (only the band), 'cornice'; walls that aren't vertical: 'batter' (leaning
    base, Iztac / Command; replaces plinth and belt), 'corbel' (courses stepping out under the ceiling) or 'cant' (sloped wall top
    like an attic or vault, Nuance99 / Acrony; both replace the cornice, rooms 320+ high). Trims follow the bays and alcoves of
    shape_walls / add_alcove, so shape the walls first. 'buttresses': piers 56 out of the wall, for walls 384+ long and 256+ high; 'panels':
    raised plates in a second material between them. Big walls (middle!) need one of these, shape_walls or a balcony: flat ones look bland (Aerie).
    Default: pilasters (buttresses in rooms 384+ high and 768+ long; neither after join_ceiling), plinth, belt, cornice.
    ceiling: 'beams' | 'grid' | 'coffers' (recessed cells; needs rock above) | 'truss' (beams with diagonal braces,
    Acrony) | 'none'. Sky and low ceilings are left alone. fixtures: 'auto' (by theme) | 'recessed' | 'lamp' | 'strip' |
    'diamond' (light cut into the wall, Nuance99) | 'torch' (Iztac) | 'none'. team=0/1 tints the lights red / blue;
    mirror_map swaps the colour; it also turns the belt / pilasters into the team's colour (theme dependent) and hangs up to two
    framed team emblems. Use it in the flag room and the rooms next to it, and tint_base for the lights already there. VARY it: different rooms want different ceilings and wall parts; leave some calm."""
    d = doc()
    els, notes = [], []
    parts = ["pilasters", "plinth", "belt", "cornice"] if walls is None else list(walls)
    bad = set(parts) - {"buttresses", "panels", "pilasters", "plinth", "wainscot", "belt", "cornice", "batter", "corbel", "cant"}
    if bad:
        raise ValueError(f"unknown wall parts {sorted(bad)}")
    if ceiling not in (*detail.CEILINGS, "none"):
        raise ValueError(f"ceiling must be one of {(*detail.CEILINGS, 'none')}")
    tm = _team(team)
    accent = d.accent if tm is not None else ""
    if accent in detail.ACCENT_PART and detail.ACCENT_PART[accent] not in parts and not (accent == "plinth" and "batter" in parts):
        parts.append(detail.ACCENT_PART[accent])
    rooms = [detail.Room(d, i) for i in ids]
    for room in rooms:
        if walls is None:
            x0, y0, x1, y1 = room.box()
            tied = any(e.params.get("group") == "DetailTop" and x0 <= e.params["location"][0] <= x1 and y0 <= e.params["location"][1] <= y1
                       and room.z0 < e.params["location"][2] <= room.z1 for e in d.elements if e.kind == "brush")
            parts = ["plinth", "belt", "cornice"] + [p for p in parts if p not in ("pilasters", "buttresses", "plinth", "belt", "cornice")] if tied else [("buttresses" if p in ("pilasters", "buttresses") and room.height >= 384 and max(x1 - x0, y1 - y0) >= 768 else "pilasters" if p == "buttresses" else p) for p in parts]
        T = detail.theme_of(d, theme, room.wall_texture, tm)
        fx = T["fixture"] if fixtures == "auto" else fixtures
        detail.fits(T, fx, *parts)
        cols = None
        if "cant" in parts:  # before the beams, which then end at the slope
            els += _put(detail.wall_trim(d, room, T, ["cant"], _tex_size))
        if ceiling != "none":
            try:
                got, info = detail.ceiling(d, room, T, ceiling, _tex_size, spacing=min(spacing, 384), brightness=brightness,
                                           hue=light_hue, saturation=light_saturation, team=tm)
                els += _put(got)
                k = info["axis"]
                cols = {i: [(c - w.mid[1 - k]) * w.a[1 - k] for c in info["lines"]] for i, w in enumerate(room.walls)
                        if abs(w.n[k]) > 0.999}
            except ValueError as ex:
                notes.append(f"ceiling left alone: {ex}")
        trim = _put(detail.wall_trim(d, room, T, [p for p in parts if p != "cant"], _tex_size, wainscot_height, spacing, cols))
        els += trim
        none = [p for p, g in (("buttresses", "DetailButtress"), ("panels", "DetailPlate")) if walls and p in walls and not any(e.params.get("group") == g for e in trim)]
        if none:  # CTF-Crucible: asked for in three rooms, none stood there and nothing said so
            notes.append(f"room #{room.id}: no wall free enough for {' or '.join(none)} (doors, bays or join_ceiling pieces are in the way)")
        if tm is not None:  # emblems on the widest free walls, not all in a row
            sp, size = detail.Space(d), 128 if room.height >= 400 else 96
            z = room.z0 + (wainscot_height + 48 if {"belt", "wainscot"} & set(parts) else 104) + size / 2
            spots = []
            if z + size / 2 + 48 < room.z1:
                panels = [e.params["location"] for e in d.elements if e.kind == "brush" and e.params.get("group") == "DetailPanel"]
                for w in room.walls_at(z - size / 2 - 8, z + size / 2 + 8):
                    for a, b in w.runs(sp, z - size / 2 - 8, z + size / 2 + 8, 64, size + 64, floor=room.z0):
                        if any(math.dist(w.at((a + b) / 2, 0, z)[:2], q[:2]) < 320 for q in panels):
                            continue  # a picture hangs there already
                        spots.append((min(b - a, 512), w, round((a + b) / 8) * 4))
            used = []
            for _, w, u in sorted(spots, key=lambda q: -q[0]):
                if len(used) < (4 if accent == "banners" else 2) and all(x is not w for x in used):
                    used.append(w)
                    if accent == "banners" and room.height >= 320:
                        zb = min(room.z1 - 56, room.z0 + 352)
                        P = np.array([w.at(u + q, s, zz) for q in (-36, 0, 36) for zz in (zb - 170, zb - 80, zb + 4) for s in (-3, 14)])
                        st = detail.Space(d).state(P).reshape(-1, 2)
                        if (st[:, 0] != 1).all() and (st[:, 1] == 1).all():
                            els += _put(detail.banner(w, u, zb, T, tm))
                            continue
                    els += _put(detail.emblem(w, u, z, size, T, _tex_size, tm))
        if fx != "none":
            sp = detail.Space(d)
            tall = {"torch": 56, "diamond": 144, "strip": 96}.get(fx, 72)
            wide = {"torch": 32, "diamond": 32, "strip": 16}.get(fx, T["wall_light"][1] + 24)
            low = room.z0 + (wainscot_height + 40 if {"belt", "wainscot"} & set(parts) else 96)
            z = max(low + tall / 2, room.z0 + 152)
            lit = [e.params["location"] for e in d.elements if e.kind == "light" and abs(e.params["location"][2] - z) < 120
                   and e.params.get("radius", 99) <= 20]
            if z + tall / 2 + 40 < room.z1:
                for w in room.walls_at(z - tall / 2, z + tall / 2):
                    for a, b in w.runs(sp, z - tall / 2, z + tall / 2, 32, wide + 32, floor=room.z0):
                        if b - a < 160 and w.length > 256:
                            continue
                        n = max(1, round((b - a) / 512))
                        for i in range(n):
                            u = round((a + (b - a) * (i + .5) / n) / 4) * 4
                            at = w.at(u, 32, z)
                            if any(math.dist(at[:2], q[:2]) < 224 for q in lit):
                                continue  # a niche, panel or fixture next to it lights this piece already
                            lit.append(at)
                            els += _put(detail.wall_light(w, u, z, fx, T, _tex_size, brightness, 18, light_hue,
                                                          light_saturation, tm))
    return _brief(els, "; ".join(notes))


def _spare_wall_props(d: MapDoc, got: list, spots: list) -> tuple[list, list]:
    """Drop recesses that would be cut away behind something already hanging on the wall (chains, gauges ...)."""
    hung = []
    for e in d.elements:
        if e.kind == "brush" and str(e.params.get("group") or "").startswith("Wall_"):
            loc, polys = d.brush_polys(e)
            V = np.array([v for q in polys for v in q.verts], float) + np.array(loc, float)
            hung.append((V.min(0) - 8, V.max(0) + 8))
    keep, cut = [], []
    for el in got:
        V = np.array([v for q in el[1]["polys"] for v in q], float) + np.array(el[1]["location"], float)
        lo, hi = V.min(0), V.max(0)
        (cut if any((lo < b).all() and (hi > a).all() for a, b in hung) else keep).append((el, lo, hi))
    lost = lambda p: any((np.array(p) > lo - 16).all() and (np.array(p) < hi + 16).all() for _, lo, hi in cut)
    return [k[0] for k in keep], [s for s in spots if not lost(s[0].at(s[1], 0, s[2]))]


@mcp.tool()
def shape_walls(ids: list[int], pattern: str = "bays", depth: float = 48, bay: float = 256, pier: float = 64,
                top: float | None = None, seed: int = 0, points: list[list[float]] | None = None, texture: str = "auto",
                lights: bool = True, theme: str = "", team: int | None = None) -> str:
    """Give flat room walls depth, so rooms don't look like boxes. Carves recesses into the rock behind the walls of rooms
    (add_room / add_box / add_prism); openings, stairs, cover and thin walls are left alone. Run after doors, stairs and
    platforms, BEFORE dress_room (its trims and lamps follow the bays).
    pattern: 'bays' = buttressed bays with splayed sides, wider in the middle (Anvil, Acrony); 'arches' = shallow blind arches
    from the floor (Iztac); 'niches' = lit wall niches above the floor (Anvil, Closer); 'band' = long horizontal recess above
    head height; 'mixed' = bays of different width, depth and height by seed (Acrony's broken-up walls).
    depth 32-64 (never over 96: hiding places), bay = target width, pier = buttress width, top = recess height above the
    floor (default about 70% of the room). points = [[x,y], ...] near the walls to shape (default all). texture = material
    of the recess walls ('auto' = the theme's recess texture for bays / band, '' = same as the wall). Use different patterns in different rooms, and leave some
    walls flat."""
    if not 16 <= depth <= 96:
        raise ValueError("depth must be 16-96: deeper recesses are hiding places (use add_alcove for real extra space)")
    d = doc()
    tm = _team(team)
    els, flat = [], []
    for i in ids:
        room = detail.Room(d, i)
        only = None
        if points:
            only = sorted({min(range(len(room.walls)), key=lambda k: abs(
                (p[0] - room.walls[k].mid[0]) * room.walls[k].n[0] + (p[1] - room.walls[k].mid[1]) * room.walls[k].n[1])
                + max(0, abs((p[0] - room.walls[k].mid[0]) * room.walls[k].a[0]
                             + (p[1] - room.walls[k].mid[1]) * room.walls[k].a[1]) - room.walls[k].length / 2)) for p in points})
        got, spots = detail.shape_walls(d, room, pattern, depth, bay, pier, top, seed + i, only, texture, tm)
        got, spots = _spare_wall_props(d, got, spots)
        if not got:
            flat.append(i)
        els += _put(got)
        if lights and spots:
            T = detail.theme_of(d, theme, room.wall_texture, tm)
            for w, u, z in spots:
                els += _put(detail.wall_light(w, u, z, "torch" if T["name"] == "ancient" else "lamp", T, _tex_size, 110, 12,
                                              32, 180, tm))
    return _brief(els, f"no free wall with enough rock behind it in {['#%d' % i for i in flat]}" if flat else "")


@mcp.tool()
def add_alcove(room: int, at: list[float], width: float = 384, depth: float = 128, height: float = 256, shape: str = "octagon",
               sill: float = 0, texture: str = "") -> str:
    """Extra space growing out of a room's wall, so the floor plan isn't one rectangle: half-octagon or box bay (Iztac, Nuance99),
    'round' apse, 'wedge'. room = id of the carve, at = [x,y] near the wall. Depth 64-192 with a mouth at least 1.5 x as wide
    (no hiding pocket); height = the room's height or 16+ lower. Good for a flag stand, a window, a light, a kicker or a stair
    foot. sill > 0 raises its floor (<= 16 to walk in, or 128+ as a display niche)."""
    if width < 1.5 * depth and sill < 128:
        raise ValueError("the mouth must be at least 1.5 x the depth, or it becomes a hiding pocket")
    if not (0 <= sill <= 16 or sill >= 128):
        raise ValueError("sill: 0-16 (walk in) or 128+ (out of reach)")
    d = doc()
    return _brief(_put(detail.alcove(d, detail.Room(d, room), at, width, depth, height, shape, sill, texture)))


@mcp.tool()
def tint_base(team: int, reach: float = 0.35, saturation: int = 140, ambient: int | None = None,
              replace: dict | None = None) -> str:
    """Give a base its team colour: tints the lights that are already there red (team 0) or blue (1), strongest at the flag and
    fading out towards the middle, plus the ambient light of the zones there. Every CTF map needs it: players must see at a
    glance whose base they are in. reach = share of the way from this flag to the enemy flag (before mirroring: to the map
    centre x 2) that gets tinted. saturation at the flag: 0 = pure colour, 255 = white; 120-170 = a clear but natural hue.
    Light with its own strong other colour (slime, lava, kicker pads) is kept. ambient = ambient brightness for the base's
    zones (e.g. 8-16). replace = {"old texture": "red or blue texture"} swaps accent textures on brushes in the same area,
    e.g. {"RainFX.Rtrim1b": "RainFX.TStepRed"}; red/blue pairs: detail.TEAM_PAIRS (RainFX Twall / TStep / Caution,
    SGTech1 pillarCROSS, the CTF package's emblem walls). Call it before mirror_map: the copy gets the other colour."""
    d = doc()
    tm = _team(team)
    if tm is None:
        raise ValueError("team must be 0 (red) or 1 (blue)")
    fl = {int(e.params.get("team", 0)): np.array(e.params["location"], float) for e in d.elements if e.kind == "flag"}
    if tm not in fl:
        raise ValueError(f"add the {'blue' if tm else 'red'} flag first")
    own = fl[tm][:2]
    axis = (fl[1 - tm][:2] if 1 - tm in fl else -own) - own
    if np.linalg.norm(axis) < 512:
        raise ValueError("the flags are too close together (or the flag stands on the map centre)")

    def share(at) -> float:
        return float((np.array(at[:2], float) - own) @ axis / (axis @ axis))
    hue, n, kept, zones, tex = detail.TEAM_LIGHT[tm][0], 0, 0, 0, 0
    for e in d.elements:
        at = e.params.get("location")
        if at is None or share(at) > reach:
            continue
        if e.kind == "light" and not e.params.get("team_light"):
            h, s = int(e.params.get("hue", 0)), int(e.params.get("saturation", 255))
            if s < 100 and min(abs(h - hue), 255 - abs(h - hue)) > 30:
                kept += 1
                continue
            fade = max(0.0, share(at) / reach)
            e.params.update(hue=hue, saturation=round(saturation + (215 - saturation) * fade ** 2), team=tm, team_light=True)
            n += 1
        elif e.kind == "zone" and (ambient or e.params.get("ambient_brightness")) and e.params.get("type", "normal") == "normal":
            e.params.update(ambient_hue=hue, ambient_saturation=saturation, team=tm, team_light=True)
            if ambient:
                e.params["ambient_brightness"] = int(ambient)
            zones += 1
        elif e.kind == "brush" and replace:
            low = {k.lower(): v for k, v in replace.items()}
            before = json.dumps(e.params)
            for k in ("texture",):
                e.params[k] = low.get(str(e.params.get(k)).lower(), e.params.get(k))
            if e.params.get("face_textures"):
                e.params["face_textures"] = {k: low.get(str(v).lower(), v) for k, v in e.params["face_textures"].items()}
            for t in e.params.get("polytex") or []:
                t["texture"] = low.get(str(t.get("texture")).lower(), t.get("texture"))
            tex += json.dumps(e.params) != before
    save()
    return (f"Tinted {n} lights and {zones} zones {'blue' if tm else 'red'}; {tex} brushes retextured"
            + (f"; {kept} lights with their own colour kept" if kept else ""))


@mcp.tool()
def add_wall_panel(center: list[float], facing: float, kind: str = "", width: float = 128, height: float = 0, texture: str = "",
                   theme: str = "", hue: int = 160, saturation: int = 120, team: int | None = None) -> str:
    """Framed wall panel that says what kind of place this is. center = [x,y,z] on the wall, facing = where it looks. kind by style:
    tech: 'screen', 'screen_green', 'screen_red', 'controls', 'machine', 'vent'; industrial: 'gauges', 'dials', 'monitor', 'vent',
    'wiring'; ancient: 'mask', 'disc', 'rose_window', 'stained_glass', 'stained_glass_red', 'tracery'. In a base pass
    team=0/1: stained glass then shows the team's glowing sign and mirror_map swaps it (stained_glass_red has no blue version: neutral areas only). Screens and
    stained glass glow (hue / saturation of their light). height 0 = from the texture's proportions. Good in the bays of
    shape_walls and in alcoves; 3-6 per base, not on every wall.
    Place them before dress_room."""
    d = doc()
    T = detail.theme_of(d, theme)
    kinds = detail.WALL_PANELS[T["name"]]
    if kind not in kinds and not texture:
        raise ValueError(f"{T['name']} panels: {list(kinds)}")
    tex, glows = kinds.get(kind, [texture, False])
    if kind == "stained_glass" and team is not None and not texture:
        tex = ("CTF.Glass.Tglass_R", "CTF.Glass.Tglass_B")[_team(team)]
    tex = texture or tex
    su, sv = _tex_size(tex)
    h = height or round(width * sv / su / 8) * 8
    w = _wall_at(center, facing)
    X, Y = width / 2 + 12, h / 2 + 12
    P = np.array([w.at(u, s, center[2] + z) for u in np.linspace(-X + 1, X - 1, 5) for z in np.linspace(-Y + 1, Y - 1, 5) for s in (-3, 9)])
    st = detail.Space(d).state(P).reshape(-1, 2)
    if (st[:, 0] == 1).any() or (st[:, 1] != 1).any():
        raise ValueError(f"the panel needs a flat, free piece of wall {2 * X:.0f} x {2 * Y:.0f} (place panels before dress_room)")
    if any(e.kind == "brush" and e.params.get("group") == "DetailFixture" and abs(e.params["location"][2] - center[2]) < Y + 24
           and math.dist(e.params["location"][:2], center[:2]) < X + 24 for e in d.elements):
        raise ValueError("a torch or lamp hangs there: place panels before dress_room, which then keeps clear of them")
    return _brief(_put(detail.wall_panel(w, 0, center[2], width, h, tex, glows, T, _tex_size, hue, saturation, _team(team))))


@mcp.tool()
def add_team_emblem(center: list[float], facing: float, team: int, size: float = 128, theme: str = "", texture: str = "") -> str:
    """Framed wall panel with the team's symbol, lit in the team colour. center = [x,y,z] on the wall surface, facing = direction
    it looks. Good over the flag, above base entrances and where routes split. mirror_map makes the other team's copy.
    texture: one of the stock CTF package's walls, e.g. 'CTF.SkyCity.Sdav_red' (default by theme)."""
    d = doc()
    tm = _team(team)
    if tm is None:
        raise ValueError("team must be 0 (red) or 1 (blue)")
    T = detail.theme_of(d, theme, "", tm)
    if texture:
        T["emblem"] = texture
    w = _wall_at(center, facing)
    h = size / 2 + 8
    P = np.array([w.at(u, s, center[2] + z) for u in (-h + 1, 0, h - 1) for z in (-h + 1, 0, h - 1) for s in (-3, 9)])
    st = detail.Space(d).state(P).reshape(9, 2)
    if (st[:, 0] == 1).any() or (st[:, 1] != 1).any():
        raise ValueError("the panel needs a flat, free piece of wall (center on its surface, facing into the room)")
    return _brief(_put(detail.emblem(w, 0, center[2], size, T, _tex_size, tm)))


def _wall_at(center, facing: float) -> "detail.Wall":
    return detail.Wall((float(center[0]), float(center[1])), facing, 64.0)


@mcp.tool()
def add_light_fixture(center: list[float], facing: float = 0, style: str = "recessed", theme: str = "",
                      brightness: int = 150, radius: int = 20, hue: int = 32, saturation: int = 180,
                      team: int | None = None) -> str:
    """Light with a visible source. Wall styles: center = [x,y,z] ON the wall surface, facing = direction the wall looks
    into the room (deg): 'recessed' (framed niche, Anvil), 'lamp' (surface box), 'strip' and 'diamond' (light cut into
    the wall, Nuance99), 'torch' (bracket and flame, Iztac; warm hue ~20-32, saturation ~100). 'ceiling' = lamp box under
    a ceiling, z = ceiling height; 'brazier' = hanging fire bowl, same z. Style rule: torch and brazier are for temples and castles,
    recessed / lamp / strip / ceiling for tech and industrial maps; 'diamond' fits both. team=0/1: red / blue tint that mirror_map swaps."""
    d = doc()
    T = detail.theme_of(d, theme)
    tm = _team(team)
    detail.fits(T, "ceiling lamp" if style == "ceiling" else style)
    if style == "brazier":
        st = detail.Space(d).state(np.array([[center[0], center[1], center[2] - v] for v in range(8, 800, 8)]))
        floor = center[2] - 8 * (int(np.argmax(st != 1)) + 1) if (st != 1).any() else None
        got = detail.brazier(center[:2], center[2], T, _tex_size, brightness, hue, min(saturation, 120), tm, floor)
        if not got:
            raise ValueError("the ceiling is too low for a hanging brazier (its bottom must stay 176 above the floor)")
        return _brief(_put(got))
    if style == "ceiling":
        _, w, h = T["ceiling_light"]
        if round(facing / 90) % 2:
            w, h = h, w
        return _brief(_put(detail.ceiling_light(center[:2], center[2], w, h, T, _tex_size, brightness, hue, saturation, tm)))
    w = _wall_at(center, facing)
    sp = detail.Space(d)
    st = sp.state(np.array([w.at(0, -3 if style in ("torch", "lamp") else -12, center[2]), w.at(0, 6, center[2])]))
    if st[0] == 1 or st[1] != 1:
        raise ValueError("center must lie on a wall surface, with `facing` pointing from the wall into the room")
    return _brief(_put(detail.wall_light(w, 0, center[2], style, T, _tex_size, brightness, radius, hue, saturation, tm)))


@mcp.tool()
def add_pipe(points: list[list[float]], radius: float = 16, joint: float = 256, hangers: bool = True, texture: str = "",
             count: int = 1, gap: float = 12, theme: str = "") -> str:
    """Pipe run near a ceiling or along a wall (DM-Closer): octagonal, mitred 90 deg bends, collars every `joint` uu,
    straps up to the ceiling. points = [x,y,z] centre line, every segment parallel to an axis. Start and end it at a wall
    (or bend it into the ceiling) so it goes somewhere. count > 1 = parallel pipes of decreasing size beside it
    (straight runs only). Keep it above head height (z >= floor + 160) on routes."""
    d = doc()
    T = detail.theme_of(d, theme)
    detail.fits(T, "pipe")
    sp = detail.Space(d)
    if count > 1 and (len(points) != 2 or abs(points[0][2] - points[1][2]) > 1e-6):
        raise ValueError("count > 1 needs one straight horizontal run (2 points)")
    items, notes = [], []
    k = 1 if count > 1 and abs(points[1][0] - points[0][0]) > abs(points[1][1] - points[0][1]) else 0
    off, r = 0.0, float(radius)
    for i in range(int(count)):
        pts = [list(p) for p in points]
        for p in pts:
            p[k] += round(off)
        got, nt = detail.pipe(sp, pts, r, T, _tex_size, joint, hangers, texture)
        items += got
        notes += nt
        nr = max(6.0, round(r * 0.75))
        off += r + nr + gap
        r = nr
    return _brief(_put(items), "; ".join(notes))


@mcp.tool()
def add_ribs(start: list[float], end: list[float], floor_z: float, width: float, height: float, spacing: float = 256,
             style: str = "chamfer", thickness: float = 24, depth: float = 24, lights: bool = True, theme: str = "",
             brightness: int = 150, hue: int = 32, saturation: int = 180, team: int | None = None) -> str:
    """Portal frames along a passage (CTF-Anvil's metal beams): start / end [x,y], floor_z, width and height as in
    add_corridor (X or Y passages). Ribs take `thickness` from each side and the top and are `depth` long; they are
    skipped where a side opening or another solid is in the way. lights = ceiling lamps between the ribs."""
    d = doc()
    T = detail.theme_of(d, theme)
    if T["name"] == "ancient":
        thickness, depth = max(thickness, 32), max(depth, 40)  # stone, not sheet metal
    got, n, cw = detail.ribs(detail.Space(d), start, end, floor_z, width, height, spacing, style, thickness, depth, T,
                             _tex_size, lights, brightness, hue, saturation, _team(team))
    return _brief(_put(got), f"{n} ribs, {cw:.0f} clear width" + ("" if cw >= 192 else " (narrow for a main route)"))


@mcp.tool()
def add_relief(center: list[float], facing: float = 0, design: str = "skull", width: float = 192, height: float = 224,
               depth: float = 16, glow: bool = False, texture: str = "", theme: str = "", hue: int = 0, saturation: int = 255,
               team: int | None = None) -> str:
    """Sculpted landmark on a wall or a big pillar, like the carved face on CTF-Iztac's central pillar. center = [x,y,z] on
    the wall surface, facing = direction it looks. design: 'skull' (raised, sunken eyes), 'fangs' (Iztac-like carved
    face), 'chevrons', 'sunburst'. glow=True lights the carved parts from inside (Nuance99); team tints it. One or two per
    base, at eye-catching spots (over the flag, on the mid pillar): a landmark, not wallpaper."""
    d = doc()
    T = detail.theme_of(d, theme)
    detail.fits(T, design)
    return _brief(_put(detail.relief(_wall_at(center, facing), detail.Space(d), 0.0, center[2], width, height, design, depth,
                                     T, _tex_size, glow, texture, 120, hue, saturation, _team(team))))


@mcp.tool()
def add_broken_bricks(center: list[float], facing: float, floor_z: float, width: float = 320, height: float = 192,
                      brick: list[float] | None = None, density: float = 0.5, depth: float = 16, seed: int = 0,
                      rubble: bool = False, texture: str = "", theme: str = "") -> str:
    """Damaged brickwork (CTF-Iztac): bricks missing from a running-bond patch of the wall, densest in its middle, a few
    pushed out. rubble=True adds loose bricks on the floor (16 high): rarely, they have been on every map. center = [x,y,z] on the wall surface. brick =
    [width, height] - match the wall texture's bricks (default [64, 32]). For old stone or brick walls, on one map in three at most; else add_wall_prop."""
    d = doc()
    T = detail.theme_of(d, theme)
    if T["name"] == "tech":
        raise ValueError("broken bricks need a brick or stone wall: use them on ancient or industrial maps")
    w = _wall_at(center, facing)
    wall = texture or _wall_texture_at(d, list(w.at(0, 8, center[2])))
    return _brief(_put(detail.broken_bricks(w, detail.Space(d), 0.0, center[2], width, height, brick or [64, 32], density,
                                            depth, seed, T, wall, floor_z, rubble)))


@mcp.tool()
def add_grate_floor(min_xy: list[float], max_xy: list[float], floor_z: float, depth: float = 48, texture: str = "",
                    glow: bool = True, hue: int = 32, saturation: int = 180, team: int | None = None, theme: str = "",
                    liquid: str = "") -> str:
    """See-through mesh in the floor over a shallow lit shaft (CTF-Anvil, DM-Closer). Solid to walk on, flush with the
    floor, no change to movement. Needs `depth` + 16 of rock below the floor. liquid = 'lava' | 'slime' | 'water': it bubbles and glows
    under the mesh, visible but out of reach (Overflow has dripping water under such a floor); fits temples too. depth is then 80+."""
    d = doc()
    T = detail.theme_of(d, theme)
    if liquid and liquid not in detail.LIQUIDS:
        raise ValueError(f"liquid: {list(detail.LIQUIDS)}")
    if liquid:
        surf, _fall, snd, hue, saturation = detail.LIQUIDS[liquid]
        depth, team = max(80, depth), None
    else:
        detail.fits(T, "grate")
    c, s = _box_minmax([*min_xy, floor_z - depth], [*max_xy, floor_z])
    lo, hi = [c[i] - s[i] / 2 for i in range(3)], [c[i] + s[i] / 2 for i in range(3)]
    G = np.array([(x, y, z) for x in np.linspace(lo[0] - 8, hi[0] + 8, 7) for y in np.linspace(lo[1] - 8, hi[1] + 8, 7)
                  for z in (floor_z - depth - 12, floor_z - 4, floor_z + 8)])
    st = detail.Space(d).state(G).reshape(49, 3)
    if (st[:, :2] == 1).any() or (st[:, 2] != 1).any():
        raise ValueError("The area must be plain open floor with solid rock below it (depth + 16)")
    f = 8
    under = dict(face_textures={"bottom": surf}, face_flags={"bottom": PF_UNLIT | PF_AUTOVPAN}) if liquid else {}
    items = [detail.box(lo, hi, "subtract", T["relief"], "DetailGrate", **under),
             # 4 short on one side: a mesh that closes the shaft can make it a zone of its own, which the engine doesn't draw
             detail.box([lo[0] + f, lo[1] + f, floor_z - 8], [hi[0] - f - 4, hi[1] - f, floor_z], "semisolid", texture or (detail.BARS if liquid else T["grate"]),
                        "DetailGrate", poly_flags=mapgen.PF_MASKED | PF_TWOSIDED)]
    for a, b in (((lo[0], lo[1]), (hi[0], lo[1] + f)), ((lo[0], hi[1] - f), (hi[0], hi[1])),
                 ((lo[0], lo[1] + f), (lo[0] + f, hi[1] - f)), ((hi[0] - f, lo[1] + f), (hi[0], hi[1] - f))):
        items.append(detail.box([*a, floor_z - 8], [*b, floor_z], "semisolid", T["trim"], "DetailGrate", tex_scale=0.25))
    if glow:
        nx, ny = max(1, round(s[0] / 256)), max(1, round(s[1] / 256))
        items += [detail.light((lo[0] + s[0] * (i + .5) / nx, lo[1] + s[1] * (j + .5) / ny, floor_z - depth / 2 - 8), 120, 10,
                               hue, saturation, _team(team)) for i in range(nx) for j in range(ny)]
    if liquid:
        items += [detail.light((c[0], c[1], floor_z + 40), 90, 14, hue, saturation), detail.sound((c[0], c[1], floor_z - depth + 24), snd)]
    return _brief(_put(items))


@mcp.tool()
def add_low_platform(min_xy: list[float], max_xy: list[float], floor_z: float, tiers: int = 1, step: float = 16,
                     tread: float = 48, corner: float = 64, texture: str = "", edge_texture: str = "", theme: str = "") -> str:
    """Low stepped platform (CTF-Anvil): small height variation that never gets in the way - every edge is a step players
    walk over (step <= 16). tiers 1-3, each `tread` further in, chamfered corners. Breaks up big flat floors, marks the flag
    or a room's centre. A flag or spawn on it must be raised by tiers * step."""
    if not 8 <= step <= 16 or not 1 <= tiers <= 3:
        raise ValueError("step must be 8-16 (walked over without a jump) and tiers 1-3")
    d = doc()
    T = detail.theme_of(d, theme)
    x0, y0, x1, y1 = (d.snap(v) for v in (*min_xy, *max_xy))
    if min(x1 - x0, y1 - y0) - 2 * tread * (tiers - 1) < 96:
        raise ValueError("the top tier would be under 96 wide")
    on = [e.id for e in d.elements if e.kind in ("playerstart", "flag") and x0 - 20 < e.params["location"][0] < x1 + 20
          and y0 - 20 < e.params["location"][1] < y1 + 20 and 0 <= e.params["location"][2] - floor_z < 80]
    top = texture or _floor_texture_at(d, [(x0 + x1) / 2, (y0 + y1) / 2, floor_z + 16])
    edge = edge_texture or T["trim"]
    items = []
    for i in range(int(tiers)):
        t = i * tread
        out = [tuple(p) for p in _round_outline(x0 + t, y0 + t, x1 - t, y1 - t, "chamfer" if corner else "square",
                                                max(16, corner - t / 2), 1)]
        z = floor_z + i * step
        items.append(detail.slab(out, z, z + step, "add", edge, "DetailPlatform", face_textures={"top": top},
                                 tex_scale=1.0))
    return _brief(_put(items), f"top at z={floor_z + tiers * step:.0f}"
                  + (f"; WARNING: raise #{on} by up to {tiers * step:.0f} (they stand here)" if on else ""))


@mcp.tool()
def add_flag_stand(room: int, design: str, facing: str, height: float = 112, side: int = 1, team: int = 0, floor_texture: str = "",
                   edge_texture: str = "", theme: str = "") -> str:
    """The flag and the ground it stands on, built like the flag rooms of the liked maps. Prefer it to add_flag_stage (always a stepped
    square, up or down: two of those felt like the same flag stand). Take another design than the last maps did:
      'walk'    (Duku) flag at the back of a raised walk round three sides of a lower pit; ramps up at the front and one side
      'ramp'    (Nuance99) deep platform across the whole back, wide ramp falling away in front, one side climbs on to a higher ledge
      'ledge'   (Iztac, Anfractuous) cut-cornered ledge off centre, diagonal ramp down, a column in front
      'pier'    (after Talya) raised back, a walk leading forward from it beside a screen wall, lower ground in both front corners
      'ruin'    (Rune) flag on the hall floor between broken walls, raised terrace along one side
      'pillars' (Acrony) platform between two heavy leaning pillars, ramps off three sides
      'cradle'  eight-sided dish, sloping up from every side, curved claws leaning in over the flag (alien, caves, crypts)
      'prow'    pointed platform like a ship's bow, narrowing towards the attackers, a ramp along each flank
    room = id of the carve (832+ each way, 384+ high), facing = where the flag looks ('east' | 'north' | 'west' | 'south'), away from the back
    wall; height 64-160 (pier: up to 192) = the raised floor above the room's; side = -1 swaps left and right. Doors belong on the levels the result names.
    Call it right after the room and BEFORE its doors, then keep doors off the ramps. Places the flag of `team` (or moves it there)."""
    d = doc()
    if not 64 <= height <= (192 if design == "pier" else 160):
        raise ValueError("height is 64-160, up to 192 for a pier")
    r = detail.Room(d, room)
    if r.height - height < 224:
        raise ValueError(f"the room is only {r.height:.0f} high: 224 above the stand are needed")
    T = detail.theme_of(d, theme, team=_team(team))
    mid = [(a + b) / 2 for a, b in zip(r.box()[:2], r.box()[2:])]
    floor = floor_texture or _floor_texture_at(d, [*mid, r.z0 + 16])
    items, spot, levels = stands.stand(d, r, design, facing, d.snap(height), T, floor, edge_texture or T["trim"], int(side))
    yaw = {"east": 0, "north": 90, "west": 180, "south": 270}[facing]
    els = _put(items)
    for e in els:
        e.params["design"] = design
    f = next((e for e in d.elements if e.kind == "flag" and int(e.params.get("team", 0)) == int(team)), None) or d.add("flag", team=int(team), location=[0, 0, 0], yaw=yaw)
    f.params.update(location=[d.snap(spot[0]), d.snap(spot[1]), spot[2] + 64], yaw=yaw)
    sp = detail.Space(d)
    if (sp.state(np.array([[spot[0], spot[1], spot[2] + h] for h in (8, 60, 120)], float)) != 1).any() or sp.state(np.array([[spot[0], spot[1], spot[2] - 6.0]]))[0] == 1:
        raise ValueError("the flag spot isn't free floor: the room is too narrow for this shape there")
    return _brief(els, f"flag #{f.id} at {[round(v) for v in f.params['location']]}; door floors: " + "; ".join(f"{k}: z={v:.0f}" for k, v in levels.items()))


@mcp.tool()
def add_mass(kind: str, at: list[float], floor_z: float, top_z: float, yaw: float = 0, length: float = 512, width: float = 256,
             thickness: float = 64, count: int = 0, texture: str = "", trim_texture: str = "", theme: str = "") -> str:
    """Big structural shape that breaks up an open room or hall: use it where a room feels empty, INSTEAD of more props and of plain boxes
    (CTF-Longhaul-v2, CTF-Broodship-v2). One or two kinds per map, others than on the last one; a big hall wants 2-4 pieces.
      'ribcage'  curved ribs from both long walls to under the ceiling: length = along the room, width = wall to wall, count = pairs
      'claws'    ring of curved claws over a spot (flag, lift, hole): length = ring diameter, count 3-8
      'flare'    eight-sided column, wide at both ends: length = diameter
      'blade'    wall with sloping ends, hides a view: length, thickness
      'arch'     wall with a passage through it: length, width = passage (224+), thickness
      'bulkhead' mass hanging down from top_z (the ceiling) to floor_z (its underside, 160+ above the ground): length, thickness = how deep
      'tower'    see-through truss tower: length x width, e.g. under a deck or up to a crane
      'pylon'    block with four leaning sides: length x thickness
    at = [x, y] middle; floor_z / top_z = where it starts and ends (the ceiling for ribs, columns, towers and arches); yaw turns `length` away from +x.
    Build it after rooms, doors and decks. Keep 256+ clear beside it and 320+ in front of doors."""
    d = doc()
    T = detail.theme_of(d, theme)
    if not (64 <= length <= 4096 and 64 <= width <= 4096 and 16 <= thickness <= 768):
        raise ValueError("length and width 64-4096, thickness 16-768")
    if kind == "bulkhead":
        sp = detail.Space(d)
        z = np.arange(floor_z - 8, floor_z - 168, -16)
        if (sp.state(np.array([[at[0], at[1], v] for v in z], float)) != 1).any():
            raise ValueError("a bulkhead needs 160 of head room under it")
    tex = texture or T["pilaster"]
    items = mass.build(kind, at, floor_z, top_z, yaw, length, width, thickness, int(count), tex, trim_texture or T["trim"])
    for it in items:
        it[1]["design"] = kind
    els = _put(items)
    hit = faults.blocked_passages(d, None, {e.id for e in els})
    return _brief(els, "; ".join(f"WARNING: #{h[0]} stands in opening #{h[2]} at {h[4]}, {h[3]} left beside it: move it" for h in hit[:3]))


@mcp.tool()
def add_tunnel(points: list[list[float]], width: float = 320, height: float = 256, profile: str = "cut", texture: str = "",
               floor_texture: str = "", ceiling_texture: str = "", group: str = "") -> str:
    """Passage with a shaped cross-section instead of a box, through [x, y, floor z] points, mitred where it bends (Nuance99's tunnels):
    profile 'cut' (cut upper corners), 'vault' (round arch), 'hex' (walls bulging out at half height: alien hulls, tech) or 'lean' (walls leaning in: mine, crypt). A piece between two points of
    different height becomes a ramp (30 deg at most); the pieces beside a bend are level. End points lie on the walls of the rooms it
    joins, square to them. Use it for some of the side routes, corridors for others."""
    d = doc()
    if width < 192 or height < 160:
        raise ValueError("a tunnel is at least 192 wide and 160 high")
    faces = {k: v for k, v in (("bottom", floor_texture), ("top", ceiling_texture)) if v}
    els = _put(stands.tunnel(points, width, height, profile, texture or d.default_texture, faces, group))
    for e in els:
        e.params["tunnel"] = els[0].id  # the lints must not read the next piece round a bend as a wall
    return _brief(els)


@mcp.tool()
def add_planks(foot: list[float], top: list[float], boards: int = 3, width: float = 32, texture: str = "Mine.Floor.Woodmai2") -> str:
    """Loose boards leaning on a ledge, a quick way up for a player who dodges well (Rankin: three boards 27 wide, 37 deg, 212 up; Duku).
    A bonus only: never the main way, never the only one. foot = [x, y, floor z], top = [x, y, ledge z] on the ledge's edge. 18-42 deg,
    at most 160 wide together; 128+ of free floor in front of the foot and behind the top."""
    d = doc()
    items, info = stands.planks(foot, top, int(boards), width, texture)
    sp, a, b = detail.Space(d), np.array(foot, float), np.array(top, float)
    ax = (b - a)[:2] / np.hypot(*(b - a)[:2])
    line = [a + (b - a) * t + [0, 0, h] for t in np.linspace(0.05, 1, 12) for h in (30, 90)]
    if (sp.state(np.array(line)) != 1).any():
        raise ValueError("something stands in the way over the planks")
    beyond, before = np.array([*(b[:2] + ax * 24), b[2]]), np.array([*(a[:2] - ax * 128), a[2]])
    if sp.state((beyond - [0, 0, 6])[None])[0] == 1 or sp.state(np.array([[*(b[:2] + ax * 128), b[2] + 40]]))[0] != 1:
        raise ValueError("top must be on the edge of a ledge with 128 of free floor behind it")
    if sp.state((a - [0, 0, 6])[None])[0] == 1 or sp.state((before + [0, 0, 40])[None])[0] != 1:
        raise ValueError("the foot needs solid floor and 128 free in front of it")
    return _brief(_put(items), f"{info['slope']:.0f} deg, {info['width']:.0f} wide together")


@mcp.tool()
def add_force_field(min: list[float], max: list[float], texture: str = "XbpFX.inxgrid") -> str:
    """See-through grid that stops shots while players run through it, as in CTF-Klondike's flag-room doors: the answer to a long view on
    the flag that can't be bent. min / max = the opening it fills, 0 thick along x or y (the plane it stands in), from wall to wall and floor to
    lintel. Put it in the middle of the wall's thickness, not in the plane of a wall or a zone portal. One or two per base, only where a
    long view needs it: bend routes first. It blocks both teams' shots both ways."""
    lo, hi = [sorted(q) for q in zip(min, max)], None
    lo, hi = [q[0] for q in lo], [q[1] for q in lo]
    k = 0 if hi[0] - lo[0] < 1 else 1 if hi[1] - lo[1] < 1 else None
    if k is None or not 96 <= hi[1 - k] - lo[1 - k] <= 640 or not 96 <= hi[2] - lo[2] <= 384:
        raise ValueError("a force field is flat (0 thick along x or y), 96-640 wide and 96-384 high")
    d = doc()
    c = [(a + b) / 2 for a, b in zip(lo, hi)]
    for e in d.elements:
        if d.is_portal(e) and abs(e.params["location"][k] - c[k]) < 16 and abs(e.params["location"][1 - k] - c[1 - k]) < 320 and abs(e.params["location"][2] - c[2]) < 320:
            raise ValueError(f"zone portal #{e.id} is in the same plane: keep 16+ between them")
    sp = detail.Space(d)
    q = lambda f, g: np.array([[*(np.array([c[k], lo[1 - k] + (hi[1 - k] - lo[1 - k]) * f])[::1 if k == 0 else -1]), lo[2] + (hi[2] - lo[2]) * g]], float)  # noqa: E731
    if any(sp.state(q(f, g))[0] != 1 for f in (.05, .5, .95) for g in (.05, .5, .95)):
        raise ValueError("the opening isn't free there")
    gaps = [n for n, f, g in (("one side", -8 / (hi[1 - k] - lo[1 - k]), .5), ("the other side", 1 + 8 / (hi[1 - k] - lo[1 - k]), .5)) if sp.state(q(f, g))[0] == 1]
    return _brief(_put(stands.force_field(lo, hi, k, texture)), f"WARNING: open on {' and '.join(gaps)}: shots pass beside it" if gaps else "")


@mcp.tool()
def compare_maps(names: list[str]) -> str:
    """What several projects have in common: skeleton (heights and lanes; pairs that are the same map underneath), flag stand, team accent, floor heights, stair and ramp sizes, room plans, textures, lights
    of each, and what repeats. Run it when making more than one map, and change whatever most of them share."""
    docs = {n: MapDoc.from_json((PROJECTS / f"{_safe_name(n)}.json").read_text(encoding="utf-8")) for n in names}
    return json.dumps(variety.compare(docs), indent=1)


@mcp.tool()
def skeleton_plan(names: list[str] | None = None) -> str:
    """Run this BEFORE drawing a new map. The ways the most-played maps are put together (heights of flag, base and middle, lanes above
    or beside each other), with measured numbers to aim for, sorted so that the ones least like the given projects (default: all) come
    first. Pick one, write down a height for every room, then draw. map_metrics and compare_maps measure the result."""
    names = names or [f.stem for f in PROJECTS.glob("*.json") if not f.stem.endswith(".patch")]
    made = {}
    for n in names:
        f = PROJECTS / f"{_safe_name(n)}.json"
        s = skeleton.measure(MapDoc.from_json(f.read_text(encoding="utf-8"))) if f.exists() else None
        if s:
            made[n] = s
    return json.dumps(skeleton.plans(made), indent=1)


@mcp.tool()
def add_flag_stage(center: list[float], size: list[float], floor_z: float, height: float = 112, back: str = "", tread: float = 32,
                   corner: float = 128, markers: bool = True, skylight: float = 0, team: int | None = None, texture: str = "",
                   step_texture: str = "", theme: str = "") -> str:
    """The feature that makes a flag room memorable. Every flag room needs one: the community found CTF-Cenote's "too perfectly
    straight", and on the eight most-played maps 19-76% of the floor seen from the flag is on another level (map_metrics).
      height > 0: stepped pyramid, flag on top; with back = 'west' | 'east' | 'south' | 'north' a terrace against that wall (Duku, Iztac, Overflow);
      height < 0: sunken court, flag at the bottom or on its rim.
    size = outer [x, y]; steps are 16 high and `tread` deep on every open side, so it can be climbed from everywhere and hides nobody.
    markers = tall team-coloured posts in the cut corners (fire pylons, light masts). skylight = width of an opening to the sky over it
    (needs add_skybox, 112 of rock above the ceiling; Nuance99).
    Use another combination in every map. Call it after the room, its doors and add_flag, before shape_walls / dress_room and
    mirror_map; a flag or spawn on it is moved to its new height. Keep 96+ to every door."""
    d = doc()
    T = detail.theme_of(d, theme, team=team)
    n = round(abs(height) / 16)
    if not 3 <= n <= 12 or not 24 <= tread <= 64:
        raise ValueError("height is 48-192 (or -48 to -192), tread 24-64")
    sides = {"west": (0, 0), "east": (0, 1), "south": (1, 0), "north": (1, 1)}
    if back and (back not in sides or height < 0):
        raise ValueError(f"back must be one of {list(sides)}, and only a raised stage can have one")
    x, y = d.snap(center[0]), d.snap(center[1])
    lo, hi = [x - size[0] / 2, y - size[1] / 2], [x + size[0] / 2, y + size[1] / 2]
    inset = [[tread, tread], [tread, tread]]  # [axis][low / high side]
    sp = detail.Space(d)
    if back:
        k, j = sides[back]
        inset[k][j] = 0
        q = np.array([x, y, floor_z + 40], float)
        q[k] = (hi if j else lo)[k] + (24 if j else -24)
        if sp.state(q[None])[0] == 1:
            raise ValueError(f"there is no wall behind the {back} side: move the stage against it")
        (hi if j else lo)[k] += 16 if j else -16  # into the wall: no face in the wall's plane
    rings = [[lo[0] + i * inset[0][0], lo[1] + i * inset[1][0], hi[0] - i * inset[0][1], hi[1] - i * inset[1][1]] for i in range(n)]
    flat = rings[-1]
    if min(flat[2] - flat[0], flat[3] - flat[1]) < 160:
        raise ValueError(f"only {flat[2] - flat[0]:.0f} x {flat[3] - flat[1]:.0f} is left flat: make it larger, lower, or use a smaller tread (160+ needed)")
    g = [np.array([(a, b, floor_z + h) for a in np.linspace(lo[0] + 24, hi[0] - 24, 9) for b in np.linspace(lo[1] + 24, hi[1] - 24, 9)]) for h in (24, max(height, 0) + 90, -8, min(height, 0) - 24)]
    inner = [(P[:, 0] > lo[0] + 40) & (P[:, 0] < hi[0] - 40) & (P[:, 1] > lo[1] + 40) & (P[:, 1] < hi[1] - 40) for P in g]
    if (sp.state(g[0][inner[0]]) != 1).any() or (sp.state(g[1][inner[1]]) != 1).any():
        raise ValueError("something stands in the way, or there is no headroom: the area must be open floor")
    if (sp.state(g[2]) == 1).any() or (sp.state(g[3]) == 1).any():
        raise ValueError("there must be solid floor under all of it (24 below its lowest level)")
    for i, a, b, f in detail.doorways(d):
        if abs(f - floor_z) < 64:
            gap = np.maximum(0, np.maximum(np.array(lo) - b, a - np.array(hi)))
            if float(np.hypot(*gap)) < 1 and not back:
                raise ValueError(f"it reaches into the running lane of doorway #{i} at {[round(float(v)) for v in (*((a + b) / 2), f)]}: make it smaller or move it")
    floor = texture or _floor_texture_at(d, [x, y, floor_z + 16])
    edge = step_texture or T["trim"]
    accent = T.get("belt" if d.accent in ("", "belt") else "team") if team is not None else None
    items, up = [], height > 0
    for i, (x0, y0, x1, y1) in enumerate(rings):
        c = max(32, corner - i * tread * 0.6)
        out = [tuple(p) for p in _round_outline(x0, y0, x1, y1, "chamfer", c, 1, {
            "west": {"nw": 0, "sw": 0}, "east": {"ne": 0, "se": 0}, "south": {"sw": 0, "se": 0}, "north": {"nw": 0, "ne": 0}}.get(back))]
        last = i == n - 1
        riser = accent if accent and last else edge
        z = floor_z + i * 16 if up else floor_z - (i + 1) * 16
        items.append(detail.slab(out, z, z + 16, "add" if up else "subtract", riser, "FlagStage",
                                 face_textures={("top" if up else "bottom"): floor if last else edge}, tex_scale=1.0))
    if markers:
        off = 30
        for a, i in ((lo[0] + off, 0), (hi[0] - off, 1)):
            for b, j in ((lo[1] + off, 0), (hi[1] - off, 1)):
                if back and (i if sides[back][0] == 0 else j) == sides[back][1]:
                    continue
                if corner >= 128 and (sp.state(np.array([[a + u, b + v, floor_z + h] for u in (-28, 28) for v in (-28, 28) for h in (4, 100, 230)])) == 1).all():
                    items += detail.marker((a, b), floor_z, 176, T, _tex_size, team)
    note = ""
    if skylight:
        cz = next((z for z in np.arange(floor_z + max(height, 0) + 128, floor_z + 1600, 8) if sp.state(np.array([[x, y, z + 1]]))[0] != 1), None)
        r = skylight / 2
        ring = np.array([(x + r * u, y + r * v) for u, v in ((1, 0), (-1, 0), (0, 1), (0, -1), (.7, .7), (-.7, .7), (.7, -.7), (-.7, -.7))])
        if cz is None or not 128 <= skylight <= 512:
            raise ValueError("skylight is 128-512 wide and needs a ceiling above")
        if (sp.state(np.array([(*q, cz + h) for q in ring * 1.0 for h in (12, 64, 112)])) == 1).any() or (sp.state(np.array([(*q, cz - 8) for q in ring])) != 1).any():
            raise ValueError("the skylight needs a flat ceiling and 112 of rock above it")
        items.append(("brush", dict(shape="cylinder", csg="subtract", location=[x, y, float(cz) + 48], radius=round(r / math.cos(math.pi / 8), 3), height=96, sides=8,
                                    texture=T["trim"], face_textures={"sides": T["trim"]}, face_flags={"top": PF_FAKEBACKDROP}, group="FlagSkylight")))
        items.append(detail.light((x, y, float(cz) - 40), 200, 40, 150, 200))
        if not any(e.kind == "zone" and "sky" in str(e.params.get("type", "")).lower() for e in d.elements):
            note = "; add_skybox is needed for the skylight"
    moved = []
    for e in d.elements:
        if e.kind in ("flag", "playerstart"):
            q = e.params["location"]
            if lo[0] < q[0] < hi[0] and lo[1] < q[1] < hi[1] and -8 < q[2] - floor_z < 100:
                t = int(sum(r[0] + 12 < q[0] < r[2] - 12 and r[1] + 12 < q[1] < r[3] - 12 for r in rings))
                e.params["location"] = [q[0], q[1], q[2] + t * (16 if up else -16)]
                moved.append(e.id)
                if t < n:
                    note += f"; WARNING: #{e.id} stands on the steps, move it to the flat part {[round(v) for v in flat]}"
    return _brief(_put(items), f"{'top' if up else 'bottom'} at z={floor_z + (n if up else -n) * 16:.0f}, flat part {[round(v) for v in flat]}" + (f", moved #{moved}" if moved else "") + note)


def _floor_texture_at(d: MapDoc, pt) -> str:
    for e in reversed(d.elements):
        if e.kind == "brush" and e.params.get("csg") == "subtract" and e.params.get("shape") in ("box", "prism"):
            loc, polys = d.brush_polys(e)
            vs = [mapgen.add(loc, v) for poly in polys for v in poly.verts]
            if all(min(v[i] for v in vs) <= pt[i] <= max(v[i] for v in vs) for i in range(3)):
                return (e.params.get("face_textures") or {}).get("bottom") or e.params.get("texture") or d.default_texture
    return d.default_texture


@mcp.tool()
def add_bridge(start: list[float], end: list[float], z: float, width: float = 256, deck: str = "plate", edge: str = "kerb",
               struts: bool = True, theme: str = "") -> str:
    """Bridge / upper walkway with a readable structure (CTF-Acrony): deck, side girders, cross beams, diagonal struts to
    the walls it lands on. start / end = [x,y] on the walls (X or Y runs), z = walking height (32 deep below it: keep
    >= 160 clear underneath). The ends are pushed on until both corners are inside
    the platform or wall they meet. deck: 'plate' | 'grate' (see-through). edge: 'kerb' (12 high, can be dodged off) | 'rail'
    (48 high) | 'none'. Both ends must connect to floor at that height, or give it stairs / a lift / a kicker."""
    if deck not in ("plate", "grate") or edge not in ("kerb", "rail", "none"):
        raise ValueError("deck: plate | grate; edge: kerb | rail | none")
    if width < 128:
        raise ValueError("bridges are >= 128 wide (192+ on main routes)")
    d = doc()
    T = detail.theme_of(d, theme)
    if deck == "grate":
        detail.fits(T, "grate")
    a, b = [d.snap(v) for v in start[:2]], [d.snap(v) for v in end[:2]]
    sp = detail.Space(d)
    a, b, note = _bridge_ends(d, sp, a, b, z, width)
    got = detail.bridge(a, b, z, width, T, _tex_size, deck, edge, struts, sp)
    line = np.array([[a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, 0] for t in np.linspace(.05, .95, 19)])
    if (sp.state(line + [0, 0, z + 60]) != 1).any():
        note.append("WARNING: something solid stands in the walkway")
    if (sp.state(line + [0, 0, z - 32 - 150]) != 1).mean() > .5 and (sp.state(line + [0, 0, z - 48]) == 1).all():
        note.append("WARNING: less than 150 clear underneath")
    return _brief(_put(got), "; ".join(note))


def _bridge_ends(d: MapDoc, sp, a, b, z: float, width: float) -> tuple:
    """Both ends run on until their corners lie inside what they meet; notes name an end that never does."""
    out, notes = [], []
    for p, q in ((a, b), (b, a)):
        v = np.array(p, float) - q
        v /= np.hypot(*v)
        t = walkways.tuck(sp, p, v, width, z)
        if t is None:
            notes.append(f"WARNING: the end at {[round(c) for c in p]} meets no platform or wall across its whole width at z={z:.0f}: a corner hangs past the edge (Foxkeep, Aerie). Move or narrow it")
        out.append([float(c) for c in np.array(p, float) + v * (t or 0)])
    return out[0], out[1], notes


LIFT_SOUNDS = {"tech": {"Opening": "DoorsMod.General.mlift7start", "Opened": "DoorsMod.General.mlift7end",
                        "Closing": "DoorsMod.General.mlift7start", "Closed": "DoorsMod.General.mlift7end",
                        "MoveAmbient": "DoorsMod.General.mlift7loop"},
               "ancient": {"Opening": "DoorsAnc.Wood.wlift60S", "MoveAmbient": "DoorsAnc.Wood.wdloop24"}}


@mcp.tool()
def add_lift(min_xy: list[float], max_xy: list[float], floor_z: float, top_z: float, move_time: float = 0,
             stay_time: float = 1.0, texture: str = "", top_texture: str = "", sounds: bool = True, theme: str = "",
             jump_to: float = 0, design: str = "", reason: str = "") -> str:
    """Lift (Mover) that rises when a player steps on it, top at top_z when up, then it returns.
    design (empty = the one your latest projects used least; every map with the same lift looks generated):
      'plate'   framed deck 32 thick (Acrony, Nuance99)
      'grate'   thin see-through mesh in a metal rim (DM-Deck16][: 288 x 288 x 16; synthetic styles)
      'planks'  wooden boards on two bearers (Overflow; mines, castles, docks)
      'octagon' cut-cornered plate with a rim (Iztac)
      'piston'  thick block that rises out of the floor as a pillar (Anfractuous, Rankin, Talya)
    Vary the size too: the played maps have 96 x 208 strips (Nuance99), 224 x 112 (Iztac), 192 x 80 planks (Overflow), 256 x 256 (Acrony),
    300 x 332 (Anfractuous) and 384 x 320 (Grudge). Long and narrow fits along a ledge, big fits a shaft. texture = rim / sides, top_texture = deck.
    Players must SEE it: it stands 8 above the floor in a recess, with a light over it. Tuck it into a corner, bay or shaft with
    8-24 clearance to the walls on two or three sides and against the ledge it serves, never in the middle of a running lane. ONE lift per ledge: refused if
    another lift in the same room within 900 already leads to that level. Lifts may stand close if they do different jobs
    (Nuance99): give a lift-jump lift jump_to = the height of the ledge players reach by jumping off it on the way up; it
    needs open air up to there and a short stay_time (Nuance99: 0.3). 96-256 per side. Fast by default (about 800uu/s, at least
    0.4 s; Acrony: 446uu in 0.5 s) - slow lifts are death traps in InstaGib. Put it beside the ledge it serves. The walk
    model of map_metrics uses it. Don't make a lift the only way to a flag.
    Generated maps had lifts nearly everywhere (28 of 34; played maps 15 of 28): when most of your last maps have one, the first lift of a map needs
    reason = what it does here that a ramp, planks, a drop or a bouncer (add_kicker) can't."""
    d = doc()
    W = _ways_up()
    if not reason and len(W) >= 3 and sum(w["lifts"] > 0 for w in W) > len(W) / 2 and not any(e.kind == "mover" for e in d.elements):
        raise ValueError(f"{sum(w['lifts'] > 0 for w in W)} of your last {len(W)} maps have lifts (played maps: 15 of 28). Get up here with a ramp (add_walkway), planks, "
                         "or a bouncer (add_kicker), or pass reason='...' saying what only a lift can do here")
    T = detail.theme_of(d, theme)
    c, s = _box_minmax([*min_xy, floor_z - 128], [*max_xy, floor_z])
    c, s = [c[0], c[1], floor_z + LIFT_RAISED - 16], [s[0], s[1], 32]
    travel = top_z - floor_z - LIFT_RAISED
    under = detail.floor_texture(d, c[0], c[1], floor_z)
    design = design or _fresh_lift(T["name"])
    if design not in LIFT_DESIGNS:
        raise ValueError(f"design must be one of {LIFT_DESIGNS}")
    if design == "grate":
        detail.fits(T, "grate")
    if design in ("grate", "planks", "octagon", "piston"):  # platform thickness; its top stays where it is
        thick = {"grate": 16, "planks": 24, "octagon": 24, "piston": max(32, travel + 24)}[design]
        c, s = [c[0], c[1], floor_z + LIFT_RAISED - thick / 2], [s[0], s[1], thick]
    top_texture = top_texture or (T["grate"] if design == "grate" else "" if design != "planks" else next(t for t in LIFT_WOOD if t != under)) or next(
        t for t in LIFT_TOPS.get(T["name"], LIFT_TOPS["tech"]) if t != under)
    if top_texture == under:
        raise ValueError(f"top_texture is the floor's own texture ({under}): players won't see the lift")
    if jump_to and not top_z + 64 <= jump_to <= top_z + 480:
        raise ValueError("jump_to is a ledge 64-480 above top_z")
    twin = _same_way_up(d, "mover", [c[0], c[1], floor_z], jump_to or top_z)
    if twin:
        raise ValueError(twin)
    if not 48 <= travel <= 640:
        raise ValueError("a lift travels 48-640uu")
    if not all(64 <= v <= 384 for v in s[:2]):
        raise ValueError("lift plates are 64-384uu per side")
    xs, ys = [c[0] + k * (s[0] / 2 - 2) for k in (-1, 0, 1)], [c[1] + k * (s[1] / 2 - 2) for k in (-1, 0, 1)]
    zs = np.arange(floor_z + 18.5, (jump_to or top_z) + 100, 16)  # off the grid: a point in a brush's plane reads as closed
    sp = detail.Space(d)
    st = sp.state(np.array([(x, y, z) for x in xs for y in ys for z in zs]))
    if (st != 1).any():
        raise ValueError(f"The lift shaft must be open from the floor to top_z + 100 ({(st != 1).mean():.0%} is blocked)")
    if (sp.state(np.array([(x, y, floor_z - k) for x in xs for y in ys for k in (4, 40)])) == 1).any():
        raise ValueError("The lift must rest on solid floor (40uu of rock for its recess)")
    mt = move_time or max(0.4, round(travel / 800, 2))
    kind = "ancient" if T["name"] == "ancient" else "tech"
    items = [detail.box([c[0] - s[0] / 2, c[1] - s[1] / 2, floor_z - 32], [c[0] + s[0] / 2, c[1] + s[1] / 2, floor_z],
                        "subtract", T["trim"], "DetailLift", tex_scale=0.25),
             ("mover", dict(location=c, size=s, design=design, travel=travel, move_time=mt, stay_time=stay_time, texture=texture or T["trim"],
                            top_texture=top_texture, frame=16, floor=floor_z, jump_to=jump_to, sounds=LIFT_SOUNDS[kind] if sounds else {}, group="Lift"))]
    items.append(("light", dict(location=[c[0], c[1], floor_z + 88], brightness=170, radius=8, hue=30, saturation=130)))
    return _brief(_put(items), f"{design} lift, rises {travel:.0f}uu in {mt:.2f}s")


@mcp.tool()
def render_view(eye: list[float] | None = None, yaw: float = 0, pitch: float = 0, fov: float = 90, path: str = "",
                width: int = 960, height: int = 600) -> Image:
    """LOOK at a built map: textured, lit perspective picture from the built .unr (default: the open project's last build;
    path = any map name or file, e.g. a reference map). eye = [x,y,z] at eye height (floor + 64), yaw 0 = +X, 90 = +Y,
    pitch > 0 looks up. Without eye: a contact sheet of 9 places where players are. Approximation: no shadows, no meshes,
    movers or flags; fire is a flat orange; sky is flat blue. Use it after build_map to judge the look - bare walls, empty
    ceilings, wrong textures - and compare with a map the user likes."""
    f = _built_map(path)
    if eye is not None:
        img = render3d.view(f, eye, yaw, pitch, fov, min(width, 1600), min(height, 1200), ucc.GAME_DIR)
        return Image(data=render3d.png(img), format="png")
    return Image(data=render3d.png(render3d.contact_sheet(f, ucc.GAME_DIR)), format="png")


@mcp.tool()
def look_report(path: str = "") -> str:
    """How rich does a built map look, in numbers, next to the 18 community pool maps (GUIDE section 9): relief (how broken up
    the view is), textures per view, flat ceilings, blank surfaces. Default: the open project's last build."""
    return json.dumps(_look(_built_map(path)), indent=1)


def _built_map(path: str) -> Path:
    if not path:
        f = ucc.GAME_DIR / "Maps" / f"{STATE['name']}.unr"
        if STATE["name"] is None or not f.exists():
            raise ValueError("No build of the open project yet - run build_map first, or pass path")
        return f
    r = _resolve_map(path)
    if isinstance(r, str):
        raise ValueError(r)
    return r


def _look(f: Path) -> dict:
    m = render3d.look(f, game_dir=ucc.GAME_DIR)
    m["walls"] = render3d.wall_shapes(f)
    m["team_colours"] = render3d.team_colours(f, ucc.GAME_DIR)
    sc = render3d.load(f)
    m["tops"] = tops.tops(render3d._solid_test(sc.model), render3d._spots(sc, 40, 0))
    return {"measured": m, "checks": rules.look_checks(m)}


def _built_registry(add: str | None = None) -> set[str]:
    f = HERE / "work" / "built_maps.json"
    f.parent.mkdir(exist_ok=True)
    s = set(json.loads(f.read_text())) if f.exists() else set()
    if add:
        s.add(add)
        f.write_text(json.dumps(sorted(s)))
    return s


BATCHABLE = {
    f.__name__: f
    for f in (add_box, add_corridor, add_cylinder, add_prism, add_ramp, add_stairs, add_walkway, add_zone_portal, add_hazard_pit,
              add_zone, add_light, add_player_start, add_flag, add_flag_stage, add_flag_stand, add_tunnel, add_planks, add_force_field, add_wall_prop, add_prop, remove_elements, move_elements, update_element,
              add_room, add_arc_corridor, add_window, add_puddle, add_lake, add_liquid_fall, add_liquid_wall, add_fountain, add_kicker, add_teleporter, add_door_frame,
              add_stack, dress_room, add_light_fixture, add_pipe, add_ribs, add_relief, add_broken_bricks,
              add_grate_floor, add_low_platform, add_bridge, add_lift, join_ceiling, tint_base, add_team_emblem, shape_walls, add_alcove, add_wall_panel)
}

if __name__ == "__main__":
    mcp.run()
