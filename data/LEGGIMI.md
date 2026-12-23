# File da copiare qui

Dalla cartella "Visualizzatore piene" su Drive:

| File | Dove si trova | Serve? |
|---|---|---|
| `stazioni_bacino_tagliamento.csv` | cartella principale, oppure `python aggiorna_stazioni.py` | Consigliato: senza, l'app lo crea al primo video |
| `manning_dem_cache.json` | `cache_fvg` | Consigliato: senza, restano solo le portate misurate |
| `dem_fvg_region_terrarium.npz` | `cache_fvg` | Consigliato, altrimenti viene riscaricato |
| `fvg_boundary.json` | `cache_fvg` | Consigliato, altrimenti viene riscaricato |
| `bacino_tagliamento.json` | `cache_fvg` | Consigliato, altrimenti viene riscaricato |
| `rivers_mghydro_tagliamento.json` | `cache_fvg` | Consigliato, altrimenti viene riscaricato |
| `river_chains_tagliamento.json` | `cache_fvg` | Facoltativo: tracciato OSM del Tagliamento |

I file `measures_*.json` e `sensors_*.json` non vanno copiati: l'app li riscarica.

`eventi.json` è già presente: contiene la soglia e l'elenco delle piene.
