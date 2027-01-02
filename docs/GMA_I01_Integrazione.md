# GMA-I01 — consultazione dei metadati giochi

Integrato in Yukikoe v0.7.6 sulla base v0.7.5. Nessuna migrazione.
Il catalogo personale SQLite resta l'unica fonte di possesso, codici, titoli
originali, piattaforme e stato. Il database review GMA v2 è opzionale.

## Configurazione

Prima di avviare Yukikoe da terminale, impostare la variabile d'ambiente
(con il proprio percorso effettivo):

```bash
export YUKI_GAMES_REVIEW_DB="$HOME/Yukikoe-workspace/Database/yukikoe_games_review.sqlite"
```

Avviare poi Yukikoe normalmente dallo stesso ambiente; riavviare i processi
chat/voce già in esecuzione. Per disattivare: `unset YUKI_GAMES_REVIEW_DB`
e riavviare. Non è richiesto copiare il review DB sotto data/games.
In test o su archivi alternativi si può iniettare esplicitamente
`GamesTool(root, review_path=path)`. Un root alternativo non eredita il
database personale impostato nell'ambiente.

## Comportamento

- I comandi 0.7.5 conservano la ricerca e i conteggi personali.
- `/giochi info TITOLO` e `/giochi id NUMERO`: dettaglio dei campi approvati,
  origine (manuale/LaunchBox/Libretro) e scope. Se il titolo è ambiguo,
  specificare l'ID. Non si presume un contesto conversazionale implicito.
- `/giochi serie NOME | PS4`: franchise approvato, corrispondenza normalizzata
  esatta, copertura dichiarata; non è un catalogo completo di una serie.
- Genere/lingue usano i valori approvati interpretabili e, in assenza,
  i valori importati originali. I conteggi per fonte sono separati.
  Il genere non inventa una tassonomia; riconosce le equivalenze esistenti,
  incluse RPG/role-playing. Per le lingue si riconoscono i codici e nomi
  espliciti delle sei lingue già supportate; valori ambigui ricadono sui
  dati originali. Disponibilità non significa necessariamente audio/testo.
- Gli alias derivati provengono esclusivamente da title/alternate_title
  effettivi di edizione esatta o origine manuale. Non modificano gli originali.
- Per dettaglio esatto univoco, eventuali ipotesi sono isolate: solo campi
  semplici consentiti, candidato accepted, scope ammesso, proposte residue
  coerenti e nessun conflitto pertinente. Per prudenza, non vengono proposte
  descrizioni, date, anni, alias o seriali pending. Nessuna ipotesi influenza
  possesso, filtri, conteggi, serie o TTS.
- Le statistiche/mancanti restano quelle delle colonne originali.
- Nessun modello, servizio di rete, processo residente o cache persistente.

## Verifica identità e accesso

Il review è aperto con URI mode=ro, query_only, trusted_schema disattivato,
timeout di un secondo e transazione di lettura. Si verifica user_version=2
e review_meta, poi si confronta il digest inventory di import_runs.inputs_json
con import_batches.sha256 (non il fingerprint composito). Il lotto deve
avere esattamente lo stesso insieme di ID, numero di record e tutte le
colonne originali, incluso row_no. Una discordanza blocca l'intero adapter,
non il catalogo. I nuovi record senza origine, altri lotti o record archiviati
non ereditano dati. I metadati esterni effettivi sono verificati anche rispetto
a proposta, candidato, scope e revisione. Schema assente/incompatibile o
errore di lettura: fallback esplicito, senza creare il file.

Il collegamento usa l'identità di importazione immutabile, non confronta
gli ID interni. I record vengono riletti a ogni richiesta che necessita
metadati; niente query per singolo elemento. Possesso e ricerca finale
continuano a usare v_owned. Le richieste banali dei conteggi non aprono review.
Il profilo usa un insieme esplicito di chiavi; valori non riconosciuti,
JSON invalido e null non sono presentati come fatti. Paginazione a 8.
È disponibile un controllo con DDL reale da archivio GMA 0.1.2 estratto:
```bash
YUKI_TEST_GMA_SCHEMA_DIR="/percorso/sorgenti-gma" python -m unittest tests.test_games_metadata -v
```
Senza variabile i test sono autonomi con fixture sintetiche. Il collaudo
con database reali e latenza va eseguito sul Mac, dopo verifica della patch.

## Precisione date e diagnosi (correzione GMA-I01)

Il campo approvato release_date_iso viene normalizzato in memoria:
YYYY diventa YYYY-01-01 (precisione anno), YYYY-MM diventa YYYY-MM-01
(precisione mese), YYYY-MM-DD mantiene la precisione giorno. Il valore
originale e la precisione restano disponibili nel profilo; in risposta
le date convenzionali sono esplicitamente marcate. Il primo gennaio
di una data completa non viene trasformato in una data parziale.
Date impossibili sono scartate, mai corrette arbitrariamente.
Il campo release_year conserva la sua semantica distinta.
Nessuna scrittura o migrazione: il futuro agente potrà verificare date
parziali e primi gennaio con provenienza e revisione.
Gli scarti dei campi supportati sono conservati per ID, chiave e motivo
in Snapshot.invalid_fields; gli avvisi di risposta riguardano i campi
mostrati o quelli potenzialmente incidenti sul filtro corrente.
L'indisponibilità dell'intero archivio resta segnalata anche a voce.
Le risposte univoche dicono titolo, piattaforma e genere (se disponibile),
distinguendo origine approvata e originale; non leggono descrizioni,
ipotesi o avvisi di validazione estranei.

## Ricerca titoli e punteggiatura (seconda correzione GMA-I01)

La ricerca esatta e parziale tratta la punteggiatura come separatore
di parole (es. un titolo con due punti è ricercabile senza due punti).
Si applica ai titoli originali, agli alias locali e ai titoli approvati
GMA. Niente fuzzy matching, eliminazione delle parole o conversione dei
numeri romani; XII e XIII restano distinti. I simboli significativi
come +, &, #, @, % e * restano distinti. Titoli equivalenti dopo questa
normalizzazione possono restituire più edizioni. Le corrispondenze
soltanto parziali rimangono esplicitamente incerte.
La normalizzazione globale, i codici, gli ID, le piattaforme, i generi
e i franchise restano invariati; nessuna modifica al database.
Una domanda generica "Ho X?" viene intercettata solo se X corrisponde
a un titolo o alias locale. Per un titolo sconosciuto usare una domanda
esplicita ("Ho il gioco X?", "Ho X per PS4?") o /giochi info X.

## GMA-I02 — Richieste vocali e ricerca prudente

Le richieste naturali tollerano il punto finale della trascrizione, Ho/O,
Possiedo (anche seguito da il gioco), Tra i miei giochi c'è e Nella mia
collezione c'è, oltre ad alcune formule introduttive. Ho/O senza indizi
di catalogo richiede comunque una corrispondenza; una piattaforma o una
formulazione esplicita consentono anche una risposta negativa.

La modalità `best` del servizio Python, usata da /giochi cerca, info
e richieste naturali, verifica prima la corrispondenza normalizzata,
poi equivalenze, parziali e infine suggerimenti. I capitoli romani
canonici da I a XXXIX sono confrontabili con numeri arabi come parole
separate (I soltanto in fine di titolo); gli zero iniziali non vengono
rimossi. Una sola giunzione di parole alfabetiche è ammessa per titoli
di almeno due parole e dieci caratteri. Si privilegia il titolo esatto
rispetto alle equivalenze, per evitare collisioni. Codici, ID, piattaforme,
titoli originali, alias non approvati e schema restano invariati.

Per i suggerimenti servono almeno tre parole, due parole iniziali uguali,
numeri identici e al massimo due modifiche di carattere. Non sono conferme
di possesso; ripetere il titolo esatto oppure usare /giochi id NUMERO.
Nessuno stato conversazionale viene aggiunto. La ricerca non è un
correttore ASR universale e può perdere titoli molto alterati.
Una frase generica o il solo titolo senza domanda può raggiungere Qwen.
Il prompt generale originale è ripristinato. Fuori dai comandi riconosciuti
Qwen non verifica necessariamente il catalogo e può sbagliare.
Per verificare il possesso usare Ho il gioco TITOLO (anche O/Oh),
Possiedo il gioco TITOLO o Tra i miei giochi c’è TITOLO. Questi tre
comandi consultano sempre SQLite, anche se il titolo manca. Le scorciatoie
storiche restano disponibili senza garanzia sulle formulazioni libere.
La voce indica il totale delle edizioni e le piattaforme per le ricerche
esatte multiple, indipendentemente dalla paginazione.
