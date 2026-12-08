# ABS Analyzer ⚽

Software per analizzare le **stringhe asiatiche di [AsianBetSoccer](https://www.asianbetsoccer.com)**.
Carichi lo screenshot di un singolo bookmaker o del comparatore quote, e ottieni un **pronostico su misura**
su qualsiasi mercato: 1X2, doppia chance, handicap asiatico, Under/Over FT e HT, multigol, Goal/NoGoal,
team total, corner, Over 0.5 HT.

## Come funziona

| Fase | Cosa fa |
|---|---|
| 1. Lettura immagine | Claude (vision) legge la vista **Advance** di AsianBetSoccer: per ogni bookmaker Spread, Odds, total line e Over/Under (colonne **CU** attuali e **OP** apertura), **Pt / Pay** (Points sopra, Payout % sotto), il 1X2 nell'intestazione (quota attuale sopra, apertura sotto), la sezione **Asian Conf Trend** (TOT, 1X2, 2.5 gol, GG/NG, MG 1-4) e il suggerimento **ACX**. La riga "Avg Odds and Stats" viene letta ma esclusa dai calcoli sulle quote. Tutti i dati sono **modificabili** prima dell'analisi. |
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
- **Asian Conf Trend e ACX**: le percentuali storiche delle partite con la stessa configurazione di quote (riga Avg o media ponderata per TOT) vengono confrontate con le probabilità del modello, con verifica statistica delle divergenze e avviso sui campioni piccoli. I suggerimenti ACX (es. "MG 1-3 2T", "1+ Gls 2T") vengono tradotti in probabilità e quota equa.
- **Partite live**: se lo screenshot mostra minuto e punteggio (es. "10'" e 0-0) il software lo riconosce. Le quote di apertura pre-partita vengono riportate al minuto attuale, così il confronto con le quote in-play misura il vero movimento del mercato e non il tempo trascorso. Le convenzioni asiatiche live sono rispettate (handicap sui gol futuri, Over/Under e 1X2 sul risultato finale), i corner già battuti si sommano alla stima del tempo rimanente e i mercati del primo tempo spariscono a primo tempo concluso.
- **Aperture fuori mercato**: quando un book (spesso Bet365 o 18bet) apre lontano dal consenso degli altri e poi si allinea, il suo movimento viene riconosciuto come allineamento ed escluso da flussi, steam e divergenze; lo stesso vale per i book "apripista" e per la convergenza da aperture opposte. Niente più falsi segnali di smart money.
- **Pronostico a regole**: il motore propone da solo il pronostico principale applicando la gerarchia del progetto (1. equilibrio delle quote, 2. correlazioni quota/spread, quota/total e spread/total, 3. flussi, 4. Asian Conf Trend e ACX solo come conferma), con motivazioni, alternative e mercati da evitare. Esclude le quote di mercato nettamente sotto la quota equa (es. doppie chance su favorite) e non usa mai un mercato suggerito solo da ACX come principale. Disponibile nell'app (scheda Pronostico), nel report e da riga di comando: `python -m abs_analyzer pronostico dati.json`.
- **Valore prima di tutto** (dopo l'analisi dei pronostici persi): le quote di chiusura incorporano già i movimenti, quindi un'ondata di denaro finita non è un vantaggio. Il pronostico a regole indica sempre un esito con livello di fiducia, ma distingue: *giocata di valore verificato* (un book rimasto indietro rispetto al mercato, es. Molynes −1 a 1.71), *valore da verificare* (quota non visibile: giocare solo se la quota reale supera la minima indicata) e *nessun valore* (fiducia bassa). Fiducia alta solo con valore verificato.
- **Book indipendenti e liquidità**: i book con quote identiche (es. 188bet e Crown) contano una volta sola; i segnali dei campionati minori sono ridotti. **Code realistiche**: il modello usa una miscela sul ritmo di gioco, così le partite da molti gol (il rischio tipico dei mercati Multigol 1-4 / Under 3.5) non sono sottostimate.
- **Analisi a due tempi** (facoltativa): caricando anche uno screenshot precedente della stessa partita (es. 1-3 ore prima), il software isola il movimento dell'ultima finestra prima del match, lo pesa il doppio e segnala le **inversioni** rispetto all'ondata precedente (es. denaro sull'under che si gira sull'over a ridosso del fischio). Con una sola immagine a ridosso del match l'analisi funziona come sempre. Da riga di comando: `python -m abs_analyzer pronostico finale.json --prima precedente.json` oppure `python -m abs_analyzer analizza finale.png --prima precedente.png`.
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

Con **Dati di esempio** (lo screenshot reale di Atlético Mineiro – Vasco) + **Solo analisi quantitativa** provi il motore senza chiave API.

### Riga di comando
```bash
python -m abs_analyzer analizza stringa.png --out pronostico.md
```
```bash
python -m abs_analyzer analizza stringa.png --no-ricerca --note "interessa il mercato gol"
```
```bash
python -m abs_analyzer quant examples/atletico_mineiro_vasco.json
```

## Registro giocate (ROI e CLV)
Per sapere **con i numeri** se il metodo ha un vantaggio, registra ogni giocata:
- dalla scheda Pronostico con **➕ Aggiungi al registro giocate**, oppure dalla pagina **Registro giocate** (menu laterale);
- a partita iniziata inserisci la **quota di chiusura** dello stesso esito e, a fine partita, il risultato.

Il registro calcola profitto, ROI, percentuale di vinte (anche contro quelle attese dal modello), drawdown massimo,
**CLV** (quanto la tua quota batte quella di chiusura) e statistiche per mercato, fiducia, campionato e bookmaker.
Un verdetto automatico indica se ROI e CLV sono statisticamente significativi o ancora dovuti al caso.
I dati restano in `data/registro.json` (salvato nel repository, cosi' lo storico non va perso).

```bash
python -m abs_analyzer registro aggiungi --partita "Atletico MG - Vasco" --mercato Multigol --esito "1-4" --quota 1.32 --stake 1 --prob 79
```
```bash
python -m abs_analyzer registro chiudi <id> --risultato vinta --chiusura 1.28
```
```bash
python -m abs_analyzer registro riepilogo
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
