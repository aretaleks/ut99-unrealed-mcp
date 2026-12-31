---
name: new-map
description: Generate a new UT99 InstaGib CTF map from scratch with the unrealed MCP server, following the iCTF community rules - from a short brief (name, style reference, size, theme, features) to a built and checked .unr. Use when the user asks for a new map, a map "like X", or a map with particular features.
argument-hint: <MapName> [style reference, e.g. "like Klondike"] [size: small|medium|large] [theme / textures] [features: boosts, kickers, slime, ...]
---

# Make a new iCTF map

Arguments: `$ARGUMENTS`. The first word is the map name (prefix `CTF-` if missing). The rest is the brief. Fill gaps with sensible defaults and say which you chose; don't ask unless the brief contradicts itself.

**Load the `ictf-map-design` skill first.** It holds the community rules, the numeric targets and the step-by-step build workflow. This command adds the brief handling around it.

## 1. Brief
- **Style reference** ("like Klondike"): run `extract_layout("<reference map>")` and `layout_image("<reference map>")`. Take its scale, flag distance, number of levels, route count and symmetry as targets. Never copy the layout: the new map should *play* in that style, not *be* that map.
- **Skeleton, before anything else:** run `skeleton_plan()` and take one that differs from your last maps (unless the brief names one). Write a height for every room, and say in the report which skeleton it is.
- **Shape language, one line each before drawing:** ramps, stairs or a mix (climbs to hollow decks and two-flight climbs: `add_walkway`); the plan of every big room (not rectangles); the one or two `add_mass` kinds; the ways up (lift only with a reason; bouncers with a target or straight up); the shape of the middle and of the flag stand; the sky, or none. None of them as on your last maps. Alien or futuristic: study `DM-Deck16][` first (`layout_image`, `render_view(path=...)`).
- **Size:**
  - small: flag distance about 4,000uu (Duku-like);
  - medium: about 5,500uu (Klondike);
  - large: about 7,000uu (Anfractuous).

  Check against the pool ranges in the design skill.
- **Look and assets of a reference map** ("like DOM-Condemned"): run `extract_assets("<reference map>")` and reuse its **look**, not its layout:
  - its texture set;
  - its props via `add_asset`:
    - prefabs: neon signs, fire barrels, lamps, grates, fire escapes, pipes, crates, skyline backdrops;
    - decorations: barrels and other models;
    - special surfaces: neon and window panels.

  Place props where they don't block routes or create hiding spots; rotate180 symmetry keeps sign text readable.
- **Theme:** pick one coherent texture set with `list_texture_packages` / `list_textures`. Stock packages only, unless the user names custom ones.
- **Features:** map them to the design skill's tools:
  - ways up: another mix than on the last maps (`new_map` reports it): no lift by default, bouncers on more than half of the maps, some with a target, some that only throw up (`keep_speed=True`), pads left to `add_kicker` or named by `place`;
  - kickers: `add_kicker`; portals only if they fit the map, 1 per base, to a level right above: `add_teleporter`;
  - fluids to see and hear, if the style allows: `add_grate_floor(liquid=...)`, `add_liquid_wall`, `add_fountain`;
  - hazards: `add_hazard_pit`, punishers only;
  - vistas: `add_window`;
  - sky: `add_skybox(design=...)`, another one than on the last maps, or none;
  - entrance frames in the map's style: `add_door_frame` (chamfer / round arch for ancient themes, square trim for tech);
  - room shapes, varied: uneven `corners`, `add_alcove`, then `shape_walls` (another pattern per room);
  - walls tied to the ceiling in the big rooms: `join_ceiling`, another kind per room;
  - room dressing for every room, varied and in the map's own style: `dress_room`, plus 3–5 of the theme's details (pipes, ribs, grates, glass, reliefs, torches, broken bricks, low platforms);
  - verticality: `add_bridge` with `add_lift` or `add_kicker`;
  - team-coloured bases, always: `tint_base(0)` and `dress_room(team=0)` before mirroring;
  - crates, boxes, bricks: `add_stack` piles of 1–3, shifted and turned to look hand-placed;
  - other cover: `add_prop`, a different kind per room (at most two stacks per half), some of it in corners;
  - pick a wall material per area before carving, so rooms can be told apart;
  - boost spots: ledges and shortcuts reachable only with a teammate's boost. Ask the user for the boost height if it matters.

## 2. Build
Follow "Building a map with the unrealed MCP" in the design skill:
1. `new_map`.
2. The red half (flag, 9–10 forward spawns, zones with portals, lights), then its dressing and red tint.
3. The shared mid, dressed as well.
4. `mirror_map`, then `orient_spawns()`.
5. `preview` and `analyze_map`.
6. `build_map`. The report must start with `"ready": true`. If it says `NOT READY`, fix the BSP faults it lists and build again; don't hand the map over before. If the user rebuilds it in UnrealEd, run `repair_bsp` afterwards.
7. `render_view()`: look at the built map, compare with a reference map, improve bare rooms, rebuild.
8. `map_metrics`.
9. `compare_maps()` against your last maps: change what repeats (skeleton first, then flag stand, accent, exits, middle, props).

Fix every FAIL, and WARNs where reasonable, then rebuild. The `build_map` report includes a texture summary, which must show 0 seams and 0 corner steps for the generated geometry (problems inside copied `add_asset` prefabs are listed separately under `from_copied_assets`).

## 3. Report
- The file: `Maps\<name>.unr`.
- The brief as interpreted, including defaults you chose.
- One or two `render_view` pictures and the look checks from the build report.
- A top `preview`, and `layout_image()` of the new map, next to the reference's if one was given.
- `map_metrics`: pass/warn/fail, plus the key numbers against the targets (flag distance, routes, spawns, sightlines).
- Applied auto-fixes, anything left as WARN and why.
- What to playtest. Ask for feedback: each review becomes a rule (history in GUIDE.md).
