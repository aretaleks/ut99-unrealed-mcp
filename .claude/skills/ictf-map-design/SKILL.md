---
name: ictf-map-design
description: Design guide for UT99 InstaGib CTF (iCTF) maps built with the unrealed MCP server. Use whenever designing, generating, reviewing or improving a CTF/iCTF map, placing flags or spawns, or judging whether a layout will play well in competitive 5v5 InstaGib pugs and cups. Holds the community's design rules plus numeric targets measured from the community-liked map pool.
---

# iCTF map design

The maps are for **InstaGib CTF**: 5v5, 15-minute maps, NewCTF + IG+, overtime with a spawn delay, no cap limit
(PassionateGaming iCTF cup rules; the FragMath pug rotation). InstaGib is hitscan one-shot. Spawns, sightlines and
flag-room access matter more than anything else.

**Reference maps:** `UnrealEdMCP/research/fragmath_maps.json` lists the CTF maps the community plays 5v5 (FragMath). Take references from its `most_played` eight first.

Rules are tagged by where they come from:
- **[community]**: stated by an experienced iCTF player. These take priority.
- **[data]**: measured on the 18-map pool and correlated with player preference (FragMath, Season 15).
- **[suggestion]**: reasonable practice that hasn't been verified.

## Community rules

**Spawns**
- **[community]** Never put spawns in the flag room, or anywhere with direct line of sight to their own flag. Defenders who respawn on the flag cause 0-0 stalemates and overtime, which the community dislikes.
  - **[data]** Grudge is the only pool map that breaks this, with 6 spawns inside 1024uu of the flag. It is disliked and has the most rule violations.
- **[community]** Use forward spawns. They encourage grabbing the flag instead of falling back.
  - **[data]** Liked maps put spawns 30–40% of the way from their own flag to the enemy flag.
- **[community]** More spawn points are better, so a flag carrier doesn't get "spawned on".
  - **[data]** Spawn count is the strongest geometric predictor of preference (rank correlation +0.52). Aim for **8+ per team, ideally 9–10**, spread across several areas.
- **[community]** Spawn **facing** matters:
  - Never face a wall when spawning. Standing *next to* a wall is fine; only the view straight ahead counts.
  - Look toward the enemy base, along a path that leads there. If that's not possible, look perpendicular to it; odd angles are fine.
  - Never look back at your own flag.
  - **[data]** Pool (230 spawns, `research/spawn_orientation.json`):
    - no liked map has a spawn facing a wall closer than 256uu; the median free view straight ahead is 752uu;
    - 73% of spawns look down a walkable path toward the enemy flag, and only 3% look back;
    - 66% use 45° multiples.
  - `orient_spawns()` sets every facing from the actual layout. Run it after `mirror_map`, and again after moving spawns.
- **[suggestion]** (CTF-Complex) Never on or right beside a lift, on a kicker, under a plank or on a ramp. The spawn checks don't test this: look at the spot.
- **[community]** No direct line of sight between enemy spawns: it means instant spawn kills both ways. **[data]** Only 6.5% of pool spawns can see an enemy spawn. Fix by placement (move, or screen with cover); facing can't fix it.

**From the CTF-Tenement review** (a DOM map rebuilt as CTF):
- **[community]** Prefer **shorter sightlines**. Break long corridors and halls with turns, offsets, pillars or height changes every ~1000–1500uu. **[data]** Liked maps' sightline p90 has a median of 1200uu; Tenement had 1328.
- **[community]** **Raised walkways must be climbable from both ends.** A path you can only get onto from one end forces everyone coming from the other side into a detour. Add stairs, a ramp or a kicker at both ends, or every ~768uu along a long side. `map_metrics` lists one-end platforms with their element ids.
- **[community]** **Stairs must not be cut off.** Use `add_stairs(mode="subtract")` for stairwells: it carves one tunnel with a flat ceiling and puts solid steps in it. Don't build stairs from per-step carves: they leave jagged ceilings, and the flight disappears where it starts in an already open room.
- **[community]** **No knife edges.** A door or corridor cut into a chamfered or rounded corner leaves a wall wedge that tapers to an edge.
- **[community]** (CTF-Voltaic-v2) **Leave routes open and wide.** Don't close a gap between a column and a wall with a low wall. Keep 320+ in front of every doorway and 320+ on each side of a free-standing pillar. If a room is under ~900 wide, leave the pillar out.
- **[data]** (FragMath heatmaps, one match on each of the eight most-played maps) **The whole length of the map is fought over.** Flag rooms take 20–36% of the deaths and the middle third 21–45%. Every stretch between the flags needs routes and cover, not only the middle.
- **[community]** (CTF-Voltaic-v2) **No sharp wedges.** Don't let a corridor meet a room next to a large chamfer: keep the door off the chamfer or make the chamfer smaller.
  - Keep doors on the straight part of a wall (at least `corner_size` + 16 away from the corner: a cut that ends exactly at the door leaves a texture step).
  - Cut them square to the wall.
  - Or extend the carve over the whole corner.

  `build_map` and `map_metrics` report each one with the two brushes involved. **[data]** 15 of 18 pool maps have none.
- **[community]** (CTF-Lowtown) **No spawn clusters:** at most 2 same-team spawns in one view (within 1024uu). Three in one view means a flag carrier meets three defenders at once, and killing one gets you spawned on again. **[data]** Pool maps never have 4+, at most 3. Spread spawns over separate spots, around corners.
- **[community]** (CTF-Lowtown) **No big empty rooms and no placeholder cubes.**
  - A huge room, or a tall one, with a lone plain box in the middle plays and looks empty. Split it into rooms, lower the ceiling, add levels, pillars and cover clusters.
  - Shape cover: chamfer it, stack it with `add_stack` (shifted and turned, not centred), vary the heights, or use props (`add_asset`).
  - **[community]** (CTF-Cenote) **Don't put the same pile of blocks in every room.** Use `add_prop`: another kind per room (rubble, ruined wall, broken column, sarcophagus, altar, obelisk, urns; drums, tank, generator, console, barrier), different block counts, and some of it heaped in a corner instead of standing in the middle. `add_stack` at most twice per half.
  - **[community]** (CTF-Cenote-v2) **Keep props out of running lanes.** Nothing in front of or between doorways: use a corner no route cuts across, or the wall beside a pillar. `add_prop` refuses the 192uu in front of an opening. Jars are liked: `urns` (solid) in corners, `vases` (breakable, as on Iztac) on shelves and ledges.
  - **[data]** Plain lone boxes: 0 in 17 of 18 pool maps.
  - Sludgeline's mid (no extra verticality, enough in it) worked; Lowtown's 1536×1408×768 room with one cube didn't.
- **[community]** (CTF-Derelict) **No missing polygons.** A visible face of a solid brush lying in the same plane as a carve's face (e.g. a stair riser flush with the stairwell's open end) can lose its polygon: a black strip. Probe verification can't see this, so `build_map` lists "Coplanar faces": offset one of the brushes by at least 16uu, or extend the carve past it. `add_stairs` avoids it by itself.
- **[community]** (CTF-Derelict) **A map made like another reuses its assets**, not just its textures: pipes, neon signs, fire escapes, barrels, fans. Use `extract_assets` / `add_asset`.
- **[community]** **Flags stand on the floor.** `add_flag` places the FlagBase at floor + 64, as in the pool (median 65); at floor + 32 it sinks into the ground.

**Geometry**
- **[community]** Prefer open spaces to zig-zag or narrow corridors, but a map that's too large is also bad.
  - **[data]** Disliked maps have 43–53% "narrow spots"; liked maps have 16–32%.
- **[community]** Avoid too many levels or stories. Where elevation exists, players must be able to reach it quickly from any part of the map: ramps, stairs or kickers within a few hundred uu.
- **[community]** (CTF-Complex-ED2) **More routes don't fix a map that's already busy.** Two walkways, a bridge and extra passages made it chaotic, with too many ramps. Take a level away instead: one distinct middle, easy access everywhere, and side ways into the base that can't be seen from the middle.
- **[community]** Avoid very long straight lines of sight. Players don't like being sniped across the map. Break long axes with cover, bends, height changes and pillars.
- **[community]** **Players must never be able to shoot from base to base.** On CTF-Bastion you could look straight from the red flag room, through its door and the central corridor, into the blue flag room.
  - Never line up the flag-room door, the base gate, the midfield lane and the enemy gate on one axis.
  - Offset the doorways sideways, bend the central route, put a solid block or a height change in the middle, and enter the midfield from the side.
  - `map_metrics` tests every pair of spots within 1536uu of the two flags; there must be **zero** with line of sight.
  - **[data]** Every pool map keeps sightlines of 3000uu or more below 1%.
- **[community]** Flag rooms need many entrances. Otherwise a team that takes the lead can mass-defend too easily. Aim for 3 or more, and 4+ is better.
- **[community]** **Many entrances, but never a row of equal doors.** A square room with four or five identical, evenly spread doors that all lead to mid feels soulless and plays the same whichever you take. Write an exit table before drawing the flag room: for each exit its side, width, height, form, length and where it goes. No two rows alike.
  - **[data]** On 15 of 17 pool maps the widest exit is 1.7+ times the narrowest (median 2.6: Duku 2.6, Talya 3.3, Overflow 6.2), and on 13 of 16 they leave on 2+ floor heights (Iztac and Anfractuous 3). Cenote and Voltaic have five exits, all 320–391 wide. `map_metrics` warns about both.
  - Mix the forms: one wide opening (600+), a stair down, a way up to a balcony (lift, kicker, stair), a narrow side door (320), a drop or a portal. Leave one side closed rather than putting a door in every wall.
  - Not every exit goes to mid: let at least one lead through a side room or into another exit's route, so defenders have to read where an attacker comes from.
- **[community]** **Lopsided bases add variety** (Iztac, Talya, Anfractuous are often named as the best to play): left and right side of a base differ in height, length and kind of room, and `rotate180` keeps it fair. **[data]** Only 34–60% of the base floor on those three has a counterpart on the other side of the flag. It is a taste, not a rule: Klondike, Command and Overflow are 95%+ mirrored and just as liked, but their exits still differ.
- **[community]** (CTF-Byproduct]I[ remake) **No big open flag-room area.** One open space around the flag lets a few defenders cover every entrance at once (easy mass defence). Break it up with bridges, balconies or an upper deck crossing the base, and columns - the original's in-base bridges did this.
- **[community]** (CTF-Byproduct]I[ remake) Bridges and balconies that look into the midfield must not reopen base-to-base sight: screen their open side with glass (a see-through blocker, `add_window` behind a glass prop) and hang cover (a gantry) above head height across the mid axis.

**Skeleton: decide this first** (ten-map test)
- **[community]** The most-played maps each have a distinct skeleton, and **heights are a main part of it**: Iztac and Acrony are wildly different in height, and their flags stand well above the lowest level. New stands, textures and props on the same skeleton still feel like the same map.
- **[data]** (`research/skeletons.json`, 16 pool maps) The first ten test maps were mostly one skeleton: three side-by-side lanes (one low, one level, one high), a flat main floor, hardly any floor above another.

  | | Pool | First ten test maps |
  |---|---|---|
  | Flag above the lowest floor | 0 (Entropic) to 480 (Nuance99) | 96-288 |
  | Span of the floors | 288-896, median 448 | 160-448 |
  | Middle against the flag | -320 (Iztac) to +448 (Rune) | -224 to +96 |
  | Plan with a second floor above or below | 7-39%, median 20% | 0-3% on seven of ten |
  | Difference between two maps (`skeleton.distance`) | median 1.5 | median 1.0, Perihelion - Longhaul 0.3 |
- Run `skeleton_plan()` before drawing: eight ways to put a map together, the least used one first. Write down one height per room, then draw. Follow the numbers, never copy a map's plan.
- "Not too many stories" still holds: the levels differ in height between maps, they don't pile up. Every level needs a quick way up (stair, lift, kicker), and lower floors under decks need two ways out.
- **A long deck needs a bend at the flag**: a straight bridge from the flag to the middle gave a 4,400 view. Move the door sideways against the deck, or put a wall fin across the middle.

**Shape: from the Broodship-v2 / Longhaul-v2 / Mastaba-v2 reviews**
- **[community]** **Alien and futuristic maps: ramps by default.** Boxed stairs looked awkward and generic in an alien ship. A mix of ramps and stairs is fine on some maps; decide it per map. `add_stairs` makes ramps on `tech` and `alien` maps unless `style="stairs"`.
- **[community]** **DM-Deck16][ is the example for alien and futuristic maps.** **[data]** No stairs at all: ramps of 21-27 degrees. 20 of its 34 carves aren't boxes, 45-degree cuts everywhere, calm 256 px metal, long strip lights along the cut edges, slime at the bottom, two 288 x 288 x 16 see-through mesh lifts. Use its shapes and materials, not its plan. `new_map(theme="alien")` has organic textures (`Queen`) and glowing slits; `theme="tech"` with `UTtech2` textures comes closest to Deck16.
- **[community]** **No small box rooms that only join two others.** Join the neighbours directly, or bend one `add_tunnel` (`hex`, `vault`, `cut`) through. A room earns its place with its own plan, level or purpose. The lint lists them as "Pointless small rooms".
- **[community]** **Too open? Build structure, don't add props.** `add_mass`: `ribcage`, `claws`, `flare`, `blade`, `arch`, `bulkhead`, `tower`, `pylon`; also decks, raised floors with ramps, a lower ceiling over part of the room. **[data]** Floor with nothing within 256 and 384+ of air above: 1-10% on 15 of 16 pool maps (Command, outdoors, 26%), Longhaul-v2 14%.
- **[community]** **The middle and the flag stand carry the map's identity.** Neither may be a bare cuboid. Give each a shape seen nowhere else on the map, and other ones than on your last maps.
- **[community]** **Not a lift on every map, and bouncers more often.** 28 of 34 generated maps had lifts and only 4 had bouncers. **[data]** (`research/ways_up.json`) Of the 28 played maps, 15 have lifts, 17 bouncers, 5 neither (Command, Klondike, Rune). Decide the ways up per map: ramps, stairs, planks, drops, bouncers, portals; `new_map` says what your last maps had, and `add_lift` wants a `reason` when most of them had lifts.
- **[community]** **Lifts differ from map to map.** **[data]** Pool: 96 x 208 strips and 232 x 112 (Nuance99), 224 x 112 cut-cornered (Iztac), 192 x 80 planks (Overflow), 256 x 256 lattice frame with wood (Acrony), 384 x 320 (Grudge), 300 x 332 blocks 390 tall (Anfractuous). `add_lift(design="plate" | "grate" | "planks" | "octagon" | "piston")` takes the least used design by itself; choose the size yourself, not always a square.

**Layout structure** (from the review of the first generated map, CTF-Coldrush)
- **[community]** Never build the map as one big open area with objects placed inside it. **Carve a network of distinct spaces into solid rock.** Each room has its own walls and ceiling, and rooms join through wide openings. "Open" means wide rooms and wide connections, not one hall.
  - **[data]** Real maps have a ceiling close above most of the play space: at most 57% of the floor has more than 640uu of headroom. A single 1024uu hall scores about 80%. `map_metrics` checks this as "rooms, not one big hall".
- **[community]** (Redgorge) **Nothing stands in a passage or over a stairwell**: no crate in a tunnel mouth, no spire over the hole a stair comes up through. 256 stay free beside it. `add_prop` refuses it; `add_mass` warns.
- **[community]** (Coolant) **An opening is no higher than the rooms on both sides.** A 256 high door onto a room 96 high looks half bricked up.
- **[community]** No separate structures such as houses, huts or enterable buildings standing in the open, **especially near the flag rooms**. In a standoff the enemy flag carrier (EFC) hides inside them and returning the flag takes forever.
  - **[data]** Liked maps keep dead-end spots near the flags at 1–12%. Coldrush had 18.8%, with two houses beside each base. `map_metrics` checks this as "no hiding pockets near the flags".
- Use these for cover and height inside a room instead: pillars (semisolid), low walls, ledges and platforms **attached to room walls**, ramps, raised walkways along walls, pits. Avoid closed boxes that players can walk into, and one-door side rooms.
- A flag room is a real carved room, roughly 768–1280uu across with 384–640uu headroom, with 3–4+ wide entrances. It is **not** a slice of a big hall marked off with zone portals.
- **[community]** (PuTZe on CTF-Cenote) **Every flag room needs its own special feature.** Cenote's plays fine but is "too perfectly straight"; Rune, Acrony, Duku and Command have very distinct flag rooms. Decide on it before drawing the room, and write it in the layout spec.
  - **[data]** The flag's floor is never the whole room: 19–76% of the floor seen from the flag is on another level on the eight most-played maps (Duku 50%, Command 43%, Acrony 41%, Rune 19%), but 0–4% on Tenement, Lowtown, Cenote and Voltaic. `map_metrics` warns under 15%.
  - What they do: Duku, Iztac and Overflow put the flag on a stage above a lower floor; Command and Anfractuous have walkways round a lower one; Acrony has a platform between two pillars under huge curved beams; Nuance99 a round opening to the sky.
  - Use `add_flag_stage`: a pyramid, a terrace against a wall or a sunken court, with markers and a skylight. Or build a pit, a gallery or an upper walkway by hand. Add one landmark that exists nowhere else on the map.
  - Don't use the same feature on every map. A different height alone isn't a feature: combine level, shape, light and landmark.
- **[community]** (Ten-map test) **Vary the flag stand's design, not only its height.** A terrace up and a court down felt like the same stand. `add_flag_stand(room, design, facing)` builds six types: `walk` (Duku: raised walk round a lower floor), `ramp` (Nuance: the whole back half ramps up), `ledge` (Iztac, Anfractuous), `pier` (Talya: raised back, a walk leading forward beside a screen), `ruin` (Rune), `pillars` (Acrony). Call it right after the room and before its doors; it returns the floor height for each door. Never the same design as on the last maps.
- **[community]** (Ten-map test) **No long view from the flag stand.** Players dislike looking 3,900 down a lane from the flag (Sluice). Keep it under 2,300. **[data]** Pool: 1,192-2,696. Offset the door, bend the passage, or hang a force field in the opening (`add_force_field`, Klondike): players see it, and shots stop.
- **[community]** (Blockhouse) **The flag stand isn't wide open.** No 600 wide door straight in front of the flag with nothing between: a wall or pillar in front, a bend behind the door, or two narrower openings. **[data]** Open for 900+ over 10-76% of the front on 16 played maps, Blockhouse 88%, Hullbreach 95%.
- **[community]** (CTF-Caldera) **Cover the flag stand from the sides too.** On Command a team screen stands right in front of the flag and thick square pillars at its front corners, so nobody shoots the flag from the far doors. **[data]** Floor 1500-2400 away with a direct shot at the flag: at most 11% on the 18 most played maps (Command 0%), Caldera 14%. Build a screen 100-150 in front of the flag (posts, a wall 140+ high, the team's emblem) and pillars 200+ wide on the lines to the side doors.
- **[community]** (CTF-Caldera) **No open pits in the running space beside the flag stand.** Lava belongs behind the stand and beyond kerbs; a hole in the deck where defenders dodge is only annoying. Put cover there instead; pits that stay get a rail.
- **[suggestion]** (CTF-Glyph) **No dead corner under a flag balcony.** The space under a balcony in a room's corner is a hiding pocket near the flag: build the balcony solid down to the floor (Iztac), or give the space two ways out.
- **[community]** (Stormrig) **No dead end behind the flag**: a walk that ends at the back wall is a trap. Raise the back all the way to the wall, or give it a way out.
- **[community]** (Ten-map test) **Not every room is a rectangle.** At most half may be: `add_room(shape='L' | 'T' | 'cross' | 'octagon' | 'hexagon' | 'trapezoid' | 'apse' | 'round' | 'bent')`, or cut corners that take 6%+ of the floor.
- **[community]** (Ten-map test) **Break the standard recipe.** Four exits (level, up, down, side), floors at -192 / 0 / +192, 320-wide stairs and a solid block in the middle on every map is "same but different". Change the number of exits and levels, let exits merge, leave some middles open. Before finishing, run `compare_maps` with your last maps.
- A typical pool-like structure, per base: flag room → 2–3 base rooms or routes → midfield, which is 1–3 connected spaces rather than one arena. Total about 8–14 distinct spaces, with ceiling heights that vary per room.

**Ramps and stairs** (from the review of CTF-Motherlode)
- **[community]** (Review of the ten maps) **A ramp between two platforms is a slab**, exactly as thick as the platforms: flush with them on top and underneath, like a plank. Never a wedge or a block hanging in the air, never a block for a landing.
  - **A massive back is right only where the raised area is solid all the way down and nothing is below it.** `add_stairs(style="ramp")` decides that itself.
  - `add_walkway(points, width, thickness)` builds decks, ramps and landings as one slab: use it for every climb to a hollow deck and every climb in two flights. Give it the thickness of the decks it joins.
  - **No step at the foot.** The slope runs into the floor. **[data]** The foot is flush on nearly every pool ramp.
  - **Get onto a ramp straight, not from the side.** 256 free floor before the foot and beyond the top, no wall right beside the entrance, no trench. **[data]** Pool median 300-1000 in front. DM-Deck16][: slabs 12-16 thick in the air, 22-25 degrees.
- **[community]** (CTF-Complex) **A high climb in a small room: plank to crate, plank from the crate to the platform.** Narrow boards with gaps (wood or steel) keep it see-through and each flight under 30 degrees. One crate, both planks in one straight line, no turn on the crate; don't widen the room for it when it fits without.
- **[community]** (CTF-Complex) **A side passage hidden from the middle must not be closed in.** Wide door (400+), a window into the next room, cut corners, no wall that only makes a corridor. Hiding it completely isn't worth a boxed-in passage. The window is for looking and shooting, not for climbing: opening under 78 high, framed like the map's doors, no ramp or deck edge crossing the view.
- **[community]** (CTF-Complex-ED3) **New walls respect what they cross.** A pool, border strip or frame that a new wall cuts through looks broken: move it back so that it ends whole, with its border in between. A wall on a deck starts above the deck's edge trim. A frame that lost a piece is replaced, for example by a team banner.
- **[community]** (CTF-Complex) **An added wall doesn't end abruptly:** run it into the next wall, no slit to look or shoot through.
- **[community]** (Aerie, Foxkeep) **No jagged platform edges.** Decks that meet have the same width, or the narrower one runs into the middle of a straight edge. No square end on a diagonal edge with a corner hanging over: `add_walkway` and `add_bridge` push their ends in, and say when a corner still hangs out. Where a walkway meets a diagonal deck edge, make that edge exactly as long as the walkway is wide.
- **[community]** Main passages never have steep ramps. Use `add_ramp(route="main")`, which allows at most 30° and should be 20–28°.
  - **[data]** In the pool, 20–30° is the bulk of the sloped floor on main routes: Acrony 77%, Duku 52%, Iztac 70%, Grudge 85%.
- **[community]** Steep ramps (up to about 45°) are only for **bonus routes**: small dodgeable ramps or planks that reach a spot quickly, as in Duku. Use `add_ramp(route="bonus")`, keep them **narrow** (128–256; pool steep ramps are mostly 32–128), and never make them the only way up.
- **[community]** A ramp must never end in a wall. Leave **at least 256uu of flat landing** beyond the top, and an approach of the same depth at the bottom, so players can steer off the ramp. In a base, never make players climb to the very end of a ramp and bump the back wall before turning toward the flag.
- **[community]** Paths shouldn't be oversized. Main ramps are 256–448 wide; corridors 256–512, up to 640 for a main lane. A 512-wide side ramp is far too big.
- **[community]** Leave space around ramps. When a ramp climbs into an area with further ramps or exits, keep at least 192–256uu of clearance between ramp ends and walls.
- **[community]** **Every ramp must be reachable from below, bonus ramps included.** On Bastion, four middle ramps faced a wall at their low end and couldn't be used. The low end needs open floor in front of it: at least 256uu for main ramps, 128uu for bonus ramps.
- **[community]** **No huge ramps.** One big long, wide incline is a death trap: it's very easy to kill someone walking up it, so nobody takes that path.
  - **Split the climb into smaller ramps:** flights of 128–192uu rise or less, with flat landings of 256uu or more between them, ideally turning direction at each landing and offering cover.
  - **[data]** A single ramp in the pool usually climbs about 128uu (90th percentile 192, max 256–384). `add_ramp(route="main")` and `add_stairs` reject one incline over 192uu.
- **[community]** Elevation doesn't have to come from ramps. **Bouncers and portals** reach elevated paths quickly, as on Duku and Nuance99.
  - `add_kicker(x, y, floor_z, target)` makes a jump pad: the launch velocity is solved for UT gravity, so players land on `target`.
  - **[community]** (CTF-Voltaic) **A bouncer must be fast.** A slow, high arc makes the player an easy target. A pad that sets the speed throws at 450+ uu/s sideways with a low `apex` (32–64), so it stands about 450+ from its target for a rise of 192. Or use `keep_speed=True`, which only adds height. **[data]** Most pool kickers do that (Duku, Nuance99, Sprinta). Put the pad beside the running line with a wall behind it and no cover within 144, and aim it where the player goes on, for example into an upper passage.
  - **[community]** (CTF-Voltaic-v2) **Never two bouncers side by side.** Use one `keep_speed=True` pad between the ledges, so players choose the direction themselves (Duku).
  - **[community]** **Plan omnidirectional pads for dodging players.** Most players dodge onto a pad and keep 600 uu/s (running is 400), so they fly half as far again. Nothing may be in the way at either speed: ceiling, beams, door frames, far wall. Line the pad up with the opening it serves; `add_kicker(keep_speed=True)` checks both speeds and names the `apex` values that work. **[data]** On Duku, Nuance99, Talya and BrokenLimits no such pad hits a ceiling at either speed (Sprinta's sometimes do).
  - **[community]** (CTF-Voltaic-v2) **One lift per purpose.** Two lifts to the same ledge look cluttered. Lifts may stand close when they do different jobs: Nuance99's centre lifts are for lift jumps to a much higher level (`add_lift(jump_to=...)`).
  - **[community]** **A lift must look like a lift** (Nuance99, Iztac, Acrony): a framed platform in its own texture, raised a little. **[data]** Nearly all of theirs are tucked into a corner, bay or shaft, 8–24 from the walls on two or three sides.
  - **[community]** **Some bouncers throw at a target, some only throw up.** **[data]** Of 8 pool maps with bouncers, 5 only throw up (Duku, Nuance99, Sprinta, BrokenLimits, PryXon), 2 only at a target (Overflow, Talya), Entropic both; 20 of 21 generated maps only threw at a target. Vary it from map to map.
  - **[community]** **Pads differ from map to map and fit the place.** Leave `pad` out: `add_kicker` takes the least used of 20 designs for the kind of place (`place` = futuristic, alien, industrial, city, ancient, castle, cave). Pads with a target point at it, the others are round, so players see what a pad does.
  - **[community]** **A bouncer must look like a bouncer.** A square block reads as cover or a step, not a jump pad. **[data]** None of the 197 kickers on 21 community maps sits on a block. Pads are thin (4–8uu; pedestals up to 29), round, octagonal or framed, 96–160 wide, with a glowing (unlit), marked or team-coloured centre and usually a coloured light just above. `add_kicker(pad=...)` builds these designs:
    - `"ring"` (by name only, like the next three; Duku, Entropic): an octagon plate with a recessed glowing centre;
    - `"disc"` (Inca, Spirit, Sprinta): a thin round glowing disc;
    - `"pedestal"` (SpiritRedux, Overflow): a 24-high octagon with an octagonal pad graphic on top;
    - `"inset"` (w00t, ]STORM[): a square glowing inlay just below the floor.
  - **[community]** **Fit the centre texture to the pad.** World-aligned pad textures show a random, wrongly scaled slice and look off (user, on the first generated pads). **[data]** The community pads with a marked centre (Overflow, Spirit, SpiritRedux, TurboB1, Naos) all show one tile across the centre, with the texture's middle on the pad's middle; only the rims stay world-aligned. `add_kicker` fits the centre that way. Pick a centre texture that is one finished image (a pad graphic, round light, target or carved disc: `ArenaTex.RING`, `SkyCity.Light.LiteBotm`, `Mine.Switch.Ring`, `Atropos.Lights.sqAb`, `Ancient.Deco.az-3a`, `Ancient.Deco.DCRL`), not a tiling surface or a striped panel. Ancient and castle maps get the carved discs by default.
  - Give the centre a texture that stands out from the floor (`center_texture`), keep the light (`light_hue`), and use the same design for every kicker on the map so players learn it. On tech or industrial maps, a steam or smoke column (`beam_texture="HubEffects.Steam1"`) makes it visible from afar (PryXon, NIXLE).
  - **[community]** **Portals (`add_teleporter`): on some maps only, where they fit, and scarce.** They take you somewhere very near, mostly to another height, and never stand next to each other, because players then can't tell which leads where. Overflow is the best example (played most), then BrokenLimits.
    - **[data]** Only 3 of 18 pool maps have any. All are one-way and lead **up**, by 88–534, with the exit 111–670 away sideways. Overflow has one per base: a niche under the balcony that puts you on the bridge right above it, facing midfield. BrokenLimits and Mesmerize have two per base, 1300+ apart.
    - All three mark the entry with the same spinning swirl and hum; `add_teleporter` adds them (a bare Teleporter is invisible). It refuses exits over 800 away, height changes under 80 and portals within 768 of each other.
    - **[community]** The entry stands **against a wall, never loose in a room**. **[data]** All 10 pool entries are 36–80 from the nearest wall, most in a niche or corner. The tool refuses others. Give it its own niche (`add_alcove`) or doorway off the running line. Use one instead of a lift or kicker to a level, not as well as one.
  - **[community]** (Bergfried) **A portal's exit looks along a way out**, never at a wall or into a dead end. Leave out `yaw`: `add_teleporter` and `orient_spawns` choose it. `map_metrics` fails the others.
  - Use them for upper walkways, flank shortcuts and getting back up after a drop. Keep 128uu or more free around arrival spots. The walk model counts both, so levels reached only by kickers or portals still connect.
- **[community]** For a nicer look, use **"fake stairs"** (as on Duku's sides): visible steps with an invisible ramp over them, so movement is as smooth as a ramp. `add_stairs` does this by default (`fake_ramp=True`). It adds an invisible semisolid wedge through the step edges, `PolyFlags=33` (Invisible + Semisolid), exactly as Duku does, over **solid add steps** (also as on Duku). Duku's are 27°, which is steps 16 high by 32 deep.
  - **[community]** (CTF-Slumgate) **The ramp must really be there.** A semisolid ramp over *semisolid* steps is dropped from the BSP: players walk the steps (step-up view jitter) and top steps can turn into holes. `add_stairs` builds solid steps under the ramp; don't change them to semisolid. After the build, `build_map` traces the built BSP and reports any ramp or step that isn't where the project puts it.
  - Prefer fake stairs over bare wedges for main-route height changes in base and indoor areas. Keep plain ramps for outdoor, cave or industrial looks, and steep narrow ramps for bonus routes.
  - The same rules apply: 30° or less, 256–448 wide, 256uu of landing at both ends.
- **[community]** (Ten-map test) **Not stairs everywhere.** Mix `add_stairs(style='ramp')`, `add_tunnel` (Nuance: cut, vaulted or leaning walls, bends) and `add_planks` (Duku, Rankin: narrow boards to dodge up). Planks are only a shortcut, never the main way up.

**Lighting**
- **[community]** Generated maps come out too dark. **[data]** Pool maps have 6–58 lights per million uu² of walkable floor, median about 15. Motherlode had 1.3.
- Aim for **12–15 lights per M uu²**. For an 18M uu² map that's about 220–270 lights.
  - Spread them evenly: every room, corridor, ramp and stair, with no dark corners. Brightness 150–220, radius 16–32, so there are many small lights rather than a few big ones.
  - Add zone ambient light (`ambient_brightness` 8–20) as a floor.
  - **[community]** (CTF-Complex) Moving or removing a lit wall part takes its light along: measure that room again, and fill dark spots with a visible lamp of the map's own kind, not with a bare light.
- Lighting is cheap to add with `batch`: place a grid of lights along every space.

**Complexity**: the layout must not be too simple.
- **[community]** A grid of rectangular boxes with a straight flag-to-flag axis is too simple. Aim for the complexity of the reference concept below:
  - 20–40 distinct carved spaces in total;
  - angled walls and chamfered corners (`add_prism`);
  - passages that bend;
  - 3 or more lanes across the midfield **at different heights** (main floor, an upper bridge or overpass, a lower tunnel);
  - per base: a flag room, 2 flank rooms and an upper level with gentle access.
- **Reference concept** ("Cyberia Station", an AI-generated top-down sketch the user liked visually). **Keep:**
  - the elongated, chamfered hexagonal outline;
  - each base with a central flag-room approach plus north and south flank routes;
  - midfield crossed by a north passage, a south passage, a central overpass and a lower tunnel;
  - many short stairs and ramps linking the levels;
  - wide main lanes, narrower flanks.

  **Don't copy:**
  - its straight east-west axis from base to base, which is cross-map sniping (bend it or block it with an elevation change);
  - "sniper perches" overlooking long lines;
  - pickup spots (irrelevant in InstaGib);
  - any flag room with fewer than 3 entrances.

**Visual variety and shape**
- **[community]** Chamfered edges feel better than purely rectangular geometry; the Cyberia concept's outline is an example. Round some spots where it fits, as in Duku's stair area and Command's inner corridor corners. Variance gives a more natural look.
  - `add_room(corner="chamfer"|"round", corner_size=128–384)` builds a room with cut or rounded corners as one convex brush.
  - `add_arc_corridor(...)` builds curved corridors and rounded corridor corners.
  - **[data]** Command's corners use about 15° segments, roughly 6 per quarter turn; that is the arc tool's default. Duku's rounded areas are octagons (45°); use `add_cylinder` with 8–16 sides.
  - Mix the shapes: square rooms, chamfered rooms, a rounded corner or arc passage per base, angled walls via `add_prism`. Don't round everything.
- **[community]** **Entrance frames.** Frame the important entrances (flag-room doors, base gates, the main mid passages) to fit the map's style, as Duku, Iztac and BrokenLimits do. Not every opening: frames mark the routes that matter.
  - `add_door_frame(center, floor_z, width, height, facing, wall_thickness, style)` carves the doorway through a wall and lines it with a frame that stands out from both wall faces. It builds semisolid mitred pieces with no texture seams.
  - Pick the style by theme. Ancient, castle or Egyptian maps (Duku, Iztac, Rune): `"chamfer"` or `"round"` (an arch), thickness 32–48, stone or wood. Tech or industrial maps: `"square"`, thickness 16–24, metal trim.
  - **[community]** **Give the frame its own texture.** Most community frames use a texture different from the wall around them, so the frame reads as a frame (user). `add_door_frame` does this by default: pale carved stone (`Ancient.Base.STONTSTC`) on ancient maps, dark plated metal (`Metalmys.MysMetl2`) on others, never the wall's own texture. Set `texture` to match the map's palette, or to the wall's texture for a frame cut into the wall.
  - Frames narrow the opening by 2 × thickness. Keep main-route openings at least 192 wide and 160 high clear (the tool reports the clear size). Keep `depth` (how far it stands out) at 16 or less, so players strafing along the wall don't snag.
  - Doorways between two rooms: leave a solid wall between the rooms and let the frame carve the hole (`carve=True`). A corridor mouth already carved: `carve=False` with the corridor's width and height, `protrude` toward the room.
  - Add frames after the rooms: a later carve cuts the parts that stand out.
- **[community]** **Dress every room; bare boxes look bland and artificial** (user, on the generated maps). What makes the liked maps look good is built structure, not more props. Do this after all carves, frames, stairs and platforms.
  - `dress_room(ids, walls, ceiling, fixtures)` adds layered walls, a structured ceiling and lights with a visible source. **[data]** Every pool map has more relief than every generated map had (0.059+ against 0.051 at most).
  - **Vary it per room**: another ceiling (`beams`, `grid`, `coffers`, `truss`), other wall parts, other fixtures. The flag room and mid get the richest treatment; leave some side rooms calm. The same dressing everywhere looks generated again.
  - **[community]** **Shape the walls first** (user: rooms feel generic). A room must not be one rectangle with four equal chamfers and flat walls. **[data]** In the pool, 0.36–0.76 of the wall pieces are set back from a neighbour (generated: 0.16–0.49), usually 32–64 deep and 64–160 wide.
    - `add_room(corners={"ne": 256, "sw": 64, "se": 0})`: uneven corners. Join two or three carves for L- and T-shaped rooms.
    - `add_alcove` for a half-octagon, round or box bay: a flag stand, window, kicker or stair foot. Mouth at least 1.5 × the depth.
    - `shape_walls(ids, pattern)` after doors, stairs and platforms, **before** `dress_room`: another pattern in every room, and leave some walls flat.
    - `dress_room(walls=[... "batter" | "corbel" | "cant"])`: leaning base, stepped or sloped wall top.
  - **[community]** **Tie the walls to the ceiling** (user: Overflow, Acrony, Cybrosis][, Grudge, BrokenLimits). `join_ceiling(ids, kind)` after `shape_walls`, before `dress_room`: `frames` (Overflow: pier, knee and beam across), `braces` (BrokenLimits, Acrony: slanted struts), `attic` (Grudge: the upper wall slopes in, with rafters), `jetty` (Grudge, Cybrosis][: the upper wall hangs forward on brackets).
    - **[data]** On played maps these pieces reach 72-256 into the room (median 160); on ten generated maps 24-72. 13%+ of the wall has one 96+ deep on 16 of 19 played maps, on one of ten generated ones.
    - Another kind per big room, in the flag room and the middle first; leave some rooms without. `attic` and `jetty` cover whole walls, `frames` and `braces` only single spots. Fit the material: wood or plaster in castles, plates in tech. Give a jetty another texture than the wall below it: in the same one, the pattern steps at the room's corners.
  - **[community]** **Detail follows the map's style** (user). Industrial and tech: metal beams, pipes, electronics, vents, synthetic light. Temple and castle: torches, braziers, heavy blocks, carved stone, timber, stained glass. Set the theme in `new_map`; the tools then refuse what doesn't fit. `add_wall_panel` has the fitting panels for each style.
  - **[community]** (CTF-Cenote) **Give every area its own wall material**, so players know where they are: plaster, red brick, mossy rock, teal brick, sandstone. Three different bricks of the same yellow-grey don't count. Give stair tunnels the walls of the room they belong to (`add_stairs(wall_texture=...)`).
  - **[community]** (CTF-Cenote) **Tiny repeating, mesh-like textures are hard on the eyes.** Fine on trims and small landmarks, not on walls, columns and floors. **[data]** High-contrast textures that repeat every 128 px or less fill 0–23% of the view on the pool (median 2%); Cenote had 37%. Large surfaces: calm or 256 px textures. CTF-Anfractuous is the reference (`NaliCast.Wall.CasFLOR`, `NaliCast.Floor.nCob4`).
  - **[community]** (Hullbreach) **Not one colour all over.** Everything blue and riveted is monotone and tires the eyes. Put a contrasting material (warm metal, concrete, wood, stone) on about a third of the surfaces, light areas in different colours, and keep walls and floors calm: panels and rivets only on trims. The look checks measure it ("colours vary", "surfaces are calm").
  - **[community]** (Aerie) **No long bare walls, least of all in the middle.** From 640 of flat wall on, something must stand out or go in: `dress_room(walls=['buttresses', 'panels', ...])`, `shape_walls`, `add_mass`, a balcony.
  - **[community]** (CTF-Cenote) **Team colour belongs on the walls too, not only in the light.** Pass `team=0` to `shape_walls` (coloured bay backs), `dress_room` (belt, emblems) and `add_wall_panel` in the base. Never use a red or blue picture that has no counterpart: it stays red in the blue base. `mirror_map` warns about those.
  - Pick 3–5 of these per map, to fit the theme:
    - `add_pipe` near ceilings, from wall to wall (Closer);
    - `add_ribs` in passages (Anvil);
    - `add_bridge` plus `add_lift` or `add_kicker` for a readable high route (Acrony, Nuance99). Each must lead somewhere useful;
    - `add_grate_floor`, and `add_window(glass=True, frame=16)` between rooms (Anvil);
    - `add_low_platform` for small height changes that never get in the way (Anvil);
    - ancient maps: `fixtures="torch"`, `add_broken_bricks` (2–4 per base), one `add_relief` such as `skull` or `fangs` on a central pillar or over the flag (Iztac);
    - tech maps: `fixtures="diamond"` or `"strip"`, glowing `add_relief` (Nuance99).
  - Set the theme's texture roles first: `new_map(theme="tech" | "industrial" | "ancient" | "alien")`, single roles with `set_map_info(theme_textures={...})`.
- **[community]** **Team-coloured bases.** The blue base has slightly blue light and some blue textures, the red base the same in red; players see at a glance whose base they are in. **[data]** 16 of 18 pool maps do this in light or textures; 9 of 10 generated maps didn't.
  - Before `mirror_map`: `tint_base(0)`, `dress_room([flag room, rooms next to it], team=0)`, and `add_team_emblem` at the base entrances. `mirror_map` swaps lights, ambience and textures to blue.
  - Keep it slight (`saturation` 120–170) and let mid stay neutral.
- **[community]** (Ten-map test) **Not the same red stripe on every wall.** Each map carries its team colour in another place: `new_map(accent='plinth' | 'pillars' | 'wainscot' | 'cornice' | 'bays' | 'banners' | 'lights' | 'belt')`. Left out, the tool picks one the last maps didn't use. Give the map its own `theme_textures` too; door frames use them.
- **[community]** (Ten-map test) **Other props than last time.** Loose bricks, altars, sarcophagi and drums came back on every map. `add_prop` now has 24 more kinds and `add_wall_prop` hangs shields, chains, jar shelves, gauges or cables; the result says when a kind was on recent maps. `add_broken_bricks` puts no rubble below unless asked.
- **[community]** **Hand-placed props, not generated ones.** Stacks don't always have two levels, and a top box doesn't sit exactly centred and square on the one below (Klondike's middle crates, Rune's bricks, CTF-November's boxes).
  - `add_stack(center, floor_z, count, size | sizes, max_offset, max_rotation, seed)` piles 1–5 boxes. Each rests fully on the one below, shifted and turned a little.
  - Vary the piles. Mix 1, 2 and 3 high, same-size boxes and big-under-small, and different seeds. A cluster is a few stacks and singles side by side.
  - Style: neat or tech storage `max_offset=0.05, max_rotation=0–5`; stored crates `0.15, 15` (default); messy or ruined (bricks, rubble) `0.3, 35`. A single turned box or brick is `count=1`.
  - Cover rules still apply: no hiding pockets near flags, and keep stacks from blocking routes.
- **[community]** For flair, add a skybox with a moving sky texture. **Another sky than on the last maps** (user: the sky looks very similar most of the time).
  - `add_skybox(design="night" | "day" | "overcast" | "dusk" | "red" | "storm" | "space" | "mars" | "islands" | "city")` builds a finished sky: moon or sun, a ridge at the horizon, planets, floating rocks or a skyline. Without a design it takes the fitting one your latest maps used least. `turn` moves the moon, planets or towers to where the openings look. Light outdoor areas in the hue it returns.
  - **[data]** (`research/skies.json`, 16 newest pool maps) No two themes look alike: flat cloudy sky with a moon and rock ridge (Duku, BrokenLimits), fog, rain clouds and ridge (Klondike), birds and a flare (Rune), stars with Earth and nebulas (PryXon), a skyline of lit towers (Sprinta), a castle in a valley (Anfractuous), six custom pictures on a cube (Iztac, Grudge, Entropic, Nuance99). Command, Overflow, Talya and Rankin have no sky room: not every map needs one.
  - `add_skybox(texture, pan="u")` builds a sealed, unlit, panning sky room above the map with a SkyZoneInfo. Textures: `GenFluid.sky.Ntskyt` (Duku), `SkyBox.Effects.NCld`, `SkyBox.lnd1`–`lnd4`, `SkyBox.Effects.nebula`, `GenFluid.cloud1`.
  - **[community]** (CTF-Slumgate) **Only the sky ceiling may show, never the sky room's shape.** A cube skybox shows its edges and corners overhead. **[data]** Duku's sky room is 3840 × 3072 × 384 with the camera 18uu above its floor. `add_skybox` builds a flat room (default 6144 × 6144 × 384, walls within ~6° of the horizon). Keep `tex_scale=1` for 128px sky textures (a tile spans ~20° overhead, like Duku); `clouds="GenFluid.Sky.Skytst7"` adds a translucent panning layer for depth (Slumgate: NCld + Skytst7, confirmed in-game). Duku also rings the camera with masked landscape cards (`SkyBox.2nd.Lnd2_x`) to hide the horizon.
  - **[community]** (CTF-Slumgate) **No steps between sky ceilings.** Where two outdoor areas with sky ceilings at different heights meet, the taller one's wall above the lower sky looks like a floating zero-thickness wall. `build_map` covers each such strip with a thin sky-faced block and reports it ("sky_steps_covered"). Better still, give touching outdoor areas the same sky height.
  - Then open spaces to it with `sky=["ceiling"]` (or `"walls"`) on `add_box`/`add_room`. Those faces become `FakeBackdrop`, as in Duku, Rune and Anfractuous.
  - Sky ceilings suit courtyards and outdoor midfields. They still block players, so the room keeps its normal height rules.
- **[community]** Lava, slime and water don't have to be reachable; they can just be **visible**: beyond the playable area, seen through cut-outs or windows (Anfractuous).
  - `add_window(min, max)` cuts the opening and fills it with an invisible semisolid blocker (`PolyFlags=33`, as Anfractuous does).
  - Carve the vista area behind it separately, add its hazard pit or sky, and keep it unreachable.

**Fluids** (community rules)
- **[community]** **Fluids you see and hear but can't reach add a special touch**: lava or slime bubbling under a hatched floor or inside a wall, or a waterfall as in Rune's bases. Not on every map, only where the style allows; then 1–3 spots, and different ones from the last map.
  - Lava maps: `add_lake` fills the floor of a cave (vista behind kerbs, 128+ below the walks), `add_liquid_fall` lets lava pour into it: two or three falls of different width side by side, not one wide sheet.
  - `add_grate_floor(liquid="lava" | "slime" | "water")`: under a mesh floor (Overflow has dripping water under one). `add_liquid_wall`: running down inside a wall behind bars. `add_fountain`: Rune's thin stream from a wall spout into a low basin; add `add_relief(design="skull")` above and a shallow `add_puddle` channel. It also works as the flag room's landmark.
  - Lava and water suit temples and mines; slime suits industrial and tech maps. Keep lava's orange away from the blue flag.
  - **[data]** 7 of 18 pool maps have looping fluid sounds: Command's slime (`aslime2`, on 56 lights), Anfractuous' bubbling lava, Rune's stream and drips. The tools and `add_hazard_pit` place the sound themselves. It is an ambient loop, not a splash, so it gives no one away.
- **Water:** there are no splash sounds; the community decided this because splashes are sound cues. Water zones from the MCP are silent (`EntrySound`/`ExitSound`/`EntryActor`/`ExitActor` = None).
  - No main route ever requires going underwater. Walkable water is at most a below-knee puddle, as in Rune: `add_puddle` makes a recess of 24uu or less with a translucent panning water sheet and **no water zone** at all. That's what Rune does, and it guarantees no sounds and no swimming.
  - Deeper water is vista only.
- **Lava and slime:** if accessible, they are **never needed to traverse any route**. They act only as **punishers** for falling off floors, bridges or ledges, or for a misdodge: under bridges, beside elevated walkways, below gaps (Command, Acrony; EternalCave is a geometrically bad example of the same idea).
  - **They are always deadly, with no possibility of escape, but preferably not instant.** **[community]** Players prefer damage over time, as on Command. Vary it per map.
    - **[data]** Command's slime uses the class default of 40 damage per second, about 2.5 s to die from full health. Acrony's slime uses 300/s, about 0.3 s.
    - `add_hazard_pit` defaults to damage over time. Set `damage_per_sec` between 40 and 300 for variety. `instant_kill=True` is available but not the default.
  - Lava and slime are **swimmable water zones** (`bWaterZone=True` in UT). You can swim in them but must never be able to get out. **[community]** On Command the ground is too high above the fluid, or a railing blocks the way. In `add_hazard_pit`, the drop to the fluid surface plus the railing height must be at least 128uu, for example `drop=128` (the default), or `drop=64, railing=64`. The railing is a thin semisolid rim wall.
  - **[community]** (Coolant) **Pits players can fall into are small, shallow and bright.** Open pieces up to about 256 x 448, the rest under hatched steel floor; the fluid 128 down, not 192; lights in its own colour inside. `add_hazard_pit` does all three (`cover="auto"`). Big lakes only as `vista=True`, out of reach.
  - Keep pit walls sheer, with no ledges inside.
  - **Fall-out kill areas** with no fluid (`type="kill"`) kill instantly, like Klondike's `VacuumZone`s "Outside" (space) and "Fan" (fan shafts).
  - **[data]** Klondike has no lava or slime, and none of its kill zones is on a route. Engine probes found that 133 of 135 walkable spots inside them are one-way falls below the walkways, with no way back to a flag.
  - Edges you can fall off, where the fall leads into a kill area, are a valid alternative to lava pits as punishers.
  - `map_metrics` treats hazard pits (and water deeper than 24uu) as impassable. The flags must connect, and every spawn must reach both flags, without crossing them.
  - Give hazard surfaces a panning texture (`surface_texture="GenFluid.lava.Lava2"`, `surface_pan="v"`, as Anfractuous pans its lava).

**Captures**
- **[data]** Disliked maps (Achromatic, Mesmerize) turn 18% of grabs into caps, while liked maps (Klondike, Rune, Anfractuous) turn 8–10% into caps. Players want lots of flag fighting with hard-won caps, not cheap caps. Long, exposed return routes and many entrances to defend help with this.

## Numeric targets from liked maps

The liked maps are Klondike, Command, Duku, Iztac, Anfractuous, Nuance99, Rune and Acrony. `map_metrics` checks a
map against these numbers.

| Metric | Target | Liked median |
|---|---|---|
| Flag-to-flag straight distance | 4,900–6,600uu | 5,900 |
| Flag-to-flag walking route | 5,400–7,400uu | 6,500 |
| Walkable floor area | 13,000–24,000 k-uu² | 18,300 |
| Height range of floors | 450–1,250uu | 860 |
| Floor levels | ≤ 3 | 3 |
| Typical local width (corridor width) | ≥ 450uu | 504 |
| Narrow spots (< 384uu wide) | ≤ 35% | 31% |
| Sightline median / 90th percentile | 340–610 / 1,050–1,700uu | 384 / 1,200 |
| Sightlines ≥ 3000uu | ≤ 1%, 99th percentile ≤ 3,100uu | 0.1%, 2,120 |
| Walk to change level (median) | ≤ 600uu | 430 |
| Floor with > 640uu headroom | ≤ 60%, median headroom ≤ 768uu | about 25%, 384uu |
| Dead-end spots within 2560uu of a flag | ≤ 12% | about 7.5% |
| Flag-area entrances (ring at 1024uu) | ≥ 3 per flag | 3.5 |
| Closest spawn to own flag (walk) | ≥ 1,100uu | 1,535 |
| Spawn forwardness | 0.30–0.40 | 0.33 |
| Spawns | 8+ per team | 15 total |

Scale reference: player collision radius 17uu, height 78uu; step-up 24uu; jump about 64uu; corridors under 256uu
feel narrow in InstaGib.

## Building a map with the unrealed MCP

1. Run `new_map("CTF-<Name>", gametype="ctf", default_texture=...)`. Pick a texture set first with `list_texture_packages` / `list_textures`.
2. **Build only the red half** (for example x < 0), then mirror it. **[community]** The bases should resemble each other; they don't need to be exact mirror images. Build the red half with:
   - the flag room, with 3–4+ entrances that arrive from different directions and heights, with an exit table (side, width, height, form, where it leads), no two alike;
   - the base area, connecting into a shared midfield. Carve every space as its own `add_box` (`csg="subtract"`), `add_prism` or `add_corridor`, with its own ceiling height. **Never start with one subtract box covering the whole map**;
   - `add_flag(team=0, ...)`, then `add_flag_stage(...)` or another feature that makes this flag room distinct;
   - 9–10 red spawns: forward, outside the flag room, out of the flag's line of sight, and spread across 3 or more areas;
   - lights, and zones with portals: name the zones for stats ("Red Flag Room", "Red Base", "Mid") and seal each zone with portals (`add_corridor(portal=True)` or `add_zone_portal`).
   - last, the look: `dress_room` per room, ribs, pipes and landmarks, then `tint_base(0)` (see "Visual variety and shape").
3. Build the shared midfield centred on the mirror plane, and dress it too. Rooms there that the other half's tunnels lead into are shaped and dressed after `mirror_map`, or wall bays end up where those tunnels arrive. Elements sitting on the plane aren't duplicated.
4. Run `mirror_map("mirror_x", center=[0,0,0])`. This swaps flags, spawn teams and Red/Blue zone names. Use `rotate180` if the layout should be point-symmetric.
   Then run `orient_spawns()`, so every spawn looks along an attacking path and none faces a wall.
   Mirror once. Pieces centred on the plane (mid rooms, kiosks, kickers, the mid zone) and copies that already exist are skipped. Add props with **text** (signs, scrolling panels) per side *after* mirroring, so they read correctly on both sides; text-free props (windows, barrels, lamps) can be mirrored with `mirror_map(ids=[...])`.
5. Check the layout:
   - `preview` (top / front / side): look for long straight axes and dead ends.
   - `analyze_map`: zoning must show exactly one zone actor per sealed region.
6. `build_map`: verifies against the engine and auto-fixes zone bleeding and BSP errors. Tell the user about any fixes it applied.
   **The map is ready only when the report starts with `"ready": true`.** Otherwise fix what `NOT READY` lists and build again; never hand over a map with a BSP fault.
   Its report includes a texture summary. A generated map must have **0 seams and 0 corner steps**; if not, run `check_textures` for locations and element ids.
   Problems inside prefabs copied with `add_asset` keep the source author's alignment; they are listed separately (`from_copied_assets`) and don't count against the target.
   **Look at it:** `render_view()` (contact sheet), then single views of the flag room, mid and a side room, next to the same kind of view of a reference map (`path=...`). Fix bare or repetitive rooms and the look checks that warn.
7. `map_metrics(detail=True)`: fix every FAIL and as many WARNs as reasonable, then rebuild and re-check.

**How to fix each check:**

| Check | Fix |
|---|---|
| Spawns in the flag room or in sight of the flag | Move them forward, around corners, into side areas. |
| Spawns facing a wall / looking back / no attacking path in view | `orient_spawns()` |
| Spawn clusters (3+ in one view) | Move spawns apart or around corners; keep at most one team-mate spawn in view. |
| Plain placeholder blocks | Chamfer them, replace them with `add_stack` piles (offset, turned, 1–3 high), vary heights, build from several pieces, or use a prop. |
| Same cover in every room | Replace `add_stack` piles with different `add_prop` kinds; move some into corners. |
| Slow kicker / misses its target / cover crowds it (lint) | Move the pad further from its target, lower `apex`, or `keep_speed=True`; aim past walls and beams; clear 144 round it. |
| Doubled lift or kicker / invisible lift (lint) | Keep one per purpose, or one `keep_speed` pad between two ledges; rebuild the lift with `add_lift` in a corner or bay. |
| Pad fails for running or dodging players (lint) | Use an `apex` the tool names, line the pad up with the opening, or make the ledge deeper. |
| Cramped opening / closed route (lint) | Move the wall or deck 320+ from the door; remove the low wall. Check afterwards that no base-to-base sightline opened. |
| Sharp corner / narrow gap (build report) | Smaller chamfer or shifted door; widen the gap to 256+ or close it. |
| Solid carved away (lint) | A later carve removed it: build decks and pillars after the room they stand in, or `reorder_elements`. |
| Rooms look alike / textures hard on the eyes | One wall material per area; 256 px or low-contrast textures on large surfaces. |
| Enemy colours in a base | `add_wall_panel(kind='stained_glass', team=0)` or a texture with a red / blue pair; one-colour pictures only in the middle. |
| Big empty rooms | Split the room, lower the ceiling, add a level, pillars or 3+ cover pieces covering ≥ 8% of the floor. |
| Knife edges between carves | Move the door onto the straight wall span, or widen the carve so it removes the whole wedge. |
| Raised walkway climbable from one end | Add stairs, a ramp or a kicker at the other end (or mid-way along a long side). |
| Sightlines too long (p90 > ~1200) | Bend or offset long corridors, add pillars or height changes along long axes. |
| Flags not standing on the floor | Re-place with `add_flag` (floor + 64). |
| Spawns seeing enemy spawns | Move them, or put cover (a semisolid block or pillar) between them; then `orient_spawns()`. |
| Not open enough / too many narrow spots | Widen corridors to 384–512+; replace zig-zags with rooms joined by wide openings. |
| Cross-map sightlines | Offset corridors (don't line up doorways), add pillars or cover, add height changes on long axes. |
| Too many stories / elevation far away | Merge levels; add ramps or kickers at several points around raised areas. |
| Too few flag-room entrances | Add side and upper entrances; avoid a single chokepoint corridor. |
| Long view from the flag stand | Offset or bend the way out, or `add_force_field` in the opening. |
| Portal exit faces a wall or dead end | `orient_spawns()`; if it stays, move the exit. |
| Rectangular rooms (lint) | `add_room(shape=...)`, bigger uneven `corners`. |
| `SKELETON: built alike` (`compare_maps`), floors not above each other, heights too even | Another skeleton from `skeleton_plan`: raise or sink the flag, lift or drop the middle, lay lanes over each other. Not fixable with dressing. |
| Open volume isn't shaped / a room feels empty | `add_mass` (2-4 pieces of one or two kinds), a deck, a raised floor with ramps, a lower ceiling over part of it. Not props. |
| Pointless small rooms (lint) | Remove the box: join the neighbours, or one bent `add_tunnel`; else give it a plan, level or purpose. |
| Maps look alike (`compare_maps`) | Another flag stand, accent, room shapes, prop kinds, exits and middle. |
| Flag room on one level / looks generic | `add_flag_stage` (another shape and landmark than on the last map), a pit, or walkways round the room. |
| Flag room with equal doors | Widen one exit to 600+, narrow a side door to 320, take one up or down a level, close one wall, send one through a side room. |
| Portals confusing, too many, or leading far away | One per base, up to the level right above, 768+ apart; otherwise a lift or kicker. |
| Size or flag distance out of range | Scale the midfield first; it's usually where the size comes from. |
| One big hall | Split it into separate carved rooms with their own lower ceilings, joined by 384–640uu openings; delete the hall brush. |
| Bases can see each other | Offset or turn the flag-room doors and base gates, add a solid central block or a level change, bend the mid lane. |
| Huge ramp | Split it into 128–192uu flights with 256uu landings that change direction, or replace it with `add_kicker` / `add_teleporter`. |
| Step at a ramp / floating wedge / massive ramp / block landing (lint) | Remove it and use `add_walkway` (deck to deck, landings) or `add_stairs(style="ramp")` (floor to deck or ledge). |
| Jagged platform edges (lint) | Same width for decks that meet, or run the narrower one into the middle of a straight edge; extend it until both corners are inside. |
| Passage blocked (lint) | Move the piece off the opening or stairwell. |
| Covered opening (lint) | Lower the door to the lower room's ceiling, or raise that ceiling. |
| Look: walls don't reach into the room at the top | `join_ceiling` in the big rooms, `attic` or `jetty` along at least some walls. |
| Bare walls (lint) | `join_ceiling`, `dress_room(walls=['buttresses', 'panels'])`, `shape_walls`, `add_mass`, a balcony. |
| Hazard pit too large, deep or dark (lint) | Rebuild it with `add_hazard_pit` (covers, `drop=128`, lights). |
| Flag stand not covered from afar | A screen right in front of the flag, thick pillars on the lines to the side doors. |
| Flag stand wide open | A wall or pillar before the flag, a bend behind the door, two narrower openings. |
| Colours don't vary / surfaces not calm | A contrasting material on a third of the surfaces, other light colours, plain 256 px textures on walls and floors. |
| Ramp not reachable from below | Leave 256uu (main) or 128uu (bonus) of open floor in front of its low end, or turn it along the wall. |
| Steep main ramp | Lengthen it to 30° or less (length ≥ 1.73 × height), or make it a narrow `route="bonus"` ramp next to a gentle main path. |
| Ramp runs into a wall | Move or shorten it so 256uu of flat floor remains beyond the top and before the bottom, or turn it 90° along the wall. |
| Not enough light | Add lights until there are ≥ 12 per M uu² of floor, evenly, including corridors and ramps. |
| Texture seams or corner steps (`check_textures`) | Usually a manual `tex_scale` that isn't a power of two, or mixed scales on touching faces. Use 0.5, 1, 2 or 4, the same value for neighbours. Rooms with the same brick on floors 192 apart: give both the same anchor, `update_element(id, {"wall_base": z})`. A door that ends in the plane of the room's side wall: move it 16+ in. |
| Fake-stairs ramp missing from the built BSP / stair step is a hole (build problems) | Make the steps under the ramp `csg="add"` (`update_element`, or rebuild the flight with `add_stairs`) and build again. |
| Look: relief too low, ceilings flat, few textures | `dress_room` with different ceilings and wall parts per room, `add_ribs`, `add_pipe`, door frames. |
| Look: walls flat, no bays and jogs | `shape_walls` with different patterns, `add_alcove`, uneven `corners`, `batter` / `corbel` / `cant`. |
| Invisible solid (build problems) | A closed `nonsolid` brush near semisolid detail: make it semisolid, or an actor. |
| Look: bases carry no team colour | `tint_base(team)`, `dress_room(team=…)`, `add_team_emblem`. |
| Hole in the built BSP (build problems) | `build_map` first rebuilds the detail there last or first. If the hole stays, move or remove the brush the message names, or put its corners on a 4–8uu grid. No wall bay on a large diagonal corner. Hand-made tapered solids: scale both outlines by the same factor in x and y, or the sides aren't flat. A hand-made ramp must not end in a knife edge exactly on the floor: let the slope run on 16 below it (`add_stairs(style="ramp")`, `add_walkway` and `add_planks` do). |
| Piece not drawn / sheet lacks a piece (`NOT READY`) | An invisible step or blocker crosses a water or glass sheet: end it at least 4 below or before the sheet. |
| Black hole / surface without a texture / solid without collision (`NOT READY`) | Black holes are repaired by `build_map`, or with `repair_bsp` after a rebuild in UnrealEd. Texture: full `Package.Group.Name` of an existing package. Collision: move or re-order the brush at that spot. |
| Zone portal in the plane of a visible face (build problems) | `build_map` moves it when it can. Otherwise put the portal in the middle of the opening, away from steps and walls. |
| Prop in the way (lint) | Move it to a corner no route crosses, or beside the door. |
| Same sky as other maps (`compare_maps`) | `add_skybox` with another `design`, or no sky at all. |
| Sky room too tall (lint) | Remove the old skybox brush and sky zone, then `add_skybox` again. |
| Hiding pockets near the flags | Remove houses and enterable boxes; give side rooms two or more exits, or open them into the main route. |

You can also study any existing map with `analyze_existing_map("<path or name>.unr")`, for example to compare a
draft against Klondike.

## Editing an existing map (patch mode)

Use this to fix or change a map someone else made, instead of rebuilding it from scratch.

1. Run `open_existing_map("<map>", new_name="<map>-<suffix>")`. Pick a new version suffix (e.g. `-RE1`); the original is never modified. Read the baseline:
   - If it reports a **WARNING**, the map doesn't survive an unmodified headless rebuild. Tell the user before editing.
   - If it notes **special BSP settings**, those are used automatically.
2. Find what to change with `list_actors(near=[x,y,z], radius=...)` or `list_actors(cls="PlayerStart")`, and look with `preview` (it zooms to your edits).
3. Make the edits:
   - Change original actors with `remove_actors`, `move_actors` or `set_actor_properties`.
   - Add new geometry and actors with the normal tools.
   - Leave `texture` empty on new brushes so they inherit the original's textures and alignment.
4. Check with `map_metrics` (the whole patched map against the community rules) and `check_textures` (only problems the edit adds).
5. Run `build_map`: it verifies first.
   - It stops if the edit changes zones elsewhere, merges zones (a leak, e.g. carving through a thin outer wall), or doesn't build as designed.
   - Fix the cause rather than passing `accept_issues=True`.
6. Tell the user what changed, plus the verification result: probes, zone check against the author's build, and new texture problems.

## Limits of the measurements

- The walk model includes kickers (with air control), teleporters, jump pads and lifts. It doesn't model dodge-jumps or trick jumps. Odd geometry, such as Command's base entrances, can make route metrics uncomputable.
- The numbers come from 17–18 maps, so treat them as **guardrails, not a formula**.
  - Passing every check doesn't make a map fun. Preference also reflects familiarity and flow that metrics don't capture.
  - When the data and a [community] rule disagree, follow the community rule.
- Research data: `UnrealEdMCP/research/`. `reference_ranges.json` is what the checks use. `pool_metrics.json` and `pool_joined.json` hold the per-map numbers and preference. `fragmath_*` files hold the source stats.
