# Piene del Tagliamento

Pioggia e portate nel bacino del Tagliamento, dai dati della Protezione Civile del Friuli Venezia Giulia. Un progetto di [Noi Siamo Tagliamento](https://www.noisiamotagliamento.it/) – ridare spazio ai fiumi.

- **Pagina web** (`sito/`): mappa 3D con cursore del tempo, ultime 48 ore aggiornate ogni 30 minuti e piene in archivio.
- **Archivio** (`archivio/`): ogni notte salva le misure, che la Protezione Civile tiene online solo per alcuni mesi.
- **Video** (`streamlit_app.py`, `genera_video.py`): filmati verticali per i social.

## Mettere online la pagina

1. Crea su GitHub un repository **pubblico** con ramo principale `main` e carica tutto, comprese le cartelle nascoste `.github` e `.streamlit`.
2. Copia in `data/` i file elencati in `data/LEGGIMI.md`. Il più importante è `manning_dem_cache.json`.
3. In **Settings > Pages**, alla voce *Source*, scegli **GitHub Actions**.
4. In **Actions**, apri **Archivio e piene** e premi **Run workflow**. Prepara i dati mancanti e la prima piena.
5. Quando ha finito, avvia **Pagina web** allo stesso modo. Il primo avvio automatico, fatto al caricamento, può fallire: è normale se manca il passo 3.

Per recuperare i mesi passati avvia **Archivio e piene** indicando `dal` e `al`, un mese alla volta.

## Aggiungere o cambiare le piene

Le piene si trovano in `data/eventi.json`.

- `soglia`: una piena entra da sola nel menu quando la portata oraria a Venzone supera 1000 m³/s. Compare circa un giorno e mezzo dopo la fine, quando i dati coprono anche la coda.
- `eventi`: piene scelte a mano, con nome, inizio e fine in ora italiana.

## Uso sul proprio computer

Serve Python 3.11 o successivo.

```bash
pip install -r requirements.txt
python aggiorna_sito.py                  # prepara i dati della pagina
python -m http.server -d sito            # la pagina è su http://localhost:8000
streamlit run streamlit_app.py           # app per i video
python genera_video.py "2026-12-19 17:00" "2026-12-22 00:00" --latisana 0.8
```

## File

| File | A cosa serve |
|---|---|
| `tagliamento.py` | Scarico dei dati, calcoli, video |
| `archivio.py` | Archivio giornaliero e piene |
| `aggiorna_sito.py` | Dati della pagina web |
| `aggiorna_stazioni.py` | Elenco delle stazioni in `data/` |
| `.github/workflows/` | Esecuzioni automatiche |

## Metodo e limiti

- **Latisana.** La portata della Protezione Civile è moltiplicata per 0,8. È una correzione scelta dagli autori, in attesa di verifica, ed è sempre indicata. Il confronto fra i colmi di Venzone e Latisana dipende da questo coefficiente. Si cambia in `tagliamento.py`, alla voce `corrections`.
- **Portate.** Sono medie orarie, che riducono il rumore dei misuratori radar e abbassano i picchi istantanei.
- **Stime.** Dove c'è solo il livello, la portata è stimata con la formula di Manning, moto uniforme e sezione trapezia. Se manca lo zero idrometrico, viene stimato dal minimo del periodo: la stessa stazione può quindi dare valori diversi in periodi diversi.
- **Pareti lungo i fiumi.** L'altezza è interpolata fra le stazioni lungo il reticolo, senza bilancio alle confluenze. Nei tratti senza misura è illustrativa.
- **Pioggia.** È interpolata fra i pluviometri con il metodo della distanza inversa.
- **Orari.** I dati risultano in UTC; pagina e video mostrano l'ora italiana.

I dati non sono validati. Il progetto non è uno strumento di allerta: per le allerte valgono solo i canali della Protezione Civile.

## Diritti

© Noi Siamo Tagliamento. Tutti i diritti riservati, vedi `LICENSE`.

Misure: Protezione Civile FVG. Bacino e reticolo: mghydro.com, da MERIT Hydro. Confini e tracciati: © OpenStreetMap contributors (ODbL). Rilievo: Terrain Tiles.
