# ABS Analyzer ⚽

Software per analizzare le **stringhe asiatiche di [AsianBetSoccer](https://www.asianbetsoccer.com)**.
Carichi lo screenshot di un singolo bookmaker o del comparatore quote, e ottieni un **pronostico su misura**
su qualsiasi mercato: 1X2, doppia chance, handicap asiatico, Under/Over FT e HT, multigol, Goal/NoGoal,
team total, corner, Over 0.5 HT.

## Come funziona

| Fase | Cosa fa |
|---|---|
| 1. Lettura immagine | Claude (vision) trascrive ogni riga: bookmaker, mercato (AH / OU / 1X2, FT e HT), linee e quote **OP** (apertura) e **CU** (attuali), colonne **Pt** (Points) e **Pay** (Payout). I dati sono **modificabili** prima dell'analisi. |
| 2. Ricerca web | Money line di Pinnacle / 188Bet / SBOBET / Bet365 e altri, variazioni Under/Over 2.5, volumi (Betfair), classifica, forma, gol fatti/subiti in casa (squadra di casa) e in trasferta (ospite), H2H, infortuni, corner, gol nel 1° tempo. Con le fonti. |
| 3. Motore quantitativo | Calcoli deterministici (nessuna AI): vedi sotto. |
| 4. Pronostico | Claude incrocia i dati, i calcoli e la ricerca e produce il report: pronostico principale + alternative, con probabilità, quota equa, quota minima, EV, fiducia e stake. |

### Il motore quantitativo
- **Conversione quote** (decimali, HK, Malay, Indo) e **linee asiatiche** (`0.5/1` = 0.75 ecc.), con controllo automatico del segno dell'handicap rispetto al 1X2.
- **Gol attesi** per squadra ricavati da spread + total line di ogni book (modello di Poisson con correzione Dixon-Coles), in apertura e attuali. Da qui le probabilità di **tutti i mercati**.
- **Correlazione quota ↔ spread** (AH): linea mossa con prezzo stabile = steam vero; linea mossa con prezzo allungato = riequilibrio; prezzo in calo a linea ferma = denaro progressivo.
- **Correlazione quota ↔ total line**, con l'evoluzione della probabilità **Over/Under 2.5** dall'apertura a oggi (anche se il book quota 2.75 o 3).
- **Correlazione spread ↔ total**: quale squadra guadagna o perde gol attesi.
- **Money line**: variazioni delle probabilità eque 1X2 e coerenza con l'handicap (denaro del pubblico europeo).
- **Payout / Points**: payout per ogni riga in apertura e attuale; un payout che scende segnala un book che si protegge da un flusso tutto da una parte. Points e Payout di ABS vengono sommati per mercato.
- **Flussi di denaro**: book **sharp** (Pinnacle, SBOBET, Crown, ISN, Betfair Exchange…), **asiatici** (188Bet, Macauslot…) e **soft/europei** (Bet365…). Il motore rileva steam, divergenza tra sharp e pubblico (**smart money**) e accordo tra i book.
- **Comparazione e value bet**: prezzo equo di consenso ponderato (sharp ×3, asiatici ×2, soft ×1, Pinnacle ×1.5); EV% di ogni quota; quote **sovrastimate** (value) e **sottostimate** (il lato su cui il book è più esposto); migliori quote.
- **Corner**: modello binomiale negativo che combina il profilo della partita ricavato dalle quote con le medie corner delle squadre (casa in casa, ospite in trasferta).
- **Over 0.5 HT**: probabilità dal modello (quota di gol nel 1° tempo regolabile), da confrontare con le statistiche storiche.

## Installazione

Serve Python 3.10 o superiore.

```bash
pip install -r requirements.txt
```

Ti serve una chiave API Anthropic (https://console.anthropic.com). Puoi inserirla nella barra laterale dell'app
oppure esportarla:

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

## Uso

### Interfaccia web (consigliata)
```bash
streamlit run app.py
```
1. Carica uno o più screenshot della stessa partita (anche book singolo + comparatore).
2. **Analisi completa** con un click, oppure **Leggi immagine**: controlli o correggi la tabella e poi premi **Analizza**.
3. Il risultato è diviso in schede: Pronostico, Movimenti & correlazioni, Flussi / sharp / smart, Comparazione & value,
   Probabilità mercati, Corner & HT, Statistiche & news, Dati. Puoi scaricare il report in Markdown e i dati in JSON.
   Ogni analisi viene salvata nello **storico** (`data/history/`).

Con **Dati di esempio** + **Solo analisi quantitativa** provi il motore senza chiave API.

### Riga di comando
```bash
python -m abs_analyzer analizza stringa.png --out pronostico.md
```
```bash
python -m abs_analyzer analizza stringa.png --no-ricerca --note "interessa il mercato gol"
```
```bash
python -m abs_analyzer quant examples/esempio_stringa.json
```

## Configurazione (facoltativa)
Le variabili d'ambiente sono in `.env.example`: modello (predefinito `claude-opus-5-5`), soglia value, quota di gol nel 1° tempo,
numero massimo di ricerche web. Le chiamate usano il fallback automatico del server
(`server-side-fallback`): se un modello rifiuta la richiesta, ne subentra un altro.

## Test
```bash
python -m pytest -q
```

## Avvertenze
- L'analisi è uno strumento informativo e statistico: nessun pronostico è garantito.
- Controlla sempre i dati letti dall'immagine (scheda 2) prima dell'analisi: un errore di lettura su una linea cambia tutto.
- Il gioco è vietato ai minori di 18 anni e può causare dipendenza. Gioca responsabilmente.
