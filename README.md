# Visualizzatore delle piene del Tagliamento

Genera un video verticale (1080 × 1920) con la pioggia e le portate nel bacino del Tagliamento, a partire dai dati della Protezione Civile del Friuli Venezia Giulia.

## Avvio sul proprio computer

Serve Python 3.11 o successivo. Prima copia in `data/` i file elencati in `data/LEGGIMI.md`.

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Senza interfaccia:

```bash
python genera_video.py "2026-12-19 16:00" "2026-12-21 23:00" --latisana 0.8
```

## Contenuto

| File | A cosa serve |
|---|---|
| `tagliamento.py` | Scarica i dati, fa i calcoli e genera il video |
| `streamlit_app.py` | Interfaccia web |
| `genera_video.py` | Uso da riga di comando |
| `data/` | Stazioni, parametri Manning, geografia |

## Metodo e limiti

- **Latisana.** La portata della Protezione Civile è moltiplicata per 0,8. È una correzione scelta dagli autori, in attesa di verifica, ed è indicata in legenda. Il confronto fra i colmi di Venzone e Latisana dipende da questo coefficiente.
- **Portate.** Di norma sono medie orarie, che riducono il rumore dei misuratori radar e abbassano i picchi istantanei.
- **Stime Manning.** Dove c'è solo il livello, la portata è stimata con moto uniforme e sezione trapezia. Se manca lo zero idrometrico, viene stimato dal minimo del periodo.
- **Pareti lungo i fiumi.** L'altezza è interpolata fra le stazioni lungo il reticolo, senza bilancio alle confluenze. Nei tratti senza misura è illustrativa.
- **Pioggia.** È interpolata fra i pluviometri con il metodo della distanza inversa.

Il video non è uno strumento di allerta. Per le allerte valgono solo i canali della Protezione Civile.

## Fonti

- Misure: Protezione Civile FVG, <https://monitor.protezionecivile.fvg.it>
- Bacino e reticolo: mghydro.com, da MERIT-Hydro
- Confini e tracciato del Tagliamento: © OpenStreetMap contributors (ODbL)
- Rilievo: Terrain Tiles (formato Terrarium)
