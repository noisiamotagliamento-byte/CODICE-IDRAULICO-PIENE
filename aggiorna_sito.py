"""Prepara la geografia della pagina web: rilievo, confini, fiumi e stazioni da usare.

Le misure non passano di qui: la pagina le legge direttamente dalla Protezione Civile.

    python aggiorna_sito.py
    python -m http.server -d sito      per vedere la pagina sul proprio computer
"""
import base64
import json
import os

import numpy as np
from matplotlib.colors import LightSource, LinearSegmentedColormap

import tagliamento as t

OUT_DIR = os.path.join(t.ROOT_DIR, "sito", "dati")


def write_json(path: str, data, indent=None) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent, allow_nan=False,
                  separators=None if indent else (",", ":"))
    os.replace(tmp, path)


def geography() -> dict:
    """Rilievo, confini, fiumi e distanze lungo la rete fra i fiumi e ogni possibile stazione di portata."""
    lon, lat, z = t.fetch_dem_grid()
    region = t.fetch_region_boundary()
    basin = t.fetch_watershed_boundary()
    chains = t.fetch_upstream_rivers_mghydro()
    if os.path.exists(t.geo_file("river_chains_tagliamento.json")):
        chains = chains + t.fetch_river_chains("Tagliamento", "45.60,12.45,46.50,13.25")

    sand = LinearSegmentedColormap.from_list("sabbia", ["#e7e1d4", "#e7e1d4"])
    shade = LightSource(azdeg=315, altdeg=42).shade(z, cmap=sand, vert_exag=t.TERRAIN_VERT_EXAG, blend_mode="soft")

    chosen = t.choose_stations()
    manning = t.load_manning_cache()
    recs = [{"id": int(r.id), "name": r.nome, "lon": float(r.lon), "lat": float(r.lat), "vals": np.zeros(2),
             "kind": "portata" if r.portata else "idrometro"} for r in chosen.itertuples() if r.portata or r.idrometro]
    flow, km = t.select_flow_stations(recs, basin)
    dist, _ = t.network_distances(chains, np.array([f["lon"] for f in flow]), np.array([f["lat"] for f in flow]),
                                  float(np.cos(np.radians(t.OUTLET_LAT))))
    corrections = t.Settings.__dataclass_fields__["corrections"].default_factory()

    def flow_station(f, d):
        out = {"id": f["id"], "nome": f["name"], "lon": f["lon"], "lat": f["lat"], "km": round(float(d), 1),
               "stima": f["estimated"], "coeff": 1.0 if f["estimated"] else t.flow_correction_for(f["name"], corrections)}
        if f["estimated"]:
            out["manning"] = {k: manning[str(f["id"])].get(k) for k in ("slope_s", "b", "z", "n", "h0")}
        return out

    def line(pts, lift):
        h = t.sample_elevation(lon, lat, z, pts[:, 0], pts[:, 1]) + lift
        return [[round(float(a), 4), round(float(b), 4), int(c)] for a, b, c in zip(pts[:, 0], pts[:, 1], h)]

    pack = lambda a, kind: base64.b64encode(np.ascontiguousarray(a).astype(kind).tobytes()).decode()
    return {
        "lon": [t.LON_MIN, t.LON_MAX], "lat": [t.LAT_MIN, t.LAT_MAX], "n": int(z.shape[0]),
        "quota": pack(z, "<i2"),
        "dentro": pack(t.build_region_mask(lon, lat, region), "u1"),
        "colore": pack(np.round(shade[..., :3] * 255), "u1"),
        "confine": [line(r, 8) for r in region if len(r) > 2],
        "bacino": [line(r, 10) for r in basin],
        "fiumi": [line(c, 15) for c in chains],
        "nel_bacino": pack(t.build_region_mask(lon, lat, basin), "u1"),
        "stazioni": [f["id"] for f in flow],
        "portate": [flow_station(f, d) for f, d in zip(flow, km)],
        "pluviometri": [{"id": int(r.id), "nome": r.nome, "lon": float(r.lon), "lat": float(r.lat)}
                        for r in chosen.itertuples() if r.pluviometro],
        "distanze": pack(np.minimum(np.round(dist * 20), 65535), "<u2"),  # unità di 50 m, una riga per punto
    }


def main():
    path = os.path.join(OUT_DIR, "geografia.json")
    write_json(path, geography())
    print(f"[OK] Geografia pronta: {os.path.getsize(path) // 1024} KB.")


if __name__ == "__main__":
    main()
