# Tool Calling P0 — 0.7.6

Nessuna migrazione, dipendenza o scrittura nei due database di gioco.

Il dispatcher condiviso in app/tool_calling.py registra schemi e handler
Python autorizzati. agents/games_query.py espone un solo strumento
games_query con action search/count/platforms/change, modalità di
corrispondenza title/contains/code/franchise, filtri combinabili e campi
richiesti. change restituisce esplicitamente indisponibilità; non salva.
In modalità nativa, una protezione mirata rifiuta prima dell'inferenza
le richieste esplicite di registrazione/modifica del catalogo. Non è un
riconoscitore universale e non impedisce tutte le possibili allucinazioni
del modello; nel percorso legacy o con allegati non viene applicata.
Il modello non genera SQL né riceve il database. Il catalogo personale è
l'autorità per il possesso; GMA è opzionale e in sola lettura. I filtri
lingua/genere conservano le regole del bridge; nessuna inferenza su audio
o testo. Titoli parziali o fuzzy non confermano possesso. La sola nota
finale (no box) è alias di ricerca, non modifica del record.
Campi personali e durata non sono ancora gestiti; regista non disponibile.

Chat e terminale condividono stream_yuki. In modalità P0 le richieste
naturali non transitano più dal vecchio router dei giochi; /giochi e /games,
calcolatrice/ora, web e allegati conservano i percorsi esistenti.
Una richiesta API nativa non-streaming (come nei benchmark Mac) può
rispondere direttamente se non sceglie un tool, o emettere un solo tool.
Python valida gli argomenti e costruisce testo e TTS senza seconda inferenza.
Le chiamate incomplete, multiple, sconosciute o JSON non valido vengono
rifiutate; non si tenta di eseguire il testo del modello. L'endpoint deve
essere loopback, senza proxy o redirect. Il modello può comunque non
scegliere correttamente il tool: non si dichiara una garanzia assoluta.

Trade-off temporaneo: anche le conversazioni testuali normali che passano
da Qwen con tools attivi ricevono il testo a fine chiamata, non in streaming.
L'opzione reasoning del server non viene inviata in questa modalità
compatibile con il benchmark (rimane per percorsi precedenti).
Il profilo regola istruzioni e budget (minimo 1024 token). Il monitor e
l'archivio riportano la route qwen per la chiamata; il metadato tool e
games_s distinguono l'operazione Python, con TTS sintetico separato.

Configurazione: impostare YUKI_GAMES_REVIEW_DB prima dell'avvio.
Per ripristinare il comportamento precedente, impostare
YUKI_TOOL_CALLING=0 e riavviare. Non cambia il database.

Replay delle 40 domande dal primo report privato, sullo stesso catalogo e
revision GMA:
    python scripts/benchmark_native_tools.py --reference PERCORSO_REPORT.jsonl

Il replay verifica operazione, argomenti, ID e valori di riferimento e
salva testo e tempi in un nuovo report privato fuori dal repository.
I due casi acquisto sono superati solo come rifiuto esplicito, non come
registrazione simulata. Il replay misura la selezione del modello, non
la protezione applicativa prima dell'inferenza. I riferimenti originali non vengono distribuiti.
Il risultato di una domanda può restare ambiguo anche se gli ID coincidono.

P1 futuro: inserimento con conferma, duplicati, stato e cronologia date;
P2: arricchimento periodico (non blocca acquisto), Web Engine condiviso,
durate HLTB main/main+extras/completionist con provenienza e precisione.
P3 e interfaccia web della collezione sospese a tempo indeterminato.
Priorità successiva: Japanese Engine, con P1 da pianificare separatamente;
economia, sport e diario personale restano nell'ordine indicativo.
