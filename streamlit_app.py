import os
import threading
from datetime import datetime, time, timedelta

import pandas as pd
import streamlit as st

from tagliamento import STATIONS_CSV, Settings, make_video

MAX_DAYS = 7

st.set_page_config(page_title="Piene del Tagliamento", page_icon="🌊", layout="wide")


@st.cache_resource
def render_lock():
    """Un rendering alla volta: il server gratuito ha poca memoria."""
    return threading.Lock()


st.title("Piene del Tagliamento")
st.write("Pioggia e portate nel bacino del Tagliamento, dai dati della Protezione Civile FVG.")

if not os.path.exists(STATIONS_CSV):
    st.error("Manca il file `data/stazioni_bacino_tagliamento.csv`. Caricalo nel repository e riavvia l'app.")
    st.stop()

with st.sidebar.form("scelte"):
    st.subheader("Periodo")
    d0 = st.date_input("Dal giorno", datetime(2026, 12, 19), format="DD/MM/YYYY")
    h0 = st.time_input("Ora di inizio", time(16, 0), step=3600)
    d1 = st.date_input("Al giorno", datetime(2026, 12, 21), format="DD/MM/YYYY")
    h1 = st.time_input("Ora di fine", time(23, 0), step=3600)

    st.subheader("Dati")
    step = st.radio("Portate", (60, 15), format_func=lambda m: "Media oraria" if m == 60 else "Valori a 15 minuti",
                    help="La media oraria riduce il rumore dei radar. I valori a 15 minuti mostrano i picchi istantanei.")
    k = st.slider("Coefficiente sulla portata di Latisana", 0.70, 1.00, 0.80, 0.01,
                  help="Moltiplica il dato della Protezione Civile. Con 1,00 si usa il dato originale.")
    go = st.form_submit_button("Genera il video", type="primary", width="stretch")

if go:
    start, end = datetime.combine(d0, h0), datetime.combine(d1, h1)
    problem = None
    if end - start < timedelta(hours=6):
        problem = "La fine deve essere almeno 6 ore dopo l'inizio."
    elif end - start > timedelta(days=MAX_DAYS):
        problem = f"Il periodo può durare al massimo {MAX_DAYS} giorni."
    elif start > datetime.now():
        problem = "Il periodo è nel futuro."
    if problem:
        st.error(problem)
        st.stop()

    cfg = Settings(start, end, step_min=step, corrections={} if k == 1 else {"latisana": k})
    path, table_path = cfg.output_path, cfg.output_path.replace(".mp4", ".csv")
    # Un video già fatto si riusa solo se il periodo era concluso quando è stato generato
    ready = (os.path.exists(path) and os.path.exists(table_path)
             and datetime.fromtimestamp(os.path.getmtime(path)) > end + timedelta(hours=27))
    if not ready:
        bar = st.progress(0.0, "In attesa che finisca un altro video...")
        try:
            with render_lock():
                make_video(cfg, progress=lambda f, t: bar.progress(min(f, 1.0), t))
        except Exception as e:
            st.error(f"Il video non è stato generato: {e}")
            st.stop()
        bar.empty()
    with open(path, "rb") as f:
        st.session_state["risultato"] = (f.read(), pd.read_csv(table_path), os.path.basename(path), k)

if "risultato" not in st.session_state:
    st.info("Scegli il periodo e premi **Genera il video**. Servono alcuni minuti, di più la prima volta.")
    st.stop()

video, table, name, used_k = st.session_state["risultato"]
left, right = st.columns([1, 1.4])
with left:
    st.video(video)
    st.download_button("Scarica il video", video, file_name=name, mime="video/mp4", width="stretch")
with right:
    st.subheader("Stazioni di portata usate")
    st.dataframe(table, hide_index=True, width="stretch")
    if used_k != 1:
        st.caption(f"La portata di Latisana è il dato della Protezione Civile moltiplicato per {used_k:g}.".replace("0.", "0,"))
    st.caption("Le stime Manning ricavano la portata dal livello e sono indicative. L'altezza delle pareti lungo i fiumi "
               "è interpolata fra le stazioni: nei tratti senza misura è illustrativa. Gli orari sono quelli forniti "
               "dalla Protezione Civile.")
