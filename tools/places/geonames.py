"""Coastal place names worldwide for offline map search, from GeoNames (CC BY 4.0).

The public Overpass servers kept refusing or timing out from GitHub runners, so the names come
from GeoNames' static dumps instead: one download, no rate limits. Islands, capes, bays, beaches,
reefs and shoals, straits, peninsulas, lighthouses, harbours, cities, and towns and villages near
the sea. Arabic names come from GeoNames' alternate names.

Writes out/<lat>_<lng>.json.gz (10 degree tiles: a release holds 1,000 files at most keyed by the south-west corner) as
{"rows": [[arabic, other, lat, lng, kind], ...]} and out/index.json. Usage:
    python3 tools/places/geonames.py <dir with allCountries.zip and alternateNamesV2.zip> out
"""
import csv, gzip, io, json, math, os, sys, time, zipfile

csv.field_size_limit(10_000_000)

# GeoNames feature codes -> the kinds the app already shows (same words as the Gulf list).
KIND = {
    "ISL": "جزيرة", "ISLET": "جزيرة", "ISLS": "جزر", "ISLM": "جزيرة", "ATOL": "جزيرة",
    "CAPE": "رأس", "PT": "رأس", "PTS": "رأس",
    "BAY": "خليج", "BAYS": "خليج", "COVE": "خليج", "INLT": "خليج", "LGN": "خليج", "FJD": "خليج",
    "BCH": "شاطئ", "BCHS": "شاطئ",
    "RF": "شعاب", "RFC": "شعاب", "RFSU": "شعاب", "SHOL": "فشت", "SHOLS": "فشت", "BNK": "فشت", "SAND": "فشت",
    "STRT": "مضيق", "CHN": "مضيق", "PEN": "شبه جزيرة",
    "LTHSE": "منارة", "HBR": "ميناء", "PRT": "ميناء", "MAR": "مرسى", "PIER": "رصيف", "BRKW": "كاسر أمواج",
}
SEA = set(KIND.values())
INLAND = {"قرية", "بلدة"}


def town_kind(code, pop):
    if code in ("PPLC", "PPLA") or pop >= 100_000:
        return "مدينة"
    if pop >= 5_000:
        return "بلدة"
    return "قرية"


def arabic_names(path, wanted):
    """geonameid -> Arabic name (preferred first, never historic)."""
    best = {}
    with zipfile.ZipFile(path) as z, z.open("alternateNamesV2.txt") as f:
        for row in csv.reader(io.TextIOWrapper(f, "utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
            if len(row) < 4 or row[2] != "ar":
                continue
            gid = int(row[1])
            if gid not in wanted or (len(row) > 7 and row[7] == "1"):
                continue
            pref = len(row) > 4 and row[4] == "1"
            if gid not in best or (pref and not best[gid][1]):
                best[gid] = (row[3].strip(), pref)
    return {k: v[0] for k, v in best.items()}


def coastal(rows, km=12):
    """Towns and villages only near a sea feature; cities and sea features always."""
    cell = 0.25
    grid = {}
    for r in rows:
        if r[4] in SEA:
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


def main(src, out):
    os.makedirs(out, exist_ok=True)
    picked = {}  # geonameid -> [name, lat, lng, kind]
    with zipfile.ZipFile(os.path.join(src, "allCountries.zip")) as z, z.open("allCountries.txt") as f:
        for row in csv.reader(io.TextIOWrapper(f, "utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
            if len(row) < 15:
                continue
            fclass, code = row[6], row[7]
            if fclass == "P" and code.startswith("PPL") and code not in ("PPLH", "PPLQ", "PPLW", "PPLX"):
                k = town_kind(code, int(row[14] or 0))
            else:
                k = KIND.get(code)
            if not k:
                continue
            picked[int(row[0])] = [row[1], round(float(row[4]), 5), round(float(row[5]), 5), k]
    print(len(picked), "candidates", flush=True)
    ar = arabic_names(os.path.join(src, "alternateNamesV2.zip"), picked)
    print(len(ar), "with an Arabic name", flush=True)
    rows = []
    seen = set()
    for gid, (name, lat, lng, k) in picked.items():
        a = ar.get(gid, "")
        other = name if name != a else ""
        key = (a, other, k, round(lat, 2), round(lng, 2))
        if key in seen or not (a or other):
            continue
        seen.add(key)
        rows.append([a, other, lat, lng, k])
    before = len(rows)
    rows = coastal(rows)
    tiles = {}
    for r in rows:
        tiles.setdefault(f"{math.floor(r[2] / 10) * 10}_{math.floor(r[3] / 10) * 10}", []).append(r)
    for key, rs in tiles.items():
        with gzip.open(os.path.join(out, f"{key}.json.gz"), "wt", encoding="utf-8") as f:
            json.dump({"rows": rs}, f, ensure_ascii=False, separators=(",", ":"))
    kinds = {}
    for r in rows:
        kinds[r[4]] = kinds.get(r[4], 0) + 1
    json.dump({"tile": 10, "tiles": sorted(tiles), "rows": len(rows), "kinds": kinds, "built": time.strftime("%Y-%m-%d"),
               "source": "GeoNames (geonames.org), CC BY 4.0"}, open(os.path.join(out, "index.json"), "w"), ensure_ascii=False)
    print(before, "names,", len(rows), "after the coastal filter, in", len(tiles), "tiles", kinds)
    if len(rows) < 100_000:
        sys.exit("too few names: something went wrong")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
