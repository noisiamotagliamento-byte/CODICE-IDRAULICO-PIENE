"""Conserva le misure della Protezione Civile e prepara gli eventi di piena per il sito.

La Protezione Civile tiene online solo gli ultimi mesi: questo programma, eseguito ogni notte da GitHub,
salva ogni giornata in archivio/ e crea in sito/eventi/ un file per ogni piena. Le piene passate le
trova da solo, controllando la portata di Venzone giorno per giorno.

    python archivio.py                                  ultimi giorni mancanti
    python archivio.py --dal 2026-01-01 --al 2026-01-31  recupera un periodo
"""
import argparse
import gzip
import json
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pandas as pd

import tagliamento as t

ARCHIVE_DIR = os.environ.get("TAGLIAMENTO_ARCHIVIO", os.path.join(t.ROOT_DIR, "archivio"))
EVENTS_DIR = os.path.join(t.ROOT_DIR, "sito", "eventi")
EVENTS_FILE = os.path.join(t.DATA_DIR, "eventi.json")
GEO_FILES = ("dem_fvg_region_terrarium.npz", "fvg_boundary.json", "bacino_tagliamento.json",
             "rivers_mghydro_tagliamento.json")

LOOKBACK_DAYS = 7   # giorni ricontrollati a ogni esecuzione
SEARCH_FROM = datetime(2025, 2, 1)   # le piene si cercano da qui: prima l'archivio online è vuoto
MAX_MINUTES = 180   # oltre questo tempo le piene rimaste si preparano la notte successiva
KEEP = re.compile(r"portata|idro(?!.*old)|livello|pioggia oraria|velocità acqua")
KEEP_RAIN_FALLBACK = re.compile(r"precipitazione 60|pluviometro")


def day_path(day: datetime) -> str:
    return os.path.join(ARCHIVE_DIR, f"{day:%Y}", f"{day:%Y-%m-%d}.json.gz")


def read_day(day: datetime):
    if not os.path.exists(day_path(day)):
        return None
    with gzip.open(day_path(day), "rt", encoding="utf-8") as f:
        return json.load(f)


def day_range(start: datetime, end: datetime) -> list:
    d = datetime(start.year, start.month, start.day)
    return [d + timedelta(days=i) for i in range((end - d).days + 1)] if end >= d else []


def save_day(day: datetime) -> None:
    """Scarica una giornata conclusa. Se era già salvata, richiede solo le stazioni che mancavano."""
    old = read_day(day) or {"stazioni": {}, "sensori": {}, "mancanti": None}
    ids = pd.read_csv(t.stations_csv())["id"].astype(int).tolist()
    todo = ids if old["mancanti"] is None else old["mancanti"]
    if not todo:
        return
    missing = []

    def one(sid):
        names = t.fetch_sensor_map(sid)
        try:
            if not names:
                raise RuntimeError("elenco sensori non disponibile")
            keep = {k: v for k, v in names.items() if KEEP.search(v)}
            if not any("pioggia oraria" in v for v in keep.values()):
                keep.update({k: v for k, v in names.items() if KEEP_RAIN_FALLBACK.search(v)})
            series = {}
            for m in t.download_day(sid, day):
                if m.get("sensor_id") in keep and m.get("value") is not None:
                    minute = int(m["dt"][11:13]) * 60 + int(m["dt"][14:16])
                    series.setdefault(str(m["sensor_id"]), []).append([minute, round(float(m["value"]), 3)])
            old["stazioni"][str(sid)] = series
            old["sensori"][str(sid)] = {str(k): v for k, v in keep.items()}
        except Exception as e:
            missing.append(sid)
            print(f"  [WARN] {day:%d/%m/%Y}, stazione {sid}: {e}")

    with ThreadPoolExecutor(t.PARALLEL_REQUESTS) as pool:
        list(pool.map(one, todo))
    if len(missing) == len(ids):
        raise RuntimeError(f"{day:%d/%m/%Y}: nessuna stazione ha risposto, giornata non salvata.")
    old["mancanti"] = missing
    os.makedirs(os.path.dirname(day_path(day)), exist_ok=True)
    with open(day_path(day), "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as f:
        f.write(json.dumps(old, separators=(",", ":"), ensure_ascii=False).encode())
    print(f"[OK] {day:%d/%m/%Y}: {len(old['stazioni'])} stazioni salvate, {len(missing)} da ritentare.")


def restore_day(day: datetime) -> bool:
    """Copia una giornata dall'archivio alla cache usata dai calcoli, così non va riscaricata."""
    data = read_day(day)
    if data is None:
        return False
    for sid, series in data["stazioni"].items():
        path = os.path.join(t.CACHE_DIR, f"measures_{sid}_{day:%Y%m%d}.json")
        if not os.path.exists(path):
            rows = [{"sensor_id": int(k), "dt": f"{day + timedelta(minutes=m):%Y-%m-%d %H:%M:%S}", "value": v}
                    for k, points in series.items() for m, v in points]
            with open(path, "w", encoding="utf-8") as f:
                json.dump(rows, f)
        names = os.path.join(t.CACHE_DIR, f"sensors_{sid}.json")
        if not os.path.exists(names):
            with open(names, "w", encoding="utf-8") as f:
                json.dump(data["sensori"][sid], f, ensure_ascii=False)
    return True


def restore(start: datetime, end: datetime) -> None:
    for day in day_range(start, end):
        restore_day(day)


def prepare_data() -> None:
    """Al primo avvio crea in data/ l'elenco delle stazioni e i file geografici mancanti."""
    os.makedirs(t.DATA_DIR, exist_ok=True)
    csv = os.path.join(t.DATA_DIR, t.STATIONS_FILE)
    if not os.path.exists(csv):
        t.build_station_list(csv)
    t.fetch_dem_grid()
    t.fetch_region_boundary()
    t.fetch_watershed_boundary()
    t.fetch_upstream_rivers_mghydro()
    for name in GEO_FILES:
        src, dst = os.path.join(t.CACHE_DIR, name), os.path.join(t.DATA_DIR, name)
        if os.path.exists(src) and not os.path.exists(dst):
            shutil.copyfile(src, dst)


# ---------------- EVENTI ----------------
def read_events() -> dict:
    with open(EVENTS_FILE, encoding="utf-8") as f:
        return json.load(f)


def _parse(text: str) -> datetime:
    return t.to_utc(datetime.strptime(text, "%Y-%m-%d %H:%M"))


def reference_flow(rule: dict, last: datetime) -> pd.Series:
    """
    Portata oraria della stazione di riferimento (Venzone) da SEARCH_FROM a oggi.
    I giorni già letti restano in archivio/portata_riferimento.json, quindi si scaricano una volta sola.
    """
    df = pd.read_csv(t.stations_csv())
    match = df[df["nome"].str.lower().str.contains(rule["stazione"].lower(), regex=False) & df["portata"]]
    if match.empty:
        print(f"[WARN] Nessuna stazione di portata con nome \"{rule['stazione']}\": piene non cercate.")
        return pd.Series(dtype=float)
    sid = int(match.iloc[0]["id"])
    path = os.path.join(ARCHIVE_DIR, "portata_riferimento.json")
    known = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        known = saved["giorni"] if saved["stazione"] == sid else {}

    sensors = [k for k, v in t.fetch_sensor_map(sid).items() if "portata" in v]
    todo = [d for d in day_range(SEARCH_FROM, last) if f"{d:%Y-%m-%d}" not in known]
    if todo:
        print(f"[INFO] Cerco le piene: {len(todo)} giorni da leggere.")

    def one(day):
        try:
            hours = [[] for _ in range(24)]
            for m in t.download_day(sid, day):
                if m.get("sensor_id") == min(sensors) and m.get("value") is not None and float(m["value"]) >= 0:
                    hours[int(m["dt"][11:13])].append(float(m["value"]))
            known[f"{day:%Y-%m-%d}"] = [round(sum(h) / len(h), 1) if h else None for h in hours]
        except Exception as e:
            print(f"  [WARN] {day:%d/%m/%Y}, stazione {sid}: {e}")

    if sensors:
        with ThreadPoolExecutor(t.PARALLEL_REQUESTS) as pool:
            list(pool.map(one, todo))
    from aggiorna_sito import write_json
    write_json(path, {"stazione": sid, "giorni": dict(sorted(known.items()))})
    points = {datetime.strptime(d, "%Y-%m-%d") + timedelta(hours=h): v
              for d, values in known.items() for h, v in enumerate(values) if v is not None}
    return pd.Series(points, dtype=float).sort_index()


def detect_events(hourly: pd.Series, rule: dict) -> list:
    """Periodi in cui la portata oraria della stazione di riferimento supera la soglia, con margini prima e dopo."""
    if hourly.empty:
        return []
    above = hourly.index[hourly >= rule["portata_m3s"]]
    found, last_available = [], hourly.index[-1]
    for ts in above:
        if found and ts - found[-1][1] <= timedelta(hours=36):
            found[-1][1] = ts
        else:
            found.append([ts, ts])
    # Una piena si pubblica quando i dati coprono anche la coda
    return [(a.to_pydatetime() - timedelta(hours=24), b.to_pydatetime() + timedelta(hours=36))
            for a, b in found if b + timedelta(hours=36) <= last_available + timedelta(hours=1)]


MONTHS = ("gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre").split()


def event_title(start: datetime, end: datetime) -> str:
    a, b = t.to_local(start + timedelta(hours=24)), t.to_local(end - timedelta(hours=36))
    if a.date() == b.date():
        return f"Piena del {a.day} {MONTHS[a.month - 1]} {a.year}"
    first = f"{a.day}" if a.month == b.month else f"{a.day} {MONTHS[a.month - 1]}"
    return f"Piena del {first}-{b.day} {MONTHS[b.month - 1]} {b.year}"


def update_events(last: datetime) -> None:
    """Aggiorna sito/eventi/: un file per evento e l'indice per il menu."""
    from aggiorna_sito import dataset, write_json
    os.makedirs(EVENTS_DIR, exist_ok=True)
    index_path = os.path.join(EVENTS_DIR, "indice.json")
    index = []
    if os.path.exists(index_path):
        with open(index_path, encoding="utf-8") as f:
            index = json.load(f)

    cfg = read_events()
    wanted = [(e["nome"], _parse(e["inizio"]), _parse(e["fine"])) for e in cfg.get("eventi", [])]
    for start, end in detect_events(reference_flow(cfg["soglia"], last), cfg["soglia"]):
        if not any(start < b and end > a for _, a, b in wanted):
            wanted.append((event_title(start, end), start, end))

    began = time.time()
    wanted.sort(key=lambda e: e[1], reverse=True)  # prima le più recenti
    for title, start, end in wanted:
        key = f"{start:%Y%m%dT%H%M}Z-{end:%Y%m%dT%H%M}Z"
        overlap = [e for e in index if e["inizio"] < end.isoformat() and e["fine"] > start.isoformat()]
        if any(e["chiave"] == key and e["titolo"] == title for e in overlap):
            continue
        if overlap and title not in [e["nome"] for e in cfg.get("eventi", [])]:
            continue  # già pubblicato: un nuovo passaggio non lo sposta
        if end > datetime.now(timezone.utc).replace(tzinfo=None):
            print(f"[INFO] {title}: ancora in corso, si pubblica quando è concluso.")
            continue
        if time.time() - began > MAX_MINUTES * 60:
            print(f"[INFO] {title}: si prepara alla prossima esecuzione.")
            continue
        try:
            restore(start, end)
            data = dataset(t.Settings(start, end), title)
        except Exception as e:
            print(f"[WARN] {title}: non pubblicata ({e}).")
            continue
        name = f"{t.to_local(start):%Y-%m-%d}.json"
        write_json(os.path.join(EVENTS_DIR, name), data)
        index = [e for e in index if e not in overlap]
        index.append({"titolo": title, "file": name, "chiave": key,
                      "inizio": start.isoformat(), "fine": end.isoformat()})
        print(f"[OK] {title}: pubblicata in sito/eventi/{name}.")
    index.sort(key=lambda e: e["inizio"], reverse=True)
    write_json(index_path, index, indent=1)


def main():
    p = argparse.ArgumentParser(description="Archivio delle misure ed eventi di piena")
    p.add_argument("--dal", default="", help="AAAA-MM-GG")
    p.add_argument("--al", default="", help="AAAA-MM-GG")
    a = p.parse_args()

    # Un giorno si archivia almeno CACHE_SETTLE_H ore dopo la sua fine
    last = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1, hours=t.CACHE_SETTLE_H)
    last = datetime(last.year, last.month, last.day)
    start = datetime.strptime(a.dal, "%Y-%m-%d") if a.dal else last - timedelta(days=LOOKBACK_DAYS - 1)
    end = min(datetime.strptime(a.al, "%Y-%m-%d"), last) if a.al else last
    if start > end:
        raise SystemExit("Il periodo non contiene giornate concluse.")

    prepare_data()
    update_events(last)
    for day in reversed(day_range(start, end)):
        save_day(day)


if __name__ == "__main__":
    main()
