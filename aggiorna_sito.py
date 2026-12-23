"""Prepara i dati della pagina web: geografia e ultime 48 ore.

GitHub lo esegue ogni 30 minuti e poi pubblica la cartella sito/.

    python aggiorna_sito.py
    python -m http.server -d sito      per vedere la pagina sul proprio computer
"""
import base64
import json
import os
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from matplotlib.colors import LightSource, LinearSegmentedColormap

import tagliamento as t

OUT_DIR = os.path.join(t.ROOT_DIR, "sito", "dati")
LIVE_HOURS = 48


def write_json(path: str, data, indent=None) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent, allow_nan=False,
                  separators=None if indent else (",", ":"))
    os.replace(tmp, path)


def _numbers(values, digits: int) -> list:
    return [None if not np.isfinite(v) else round(float(v), digits) for v in values]


def _epoch(ts) -> int:
    return int(pd.Timestamp(ts).tz_localize("UTC").timestamp())


def dataset(cfg: t.Settings, title: str) -> dict:
    """Serie di pioggia e portata di un periodo, con gli stessi calcoli del video."""
    times, rain, flow = t.load_basin(cfg)
    last_time = max(r["last_time"] for r in rain + flow)
    n = sum(1 for x in times if x <= last_time)  # niente punti oltre l'ultima misura
    if n < 2:
        raise RuntimeError("dati insufficienti nel periodo")

    basin = t.fetch_watershed_boundary()
    recs = [{**r, "vals": r["series"].to_numpy(dtype=float)} for r in flow]
    stations, km = t.select_flow_stations(recs, basin)
    lon, lat, _ = t.fetch_dem_grid()
    rain_mat = np.array([r["series"].to_numpy(dtype=float) for r in rain])
    mean = t.basin_mean_rain(lon, lat, basin, np.array([r["lon"] for r in rain]),
                             np.array([r["lat"] for r in rain]), rain_mat)
    return {
        "titolo": title,
        "inizio": _epoch(times[0]),
        "passo": int((times[1] - times[0]).total_seconds()),
        "passi": n,
        "ultimo_dato": _epoch(last_time),
        "pioggia_media": _numbers(mean[:n], 2),
        "pluviometri": [{"nome": r["name"], "lon": r["lon"], "lat": r["lat"], "v": _numbers(m[:n], 1)}
                        for r, m in zip(rain, rain_mat)],
        "portate": [{"id": s["id"], "nome": s["name"], "lon": s["lon"], "lat": s["lat"], "km": round(float(d), 1),
                     "stima": s["estimated"], "coeff": s.get("correction", 1.0),
                     "v": _numbers(np.clip(s["vals"][:n], 0, None), 1)}
                    for s, d in zip(stations, km) if np.isfinite(s["vals"][:n]).any()],
    }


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

    df = pd.read_csv(t.stations_csv())
    df = df[df["portata"] | df["idrometro"]]
    dist, ranges = t.network_distances(chains, df["lon"].to_numpy(), df["lat"].to_numpy(),
                                       float(np.cos(np.radians(t.OUTLET_LAT))))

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
        "stazioni": df["id"].astype(int).tolist(),
        "distanze": pack(np.minimum(np.round(dist * 20), 65535), "<u2"),  # unità di 50 m, una riga per punto
    }


def main():
    from archivio import restore
    if t.stations_csv() is None:
        t.build_station_list()
    now = datetime.now(timezone.utc).replace(tzinfo=None, second=0, microsecond=0)
    start = now - timedelta(hours=LIVE_HOURS)
    restore(start, now)
    live = dataset(t.Settings(start, now), "Ultime 48 ore")
    live["creato"] = _epoch(now)
    write_json(os.path.join(OUT_DIR, "geografia.json"), geography())
    write_json(os.path.join(OUT_DIR, "ultime48.json"), live)
    print(f"[OK] Pagina aggiornata. Ultimo dato: {t.to_local(datetime.fromtimestamp(live['ultimo_dato'], timezone.utc).replace(tzinfo=None)):%d/%m/%Y %H:%M}.")


if __name__ == "__main__":
    main()
