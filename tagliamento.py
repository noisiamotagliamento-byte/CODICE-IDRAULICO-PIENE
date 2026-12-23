"""Scarica i dati della Protezione Civile FVG e genera il video 3D delle piene del Tagliamento."""
import io
import os
import math
import time
import json
import shutil
import hashlib
import matplotlib
import requests
import numpy as np
import pandas as pd
from PIL import Image
from dataclasses import dataclass, field
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.animation import FuncAnimation, FFMpegWriter
from matplotlib.colors import LinearSegmentedColormap, LightSource, Normalize
from matplotlib.cm import ScalarMappable
from matplotlib.lines import Line2D
from matplotlib.path import Path
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
from scipy.ndimage import zoom, gaussian_filter
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

# Se ffmpeg non è installato nel sistema usa quello del pacchetto imageio-ffmpeg (serve su Streamlit Cloud)
if shutil.which("ffmpeg") is None:
    try:
        import imageio_ffmpeg
        matplotlib.rcParams["animation.ffmpeg_path"] = imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pass  # serve solo per i video: i dati della pagina web si preparano anche senza

# ---------------- CONFIGURAZIONE ----------------
BASE_URL = "https://monitor.protezionecivile.fvg.it/api"

# data/  : file del progetto, versionati su GitHub (stazioni, parametri Manning, geografia)
# cache/ : misure scaricate, si ricrea da sola
# output/: video generati
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("TAGLIAMENTO_DATA", os.path.join(ROOT_DIR, "data"))
CACHE_DIR = os.environ.get("TAGLIAMENTO_CACHE", os.path.join(ROOT_DIR, "cache"))
OUTPUT_DIR = os.environ.get("TAGLIAMENTO_OUTPUT", os.path.join(ROOT_DIR, "output"))
os.makedirs(CACHE_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)


def geo_file(name: str) -> str:
    """Percorso di un file geografico: quello in data/ se presente, altrimenti quello in cache/."""
    bundled = os.path.join(DATA_DIR, name)
    return bundled if os.path.exists(bundled) else os.path.join(CACHE_DIR, name)


STATIONS_FILE = "stazioni_bacino_tagliamento.csv"

# Rettangolo ampio attorno al bacino, dalla Carnia e dal Fella fino alla foce
STATIONS_LAT = (45.60, 46.65)
STATIONS_LON = (12.35, 13.65)


def stations_csv():
    """Elenco stazioni più recente fra data/ (versionato) e cache/ (creato dall'app). None se manca."""
    found = [p for p in (os.path.join(DATA_DIR, STATIONS_FILE), os.path.join(CACHE_DIR, STATIONS_FILE))
             if os.path.exists(p)]
    return max(found, key=os.path.getmtime) if found else None

# Estensione geografica dell'intero Friuli-Venezia Giulia (con un minimo margine)
LON_MIN, LON_MAX = 12.28, 13.98
LAT_MIN, LAT_MAX = 45.55, 46.68

# Punto di chiusura del bacino (Latisana)
OUTLET_LAT, OUTLET_LON = 45.775, 12.996

# Cache DEM regionale, confine amministrativo FVG e parametri Manning
DEM_REGION_CACHE = geo_file("dem_fvg_region_terrarium.npz")
FVG_BOUNDARY_CACHE = geo_file("fvg_boundary.json")
MANNING_DEM_CACHE = geo_file("manning_dem_cache.json")
MANNING_H0_OFFSET = 0.1  # margine sotto il livello minimo osservato se h0 non è noto (m)
TERRARIUM_ZOOM = 9
RENDER_RES = 140

# Stile linea fiume (SPESSORE FISSO)
RIVER_LINE_WIDTH = 1

# Scaglioni discreti per la piovosità viola (da 0 al massimo visualizzato)
RAIN_LEVELS = 10

# Rilievi
TERRAIN_Z_ASPECT = 0.07
TERRAIN_VERT_EXAG = 0.025

# Palette sfondi (ardesia più chiaro, coerente con la palette dati)
BG_FIG = "#2c3545"
BG_HYDRO = "#364154"

# Palette linee portate ordinata per contrasto su sfondo #364154
FLOW_LINE_COLORS = [
    "#d89360",  # terracotta (caldo)
    "#428e6d",  # verde salvia
    "#b8e0f2",  # azzurro ghiaccio (molto luminoso)
    "#e7e1d4",  # sabbia
    "#aeb9d3",  # blu-lilla chiaro
    "#7b8fba",  # blu ardesia
]

# ---------------- LAYOUT FRAME (dimensioni e posizioni) ----------------
# Dimensione e risoluzione complessiva del singolo frame
FIG_SIZE = (9, 16)   # (larghezza, altezza) in pollici
FIG_DPI  = 120       # 9*120 = 1080 px di larghezza, 16*120 = 1920 px di altezza

# Posizione e dimensione dei riquadri: [sinistra, basso, larghezza, altezza] (0.0 -> 1.0)
AX3D_RECT          = [-0.15, 0.34, 1.30, 0.62]  # bordi fuori dal video: il taglio coincide col frame
AX_RAIN_CBAR_RECT  = [0.16,  0.375, 0.68, 0.015] # barra legenda pioggia sotto il 3D
AX_HYDRO_RECT      = [0.11,  0.04, 0.78, 0.24]  # Più alto (0.17 -> 0.24) e un filo più stretto per le etichette grandi

# Proporzioni interne e zoom del box 3D (x, y, z)
AX3D_BOX_ASPECT = [1.25, 1.08, TERRAIN_Z_ASPECT]
AX3D_ZOOM = 1.6

# Posizione (x, y assoluti nel frame: 0.0 -> 1.0) e dimensione testo di titolo e sottotitolo
TITLE_POS         = (0.5, 0.95)
TITLE_FONTSIZE    = 28
SUBTITLE_POS      = (0.5, 0.88)
SUBTITLE_FONTSIZE = 14

# Legenda del grafico inferiore (esterna, sopra il grafico)
LEGEND_LOC       = "lower center"
LEGEND_BBOX      = (0.5, 1.04)  # centrata orizzontalmente, subito sopra il bordo superiore
LEGEND_MAX_COLS  = 2            # su 9:16 con font grande, 2 colonne evitano che esca dai bordi
LEGEND_FONTSIZE  = 11.5

# Font del grafico inferiore (ottimizzati per lettura da telefono)
HYDRO_LABEL_FONTSIZE = 12.0
HYDRO_TICK_FONTSIZE  = 10.5

MAX_RAIN_STATIONS = 40
REQUEST_DELAY_S = 0.5
PARALLEL_REQUESTS = 4   # richieste contemporanee alla Protezione Civile

# ---------------- TRATTAMENTO IDROLOGICO DEI DATI ----------------
MAX_GAP_H = 3            # buchi più lunghi di così restano vuoti invece di essere interpolati (ore)
MIN_VALID_VALUES = 6     # valori minimi per tenere una stazione
CACHE_SETTLE_H = 3       # un giorno in cache è definitivo se scaricato almeno 3 ore dopo la sua fine
EST_EXCLUSION_KM = 1.0   # scarta la stima Manning se entro questa distanza c'è una portata diretta
SNAP_WARN_KM = 2.0       # avvisa se una stazione è più lontana di così dal reticolo

# Scala assoluta precipitazioni stile radar meteo (mm/h -> colore fisso)
RAIN_MIN_MMH = 0.5   # sotto questa soglia il terreno resta pulito
RAIN_ALPHA   = 0.35  # 35% di trasparenza del layer pioggia

# Valori e colori presi dal riferimento radar (inclusa la sfumatura rosso scuro tra 60 e 100)
RAIN_RADAR_STOPS = [
    (1.0,   "#00bfff"),  # ciano
    (3.0,   "#0055ff"),  # blu intenso
    (8.0,   "#00cc00"),  # verde
    (30.0,  "#ffee00"),  # giallo
    (60.0,  "#ee0000"),  # rosso
    (80.0,  "#8b0000"),  # rosso scuro
    (100.0, "#9c00a3"),  # magenta/viola
]


@dataclass(frozen=True)
class Settings:
    """Scelte di un singolo video. Le passa l'app o la riga di comando. start ed end sono in UTC."""
    start: datetime
    end: datetime
    # Passo in minuti su cui si mediano portate e livelli:
    # 60 = media oraria (smorza il rumore del radar), 15 = dato originale con i picchi istantanei
    step_min: int = 60
    # Coefficienti sulle portate dirette: testo contenuto nel nome della stazione -> moltiplicatore.
    # Latisana 0,82: taratura di Noi Siamo Tagliamento (velocità misurate e modelli). Venzone non si corregge.
    # Non toccano le stime Manning. Per il dato originale: {}
    corrections: dict = field(default_factory=lambda: {"latisana": 0.82})
    show_correction: bool = True   # aggiunge "(×0,82)" al nome in legenda
    duration_s: float = 18
    fps: int = 10

    def __post_init__(self):
        if self.end - self.start < timedelta(hours=6):
            raise ValueError("Il periodo deve durare almeno 6 ore.")

    @property
    def total_frames(self) -> int:
        return max(2, int(round(self.duration_s * self.fps)))

    @property
    def output_path(self) -> str:
        """Il nome dipende da tutte le scelte: impostazioni diverse non si sovrascrivono."""
        key = json.dumps([self.step_min, sorted(self.corrections.items()), self.show_correction,
                          self.duration_s, self.fps, f"{self.start:%M}{self.end:%M}"])
        tag = hashlib.sha1(key.encode()).hexdigest()[:6]
        return os.path.join(OUTPUT_DIR, f"tagliamento_{self.start:%Y%m%d_%H}-{self.end:%Y%m%d_%H}_{tag}.mp4")


# La Protezione Civile fornisce gli orari in UTC; video e pagina web mostrano l'ora italiana
LOCAL_TZ = ZoneInfo("Europe/Rome")


def to_utc(local_time: datetime) -> datetime:
    """Ora italiana -> ora dei dati (UTC), entrambe senza indicazione di fuso."""
    return local_time.replace(tzinfo=LOCAL_TZ).astimezone(timezone.utc).replace(tzinfo=None)


def to_local(data_time: datetime) -> datetime:
    """Ora dei dati (UTC) -> ora italiana, entrambe senza indicazione di fuso."""
    return data_time.replace(tzinfo=timezone.utc).astimezone(LOCAL_TZ).replace(tzinfo=None)


def _no_progress(fraction: float, text: str) -> None:
    pass


OVERPASS_MIRRORS = [
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
]


# ---------------- HELPER RETE E MANNING ----------------
def _get_json_with_retry(url: str, params=None, headers=None, timeout: int = 25, retries: int = 2):
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code in (429, 503) and attempt < retries:
                time.sleep(2.5 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except (requests.exceptions.ReadTimeout, requests.exceptions.ConnectionError):
            if attempt < retries:
                time.sleep(2.0 * (attempt + 1))
                continue
            raise


def load_manning_cache(cache_path=MANNING_DEM_CACHE) -> dict:
    """Carica i parametri Manning/Gauckler-Strickler precalcolati dal file JSON in cache."""
    if not os.path.exists(cache_path):
        print(f"[WARN] Cache Manning non trovata in {cache_path}: verranno usate solo le stazioni con portata diretta.")
        return {}
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        print(f"[CACHE] Parametri Manning caricati ({len(data)} stazioni) da {cache_path}.")
        return data
    except Exception as e:
        print(f"[WARN] Errore lettura cache Manning ({cache_path}): {e}")
        return {}


def manning_flow_from_level(levels_m, slope_s, b, z, n, h0):
    """
    Stima la portata Q (m³/s) dal livello idrometrico (m) con Manning/Gauckler-Strickler
    su sezione trapezoidale: A = (b + z*h)*h, P = b + 2*h*sqrt(1 + z^2).
    """
    h = np.maximum(0.0, np.asarray(levels_m, dtype=float) - h0)
    area = (b + z * h) * h
    wet_perim = b + 2.0 * h * math.sqrt(1.0 + z * z)
    hyd_radius = np.where(wet_perim > 0, area / wet_perim, 0.0)
    return (1.0 / n) * area * (hyd_radius ** (2.0 / 3.0)) * math.sqrt(slope_s)


# ---------------- 1. CONFINE REGIONALE FVG + DEM REALE IN CACHE ----------------
def fetch_region_boundary(cache_path=FVG_BOUNDARY_CACHE) -> list:
    """Scarica e mette in cache il poligono reale del Friuli-Venezia Giulia da Nominatim/OSM."""
    if os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8") as f:
            geojson = json.load(f)
        print(f"[CACHE] Confine regionale FVG caricato da {cache_path}.")
    else:
        print("[INFO] Download confine reale Friuli-Venezia Giulia (Nominatim/OSM)...")
        url = "https://nominatim.openstreetmap.org/search"
        params = {
            "q": "Friuli-Venezia Giulia, Italy",
            "format": "geojson",
            "polygon_geojson": 1,
            "limit": 1,
        }
        headers = {"User-Agent": "TagliamentoBasin3D/1.0 (visualizzazione didattica FVG)"}
        geojson = _get_json_with_retry(url, params=params, headers=headers, timeout=30, retries=2)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(geojson, f)
        print(f"[OK] Confine regionale FVG salvato in {cache_path}.")

    rings = []
    for feat in geojson.get("features", []):
        geom = feat.get("geometry", {})
        gtype = geom.get("type")
        coords = geom.get("coordinates", [])
        if gtype == "Polygon" and coords:
            rings.append(np.array(coords[0], dtype=float))
        elif gtype == "MultiPolygon":
            for poly in coords:
                if poly:
                    rings.append(np.array(poly[0], dtype=float))
    print(f"[OK] Estratti {len(rings)} poligoni di confine regionale FVG.")
    return rings


def build_region_mask(LON, LAT, rings) -> np.ndarray:
    """Restituisce una maschera booleana (True dentro il FVG, False fuori)."""
    pts = np.column_stack([LON.ravel(), LAT.ravel()])
    mask = np.zeros(len(pts), dtype=bool)
    for ring in rings:
        if len(ring) >= 3:
            mask |= Path(ring[:, :2]).contains_points(pts)
    return mask.reshape(LON.shape)


def _deg2num(lat_deg, lon_deg, z):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** z
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return xtile, ytile


def _num2deg(xtile, ytile, z):
    n = 2.0 ** z
    lon_deg = xtile / n * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1 - 2 * ytile / n)))
    return math.degrees(lat_rad), lon_deg


def fetch_dem_grid(n=RENDER_RES, cache_file=DEM_REGION_CACHE, z=TERRARIUM_ZOOM):
    """Scarica e mette in cache l'orografia completa della regione FVG."""
    if os.path.exists(cache_file):
        data = np.load(cache_file)
        print(f"[CACHE] DEM regionale FVG caricato da {cache_file} ({data['Z'].shape[0]}x{data['Z'].shape[1]}).")
        return data["LON"], data["LAT"], data["Z"]

    x0, y0 = _deg2num(LAT_MAX, LON_MIN, z)
    x1, y1 = _deg2num(LAT_MIN, LON_MAX, z)
    tiles_x, tiles_y = x1 - x0 + 1, y1 - y0 + 1
    mosaic = np.zeros((tiles_y * 256, tiles_x * 256), dtype=np.float32)

    print(f"[INFO] Download DEM reale Terrarium FVG ({tiles_x * tiles_y} tile, zoom {z})...")
    for iy, ty in enumerate(range(y0, y1 + 1)):
        for ix, tx in enumerate(range(x0, x1 + 1)):
            url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{tx}/{ty}.png"
            r = requests.get(url, timeout=20)
            r.raise_for_status()
            img = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), dtype=np.float32)
            elev = (img[..., 0] * 256.0 + img[..., 1] + img[..., 2] / 256.0) - 32768.0
            mosaic[iy*256:(iy+1)*256, ix*256:(ix+1)*256] = elev

    lat_top, lon_left = _num2deg(x0, y0, z)
    lat_bot, lon_right = _num2deg(x1 + 1, y1 + 1, z)
    h, w = mosaic.shape
    c0 = int((LON_MIN - lon_left) / (lon_right - lon_left) * w)
    c1 = int((LON_MAX - lon_left) / (lon_right - lon_left) * w)
    r0 = int((lat_top - LAT_MAX) / (lat_top - lat_bot) * h)
    r1 = int((lat_top - LAT_MIN) / (lat_top - lat_bot) * h)
    cropped = np.flipud(np.maximum(0.0, mosaic[max(0, r0):min(h, r1), max(0, c0):min(w, c1)]))

    zy, zx = n / cropped.shape[0], n / cropped.shape[1]
    Z = gaussian_filter(zoom(cropped, (zy, zx), order=1), sigma=0.45)
    LON, LAT = np.meshgrid(np.linspace(LON_MIN, LON_MAX, n), np.linspace(LAT_MIN, LAT_MAX, n))

    np.savez_compressed(cache_file, LON=LON, LAT=LAT, Z=Z)
    print(f"[OK] DEM regionale FVG salvato in {cache_file} (quota max {Z.max():.0f} m, {n}x{n}).")
    return LON, LAT, Z


def sample_elevation(LON, LAT, Z, pts_lon, pts_lat):
    """Quota del terreno nei punti dati (interpolazione bilineare sulla griglia)."""
    lons_1d, lats_1d = LON[0, :], LAT[:, 0]
    lo, la = np.asarray(pts_lon, dtype=float), np.asarray(pts_lat, dtype=float)
    ix = np.clip(np.searchsorted(lons_1d, lo), 1, len(lons_1d) - 1)
    iy = np.clip(np.searchsorted(lats_1d, la), 1, len(lats_1d) - 1)
    tx = (lo - lons_1d[ix - 1]) / np.maximum(1e-9, lons_1d[ix] - lons_1d[ix - 1])
    ty = (la - lats_1d[iy - 1]) / np.maximum(1e-9, lats_1d[iy] - lats_1d[iy - 1])
    z00, z10 = Z[iy - 1, ix - 1], Z[iy - 1, ix]
    z01, z11 = Z[iy, ix - 1], Z[iy, ix]
    return (1 - ty) * ((1 - tx) * z00 + tx * z10) + ty * ((1 - tx) * z01 + tx * z11)


# ---------------- 2. BACINO IDROGRAFICO REALE (MGHYDRO) ----------------
def fetch_watershed_boundary(lat=OUTLET_LAT, lon=OUTLET_LON) -> list:
    cache_path = geo_file("bacino_tagliamento.json")
    if os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8") as f:
            geojson = json.load(f)
        print(f"[CACHE] Bacino idrografico caricato da {cache_path}.")
    else:
        url = f"https://mghydro.com/app/watershed_api?lat={lat}&lng={lon}&precision=high"
        print("[INFO] Download poligono reale del bacino del Tagliamento (mghydro / MERIT-Hydro)...")
        geojson = _get_json_with_retry(url, timeout=45, retries=2)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(geojson, f)
        print(f"[OK] Bacino salvato in {cache_path}.")

    rings = []
    for feat in geojson.get("features", []):
        geom = feat.get("geometry", {})
        gtype = geom.get("type")
        coords = geom.get("coordinates", [])
        if gtype == "Polygon" and coords:
            rings.append(np.array(coords[0], dtype=float))
        elif gtype == "MultiPolygon":
            for poly in coords:
                if poly:
                    rings.append(np.array(poly[0], dtype=float))
    print(f"[OK] Estratti {len(rings)} poligoni reali di contorno bacino.")
    return rings


# ---------------- 3. RETE FLUVIALE COMPLETA DEL BACINO ----------------
def _chain_segments(ways_coords: list) -> list:
    if not ways_coords:
        return []
    remaining = [np.array(w, dtype=float) for w in ways_coords if len(w) >= 2]
    chains = []
    tol = 1e-4

    while remaining:
        current = remaining.pop(0)
        extended = True
        while extended:
            extended = False
            for i, seg in enumerate(remaining):
                if np.linalg.norm(current[-1] - seg[0]) < tol:
                    current = np.vstack([current, seg[1:]])
                    remaining.pop(i)
                    extended = True
                    break
                elif np.linalg.norm(current[-1] - seg[-1]) < tol:
                    current = np.vstack([current, seg[-2::-1]])
                    remaining.pop(i)
                    extended = True
                    break
                elif np.linalg.norm(current[0] - seg[-1]) < tol:
                    current = np.vstack([seg[:-1], current])
                    remaining.pop(i)
                    extended = True
                    break
                elif np.linalg.norm(current[0] - seg[0]) < tol:
                    current = np.vstack([seg[:0:-1], current])
                    remaining.pop(i)
                    extended = True
                    break
        chains.append(current)
    return chains


def fetch_river_chains(river_name: str, bbox: str) -> list:
    cache_path = geo_file(f"river_chains_{river_name.lower()}.json")
    if os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        chains = [np.array(c, dtype=float) for c in raw]
        print(f"[CACHE] Tracciato reale {river_name} caricato ({len(chains)} rami, {sum(len(c) for c in chains)} punti).")
        return chains

    query = f"""
    [out:json][timeout:30];
    way["waterway"="river"]["name"="{river_name}"]({bbox});
    out geom;
    """
    headers = {
        "User-Agent": "TagliamentoBasin3D/1.0 (visualizzazione didattica FVG)",
        "Accept": "application/json",
    }

    for mirror in OVERPASS_MIRRORS:
        try:
            print(f"[INFO] Query Overpass per {river_name} su {mirror}...")
            r = requests.post(mirror, data={"data": query}, headers=headers, timeout=35)
            r.raise_for_status()
            elements = r.json().get("elements", [])
            ways = [[(pt["lon"], pt["lat"]) for pt in el.get("geometry", [])] for el in elements]
            chains = _chain_segments(ways)
            if chains:
                chains = [c for c in chains if len(c) >= 4]
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump([c.tolist() for c in chains], f)
                print(f"[OK] {river_name} salvato ({len(chains)} rami, {sum(len(c) for c in chains)} punti).")
                return chains
        except Exception as e:
            print(f"  [WARN] Mirror fallito ({mirror}): {e}")
    return []


def fetch_upstream_rivers_mghydro(lat=OUTLET_LAT, lon=OUTLET_LON) -> list:
    cache_path = geo_file("rivers_mghydro_tagliamento.json")
    if os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8") as f:
            geojson = json.load(f)
        print(f"[CACHE] Rete idrografica completa caricata da {cache_path}.")
    else:
        url = f"https://mghydro.com/app/upstream_rivers_api?lat={lat}&lng={lon}&precision=high"
        print("[INFO] Download intera rete fluviale del bacino (mghydro upstream_rivers_api)...")
        geojson = _get_json_with_retry(url, timeout=45, retries=2)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(geojson, f)
        print(f"[OK] Rete idrografica salvata in {cache_path}.")

    chains = []
    for feat in geojson.get("features", []):
        geom = feat.get("geometry", {})
        gtype = geom.get("type")
        coords = geom.get("coordinates", [])
        if gtype == "LineString" and len(coords) >= 2:
            chains.append(np.array(coords, dtype=float))
        elif gtype == "MultiLineString":
            for ls in coords:
                if len(ls) >= 2:
                    chains.append(np.array(ls, dtype=float))
    print(f"[OK] Estratti {len(chains)} tratti dalla rete idrografica del bacino.")
    return chains


# ---------------- 4. DOWNLOAD DATI REALI PROT. CIV. FVG + CACHE ----------------
def fetch_sensor_map(station_id: int, refresh: bool = False) -> dict:
    cache_path = os.path.join(CACHE_DIR, f"sensors_{station_id}.json")
    if os.path.exists(cache_path) and not refresh:
        with open(cache_path, "r", encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items()}
    try:
        payload = _get_json_with_retry(f"{BASE_URL}/stations/{station_id}/sensors", timeout=15)
        items = payload.get("sensors", payload if isinstance(payload, list) else [])
        sensor_map = {
            int(it.get("id", it.get("sensor_id"))): str(it.get("name", it.get("description", ""))).lower()
            for it in items if it.get("id", it.get("sensor_id")) is not None
        }
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(sensor_map, f, ensure_ascii=False)
        return sensor_map
    except Exception:
        return {}


def build_station_list(out_path: str = None, progress=_no_progress) -> pd.DataFrame:
    """
    Chiede alla Protezione Civile quali stazioni ci sono attorno al bacino e che cosa misurano,
    e salva l'elenco in CSV (in cache/ se out_path non è indicato).
    """
    payload = _get_json_with_retry(f"{BASE_URL}/stations", timeout=20)
    nearby = [
        s for s in payload.get("stations", [])
        if s.get("lat") is not None and s.get("lon") is not None
        and STATIONS_LAT[0] <= float(s["lat"]) <= STATIONS_LAT[1]
        and STATIONS_LON[0] <= float(s["lon"]) <= STATIONS_LON[1]
    ]
    if not nearby:
        raise RuntimeError("La Protezione Civile non ha restituito stazioni nel rettangolo del bacino.")

    old_path = stations_csv()
    old = pd.read_csv(old_path).set_index("id", drop=False) if old_path else pd.DataFrame()

    records, failed = [], []
    for i, s in enumerate(nearby, start=1):
        sid = int(s["id"])
        progress(i / len(nearby), f"Sensori della stazione {i} di {len(nearby)}: {s.get('name')}")
        names = " | ".join(fetch_sensor_map(sid, refresh=True).values())
        time.sleep(0.05)  # evita di sovraccaricare l'API
        if not names:
            # Nessuna risposta: tiene la riga del vecchio elenco invece di perdere la stazione
            failed.append(str(s.get("name")))
            if sid in old.index:
                records.append(old.loc[sid].to_dict())
            continue
        kinds = {
            "portata": any(k in names for k in ("portata", "flow", "discharge", "mc/s")),
            "idrometro": any(k in names for k in ("idro", "livello", "level")),
            "pluviometro": any(k in names for k in ("pluvio", "pioggia", "rain", "prec")),
        }
        if any(kinds.values()):
            records.append({"id": sid, "nome": s.get("name"), "lat": round(float(s["lat"]), 4),
                            "lon": round(float(s["lon"]), 4), "alt_m": s.get("alt"), **kinds})

    if failed:
        print(f"[WARN] {len(failed)} stazioni senza risposta sui sensori: {', '.join(failed)}")
    if len(failed) > len(nearby) * 0.2:
        raise RuntimeError(f"{len(failed)} stazioni su {len(nearby)} non hanno risposto: "
                           "elenco non salvato, riprova più tardi.")

    df = pd.DataFrame(records).sort_values(["portata", "idrometro", "nome"], ascending=[False, False, True])
    out_path = out_path or os.path.join(CACHE_DIR, STATIONS_FILE)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    df.to_csv(out_path, index=False)
    print(f"[OK] Elenco di {len(df)} stazioni salvato in {out_path}.")
    return df


def _day_cache_is_final(path: str, day: datetime) -> bool:
    """True se il file è stato scritto a giornata conclusa, oppure da meno di 10 minuti."""
    day_end = (day + timedelta(days=1)).replace(tzinfo=timezone.utc).timestamp()
    written = os.path.getmtime(path)
    return written >= day_end + CACHE_SETTLE_H * 3600 or time.time() - written < 600


def _pick_sensor(df: pd.DataFrame, pattern: str):
    """
    Restituisce la serie temporale di UN solo sensore fra quelli il cui nome corrisponde a pattern.
    Alcune stazioni hanno più idrometri (a Venzone: Idrometro, _2, _3) con quote diverse: mediarli
    fra loro darebbe un livello che non corrisponde a nessuno strumento.
    """
    cand = df[df["sensor_name"].str.contains(pattern, regex=True)]
    groups = [(("old" in g["sensor_name"].iloc[0], len(g["sensor_name"].iloc[0]), sid), g)
              for sid, g in cand.groupby("sensor_id") if len(g) >= MIN_VALID_VALUES]
    if not groups:
        return None
    best = min(groups, key=lambda x: x[0])[1]
    return best.set_index("time")["value"].groupby(level=0).last().sort_index()


def _hourly_rain(df: pd.DataFrame):
    """
    Altezza di pioggia (mm) caduta nell'ora che TERMINA all'istante indicato = intensità media in mm/h.
    Ordine di preferenza: pioggia oraria, cumulata mobile a 60 minuti, somma degli incrementi del pluviometro.
    """
    s = _pick_sensor(df, "pioggia oraria")
    if s is None:
        s = _pick_sensor(df, "precipitazione 60")
    if s is None:
        inc = _pick_sensor(df, "pluviometro|^rr$|pioggia|rain")
        if inc is None:
            return None
        s = inc.resample("1h", closed="right", label="right").sum(min_count=1)
    return s


def _interp_at(target_idx, s: pd.Series, max_gap_h: float) -> np.ndarray:
    """Interpola s sugli istanti richiesti; NaN dove manca un dato entro max_gap_h."""
    s = s.dropna()
    if s.empty:
        return np.full(len(target_idx), np.nan)
    t0 = target_idx[0]
    src = (s.index - t0) / pd.Timedelta(hours=1)
    src = np.asarray(src, dtype=float)
    tgt = np.asarray((target_idx - t0) / pd.Timedelta(hours=1), dtype=float)
    out = np.interp(tgt, src, s.to_numpy(dtype=float))
    right = np.clip(np.searchsorted(src, tgt), 0, len(src) - 1)
    left = np.clip(np.searchsorted(src, tgt, side="right") - 1, 0, len(src) - 1)
    inside = (src[right] - src[left] <= max_gap_h) & (tgt >= src[0]) & (tgt <= src[-1])
    near_edge = np.minimum(np.abs(tgt - src[right]), np.abs(tgt - src[left])) <= 1.0
    return np.where(inside | near_edge, out, np.nan)


def download_day(station_id: int, day: datetime) -> list:
    """Misure di una stazione in una giornata (UTC), come le fornisce la Protezione Civile."""
    d = day.strftime("%Y-%m-%d")
    payload = _get_json_with_retry(f"{BASE_URL}/stations/{station_id}/measures",
                                   params={"from": f"{d} 00:00:00", "to": f"{d} 23:59:59"}, timeout=20)
    return payload.get("measures", [])


def prefetch(station_ids, start: datetime, end: datetime, progress=_no_progress) -> None:
    """Scarica in cache le giornate mancanti, PARALLEL_REQUESTS alla volta. Gli errori si gestiscono dopo."""
    first = datetime(start.year, start.month, start.day)
    days = [first + timedelta(days=i) for i in range((end - first).days + 1)]

    def one(station_id):
        fetch_sensor_map(station_id)
        for day in days:
            path = os.path.join(CACHE_DIR, f"measures_{station_id}_{day:%Y%m%d}.json")
            if os.path.exists(path) and _day_cache_is_final(path, day):
                continue
            try:
                data = download_day(station_id, day)
            except Exception:
                continue
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)

    ids = [int(i) for i in station_ids]
    with ThreadPoolExecutor(PARALLEL_REQUESTS) as pool:
        for i, _ in enumerate(pool.map(one, ids), start=1):
            progress(i / len(ids), f"Scarico i dati: stazione {i} di {len(ids)}")


def fetch_station_series(station_id: int, sensor_map: dict, cfg: Settings):
    """
    Cache giornaliera: riusa tutti i giorni già salvati in cache_fvg
    (inclusi eventuali vecchi file measures_{id}{from}{to}.json solo se completi)
    e scarica dall'API solo i giorni mancanti.
    """
    days = []
    cur = cfg.start.replace(hour=0, minute=0, second=0, microsecond=0)
    last_day = cfg.end.replace(hour=0, minute=0, second=0, microsecond=0)
    while cur <= last_day:
        days.append(cur)
        cur += timedelta(days=1)

    all_measures = []
    downloaded_any = False
    legacy_measures = None

    for day in days:
        day_tag = day.strftime("%Y%m%d")
        day_cache = os.path.join(CACHE_DIR, f"measures_{station_id}_{day_tag}.json")

        stale_data = None
        if os.path.exists(day_cache):
            with open(day_cache, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if _day_cache_is_final(day_cache, day):
                all_measures.extend(cached)
                continue
            stale_data = cached  # scaricato a giornata in corso: va aggiornato

        if legacy_measures is None:
            legacy_measures = []
            prefix = f"measures_{station_id}_"
            for fname in os.listdir(CACHE_DIR):
                if fname.startswith(prefix) and fname.endswith(".json") and len(fname) > len(prefix) + 13:
                    try:
                        with open(os.path.join(CACHE_DIR, fname), "r", encoding="utf-8") as f:
                            legacy_measures.extend(json.load(f))
                    except Exception:
                        pass

        day_str = day.strftime("%Y-%m-%d")
        from_legacy = [m for m in legacy_measures if str(m.get("dt", "")).startswith(day_str)]
        # Usa la vecchia cache solo se copre l'intera giornata (da 00-01 fino ad almeno le 22:00)
        if from_legacy:
            hrs = [str(m.get("dt", ""))[11:13] for m in from_legacy if len(str(m.get("dt", ""))) >= 13]
            if hrs and min(hrs) <= "01" and max(hrs) >= "22":
                with open(day_cache, "w", encoding="utf-8") as f:
                    json.dump(from_legacy, f)
                all_measures.extend(from_legacy)
                continue

        try:
            day_data = download_day(station_id, day)
        except Exception as e:
            if stale_data is None:
                raise
            print(f"\n  [WARN] Stazione {station_id}, {day_str}: aggiornamento fallito ({e}), uso la cache parziale.")
            all_measures.extend(stale_data)
            continue
        with open(day_cache, "w", encoding="utf-8") as f:
            json.dump(day_data, f)
        all_measures.extend(day_data)
        downloaded_any = True

    from_cache = not downloaded_any
    if not all_measures:
        return pd.DataFrame(), from_cache

    df = pd.DataFrame(all_measures)
    if "dt" not in df.columns or "value" not in df.columns:
        return pd.DataFrame(), from_cache

    df["time"] = pd.to_datetime(df["dt"], errors="coerce")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["time", "value"])
    df = df.drop_duplicates(subset=["sensor_id", "dt"]).sort_values("time")

    # Intervalli di calcolo [t, t + passo). L'ultimo intervallo viene letto per intero.
    step = pd.Timedelta(minutes=cfg.step_min)
    idx = pd.date_range(
        cfg.start.replace(minute=0, second=0, microsecond=0),
        cfg.end.replace(minute=0, second=0, microsecond=0),
        freq=step,
    )
    df = df[(df["time"] >= idx[0]) & (df["time"] <= idx[-1] + pd.Timedelta(hours=1))].copy()
    if df.empty:
        return pd.DataFrame(), from_cache

    df["sensor_name"] = df["sensor_id"].map(sensor_map).fillna("")

    # Ogni valore rappresenta il proprio intervallo, quindi l'istante associato è il centro
    centers = idx + step / 2
    out = pd.DataFrame(index=centers)
    out.attrs["last_time"] = df["time"].max()
    max_gap_steps = max(1, int(MAX_GAP_H * 60 / cfg.step_min))

    # Pioggia: il valore registrato all'ora T è caduto fra T-1h e T, quindi va riferito a T-30 min
    s_rain = _hourly_rain(df[(df["value"] >= 0) & (df["value"] < 250)])
    if s_rain is not None:
        s_rain.index = s_rain.index - pd.Timedelta(minutes=30)
        out["rain_mm"] = _interp_at(centers, s_rain, MAX_GAP_H + 1)
    else:
        out["rain_mm"] = np.nan

    def _binned(series):
        if series is None:
            return np.nan
        s = series.resample(step).mean().reindex(idx)
        gap_id = s.notna().cumsum()
        gap_len = s.isna().groupby(gap_id).transform("sum")
        filled = s.interpolate(limit_area="inside")
        return filled.where(s.notna() | (gap_len <= max_gap_steps)).to_numpy()

    out["flow_m3s"] = _binned(_pick_sensor(df[df["value"] >= 0], "portata|flow|discharge|mc/s"))
    out["level_m"] = _binned(_pick_sensor(df[df["value"] > -50], "idro|livello|level"))
    return out, from_cache


def flow_correction_for(name: str, corrections: dict) -> float:
    """Coefficiente da applicare alla portata diretta della stazione (1.0 se non previsto)."""
    low = name.lower()
    return next((float(k) for key, k in corrections.items() if key in low), 1.0)


def choose_stations(csv_path: str = None, progress=_no_progress) -> pd.DataFrame:
    """Stazioni usate dal video e dalla pagina: portate, idrometri con parametri Manning, pluviometri."""
    csv_path = csv_path or stations_csv()
    if csv_path is None or not os.path.exists(csv_path):
        print("[INFO] Elenco stazioni assente: lo creo dai dati della Protezione Civile.")
        build_station_list(progress=progress)
        csv_path = stations_csv()

    manning_cache = load_manning_cache()
    manning_ids = {int(k) for k in manning_cache.keys()}

    df_st = pd.read_csv(csv_path)
    df_st = df_st[
        (df_st["lat"] >= LAT_MIN) & (df_st["lat"] <= LAT_MAX) &
        (df_st["lon"] >= LON_MIN) & (df_st["lon"] <= LON_MAX)
    ].copy()

    flow_st = df_st[df_st["portata"] == True]
    if manning_ids:
        idro_st = df_st[
            (df_st["idrometro"] == True) &
            (df_st["portata"] == False) &
            (df_st["id"].isin(manning_ids))
        ]
    else:
        idro_st = df_st.iloc[0:0]  # senza parametri Manning il livello non è convertibile in portata

    rain_only = df_st[(df_st["pluviometro"] == True) & (df_st["portata"] == False) & (df_st["idrometro"] == False)]
    if MAX_RAIN_STATIONS is not None and len(rain_only) > MAX_RAIN_STATIONS:
        rain_only = rain_only.sample(MAX_RAIN_STATIONS, random_state=42)

    print(f"[INFO] Scelte {len(flow_st)} stazioni di portata, {len(idro_st)} idrometri Manning, {len(rain_only)} pluviometri.")
    return pd.concat([flow_st, idro_st, rain_only]).drop_duplicates(subset=["id"])


def load_basin(cfg: Settings, csv_path: str = None, progress=_no_progress):
    selected = choose_stations(csv_path, progress)

    prefetch(selected["id"], cfg.start, cfg.end, progress)
    rain_records, flow_records = [], []
    cache_hits = 0
    api_hits = 0

    for idx, (_, row) in enumerate(selected.iterrows(), start=1):
        sid, name = int(row["id"]), str(row["nome"])
        lat, lon = float(row["lat"]), float(row["lon"])
        try:
            s_map = fetch_sensor_map(sid)
            ts_df, from_cache = fetch_station_series(sid, s_map, cfg)
            if from_cache:
                cache_hits += 1
            else:
                api_hits += 1

            if not ts_df.empty:
                if ts_df["rain_mm"].notna().sum() >= MIN_VALID_VALUES:
                    rain_records.append({
                        "id": sid, "name": name, "lat": lat, "lon": lon, "last_time": ts_df.attrs["last_time"],
                        "series": ts_df["rain_mm"],
                    })
                if ts_df["flow_m3s"].notna().sum() >= MIN_VALID_VALUES:
                    k_corr = flow_correction_for(name, cfg.corrections)
                    flow_records.append({
                        "id": sid, "name": name, "lat": lat, "lon": lon, "last_time": ts_df.attrs["last_time"], "kind": "portata",
                        "correction": k_corr,
                        "series": ts_df["flow_m3s"] * k_corr,
                    })
                elif ts_df["level_m"].notna().sum() >= MIN_VALID_VALUES:
                    flow_records.append({
                        "id": sid, "name": name, "lat": lat, "lon": lon, "last_time": ts_df.attrs["last_time"], "kind": "idrometro",
                        "series": ts_df["level_m"],
                    })

            if not from_cache:
                time.sleep(REQUEST_DELAY_S)
        except Exception as e:
            print(f"\n  [WARN] {name} (ID {sid}): {e}")

    if not rain_records or not flow_records:
        raise RuntimeError("Nessun dato utile di pioggia o di portata nel periodo scelto.")
    all_times = sorted(rain_records[0]["series"].index)
    print(
        f"[OK] Pronti {len(rain_records)} pluviometri e {len(flow_records)} stazioni idro/portata "
        f"(cache: {cache_hits}, API: {api_hits})."
    )
    return all_times, rain_records, flow_records


def interpolate_records(times, records, total_frames):
    """Interpola linearmente le serie su esattamente total_frames istanti equidistanti."""
    n = len(times)
    orig_t = np.arange(n)
    fine_t = np.linspace(0, n - 1, total_frames)
    fine_times = [
        times[-1] if int(ft) >= n - 1 else times[int(ft)] + (times[int(ft) + 1] - times[int(ft)]) * (ft - int(ft))
        for ft in fine_t
    ]
    fine_recs = [{**rec, "vals": np.interp(fine_t, orig_t, rec["series"].to_numpy(dtype=float))} for rec in records]
    return fine_times, fine_recs


def precompute_idw_weights(lons, lats, st_lons, st_lats, smoothing=0.012):
    """Pesi IDW (non normalizzati) punto x stazione: dipendono solo dalla geometria, si calcolano una volta."""
    dx = np.asarray(lons)[:, None] - st_lons
    dy = np.asarray(lats)[:, None] - st_lats
    return 1.0 / (dx * dx + dy * dy + smoothing)


def weighted_mean(weights, values):
    """Media pesata che esclude le stazioni senza dato (NaN) nell'istante considerato."""
    ok = np.isfinite(values)
    if ok.all():
        return (weights @ values) / weights.sum(axis=-1)
    if not ok.any():
        return np.zeros(weights.shape[0])
    return (weights[:, ok] @ values[ok]) / np.maximum(weights[:, ok].sum(axis=-1), 1e-300)


def network_distances(chains, st_lons, st_lats, cos_lat, snap_tol_km=0.25):
    """
    Distanza lungo il reticolo fluviale (km) fra ogni punto dei fiumi e ogni stazione,
    così una stazione in una valle non influenza un corso d'acqua nella valle vicina.
    Restituisce (matrice n_punti x n_stazioni, intervallo di righe di ogni tratto).
    """
    def to_xy_km(lons, lats):
        x = (np.asarray(lons) - OUTLET_LON) * 111.32 * cos_lat
        y = (np.asarray(lats) - OUTLET_LAT) * 111.32
        return np.column_stack([x, y])

    all_pts_xy = []
    chain_ranges = []
    idx = 0
    for c in chains:
        xy = to_xy_km(c[:, 0], c[:, 1])
        all_pts_xy.append(xy)
        chain_ranges.append((idx, idx + len(xy)))
        idx += len(xy)

    if idx == 0:
        return np.zeros((0, len(st_lons))), chain_ranges

    pts_xy = np.vstack(all_pts_xy)
    n_nodes = len(pts_xy)

    # Archi tra punti consecutivi di ogni tratto
    chain_id = np.repeat(np.arange(len(chains)), [e - s for s, e in chain_ranges])
    k = np.flatnonzero(chain_id[1:] == chain_id[:-1])
    seq = np.column_stack([k, k + 1])

    # Collega fra loro tratti DIVERSI alle confluenze (entro snap_tol_km). I punti dello stesso
    # tratto sono già collegati in sequenza: unirli di nuovo taglierebbe i meandri.
    tree = cKDTree(pts_xy)
    pairs = tree.query_pairs(r=snap_tol_km, output_type="ndarray")
    pairs = pairs[chain_id[pairs[:, 0]] != chain_id[pairs[:, 1]]]

    # Ogni arco compare una volta sola: csr_matrix somma i doppioni e raddoppierebbe la distanza
    edges = np.vstack([seq, pairs])
    d = np.maximum(np.hypot(*(pts_xy[edges[:, 1]] - pts_xy[edges[:, 0]]).T), 1e-4)
    graph = csr_matrix((d, (edges[:, 0], edges[:, 1])), shape=(n_nodes, n_nodes))

    # Aggancia ogni stazione al nodo fluviale più vicino
    st_xy = to_xy_km(st_lons, st_lats)
    snap_km, st_nodes = tree.query(st_xy)
    for i in np.flatnonzero(snap_km > SNAP_WARN_KM):
        print(f"  [WARN] Stazione a ({st_lats[i]:.4f}, {st_lons[i]:.4f}) distante {snap_km[i]:.1f} km dal reticolo.")

    # Matrice distanze sul reticolo: shape (n_stazioni, n_nodi)
    dist_net = dijkstra(graph, directed=False, indices=st_nodes)

    # Fallback euclideo SOLO per eventuali nodi isolati
    if np.isinf(dist_net).any():
        dx = pts_xy[None, :, 0] - st_xy[:, None, 0]
        dy = pts_xy[None, :, 1] - st_xy[:, None, 1]
        dist_eucl = np.hypot(dx, dy)
        dist_net = np.where(np.isfinite(dist_net), dist_net, dist_eucl * 3.0)

    return dist_net.T, chain_ranges


def precompute_network_idw_weights(chains, st_lons, st_lats, cos_lat, snap_tol_km=0.25, smoothing_km2=4.0, power=2.5):
    """Pesi IDW lungo la rete: una matrice (n_punti, n_stazioni) per ogni tratto, con righe che sommano a 1."""
    dist, chain_ranges = network_distances(chains, st_lons, st_lats, cos_lat, snap_tol_km)
    w = 1.0 / ((dist ** 2) + smoothing_km2) ** (power / 2.0)
    w /= np.maximum(w.sum(axis=1, keepdims=True), 1e-12)
    return [w[start:end] for start, end in chain_ranges]


def basin_mean_rain(LON, LAT, basin_rings, st_lons, st_lats, rain_mat):
    """Pioggia media areale (mm/h) sulle celle del bacino, con la stessa IDW usata per la mappa."""
    inside = build_region_mask(LON, LAT, basin_rings)
    if not inside.any():
        return np.nanmean(rain_mat, axis=0)
    w = precompute_idw_weights(LON[inside], LAT[inside], st_lons, st_lats)
    return np.array([weighted_mean(w, rain_mat[:, j]).mean() for j in range(rain_mat.shape[1])])


def select_flow_stations(flow_recs, basin_rings):
    """
    Sceglie le stazioni del bacino con portata misurata o stimabile (campo "vals") e le ordina da monte a valle.
    Restituisce (stazioni, distanze in km da Latisana).
    """
    # Filtra stazioni con portata reale (m³/s) o idrometro con parametri Manning in cache dentro il bacino
    def _in_basin_or_outlet(lon, lat, rings, outlet_tol_deg=0.03):
        inside = any(Path(r[:, :2]).contains_point((lon, lat)) for r in rings if len(r) >= 3)
        near_outlet = math.hypot(lon - OUTLET_LON, lat - OUTLET_LAT) <= outlet_tol_deg
        return inside or near_outlet

    manning_cache = load_manning_cache()
    direct_recs = [f for f in flow_recs if f["kind"] == "portata"]

    def _km_between(a, b):
        return math.hypot((a["lon"] - b["lon"]) * 111.32 * math.cos(math.radians(a["lat"])),
                          (a["lat"] - b["lat"]) * 111.32)

    real_flow_recs = []
    for f in flow_recs:
        if not _in_basin_or_outlet(f["lon"], f["lat"], basin_rings):
            continue

        if f["kind"] == "portata":
            real_flow_recs.append({**f, "estimated": False})
        elif f["kind"] == "idrometro" and str(f["id"]) in manning_cache:
            near = [d for d in direct_recs if _km_between(f, d) <= EST_EXCLUSION_KM]
            if near:
                print(f"[INFO] {f['name']}: stima Manning scartata, c'è la portata diretta di {near[0]['name']}.")
                continue
            mp = manning_cache[str(f["id"])]
            h0_known = mp.get("h0") is not None
            h0 = float(mp["h0"]) if h0_known else float(np.nanmin(f["vals"])) - MANNING_H0_OFFSET
            q_est = manning_flow_from_level(
                f["vals"],
                slope_s=float(mp["slope_s"]),
                b=float(mp["b"]),
                z=float(mp["z"]),
                n=float(mp["n"]),
                h0=h0,
            )
            real_flow_recs.append({
                **f,
                "vals": q_est,
                "estimated": True,
                "b_m": float(mp["b"]),
                "slope_s": float(mp["slope_s"]),
                "slope_source": mp.get("slope_source", "cache"),
                "n_val": float(mp["n"]),
                "h0_known": h0_known,
            })

    if not real_flow_recs:
        raise RuntimeError("Nessuna stazione di portata reale o idrometro Manning trovata dentro il bacino del Tagliamento.")

    # Distanza geografica (km approssimativi) dalla chiusura di Latisana
    cos_lat = math.cos(math.radians(OUTLET_LAT))

    def _dist_to_outlet_km(lons, lats):
        dx = (np.asarray(lons) - OUTLET_LON) * 111.32 * cos_lat
        dy = (np.asarray(lats) - OUTLET_LAT) * 111.32
        return np.hypot(dx, dy)

    # Ordina le stazioni da MONTE (distanza maggiore) a VALLE (distanza minore)
    st_dist_km = _dist_to_outlet_km(
        [f["lon"] for f in real_flow_recs],
        [f["lat"] for f in real_flow_recs],
    )
    order = np.argsort(-st_dist_km)
    real_flow_recs = [real_flow_recs[i] for i in order]
    st_dist_sorted = st_dist_km[order]

    return real_flow_recs, st_dist_sorted


# ---------------- 5. RENDERING 3D ----------------
def render_basin_3d(times, rain_records, flow_records, cfg: Settings, progress=_no_progress):
    """Genera il video e restituisce (percorso del file, tabella delle stazioni di portata usate)."""
    LON, LAT, Z_full = fetch_dem_grid(RENDER_RES)
    fvg_rings = fetch_region_boundary()
    fvg_mask = build_region_mask(LON, LAT, fvg_rings)

    # Maschera la superficie 3D con la forma reale del Friuli-Venezia Giulia
    Z_display = np.where(fvg_mask, Z_full, np.nan)

    # Poligono esatto del bacino idrografico
    basin_rings = fetch_watershed_boundary(OUTLET_LAT, OUTLET_LON)

    # Tagliamento (solo se già in cache, evita warning Overpass) + rete completa mghydro
    tag_chains = []
    if os.path.exists(geo_file("river_chains_tagliamento.json")):
        tag_chains = fetch_river_chains("Tagliamento", "45.60,12.45,46.50,13.25")
    tributary_chains = fetch_upstream_rivers_mghydro(OUTLET_LAT, OUTLET_LON)

    # Altezza unica per Tagliamento e affluenti, comparabile all'orografia reale
    WALL_MAX_HEIGHT = float(np.nanmax(Z_display)) * 2.5

    # Base della parete campionata su Z_full così non ci sono buchi vicino al confine
    tag_z_list = [sample_elevation(LON, LAT, Z_full, c[:, 0], c[:, 1]) + 15.0 for c in tag_chains]
    trib_z_list = [sample_elevation(LON, LAT, Z_full, c[:, 0], c[:, 1]) + 15.0 for c in tributary_chains]

    fine_times, fine_rain = interpolate_records(times, rain_records, cfg.total_frames)
    _, fine_flow = interpolate_records(times, flow_records, cfg.total_frames)

    r_lons = np.array([r["lon"] for r in fine_rain])
    r_lats = np.array([r["lat"] for r in fine_rain])
    r_mat = np.array([r["vals"] for r in fine_rain])

    real_flow_recs, st_dist_sorted = select_flow_stations(fine_flow, basin_rings)
    cos_lat = math.cos(math.radians(OUTLET_LAT))

    hydro_ref = real_flow_recs
    ref_label = "m³/s"
    f_abs_mat = np.array([np.clip(f["vals"], 0.0, None) for f in real_flow_recs])
    flow_vmax = max(1.0, float(np.nanmax(f_abs_mat)))  # massimo globale assoluto in m³/s

    print("\n--- STAZIONI DI PORTATA IN USO (ORDINATE MONTE -> VALLE) ---")
    for f, d_km, arr in zip(real_flow_recs, st_dist_sorted, f_abs_mat):
        tag = (
            f"MANNING (b={f['b_m']:.0f}m, S={f['slope_s']:.4f} [{f['slope_source']}], n={f['n_val']:.4f}, "
            f"h0 {'da cache' if f['h0_known'] else 'STIMATO dal minimo del periodo'})"
            if f.get("estimated")
            else ("REALE" if f.get("correction", 1.0) == 1.0 else f"REALE x {f['correction']:.2f}")
        )
        print(f"ID {f['id']:>4} | {f['name']:<24} | {d_km:5.1f} km da Latisana | min {np.nanmin(arr):6.1f} | max {np.nanmax(arr):6.1f} m³/s | {tag}")
    print("------------------------------------------------------------\n")

    # Precalcola i pesi IDW vincolati alla rete fluviale (rispetta gli spartiacque)
    st_lons_arr = np.array([f["lon"] for f in real_flow_recs])
    st_lats_arr = np.array([f["lat"] for f in real_flow_recs])
    all_river_chains = tributary_chains + tag_chains
    print("[INFO] Precalcolo pesi IDW lungo il reticolo fluviale...")
    all_weights = precompute_network_idw_weights(
        all_river_chains, st_lons_arr, st_lats_arr, cos_lat,
        snap_tol_km=0.25, smoothing_km2=4.0, power=2.5,
    )
    trib_weights = all_weights[:len(tributary_chains)]
    tag_weights  = all_weights[len(tributary_chains):]
    print("[OK] Pesi IDW di rete pronti.")

    # Palette personalizzata
    ls = LightSource(azdeg=315, altdeg=42)
    terrain_cmap = LinearSegmentedColormap.from_list("fvg_sand", ["#e7e1d4", "#e7e1d4"])
    base_rgb = ls.shade(Z_full, cmap=terrain_cmap, vert_exag=TERRAIN_VERT_EXAG, blend_mode="soft")[..., :3]

    # Colore area pioggia nel grafico inferiore
    rain_hex = "#7b8fba"

    # Colormap radar assoluta precalcolata
    radar_vals = np.array([v for v, _ in RAIN_RADAR_STOPS], dtype=float)
    radar_pos  = np.array([0.0, 0.20, 0.40, 0.60, 0.80, 0.90, 1.0], dtype=float)
    radar_cmap = LinearSegmentedColormap.from_list(
        "radar_fvg",
        list(zip(radar_pos, [c for _, c in RAIN_RADAR_STOPS]))
    )

    RIVER_LINE_COLOR = "#3563c8"
    WALL_RGBA = (
        int("b8", 16) / 255.0,
        int("e0", 16) / 255.0,
        int("f2", 16) / 255.0,
        0.72,
    )

    # Figura e posizionamento riquadri controllati dalla sezione LAYOUT FRAME
    # Figure senza pyplot: pyplot non è sicuro quando più utenti usano l'app insieme
    fig = Figure(figsize=FIG_SIZE, dpi=FIG_DPI, facecolor=BG_FIG)
    FigureCanvasAgg(fig)
    ax3d = fig.add_axes(AX3D_RECT, projection="3d", facecolor=BG_FIG, computed_zorder=False)
    ax_hydro = fig.add_axes(AX_HYDRO_RECT, facecolor=BG_HYDRO)

    # ---------------- BARRA LEGENDA PIOGGIA (STILE RADAR) ----------------
    ax_cbar = fig.add_axes(AX_RAIN_CBAR_RECT)
    sm = ScalarMappable(norm=Normalize(vmin=0.0, vmax=1.0), cmap=radar_cmap)
    sm.set_array([])
    cbar = fig.colorbar(sm, cax=ax_cbar, orientation="horizontal")
    cbar.outline.set_visible(False)

    # Tick posizionati esattamente dove si trovano i colori corrispondenti
    tick_positions = [0.0, 0.20, 0.40, 0.60, 0.80, 1.0]
    tick_labels    = ["1", "3", "8", "30", "60", "100"]
    cbar.set_ticks(tick_positions)
    cbar.set_ticklabels(tick_labels)
    cbar.ax.tick_params(axis="x", colors="#e7e1d4", labelsize=10.5, length=0, pad=5)

    # Etichetta "Pioggia (mm/h)" centrata subito sopra la barra
    fig.text(
        AX_RAIN_CBAR_RECT[0] + AX_RAIN_CBAR_RECT[2] / 2.0,
        AX_RAIN_CBAR_RECT[1] + AX_RAIN_CBAR_RECT[3] + 0.008,
        "Pioggia (mm/h)",
        color="#e7e1d4",
        fontsize=11.0,
        ha="center",
        va="bottom",
    )

    ax3d.set_xlim(LON_MIN, LON_MAX)
    ax3d.set_ylim(LAT_MIN, LAT_MAX)
    ax3d.set_zlim(0, float(np.nanmax(Z_display)) + WALL_MAX_HEIGHT * 1.05)
    ax3d.set_box_aspect(AX3D_BOX_ASPECT, zoom=AX3D_ZOOM)
    ax3d.set_axis_off()
    ax3d.grid(False)
    ax3d.xaxis.pane.fill = False
    ax3d.yaxis.pane.fill = False
    ax3d.zaxis.pane.fill = False
    ax_hydro.grid(True, axis="y", color="#4a5870", linewidth=0.5, alpha=0.5)

    # Confine regionale FVG appoggiato al rilievo
    for ring in fvg_rings:
        rz_reg = sample_elevation(LON, LAT, Z_full, ring[:, 0], ring[:, 1]) + 8.0
        ln, = ax3d.plot(ring[:, 0], ring[:, 1], rz_reg, color="#e7e1d4", linewidth=0.55, alpha=0.85, zorder=2)
        ln.set_clip_on(False)

    # Contorno reale del bacino idrografico del Tagliamento
    for ring in basin_rings:
        rz = sample_elevation(LON, LAT, Z_full, ring[:, 0], ring[:, 1]) + 10.0
        ln, = ax3d.plot(ring[:, 0], ring[:, 1], rz, color="#222222", linewidth=0.55, alpha=0.95, zorder=3, linestyle="--")
        ln.set_clip_on(False)

    # Idrogramma inferiore con TUTTE le stazioni sulla stessa scala, legenda compatta (solo reali + 1 voce stime)
    measured_refs = [r for r in hydro_ref if not r.get("estimated")] or hydro_ref
    main_ref = max(measured_refs, key=lambda x: np.nanmax(x["vals"]))
    x_t = np.arange(len(fine_times))
    avg_rain_series = basin_mean_rain(LON, LAT, basin_rings, r_lons, r_lats, r_mat)

    ax_rain = ax_hydro.twinx()
    ax_rain.fill_between(x_t, 0, avg_rain_series, color=rain_hex, alpha=0.28, label="Pioggia media")
    ax_rain.set_ylim(0, max(4.0, float(np.max(avg_rain_series)) * 1.35))
    # Asse destro (pioggia)
    ax_rain.set_ylabel("Pioggia media\nbacino (mm/h)", color="#aeb9d3", fontsize=HYDRO_LABEL_FONTSIZE, labelpad=8)
    ax_rain.tick_params(axis="y", colors="#aeb9d3", labelsize=HYDRO_TICK_FONTSIZE)
    ax_rain.spines["top"].set_visible(False)
    ax_rain.spines["right"].set_color("#5b6b84")

    def legend_name(rec):
        k = rec.get("correction", 1.0)
        if k == 1.0 or not cfg.show_correction:
            return rec["name"]
        return f"{rec['name']} (×{k:g})".replace(".", ",")

    legend_handles = []
    real_color_idx = 0
    n_estimated = 0

    for i, rec in enumerate(real_flow_recs):
        is_est = rec.get("estimated", False)
        is_main = (rec["id"] == main_ref["id"])
        if is_est:
            n_estimated += 1
            c = FLOW_LINE_COLORS[i % len(FLOW_LINE_COLORS)]
            ax_hydro.plot(
                x_t,
                np.clip(rec["vals"], 0.0, None),
                color=c,
                lw=0.5,
                linestyle="--",
                alpha=0.3,
                zorder=2,
            )
        else:
            c = FLOW_LINE_COLORS[real_color_idx % len(FLOW_LINE_COLORS)]
            real_color_idx += 1
            ln, = ax_hydro.plot(
                x_t,
                np.clip(rec["vals"], 0.0, None),
                color=c,
                lw=2.4 if is_main else 1.8,
                linestyle="-",
                alpha=0.98 if is_main else 0.92,
                label=legend_name(rec),
                zorder=5 if is_main else 4,
            )
            legend_handles.append(ln)

    if n_estimated > 0:
        legend_handles.append(
            Line2D(
                [0], [0],
                color="#aeb9d3",
                lw=1.3,
                linestyle="--",
                alpha=0.75,
                label=f"Stime Manning ({n_estimated} idrometri)",
            )
        )

    ax_hydro.set_xlim(0, len(fine_times) - 1)
    ax_hydro.set_ylim(0, flow_vmax * 1.08)
    # Asse sinistro (portata)
    ax_hydro.set_ylabel(f"Portata ({ref_label})", color="#e7e1d4", fontsize=HYDRO_LABEL_FONTSIZE, labelpad=8)
    ax_hydro.tick_params(axis="y", colors="#e7e1d4", labelsize=HYDRO_TICK_FONTSIZE)
    ax_hydro.set_xticks([])
    ax_hydro.spines["top"].set_visible(False)
    ax_hydro.spines["left"].set_color("#5b6b84")
    ax_hydro.spines["bottom"].set_color("#5b6b84")
    ax_hydro.spines["right"].set_visible(False)

    # Legenda esterna compatta centrata sopra il grafico (non si sovrappone alla barra pioggia)
    ncol_leg = min(len(legend_handles), LEGEND_MAX_COLS)
    leg = ax_hydro.legend(
        handles=legend_handles,
        loc=LEGEND_LOC,
        bbox_to_anchor=LEGEND_BBOX,
        ncol=ncol_leg,
        frameon=False,
        fontsize=LEGEND_FONTSIZE,
        labelcolor="#e7e1d4",
        handlelength=1.8,
        columnspacing=1.5,
        borderaxespad=0.0,
    )
    leg.set_zorder(10)

    cursor = ax_hydro.axvline(0, color="#e7e1d4", lw=1.6, linestyle="--", alpha=0.9, zorder=6)

    fig.text(0.5, 0.014, "© Noi Siamo Tagliamento · noisiamotagliamento.it",
             color="#aeb9d3", fontsize=9.5, ha="center", va="bottom")
    title_txt = fig.text(
        TITLE_POS[0], TITLE_POS[1], "",
        color="#f4f1ea", fontsize=TITLE_FONTSIZE, fontweight="bold", va="top", ha="center"
    )
    subtitle_txt = fig.text(
        SUBTITLE_POS[0], SUBTITLE_POS[1], "",
        color="#b8e0f2", fontsize=SUBTITLE_FONTSIZE, va="top", ha="center"
    )

    title_txt.set_text("Bacino del Tagliamento nel FVG\nDati reali Prot. Civ. FVG")

    # ---------------- GEOMETRIA 3D: creata una volta, aggiornata a ogni frame ----------------
    # Celle del rilievo dentro il confine regionale: sul bordo bastano tre vertici validi (triangolo),
    # ottenuto ripetendo il vertice adiacente a quello mancante
    P = np.stack([LON, LAT, Z_display], axis=-1)
    quads = np.stack([P[:-1, :-1], P[:-1, 1:], P[1:, 1:], P[1:, :-1]], axis=2)
    valid = np.isfinite(quads[..., 2])
    cell_ok = valid.sum(axis=-1) >= 3
    quads = np.where(valid[..., None], quads, np.roll(quads, 1, axis=2))
    cell_base_rgb = base_rgb[:-1, :-1][cell_ok]
    cell_rain_w = precompute_idw_weights(LON[:-1, :-1][cell_ok], LAT[:-1, :-1][cell_ok], r_lons, r_lats)

    surf = Poly3DCollection(quads[cell_ok], facecolors=cell_base_rgb, edgecolors="none",
                            linewidths=0, antialiaseds=False, zorder=1)
    surf.set_clip_on(False)
    ax3d.add_collection3d(surf)

    def create_river_walls(chains, z_list, w_list, line_width):
        """Prepara linee e pareti di un gruppo di tratti; restituisce la funzione che le aggiorna."""
        items = [(p, z, w) for p, z, w in zip(chains, z_list, w_list) if len(p) >= 2]
        if not items:
            return lambda flow_vals: None

        w_all = np.vstack([w for _, _, w in items])
        base_all = np.concatenate([z for _, z, _ in items])
        xy_all = np.vstack([p[:, :2] for p, _, _ in items])
        bounds = np.cumsum([0] + [len(p) for p, _, _ in items])
        ranges = list(zip(bounds[:-1], bounds[1:]))
        a = np.concatenate([np.arange(i0, i1 - 1) for i0, i1 in ranges])  # primo punto di ogni segmento
        b = a + 1

        verts = np.empty((len(a), 4, 3))
        for col, node in enumerate((a, b, b, a)):
            verts[:, col, :2] = xy_all[node]
            verts[:, col, 2] = base_all[node]

        lines = []
        for i0, i1 in ranges:
            ln, = ax3d.plot(
                xy_all[i0:i1, 0], xy_all[i0:i1, 1], base_all[i0:i1],
                color=RIVER_LINE_COLOR, linewidth=line_width, solid_capstyle="round", zorder=6
            )
            ln.set_clip_on(False)
            lines.append(ln)

        wall = Poly3DCollection(verts, facecolors=WALL_RGBA, edgecolors="none", zorder=5)
        wall.set_clip_on(False)
        ax3d.add_collection3d(wall)

        def refresh(flow_vals):
            height_ratio = np.clip(weighted_mean(w_all, flow_vals) / flow_vmax, 0.0, 1.0)
            z_top = base_all + height_ratio * WALL_MAX_HEIGHT
            verts[:, 2, 2] = z_top[b]
            verts[:, 3, 2] = z_top[a]
            wall.set_verts(verts)
            for ln, (i0, i1) in zip(lines, ranges):
                ln.set_data_3d(xy_all[i0:i1, 0], xy_all[i0:i1, 1], z_top[i0:i1])

        return refresh

    refresh_tributaries = create_river_walls(tributary_chains, trib_z_list, trib_weights, RIVER_LINE_WIDTH)
    refresh_tagliamento = create_river_walls(tag_chains, tag_z_list, tag_weights, RIVER_LINE_WIDTH)

    def update(frame_idx):
        progress = frame_idx / max(1, len(fine_times) - 1)

        # Pioggia: mm/h -> posizione [0, 1] sulla barra radar -> colore fuso con il rilievo
        rain_cells = weighted_mean(cell_rain_w, r_mat[:, frame_idx])
        rain_rgb = radar_cmap(np.interp(rain_cells, radar_vals, radar_pos))[:, :3]
        # Trasparenza fissa dove piove, trasparente dove è asciutto
        alpha = (np.clip((rain_cells - 0.2) / 0.8, 0.0, 1.0) * RAIN_ALPHA)[:, None]
        surf.set_facecolor(cell_base_rgb * (1.0 - alpha) + rain_rgb * alpha)

        flow_vals_m3s = f_abs_mat[:, frame_idx]
        refresh_tributaries(flow_vals_m3s)
        refresh_tagliamento(flow_vals_m3s)

        ax3d.view_init(elev=35.0 - 5.0 * np.sin(progress * np.pi), azim=-76.0 - 42.0 * progress)
        cursor.set_xdata([frame_idx, frame_idx])

        ts_str = to_local(fine_times[frame_idx]).strftime("%d/%m/%Y %H:%M")
        subtitle_txt.set_text(
            f"{ts_str}\nPluviometri: {len(fine_rain)} (media {avg_rain_series[frame_idx]:.1f} mm/h)\n"
            f"{main_ref['name']}: {main_ref['vals'][frame_idx]:.1f} {ref_label} (scala max {flow_vmax:.0f} m³/s)"
        )
        return surf, cursor, title_txt, subtitle_txt

    print(f"Rendering video 3D ({len(fine_times)} frame, {cfg.duration_s}s @ {cfg.fps} fps) -> {cfg.output_path}")
    ani = FuncAnimation(fig, update, frames=len(fine_times), interval=1000 // cfg.fps, blit=False)

    def show_progress(current_frame, total_frames):
        done = current_frame + 1
        progress(done / total_frames, f"Fotogramma {done} di {total_frames}")

    # Scrive su un file provvisorio: un rendering interrotto non lascia un video rotto
    tmp_path = cfg.output_path.replace(".mp4", ".parziale.mp4")
    ani.save(tmp_path, writer=FFMpegWriter(fps=cfg.fps, bitrate=3800), progress_callback=show_progress)
    os.replace(tmp_path, cfg.output_path)

    stations = pd.DataFrame([{
        "Stazione": f["name"],
        "Origine": ("Stima Manning" + ("" if f["h0_known"] else " (h0 stimato)")) if f["estimated"]
                   else "Misura" + ("" if f.get("correction", 1.0) == 1.0 else f" × {f['correction']:g}".replace(".", ",")),
        "Km da Latisana": round(float(d_km), 1),
        "Minimo (m³/s)": round(float(np.nanmin(arr)), 1),
        "Massimo (m³/s)": round(float(np.nanmax(arr)), 1),
    } for f, d_km, arr in zip(real_flow_recs, st_dist_sorted, f_abs_mat)])
    stations.to_csv(cfg.output_path.replace(".mp4", ".csv"), index=False)
    return cfg.output_path, stations


def make_video(cfg: Settings, progress=_no_progress):
    """Esegue tutto: scarica i dati (prima metà dell'avanzamento) e genera il video (seconda metà)."""
    data = load_basin(cfg, progress=lambda f, t: progress(f * 0.5, t))
    return render_basin_3d(*data, cfg, progress=lambda f, t: progress(0.5 + f * 0.5, t))
