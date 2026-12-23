# Piene del Tagliamento

Pioggia e portate nel bacino del Tagliamento, dai dati della Protezione Civile del Friuli Venezia Giulia. Un progetto di [Noi Siamo Tagliamento](https://www.noisiamotagliamento.it/) – ridare spazio ai fiumi.

- **Pagina web** (`sito/`): mappa 3D con cursore del tempo, situazione attuale e piene fra cui scegliere. Legge le misure direttamente dalla Protezione Civile.
- **Video** (`streamlit_app.py`, `genera_video.py`): filmati verticali per i social.

## Mettere online la pagina

In **Settings > Pages**, alla voce *Source*, scegli **GitHub Actions**. A ogni modifica del repository l'attività **Pagina web** pubblica il sito.

## Piene del menu

Sono in `sito/eventi/indice.json`, con titolo, inizio e fine in ora UTC. Le piene nuove, sopra 1000 m³/s a Venzone, compaiono da sole per 90 giorni: per tenerle vanno aggiunte all'elenco. La Protezione Civile ha online i dati da fine ottobre 2025.

## Uso sul proprio computer

Serve Python 3.11 o successivo.

```bash
pip install -r requirements.txt
python aggiorna_sito.py                  # prepara la geografia della pagina
python -m http.server -d sito            # la pagina è su http://localhost:8000
streamlit run streamlit_app.py           # app per i video
```

## Metodo e limiti

- **Latisana.** La portata pubblicata dalla Protezione Civile è moltiplicata per 0,82. È la taratura di Noi Siamo Tagliamento, basata su velocità misurate e modelli, ed è sempre indicata. Il dato di Venzone non è corretto. Il confronto fra i due colmi dipende da questa scelta. Si cambia in `tagliamento.py`, alla voce `corrections`.
- **Portate.** Curve e video usano medie orarie, che riducono il rumore dei misuratori radar. La colonna "Colmo" della pagina riporta la lettura più alta a 15 minuti.
- **Stime.** Dove c'è solo il livello, la portata è stimata con la formula di Manning. Se manca lo zero idrometrico, viene stimato dal minimo del periodo.
- **Pareti lungo i fiumi.** L'altezza è interpolata fra le stazioni, senza bilancio alle confluenze. Nei tratti senza misura è illustrativa.
- **Orari.** I dati risultano in UTC; pagina e video mostrano l'ora italiana.

I dati non sono validati. Il progetto non è uno strumento di allerta: per le allerte valgono solo i canali della Protezione Civile.

## Diritti

© Noi Siamo Tagliamento. Tutti i diritti riservati, vedi `LICENSE`.

Misure: Protezione Civile FVG. Bacino e reticolo: mghydro.com, da MERIT Hydro. Confini e tracciati: © OpenStreetMap contributors (ODbL). Rilievo: Terrain Tiles.
