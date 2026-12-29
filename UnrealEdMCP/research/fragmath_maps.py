"""Reads the CTF maps the community plays 5v5 from FragMath into fragmath_maps.json (about 30 s, one request at a time).

    python research/fragmath_maps.py

The site's map filter names every map; the season pages (?season=<id>) count the iCTF matches per map. A map without a
single 5v5 match (the small 1v1 maps) goes to "left_out"."""
import collections
import datetime
import html
import json
import pathlib
import re
import time
import urllib.request

SITE = "https://fragmath.ut.banko.gg"


def get(path):
    time.sleep(0.5)
    with urllib.request.urlopen(SITE + path, timeout=30) as r:
        return r.read().decode("utf8", "replace")


def options(page):
    return {html.unescape(n).strip(): i for i, n in re.findall(r'<option[^>]*value="([^"]*)"[^>]*>([^<]*)', page)}


def rows(page):
    for r in re.findall(r"<tr.*?</tr>", page, flags=re.S):
        yield r, [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
                  for c in re.findall(r"<t[dh].*?</t[dh]>", r, flags=re.S)]


def main():
    names = {n: i for n, i in options(get("/")).items() if n.startswith("CTF-")}
    seasons = {n: i for n, i in options(get("/analysis/season")).items() if n.startswith("Season_")}
    total, latest = collections.Counter(), {}
    for k, (n, i) in enumerate(seasons.items()):
        seen = {}
        for _, c in rows(get(f"/analysis/season?season={i}")):
            if len(c) == 8 and c[0].startswith("CTF-"):
                seen.setdefault(c[0], int(c[1].replace(",", "")))
        total.update(seen)
        if k < 3:  # newest first
            for m, v in seen.items():
                latest[m] = latest.get(m, 0) + v
    maps, out = {}, []
    for n in sorted(set(names) | set(total), key=lambda n: (-latest.get(n, 0), -total[n], n)):
        if total[n]:
            maps[n] = {"ictf_matches": total[n], "ictf_matches_last_3_seasons": latest.get(n, 0)}
            continue
        # never in an iCTF season: other modes, count the players of its newest match
        links = [m for r, c in rows(get(f"/?map={names[n]}")) if n in c
                 for m in re.findall(r'href="(/(?:match|stats)/[^"]+)"', r)[:1]]
        players = len(set(re.findall(r'href="(/player/[^"]+)"', get(links[0])))) if links else 0
        if players >= 10:
            maps[n] = {"ictf_matches": 0, "ictf_matches_last_3_seasons": 0, "note": "5v5 in Sniper Arena CTF only"}
        else:
            out.append(n)
    data = {"source": SITE, "read": datetime.date.today().isoformat(), "seasons": len(seasons),
            "most_played": list(maps)[:8], "maps": maps, "left_out_no_5v5_matches": out}
    pathlib.Path(__file__).with_name("fragmath_maps.json").write_text(json.dumps(data, indent=1) + "\n", encoding="utf8")
    print(json.dumps(data, indent=1))


if __name__ == "__main__":
    main()
