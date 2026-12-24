# Progetto ABS: istruzioni permanenti e lezioni imparate

Questo file viene letto da ogni sessione di lavoro sul progetto (anche quelle programmate). Contiene le regole
dell'utente e le lezioni imparate dagli errori: va aggiornato ogni volta che si scopre un errore o si fa un test.

## Regole dell'utente
- Rispondere sempre in italiano.
- Mai proporre Multigol. L'utente preferisce Over/Under e handicap a pareggio e NoGoal.
- Dare sempre un livello di fiducia.
- Le giocate sono prove simulate, registrate in `data/registro.json`.
- "Cerca i risultati..." = cercare sul web e chiudere le giocate nel registro.

## Il metodo (stato attuale)
- Giocata principale verificata: **Bet365 in ritardo**. Bet365 paga sopra la quota equa del consenso di tutti i
  book (Sbobet, Crown, 188bet, 12bet, 18bet, Bet365, pesati per categoria; Crown e 188bet, clonati, contano
  una volta sola) alle quote di chiusura.
  Vale per l'handicap asiatico e per l'Over/Under su tutte le linee.
- Blocchi: niente giocate contro il movimento concorde di spread e 1X2; niente Under con favorito netto
  (0.75-1.25 gol) e linea gol <= 2.25.
- Notifiche ntfy solo per le giocate Bet365 confermate al via, a partita non iniziata, con la quota minima.
- Il registro automatico (`scripts/registra_giocate.py`, ogni ora alle :52) registra e chiude le giocate e le
  verifica alle quote di chiusura finali.
- Revisione settimanale: `scripts/revisione.py`.

## Disciplina dei test (obbligatoria)
- Una regola nuova si adotta solo se il criterio è fissato PRIMA di guardare i risultati, se è positiva nel
  periodo di scoperta (agosto-settembre) e se resta positiva nella verifica fuori campione (ottobre-dicembre, poi
  i mesi nuovi). Scrivere il criterio nel docstring dello script prima di lanciarlo.
- Mai cambiare il metodo per una giornata o una settimana storta: servono centinaia di giocate.
- Ogni test va salvato in `scripts/` con il risultato in `data/backtest/`, anche quando la regola fallisce.

## Lezioni imparate (errori e test falliti)
1. **Hash dei book che cambiano** (dicembre 2026): il sito cambia periodicamente gli indirizzi delle tabelle.
   Si leggono dinamicamente dal menu di nextgame.html (`book_hash`). Se tutto dà 404, controllare prima questo.
2. **Regole proposte troppo adattate ai dati**: solo book in ritardo, niente Sbobet/12bet e stake proporzionato
   all'EV avevano +13.8% in agosto-settembre ma solo +4.7% fuori campione. Non adottate. Lezione: il periodo di
   scoperta sovrastima sempre.
3. **"Valore da verificare" illusorio**: il ROI calcolato alla quota minima non è reale; il modello coincide con il
   mercato (Brier 0.2139 contro 0.2140). Vantaggio solo dove un book paga sopra la quota equa.
4. **Movimenti delle quote**: da soli non danno vantaggio oltre la quota di chiusura. La divergenza spread/1X2 è
   rarissima (0.2%). Andare contro il movimento concorde perde circa il 5% (da qui il blocco).
5. **Sbobet come unico riferimento**: rende meno del consenso (+4.8%/+7.7% contro +13.2%/+8.0%). Come conferma
   aggiuntiva non migliora in modo stabile. Il consenso di più book è più stabile del singolo book migliore.
6. **Over/Under solo su 4 linee .5**: le giocate Bet365 erano quasi tutte sullo spread. Estese a tutte le linee
   OU (+6.4% / +16.0% fuori campione).
7. **Orari delle attività programmate**: un orario al minuto 0 veniva spostato di circa 10 minuti, quindi le
   conferme arrivavano a partita iniziata. Usare minuti non tondi (:58, :13, :28, :43) e controllare
   `last_fired_at`.
8. **Sessioni programmate nuove**: non possono fare push (403). Per salvare dati serve la sessione persistente
   del registro (:52).
9. **Notifiche a partita iniziata**: la pagina di confronto mostra ancora le quote pre-partita, ma l'utente non può
   più giocarle. Su ntfy non si inviano.
10. **Categorie di campionato**: nessuna da escludere. Bet365 è più in ritardo nelle serie minori e nelle coppe.
11. **Crown = 188bet** (quote identiche): contavano due volte nella quota equa. Test su 139 giorni (dic 2026):
    contandoli una volta Bet365 in ritardo passa da +11.7% a +11.9% (ago-set) e da +9.2% a +10.3% (ott-dic), con
    circa il 6% di giocate in meno. Adottato (`dedup_clones`, attivo di default). Miglioramento piccolo, fiducia
    media: e' soprattutto una correzione di metodo.
12. **Processi lunghi in background**: il computer cloud puo' riavviarsi di notte e interromperli. Lanciarli come
    attivita' tracciata e renderli riprendibili (backtest.py salta i giorni gia' fatti).
13. **Segnali Bet365 spariti prima del via** (21 dic 2026): su 3 giorni, 57 segnali delle :52 su 76 spariscono in
    chiusura, quasi sempre perche' Bet365 si corregge. Resa provvisoria +43% (47 partite, molto fortunata e non
    ripetibile), valore +6.5% contro la chiusura, come i confermati. NON adottato: criterio in
    `scripts/backtest_segnali_spariti.py` (almeno 200 spariti dal 22/12). Dubbio aperto: la quota mostrata dal sito
    potrebbe non essere piu' disponibile su Bet365; va controllata dal vivo.
14. **Resoconti incompleti**: "nessuna giocata" va detto distinguendo i segnali delle :50 dalle conferme al via, e
    citando i segnali spariti.
15. **"Non arrivano segnali"** (24 dic 2026): per rispondere serviva ricostruire tutto a mano (ntfy conserva i messaggi
    solo circa 12 ore e le sessioni programmate non salvano nulla). Ora si lancia prima `python scripts/diagnosi.py`
    e si ricontrollano le chiusure dei segnali "NON confermata". Limite: non dimostra che la notifica arrivi al telefono.
16. **Ora italiana fissata a UTC+1** in scansione e conferme: con l'ora legale (da fine marzo) sarebbe stata sbagliata
    di un'ora. Usare sempre `ZoneInfo("Europe/Rome")`.

## Da fare / da ricontrollare
- Quando gli spariti dal 22/12 arrivano a 200 (e comunque alla verifica del 20 gennaio): rilanciare
  `scripts/backtest_segnali_spariti.py` e applicare il criterio scritto nel docstring.
- Ogni mese: riscaricare l'archivio dei giorni nuovi (`scripts/archivio_scarica.py`) e rifare la verifica di
  Bet365 in ritardo, spread e OU, sui mesi nuovi (fuori campione vero).
- Da metà gennaio 2027: misura del vantaggio di giocare su Sbobet prima della chiusura (`data/quote50`).
- Dopo 2-3 settimane di registro: quante giocate perdono valore tra la notifica e il via (`verifica_chiusura`).
