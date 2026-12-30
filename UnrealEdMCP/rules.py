"""
iCTF design rules: community rules from experienced players plus numeric targets from the
community-liked pool maps (research/reference_ranges.json, built from FragMath preference data
and geometry measured on the competitive map versions).
"""
from __future__ import annotations

import json
from pathlib import Path

REF = json.loads((Path(__file__).resolve().parent / "research" / "reference_ranges.json").read_text())["metrics"]


def _rng(key):
    r = REF[key]
    return r["liked_min"], r["liked_max"], r["liked_median"]


def evaluate(m: dict) -> list[dict]:
    """Return checks: {check, status PASS/WARN/FAIL, value, target, why}."""
    out = []

    def add(check, ok, value, target, why, fail=False):
        out.append({"check": check, "status": "PASS" if ok else ("FAIL" if fail else "WARN"),
                    "value": value, "target": target, "why": why})

    if m.get("error"):
        return [{"check": "metrics", "status": "FAIL", "value": m["error"], "target": "", "why": ""}]
    add("flags connected", bool(m.get("flag_reachable")), m.get("flag_reachable"), True,
        "a carrier must be able to walk/kick/lift from one flag to the other WITHOUT crossing lava, slime or deep water "
        "(hazards are punishers, never part of a route)", fail=True)
    unreach = [d["id"] for d in m.get("spawn_details", []) if d.get("unreachable")]
    add("every spawn reaches both flags", not unreach, f"{len(unreach)} unreachable {unreach[:8]}", 0,
        "spawns cut off by hazards / missing links are useless", fail=bool(unreach))
    # --- spawns (community rule)
    det = m.get("spawn_details", [])
    near = [d["id"] for d in det if d.get("to_own_flag", 1e9) < 1024]
    add("no spawns in the flag room", not near, f"{len(near)} spawn(s) within 1024uu walk of own flag {near}",
        "0 (liked maps: closest spawn 1170-1970uu from own flag)",
        "flag-room spawns let defenders respawn on the flag -> 0-0 stalemates and overtime", fail=True)
    los_close = [d["id"] for d in det if d.get("sees_own_flag") and d.get("to_own_flag", 1e9) < 1500]
    add("no spawns with line of sight to own flag", not los_close, f"{len(los_close)} {los_close}", 0,
        "same stalemate problem: instant defence of the flag from spawn")
    # --- spawn orientation (community rule; pool: research/spawn_orientation.json)
    face = [d for d in det if "view_ahead" in d]
    if face:
        wall = [d["id"] for d in face if d["view_ahead"] < 256]
        add("spawns don't face a wall", not wall, f"{len(wall)} spawn(s) look at a wall < 256uu away {wall}",
            "0 (liked maps: none; pool p10 446uu, median 752uu straight ahead)",
            "spawning nose-to-wall wastes the first second of life; being NEXT to a wall is fine - only the view "
            "straight ahead counts (fix: orient_spawns)", fail=True)
        back = [d["id"] for d in face if d.get("attack_progress") is not None and d["attack_progress"] <= -0.3]
        add("spawns don't look back toward their own base", not back, f"{len(back)} {back}",
            "0 (pool: 3% of spawns)", "spawns should look toward the enemy base or, if not possible, perpendicular - "
            "never back toward their own flag (fix: orient_spawns)")
        att = sum(1 for d in face if (d.get("attack_progress") or -9) >= 0.3)
        share = att / len(face)
        add("spawns look along an attacking path", share >= 0.5, f"{att}/{len(face)} ({share:.0%})",
            ">= 50% (pool 73%; liked maps 29-100%)",
            "looking down a path that leads toward the enemy (any attacking route, also odd angles) gets players "
            "moving; measured as walk-distance gained toward the enemy flag along the view (fix: orient_spawns)")
        seen = [d["id"] for d in face if d.get("sees_enemy_spawns")]
        add("no line of sight to enemy spawns", not seen, f"{len(seen)} spawn(s) see enemy spawns {seen}",
            "0 (pool: 6.5% of spawns; Grudge, Overflow, Nuance99 4 each)",
            "spawning in sight of enemy spawns means instant spawn kills both ways - move or screen them", fail=True)
    # --- CTF-Lowtown review
    sv = m.get("max_spawns_in_one_view")
    if sv is not None:
        g = m.get("spawn_view_groups", [])
        add("no spawn clusters", sv <= 2,
            f"up to {sv} same-team spawns in one view {[x.get('actors') or x['ids'] for x in g[:3]]}",
            "<= 2 (pool max 3 - Acrony, Command, Duku, Iztac - never 4+)",
            "3 spawns in one view = a flag carrier meets 3 defenders at once, and killing one gets you spawned on "
            "again: spread spawns so each sees at most one team-mate's spawn within 1024uu", fail=sv >= 4)
    pb = m.get("plain_blocks")
    if pb is not None:
        add("no plain placeholder blocks", pb == 0,
            f"{pb} {[(b['id'], b['size']) for b in m.get('plain_block_list', [])[:4]]}",
            "0 (17 of 18 pool maps)",
            "a lone untextured-looking box standing in the open reads as a placeholder - shape it (chamfer, bevel, "
            "stack, vary heights), build it from several pieces, or use a prop (add_asset)")
    bo = m.get("big_open_rooms")
    if bo is not None:
        add("no big empty rooms", bo == 0,
            f"{bo} {[(r['id'], r['size'], r['pieces_inside']) for r in m.get('big_open_room_list', [])[:4]]}",
            "0 rooms >= 1.5M uu^2 (or >= 0.8M uu^2 and >= 640 tall) with < 3 pieces of cover or < 8% of the floor covered",
            "one huge (or tall) room with a lone block in it plays and looks empty - split it into rooms, lower the "
            "ceiling, add levels, pillars and cover clusters (Sludgeline's mid worked; Lowtown's didn't)")
    # --- CTF-Tenement review
    gaps = m.get("flag_floor_gap") or []
    bad_g = [g for g in gaps if g is not None and not (48 <= g <= 96)]
    if gaps:
        add("flags stand on the floor", not bad_g, f"FlagBase {gaps} uu above the floor",
            "48-96 (pool median 65: a FlagBase stands on the floor at floor + 64)",
            "a FlagBase placed lower sinks into the ground, higher floats (fix: add_flag uses floor_z + 64)",
            fail=any(g is not None and g < 48 for g in bad_g))
    ke = m.get("knife_edges")
    if ke is not None:
        add("no knife edges between carves", ke == 0,
            f"{ke} {[(s['at'], s['angle_deg'], s['brushes']) for s in m.get('knife_edge_spots', [])[:4]]}",
            "0 (15 of 18 pool maps have none)",
            "a door or corridor cut into a chamfered / rounded corner leaves a wall wedge that tapers to an edge - "
            "looks broken and snags players. Keep doors on straight wall spans, cut them square to the wall, or extend "
            "the carve over the whole corner")
    fl = m.get("flag_room_other_level")
    if fl:
        add("flag rooms have more than one level", min(fl) >= 0.15, f"{[f'{v:.0%}' for v in fl]} of the floor seen from the flag is 32+ higher or lower",
            ">= 15% (the eight most-played maps 19-76%; pool: 14 of 18)",
            "one flat floor from wall to wall looks generic (CTF-Cenote). Give the flag room its own feature: add_flag_stage "
            "(stepped pyramid, sunken court or terrace), a pit, or walkways round it, and a landmark nobody else on the map has")
    ot = m.get("open_tall_pct")
    if ot is not None:
        add("open volume is shaped", ot <= 12, f"{ot}% of the floor has nothing within 256 and 384+ of air above {m.get('open_tall_spots', [])[:4]}",
            "<= 12% (15 of 16 pool maps 1-10%; Command, outdoors, 26%)",
            "a big room that feels empty (CTF-Longhaul-v2) needs structure, not props: add_mass (ribs, columns, arches, truss towers, hanging "
            "bulkheads), a deck, a raised floor with ramps, a lower ceiling over part of it")
    sk = m.get("skeleton")
    if sk:
        add("floors above each other", sk["floors above each other"] >= 0.07, f"{sk['floors above each other']:.0%} of the plan has a second floor above or below",
            ">= 7% (all 16 pool maps, median 20%; seven of the first ten test maps 0-3%)",
            "side-by-side lanes on their own floors make maps feel alike and flat. Let lanes cross above each other: a bridge or gallery over a room, "
            "a passage under it, a deck round a hall (skeleton_plan)")
        add("heights differ over the map", sk["height span"] >= 384, f"{sk['height span']} (flag {sk['flag above lowest floor']} above the lowest floor, mid "
            f"{(sk['heights (10/50/90 %)']['mid'] or [0, 0, 0])[1]:+} against the flag)",
            "384+ (15 of 16 pool maps, up to 896; Iztac's and Nuance99's flag stands 450-480 above the lowest floor)",
            "one main floor with a step up and a step down is the generated look: choose a height plan before drawing (skeleton_plan)")
    pe = m.get("portal_exits")
    if pe:
        blind = [q for q in pe if q["view_ahead"] < 256 or q["progress"] is None or q["progress"] < 0.3]
        add("portal exits look along a way out", not blind, f"{len(blind)} of {len(pe)} don't {[(q['id'], q['yaw'], q['view_ahead'], q['progress']) for q in blind]}",
            "all: 256+ of view and a route to one of the flags ahead", "coming out of a portal in front of a wall or into a blind end costs the "
            "player their speed and orientation (CTF-Bergfried): orient_spawns() turns portal exits too", fail=True)
    fv = m.get("flag_view")
    if fv:
        add("no long view from the flag stand", max(fv) <= 2300,
            f"{fv} free at eye height {[(q['from'], q['yaw']) for q in m.get('flag_view_list', []) if q['length'] > 2300]}", "<= 2300 (pool 1192-2696, median 1950)",
            "players dislike being shot at on the flag from across the map (CTF-Sluice 3900): offset the doors, bend the route, or put "
            "a force field in the door (add_force_field, as in Klondike)", fail=max(fv) > 2800)
    fo = m.get("flag_open")
    if fo:
        add("flag stand isn't wide open", max(fo) <= 0.8, f"{[f'{v:.0%}' for v in fo]} of the front of the stand is open for 900+",
            "<= 80% (16 played maps 10-76%; Blockhouse 88% and Hullbreach 95% felt too open)",
            "a wall or pillar in front of the flag, a bend behind the wide door, or two narrower openings beside each other instead of one")
    fs = [v["1500-2400"] for v in m.get("flag_seen") or [] if v["1500-2400"] is not None]
    if fs:
        near = [v["1000-1500"] for v in m["flag_seen"]]
        add("flag stand is covered from afar", max(fs) <= 0.12, f"{[f'{v:.0%}' for v in fs]} of the floor 1500-2400 away sees the flag (1000-1500: {near})",
            "<= 12% (24 of 28 played maps, the 18 most played at most 11%; Command 0%)",
            "direct shots at the flag from the far doors (CTF-Caldera): a wall or team screen right in front of the stand and thick pillars at its "
            "front corners, as on Command")
    xw = [v for v in m.get("flag_exit_width_ratio") or [] if v]
    if xw:
        add("flag-room exits differ in width", min(xw) >= 1.7,
            f"widest / narrowest {min(xw)}: {[sorted(e['width'] for e in q) for q in m.get('flag_exit_list', [])]}",
            ">= 1.7 (15 of 17 pool maps with several exits, median 2.6; CTF-Cenote and CTF-Voltaic 1.2)",
            "a square room with equal doors feels generic (community). One wide opening (600+), ordinary ones and one narrow side door "
            "(320), spread unevenly, each with its own shape")
    xl = [v for v in m.get("flag_exit_levels") or [] if v]
    if xl:
        add("flag-room exits leave on different heights", min(xl) >= 2,
            f"{[[(e['floor'], e['width']) for e in q] for q in m.get('flag_exit_list', [])]} (floor against the flag's, width)",
            "2+ floor heights, 48+ apart (13 of 16 pool maps with several exits; Iztac and Anfractuous 3)",
            "like doors on one floor play alike (community). Make each way out different: one down a wide stair, one up to a "
            "balcony or by lift, a narrow side door into another room; vary width and length, and don't send all of them straight to mid")
    oe = m.get("one_end_platforms")
    if oe is not None:
        add("raised walkways climbable from both ends", oe == 0,
            f"{oe} {[(p['id'], p['group'], p['worst_at'], p['worst_walk_up']) for p in m.get('one_end_platform_list', [])[:4]]}",
            "0 (community rule; pool: Rune, Duku, PryXon 0, Nuance99 9)",
            "a raised path with stairs / a ramp at one end only forces everyone coming from the other side into a "
            "detour - add access at both ends (or every ~768uu along a long side), or a kicker")
    p90 = m.get("sightline_p90")
    if p90 is not None:
        add("prefer shorter sightlines", p90 <= 1216, f"p90 {p90}uu, median {m.get('sightline_median')}uu",
            "p90 <= ~1200uu (liked maps' median; range 1056-1712)",
            "community preference: shorter sightlines - break long corridors and halls with turns, offsets, pillars "
            "or height changes every ~1000-1500uu")
    tot = m.get("spawns", 0)
    per = m.get("spawns_per_team", [0, 0])
    add("enough spawn points", min(per) >= 8, f"{tot} total, per team {per}", ">= 8 per team (liked maps 12-16 total; more is better)",
        "more spawns spread out = carriers don't get 'spawned on'; strongest geometric predictor of preference")
    fw = m.get("spawn_forwardness")
    if fw is not None:
        add("spawns placed forward", 0.30 <= fw <= 0.42, fw, "0.30-0.40 (0 = at own flag, 0.5 = midfield)",
            "forward spawns push players to attack/grab instead of falling back")
    # --- geometry (community rules + liked ranges)
    lo, hi, med = _rng("corridor_width_median")
    v = m.get("corridor_width_median")
    add("open, not corridor-like", v is not None and v >= 450, v, f">= 450uu typical local width (liked median {med:.0f})",
        "players prefer open spaces to narrow zig-zag corridors")
    v = m.get("narrow_spots_pct")
    add("few narrow spots", v is not None and v <= 35, f"{v}%", "<= 35% of spots narrower than 384uu (liked median 31%, disliked maps 43-53%)",
        "narrow, zig-zag paths are disliked")
    lo, hi, med = _rng("walk_area_kuu2")
    v = m.get("walk_area_kuu2")
    add("map size", v is not None and 13000 <= v <= 24000, f"{v} k-uu2", "13,000-24,000 k-uu2 walkable floor",
        "open but not too large for 5v5")
    v = m.get("flag_dist_straight")
    add("flag distance", v is not None and 4900 <= v <= 6600, v, "4,900-6,600uu straight (liked median 5,900)", "liked-map range")
    v = m.get("long_sightlines_pct")
    add("no cross-map sniping lines", v is not None and v <= 1.0 and m.get("sightline_p99", 0) <= 3100,
        f"{v}% of sightlines >= 3000uu, p99 {m.get('sightline_p99')}uu", "<= 1% and p99 <= 3100uu",
        "being sniped across the map is disliked; break long lines with cover/angles")
    v, med = m.get("headroom_over_640_pct"), m.get("headroom_median")
    add("rooms, not one big hall", v is not None and v <= 60 and (med or 0) <= 768,
        f"{v}% of floor has > 640uu headroom (median headroom {med}uu)",
        "<= 60% and median <= 768uu (pool max 57% / 768; a single open hall scores ~80% / 1024)",
        "a big open area with objects placed inside it is a no-go: carve a network of distinct rooms and passages",
        fail=v is not None and v > 70)
    v = m.get("dead_end_pct_near_flags")
    add("no hiding pockets near the flags", v is not None and v <= 12,
        f"{v}% of spots within 2560uu of a flag are dead ends {m.get('dead_end_examples', [])[:3]}",
        "<= 12% (liked maps 1-12%; houses/small rooms with one door push it up)",
        "enterable houses / one-door nooks near a base let the enemy flag carrier hide -> returns take forever",
        fail=v is not None and v > 18)
    v, dark = m.get("lights_per_Muu2"), m.get("dark_floor_pct")
    if v is not None:
        add("enough light", v >= 5.5,
            f"{v} lights per M uu2 of floor (estimated dark floor {dark}%, median light {m.get('light_median')})",
            ">= 5.5 lights per M uu2 of walkable floor, aim ~12-15 (pool 6-58, median ~15); spread them so no area is dark",
            "players must be visible in InstaGib; generated maps tend to be far too dark",
            fail=v < 4)
    if "ramp_issues" in m:
        iss = m["ramp_issues"]
        add("ramps: gentle on main routes, landings before walls", not iss, iss[:8] if iss else "ok",
            "main ramps <= 30 deg & <= 512 wide; steep only on narrow bonus routes; >= 256uu landing before walls",
            "steep main ramps and ramps that end in a wall break movement flow", fail=len(iss) >= 4)
    if m.get("ramp_shapes") is not None:
        sh = m["ramp_shapes"]
        add("ramps are slabs, flush with floor and platforms", not sh, sh[:8] if sh else "ok",
            "no step at the foot, no wedge or block hanging in the air; a solid back only under an area that is solid all the way down",
            "add_walkway (deck to deck, landings), add_stairs(style='ramp')", fail=any(not q.startswith("Step") for q in sh))
    v = m.get("base_to_base_los_pairs")
    if v is not None:
        add("no shooting from base to base", v == 0,
            f"{v} red/blue spot pairs within 1536uu of the flags can see each other {m.get('base_to_base_los_examples', [])[:2]}",
            "0 - bases must never see each other",
            "being able to shoot across from base to base is a no-go; offset doorways / bend the central axis / "
            "add elevation changes so no straight line connects the bases", fail=v > 0)
    v = m.get("floor_levels")
    add("not too many stories", v is not None and v <= 3, v, "<= 3 floor levels (liked median 3)",
        "too many levels/stories are not preferred")
    v = m.get("level_change_walk_median")
    add("elevation quickly reachable", v is not None and v <= 600, f"{v}uu", "<= 600uu median walk to change level (liked median ~430)",
        "if elevation exists it must be accessible quickly from anywhere")
    ent = (m.get("flag_entrances") or {}).get("1024")
    if ent:
        add("flag room has many entrances", min(ent) >= 3, ent, ">= 3 distinct entrances per flag area (4+ better)",
            "few entrances make mass defence too easy for the leading team")
    return out


def look_checks(m: dict) -> list[dict]:
    """How rich a built map looks (render3d.look), against the 18 pool maps (research/look_pool.json). WARN only:
    looks are taste, but every generated map the user called bland is below every pool map in relief."""
    if m.get("error"):
        return [{"check": "look", "status": "WARN", "value": m["error"], "target": "", "why": ""}]
    out = []

    def add(check, ok, value, target, fix):
        out.append({"check": check, "status": "PASS" if ok else "WARN", "value": value, "target": target, "fix": fix})
    add("relief: walls and ceilings are broken up", m["relief"] >= 0.058, m["relief"],
        ">= 0.058, aim ~0.08 (pool 0.059-0.12; bland generated maps 0.030-0.051)",
        "dress_room, add_ribs, add_pipe, door frames; build structure, not more props")
    wl = m.get("walls") or {}
    if wl.get("profile") is not None:
        add("walls aren't flat from floor to ceiling", wl["profile"] >= 0.08, wl["profile"],
            ">= 0.08 of the wall length moves 20+uu in or out with height, aim ~0.15 (pool 0.08-0.41; generated 0.02-0.08)",
            "shape_walls (bays, arches, niches, band), dress_room(walls=['batter' | 'corbel' | 'cant'])")
        add("walls have bays and jogs", wl["offset"] >= 0.4, wl["offset"],
            ">= 0.4 of the wall pieces set back from a neighbour (17 of 18 pool maps, median 0.62; generated 0.16-0.49)",
            "shape_walls, add_alcove, uneven corners (add_room(corners={...})), rooms joined from several carves")
    if (m.get("tops") or {}).get("deep") is not None:
        add("walls reach into the room at the top", m["tops"]["deep"] >= 0.13, m["tops"]["deep"],
            ">= 0.13 of the wall has a piece 96+ deep under the ceiling (16 of 19 played maps, median 0.24; nine of ten generated maps 0.01-0.12)",
            "join_ceiling(kind='attic' | 'jetty') along walls, 'frames' and 'braces' in between; trims of 16-48 don't count")
    if m.get("ceiling_flat") is not None:
        add("ceilings have structure", m["ceiling_flat"] <= 0.75, m["ceiling_flat"],
            "<= 0.75 of the visible ceiling in one plane (pool median 0.60, one map above 0.75; generated 0.75-0.91)",
            "dress_room(ceiling='beams' | 'grid' | 'coffers' | 'truss'), vary it per room; vary room heights")
    add("texture variety", m["textures_per_view"] >= 4.2, m["textures_per_view"],
        ">= 4.2 textures per view (pool 4.2-7.2, median ~5.6; generated 3.2-5.8)",
        "separate textures for base, wall, trim, beams, floor and ceiling (theme roles)")
    if m.get("harsh") is not None:
        add("textures are easy on the eyes", m["harsh"] <= 0.25, m["harsh"],
            "<= 0.25 of the view in high-contrast textures that repeat every 128 px or less (pool 0-0.23, median 0.02; CTF-Cenote, called hard on the eyes, 0.37)",
            "large surfaces in calm or 256 px textures; glyph, mesh and small-brick textures only on trims and landmarks")
    if m.get("tones") is not None:
        add("colours vary", m["tones"] >= 11, m["tones"],
            ">= 11: spread of brightness and colour within and between views (16 played maps 12.3-39; CTF-Hullbreach, one blue all over, 9.4)",
            "one contrasting material (warm metal, concrete, wood, stone) on a third of the surfaces, another light colour per area, darker floors than walls")
        add("surfaces are calm", m["pattern"] <= 0.32, m["pattern"],
            "<= 0.32 average pattern contrast in a view (16 played maps 0.13-0.31; Hullbreach 0.35)",
            "plain 256 px textures on walls and floors; panels, grids and rivets only on trims")
    tc = m.get("team_colours")
    if tc and "enemy_colours" in tc:
        add("no enemy colours in a base", not tc["enemy_colours"], tc["enemy_colours"], "no clearly blue texture near the red flag or red one near the blue flag",
            "textures with a red / blue pair (detail.TEAM_PAIRS), add_wall_panel(team=...), or move the picture to the middle")
    if tc:
        add("bases carry their team colour", tc["light"] >= 0.2 or tc["textures"] >= 0.025, tc,
            "light >= 0.2 or textures >= 0.025, aim for both (red minus blue near the flags; 16 of 18 pool maps pass, "
            "median light 0.42; 9 of 10 generated maps were at 0-0.1)",
            "tint_base(team) for the lights, dress_room(team=...) and add_team_emblem for red / blue accents")
    add("coloured light", m["coloured_lights"] >= 0.43, m["coloured_lights"],
        ">= 0.43 of the lights tinted (pool 0.43-1.0, median ~0.93)",
        "warm / cold light per area, team tint in the bases (team=0/1)")
    return out


def room_checks(m: dict) -> list[dict]:
    """Can players tell the rooms apart? From the map model (detail.room_looks). User rule (CTF-Cenote review), WARN only."""
    out = []
    if m["rooms"] >= 4:
        out.append({"check": "rooms can be told apart by their walls", "status": "PASS" if m["alike"] <= 0.5 else "WARN",
                    "value": {k: m[k] for k in ("alike", "groups")}, "target": "<= 0.5 of the room pairs with walls of nearly the same colour",
                    "fix": "another wall material per area (plaster, red brick, mossy rock, pale blocks), not three bricks of one colour"})
    n, top = sum(m["props"].values()), max(m["props"].items(), key=lambda q: q[1], default=("", 0))
    if n >= 3:
        out.append({"check": "cover differs from room to room", "status": "PASS" if top[1] <= max(2, 0.4 * n) else "WARN", "value": m["props"],
                    "target": "no kind of cover more than twice per half (or over 40 % of it)",
                    "fix": "add_prop with other kinds, other block counts, some in corners instead of the middle"})
    return out


def summary(checks: list[dict]) -> str:
    f = sum(c["status"] == "FAIL" for c in checks)
    w = sum(c["status"] == "WARN" for c in checks)
    p = sum(c["status"] == "PASS" for c in checks)
    return f"{p} pass, {w} warn, {f} fail"
