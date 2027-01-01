# 0.7.5 — Checkpoint 1B: backend trascrizione web

Nota storica: checkpoint precedente alla release. Per la versione finale
seguire Leggimi 0.7.5.txt e docs/INSTALL.md.

VERSION resta 0.7.4 fino alla release finale. Usare il branch
feature/web-audio-0.7.5, con Yukikoe fermo durante l'aggiornamento.
Nessuna nuova dipendenza o migrazione. Interfaccia web ancora invariata:
la fase successiva integrerà il registratore Gemini lavoro 0.2, il pulsante
microfono, la revisione del testo e il tasto OCR (giapponese predefinito).

## Contratto API

POST /api/transcribe, Content-Type: audio/wav, corpo binario WAV canonico
RIFF/WAVE PCM signed 16-bit little-endian, mono 16 kHz, fmt chunk di 16 byte,
header di 44 byte, data chunk unico, nessun metadato o byte extra.
0,3–60 secondi, max 1.920.044 byte. Nessun nome file fornito dal client,
niente base64, multipart, compressione o transfer encoding chunked.
L'endpoint usa esattamente i controlli Host, rete, autenticazione LAN HTTPS,
Origin e X-Yuki-Token già applicati a /api/send. Upload entro 15 secondi
dopo il controllo autenticazione; il gate condiviso è acquisito prima della
lettura del corpo e rilasciato anche in caso di errore. 409 se già occupato.
La risposta JSON contiene text, duration_ms, elapsed_ms, language, engine.
Un testo vuoto è possibile; il client non deve inviare nulla automaticamente.
400 formato non valido, 413 limite byte, 408 timeout upload, 503 TinyASR
o area temporanea non disponibile, 502 errore trascrizione, 504 timeout ASR.

## Risorse e privacy

TinyASR è invocato una sola volta per richiesta con gli stessi argomenti
del terminale: modello en-es-it-pt, lingua it, --offline. Nessun Qwen, TTS,
OCR, calcolatrice, memoria o altri tool. Nessun microfono server aperto
dall'endpoint; il gate impedisce che una registrazione/trascrizione nel
terminale e l'elaborazione del WAV web siano eseguite contemporaneamente.
La registrazione sul browser avviene invece prima dell'upload; non riserva
il lock del server, perché non è un'operazione sul server.

TinyASR richiede un percorso file. Il WAV validato viene scritto in una
directory privata 0700, file 0600, nell'area audio-temp già esistente,
esclusa dai backup. Rimozione a fine richiesta anche in caso di errore
o timeout (90 s). In caso di arresto anomalo può restare un file: la pulizia
già prevista all'avvio dopo acquisizione dell'archivio rimuove le directory
record-* residue. Nessuna garanzia di cancellazione forense, assenza di
swap/cache o log interni al software esterno. Il flag offline è quello
già usato nel terminale, non un sandbox di rete del sistema operativo.

Il testo trascritto viene restituito al client, non salvato in DB/TXT/log
né inviato al modello. La prossima fase permetterà all'utente di correggerlo
prima dell'invio come una normale domanda. Solo quel successivo invio
potrà essere archiviato, secondo la modalità Chat selezionata.

Le metriche includono durata audio e tempo dell'endpoint di trascrizione,
non il picco RAM e non l'upload. Nessuna metrica viene aggiunta alla
cronologia. Un client che chiude dopo l'upload non annulla immediatamente
TinyASR: la chiamata può completarsi o andare in timeout, poi il gate
viene rilasciato. L'annullamento del browser prima dell'upload sarà locale.

## Collaudo

    python -m unittest tests.test_audio_input -v
    python -m unittest discover -s tests -v

I test HTTP usano l'archivio sintetico reale e un processo ASR simulato.
Per collaudare TinyASR reale, avviare Yukikoe normalmente e, in un secondo
terminale con .venv attivo dalla radice del progetto:

    python scripts/check_audio_chat.py PERCORSO_WAV

Usare un WAV scaricato dalla pagina demo del registratore. Controllare il
testo e la latenza, e ripetere con il terminale impegnato (409 atteso).
Il test usa loopback (niente proxy o redirect), non crea conversazioni.
Misurare pressione memoria e swap prima/dopo con gli strumenti macOS.
Non inserire il WAV personale nel repository. L'accesso LAN HTTPS effettivo
sarà collaudato con il registratore integrato nella prossima fase.
