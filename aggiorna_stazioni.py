"""Crea o aggiorna data/stazioni_bacino_tagliamento.csv dai dati della Protezione Civile FVG.

Uso: python aggiorna_stazioni.py
"""
import os

from tagliamento import DATA_DIR, STATIONS_FILE, build_station_list

df = build_station_list(os.path.join(DATA_DIR, STATIONS_FILE),
                        progress=lambda f, t: print(f"\r{f:4.0%}  {t[:75]:<75}", end="", flush=True))
cols = ["id", "nome", "lat", "lon", "alt_m", "pluviometro"]
only_level = df["idrometro"] & ~df["portata"]
print("\n\n=== STAZIONI CON PORTATA DIRETTA (m³/s) ===")
print(df.loc[df["portata"], cols].to_string(index=False))
print(f"\n=== STAZIONI CON IDROMETRO SENZA PORTATA: {only_level.sum()} ===")
print(df.loc[only_level, cols].to_string(index=False))
print(f"\n=== PLUVIOMETRI: {df['pluviometro'].sum()} ===")
