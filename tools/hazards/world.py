"""Wrecks, obstructions and rocks at sea worldwide, from OpenStreetMap / OpenSeaMap (ODbL) via Overpass.

Writes out/<lat>_<lng>.json.gz (5 degree tiles, keyed by the south-west corner, like the
depth packs) and out/index.json. Each tile is {"rows": [[kind, name, name_en, lat, lng, info], ...]}
with kind w = wreck, o = obstruction, r = rock, and info holding only what OSM has:
depth (metres of water over it), level (awash / covers / dry / submerged), danger (1), cat.
"""
import gzip, json, math, os, sys, time, urllib.parse, urllib.request

HOSTS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
         "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
UA = {"User-Agent": "angler-data-hazards/1.0 (github.com/spaceexcelai/angler-data)"}


def query(box):
    s, w, n, e = box
    b = f"({s},{w},{n},{e})"
    return f"""[out:json][timeout:900];
(
 nwr["seamark:type"~"^(wreck|obstruction|rock)$"]{b};
 nwr["historic"="wreck"]["seamark:type"!~"."]{b};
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
    st = t.get("seamark:type", "")
    if st == "wreck" or t.get("historic") == "wreck":
        return "w"
    if st == "obstruction":
        return "o"
    if st == "rock":
        return "r"
    return None


LEVEL = {"awash": "awash", "covers": "covers", "always_dry": "dry", "dry": "dry", "submerged": "submerged",
         "partly_submerged": "covers", "floating": "awash"}


def num(v):
    try:
        x = float(str(v).replace(",", ".").split(";")[0])
        return round(x, 1) if -20 < x < 2000 else None
    except ValueError:
        return None


def info(t):
    o = {}
    st = t.get("seamark:type", "")
    for k in (f"seamark:{st}:value_of_sounding", "seamark:wreck:value_of_sounding", "depth", "seamark:sounding"):
        d = num(t.get(k)) if t.get(k) else None
        if d is not None:
            o["depth"] = d
            break
    lv = t.get(f"seamark:{st}:water_level") or t.get("seamark:water_level")
    if lv in LEVEL:
        o["level"] = LEVEL[lv]
    cat = t.get("seamark:wreck:category") or t.get(f"seamark:{st}:category") or ""
    if cat:
        o["cat"] = cat[:40]
    if "dangerous" in cat and "non-dangerous" not in cat or cat in ("mast_showing", "hull_showing") or o.get("level") in ("awash", "covers"):
        o["danger"] = 1
    return o


def main(out):
    os.makedirs(out, exist_ok=True)
    boxes = []
    for s in range(-80, 85, 30):
        for w in range(-180, 180, 45):
            boxes.append((s, w, min(s + 30, 85), w + 45))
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
    counts = {c: sum(1 for r in sum(tiles.values(), []) if r[0] == c) for c in "wor"}
    json.dump({"tile": 5, "tiles": sorted(tiles), "counts": counts, "built": time.strftime("%Y-%m-%d"),
               "source": "© OpenStreetMap contributors (ODbL)"}, open(os.path.join(out, "index.json"), "w"))
    print(total, "places in", len(tiles), "tiles", counts)
    if total < 3000:
        sys.exit("too few places: something went wrong")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "out")
