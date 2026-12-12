# angler-data

Open data packs used by the fishing app of SPACE EXCEL FOR AI W.L.L. (Bahrain).
The app downloads the pack for the area the angler looks at and keeps it on the phone.

| Release | What | Source and licence |
|---|---|---|
| `tides-fes2022-v1` | Coastal tide constants, 10° tiles | FES2022 tide model by LEGOS, NOVELTIS and CLS, funded by CNES, distributed by AVISO+ (aviso.altimetry.fr). Subset: coastal cells only, quantised. |
| `depth-gebco2026-v1` | Coastal depth bands, depth lines and a depth grid, 5° tiles | GEBCO Compilation Group (2026) GEBCO_2026 Grid (doi:10.5285/4f68d5c7-45eb-f999-e063-7086abc036fa), clipped to the OpenStreetMap coastline (© OpenStreetMap contributors, ODbL). |
| `harbours-osm-v1` | Marinas, marine fuel, slipways and named harbours, 5° tiles | © OpenStreetMap contributors, ODbL. Built by `tools/harbours/world.py`. |
| `hazards-osm-v1` | Wrecks, obstructions and rocks at sea, 5° tiles (not for navigation) | © OpenStreetMap contributors, ODbL. Built by `tools/hazards/world.py`. |
| `places-osm-v1` | Coastal place names for offline search, 5° tiles | From GeoNames (geonames.org), CC BY 4.0. Built by `tools/places/geonames.py`. |

A guide only, not for navigation.

## Rebuilding

The packs are built here by GitHub Actions (`.github/workflows`). To rebuild, run the workflow from
the Actions tab, or change the matching trigger file: `.github/rebuild-tides`, `.github/rebuild-depth`
or `.github/rebuild-depth-index`. The tide build needs the organisation or repository secrets
`AVISO_USER` and `AVISO_PASS` (an AVISO+ account licensed for FES2022).
