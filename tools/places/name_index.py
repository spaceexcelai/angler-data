"""Word-prefix index of the coastal place names, so the app's search finds a name anywhere in the
world without the map having visited it first.

Reads the 10 degree tiles written by geonames.py and writes out/<key>.json.gz, where key is the first
two letters of a word of the name (three when the two-letter bucket is large), as hex code points
joined by "-" ("77-69" for "wi"). Each row sits in the bucket of every word of 3 letters or more.
Folding matches fold() and noAl() in the app's src/core/search.ts. Usage:
    python3 tools/places/name_index.py <tiles dir> <out dir>
"""
import glob, gzip, json, os, re, sys, time

BIG = 25_000  # rows above which a two-letter bucket is split by the third letter
TASHKEEL = re.compile("[ً-ْـ]")


def fold(s):
    s = TASHKEEL.sub("", s.lower())
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ٱ", "ا"), ("ة", "ه"), ("ى", "ي"), ("ؤ", "و"), ("ئ", "ي")):
        s = s.replace(a, b)
    return " ".join(s.split())


def no_al(w):
    return w[2:] if w.startswith("ال") and len(w) > 3 else w


def words(row):
    out = set()
    for n in (row[0], row[1]):
        for w in fold(n or "").split(" "):
            w = no_al(w)
            if len(w) >= 3:
                out.add(w)
    return out


def key(prefix):
    return "-".join(f"{ord(c):x}" for c in prefix)


def main(src, out):
    os.makedirs(out, exist_ok=True)
    rows = []
    for p in sorted(glob.glob(os.path.join(src, "*_*.json.gz"))):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            rows += json.load(f)["rows"]
    by2 = {}
    for i, r in enumerate(rows):
        for w in words(r):
            by2.setdefault(w[:2], set()).add(i)
    buckets = {}
    for p2, ids in by2.items():
        if len(ids) <= BIG:
            buckets[p2] = ids
            continue
        for i in ids:
            for w in words(rows[i]):
                if w[:2] == p2:
                    buckets.setdefault(w[:3], set()).add(i)
    if len(buckets) > 990:  # a release holds 1,000 files: fold rare prefixes into their first letter
        small = sorted((k for k in buckets if len(k) == 2), key=lambda k: len(buckets[k]))
        while len(buckets) > 990 and small:
            k = small.pop(0)
            buckets.setdefault(k[0], set()).update(buckets.pop(k))
    for p, ids in buckets.items():
        with gzip.open(os.path.join(out, key(p) + ".json.gz"), "wt", encoding="utf-8") as f:
            json.dump({"rows": [rows[i] for i in sorted(ids)]}, f, ensure_ascii=False, separators=(",", ":"))
    sizes = sorted(len(v) for v in buckets.values())
    json.dump({"tiles": sorted(key(p) for p in buckets), "rows": len(rows), "built": time.strftime("%Y-%m-%d"),
               "source": "GeoNames (geonames.org), CC BY 4.0"}, open(os.path.join(out, "index.json"), "w"))
    print(len(rows), "names in", len(buckets), "buckets; largest", sizes[-5:])
    if len(buckets) > 1000:
        sys.exit("too many buckets for one release")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
