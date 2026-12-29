# Reviewed example maps

Maps generated with this toolkit that an experienced iCTF player played and reviewed. Every review became generator fixes, checks and skill rules (history in [GUIDE.md](../GUIDE.md) §15). Together they are the **regression set**: after changing the checks or the generator, run

```
python research/regression.py
```

(from the `UnrealEdMCP` folder, under a minute). It compares what the checks and the build lint say about each map with [`expected.json`](expected.json):
- **Each review's problems must still be found.**
- **Things the reviewer liked must still pass**, e.g. Sludgeline's mid in the big-empty-room check.

If a change is intended, re-record with `--record` and say why in the pull request.

These are project files (`MapDoc` JSON). To look at one:
- copy it to `UnrealEdMCP/projects/`, then `open_map("CTF-…")`;
- `build_map()` makes the `.unr`; `preview()` / `layout_image()` show it.

They are **the maps as reviewed, problems included**. They're not examples of good maps; the problems are the point.

| Map | Reviewed problems that became rules and checks |
|---|---|
| CTF-Coldrush | One big hall with objects in it (headroom check); houses where the flag carrier hides (dead-end pockets). |
| CTF-Motherlode | Steep, huge ramps; ramps ending in walls; too dark; too simple (ramp, light and room checks). |
| CTF-Bastion | Base-to-base shooting; ramps facing walls; BSP floor bug from polygons over 16 vertices. |
| CTF-Sludgeline | Slime surface too deep; pits not chamfered; mid too open. *Rated better than Lowtown:* no extra verticality, enough in it. |
| CTF-Tenement | Long sightlines; walkway climbable from one end; stairs cut off; knife edges at chamfered corners; flags sunk into the floor. |
| CTF-Derelict | Black strip at the bottom of carved stairs: a riser coplanar with its tunnel (coplanar-face lint); a map "like" another should reuse its props (`extract_assets`). |
| CTF-Lowtown | Three spawns in one view; a huge, tall room with one plain cube in it. Props copied from DOM-Condemned were removed from this file (no game content in the repo), so the checks run on the generated geometry only. |
| CTF-Slumgate | Fake stairs that still jittered, and a hole at the top of the middle stairs: semisolid steps under the invisible ramp, so the engine dropped the ramp (fake-ramp lint; `build_map` now traces the built BSP). A cube skybox whose corners showed, and a brick strip floating between two sky ceilings (sky-room and sky-step lints). Props copied from DOM-Condemned removed. |
| CTF-Cenote | The same block pile in almost every room; three wall bricks of one colour; busy small-tile textures; a red window in the blue base; no team colour on the walls (cover, room and enemy-colour checks). *Liked:* the best one-prompt map so far. |
| CTF-Cenote-v2 | A zone portal in the plane of a stair riser (portal check); jars in the running lane between two rooms (prop lint). The floor holes in the crypt corners only show in a build, so they are not in the expectations. *Liked:* much better than v1; the jars themselves. |
| CTF-Voltaic | The same three-high box stack in every room, two of them in doorway lanes (prop lint); slow pads (216 uu/s), one crowded by a crate and one missing its target; the red half's deck carved away by the core room (kicker and carved-away lints); a red screen in the blue base. |
| CTF-Voltaic-v2 | Two lifts per side to the same deck, flush and in the floor's texture; two pads side by side; a door 192 from a deck; a low wall closing the gap between the column and the room's wall (lints). The 45° wedge at the store room shows in the build report. |
| CTF-Cataract | Same base recipe, stripe of team colour and rectangular rooms as its sister maps (`compare_maps`, rectangular-room lint). A column stands in the lane of a wide gate. |
| CTF-Sluice | A 3,912 long view from the flag stand (flag-view check); drums and a tank in the crossing of two passages (prop lint). |
| CTF-Bergfried | The portal's exit faces a wall, on a side without a way out (portal-exit check). |
| CTF-Broodship-v2 | Generic: boxed stairs in an alien ship, small box rooms that only join two others (small-room lint), a bland middle of bare cuboids, a bland flag stand. |
| CTF-Longhaul-v2 | Feels a bit empty: needs geometry, not props (open-volume check). *Liked:* already more distinct than its sister maps. |
| CTF-Mastaba-v2 | Flag stand a bit better, but more of the same again (no check: look and room shapes). |
| CTF-Skyline, CTF-Stormrig, CTF-Whiteout | Ramps: a step at the foot, wedge blocks hanging in the air, feet too close to a wall (ramp checks). Stormrig also had a dead end behind the flag, fixed in the `pier` stand (no check). |
| CTF-Foxkeep | Step before the ramp; a bridge's square corner past the octagon's edge (jagged-edge lint). |
| CTF-Aerie | Bland walls in the middle (bare-wall lint); decks of different width overlapping (jagged-edge lint). |
| CTF-Coolant | Slime pits too large, deep and dark (pit lint); a door half covered by a lower ceiling (covered-opening lint). |
| CTF-Hullbreach | One blue, riveted texture family everywhere: hard on the eyes. The colour checks need a built map, so they are not in the expectations. |
| CTF-Blockhouse | Flag stand too open (flag-stand check). |
| CTF-Redgorge | A crate in the mouth of a tunnel, a spire over a stairwell (prop and passage lints). |

Two more generated maps, **CTF-Effluent** and **CTF-Skidrow**, are not in this set: they have no review of their own yet. With the maps above they were the "before" group when the look checks were calibrated (`research/look_pool.json`, GUIDE §9).

Built with stock UT99 textures only. New reviewed maps belong here too: add the project, record the expectations, and add a row.
