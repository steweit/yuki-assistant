# Yuki Personal Assistant — 0.7.1

Assistente personale locale per macOS: voce, chat, strumenti deterministici,
memoria SQLite e TXT, monitoraggio, gestione separata dei dati privati.
Motore di inferenza esterno (Bionic, API compatibile OpenAI); nessuna
dipendenza da un modello specifico nel formato dati.

## Avvio

Con prerequisiti e ambienti già installati:
```bash
source .venv/bin/activate
python yuki_voice.py --lan
```

- Terminale: input vocale o testuale.
- Control Center: porta 8765, monitor e wiki.
- Chat: porta 8766, profili, reasoning, sessioni temporanee e archiviate.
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

## Collaudo
`python -m unittest discover -s tests -v`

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
