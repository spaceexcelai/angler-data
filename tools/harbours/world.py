"""Marinas, marine fuel, slipways and named harbours worldwide, from OpenStreetMap (ODbL) via Overpass.

Writes out/<lat>_<lng>.json.gz (5 degree tiles, keyed by the south-west corner, like the
depth packs) and out/index.json. Each tile is {"rows": [[kind, name, name_en, lat, lng, info], ...]}
with kind m = marina, f = marine fuel, s = slipway, h = harbour, and info holding only what
OSM has: fuel (1), phone, web, hours, berths, operator.
"""
import gzip, json, math, os, sys, time, urllib.parse, urllib.request

HOSTS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
         "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
UA = {"User-Agent": "angler-data-harbours/1.0 (github.com/spaceexcelai/angler-data)"}


def query(box):
    s, w, n, e = box
    b = f"({s},{w},{n},{e})"
    return f"""[out:json][timeout:900];
(
 nwr["leisure"="marina"]{b};
 nwr["leisure"="slipway"]{b};
 nwr["waterway"="fuel"]{b};
 nwr["amenity"="fuel"]["boat"="yes"]{b};
 nwr["seamark:small_craft_facility:category"~"fuel_station"]{b};
 nwr["seamark:type"="harbour"]["name"]{b};
);
out center tags;"""


def fetch(box):
    for i in range(9):
        url = HOSTS[i % len(HOSTS)]
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": query(box)}).encode(), headers=UA)
            with urllib.request.urlopen(req, timeout=1000) as r:
                d = json.load(r)
            if d.get("remark", "").lower().startswith("runtime error"):
                raise RuntimeError(d["remark"][:120])
            return d["elements"]
        except Exception as ex:
            print("  retry", box, url, str(ex)[:120], flush=True)
            time.sleep(45)
    return None


def kind(t):
    if t.get("waterway") == "fuel" or (t.get("amenity") == "fuel" and t.get("boat") == "yes"):
        return "f"
    if t.get("leisure") == "marina":
        return "m"
    if "fuel_station" in t.get("seamark:small_craft_facility:category", ""):
        return "f"
    if t.get("leisure") == "slipway":
        return "s"
    if t.get("seamark:type") == "harbour":
        return "h"
    return None


def info(t):
    o = {}
    if t.get("fuel") == "yes" or "fuel_station" in t.get("seamark:small_craft_facility:category", "") \
            or any(t.get(k) == "yes" for k in ("fuel:diesel", "fuel:octane_95", "fuel:octane_91", "fuel:octane_98")):
        o["fuel"] = 1
    for src, dst in (("phone", "phone"), ("contact:phone", "phone"), ("website", "web"), ("contact:website", "web"),
                     ("opening_hours", "hours"), ("capacity", "berths"), ("operator", "operator")):
        v = t.get(src)
        if v and dst not in o:
            o[dst] = v[:120]
    return o


def main(out):
    os.makedirs(out, exist_ok=True)
    boxes = []
    for s in range(-80, 85, 20):
        for w in range(-180, 180, 30):
            boxes.append((s, w, min(s + 20, 85), w + 30))
    tiles, seen, total = {}, {}, 0
    for b in boxes:
        els = fetch(b)
        if els is None:
            sys.exit(f"overpass failed for {b}")
        n = 0
        for e in els:
            t = e.get("tags", {})
            k = kind(t)
            lat = e.get("lat") or e.get("center", {}).get("lat")
            lon = e.get("lon") or e.get("center", {}).get("lon")
            if not k or lat is None:
                continue
            name = t.get("name:ar") or t.get("name") or ""
            en = t.get("name:en") or (t.get("name") if t.get("name") != name else "") or ""
            # The same place drawn as a node and an area, or split across query boxes.
            cell = (k, round(lat * 2000), round(lon * 2000))
            if cell in seen:
                continue
            seen[cell] = 1
            key = f"{math.floor(lat / 5) * 5}_{math.floor(lon / 5) * 5}"
            tiles.setdefault(key, []).append([k, name, en if en != name else "", round(lat, 5), round(lon, 5), info(t)])
            n += 1
        total += n
        print(b, len(els), "->", n, flush=True)
    for key, rows in tiles.items():
        with gzip.open(os.path.join(out, f"{key}.json.gz"), "wt", encoding="utf-8") as f:
            json.dump({"rows": rows}, f, ensure_ascii=False, separators=(",", ":"))
    counts = {c: sum(1 for r in sum(tiles.values(), []) if r[0] == c) for c in "mfsh"}
    json.dump({"tile": 5, "tiles": sorted(tiles), "counts": counts, "built": time.strftime("%Y-%m-%d"),
               "source": "© OpenStreetMap contributors (ODbL)"}, open(os.path.join(out, "index.json"), "w"))
    print(total, "places in", len(tiles), "tiles", counts)
    if total < 20000:
        sys.exit("too few places: something went wrong")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "out")
