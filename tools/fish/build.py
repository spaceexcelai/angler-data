"""Real photos for the fish guide: the saltwater fishes anglers meet in each of the app's nine seas,
each with a photo whose licence allows commercial use (CC0, CC BY or CC BY-SA), its photographer
and licence, and its common names.

Sources: iNaturalist research-grade observations (which species, how often, the photo) and WoRMS
(is the species marine). Writes out/<taxon id>.jpg and out/index.json. Usage:
    python3 tools/fish/build.py out
"""
import io, json, os, re, sys, time, urllib.parse, urllib.request
from PIL import Image

INAT = "https://api.inaturalist.org/v1"
WORMS = "https://www.marinespecies.org/rest"
UA = {"User-Agent": "angler-data fish guide builder (info@spaceexcelai.com)"}
OK = {"cc0", "cc-by", "cc-by-sa"}
FISH = "47178,47273"  # ray-finned fishes, sharks and rays
PER_SEA = 160
CAP = 960  # a release holds 1,000 files

# Boxes (south, west, north, east) for each sea; a sea may need more than one.
SEAS = {
    "gulf": [(23.0, 47.5, 30.6, 57.5)],
    "redsea": [(12.3, 32.0, 30.0, 43.6)],
    "arabian": [(-30.0, 32.0, 25.5, 80.0)],
    "med": [(30.0, -6.0, 46.5, 36.5), (40.5, 27.0, 47.5, 42.0)],
    "atl_e": [(-35.0, -25.0, 72.0, 15.0)],
    "atl_w": [(-45.0, -100.0, 47.0, -30.0)],
    "pac_e": [(-45.0, -130.0, 50.0, -70.0)],
    "asia": [(-10.0, 92.0, 45.0, 150.0)],
    "aus": [(-48.0, 110.0, -9.0, 180.0)],
}


def get(url, tries=5):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except Exception as e:  # rate limits and hiccups: wait and retry
            print("  retry", i + 1, url[:90], e, flush=True)
            time.sleep(5 * (i + 1))
    raise RuntimeError("failed " + url)


def jget(url):
    time.sleep(1.1)  # iNaturalist asks for about one request a second
    return json.loads(get(url))


def species_counts(box, locale):
    s, w, n, e = box
    out = []
    for page in (1, 2, 3):
        q = dict(taxon_id=FISH, quality_grade="research", swlat=s, swlng=w, nelat=n, nelng=e, per_page=200, page=page, locale=locale, hrank="species", lrank="species")
        r = jget(f"{INAT}/observations/species_counts?" + urllib.parse.urlencode(q))
        out += r["results"]
        if len(r["results"]) < 200:
            break
    return out


def marine(names):
    """sci name -> True/False from WoRMS (missing names count as not marine)."""
    res = {}
    for i in range(0, len(names), 50):
        part = names[i : i + 50]
        q = "&".join("scientificnames[]=" + urllib.parse.quote(n) for n in part) + "&marine_only=false"
        try:
            data = json.loads(get(f"{WORMS}/AphiaRecordsByMatchNames?{q}"))
        except Exception:
            data = [[] for _ in part]
        for n, recs in zip(part, data or [[] for _ in part]):
            recs = recs or []
            res[n] = any(r.get("isMarine") for r in recs)  # brackish-only (mosquitofish, tilapia) left out
        time.sleep(0.5)
    return res


def ar_name(t):
    n = (t.get("preferred_common_name") or "").strip()
    return n if re.search("[\u0600-\u06ff]", n) else ""


def pick_photo(taxon_id, default):
    if default and default.get("license_code") in OK:
        return default
    t = jget(f"{INAT}/taxa/{taxon_id}")["results"][0]
    for tp in t.get("taxon_photos", []):
        p = tp.get("photo", {})
        if p.get("license_code") in OK:
            return p
    # Most iNaturalist photos are CC BY-NC; look through the best-voted observations for one that is not.
    q = dict(taxon_id=taxon_id, quality_grade="research", photo_license="cc0,cc-by,cc-by-sa", order_by="votes", per_page=10)
    for o in jget(f"{INAT}/observations?" + urllib.parse.urlencode(q))["results"]:
        for p in o.get("photos", []):
            if p.get("license_code") in OK:
                p = dict(p)
                p["medium_url"] = p.get("url", "").replace("/square.", "/medium.")
                return p
    return None


def main(out):
    os.makedirs(out, exist_ok=True)
    sp = {}  # taxon id -> record
    for sea, boxes in SEAS.items():
        counts = {}
        for box in boxes:
            for r in species_counts(box, "en"):
                t = r["taxon"]
                c = counts.setdefault(t["id"], {"t": t, "n": 0})
                c["n"] += r["count"]
        ar = {}
        for box in boxes:
            for r in species_counts(box, "ar"):
                if ar_name(r["taxon"]):
                    ar[r["taxon"]["id"]] = ar_name(r["taxon"])
        ranked = sorted(counts.values(), key=lambda c: -c["n"])
        mar = marine([c["t"]["name"] for c in ranked])
        kept = [c for c in ranked if mar.get(c["t"]["name"])][:PER_SEA]
        print(sea, len(counts), "species,", len(kept), "marine kept", flush=True)
        for c in kept:
            t = c["t"]
            rec = sp.setdefault(t["id"], {"id": t["id"], "sci": t["name"], "en": t.get("preferred_common_name") or "", "ar": "", "seas": [], "obs": 0, "_p": t.get("default_photo")})
            rec["seas"].append(sea)
            rec["obs"] += c["n"]
            rec["ar"] = rec["ar"] or ar.get(t["id"], "")
    # the guide's own species, wherever they are
    guide = [l.strip() for l in open(os.path.join(os.path.dirname(__file__), "guide_species.txt")) if l.strip()]
    have = {r["sci"] for r in sp.values()}
    for name in guide:
        if name in have:
            continue
        r = jget(f"{INAT}/taxa?" + urllib.parse.urlencode({"q": name, "rank": "species", "per_page": 1}))["results"]
        if r and r[0]["name"] == name:
            t = r[0]
            sp[t["id"]] = {"id": t["id"], "sci": t["name"], "en": t.get("preferred_common_name") or "", "ar": "", "seas": [], "obs": 0, "_p": t.get("default_photo"), "guide": 1}
    for r in sp.values():
        if r["sci"] in guide:
            r["guide"] = 1
    recs = sorted(sp.values(), key=lambda r: (-r.get("guide", 0), -r["obs"]))[:CAP]
    done = []
    for r in recs:
        p = pick_photo(r["id"], r.pop("_p"))
        if not p:
            continue
        url = (p.get("medium_url") or p.get("url", "").replace("square", "medium"))
        try:
            img = Image.open(io.BytesIO(get(url))).convert("RGB")
        except Exception as e:
            print("  photo failed", r["sci"], e)
            continue
        img.thumbnail((480, 480))
        img.save(os.path.join(out, f"{r['id']}.jpg"), quality=72)
        r["photo"] = f"{r['id']}.jpg"
        r["credit"] = p.get("attribution", "")
        r["license"] = p.get("license_code")
        done.append(r)
    json.dump({"built": time.strftime("%Y-%m-%d"), "source": "iNaturalist (photos under CC0, CC BY or CC BY-SA, credited to each photographer); marine status from WoRMS",
               "species": done}, open(os.path.join(out, "index.json"), "w"), ensure_ascii=False)
    print(len(done), "species with photos;", sum(1 for r in done if r.get("guide")), "of", len(guide), "guide species;",
          sum(1 for r in done if r["ar"]), "with an Arabic name", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
