# Yukikoe Personal Assistant — 0.7.3

Assistente personale locale per macOS: voce, chat, strumenti deterministici,
memoria SQLite e TXT, monitoraggio, gestione separata dei dati privati.
Motore di inferenza esterno (Bionic, API compatibile OpenAI); nessuna
dipendenza da un modello specifico nel formato dati.

Yukikoe è il nome pubblico del progetto; Yuki resta il nome dell'assistente
e il prefisso tecnico. Comandi `yuki_*.py`, variabili `YUKI_*`, identificatori
API, credenziali, archivi e percorsi non cambiano.

## Avvio

Con prerequisiti e ambienti già installati:
```bash
source .venv/bin/activate
python yuki_voice.py --lan
```

- Terminale: input vocale o testuale.
- Yukikoe Control Center: porta 8765, monitor e wiki; token/s, tempi e
  conteggi numerici anche in temporanea. Nessuna cronologia temporanea.
- Yukikoe Chat: porta 8766, profili, reasoning, sessioni temporanee e archiviate.
- Catalogo giochi: `python yuki_games.py --help` (CLI); in Chat e voce: `/giochi aiuto`, `/giochi statistiche`, `Ce l'ho Final Fantasy X?`. Risposte dirette SQLite, senza LLM.

Leggere il Leggimi incluso prima di migrare o installare.

## Struttura
```text
app/              memoria, sessioni, telemetria, rete, percorsi
agents/           calcolo, tempo, ricerca web, archivio giochi
interfaces/       voce, Chat, Control Center, worker TTS
interfaces/web/   asset web senza CDN
database/         schemi SQL versionati (nessun database personale)
config/           default pubblici, no segreti
scripts/          installazione, manutenzione, migrazione e CLI
tests/            fixture sintetiche e regressione
docs/             documentazione tecnica e operativa
data/             creato al primo uso/migrazione, privato e ignorato
  memory/db/      SQLite delle sessioni e della memoria
  memory/originali/  originali TXT
  games/          SQLite, sources/ e media/
  inventory/      inventario di ambiente
  legacy/         eventuali note e import originali
```

I percorsi sono risolti rispetto alla directory del progetto, non al
working directory. Non pubblicare data/, venv, log, password, certificati,
inventari, modelli o backup. Il codice originale del progetto è distribuito con licenza MIT. Le dipendenze
e i modelli mantengono le proprie licenze. Vedi ../SECURITY.md.

## Ricerca ed eliminazione dalla Chat

- Cerca nei messaggi: ricerca nell’intero archivio SQLite, anche oltre i 200
  messaggi più recenti. Il filtro dei titoli resta separato.
- Lente in alto: ricerca nella conversazione corrente; in temporanea solo
  nei messaggi presenti nel browser. Nessun invio al modello.
- Elimina in alto oppure ⋯ nella lista: conferma esplicita, rimozione SQLite
  e TXT. Sessioni aperte, protette o collegate a ricordi non sono eliminabili.
- I backup esterni restano; non è una cancellazione forense. Dopo una
  eliminazione archiviata viene svuotata la cronologia RAM del Control Center.

## Telemetria e privacy

In temporanea si mostrano richiesta numerica corrente/ultima, ultima inferenza
e totali aggregati in RAM, senza salvare testo, ricordi o cronologia temporanea.
Le metriche delle richieste temporanee non entrano nell'esportazione diagnostica.
I token dichiarati dall'API sono distinti dalle stime (≈); il monitor si azzera
al riavvio. Non cambia la policy della memoria né l'eventuale lettura dei
ricordi confermati dalla Chat.

## Collaudo
`python -m unittest discover -s tests -v`

La 0.7.3 aggiunge ricerca ed eliminazione delle conversazioni dal browser.

La 0.7.2 introduce il marchio Yukikoe e la telemetria temporanea. Vedi Leggimi 0.7.2.txt.

La 0.7.1 aggiunge Kokoro multilingue con modello condiviso, interruzione vocale e riepiloghi; preparazione: vedere Leggimi 0.7.1.txt.

La versione 0.7.0 aggiunge il catalogo conversazionale alla struttura modulare 0.6.5; nessuna modifica
dello schema SQLite giochi o memoria. Vedi docs/Architettura.txt.


## Screenshot

### Control Center
![Yuki Control Center](screenshots/controlcenter.png)

### Yuki Chat
![Yuki Chat](screenshots/chat.png)

### Impostazioni vocali multilingua
![Impostazioni vocali](screenshots/voce.png)
