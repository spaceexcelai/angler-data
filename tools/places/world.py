"""Coastal place names worldwide for offline map search, from OpenStreetMap (ODbL) via Overpass.

Islands, reefs and shoals, capes, bays, beaches, straits, piers, breakwaters, lighthouses,
fishing shops, cities, and towns and villages near the sea. Writes out/<lat>_<lng>.json.gz
(5 degree tiles keyed by the south-west corner) as {"rows": [[arabic, other, lat, lng, kind], ...]}
and out/index.json. "other" is the English name, else the local name. Marinas, slipways and
harbours come from the harbours packs, so they are not repeated here.
"""
import gzip, json, math, os, socket, sys, time, urllib.parse, urllib.request

# GitHub runners have no IPv6 route: overpass-api.de answered "Network is unreachable" until the
# lookups were limited to IPv4.
_gai = socket.getaddrinfo
socket.getaddrinfo = lambda host, port, family=0, *a, **k: _gai(host, port, socket.AF_INET, *a, **k)

# kumi.systems only answered with error pages from GitHub runners, so it is left out.
HOSTS = ["https://maps.mail.ru/osm/tools/overpass/api/interpreter", "https://overpass.private.coffee/api/interpreter",
         "https://overpass-api.de/api/interpreter"]
UA = {"User-Agent": "angler-data-places/1.0 (github.com/spaceexcelai/angler-data)"}

KIND = [
    ("place", {"island": "جزيرة", "islet": "جزيرة", "archipelago": "جزر", "city": "مدينة", "town": "بلدة", "village": "قرية"}),
    ("natural", {"reef": "شعاب", "shoal": "فشت", "cape": "رأس", "bay": "خليج", "beach": "شاطئ", "peninsula": "شبه جزيرة", "strait": "مضيق"}),
    ("man_made", {"pier": "رصيف", "breakwater": "كاسر أمواج", "lighthouse": "منارة"}),
    ("shop", {"fishing": "محل أدوات صيد"}),
]
INLAND = {"قرية", "بلدة"}


def query(box):
    s, w, n, e = box
    b = f"({s},{w},{n},{e})"
    return f"""[out:json][timeout:900];
(
 nwr["place"~"^(island|islet|archipelago)$"]["name"]{b};
 nwr["natural"~"^(reef|shoal|cape|bay|beach|peninsula|strait)$"]["name"]{b};
 nwr["man_made"~"^(pier|breakwater|lighthouse)$"]["name"]{b};
 nwr["shop"="fishing"]["name"]{b};
 node["place"~"^(city|town|village)$"]["name"]{b};
);
out center tags;"""


def fetch(box, rounds=2):
    """One box; on failure it is split in four (down to 5 degrees), since small queries get through busy servers."""
    for i in range(rounds * len(HOSTS)):
        url = HOSTS[i % len(HOSTS)]
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": query(box)}).encode(), headers=UA)
            with urllib.request.urlopen(req, timeout=600) as r:
                d = json.load(r)
            if d.get("remark", "").lower().startswith("runtime error"):
                raise RuntimeError(d["remark"][:120])
            return d["elements"]
        except Exception as ex:
            print("  retry", box, url, str(ex)[:120], flush=True)
            time.sleep(20)
    s, w, n, e = box
    if n - s <= 5:
        return None
    ms, mw = (s + n) / 2, (w + e) / 2
    print("  split", box, flush=True)
    out = []
    for q in ((s, w, ms, mw), (s, mw, ms, e), (ms, w, n, mw), (ms, mw, n, e)):
        part = fetch(q, rounds=2)
        if part is None:
            return None
        out += part
    return out


def kind(t):
    for k, m in KIND:
        if t.get(k) in m:
            return m[t[k]]
    return ""


def arabic(s):
    return any("؀" <= c <= "ۿ" for c in s)


def coastal(rows, km=12):
    """Towns and villages only near a sea feature; the rest is inland noise."""
    cell = 0.25
    grid = {}
    for r in rows:
        if r[4] not in INLAND and r[4] != "مدينة":
            grid.setdefault((int(r[2] // cell), int(r[3] // cell)), []).append(r)
    d = km / 111
    out = []
    for r in rows:
        if r[4] not in INLAND:
            out.append(r)
            continue
        gy, gx = int(r[2] // cell), int(r[3] // cell)
        if any(abs(o[2] - r[2]) < d and abs(o[3] - r[3]) < d
               for dy in (-1, 0, 1) for dx in (-1, 0, 1) for o in grid.get((gy + dy, gx + dx), [])):
            out.append(r)
    return out


def box_rows(els):
    rows = []
    for e in els:
        t = e.get("tags", {})
        lat = e.get("lat") or e.get("center", {}).get("lat")
        lon = e.get("lon") or e.get("center", {}).get("lon")
        k = kind(t)
        if lat is None or not k:
            continue
        nm = t.get("name", "")
        ar = t.get("name:ar") or (nm if arabic(nm) else "")
        other = t.get("name:en") or (nm if nm != ar else "")
        if ar or other:
            rows.append([ar, other if other != ar else "", round(lat, 5), round(lon, 5), k])
    return rows


def fetch_band(south, raw):
    """One latitude band (20 degrees), box by box. A box already saved is skipped, so a re-run resumes."""
    os.makedirs(raw, exist_ok=True)
    for w in range(-180, 180, 30):
        b = (south, w, min(south + 20, 85), w + 30)
        path = os.path.join(raw, f"{b[0]}_{b[1]}.json")
        if os.path.exists(path):
            continue
        els = fetch(b)
        if els is None:
            sys.exit(f"overpass failed for {b}")
        rows = box_rows(els)
        json.dump(rows, open(path, "w"), ensure_ascii=False)
        print(b, len(els), "->", len(rows), flush=True)


def merge(raw_dirs, out):
    os.makedirs(out, exist_ok=True)
    rows, seen = [], set()
    for d in raw_dirs:
        for f in sorted(os.listdir(d)):
            for r in json.load(open(os.path.join(d, f))):
                key = (r[0], r[1], r[4], round(r[2], 2), round(r[3], 2))
                if key not in seen:
                    seen.add(key)
                    rows.append(r)
    before = len(rows)
    rows = coastal(rows)
    tiles = {}
    for r in rows:
        tiles.setdefault(f"{math.floor(r[2] / 5) * 5}_{math.floor(r[3] / 5) * 5}", []).append(r)
    for key, rs in tiles.items():
        with gzip.open(os.path.join(out, f"{key}.json.gz"), "wt", encoding="utf-8") as f:
            json.dump({"rows": rs}, f, ensure_ascii=False, separators=(",", ":"))
    json.dump({"tile": 5, "tiles": sorted(tiles), "rows": len(rows), "built": time.strftime("%Y-%m-%d"),
               "source": "© OpenStreetMap contributors (ODbL)"}, open(os.path.join(out, "index.json"), "w"))
    print(before, "names,", len(rows), "after the coastal filter, in", len(tiles), "tiles")
    if len(rows) < 50000:
        sys.exit("too few names: something went wrong")


if __name__ == "__main__":
    # world.py fetch <south> <raw dir>   one 20-degree band (run as parallel jobs)
    # world.py merge <out dir> <raw dir>...
    if sys.argv[1] == "fetch":
        fetch_band(int(sys.argv[2]), sys.argv[3])
    else:
        merge(sys.argv[3:], sys.argv[2])
