"""Genera un video da riga di comando.

Esempio: python genera_video.py "2026-12-19 16:00" "2026-12-21 23:00" --latisana 0.82
"""
import argparse
from datetime import datetime

from tagliamento import Settings, make_video, to_utc


def when(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M")


p = argparse.ArgumentParser(description="Video 3D delle piene del Tagliamento (orari italiani)")
p.add_argument("inizio", type=when, help='"AAAA-MM-GG HH:MM"')
p.add_argument("fine", type=when, help='"AAAA-MM-GG HH:MM"')
p.add_argument("--passo", type=int, choices=(15, 60), default=60, help="minuti su cui mediare le portate")
p.add_argument("--latisana", type=float, default=0.82, help="coefficiente sulla portata di Latisana (1 = dato originale)")
p.add_argument("--durata", type=float, default=18, help="durata del video in secondi")
a = p.parse_args()

cfg = Settings(to_utc(a.inizio), to_utc(a.fine), step_min=a.passo, duration_s=a.durata,
               corrections={} if a.latisana == 1 else {"latisana": a.latisana})
path, table = make_video(cfg, progress=lambda f, t: print(f"\r{f:4.0%}  {t:<60}", end="", flush=True))
print(f"\n{table.to_string(index=False)}\n\nVideo salvato: {path}")
