import json
import os
import threading
from datetime import datetime

import pandas as pd
import streamlit as st

from tagliamento import DATA_DIR, ROOT_DIR, Settings, make_video, to_utc

LOGO = os.path.join(ROOT_DIR, "sito", "img", "logo-chiaro.png")

st.set_page_config(page_title="Piene del Tagliamento – Noi Siamo Tagliamento", page_icon=LOGO, layout="wide")


@st.cache_resource
def render_lock():
    """Un rendering alla volta: il server gratuito ha poca memoria."""
    return threading.Lock()


def floods() -> dict:
    """Piene fra cui scegliere, dalla più recente: nome -> (inizio, fine) in UTC."""
    found = {}
    index = os.path.join(ROOT_DIR, "sito", "eventi", "indice.json")
    if os.path.exists(index):
        with open(index, encoding="utf-8") as f:
            for e in json.load(f):
                found[e["titolo"]] = (datetime.fromisoformat(e["inizio"]), datetime.fromisoformat(e["fine"]))
    with open(os.path.join(DATA_DIR, "eventi.json"), encoding="utf-8") as f:
        for e in json.load(f)["eventi"]:
            found[e["nome"]] = tuple(to_utc(datetime.strptime(e[k], "%Y-%m-%d %H:%M")) for k in ("inizio", "fine"))
    return dict(sorted(found.items(), key=lambda e: e[1][0], reverse=True))


logo_col, title_col = st.columns([1, 7], vertical_alignment="center")
logo_col.image(LOGO, width=130)
with title_col:
    st.markdown("[**Noi Siamo Tagliamento**](https://www.noisiamotagliamento.it/) · ridare spazio ai fiumi")
    st.title("Piene del Tagliamento", anchor=False)

events = floods()
pick_col, button_col, _ = st.columns([3, 2, 3], vertical_alignment="bottom")
name = pick_col.selectbox("Scegli la piena", list(events))
go = button_col.button("Genera il video", type="primary", width="stretch")

cfg = Settings(*events[name])
path, table_path = cfg.output_path, cfg.output_path.replace(".mp4", ".csv")
if go and not (os.path.exists(path) and os.path.exists(table_path)):
    bar = st.progress(0.0, "In attesa che finisca un altro video...")
    try:
        with render_lock():
            make_video(cfg, progress=lambda f, t: bar.progress(min(f, 1.0), t))
    except Exception as e:
        st.error(f"Il video non è stato generato: {e}")
        st.stop()
    bar.empty()

if os.path.exists(path) and os.path.exists(table_path):
    with open(path, "rb") as f:
        video = f.read()
    left, right = st.columns([1, 1.4])
    with left:
        st.video(video)
        st.download_button("Scarica il video", video, file_name=f"{name}.mp4", mime="video/mp4", width="stretch")
    with right:
        st.subheader("Stazioni di portata usate")
        st.dataframe(pd.read_csv(table_path), hide_index=True, width="stretch")
        st.caption("La portata di Latisana è il dato della Protezione Civile moltiplicato per 0,8. Le portate sono medie "
                   "orarie. Le stime Manning ricavano la portata dal livello e sono indicative. L'altezza delle pareti "
                   "lungo i fiumi è interpolata fra le stazioni: nei tratti senza misura è illustrativa.")
else:
    st.info("Premi **Genera il video**. Servono alcuni minuti.")

st.divider()
st.caption("© Noi Siamo Tagliamento. Tutti i diritti riservati. Dati: Protezione Civile FVG, non validati. "
           "Non è uno strumento di allerta.")
