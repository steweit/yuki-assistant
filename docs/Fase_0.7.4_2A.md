# 0.7.4 — Checkpoint di sviluppo 2A: backend immagini

Nota storica: istruzioni del checkpoint precedente alla release. Per la versione finale seguire Leggimi 0.7.4.txt e docs/INSTALL.md.

Questo checkpoint non è una release: VERSION e le interfacce restano 0.7.3.
Non effettuarne il merge in main e non pubblicare tag. Continuare sul branch
feature/attachments-0.7.4. I documenti e la UI arriveranno nelle fasi successive.

## Dipendenza

Nel solo ambiente .venv di Yukikoe: `python -m pip install "Pillow>=12,<14"`.
Pillow verifica il formato e decodifica l'immagine in memoria; nessun servizio
cloud, nessun altro modello e nessuna modifica a Kokoro/TinyASR. Il codice
testuale può funzionare anche senza Pillow; allegati e test richiedono Pillow.
Rilevare nuovamente l'inventario delle dipendenze in sede di release.

## Contratto API (stesso Host/Origin/token e autenticazione della Chat)

- POST /api/send: facoltativo `attachments: [{name, mime, data}]` con **una sola**
  immagine, base64 standard senza prefisso data URL. MIME in ingresso PNG, JPEG,
  WEBP. Testo facoltativo se c'è un'immagine. Nessun URL remoto o percorso del Mac.
- Limiti: 4 MiB raw, 4096 px per lato, 8 MP, una sola immagine statica; riduzione
  proporzionale a massimo 2048 px. Si normalizza in JPEG (per JPEG) o PNG (per
  PNG/WEBP), con sfondo bianco se trasparente. Il nome originale è descrittivo,
  non un percorso. Non si conservano EXIF/GPS, ICC, chunk testuali o originale.
  Il risultato normalizzato deve rientrare in 4 MiB. I pixel possono comunque
  contenere dati personali visibili.
- Una singola richiesta pesante entra nel gate condiviso prima della lettura
  del corpo; upload, inferenza e recupero sono serializzati. Le richieste
  con immagine bypassano tutti gli strumenti, incluso il web. Inferenza
  esclusivamente sull'endpoint loopback configurato, senza proxy o redirect.
  Nessuna stima dei token visivi basata sulla lunghezza della base64.
- GET /api/history: sui messaggi utente con immagine compare `attachments`
  con ID, nome, MIME normalizzato, larghezza/altezza, byte, SHA-256; mai i byte.
- POST /api/attachment: `{session, attachment}` (UUID), restituisce i pixel
  normalizzati come PNG/JPEG, MIME esplicito, cache no-store; richiede token
  e Origin. Solo allegati della sessione richiesta, in archivio keep, turno
  concluso, verifica SHA-256. Nessuna ricerca pubblica o directory servita.
- Le immagini precedenti NON vengono reinviate automaticamente al modello;
  resta il contesto testuale già esistente. Per un'ulteriore analisi visiva
  riallegare l'immagine. Il supporto alle immagini non è OCR infallibile.

## Archivio e privacy

Schema memoria 1 -> 2, migrazione additiva transazionale al primo avvio.
Fare uno snapshot verificato **prima** di aggiornare, a Yukikoe fermo.
Il programma 0.7.3 non può aprire schema 2: per tornare alla vecchia versione
serve ripristino dello snapshot pre-migrazione in una directory separata,
non un downgrade in-place. Snapshot/database contengono dati privati non
cifrati. Gli originali TXT precedenti mantengono gli stessi byte; nuove righe
utente con allegato registrano soltanto i metadati. I pixel normalizzati
sono BLOB SQLite in tabella attachments, FK sul messaggio con cascade:
commit atomico con il turno, cancellazione definitiva dalla copia attiva
con la sessione, backup SQLite esistente comprensivo dei BLOB e verificati
tramite SHA-256. Non è cancellazione forense; backup esterni restano.
Un allegato accettato in archivio resta con il turno anche in caso di errore
o interruzione successiva. In temporanea i byte non sono scritti nel DB,
TXT, file temporanei, log o telemetria di Yukikoe. Possibili cache/log propri
di browser e motore di inferenza non controllati da Yukikoe.
Non condividere database o backup su GitHub.

## Collaudo

1. A Yukikoe fermo, su 0.7.3: `python yuki_tools.py snapshot ~/Yukikoe_memoria_pre_074_2a`.
   Usare una directory nuova. Conservare il backup fuori dal repository.
2. Applicare il checkpoint, installare Pillow se necessario. Avviare i test.
3. Avviare Bionic e `python yuki_voice.py --lan`. In un secondo Terminale,
   dalla radice di Yukikoe: `python scripts/check_vision_chat.py ~/prova.jpg`.
4. Ripetere con `--archive-test` per creare unicamente una conversazione di
   prova, verificarne i metadati e scaricare l'immagine dal backend.
   Non viene eliminata automaticamente; si può eliminare dalla Chat esistente.
5. Le modifiche grafiche (anteprima, allega, drag & drop) NON sono presenti.
   Non pubblicare prima dei checkpoint documenti, frontend e collaudo finale.
