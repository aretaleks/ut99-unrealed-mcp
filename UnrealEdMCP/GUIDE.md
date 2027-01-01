# UnrealEd MCP: Complete Guide

An MCP server that lets Claude design, check and build **Unreal Tournament (UT99 v469)** maps, focused on
**InstaGib CTF (iCTF)** for competitive 5v5 pugs and cups.

Claude describes the map as CSG brushes, zones, lights, spawns and flags. The server then:
- keeps the map as an editable project;
- draws previews;
- checks zoning and BSP correctness;
- builds a finished `.unr` headlessly with UCC, fixing zone bleeding and BSP errors automatically;
- scores the gameplay against the community's rules and measurements from the community-liked map pool;
- checks texture alignment (seams, steps at corners, stretched or mirrored textures) on generated and existing maps.

The server encodes the rules from the community feedback, so generated maps should need only light fine-tuning in UnrealEd.

---

## Contents

1. [Setup](#1-setup)
2. [How it fits together](#2-how-it-fits-together)
3. [Workflow: making an iCTF map](#3-workflow-making-an-ictf-map)
4. [Tool reference](#4-tool-reference)
5. [Design rules (summary)](#5-design-rules-summary)
6. [Gameplay checks (`map_metrics`)](#6-gameplay-checks-map_metrics)
7. [Texture alignment (`check_textures`)](#7-texture-alignment-check_textures)
8. [Build pipeline and auto-fix](#8-build-pipeline-and-auto-fix)
9. [Research data and how it was produced](#9-research-data-and-how-it-was-produced)
10. [Working with existing maps](#10-working-with-existing-maps) (and [Commands](#commands))
11. [UT / UnrealEd technical notes](#11-ut--unrealed-technical-notes)
12. [Troubleshooting](#12-troubleshooting)
13. [Extending the system](#13-extending-the-system)
14. [Known limitations](#14-known-limitations)
15. [History: what each review changed](#15-history-what-each-review-changed)

---

## 1. Setup

**Requirements**
- UT99 v469 (469e tested) with `System\UCC.exe`. The repository goes in the **root of a UT install used for mapping**: the folder that contains `System\`, `Maps\` and `Textures\`. Use a separate mapping install, so building maps never touches the install you play on.
- Python 3.12 on Windows.
- Python packages: `mcp` **1.x**, `pillow`, `numpy`.

```
python -m pip install "mcp>=1.2,<2" pillow numpy
```

> `mcp` 2.x fails to import in this environment (missing `cryptography`), so stay on 1.x.

**Registration**
- The server is registered at project scope in `.mcp.json` in the UT root, under the name `unrealed`. Copy `.mcp.json.example` to `.mcp.json` and set the full paths to your `python.exe` and to `UnrealEdMCP\server.py`.
- Start Claude Code in that folder and approve the server when asked.
- The design guide is a project skill: `.claude\skills\ictf-map-design\SKILL.md`. Claude loads it when designing or reviewing CTF maps.
- **After changing server code or the skill, restart Claude Code** so both reload.

**Optional: your play install.** This is the UT folder you play cups with, not the mapping install. Its `Cache` holds the exact competitive map versions; `Cache\cache.ini` maps the GUID `.uxx` files to map names. The research copied maps from it **read-only**. Never write to that folder.

---

## 2. How it fits together

```
Claude ──MCP──> server.py ──> mapgen.py     (map model -> T3D text)
                     │──────> preview.py    (wireframe PNG previews)
                     │──────> analysis.py   (voxel zoning check, CSG point tests, engine probes)
                     │──────> autofix.py    (verification builds + automatic fixes)
                     │──────> metrics.py    (gameplay measurements, walk model)
                     │──────> rules.py      (PASS/WARN/FAIL checks against community targets)
                     │──────> t3dimport.py  (import existing maps from T3D, incl. texture mapping)
                     │──────> texalign.py   (texture alignment check)
                     │──────> patch.py      (patch mode: edit existing maps, verify against the original)
                     │──────> review.py     (read-only audit of existing maps)
                     │──────> layout.py     (layout spec + floor images for remakes and comparisons)
                     │──────> assets.py     (reusable props of existing maps: prefabs, decorations, surfaces)
                     │──────> flair.py      (detail geometry: entrance frames, stacked props)
                     │──────> detail.py     (room dressing: trims, ceilings, fixtures, pipes, ribs, reliefs, bridges; team colours)
                     │──────> render3d.py   (textured pictures of a built .unr, look measurements)
                     │──────> texpkg.py     (reads texture sizes from .utx/.unr packages)
                     │──────> unrbsp.py     (reads the world BSP of a built .unr: point tests, floor traces)
                     │──────> bspcheck.py   (the BSP gate: what the game skips or can't collide with; repairs it)
                     └──────> ucc.py        (headless UCC: build, export, list textures)
```

| Path | Contents |
|---|---|
| `projects\<name>.json` | **The source of truth** for each map: every element with its parameters. It saves after every edit. |
| `projects\<name>.patch.json` | A patch project: the original map's path, the edits to its actors and the new elements. |
| `output\<name>.t3d` | The T3D written for builds and exports. |
| `..\Maps\<name>.unr` | The built map. |
| `research\` | Community and pool data used by the checks (see §9). |
| `work\` | Temporary files: build logs (`last_build.log`), `build_crashes.log`, a registry of built maps, the texture-size cache (`texture_sizes.json`). |
| `README.md` | A short technical summary. This guide is the full version. |

**The map model.** A map is a list of **elements**, each with an id:
- **brush:** shape `box`, `prism`, `cylinder`, `wedge`, `sheet`, `quad` or `mesh`, combined with a CSG mode;
- **light**, **playerstart**, **flag**, **zone**, **mover** (lifts).

Elements are referenced by id (`#12`) in every tool, preview and report.

**CSG modes:** the world starts **solid**.
- `subtract` carves playable space.
- `add` puts solid back.
- `semisolid` is solid detail that doesn't cut the BSP or delete other brushes' faces.
- `nonsolid` is visual only.

Order matters: later brushes apply on top of earlier ones. Zone portals are always emitted last.

---

## 3. Workflow: making an iCTF map

Ask Claude for a map. It follows the `ictf-map-design` skill, which roughly does:

1. **Pick textures:** `list_texture_packages`, then `list_textures("Package")`.
2. **Create the project:** `new_map("CTF-Name", gametype="ctf", default_texture=...)`.
3. **Build the red half only.** Carve it as a **network of distinct spaces** (never one big hall):
   - a flag room with 3–4+ wide entrances;
   - 2–3 base rooms or routes, a flank on each side, and an upper level with gentle access;
   - connections into a shared midfield.

   Useful tools for this half:
   - `add_room(corner="chamfer"|"round")`, `add_prism`, `add_arc_corridor` for shapes;
   - `add_corridor(portal=True)` for connections;
   - `add_stairs` (fake stairs, the default) or `add_ramp(route="main")` for height changes;
   - `add_flag(team=0)` and 9–10 red spawns: forward, outside the flag room, out of the flag's line of sight;
   - lights: 12–15 per M uu² of floor, evenly spread;
   - zones named for stats ("Red Flag Room", "Red Base") and sealed with portals.
4. **Build the midfield on the mirror plane:** 3+ lanes at different heights (main floor, overpass, lower tunnel), no straight flag-to-flag axis.
5. **Mirror it:** `mirror_map("mirror_x", center=[0,0,0])` (or `rotate180`). This swaps flag and spawn teams and the Red/Blue words in zone and group names.
6. **Optional flair:**
   - `add_skybox(...)` plus `sky=["ceiling"]` on outdoor rooms;
   - `add_window` onto lava or sky vistas;
   - `add_puddle`;
   - entrance frames on the main doorways (`add_door_frame`, in the map's style);
   - crates and bricks as hand-placed piles (`add_stack`);
   - hazard pits under bridges and walkways as punishers.
7. **Look and check:**
   - `preview` (top, front, side);
   - `analyze_map`: every sealed region must have exactly one zone actor, and no portal may leak.
8. **Build:** `build_map` runs a verification build, auto-fixes, then the final build into `Maps\CTF-Name.unr`. Claude should report any fixes it applied.
9. **Score:** `map_metrics(detail=True)`. Fix every FAIL and as many WARNs as reasonable, then rebuild and re-score.
10. **Fine-tune by hand** in UnrealEd: open the `.unr`, or `export_t3d` and use File → Import. Then give feedback; each round of feedback can become a new rule (§13).

**Example prompt:** *"Design an iCTF map in the style of Klondike using the ictf-map-design skill: industrial
theme, three midfield lanes, a slime punisher under the centre bridge, skybox with moving clouds."*

---

## 4. Tool reference

Coordinates are Unreal units (uu) and Z is up. `min`/`max` are world corners `[x,y,z]`. Most coordinates snap to the
map grid (16 by default).

### Project

| Tool | What it does |
|---|---|
| `new_map(name, title, author, default_texture, grid=16, gametype="ctf")` | New project. `gametype` is `ctf` (needs both flags) or `dm`. |
| `open_map(name)` / `list_maps()` / `get_map()` | Open a project, list projects, describe every element with its id. |
| `set_map_info(title, author, default_texture, grid)` | Change project settings; `grid=0` turns snapping off. |
| `batch(operations)` | Many operations in one call: `[{"op": "add_box", ...}, ...]`. Stops at the first error. |
| `remove_elements(ids)` / `move_elements(ids, offset)` / `update_element(id, changes)` | Edit existing elements. |
| `reorder_elements(ids, position)` | Change CSG order: `first`, `last`, `before:<id>`, `after:<id>`. |
| `extract_assets(path)` / `add_asset(source, asset, location, yaw, texture, size)` | A map's reusable props: decorations, prefabs (clusters of detail brushes with textures and alignment: signs, pipes, fire escapes, barrels…) and special surfaces; copy them into a project (moved, rotated; `mirror_map` copies them too). |
| `extract_layout(path)` / `layout_image(path, layer)` | Layout spec and floor height images of a map or the open project (Commands section). |
| `review_map(path, rebuild_check=False)` | Read-only audit of an existing map (§10): findings with locations and fixes. |
| `align_textures(kinds, near, radius)` | Patch mode: realign texture seams and corner steps of the original's brushes (§10). |
| `open_existing_map(path, new_name, verify=True)` | Edit an existing map (patch mode, §10): `list_actors`, `remove_actors`, `restore_actors`, `move_actors`, `set_actor_properties`, plus every tool below for new elements. |

### Geometry

| Tool | What it does |
|---|---|
| `add_box(min, max, csg, texture, floor/wall/ceiling_texture, sky)` | Axis-aligned box. `sky=["ceiling"]` makes those faces show the skybox. |
| `add_room(min, max, corner="chamfer", corner_size=128, segments=4, ...)` | Room or block with `square`, `chamfer` (45° cut) or `round` corners, as one convex brush. |
| `add_prism(points, z_min, z_max, csg)` | Extrudes a **convex** 2D outline. Use it for angled rooms and walls. Points snap to the map grid; an outline that has no width left is refused. |
| `add_cylinder(center, z_min, z_max, radius, sides=8, csg="add")` | Pillar or round room. 8–16 sides gives Duku-style octagons. |
| `add_arc_corridor(center, inner_radius, outer_radius, start_angle, end_angle, floor_z, height, segment_deg=15)` | Curved corridor or rounded corner, with about 15° segments as on Command. |
| `add_corridor(start, end, floor_z, width=256, height=256, portal=False)` | Straight corridor in any direction. Diagonals use grid-snapped corners. `portal=True` adds a zone portal at the middle. |
| `add_ramp(min, max, rises_toward, route="main")` | Wedge ramp. `main`: 30° or less and a rise of 192uu or less (rejected otherwise). `bonus`: up to 45°, narrow (256 or less) dodge or shortcut ramps. |
| `add_stairs(start, floor_z, direction, steps, step_height=16, step_depth=32, width, mode="add", fake_ramp=True)` | Stairs. `fake_ramp` adds Duku-style **fake stairs**: an invisible semisolid ramp over the steps (`PolyFlags=33`); the steps under it are then **solid adds**, as on Duku (a semisolid ramp over semisolid steps is dropped from the BSP). Without a ramp the steps are semisolid. Stairs steeper than 30°, or a flight climbing more than 192uu, are rejected, and so is a `step_depth` that isn't a multiple of 8 (it puts the ramp off the grid: holes in the BSP). `style="ramp"`: a ramp whose foot runs into the floor; `under="auto"` makes it a plank as thick as the deck, and solid only where the raised floor is solid all the way down. |
| `add_zone_portal(center, width, height, normal="x", yaw=0)` | Zone portal sheet. It must cover the opening completely. Keep it off the plane of steps and walls; `build_map` moves it if it isn't. |
| `add_window(min, max)` | A see-through opening that players can't pass: carves the hole and fills it with an invisible semisolid blocker, as Anfractuous does. |
| `add_door_frame(center, floor_z, width=256, height=288, facing=0, wall_thickness=64, style="chamfer", corner, thickness=32, face_width, depth=16, protrude="both", carve=True, portal=False, segments=8, texture, lining_texture)` | Entrance frame as on Duku, Iztac and BrokenLimits. `style` is `chamfer`, `round` (an arch, or rounded corners with `corner`) or `square`. It carves the doorway in the frame's shape (`carve=False` frames an existing rectangular hole), lines the passage (`thickness`) and stands out `depth` from each wall face (`protrude`). The pieces are semisolid, mitred from inner to outer corners (every outer face is one brush), and their wall textures share the frame's floor as anchor, so there are no seams. Without `texture` the frame gets one that differs from the wall it sits in (`FRAME_TEXTURES`: `Ancient.Base.STONTSTC` on ancient maps, `Metalmys.MysMetl2` otherwise). It reports the clear opening and rejects anything under 128 × 128. Geometry: `flair.py`. |
| `add_stack(center, floor_z, count=0, size=[64,64,64], sizes, max_offset=0.15, max_rotation=15, yaw, seed, texture, top_texture, csg="semisolid")` | Pile of 1–5 crates, boxes or bricks (Klondike, Rune, CTF-November). Each box rests fully on the one below, shifted by up to `max_offset` × its footprint and turned by up to ± `max_rotation`° (rotated semisolid boxes). The same seed gives the same pile. Without `count`: one box per entry of `sizes`. Refused in doorway lanes, on spawns and flags, and within 144 of a kicker. |
| `add_prop(kind, center, floor_z, yaw, seed, count, texture, accent)` | Cover that says where you are. Ancient: `rubble` (4–8 blocks spreading out of a corner), `ruined_wall`, `broken_column`, `sarcophagus`, `altar`, `obelisk`, `urns` (solid), `vases` (the game's breakable jar). Refused in the running lane of a doorway (192uu in front of it) and within 64uu of spawns and flags; `rubble` drops those blocks instead. Tech / industrial: `drums`, `tank`, `generator`, `console`, `barrier`. Refuses the other style, spots inside walls and spots without a floor. Place it before `dress_room`. |
| `add_window(…, glass=True, frame=16)` | Same tool, Anvil style: a visible translucent pane, and a metal frame standing 8 proud of both wall faces. |

### Detail and team colour (`detail.py`)

Run these **last**, after all carves, frames, stairs and platforms: they sample the geometry, stop at openings and stay off raised floors. Texture roles come from a theme (`tech`, `industrial`, `ancient`): `new_map(theme=…)`, `set_map_info(theme, theme_textures)`, or guessed from the wall texture.

| Tool | What it does |
|---|---|
| `shape_walls(ids, pattern, depth=48, bay=256, pier=64, top, seed, points, texture="auto", lights)` | Gives flat walls depth by carving into the rock behind them: `bays` (buttresses), `arches`, `niches`, `band` or `mixed`. Skips openings, stairs, cover and thin walls. **Before** `dress_room`, whose trims follow the recesses. |
| `join_ceiling(ids, kind, reach=0, drop=0, spacing=320, walls, texture, beam_texture)` | Structure between wall and ceiling after the played maps: `frames`, `braces`, `attic`, `jetty`. After `shape_walls`, **before** `dress_room`; with `frames` use `ceiling='none'`. Keeps 176 free below, and leaves out piers and brackets in front of an opening. |
| `add_alcove(room, at, width=384, depth=128, height=256, shape, sill)` | Extra space growing out of a wall (`octagon`, `box`, `round`, `wedge`), so a floor plan isn't one rectangle. |
| `add_wall_panel(center, facing, kind, width)` | Framed panel by style: screens, controls, gauges, vents; masks, discs, stained glass. Before `dress_room`. |
| `dress_room(ids, theme, walls, ceiling="beams", fixtures="auto", spacing=384, wainscot_height=112, team, …)` | Finishes carved rooms with vertical walls. `walls`: `pilasters` (under the beam ends), `plinth`, `wainscot` (lower wall in a second material), `belt`, `cornice`, `batter` (leaning base), `corbel` (stepped top), `cant` (sloped top). `ceiling`: `beams`, `grid`, `coffers`, `truss` or `none`. `fixtures`: `recessed`, `lamp`, `strip`, `diamond`, `torch` or `none`; ancient maps hang braziers instead of ceiling lamps. `team=0/1`: team-coloured belt or pilasters, up to two framed emblems, tinted light. |
| `tint_base(team, reach=0.35, saturation=140, ambient, replace)` | Tints the base's existing lights and zone ambience red or blue, strongest at the flag and fading towards mid. Lights with their own strong colour (slime, kickers) are kept. `replace` swaps accent textures there. |
| `add_team_emblem(center, facing, team, size=128)` | Framed, lit panel with the team's symbol (stock `CTF.utx`). |
| `add_light_fixture(center, facing, style, …, team)` | One light with a visible source: the wall styles above, or `ceiling`. |
| `add_pipe(points, radius=16, joint=256, hangers=True, count=1)` | Octagonal pipe with mitred bends, collars and ceiling straps (Closer). `count` = parallel pipes. |
| `add_ribs(start, end, floor_z, width, height, spacing=256, style, thickness, …)` | Portal frames along a passage, with lamps between them (Anvil). |
| `add_relief(center, facing, design, width, height, glow, team)` | Wall landmark: `skull`, `fangs` (after Iztac's pillar), `chevrons`, `sunburst`. Outlines are on a 4uu grid. |
| `add_broken_bricks(center, facing, floor_z, width, height, brick=[64,32], density, seed)` | Missing, pushed-out and loose bricks (Iztac). |
| `add_grate_floor(min_xy, max_xy, floor_z, liquid="")` | See-through mesh over a lit shaft, flush with the floor (Anvil, Closer). `liquid` = lava, slime or water glowing and bubbling under it (Overflow). |
| `add_liquid_wall(center, facing, floor_z, width, height, kind)` | Lava, slime or water running down inside the wall behind bars, with light and sound. Out of reach. |
| `add_lake(min_xy, max_xy, surface_z, bed_z, type="lava")` | Lake over the floor of a cave that is carved down to `bed_z` (Command's slime): the shore keeps the cave's shape, decks may stand over it. Zone, surface portal, lights and sound in one go. Warns when a floor beside it is less than 128 above the fluid (a way out by swimming). |
| `add_liquid_fall(center, facing, surface_z, bed_z, top_z, width=256, kind="lava")` | Big open fall (96-768 wide) out of a hole in the rock into a lake or pit: rounded lip, swell at the foot, rock over the corners, boulders, light and sound. For walls players see but can't walk up to. Two or three of different width and height side by side look better than one wide sheet. |
| `add_fountain(center, facing, floor_z, height=208, width=32, kind)` | Rune's waterfall: wall spout, thin stream, low basin. No water zone, no splash. |
| `add_low_platform(min_xy, max_xy, floor_z, tiers=1, step=16)` | Chamfered low platform that players walk over without a jump (Anvil). |
| `add_walkway(points, width=256, thickness=16, texture, edge_texture)` | Ramps, decks and landings as one slab of one thickness, open underneath (Deck16). Mitred bends; a foot runs into the floor; level ends are pushed on until both corners are inside the platform, or refused (`walkways.py`). |
| `add_bridge(start, end, z, width=256, deck="plate"\|"grate", edge="kerb"\|"rail"\|"none", struts)` | Walkway with girders, cross beams and struts (Acrony). |
| `add_lift(min_xy, max_xy, floor_z, top_z, move_time, …, jump_to=0)` | Lift (`Mover`) that rises when stepped on, with sounds, built like Acrony's, Iztac's and Nuance99's: a 32 thick platform with a metal or stone frame round a wooden deck, 8 above the floor, lit. Never in the floor's own texture. Refused if another lift in the same room within 900 leads to the same level. `jump_to` = the ledge players reach by jumping off a lift-jump lift; it counts as that lift's destination, so it may stand near a normal one. Counted by the walk model (without the jump). |
| `add_lift(design=…)` | `plate` (framed deck), `grate` (see-through mesh, Deck16), `planks` (boards, Overflow), `octagon` (Iztac), `piston` (rises as a pillar, Anfractuous). Empty = the one the latest projects used least. |
| `add_lift(reason=…)` | When more than half of the last eight projects have lifts, the first lift of a map is refused without `reason` (what a ramp, planks, a drop or a bouncer can't do here). `new_map` reports the counts, `compare_maps` too. |
| `add_flag_stage(center, size, floor_z, height=112, back, tread=32, corner=128, markers=True, skylight=0, team, …)` | The feature of a flag room: a stepped pyramid (`height` > 0), a terrace against a wall (`back`), or a sunken court (`height` < 0). Climbable on every open side. `markers` = fire pylons or light masts in the cut corners; `skylight` = opening to the sky. Moves a flag standing there to its new height. |
| `add_flag_stand(room, design, facing, height=112, side=1, team, …)` | Flag stands after the liked maps: `walk` (Duku), `ramp` (Nuance), `ledge` (Iztac), `pier` (Talya, raised right to the back wall), `ruin` (Rune), `pillars` (Acrony). Call it before the doors; returns the floor height for each door (`stands.py`). |
| `add_mass(kind, at, floor_z, top_z, yaw, length, width, thickness, count, …)` | Big structural shapes that break up an open room: `ribcage`, `claws`, `flare`, `blade`, `arch`, `bulkhead`, `tower`, `pylon` (`mass.py`). |
| `add_tunnel(points, width, height, profile, …)` | Passage with cut, vaulted or leaning walls, mitred at bends, ramped between heights. Refuses pieces too short for their bends. The pieces share a `tunnel` id, so the lints don't take the next piece round a bend for a wall, and one `wall_base`, so the wall texture runs on where a slope meets a level piece. |
| `add_planks(foot, top, boards=3, width=32)` | Narrow boards to dodge up. Shortcut only. |
| `add_force_field(min, max, texture)` | See-through sheet that stops players and shots. |
| `add_wall_prop(kind, center, facing, seed, team)` | Shield, chains, jar shelf, brace, buttress; fuse box, cables, vent, gauges (`propkit.py`). |
| `skeleton_plan(names)` | Before drawing: eight ways the most-played maps are put together (heights, stacked lanes), least like your maps first (`skeleton.py`). |
| `compare_maps(names)` | What several maps have in common: skeleton, exits, levels, middle, stands, props, textures, accents (`variety.py`). |

**Style rules** (`detail.STYLE_ONLY`, `fits`): the tools refuse detail that doesn't belong to the map's theme and name the alternative. Torches, braziers, skulls, corbels and blind arches are ancient only; pipes, grates, glass panes, recessed / strip / ceiling lamps and the horizontal band are tech / industrial only. Pilasters and ribs become heavy stone blocks on ancient maps. For a map that mixes styles, switch with `set_map_info(theme=…)` between areas.

**No closed non-solid brushes.** Detail is semisolid, fire is a sprite actor (§11).

`add_room(corners={"ne": 256, "sw": 0, …})` sizes single corners.

`mirror_map` swaps red and blue textures (`detail.TEAM_PAIRS`) as well as light and ambient colours, so only the red base needs colouring.

### Elevation shortcuts

| Tool | What it does |
|---|---|
| `add_kicker(x, y, floor_z, target, apex=40, pad="", pad_texture, center_texture, light=True, light_hue=None, light_saturation=160, beam_texture, keep_speed=False, place="")` | Bouncer or jump pad (UT `Kicker`, as on Duku and Nuance99). `KickVelocity` is solved for gravity 950 with `bKillVelocity=True`, so players land on `target` (from the pad's standing height). `pad` is a design measured on community maps (`research/kicker_pads.json`): `ring` (Duku and Entropic: 160 octagon plate, 8 high, 96 recessed centre), `disc` (Inca and Spirit: 112 round, 6 high), `pedestal` (SpiritRedux: 128 octagon, 24 high), `inset` (w00t: square glowing inlay 2uu below the floor in a framed recess) or `none`. The centre is unlit and **fitted** (brush param `face_fit`: one tile across the centre, texture middle on the pad's middle, as on the community pads); rims are world-aligned `metals5`. Default centres: `SkyCity.Light.LiteBotm` (ring), `Mine.Switch.Ring` (disc), `ArenaTex.RING` (pedestal), `Atropos.Lights.sqAb` (inset); on ancient maps `Ancient.Deco.az-3a` / `DCRL` for disc / pedestal. `light` adds a coloured light 56uu above it; `beam_texture` adds crossed translucent sheets (a steam or smoke column). Warns when the throw is slower than 450 uu/s sideways, hits something or misses the target. `keep_speed=True` only adds height and lets players keep running (as on Duku, Nuance99 and Sprinta). |
| `add_kicker(pad=…, place=…)` | 20 designs in `pads.py` for seven kinds of place: `futuristic`, `alien`, `industrial`, `city`, `ancient`, `castle`, `cave` (empty `place`: from the theme and the floor's texture). Pads that throw at a target have a shape that points there (`chevrons`, `glyphs`, `tailgate`, `gatestone`, `catapult`, `tongue`, `spine`); pads that only throw up (`keep_speed=True`) are round (`emitter`, `starplate`, `fan`, `helipad`, `sundisc`, `compass`, `geyser`, `maw`, `membrane`); `launchpad`, `steamer`, `runestone` and `boards` do both. A design of the wrong kind is refused. Empty `pad` = the fitting one the latest projects used least; one map keeps one per kind. The four older ones (`ring`, `disc`, `pedestal`, `inset`) are built on request only. |
| `add_teleporter(a, b, two_way=False, yaw_a, yaw_b, name, hue, remake=False)` | Portal (UT `Teleporter`, `URL` → `Tag`) with the swirl, light and hum that make it visible. `yaw` is the facing direction on arrival. Refuses exits over 800 away, under 80 of height change, another portal within 768, or an entry more than 80 from a wall; `remake=True` skips that for original layouts. |

### Fluids and sky

| Tool | What it does |
|---|---|
| `add_hazard_pit(min_xy, max_xy, floor_z, depth=96, type, damage_per_sec, instant_kill=False, drop=None, railing=0, surface_texture, surface_pan="v", cover="auto", vista=False)` | Lava, slime, water or kill pit. The fluid sits at the bottom of a sheer `drop` (default 128), lit in its own colour. The walls take the theme's trim when they would get the floor's own texture. Pits over 256 x 448 get hatched steel covers flush with the floor (`cover`), unless `vista=True`. **Drop + railing must be at least 128uu** unless it kills instantly, because lava and slime are swimmable. Damage defaults to 40/s, as on Command; Acrony uses 300/s. `type="kill"` is an instant fall-out zone, like Klondike's. |
| `add_puddle(min_xy, max_xy, floor_z, depth=16, texture, pan)` | Cosmetic Rune-style puddle: a recess 24uu deep or less with a translucent panning sheet and **no water zone**, so there are no splash sounds. |
| `add_skybox(texture, width=6144, height=384, pan="u", tex_scale=1, clouds="")` | A sealed, unlit, panning sky room 512uu above the map with a SkyZoneInfo 32uu above its floor. Flat like Duku's (3840 × 3072 × 384), so only its ceiling shows through sky openings; rooms taller than width / 12 are rejected. `tex_scale=1` keeps a 128px sky texture at ~20° per tile overhead, as on Duku. `clouds` adds a translucent panning sheet under the ceiling (Duku: `GenFluid.Sky.Skytst7`). Check the sky in-game: UnrealEd's 3D view draws sky faces with their own texture. Textures: `GenFluid.sky.Ntskyt`, `SkyBox.Effects.NCld`, `SkyBox.lnd1`–`4`, `SkyBox.Effects.nebula`, `GenFluid.cloud1`. |
| `add_skybox(design=…, turn=0)` | A finished sky (`skies.py`): `night`, `day`, `overcast`, `dusk`, `red`, `storm`, `space`, `mars`, `islands`, `city`. Empty = the fitting one the latest projects used least. Returns the hue for outdoor lights. `space` and `mars` are cubes with stars on every side, so they also work through walls and floors. |

### Actors

| Tool | What it does |
|---|---|
| `add_flag(team, x, y, floor_z, yaw)` | FlagBase: team 0 is red, 1 is blue. One per team. |
| `add_player_start(x, y, floor_z, yaw, team)` | Spawn standing on the floor. Yaw: 0 = +X, 90 = +Y. |
| `add_light(location, brightness=180, radius=32, hue=0, saturation=255)` | Point light. Reach is about 25 × (radius + 1) uu; saturation 255 is white. |
| `add_zone(location, type, name, ambient_brightness, ...)` | Zone actor; exactly one per sealed region. Types: `normal`, `lava`, `slime`, `water`, `kill`, `sky`, `nitrogen`, `pressure`. Water zones are always silent. |

### Symmetry

| Tool | What it does |
|---|---|
| `mirror_map(mode="mirror_x", center=[0,0,0], ids=None)` | Copies elements through the centre (`mirror_x`, `mirror_y` or `rotate180`). Teams and Red/Blue names are swapped. Elements centred on the plane, and copies that already exist, aren't duplicated: params are compared in a canonical form (numbers rounded so 0 = 0.0 = -0.0, prism outlines and brush polygons as point sets). |

### Checking, building, output

| Tool | What it does |
|---|---|
| `preview(view="top"\|"front"\|"side", focus, radius)` | Wireframe PNG in UnrealEd colours, with ids. Leak paths (magenta) and engine errors (red X) are overlaid after checks. |
| `analyze_map(engine_check=False)` | Fast voxel zoning check. With `engine_check=True` it also does a probe verification build. |
| `build_map(filename, lighting=True, paths="define", overwrite=False, auto_fix=True, accept_issues=False)` | The full pipeline (§8); in patch mode, verification and a build on top of the original (§10). `paths="build"` lets 469 place PathNodes automatically. It won't overwrite a `.unr` it didn't create without `overwrite=True`. |
| `repair_bsp(path, new_name="")` | The BSP gate (§8) on a built map, for example after "Build All" in UnrealEd. Repairs black holes in maps this tool built; any other map stays as it is, and `new_name` writes a repaired copy. |
| `map_metrics(detail=False)` | Gameplay score (§6). |
| `render_view(eye, yaw, pitch, fov, path)` | Textured, lit picture of a **built** map; without `eye`, a contact sheet of 9 places. Works on any `.unr`, so a new map can be compared with a reference. |
| `look_report(path)` | The look numbers and their targets (§9). Also part of the `build_map` report. |
| `orient_spawns(ids, only_bad=False, step=15)` | Sets spawn facings from the layout: looking along an attacking path, long free view, never at a wall; keeps facings that are already good. Works in patch mode (original PlayerStarts get a new `Rotation`). |
| `check_textures(path="", max_items=12)` | Texture alignment (§7) of the open project, or of an existing map (name, `.unr` or `.t3d`; read-only). |
| `analyze_existing_map(path)` | The same score for any `.unr` or `.t3d` file (read-only). |
| `export_t3d(path)` | T3D for UnrealEd: File → Import, then Build All. |
| `set_bsp_options(mode, balance, portal_bias)` | BSP build options: `good` (the default), `optimal` or `lame`; balance 15; portal bias 70. |
| `list_texture_packages(filter)` / `list_textures(package)` | Browse your installed `.utx` textures as `Package.Group.Name`. |

---

## 5. Design rules (summary)

The full rules with sources are in the skill (`.claude\skills\ictf-map-design\SKILL.md`). Tags:
- **[community]**: from an experienced iCTF player. These take priority.
- **[data]**: measured on the pool maps.

**Match settings:** 5v5, 15-minute maps, NewCTF + IG+, overtime with a spawn delay, no cap limit (PassionateGaming iCTF cup).

### Spawns
- **[community]** No spawns in the flag room or in sight of their own flag, because they cause 0-0 stalemates.
- **[community]** Forward spawns: they push players to attack.
- **[community]** More spawn points, so carriers don't get spawned on. Aim for 8+ per team. **[data]** Spawn count is the strongest geometric predictor of preference (rank correlation +0.52).
- **[community]** Spawn facing: never stare at a wall (being next to one is fine), look along a path toward the enemy base or perpendicular to it, never back at your own flag. **[data]** No liked map has a spawn facing a wall closer than 256uu; 73% of pool spawns look down an attacking path. `orient_spawns()` sets facings from the layout.
- **[community]** (Tenement review) Prefer shorter sightlines; raised walkways climbable from both ends; stairs never cut off; no knife edges where carves meet chamfered corners; flags standing on the floor (FlagBase at floor + 64).
- **[community]** (Lowtown review) No spawn clusters (≤ 2 same-team spawns in one view); no big or tall empty rooms; no plain placeholder cubes.
- **[community]** No line of sight between enemy spawns. **[data]** 6.5% of pool spawns can see one (Grudge, Overflow and Nuance99 have 4 each).

### Layout
- **[community]** Open spaces, not zig-zag narrow corridors, but not oversized either.
- **[community]** **Never one big open area with objects inside it.** Carve distinct rooms, each with its own walls and ceiling.
- **[community]** **No houses or enterable structures**, especially near bases, because the enemy flag carrier hides in them.
- **[community]** Flag rooms are real rooms with many entrances (3–4+), so a leading team can't mass-defend.
- **[community]** Few stories. Any elevation must be quickly reachable from anywhere.
- **[community]** No long cross-map sightlines (sniping).
- **[community]** Not too simple: 20–40 spaces, chamfers and rounded spots, bending passages, 3+ midfield lanes at different heights. The "Cyberia Station" concept is the visual reference; don't copy its straight base-to-base axis or its sniper perches.

### Movement
- **[community]** Main routes are 30° or less (pool: 20–30°). Steep ramps only for **narrow bonus/dodge routes** (Duku).
- **[community]** No ramp ends in a wall. Leave at least 256uu of landing at the top and bottom.
- **[community]** Use fake stairs for a nicer look (Duku).

### Light
- **[community]** Generated maps tend to be too dark. **[data]** Pool maps have 6–58 lights per M uu²; aim for 12–15.

### Fluids
- **Water:**
  - no splash sounds (community decision);
  - no main route underwater;
  - puddles below knee height only (Rune, no water zone).
- **Lava and slime:**
  - never part of any route; only punishers for falls and misdodges (Command, Acrony), or vistas through windows (Anfractuous);
  - inescapable: the ground is too high above the fluid, or a railing blocks the way;
  - preferably damage over time rather than instant death, varied from 40/s (Command) to 300/s (Acrony).
- **[community]** Pits within reach: open pieces up to ~256 x 448, hatched steel over the rest, 128 deep to the fluid, lit in its colour.
- **Klondike** has no lava or slime. Its kill zones are only one-way fall-out areas.

### Look
- **[community]** Dress every room: layered walls, a structured ceiling, lights with a visible source (`dress_room`). Bare boxes with one texture look bland and artificial.
- **[community]** Rooms with their own wall geometry: bays, niches, alcoves, uneven corners, leaning or stepped walls (`shape_walls`, `add_alcove`).
- **[community]** Detail fits the map's style: metal beams, electronics and synthetic light on industrial and tech maps; torches, heavy blocks and carved stone on temple and castle maps.
- **[community]** Team-coloured bases: slightly red or blue light plus red or blue accents (`tint_base`, `dress_room(team=…)`).
- Judge the result with `render_view` and the look report (§9).
- Chamfered and rounded geometry for variety (Duku's stairs, Command's corners).
- A panning skybox.
- Visible-only fluids beyond the playable area.

---

## 6. Gameplay checks (`map_metrics`)

Each check returns PASS, WARN or FAIL with the measured value, the target and the reason.

| Check | Target | Source |
|---|---|---|
| Open volume is shaped | ≤ 12% of the floor has nothing within 256 and 384+ of air above, otherwise WARN | 15 of 16 pool maps 1-10%, Command 26%; Longhaul-v2 14% |
| Floors above each other | ≥ 7% of the plan has a second floor above or below, otherwise WARN | All 16 pool maps (median 20%); seven of the first ten test maps 0-3% |
| Heights differ over the map | Floors span 384+, otherwise WARN | 15 of 16 pool maps (PryXon 288) |
| flags connected | carrier route between flags **without crossing lava, slime or deep water** | rule |
| every spawn reaches both flags | 0 unreachable | rule |
| no spawns in the flag room | 0 within 1024uu walk of own flag | community, data (only Grudge breaks it) |
| spawns don't face a wall | 0 with a wall < 256uu straight ahead at eye height (FAIL) | community, data (liked maps: none) |
| spawns don't look back toward their own base | 0 losing ≥ 0.3uu toward the enemy flag per uu along the view | community, data (pool 3%) |
| spawns look along an attacking path | ≥ 50% gaining ≥ 0.3uu toward the enemy flag per uu along the view | community, data (pool 73%) |
| no line of sight to enemy spawns | 0 (FAIL) | community, data (pool 6.5%) |
| no spawn clusters | ≤ 2 same-team spawns in one view within 1024uu (FAIL at 4+) | community, data (pool max 3) |
| no plain placeholder blocks | 0 lone plain boxes standing free in the open (the towers of a city sky don't count) | community, data (17/18 pool maps: 0) |
| no big empty rooms | 0 room carves ≥ 1.5M uu² (or ≥ 0.8M uu² and ≥ 640 tall, both sides ≥ 768) with < 3 cover pieces or < 8% floor covered | community |
| flags stand on the floor | FlagBase 48–96uu above the floor (FAIL below 48) | data (pool median 65) |
| no knife edges between carves | 0 wedges < 60° where two vertical-walled carves cross and nothing removes the wedge | community, data (15 of 18 pool maps: 0) |
| no long view from the flag stand (WARN / FAIL) | ≤ 2,300; FAIL over 2,800 | community (Sluice, 3,912); data: pool 1,192–2,696 |
| portal exits look along a way out (FAIL) | the exit's view follows a route to a flag, not a wall or dead end | community (Bergfried) |
| flag rooms have more than one level (WARN) | ≥ 15% of the floor seen from the flag is 32+ higher or lower | community (Cenote); data (`flag_rooms.json`: 14 of 18 pool maps, all eight most-played 19–76%) |
| flag-room exits differ in width (WARN) | widest / narrowest exit ≥ 1.7, 800uu of walking from the flag | community (equal doors); data (`flag_exits.json`: 15 of 17 pool maps, median 2.6; Cenote, Voltaic 1.2) |
| flag-room exits leave on different heights (WARN) | 2+ floor heights, 48+ apart | data (13 of 16 pool maps with several exits) |
| doubled lifts or pads (lint) | no two lifts within 900 in one room to the same level; no two kickers within 600 | community; data (kickers on one pool map are 625+ apart, except a row on Sprinta) |
| pad fails (lint) | a `keep_speed` pad flies clear to its target's level at 400 (running) and 600 (dodging) uu/s | community; data (`kicker_dodge.json`) |
| invisible lift (lint) | not flush with the floor in the floor's texture | community; data (pool plates stand 4–40 above the floor, or sit in a shaft, or differ in texture) |
| cramped opening (lint) | 288+ free in front of a doorway | community (Voltaic) |
| closed route (lint) | no low wall closing a gap that is open above with floor on both sides | community (Voltaic) |
| sharp corners, narrow gaps (build report, WARN) | solid corners ≤ 50°; gaps under 192 wide on the floors of the built map | community; data (12 of 18 pool maps have no such corner; most have some narrow gaps, so it is only a hint) |
| raised walkways climbable from both ends | 0 platforms (65–192uu high, ≥ 512uu long) whose worst walk up from the floor beside them is > 1024uu | community (pool varies: Rune 0, Nuance99 9) |
| prefer shorter sightlines | sightline p90 ≤ ~1200uu | community, data (liked median 1200) |
| no spawns with line of sight to own flag | 0 within 1500uu | community |
| enough spawn points | ≥ 8 per team | community, data |
| spawns placed forward | 30–42% of the way to the enemy flag | community, data |
| open, not corridor-like | typical local width ≥ 450uu | community, data |
| few narrow spots | ≤ 35% of spots narrower than 384uu | data (disliked maps: 43–53%) |
| map size | 13,000–24,000 k-uu² walkable floor | data |
| flag distance | 4,900–6,600uu straight | data |
| no cross-map sniping lines | ≤ 1% of sightlines ≥ 3000uu, 99th percentile ≤ 3100 | community, data |
| rooms, not one big hall | ≤ 60% of floor with > 640uu headroom, median ≤ 768 | community, data (Coldrush: 80%) |
| no hiding pockets near the flags | ≤ 12% dead-end spots within 2560uu of a flag | community, data (Coldrush: 18.8%) |
| enough light | ≥ 5.5 lights per M uu² of floor (aim 12–15) | community, data |
| no shooting from base to base | 0 spot pairs within 1536uu of the two flags with line of sight; a pair whose line passes a force field doesn't count | community (Bastion) |
| ramps: gentle on main routes, landings before walls | main ≤ 30°, ≤ 512 wide, rise ≤ 192uu; bonus ≤ 256 wide; ≥ 256uu landing at the top; approach at the bottom ≥ 256uu (main) / ≥ 128uu (bonus) | community, data |
| ramps are slabs, flush with floor and platforms (WARN / FAIL) | no step over 2 at the foot (WARN); no wedge in the air, no solid back over open space, no block landing (FAIL) | community (Skyline, Stormrig, Whiteout, Foxkeep); data (`ramps.json`) |
| flag stand isn't wide open (WARN) | ≤ 80% of the front 120° is open for 900+ | community (Blockhouse 88%); data (`review10.json`: 10–76%) |
| flag stand is covered from afar (WARN) | ≤ 12% of the floor 1,500–2,400 away has a direct shot at the flag | community (Caldera 14%, Command 0%); data (`flag_cover.json`: 24 of 28 played maps) |
| colours vary (look, WARN) | `tones` ≥ 11 | community (Hullbreach 9.5); data (12.2–38 on 17 played maps) |
| surfaces are calm (look, WARN) | `pattern` ≤ 0.32 | community (Hullbreach 0.35); data (0.13–0.31) |
| passage blocked, covered opening, jagged platform edges, bare walls, hazard pits (lint) | see `faults.py` | community; jagged edges are common on played maps too (Iztac 150), so they are a hint for our own decks, not a quality measure |
| not too many stories | ≤ 3 floor levels | community |
| elevation quickly reachable | median walk to change level ≤ 600uu | community, data |
| flag room has many entrances | ≥ 3 per flag | community |

**Walk model.** A spot counts as walkable if it has floor below and about 96uu of headroom. Players can climb 64uu per step. The model includes:
- kickers (ballistic simulation with air control);
- teleporters and jump pads (`URL` → `Tag`);
- lifts (`LiftExit`s grouped by `LiftTag` and proximity);
- mover lifts (keyframes): the decks are looked for up to half the platform's width plus one cell from its centre.

It doesn't include dodge-jumps or trick jumps. Hazard pits are impassable.

**Calibration.** On the pool, liked maps average about 2 issues and disliked ones about 3.6. Klondike scores 14 pass, 1 warn; Grudge fails the flag-room spawn rule. The checks are guardrails; passing all of them doesn't make a map fun.

---

## 7. Texture alignment (`check_textures`)

`check_textures()` checks the open project exactly as it will be built. `check_textures("CTF-Klondike-PG1")` checks an existing map (a name from `Maps\`, a `.unr` or an exported `.t3d`; read-only). `build_map` adds a short texture summary to its report. Problems that lie entirely inside prefabs copied with `add_asset` keep the source map's own alignment; both the summary and `check_textures` count them separately (`from_copied_assets` / `copied_assets`), and the 0 seams / 0 corner steps target applies to the generated geometry only.

**How it works**
1. Every brush polygon is read with its texture mapping (`Origin`, `TextureU`, `TextureV`, `Pan`) and transformed to world space. Texture vectors transform with the inverse transpose of the brush transform, so scaled and mirrored brushes come out right.
2. Only faces that are **visible after CSG** count: the CSG is replayed at sample points just in front of and behind each face, and a face counts if one side is open and the other solid. Invisible brushes (fake ramps, window blockers), portals and sky faces are skipped.
3. Texture sizes are read straight from the packages (`texpkg.py`: `.utx`, and the map's own embedded `MyLevel` textures), so a 64-texel offset on a 64×64 texture is correctly ignored. Sizes are cached in `work\texture_sizes.json`.

**What it reports** (each item with world location, texture, and brush; element ids for projects)

| Problem | Meaning | Weight |
|---|---|---|
| Seam | Two touching faces on the same plane with the same texture whose mapping is offset (not by a multiple of the texture size) or rotated/scaled differently: a visible break in the floor or wall. | Main check |
| Corner step | Walls meeting at an edge, same texture, whose horizontal bands don't line up. | Main check |
| Distorted | Stretched (U and V scales differ), skewed, odd scale (not a power of two), wall texture tilted. | Informational |
| Mirrored | The texture is seen mirrored. Only matters for text or clearly asymmetric textures. | Informational |
| Wall base | The wall texture doesn't start at the wall's bottom (or top) edge, so trims and baseboards float or get cut. | Informational |
| Corner pattern break | The pattern doesn't continue around a corner. Very common, rarely noticed. | Minor |

**Texel coordinate** of a world point P on a face: `u = (P − Origin) · TextureU + PanU` (the same for v). The Pan sign was chosen on the pool: it's the one that makes professionally textured maps line up best. UE1 is left-handed, so a face is unmirrored when `TextureU × TextureV` points along its visible normal.

**Generated maps** are textured so that the check comes out clean:
- texture axes come from the visible side of each face, so add and subtract brushes on one plane share one mapping and nothing is mirrored;
- floors, ceilings and slopes are world-aligned, so floors continue seamlessly across brushes;
- walls are world-aligned horizontally and anchored at the brush's bottom edge vertically, so wall textures start at the floor.

All four reviewed maps (Coldrush, Motherlode, Bastion, Sludgeline) now give 0 seams, 0 corner steps and 100% bottom-aligned walls; the same result was confirmed on a UCC-built `.unr` re-exported from the engine. Before this, add-brush faces were mirrored, walls started at arbitrary heights, and Sludgeline had 4 floor seams where platform tops met room floors. The remaining "corner pattern breaks" are normal and also common in the pool. A manual `tex_scale` should be a power of two (0.5, 1, 2, 4), the same on touching faces.

**Pool reference** (18 maps, per 100 visible faces; `research\texalign_pool.json`):

| Measure | Min | Median | Max | Generated maps |
|---|---|---|---|---|
| Seams | 1.0 (Duku) | 11.3 | 28.1 (Mesmerize) | 0 |
| Corner steps | 0 (Talya) | 1.2 | 8.0 (Rune) | 0 |
| Walls starting at an edge | 13% (Duku) | 64% | 86% | 100% |
| Distorted (informational) | 1.9 | 20 | 105 | 0 |

Texture alignment doesn't separate liked from disliked maps (liked Acrony, Klondike and Anfractuous are among the highest for seams), so it isn't a gameplay rule: it's a quality check. The report on an existing map includes these ranges for context. The whole pool takes about 40 seconds (`python research\texalign_pool.py <exports_dir> <maps_dir>`). The seam count is an upper bound on what you'll notice: a 90°-rotated floor tile is only visible if the texture isn't symmetric, and where two brushes overlap on one plane, the CSG may keep only one of the faces.

**Existing maps and edits.** Pool maps are far from perfect, and mappers stretch textures deliberately (Iztac has about 1,350 hand-stretched polygons). So for an existing map the useful question is whether an **edit adds new problems**. `texalign.diff(before, after)` lists only the issues that are new after an edit. This is the basis for the upcoming `/edit` and `/fix` commands: geometry added to an existing map should take its mapping from the neighbouring faces it continues, not from the generator's defaults.

---

## 8. Build pipeline and auto-fix

`build_map` runs these steps:

1. **Design check (voxels).** The map is voxelised and the open space flood-filled, with portals as walls. This catches:
   - portals that don't seal their opening (with the leak path);
   - zone actors, spawns, lights or flags inside solid;
   - two zone actors in one region.

   **Design problems stop the build**, because they need a real fix.
2. **Verification build.** A headless UCC build with a few hundred hidden probe PathNodes. The engine reports, for each probe, whether it's open or solid and which zone it's in. That's compared with the design to detect:
   - zone bleeding, and which portal caused it;
   - invisible walls and BSP holes.
   - holes: visible design faces without a polygon in the built BSP, sampled every 32uu, and every 8uu where the corners of three or more brushes meet.
3. **Auto-fix**, if the engine got something wrong. These are the classic UnrealEd remedies, and only fixes that verifiably lower the issue score are kept:
   - re-create the culprit portal and move it last or first;
   - enlarge it into the surrounding solid, or nudge it one grid step (both pre-checked so zoning can't break);
   - rebuild the detail brushes within 48uu of a hole last or first among the details (what re-adding them by hand does), then other orders of all details. Kept in the project as `bsp.late` / `bsp.early`;
   - move brushes as late or early as possible **without changing the geometry**: only past brushes of the same CSG type or with non-overlapping bounds;
   - other BSP options; shuffling brush order (again only between brushes that can swap without changing the geometry).

   Fixes are saved into the project and listed in the report.
4. **Final build:**
   ```
   MAP IMPORT → MAP REBUILD → BSP REBUILD … OPTGEOM ZONES → PATHS DEFINE → LIGHT APPLY
             → CAMERA CLOSE ALL → OBJ GARBAGE → SET CAMERA PLAYER NONE → MAP SAVE
   ```
   It retries up to three times if UCC crashes.
5. **Report.** The saved map is exported again and checked: zones (kill zones flagged), which zone each spawn is in, leaking zones, spawns inside solid or over hazards, missing flags, and per-team spawn counts.
6. **Sky steps** are covered before the verification build (see §11) and listed under `sky_steps_covered`.
7. **Portals in the plane of a visible face** (a stair riser, a wall; not a sloping ceiling that only crosses the plane) are moved 16 or 32uu before the verification build if they still seal, and listed under `portals_on_faces`. The engine can show such a face black although its polygon exists, so neither the hole check nor `render_view` sees it. WARN only: 12 of 18 pool maps have none, but Duku, Entropic, Overflow, PryXon, Rune and Sprinta do.
7. **Walk-surface check** (`unrbsp.py`, also after patch builds). The world BSP is read straight from the saved `.unr` and point-traced downward: every ramp (wedge brush, including invisible fake-stairs ramps) must have its slope there (±3uu at 18 points), and every stair step its top (no hole). Probe verification can't see either: a missing ramp leaves the steps to walk on, and a probe in a step hole is just "open". Calibrated on CTF-Slumgate (8/8 ramps missing, 7 holes) against all other reviewed maps and CTF-Duku (0).

8. **BSP gate** (`bspcheck.py`, both build paths). A map is ready only when this passes: the report starts with `"ready": true`, or `false` with `"NOT READY"` and the list of faults. Details under `final_build.bsp`.

   | Fault | What the player sees | What happens |
   |---|---|---|
   | Render box empty or too small | Black hole: the game skips a whole branch, although every polygon is there | Repaired in the file, then checked again |
   | Visible piece without a zone (zone byte 0) | The piece isn't drawn: a strip of water missing | Zone written in the file, then checked again |
   | Hole or missing face, piece of a water or glass sheet missing, invisible solid, missing ramp or step | Black or see-through spot, invisible wall, falling through | Built again with up to three other BSP settings; the best one is kept |
   | Zone mask lacks a zone below it | Surface disappears from some views | The same |
   | Solid leaf without a collision hull | Falling or walking through | The same |
   | Surface without a texture | Checkered or grey surface | The same; usually the package isn't loaded |

   - What is left after that is a FAIL: change the brush it names. In patch mode, holes the author's own build has at the same place don't count.
   - Only warnings: a surface that carries another zone than the space in front of it (liked maps have some), and water drawn from below only.
   - Calibrated on 11 played and 40 other maps: masks and hulls are clean on all, and large empty boxes appear only on CTF-Azcanize (hedges) and the two CTF-Complex edits. No surface without a texture on 75 CTF maps. Pieces without a zone behind an invisible solid, 77 maps: a mirrored pair each on CTF-Cenote-v2 and CTF-Perihelion, one big floor piece on CTF-Denise, none on the other ten played maps here (not compared in the game); plus the strip the user saw on CTF-Complex-ED3. Pieces without a zone in open space exist on played maps too (Command, Sprinta, EternalCave): a warning there, repaired in own builds. Missing sheet pieces: none reported on 57 built maps, 32 of them with sheets.
   - `python research/bsp_gate.py` damages copies of built maps and checks that every fault is found, repaired or refused.
   - "Build All" in UnrealEd makes new boxes, and the holes come back: run `repair_bsp` afterwards.

**Prevention, on every build:**
- Every brush is regenerated with clean, on-grid vertices. That's the "rebuild the brush" fix, applied automatically.
- Portals always come last.
- Diagonals use snapped corners; cylinder and arc vertices are whole numbers.

---

## 9. Research data and how it was produced

**Sources**
- **FragMath** (https://fragmath.ut.banko.gg/):
  - `/analysis/season`: Season 15, 580 iCTF matches, with per-map grabs, caps and grab-to-cap rate.
  - 50 match pages: each has a "Map Selection" table with the lobby's **preference score** for every pool map.
  - The site is a Blazor Server app with no REST API; the pages are server-rendered, and they were fetched politely at one request per second.
- **PassionateGaming iCTF Draft 26 rules:** the cup map pool and match settings.
- **Your play folder's Cache:** the exact competitive map versions.

**Pool measured** (18 maps): Acrony-RE2, Anfractuous-PG1, Command-S6-5 (the cup uses S6; S6-5 is the closest cached version), Duku-PG1, Entropic-RE5, Grudge-RE1, Iztac-PG2, Klondike-PG1, Nuance99-PG1-SA, Overflow-PG1, Rune-RTE4, Talya-PG1, Rankin-PG2-SA, PryXon-SA-RE3, Sprinta-SA-RE3, BrokenLimits-PG1-SA, Achromatic-RE4, Mesmerize-PG1-SA.

**Liked maps** (preference ≥ 2): Klondike, Command, Duku, Iztac, Anfractuous, Nuance99, Rune, Acrony. Disliked: Grudge, Sprinta, PryXon, Entropic, Rankin, BrokenLimits, Achromatic.

**Import validation.** Each map was exported with `ucc batchexport`, imported with `t3dimport.py`, and checked against the engine with probes placed in the **original** map. The import disagreed at 0.09% of about 21,000 probe points across 18 maps.

**Files in `research\`**

| File | Contents |
|---|---|
| `reference_ranges.json` | The liked-map and pool ranges `rules.py` uses. |
| `pool_metrics.json` | All metrics per pool map. |
| `skeletons.py` / `skeletons.json` | Skeletons of 16 pool maps (latest versions) and the ten test maps: height of the flag, height profile, lanes at three cuts, stacked floors. |
| `pool_joined.json` | Metrics joined with preference and season stats. |
| `fragmath_matches_sample.json` / `fragmath_season15.txt` | The source stats. |
| `fragmath_season17.json` | Matches, grabs and caps per map, 180 pick-up matches read on 2026-12-28. All 17 maps played are in the measured pool. Most played: Iztac 21, Duku 19, Klondike 18, Anfractuous, Acrony and Command 17, Rune and Nuance99 16. Prefer these eight as references. |
| `fragmath_maps.py` / `fragmath_maps.json` | **The maps the community really plays**: every FragMath CTF map with 5v5 matches (28), matches over all 17 seasons and the last three, the eight most played first. Five maps without a 5v5 match (the small 1v1 maps) are left out. Run the script to refresh it. |
| `groundtruth.py` | The import-versus-engine validation script. |
| `bsp_gate.py` | Test of the BSP gate: damages copies of built maps (render boxes, textures, hulls, masks, cut-off file) and fakes builds with faults. Run it after changes to `bspcheck.py` or the build. |
| `regression.py` + `../examples/` | Regression set: the reviewed generated maps (project JSON) and `expected.json` (what the checks and the build lint must say about each). Run after any change to checks or generator. |
| `tenement_checks.json` / `tenement_checks.py` | Calibration of the Tenement-review checks on the pool: sightlines, corridor runs, ledge detours, thin walls, one-end platforms, knife edges. |
| `spawn_orientation.json` / `spawn_orientation.py` | How the pool orients its 230 spawns: free view ahead, attack path, angle to the route, line of sight to enemy spawns. |
| `patch_baseline_pool.json` / `patch_baseline_pool.py` | Does each pool map survive an unmodified headless rebuild (§10)? |
| `kicker_pads.json` / `kicker_pads.py` | Pad geometry, textures, surface flags and lights around the 197 kickers of 21 community CTF maps (cached versions); the basis for `add_kicker`'s pad designs. |
| `ways_up.json` / `ways_up.py` | Lifts, bouncers and portals on the 28 played FragMath maps, read straight from the play install's cache (read-only, no UCC): lifts on 15, bouncers on 17, portals on 5, neither lift nor bouncer on 5. |
| `flag_cover.json` / `flag_cover.py` | Share of the floor 600-1000, 1000-1500 and 1500-2400 from the flag with a direct shot at it, on the 28 played maps (read from the play install, no UCC) and on any `.unr` given. |
| `kicker_flight.json` / `kicker_flight.py` | Flight (speed, time, rise, landing) and wall distance of every kicker on the pool maps, simulated on the built BSP. 8 of 18 maps have kickers (56); 42 keep the player's own speed. |
| `kicker_dodge.json` / `kicker_dodge.py` | The 42 speed-keeping pads of the pool flown in 16 directions at 400 and 600 uu/s: ceiling bumps, wall bumps, landings on a higher floor. |
| `ramps.json` / `ramps.py` | How ramps are built on the pool maps and Deck16, read from the BSP: step at the foot, plank thickness or solid, free floor in front and beside, slope. |
| `wall_tops.json` / `wall_tops.py` | What joins walls and ceiling on 19 played maps: share of the wall, slanted or stepped, depth, drop, width. The share alone doesn't separate generated maps from played ones; the share reaching 96+ into the room does (look check). |
| `review10.json` / `review10.py` | Pits (size, drop, lights), openness of the flag stands, colour spread and pattern, jagged edges on the pool. |
| `flag_rooms.json` / `flag_rooms.py` | What a player sees from the flag on the pool maps: share of floor on another level, number of floor and ceiling heights, how box-like the plan is. Only the level share separates generated maps from the pool; plan shape and ceilings don't. |
| `flag_exits.json` / `flag_exits.py` | Exits of the flag rooms of the pool maps (bearing, width, floor height, walk to mid), how alike they are, and how mirrored each base is left to right. Width and height separate ours from the pool; bearings, walk to mid and mirroring don't. |
| `portals_fluids.json` / `portals_fluids.py` | Teleporters of the pool maps (distance, height change, one-way, distance to the next entry) and their looping fluid sounds. |
| `heatmap_deaths.json` / `heatmap_deaths.py` | Where players died in one FragMath match on each of the eight most-played maps, as a grid along the line between the flags, compared with the floor of the pool maps. "Floor without deaths" is only usable on Duku, Anfractuous, Iztac and Nuance99; the others have floor outside the playable area. |
| `passages.py` | Narrow gaps (128 / 192 / 256) and sharp solid corners on built maps (`tight.py`). Run it on a folder of `.unr` files; `--record` writes `passages.json`. |
| `look_pool.json` / `look_pool.py` | How rich the pool maps and the generated maps look (relief, ceilings, textures, team colour); the basis for `rules.look_checks`. |
| `texalign_pool.json` / `texalign_pool.py` | Texture alignment statistics per pool map (§7), and the script that produces them. |

**Wall geometry** (`render3d.wall_shapes`, horizontal slices through the built BSP at 24 spots per map; pool plus Closer and Anvil against ten generated maps):

| Measure | Pool | Generated before | Check |
|---|---|---|---|
| `profile`: wall length moving 20+uu in or out with height | 0.08–0.41 | 0.02–0.08 | WARN < 0.08 |
| `offset`: wall pieces with a parallel neighbour 16–200uu in front or behind | 0.36–0.76, median 0.62 | 0.16–0.49, median 0.28 | WARN < 0.4 |
| `long_flat`: wall in straight pieces of 512+uu | 0–0.36 | 0.19–0.65 | overlaps: information only |
| `flat_run`: median straight piece | 127–413 | 257–979 | overlaps: information only |

Typical recess depth in the pool is 32–64uu (median 64), wall pieces are 64–160 wide. Generated maps had no leaning wall at all; the pool has up to 13%.

**Look measurements** (`render3d.look`, 60–70 player-eye views per map; `research/look_pool.json`). They separate the pool from the maps the user called bland and artificial. All are WARN only.

Added after the CTF-Cenote review:

| Check (WARN) | Limit | Data |
|---|---|---|
| Textures are easy on the eyes | ≤ 25% of the view in textures with fine contrast over 0.06 that repeat every 128 px or less | Pool 0–23%, median 2%; Cenote 37%, Coldrush 26% |
| No enemy colours in a base | no clearly red texture within 1000 of the blue flag, or the reverse | 17 of 18 pool maps clean (PryXon has one panel) |
| Rooms can be told apart by their walls | ≤ 50% of the room pairs with nearly the same wall colour | User rule, not from the pool (pool rooms can't be read from a built map). Cenote 71%, v2 10% |
| Cover differs from room to room | no kind more than twice per half, or over 40% of it | User rule. Cenote: 6 stacks |

Tried and dropped: average texture similarity and colour spread between viewpoints. Liked maps score on both sides of Cenote.


| Measure | 18 pool maps | 10 generated maps before the detail tools | CTF-Effluent dressed | Target |
|---|---|---|---|---|
| Relief (how much the view is broken up) | 0.059–0.12 | 0.030–0.051 | 0.089 | ≥ 0.058 |
| Visible ceiling in one plane | 0.36–0.79, median 0.60 | 0.75–0.91 | 0.63 | ≤ 0.75 |
| Textures per view | 4.2–7.2 | 3.2–5.8 | 6.8 | ≥ 4.2 |
| Team light contrast between the bases | 0–1.18, median 0.42 | 0–0.35, seven at 0 | 0.46 | light ≥ 0.2 **or** textures ≥ 0.025 |
| Team texture contrast | 0–0.07 | under 0.02 | 0.034 | |

Lights with a visible fixture did **not** separate the two groups, so that number is only informational.

**Generated maps compared:** Coldrush, Motherlode, Bastion, Sludgeline, Tenement, Derelict, Lowtown and Slumgate (reviewed, in `examples/`), plus **CTF-Effluent** and **CTF-Skidrow** (in `Maps/`, not reviewed one by one yet; industrial maps with good texture alignment but single-texture walls, flat ceilings and identical bases). `DM-FlairTest` and `DM-AimRange` are test maps.

**Key findings**
- Disliked maps are easy to capture: Achromatic and Mesmerize turn 18% of grabs into caps, against 8–10% on Klondike, Rune and Anfractuous.
- Grudge is the only map with flag-room spawns.
- Narrow maps are disliked.
- Pool maps keep long sightlines below 1%.
- Headroom separates carved maps from one-hall maps.
- Steep slopes in the pool are narrow.
- Pool maps have far more lights than generated maps did.

---

## 10. Working with existing maps

**Read-only analysis**
- **Score any map:** `analyze_existing_map("CTF-Something.unr")`, a name from `Maps\`, or a path.
- **Check its texturing:** `check_textures("CTF-Something")` (§7). Textures the map imports are resolved through the map's own import table, embedded `MyLevel` textures from the map itself.
- **Validate an import yourself:** `python research\groundtruth.py <exports_dir> <MapName> ...`, where each map is exported to `<exports_dir>\<MapName>\MyLevel.t3d`. Note that original exports reference brush models as `Model'<Package>.ModelN'`; rewrite that to `MyLevel.` before re-importing, or every brush loses its geometry.
- **Export manually:** `System\UCC.exe batchexport <map.unr> Level t3d <dir>`.

### Editing an existing map (patch mode)

`open_existing_map("CTF-Klondike-PG1", new_name="CTF-Klondike-RE1")` starts a **patch project**. The original `.unr` is never modified and can't be overwritten: the output always gets the new name.

**How it works** (`patch.py`)
- The map is exported headlessly and the export is kept **verbatim** as the base. Nothing is re-created, so everything the generator doesn't model (movers, triggers, sounds, pickups, path nodes, scripted actors, texture alignment) stays exactly as the author made it.
- Edits are recorded on top of it:

| Tool | Edit |
|---|---|
| `list_actors(cls, near, radius, csg, limit)` | Find original actors by class, position or brush type. Brushes show their bounds and textures. |
| `remove_actors(names)` / `restore_actors(names)` | Delete original actors, or undo any edit of them. |
| `move_actors(names, delta)` | Move original actors; brushes keep their textures. |
| `set_actor_properties(name, {prop: value})` | Change, add or (with `null`) delete any top-level property as T3D text, e.g. `{"LightBrightness": "220"}`. |
| All geometry and actor tools (`add_box`, `add_room`, `add_light`, `add_player_start`, `add_kicker`, …) | Add **new** elements (ids from 100001). |

- **Texture inheritance:** a new brush without an explicit texture takes, face by face, the texture *and alignment* of the best matching visible face of the original: parallel and coplanar-touching first, then the nearest parallel face. The new geometry continues the original's texturing without seams. In the Klondike test both new brushes picked up Klondike's own textures with 0 new seams. Copied pieces that bring their own texture and alignment on every face (lamps, props) keep them. An element's `wall_base` counts here too.
  - **Nearest is not always right for the texture.** On CTF-Acrony-RE2 the nearest parallel face often belonged to detail (a lattice pillar, light trim), so new walls got SG_pillarCROSS1 / Irnwal~2, and red and blue got different ceilings. For larger edits, give the new brushes explicit textures *by role*, taken from the original's own role tally (room walls, ceilings, floors, beam tops and sides).
  - **Explicit textures still take the original's alignment.** A brush with an explicit texture keeps it, and copies the mapping of a coplanar original face with the *same* texture within 256uu. The copied mapping must come out square and unskewed, at a power-of-two scale, and upright on walls; otherwise the generator's mapping is kept. On Acrony this took the new brushes from 55 to 20 seams with 0 distorted mappings; without the checks, mappings projected from ramp sides came out tilted 30° at scale 1.125.
- **Everything else works on original + edits:**
  - `get_map` lists the edits.
  - `preview` zooms to the edits: the original is dimmed, new and changed elements are highlighted with ids, and removed brushes show as a red X. `focus`/`radius` look elsewhere.
  - `analyze_map`, `map_metrics`, `check_textures` (only problems the edit *adds*) and `export_t3d` all cover original + edits.

**Build.** UCC loads the **original map first**, then imports the composed T3D over it, rebuilds BSP, paths and lighting, and saves `Maps\<new_name>.unr`. Loading the original first is what keeps the textures, sounds and classes embedded in its `MyLevel` package; the new map saves them again (Klondike: all 40 embedded textures kept).

**Verification** (`build_map` runs it first; `analyze_map(engine_check=True)` runs it alone). It makes two test builds with identical probe points, one of the original rebuilt unmodified and one of the patch, and runs two independent checks:
1. **Against the author's build.** Every actor in the export carries the zone and BSP leaf the *author's* build gave it: thousands of free probes. Every actor outside the edited regions must keep its zone, and no two original zones may merge (that would be a leak).
2. **Against the design.** Probes, dense inside the edited regions, must be open or solid as designed. Mismatches the unmodified rebuild already has are pre-existing and don't count. Neither do build problems the original already has: Acrony and Rune leak zones in the author's own builds.

If the edits add problems, the final build is skipped unless `accept_issues=True`. In the Klondike test, an alcove carved into a spawn-room wall was caught: the wall was thin, and the alcove opened into the "Outside" fall-off zone ("now one zone: ZoneInfo4, were VacuumZone2 + ZoneInfo4").

**Scaling an existing map** (`rescale.py`, no MCP tool yet): `rescale_t3d(text, sx, sy, keep=...)` scales the plan of a T3D export and leaves the heights alone, so jumps, lifts, steps and doors play as before. Rotation, mirroring and pre-pivots of brushes and movers are baked into the vertices, textures stretch with their faces, and `keep(name, location)` leaves actors such as the sky room untouched. To use it, open the map as a patch project, scale its `work/patch/<name>/base.t3d`, and add the edits on top.
- Lights reach `25 * (radius + 1)` and are scaled by the longer stretch. With the mean of both, the floor of CTF-Complex-ED2 got darker.
- The build then compares with the scaled base, not with the author's file. Check new pieces against their neighbours yourself (`render_view`, `unrbsp`).
- Movers with turning keys are refused.

**Baseline** (when the project is opened, 10–30 s): does the map survive an **unmodified** headless rebuild? If the default BSP settings give a different result from the author's build, other settings are tried (`optimal`, other balance and portal-bias values, `lame`), and the best is kept for every later build of the project. Over the 18-map pool (`research\patch_baseline_pool.json`):

| Result | Maps |
|---|---|
| Identical to the author's build (default BSP) | Achromatic, Anfractuous, BrokenLimits, Command, Grudge, Iztac, Mesmerize |
| 1–4 harmless differences (an actor exactly on a surface) | Klondike, Overflow, Talya, Sprinta, Duku, PryXon, Acrony, Nuance99 |
| Only with BSP `optimal` (with the default, zones merge and 16–184 actors change zone) | Rankin, Entropic (then identical), Rune (then 4 differences) |

So every pool map can be edited and rebuilt headlessly.

### Reviewing and fixing

Used by the `/review-map` and `/fix-map` commands (§ Commands, after §10).

**`review_map(path, rebuild_check=False)`** (`review.py`) gathers everything into one list of findings, most severe first, each with a location, the actors involved and a fix hint:
- **From the author's build** (the zone and leaf stored on every exported actor, i.e. how the map really plays):
  - zone leaks: high when water, slime, lava, kill or sky zones are involved, otherwise medium (names and stats wrong);
  - zone actors, spawns, flags and nav points inside solid;
  - spawns in hazard zones.
- **Spawns:** fewer than 8 per team; overlapping spawns (telefrags); spawns whose collision cylinder clips geometry.
- **Other:** teleporters whose URL matches no Tag; the LevelInfo game type; the iCTF gameplay rules (as `map_metrics`, spawns named); texture seams and corner steps against the pool's range.
- **Rebuild survival** (optional, `patch.baseline`).
- **Concrete moves:** for a spawn or zone actor in solid, overlapping or clipping, the review computes the nearest valid spot:
  - spawns: room for the player's collision cylinder, and floor within 64uu;
  - zone actors: a sealed region (zone portals as walls) that has no zone actor yet.

  The fix hint is then an exact `move_actors([...], [dx,dy,dz])`. If there's no such region nearby (Entropic's six stuck zone actors), the review says the actor is probably a leftover rather than guessing.

**`align_textures(kinds, near, radius)`** (patch mode) fixes texture alignment on the original's own brushes, changing mapping only, never geometry:
- **Seams:** every group of touching coplanar faces with the same texture takes the mapping of its largest face.
- **Corner steps:** the smaller wall is shifted vertically so its bands continue the larger wall's.

The mapping is converted back into each brush's own frame (inverse of PrePivot, scale, rotation, Location), and the brush's polygons are rewritten in the composed T3D. Results:
- Klondike: 457 → 10 seams, 4 → 0 corner steps, confirmed in the engine-built map. Verification passes because the geometry is unchanged.
- Entropic: 442 → 24 seams; checked visually in UnrealEd against the original, and it looks right.

**Verification and intended zone changes.** Fixing a leak or a stuck zone actor *should* move actors into the repaired zone. If a zone actor was broken in the original (in solid, or sharing another zone) and now owns its zone, actors moving from its old zone into it count as `actors_now_in_fixed_zones`, not as mismatches. Everything else still blocks the build. In testing, a naive "nearest open spot" moved one of Entropic's stuck zone actors into a neighbouring room that already had a zone actor, and verification stopped the build ("ZoneInfo2 (LowMid) shares zone with ZoneInfo25"). That's why zone actors now only go to unclaimed regions.

**Why not merge probes into the original without rebuilding?** `MAP LOAD` + `MAP IMPORTADD` adds actors to a built map without a rebuild, but the editor doesn't zone them (`iLeaf` stays −1). So the author's BSP can only be queried through the actors it already contains.

## Commands

Five Claude Code commands (skills in `.claude/skills/`) cover the common jobs. Each runs the tools in the right order, checks the result and reports it. You can also just ask in plain words; the commands are shortcuts with a fixed procedure.

| Command | For | What it does |
|---|---|---|
| `/new-map <Name> [like <map>] [size] [theme] [features]` | A new map | Turns the brief into targets (a style reference's scale, levels and routes, from `extract_layout`), builds with the `ictf-map-design` workflow, and reports metrics against the targets. |
| `/review-map <map> [focus]` | Assessing an existing map | Read-only audit (`review_map`, §10): verdict, must-fix and should-fix items with locations and concrete fixes. |
| `/fix-map <map> [what\|all] [new name]` | Repairing an existing map | Review, a fix plan (mechanical fixes applied, design changes confirmed), patch mode, verification, `<map>-FX1.unr`. |
| `/edit-map <map> <change> [new name]` | Specific changes to an existing map | Locates the place (layout, actors, preview), edits in patch mode with texture inheritance, verifies, `<map>-ED1.unr`. |
| `/remake-map <map> [what's wrong] [new name]` | A layout beyond patching | Checks that patching isn't enough, extracts the layout, agrees a brief (keep / change per area), regenerates with clean geometry, compares floor images and metrics with the original, `<map>-RM1.unr`. |

The original map is never modified; every command writes a new version and keeps the author credited.

**Layout extraction** (`layout.py`, used by `/remake-map` and `/new-map`):
- **`extract_layout(path)`** gives a map's regions: the author's zones, sealed by zone portals. Each has its floor area, footprint, floor height levels and headroom. It also gives the connections between regions (each zone portal with its position, width and height), flags, spawns per region, kickers, teleporters and lifts, hazards, and the **symmetry** (mirror X / mirror Y / rotate 180 and the centre, which is exactly what `mirror_map` needs).
- **`layout_image(path, layer)`** draws the floor height map from above: every walkable floor coloured by height, with region outlines and names, connections, spawns and flags. `layer="lower"` shows the floor underneath where floors are stacked.
- Both work on existing maps, on patch projects, and on generated projects (no path), so a remake can be compared with its original side by side.
- About 2 s per map. Nuance99 and Duku come out as rotate-180 symmetric, with a 0–2uu mean error.

---

## 11. UT / UnrealEd technical notes

- **Closed non-solid brushes next to semisolids build invisible solid.** The BSP rebuild picks splitting planes from semisolid and non-solid polygons alike. A non-solid plane doesn't count as solid or open; if it separates a semisolid's side face from its other faces, everything behind that side face stays "solid": players and shots stop in mid-air. Brush order, plane offsets and other BSP settings only move the spot. Use semisolid for everything closed; non-solid only for zone portals and sheets. `render3d.invisible_solid` samples 150,000 points of the built file for it (0 on ten reviewed maps), and auto-fix now scores this and lost polygons.
- **Semisolid detail alone can also leave holes and invisible solid.** Seen in CTF-Voltaic with a sloped wall top (`cant`) in a room with several bays and stair mouths, a leaning base (`batter`) beside a stair mouth, a pipe running into a cant, and turned crates with fractional corners. Crate corners now round to whole units (`mapgen.brush_polys`). If `build_map` still reports faults after trying other detail orders, give that room plain trims (`plinth`, `belt`, `cornice`).
| Topic | Detail |
|---|---|
| Polygon normal | `(v1−v0)×(v2−v0)`, pointing out of the brush solid. |
| Zone portal | Sheet brush, `PolyFlags=67109129` (Portal + TwoSided + NotSolid + Invisible). |
| Fake stairs / window blocker | `PolyFlags=33` (Invisible + Semisolid). Semisolid doesn't delete faces of other brushes, so steps stay visible. **The steps under it must be solid adds** (Duku: plain `CSG_Add` staircase + PF 33 ramp). A semisolid ramp over semisolid steps disappears from the BSP, fully in a stair tunnel and partly in the open, and top steps can become holes (CTF-Slumgate). A plain (non-semisolid) invisible add ramp collides, but deletes the visible step faces. `_lint` flags an invisible semisolid brush overlapping semisolid brushes. |
| Reading the built BSP | `unrbsp.py` parses `UModel` (package version 69): tagged props, FBox, FSphere, Vectors, Points, Nodes (plane, ZoneMask, flags, 7 compact indices, iZone[2], NumVertices, iLeaf[2]), Surfs. Point test: walk the tree, front = outside, back = inside, `NF_NotCsg` nodes don't change it. The world model is the Model export with the most nodes. |
| Render boxes | `UModel.Bounds`: a node's `iRenderBound` is the box round everything below it, and the game skips the branch when the box is out of view. The rebuild sometimes leaves it empty (min +65536, max -65536), so the branch is never drawn. Point tests, polygons and zones all look fine. `render3d` leaves such branches out, so its pictures show the hole. |
| Zone byte 0 | A node's `iZone[side]` is the zone in front of or behind its polygon. With 0 (solid) on the viewer's side the game doesn't draw it. The rebuild writes 0 for pieces inside a solid, also an invisible one: never let an invisible step or blocker cross a water sheet, end it below the surface. |
| Sky | Main-map faces use `FakeBackdrop` (0x80); the skybox room is Unlit (0x400000) with AutoUPan or AutoVPan (0x200 / 0x400). The sky camera only rotates, so the sky room's shape is what you see: keep it flat and wide (Duku: 3840 × 3072 × 384, camera 18uu above the floor, four masked `Lnd2_3` cards 128uu around the camera, translucent `Skytst7` sheet PF 780 under the ceiling). |
| Sky steps | Two sky-ceiling carves of different heights that meet leave the taller one's wall above the lower sky as a textured face with sky all around it: a floating, one-sided "zero-thickness wall". `analysis.sky_steps` finds them; `build_map` covers each with a 16uu semisolid block with FakeBackdrop on every face (group `SkyStepCover`, recomputed every build). A block, not a carve, so zoning can't change. |
| Lava/slime | `bWaterZone=True` (swimmable). The class default `DamagePerSec` is 40. |
| Kill zones | `bKillZone=True` means instant death. |
| Polygon limit | UE1 polygons hold at most **16 vertices** (the pool maximum is 16). Larger polygons get truncated and leave black or missing floor triangles; that was Bastion's flag-room bug. The generator splits them automatically into convex pieces of 13 vertices or fewer. |
| Kicker | `Botpack.Kicker`: `KickVelocity`, `bKillVelocity` (True replaces the velocity, False adds to it). Default gravity is `ZoneGravity Z=-950`. |
| Teleporter | `Engine.Teleporter`: `URL` names the destination's `Tag`; `bChangesYaw` (default True) applies the destination's facing. |
| Closed mesh over a hole | A masked brush that closes a hole completely can make it a zone of its own. No portal leads there, so the engine doesn't draw it, while `render3d` does. Leave a 4uu slit; check the zone number of an actor inside. |
| Falling fluids | `AutoVPan` moves the picture against the V axis: V must point **up** for water to fall (Rune, Klondike). |
| Silent water | `EntrySound=None`, `ExitSound=None`, `EntryActor=None`, `ExitActor=None`. |
| Brush transform | PrePivot → MainScale → Rotation → PostScale → Location. Non-convex brushes are tested with their own BSP, as UE1 does. |
| Texture mapping | Per polygon: `Origin` (a point), `TextureU`/`TextureV` (texels per uu; they transform with the inverse transpose of the brush transform), `Pan U= V=`. UnrealEd's exports name textures by object name only (`Texture=Brickw01`), and then the engine takes any loaded texture of that name; the generator writes the full path (`Texture=UT.woodf2`), which the import accepts. Unmirrored when U × V points along the visible normal (UE1 is left-handed). UnrealEd leaves subtract-brush walls mirrored by default. |
| Coplanar faces | A visible face of an add / semisolid brush in the same plane as a subtract brush's face can lose its polygon in CSG: a black strip. It's purely visual, so probe verification can't detect it; `build_map` lints it (`analysis.coplanar_faces`). |
| Decorations | T3D import needs the decoration's class package loaded (`add_asset` records it, e.g. Botpack for Barrel3). The export writes class names in the class's own case (`Barrel3`), whatever case the T3D used. |
| Patch builds | `MAP LOAD <original>` before `MAP IMPORT` keeps the objects embedded in the original's `MyLevel` package (textures, sounds, classes) and saves them into the new map. `MAP IMPORTADD` merges actors without a rebuild but leaves them unzoned (`iLeaf=-1`). Exported actors keep the `Region` (zone and leaf) of the author's build. |
| Texture sizes | `USize`/`VSize` are tagged properties of each Texture export; `texpkg.py` reads them from the package without UCC. |
| UCC commands | `exec` runs editor commands headlessly; `batchexport … Level t3d` exports maps; `listobjects` lists textures. |
| BSP build | `BSP REBUILD [LAME\|OPTIMAL] BALANCE=15 PORTALBIAS=70 OPTGEOM ZONES`. `ZONES` matters: without it the zone data goes stale after BSP optimisation. |

---

## 12. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Can't spawn, only fly around | The game joined as a spectator. Look for `OverrideClass=Botpack.CHSpectator` in `System/UnrealTournament.log`. Untick the spectator option in Options → Player Setup, or clear that line under `[DefaultPlayer]` in `System/User.ini`. Not a map fault. |
| Build fails with a GPF in `MAP SAVE` or `PATHS DEFINE` | The commandlet's viewport camera keeps a stale pointer after `LIGHT APPLY`. This is handled by ordering (paths before lighting, then `CAMERA CLOSE ALL` and `OBJ GARBAGE`) and by `SET CAMERA PLAYER NONE`, which clears the pointer (Foxkeep: 0-1 of 6 saves worked without it, 18 of 18 with it). The build retries up to three times and logs crashes to `work\build_crashes.log`. |
| A black area in the game, but the surfaces are there in UnrealEd | Empty render boxes in the BSP. Run `repair_bsp`; `build_map` does it by itself. |
| "exists and was not created by this tool" | `build_map` protects maps it didn't create. Pass `overwrite=True` only if you mean it. |
| Build stops with design problems | Read `design.problems`; `preview` shows leak paths in magenta. Usually a portal doesn't cover an opening, or a zone actor sits in solid or in the wrong region. |
| A tool call over MCP hangs | Heavy modules (numpy) must be imported at module level in `server.py`; a lazy import inside a tool hangs the stdio server on Windows. |
| A UCC job times out over MCP but finishes in seconds from a shell | UCC was inheriting the MCP server's stdin (the stdio pipe, which never closes) and some maps' rebuilds block on it. `ucc._run` passes `stdin=DEVNULL`; keep it that way for any new subprocess call. |
| Textures show as default | The texture package must exist in `Textures\`. The build loads the packages it uses; for manual import, load them in UnrealEd first. |
| The map is open in UnrealEd during a build | Close it first, or the editor's copy goes stale. |
| A CTF map has no flags in game; Play Map from UnrealEd starts "Tournament DeathMatch" | The map's LevelInfo has no `DefaultGameType`, so Play Map (or `open <map>` without `?game=`) falls back to `DefaultGame=Botpack.DeathMatchPlus`, and flag bases only spawn flags in a CTF game. New maps set it; `open_existing_map` sets it for `CTF-` maps that lack it (many community maps, e.g. Acrony, don't). Fix an existing build in UnrealEd: View > Level Properties > LevelInfo > DefaultGameType = `Botpack.CTFGame`. |
| `ucc` output shows "Other object in slot" warnings | Harmless (viewport/Scout); they're filtered out of reports. |

---

## 13. Extending the system

**Turning feedback into a rule** (the loop used so far):
1. Inspect the generated project (`projects\<name>.json`) to find what caused the problem.
2. Find a measurement that captures it, and **calibrate it on the pool first**, so it separates the bad case from liked maps and doesn't fail them. `research\pool_metrics.json` and the exported pool T3Ds make this quick.
3. Add the measurement to `metrics.py`, the check to `rules.py` (with source and reason), and the guidance to the skill, tagged [community] or [data].
4. Where possible, prevent the problem at creation time: tool parameters and validation in `server.py`, such as the ramp slope limit or the hazard escape height.
5. Restart Claude Code.

**Adding a tool:** decorate a function in `server.py` with `@mcp.tool()`. Its docstring becomes the tool description Claude reads. Add it to `BATCHABLE` if it should work inside `batch`. Keep heavy imports at module level.

**Adding a zone or actor type:** emit it in `mapgen.py` → `to_t3d`. If it's a zone, add it to `ZONE_CLASSES`.

---

## 14. Known limitations

- **Walk model:** no dodge-jumps or trick jumps. Odd geometry, like Command's base entrances, can make route metrics uncomputable.
- **Lighting:** the brightness estimate is approximate (it ignores textures and some ambient light), so the light rule relies on light density.
- **Map version:** Command was measured from `S6-5`, not the cup's `S6`.
- **Sample size:** 17–18 maps. The numbers are guardrails, and community rules win where the two disagree.
- **Not checked automatically:**
  - sideways clearance between neighbouring ramps (the inner-ramp crowding on Motherlode's mid);
  - overall layout complexity;
  - taste: the look report (§9) counts relief, ceiling structure, textures and team colour, but can't tell whether a detail suits the place. `render_view` has no shadows, meshes or movers.
- **Sampled metrics are noisy:** some walk metrics use 60–200 random spots. On Effluent, "elevation quickly reachable" ranges from 513 to 754uu over six seeds, so small before/after differences mean nothing.
- **Not covered by the generator:** items and weapons (InstaGib), ambient sounds, triggers, and movers other than lifts (`add_lift`). Patch mode keeps all of these as the author made them, and can move, delete or change their properties, but can't create new movers.
- **Patch mode:** an original brush's shape can't be edited in place; remove it and add a replacement. Texture inheritance needs a parallel face of the original nearby; otherwise only the texture is copied, and the generator's alignment is used.

---

## 15. History: what each review changed

| Step | What changed |
|---|---|
| First version | T3D generator, previews, headless UCC build, zone checks. |
| "Zone bleeding and BSP bugs" | Clean brushes rebuilt every time, portals last, `ZONES` in the BSP rebuild, voxel design check, probe verification, auto-fix loop. |
| Community data | FragMath and cup research, the 18-map pool measured, import validated against the engine. |
| Player insights | Spawn, openness, sightline, stories and entrance rules; iCTF tools (`add_flag`, `mirror_map`, `map_metrics`). |
| **CTF-Coldrush** review | One-big-hall and house problems → headroom check, dead-end-pocket check, layout-structure rules. |
| **CTF-Motherlode** review | Steep or oversized ramps, ramps ending in walls, too dark, too simple → ramp routes, landing check, light density, complexity guidance, Cyberia reference. |
| Fake stairs | Duku's invisible semisolid ramps → `add_stairs(fake_ramp=True)`. |
| Visual flair and fluids | Chamfered and rounded rooms, arc corridors, skybox, windows, puddles, silent water, hazards never on a route. |
| Klondike correction | Its kill zones are fall-out areas only (verified with engine probes). |
| Lava/slime refinement | Damage over time preferred (40–300/s), inescapable thanks to a drop or railing (Command style). |
| **CTF-Bastion** review | Base-to-base shooting → base line-of-sight check. Ramps facing walls → approach check for all ramps. Huge ramps → rise ≤ 192 per incline. Bouncers/portals → `add_kicker` / `add_teleporter`. Floor BSP bug traced to 20-vertex polygons → automatic split to 13 or fewer. |
| Patch mode | `open_existing_map` and actor-editing tools; builds on top of the loaded original (embedded textures kept); verification against the author's own build (actor zones) and the design (probes); BSP settings chosen per map. All 18 pool maps survive a headless rebuild. Texture inheritance for new brushes. |
| Review and fix | `review_map` (author's-build zone, spawn and flag checks with concrete, clearance-checked moves; gameplay; textures; rebuild survival), `align_textures` for the original's brushes, intended zone fixes accepted by verification, `/review-map` and `/fix-map` commands. |
| All commands | `/new-map`, `/edit-map`, `/remake-map` added; `extract_layout` / `layout_image` (regions from the author's zones, connections, symmetry, floor height maps) for remakes and comparisons. |
| Spawn facing | Community rule (don't face a wall, look along an attacking path or perpendicular, no sight of enemy spawns) measured on the pool's 230 spawns: four new checks and `orient_spawns`. Every earlier generated map had spawns staring at walls (Sludgeline 4, Bastion 2); Bastion's 12 spawns that can see enemy spawns need moving. |
| **CTF-Tenement** review | Long sightlines → "prefer shorter sightlines" (p90 ≤ ~1200). Walkway climbable from one end → one-end platform check. Stairs cut off by per-step carves → `add_stairs` carve mode is one tunnel plus solid steps. Chamfer knife edges → knife-edge check (also found 4 on Sludgeline). Flags sunk into the floor → `add_flag` at floor + 64 and a flag-height check. General measures (corridor runs, ledge detours, thin walls) were calibrated too, but don't separate Tenement from the pool, so they stay informational. |
| **CTF-Derelict** review | BSP bug at the bottom of carved stairs: the first riser was flush with the stair tunnel's open end (coplanar add/subtract faces, polygon dropped), a bug from the previous round's stairs change. Now: the tunnel starts one step earlier, a 16uu landing keeps the riser off the doorway's wall plane, steps are semisolid, and `build_map` lints visible coplanar faces (probe verification can't see missing polygons). Reusing a reference map's look → `extract_assets` / `add_asset` (prefabs with original texture alignment, decorations, special surfaces); `/new-map` and `/remake-map` use them. |
| **CTF-Lowtown** review | 3 spawns in one view → spawn-cluster check (pool max 3, generated maps had 4–6). Huge room with a cube in the middle → big-empty-room check (area, or tall and empty) and plain-placeholder-block check (pool: 0 in 17/18). The user rated Sludgeline better (no extra verticality, enough in it): the room check flags Lowtown's rooms and leaves Sludgeline alone. Visible floor area (isovist) did not separate Lowtown from the pool. CLAUDE.md added. |
| Regression set | The reviewed maps (Coldrush … Lowtown) are in `examples/` with their expected check and lint results; `research/regression.py` verifies them. Props copied from DOM-Condemned were removed from Lowtown's file (no game content in the repo). |
| **CTF-Slumgate** (`/new-map` like DOM-Condemned) | `mirror_map` duplicated everything centred on the plane except plain boxes (prisms list their corners in another order after mirroring; a zone or kicker at x=0 became 0.0 / -0.0): now compared in canonical form, and existing copies are skipped. All 18 "seams" of the build were inside Condemned's copied lamp, dumpster and grates (source alignment): texture counts now split off copied-asset problems. Skill: add text signs per side after mirroring. |
| **CTF-Slumgate** review | Fake stairs gave the step-up view jitter, and the middle stairs had a BSP bug at the top. Reading the built BSP showed every invisible ramp missing (0/17 trace points) and the top step of 7 of 8 flights a hole to the floor: semisolid steps (from the Derelict round) under a semisolid ramp. Test builds of variants: solid add steps (Duku's construction) restore both, a plain-add ramp hides the steps. `add_stairs` now makes solid steps under a fake ramp; new `unrbsp.py` reads the world BSP and `build_map` traces every ramp and step after the build; `_lint` flags invisible semisolid over semisolid. Slumgate rebuilt (all ramps 17/17, no holes) and added to the examples. |
| **CTF-Slumgate** review (2) | The cube skybox showed its edges and corners overhead → `add_skybox` builds a flat, wide sky room like Duku's (measured: 3840 × 3072 × 384), with an optional cloud layer; lint for tall sky rooms. Default `tex_scale=1` (~20° per tile overhead, as on Duku); Slumgate uses NCld with Duku's translucent `Skytst7` layer, confirmed in-game. (Reports from UnrealEd's 3D view showed a "ceiling": the editor draws sky faces with their own texture.) A brick "zero-thickness wall" floating in the sky: the wall of MidRoof (sky at 640) above MidCanal's sky ceiling (512) → `analysis.sky_steps` + automatic sky-faced cover blocks in `build_map`; lint. The built BSP showed no real zero-thickness faces (`unrbsp` now also reads polygons). Both lints added to the regression set; Slumgate rebuilt. |
| Kicker pads | User: generated bouncers were square blocks that players can't recognise. Scanned the 188 cached CTF maps; 103 have kickers, and one version each of 21 maps was measured (197 kickers, `research/kicker_pads.py`): no block pads, only thin round, octagonal or framed plates with glowing centres, lights and sometimes steam columns. `add_kicker(pad=...)` builds four of these designs (`ring` default) with stock textures and an unlit centre, plus a coloured light; verified in a build (pads solid, recesses open, unlit tops present, 0 seams). |
| Kicker pad textures, frame textures | User (in-game screenshot): pad textures looked misaligned and wrongly scaled; doorways great, but community frames usually have a texture different from the wall. Measured the pad tops of the 21 maps: marked centres (Overflow `Pad`, Spirit `LiteBotm`/`DCRL`, SpiritRedux targets, TurboB1, Naos `sqAb`) are one tile centred on the pad; rims world-aligned. → `face_fit` mapping in `mapgen.py`; new default centres that are one finished image (the striped `Light6` and the `Xlight3x` strip dropped); the inset is square. `add_door_frame` picks a contrasting texture by theme. The texture check no longer calls unlit faces with a non-power-of-two scale distorted (fitted decals have no neighbours to match). Build: 0 seams, 0 distorted, centres on the pad centres. |
| Flair: frames and stacks | User request (examples: Duku, Iztac, BrokenLimits gates; Klondike, Rune, CTF-November crates). `add_door_frame` (chamfer / arch / square, mitred semisolid pieces, carved or framing an existing hole) and `add_stack` (1–5 boxes, offset and turned). Verified on a test build: the frame faces are fully in the BSP (polygon area = design), point tests solid and open as designed, 0 seams. Per-piece wall anchors gave 13 seams → brushes can share an anchor height (`wall_base`). The texture check's wall-base test now judges a wall made of stacked coplanar pieces by its lowest piece. |
| **CTF-Byproduct]I[ remake** review | User: the in-base bridges were dropped, leaving one big open flag-room area (easy mass defence); all textures out of place; use the original's assets. Cause: the remake only read the top two floor levels and used one default texture. The original's 320 bridge (mid -> front hall -> flag-room balcony) is only lift-reachable, so the walk model never listed it. Rebuilt with the bridges (upper doors, decks, mid balconies), the original's textures by role (walls `eb_base1`, floors `mtl-bmps2`, ledges `Rustyhash`, structures `Rmetl2`, trim `eb_girder2`), its sky over mid and props. Glass + `add_window` blocker and a hanging gantry keep base-to-base sight at 0. `add_asset` copied textures embedded in the source map (MyLevel, e.g. `PANEL0blue`) that don't exist elsewhere: now replaced by `texture` or the prefab's main packaged texture, and reported. Skills: remake lists every stacked level and maps textures by role; design rule "no big open flag-room area". |
| **CTF-Acrony remake** (UT4 route) | User: add UT4 Acrony's high route to CTF-Acrony-RE2 and keep everything else. The UT4 BSP was read straight from the pak (`.umap` Model: 4.15 layout; UT99 = UT4 / 2.5 + (-128, 2560, -8)); the new route is a ramp + walkway into the base-front high path, with a middle link platform that UT4 reaches by walldodge (344uu gap), here dodgeable (128uu gaps). Patch mode on RE2 (`CTF-Acrony-RM1`). In-game rounds fixed: the ramp's carve removed a beam (hole), a carve split an original pillar, leftover slabs and sloped ceiling slivers. Texture inheritance chose lattice/light-trim textures from nearby detail faces → explicit role textures, and `patch._inherit` now aligns explicit textures to same-texture coplanar faces (55 → 20 seams, 0 distorted). Zones: the author's high/low/mid ZoneInfos per area could never seal (12 leaks); one ZoneInfo per area, the two leaking full-map portals replaced (one stopped 3uu short of the outer wall, the other was cut by later subtracts), plus a horizontal portal splitting the mid's under-hump tunnels from the main room: 12 zones, 0 duplicates. |
| UCC stdin hang | `review_map(rebuild_check=True)` on CTF-Byproduct]I[-GU4 timed out after 600 s, but the same command file rebuilt in 10 s from a shell. Cause: UCC inherited the MCP server's open stdio pipe as stdin and blocked on it (reproduced: open stdin pipe → timeout, DEVNULL → 10 s). `ucc._run` now closes stdin. |
| Texture alignment | `check_textures` and a texture summary in `build_map`. Found and fixed two generator bugs: add-brush faces were mirrored, and wall textures started at arbitrary heights (now anchored at the floor). Calibrated on the 18-map pool. |
| CTF-Acrony-RM2: no flags | User: no flags in game, flags present in the editor (screenshot: Play Map started Tournament DeathMatch). Cause: the original LevelInfo has no `DefaultGameType`, which patch mode kept verbatim. `open_existing_map` now sets `Botpack.CTFGame` for `CTF-` maps without one; troubleshooting row added. |
| **Detail and team colour** | User: generated maps feel bland and artificial (liked: Closer's pipes, Iztac's skull, torches and broken bricks, Anvil's beams, glass, grates and low platforms, Acrony's ceilings, bridges and lifts, Nuance99's wall-integrated light), and the bases lack team colour. Rendered those maps and the generated ones from their built BSP (`render3d.py`) and measured both groups (§9). New: `detail.py` with `dress_room` and ten more detail tools, `tint_base` / `add_team_emblem`, lifts, `render_view` / `look_report`, look checks in `build_map`. New build check for **holes** (`unrbsp.missing_faces`): it finds Bastion's truncated flag-room floor again, plus holes from off-grid relief cuts, and nothing on seven of the other nine maps (one spot on Slumgate; Sludgeline's saved project is older than its build). Verified on a dressed CTF-Effluent: 0 build problems, 0 seams, movement unchanged within the metrics' noise. The fake-ramp lint no longer flags detail that hangs above a ramp. |
| **Wall geometry and style** | User: analyse the example maps' wall geometry so rooms don't feel generic; use detail by map style. Measured wall shapes on the pool, Closer and Anvil against ten generated maps (§9): every generated room was one flat rectangle with four equal chamfers. New: `shape_walls`, `add_alcove`, `add_wall_panel`, single corner sizes, `batter` / `corbel` / `cant`, style rules that refuse misplaced detail, two wall checks. While verifying: **invisible solid** in dressed rooms, traced to non-solid brushes (fire sheets, trims) splitting the BSP → fire is a sprite actor, everything else semisolid, new dense check in `build_map` and auto-fix. The hole check no longer reports carve faces that a trim end crosses. Three style test maps: 0 holes, 0 invisible solid. |
| **CTF-Cenote and CTF-Voltaic** | First two maps made with the detail and wall tools: a temple (rotated, open middle, four levels) and a reactor plant (mirrored, indoor, three levels). A map of dead-end spots showed both flag rooms had no exit behind the flag; a rear passage in each fixed the hiding-pocket FAIL. Semisolid faults in Voltaic: see §11. |
| **CTF-Cenote review** | User: better than any map generated in one prompt so far, but the same stacked blocks stand in almost every room, rooms aren't told apart by texture, tiny mesh-like textures are hard on the eyes, a red window hangs in the blue base, walls need team accents (reference: CTF-Anfractuous). Causes: `add_stack` was the only cover tool; three wall bricks of one colour; `Tilesa` on columns and tower; `Demwin7` has no blue version, so `mirror_map` kept it (same for Voltaic's red screen); the ancient theme had no team-coloured wall part; stair tunnels took the step texture on their walls. New: `add_prop`, red / blue stone for ancient belts and bays, team glass, the mirror warning, stair wall textures, four look checks (§9). CTF-Cenote-v2 passes all four. The reported spawn failure was the player profile's spectator setting (§12). |
| **CTF-Cenote-v2 review** | User: much better, jars liked, but BSP bugs in three places and the jars stand in the way between two rooms. The build had reported no holes. Causes: (1) a zone portal in the plane of the first stair riser: black in the game, though the polygon exists; (2) in both crypts, two mitred batter slivers on a 32uu wall stub between two stairwells made UE1 drop a small piece of floor, which the 32uu sampling missed. New: portals moved off visible faces, 8uu sampling near crowded corners, detail at a hole rebuilt last / first (the fix used by hand), no trim on stubs under 64uu, props refused in doorway lanes and on spawns, a lint for props already there, breakable `vases` (Iztac, Nuance99). Rebuilt as CTF-Cenote-v3. |
| **CTF-Voltaic review** | User: far too many boxes stacked the same way, some blocking passages; bounce pads awkwardly placed and too slow, so players in the air are easy targets. Causes: `add_stack` made three boxes even when given one or two sizes; nothing kept stacks out of doorway lanes or off pads; `add_kicker` cancelled the player's speed and threw them at 216 uu/s on a high arc (running is 400). Also found: the red half's upper deck was missing, because the core room was carved after it, so that pad led nowhere. New: `apex` 40, warnings for slow, blocked and missing throws, `keep_speed`, spot check for stacks, and lints for slow kickers, missed targets, cover at a kicker and carved-away solids. Deep trims keep 16 off flat panel frames and skip pieces too short for their slanted ends. Rebuilt as CTF-Voltaic-v2 (pads 642 uu/s, 1.0 s). The kicker lints also show that CTF-Cenote's pads hit the wall above them. |
| **CTF-Voltaic-v2 review** | User: two lifts per side doing the same job far too close together; two bouncers side by side (use one omnidirectional pad, like Duku); a sharp wedge where a corridor meets a chamfered room; a low wall closing a route that could be open; lifts invisible (floor texture, flush); narrow or cramped paths. Lift references: Nuance99, Iztac, Acrony. Nuance99's centre lifts stand near others because they serve lift jumps, so closeness alone is no fault. Changes: `add_lift` rebuilt (framed raised platform, `jump_to`), same-purpose refusal for lifts and kickers, lints for doubled and invisible lifts, cramped openings and closed routes, `tight.py` for sharp corners and narrow gaps after a build. Opening the blocked route also opened base-to-base and spawn sightlines: offset the corridors on either side of a room, or put its pillar across the line. `render3d` drew BSP polygons that are concave by 0.2uu with a black crack; fixed. |
| **Dodging onto pads; heatmaps** | User: most players dodge onto bouncers and carry the higher speed, so they must not bump into anything in the air. `keep_speed` pads are now flown at 400 and 600 uu/s (`detail.pad_faults`, `pad_apexes`); `add_kicker` names working `apex` values and the lint reports faults. FragMath match heatmaps read for the eight most-played maps. |
| **CTF-Cenote, second opinion** | PuTZe: much better than the slum maps, but it misses "that special touch"; the flag room is "too perfectly straight", while Rune, Acrony, Duku and Command have very distinct ones. Measured from the flag, Cenote's room has 3% of its floor on another level, the most-played maps 19–76%. New `add_flag_stage`, a check, and a design rule that every flag room gets its own feature. |
| **Portals and fluids** | General advice: portals like Overflow's and BrokenLimits' (scarce, near, mostly up, never side by side), and fluids to see and hear but not reach. Ours were invisible and two-way: now marked, one-way, and refused when far, flat, close together or loose in the room (pool entries stand 36–80 from a wall). New `add_liquid_wall`, `add_fountain`, `add_grate_floor(liquid=...)`; lava and slime pits bubble. |
| **Equal exits** | PuTZe and tOxX: a square flag room with four or five identical doors to mid feels soulless; lopsided maps (Iztac, Talya, Anfractuous) play best. Taken with the reviewer's caution that favourites differ: mirroring isn't judged, equal exits are. Two checks and an exit table in the design rules. |
| **Ten-map test, batch 1** | Cataract, Sluice and Bergfried, not reviewed yet. One false alarm fixed: the joint between the two carves of a sunken `add_flag_stage` court read as solid, so the flag seemed to float (check and lint now sample just above and below each height). Open: mesh floors (`add_grate_floor`, 8 thick) are too thin for the walk model, which puts players in the shaft below. |
| **Ten-map test, review of batch 1** | User: the maps are "same but different" (exits, levels, stairs, middles, flag stands, rectangular rooms, colour stripes, loose bricks and tomb-like tables), Sluice has a very long view from the flag and barrels in the way, Bergfried's portal faces a wall without an exit. New: six flag stands, room shapes, tunnels, planks, ramps instead of stairs, force fields, accents, 24 floor and 9 wall props, `compare_maps`. New checks: view from the flag stand, portal exits, rectangular rooms (lint; calibrated on generated maps only). The prop lint now covers crossings of passages, gates up to 1,024 wide and thin pieces such as headstones. |
| **Ten-map test, batch 2** | Found while building Perihelion to Broodship, not reviewed yet: a rising ramp counted as "cramped"; bends of `add_tunnel` read as walls in the voxel model; `shape_walls` cut bays behind hanging wall props; door frames ignored the map's theme (metal gate in a crypt). A zone portal on the toe edge of a stair ramp let the zones merge: put it 8 or more to the side (`build_map` now moves such portals or warns). Ramps and planks ended in a knife edge exactly on the floor, which left holes in the BSP there on five of the seven maps: they now start with an 8 high foot. The trim strips of emblems and light fixtures share one texture mapping (`trim_face`), and `ledge` / `ruin` pillars are straight on a wider base instead of tapered. `layout_image` leaves out the sky room, which hid the plan. Open: the plans differ in shape, but most share one skeleton (flag room, gate, base room, mid, with one high route on one side and one low route on the other), which `compare_maps` doesn't measure. |
| **Ten-map test, review of batch 2** | User: the maps still feel repeated. The most-played maps have distinct skeletons, and heights are one of the variables (Iztac, Acrony). Measured on the latest version of 16 pool maps: two pool maps differ by a median of 1.5, the ten test maps by 1.0, and seven of the ten had almost no floor above another. New: `skeleton.py`, `skeleton_plan`, a skeleton comparison in `compare_maps`, and two checks (floors above each other, heights differ). Rebuilt on other skeletons, not reviewed yet: Mastaba-v2 (high flag), Longhaul-v2 (deck over depth), Broodship-v2 (climb to the middle). Open: skies look alike on most generated maps. |
| **Broodship-v2, Longhaul-v2, Mastaba-v2 reviews** | User: Broodship is generic, with awkward stairs (an alien map wants ramps; a mix is fine elsewhere), pointless small box rooms, a bland middle and flag stands; Mastaba is more of the same; lifts all look alike; Longhaul is more distinct but a bit empty and wants geometry, not props. DM-Deck16][ named as the example for alien and futuristic maps. New: `add_mass`, five lift designs, theme `alien`, ramps by default on tech and alien maps, `hex` tunnels, flag stands `cradle` and `prow`. New checks: open volume (calibrated on the pool), pointless small rooms (6 or more, calibrated on generated maps only: 8 on Broodship-v2). The maps aren't rebuilt; the next ten test the changes. A test build showed holes where two solids of the `cradle` stand met; it is one solid now. |
| **Sky variety** | User: the sky is very similar most of the time. Measured on the 16 newest pool maps (`research/skies.py`): 12 have a sky room, in five kinds; 15 of our 17 projects with a sky used the same cloud texture. New: ten sky designs from stock textures, `sky` in `compare_maps`. Checked with renders from the sky camera, not in the game. |
| **Ten new maps (Blockhouse to Skyline), while building** | Not reviewed yet. Two maps crashed on every save (stale viewport camera): `SET CAMERA PLAYER NONE` now clears its pointer. Not fixed: a wall bay cut into a 384 corner chamfer with a plinth or batter left a BSP hole on three maps; 368 or less built clean. Flights with 28 deep steps left holes in the BSP under them on two maps (Brimstone, Hullbreach); 32 deep, the same spots built clean: `add_stairs` now refuses depths off the 8uu grid. `map_metrics` counted base-to-base sightlines that a force field stops, and the towers of the `city` sky as placeholder blocks. The spawn lint flagged spawns on a solid deck over a kill pit. `batter` used the theme's own plate beside a map's own wall textures: without its own texture it now takes the map's `wainscot`. Learned: a block that ends exactly in a portal's plane makes zones merge and leaves invisible solid (Redgorge: ended 16 before it), and two rooms with 32 deep wall bays need more than 64 of wall between them, or the bays meet and open a hole. |
| **Review of the ten maps (Blockhouse to Skyline)** | User, with screenshots and a drawing: ramps with a step in front, wedge blocks and block landings instead of slabs (Deck16 as the example; a massive back only where the raised area is solid all the way down), entrances too close to walls; monotone blue on Hullbreach; bland walls in Aerie's middle; Blockhouse's flag stand too open; a crate and a spire in passages on Redgorge; Stormrig's dead end behind the flag; jagged platform edges on Aerie and Foxkeep; Coolant's pits too large, deep and dark, and a door half covered by a lower ceiling. Cause of the ramps: `ramp_checks` only looked at wedge brushes, so ramps from `add_stairs(style="ramp")` and flag stands were never checked, and they all had an 8 high foot. New: `walkways.py` with `add_walkway`, `faults.py`, `floors.py`; ramps run 16 into the floor (test builds: no holes, engine and design equal on 238,728 points); pit covers and lights; screen on the `ramp` stand, raised back on `pier`; wall parts `buttresses` and `panels`; bridge ends pushed into the platform. The hole check no longer reports the last unit of floor under a ramp's toe. The ten maps were not changed; nine are in the examples (Brimstone had no finding of its own). |
| **Walls joined to the ceiling** | User: study Overflow, Acrony, Cybrosis][, Grudge and BrokenLimits for wall decoration; many have pieces between ceiling and walls, some walls lean in at the top. Measured on 19 played maps (`research/wall_tops.py`): the pieces reach 72-256 into the room (median 160) and 64-416, median 160 down the wall, on the ten generated maps 24-72 into the room. New: `join_ceiling` (`tops.py`), a look check, and `dress_room` leaves out its piers where a room has these. Test builds in tech and ancient: as semisolids the pieces were partly hollow where two meet face to face (up to 2,167 of 60,000 test points), and the build report still scored 0; as solids attic, jetty and frames match the design. Not played yet. |
| **Five new maps (Penstock, Drydock, Chrysalis, Undercroft, Scriptorium), while building** | Not played yet. Five faults in the tools, all found on these maps: (1) `join_ceiling` put frame piers and jetty brackets into doorways: they now need wall behind the whole piece. (2) "Pointless small rooms" counted the sloping pieces of `add_tunnel`. (3) The free length before and after a ramp was measured at points exactly on the 16 grid, where the carves of a room and its doorway meet and read as closed: it now looks just before and just after. (4) The portal check took a sloping tunnel ceiling that only crosses the portal's plane for a face in that plane. (5) The hole check looked for a floor polygon just inside the rim of a sunken slope, where the floor is cut away. Six recorded expectations changed on purpose: portal findings on Aerie, Foxkeep and Motherlode, landing findings on Skyline (FAIL to WARN), Blockhouse and Redgorge (to PASS). Each was checked ramp by ramp and portal by portal; the reviews of Blockhouse and Redgorge don't mention those ramps, and the slab check still fails Skyline and Blockhouse. Learned: a solid between two outlines (`loft`) needs both outlines scaled by the same factor in x and y, otherwise its sides aren't flat and leave holes (Drydock's hull); choose a dish so that its slope crosses the floor on whole numbers; no wall bay on a large diagonal corner. |
| **Three new maps (Cyclotron, Souk, Crucible), while building** | Not played yet. Eight faults in the tools: (1) The walk model lost every second column of 16 thick `add_walkway` slabs, because they fall between the 32 grid's cell centres: ramps counted as unreachable. Slabs now count half a cell thicker, downwards. (2) "Cramped" and "Covered opening" took the bend of an `add_tunnel` for a wall: its pieces now carry a common `tunnel` id. (3) `add_lift` refused shafts that end in a brush's plane: it now tests points off the grid. (4) The "enemy colours" look check counted the sky room above the flag. (5) `TEAM_PAIRS` lacked the red / blue walls of `Coret_FX`. (6) `add_hazard_pit` gave the pit the texture of the floor around it, and the hole was hard to see. (7) `add_flag_stand` stopped at 160 high: a `pier` may be 192 now, so that the lower floor can lie one full flight down (built that high on Crucible). (8) `dress_room` left out `buttresses` without a word where the walls had no room for them: it says so now. The regression set gives the same results as before. Learned: a room corner cut must end 16 or more before a door, not exactly at it (corner steps); a jetty in the wall's own texture steps at the room's corners, so give it another one; rooms on the mirror plane are dressed after `mirror_map`, otherwise bays are cut where the other half's tunnels arrive. |
| **Three new maps (Meridian, Terminus, Arboretum), while building** | Not played yet. Three faults in the tools: (1) The walk model only knew 16 thick `add_walkway` slabs (fix 1 of the row above). A deck of the same thickness made with `add_box` was invisible to it at some heights, so a whole balcony counted as unreachable (Arboretum). It now treats every `add` brush thinner than a grid cell and 96+ wide the same way. (2) `add_prism` snapped a 12 wide rail to the 16 grid and made a brush of zero width without a word; the engine then built the hall round it as invisible solid, in 33 places (Terminus). It refuses such outlines now. (3) `add_prop` took minutes on maps with many doors, because the "in the way" check looked up every opening again for each spot it tried. It does that only for pieces that touch a passage; same results on 82 maps. The regression set gives the same results as before. Learned: 128 of landing between two flights fails the landing check, 192 passes; pick a walkway's centre line so that both edges fall on the 16 grid, or it meets decks with a 16 step; a deck must exist before the walkway that joins it; a walkway that meets the diagonal of an octagon needs that diagonal to be as long as the walkway is wide (corner cut = width / 1.414). |
| **CTF-Meander (after Talya and Anfractuous), while building** | Not played yet. Two faults in the tools: (1) The walk model looked for the decks beside a lift only 96 around the platform's centre, so a lift as large as Anfractuous' (300 x 332) was no way up at all (`mover_lift: 0`). It now looks as far as the platform reaches. (2) `add_tunnel` anchored the wall texture of every piece at that piece's own lowest point: a climb of 192 shifted it by half a tile where slope and level meet (4 seams). All pieces now share one anchor. Faster with identical results (compared on six and eight maps): `metrics.compute` keeps the neighbours of each floor cell (about a quarter less time), `coplanar_faces` sorts out far carves all at once (lint 21 s to 10 s on a map of 1,600 elements). Learned: rooms with one brick texture on floors 192 apart step by half a tile where they meet: give them the same `wall_base` (`update_element`); a passage of the other half that opens into a room must exist before that room is dressed; the ends of a door carve must not lie in the plane of the room's side wall; a door frame that reaches above the underside of the ceiling beams leaves a beam end in view: keep the frame 8 lower; a floor between two zones is at least 40 thick, or the zoning check sees a leak; bays of 48 in a wall of 80 do the same; a landmark narrower than the pier it stands on leaves two strips too narrow to run through: end the pier in a block of its full width and put the landmark on that. |
| **Lifts and bouncers (user, while CTF-Caldera was built)** | "Generated maps gain a lot of lifts, bouncers are never used, very small variety of bouncer styles, sometimes directional, sometimes omnidirectional, more styles for futuristic, ancient, cave, city, castle, industrial." Counted: 28 of 34 generated maps with lifts, 4 with bouncers, 20 of 21 bouncer maps only with a target. Played maps (`research/ways_up.py`, 28 maps): lifts 15, bouncers 17, neither 5. Now `new_map` reports the last maps' ways up and what to use instead, the first lift of a map needs a `reason` when most of them had one, `compare_maps` names missing bouncers, and `pads.py` has 20 pad designs for seven kinds of place; those with a target point at it. All 20 were built in the engine at 0 and 30 degrees: no holes, no seams. T3D names a texture by its last part only: `Mine.Switch.Ring` next to `ArenaTex.RING` came out as the latter. |
| **CTF-Caldera (after Command, lava caves), while building** | Not played yet. New tools: `add_lake` (a lake over a cave's own floor) and `add_liquid_fall` (open falls up to 768 wide; without rock over the corners and boulders at the foot they looked like orange rectangles). Fixed in the checks: a cave with a lake counted its lava as empty floor ("no big empty rooms"); narrow gaps were reported on the bed of lava pits, where nobody runs, and in front of a terrace two 16 high steps up, whose top counted as a wall (steps up and down now join floors, and a gap belongs to the floor it is on). A `keep_speed` pad at the bottom of a shaft was called broken because players brush the shaft's wall: they slide up it and steer over the edge, which is now flown through (walls on 3+ sides only; a bare ledge in the way is still a fault). `add_liquid_wall`'s frame pieces share one texture anchor (seam). Learned: a rock column that crosses the level where a cave's walls start to lean in leaves holes in the BSP there: keep columns off those edges. A player start in a cut corner of a room shows up only in `analyze_map`. |
| **CTF-Caldera review** | User: two big lava holes near the flag stand; cover them, or make them smaller with railings, or put stone pillars there; Command has elements that stop direct shots at the flag. Measured (`research/flag_cover.py`): Command's flag is in sight from 6% of the floor 1000-1500 away and 0% beyond, Caldera's from 42% and 14%. Played maps: at most 12% beyond 1500 on 24 of 28. New check "flag stand is covered from afar"; "isn't wide open" missed it, because it only looks 60 degrees to each side of the front. The map got a stone screen in front of the flag and two thick pillars where the holes were: 0 FAIL. |
| **CTF-Glyph (after Iztac and Rune), while building** | Not played yet. `UT.woodf2` came out as `ShaneChurch.Woodf2`: T3D named textures by their last part only, and the engine takes any loaded texture of that name. Polygons now carry the full `Package.Group.Name` (`texpkg.full_name`), and texture sizes are looked up per package. Checked with real builds: CTF-Glyph, and CTF-Crucible, whose `GenFluid.Lava.Lava1` was wrong before. `mirror_map` doubled a pad on the centre that only throws up (its `target` only names a ledge). A shaft that starts in the ceiling above a pad now counts as a shaft in the pad check. Rune's lamp panels (`UTcrypt.Light.redxlamp13` / `bluxlamp13`) are a red / blue pair. |
| **CTF-Complex (community feedback on an existing map)** | Complaints: spawns, too small, corridors too close, a stalemate above the flag room, the top reachable from one side only. ED1 moves only spawns; ED2 scales the plan by 1.25 x 1.125 (`rescale.py`) and adds routes. Measured: narrow spots 52% to 40%, own flag to the top lookout 5,434 to 2,996, the base-to-base check from FAIL (50 pairs) to PASS (a denser test still finds 1 pair in 250,000, top floor). Two faults found: `add_kicker` tested a pad's flight in patch mode against the edits only, where everything else is solid rock, so it always reported a bump; it now uses original + edits. Lights scaled by the mean stretch left 13% dark floor instead of 9%; they now follow the longer stretch. **Review of ED2: too chaotic, too many ramps, too busy; simplify it.** ED3 takes the top level out, opens the two yards into one plaza round a tower, and adds a covered lane on each side, entered from the middle through one arched door (at first the lane ran past an open door: 26% of the middle saw the way into the base, now 0.3%, so measure it). Its water is only a surface: no water zone, no splash (as on Rune). Flag walk 6,178, area 20.8M, no base-to-base pair in 1.44 million, dark floor about 7% (original 9.2%). New faces must take the author's mapping rule (direction and pan per wall side); `texalign.diff` against the original finds the rest. Removing geometry leaves lamps without light, light without lamps and beams ending in the air: compare pictures of the same spots before and after. **Review of ED3:** the balcony screen ended in a free-standing edge with a slit to the wall (missing-face and BSP checks can't see that: look at both ends of every added wall), now it runs into the wall; new way from the water area to the flag room's upper side door: first two crates with an offset line and an enlarged lamp bay (reviewed: one crate, one straight line, no widening), now plank - crate - plank in one line along the edge of the water (28 degrees each), as close to the wall as a jumping player stays clear of the arched frame there. The planks covered the author's lamp bay, so the bay moved 256 towards the middle, lamps and lights with it; the wall it left fell from 0.06-0.28 to 0.01-0.03 of light on the floor and got two of the author's strip lamps. The side passages, walled off so that the middle couldn't see them, were too covered up: door 216 -> 432 wide, one wall of its passage removed, outer corner cut at 45 degrees, a window from the water area to the front hall (first 160 high and passable with the ramp in view; reviewed: 72 high so that nobody fits through, narrower towards the far side so that the ramp stays out of view, framed with the gates' stone). A shortened wall opened a view between two enemy spawns: rerun the spawn checks after every wall change. An arch texture is one picture: stretch it with the arch, don't tile it. Spawns rechecked: nobody sees a team mate. A search for spawn spots must leave out lift shafts and kickers: the best scoring spot was on a lift. **Black hole in both bases** (user: such faults must be fixed before a map counts as ready): all polygons were there, but the BSP's render boxes over the basin room were empty, so the game skipped them; every earlier check passed. New BSP gate (§8). The same round: patch builds didn't load texture packages that only the base geometry names, so faces came out without a texture. A pool that a new wall cut across now ends before it, with a stone border between. A wall standing on a deck starts on top of the deck's edge trim, so the trim runs through. A frame that had lost its top piece became a team banner (`genin.Deco.rug-blu` / `rug`, a red / blue pair). **Strip of water missing in the red basin:** the author's invisible step along the rim is 8 higher than the water. As a zone portal the sheet survived that; as a plain sheet its pieces inside the step counted as solid, and one lost its zone. The gate skipped points inside solids, so it said "ready". The steps now end 4 below the water, and the strip is drawn. The build still has one small black hole and two ceiling pieces without a zone; the gate repairs them. New in the gate: zone bytes (repaired) and missing sheet pieces; the missing-face check skips invisible brushes. |
