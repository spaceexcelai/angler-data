"""Extract FES2022b ocean-tide harmonic constants for the Arabian Gulf and Gulf of Oman.

Runs in GitHub Actions with the AVISO+ login from repository secrets (AVISO_USER / AVISO_PASS),
in three modes so the 34 large global files are fetched in parallel:

  list            print the constituent files as a JSON list (for the job matrix)
  one <file>      download one file, crop the Gulf box, save crops/<NAME>.npz
  merge           combine crops/*.npz into the compact product for the app:
                    mobile/src/data/fes-gulf/index.json  grid, constituents, sea-cell runs, attribution
                    mobile/src/data/fes-gulf/consts.bin  int16 LE per cell per constituent: amp_mm, phase_deg*50

Licence: FES2022 heights may be used for any purpose including commercial (AVISO licence Issue 20, s.2.1;
the commercial restriction in s.3.3 / Annex A covers FES currents only). The original files are not
redistributed; only this cropped, quantised derivative, with attribution (s.3.1).
"""
import ftplib, json, lzma, os, re, sys, tempfile, time
from pathlib import Path

import numpy as np

HOST = "ftp-access.aviso.altimetry.fr"
FOLDER = "/auxiliary/tide_model/fes2022b/ocean_tide_extrapolated"
LAT0, LAT1 = 22.5, 30.6   # Kuwait to Muscat
LON0, LON1 = 47.5, 60.0
ROOT = Path(__file__).resolve().parents[2]
CROPS = ROOT / "crops"
OUT = ROOT / "mobile" / "src" / "data" / "fes-gulf"

# More coasts, cut from the same global files in one pass (FES_REGIONS=redsea,arabian).
# name: (lat0, lat1, lon0, lon1, stride over the 1/30 deg grid, label)
REGIONS = {
    "redsea": (16.0, 29.6, 34.4, 43.6, 2, "the Red Sea coast of Saudi Arabia"),      # Jizan to Haql, 1/15 deg
    "arabian": (16.4, 22.7, 51.8, 60.6, 1, "the Arabian Sea coast of Oman"),          # Dhofar to Ras al Hadd
}


def ftp():
    f = ftplib.FTP(HOST, timeout=1800)
    f.login(os.environ["AVISO_USER"], os.environ["AVISO_PASS"])
    f.cwd(FOLDER)
    return f


def pick(ds, *keys):
    for v in ds.variables:
        if any(k in v.lower() for k in keys):
            return v
    return None


def cmd_list():
    f = ftp()
    names = sorted(n for n in f.nlst() if re.search(r"\.nc(\.xz)?$", n) and not n.lower().startswith("mask"))
    f.quit()
    print(json.dumps(names))


def cmd_one(name):
    from netCDF4 import Dataset
    t0 = time.time()
    CROPS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / name
        f = ftp()
        with open(raw, "wb") as out:
            f.retrbinary("RETR " + name, out.write, blocksize=1 << 20)
        f.quit()
        t1 = time.time()
        nc = raw
        if name.endswith(".xz"):
            nc = Path(tmp) / name[:-3]
            with lzma.open(raw) as src, open(nc, "wb") as dst:
                while chunk := src.read(1 << 24):
                    dst.write(chunk)
            raw.unlink()
        ds = Dataset(nc)
        latv, lonv, av, pv = pick(ds, "lat"), pick(ds, "lon"), pick(ds, "amplitude", "amp"), pick(ds, "phase", "pha")
        lat, lon = ds[latv][:], ds[lonv][:]
        regions = [r for r in os.environ.get("FES_REGIONS", "").split(",") if r]
        if regions:
            cname = re.split(r"[_.]", name)[0].upper()
            units = str(getattr(ds[av], "units", "cm")).strip().lower()
            scale = 1000.0 if units in ("m", "meter", "meters", "metre", "metres") else 10.0
            for r in regions:
                la0, la1, lo0, lo1, k, _ = REGIONS[r]
                ri = np.where((lat >= la0) & (lat <= la1))[0][::k]
                rj = np.where((lon >= lo0) & (lon <= lo1))[0][::k]
                sl = (slice(ri.min(), ri.max() + 1, k), slice(rj.min(), rj.max() + 1, k))
                a = np.ma.filled(np.ma.asarray(ds[av][sl]).astype("f8"), np.nan)
                ph = np.ma.filled(np.ma.asarray(ds[pv][sl]).astype("f8"), np.nan)
                d = CROPS / r
                d.mkdir(parents=True, exist_ok=True)
                np.savez_compressed(d / f"{cname}.npz", amp_mm=a * scale, phase=ph % 360.0,
                                    lat0=float(lat[ri.min()]), lon0=float(lon[rj.min()]),
                                    dlat=float(lat[1] - lat[0]) * k, dlon=float(lon[1] - lon[0]) * k, units=units)
                print(f"{cname} {r}: grid {a.shape}")
            ds.close()
            print(f"{cname}: download {t1 - t0:.0f}s, total {time.time() - t0:.0f}s")
            return
        li = np.where((lat >= LAT0) & (lat <= LAT1))[0]
        lj = np.where((lon >= LON0) & (lon <= LON1))[0]
        a = np.ma.filled(np.ma.asarray(ds[av][li.min():li.max() + 1, lj.min():lj.max() + 1]).astype("f8"), np.nan)
        p = np.ma.filled(np.ma.asarray(ds[pv][li.min():li.max() + 1, lj.min():lj.max() + 1]).astype("f8"), np.nan)
        units = str(getattr(ds[av], "units", "cm")).strip().lower()
        ds.close()
    scale = 1000.0 if units in ("m", "meter", "meters", "metre", "metres") else 10.0  # -> mm (FES uses cm)
    cname = re.split(r"[_.]", name)[0].upper()
    np.savez_compressed(CROPS / f"{cname}.npz", amp_mm=a * scale, phase=p % 360.0,
                        lat0=float(lat[li.min()]), lon0=float(lon[lj.min()]),
                        dlat=float(lat[1] - lat[0]), dlon=float(lon[1] - lon[0]), units=units)
    print(f"{cname}: download {t1 - t0:.0f}s, total {time.time() - t0:.0f}s, grid {a.shape}, units {units}")


def cmd_merge(region=None):
    crops = CROPS / region if region else CROPS
    out = OUT.parent / f"fes-{region}" if region else OUT
    where = REGIONS[region][5] if region else "the Gulf"
    files = sorted(crops.glob("*.npz")) if region else sorted(CROPS.rglob("*.npz"))
    if not files:
        sys.exit("no crops")
    consts, A, P, g = [], [], [], None
    for fpath in files:
        z = np.load(fpath)
        consts.append(fpath.stem)
        A.append(z["amp_mm"]); P.append(z["phase"])
        if g is None:
            g = dict(lat0=float(z["lat0"]), lon0=float(z["lon0"]), dlat=float(z["dlat"]), dlon=float(z["dlon"]),
                     nlat=int(z["amp_mm"].shape[0]), nlon=int(z["amp_mm"].shape[1]))
    A, P = np.stack(A), np.stack(P)
    sea = np.isfinite(A).all(axis=0) & np.isfinite(P).all(axis=0)
    idx = np.flatnonzero(sea.ravel())
    ampq = np.clip(np.rint(A.reshape(len(consts), -1)[:, idx]), 0, 32767).astype("<i2")
    phq = np.rint(P.reshape(len(consts), -1)[:, idx] * 50).astype("<i2")
    OUT_ = out
    OUT_.mkdir(parents=True, exist_ok=True)
    (OUT_ / "consts.bin").write_bytes(np.stack([ampq, phq], axis=-1).transpose(1, 0, 2).tobytes())
    runs, start, prev = [], None, None
    for c in idx.tolist():
        if start is None: start = prev = c
        elif c == prev + 1: prev = c
        else: runs.append([start, prev - start + 1]); start = prev = c
    if start is not None: runs.append([start, prev - start + 1])
    json.dump({
        "product": f"FES2022b ocean tide heights, extrapolated, cropped to {where} and quantised (1 mm, 0.02 deg)",
        "attribution": "FES2022 was produced by LEGOS, NOVELTIS and CLS Ocean and Climate Division; the project was funded by CNES. Distributed by AVISO+ with support from CNES (https://www.aviso.altimetry.fr). DOI 10.24400/527896/a01-2024.004. Modified: cropped and quantised. Licence: https://www.aviso.altimetry.fr/fileadmin/documents/data/License_Aviso.pdf",
        "grid": g, "constituents": consts, "sea_runs": runs,
        "record": "int16 LE per sea cell, per constituent: amplitude_mm, phase_deg_x50 (Greenwich lag)",
    }, open(OUT_ / "index.json", "w"))
    (OUT_ / "extract-log.txt").write_text(
        f"merged {len(consts)} constituents: {' '.join(consts)}\nsea cells {idx.size} of {sea.size}\n"
        f"consts.bin {(OUT_ / 'consts.bin').stat().st_size} bytes\n")
    print((OUT_ / "extract-log.txt").read_text())


if __name__ == "__main__":
    {"list": lambda: cmd_list(), "one": lambda: cmd_one(sys.argv[2]), "merge": lambda: cmd_merge(sys.argv[2] if len(sys.argv) > 2 else None)}[sys.argv[1]]()
