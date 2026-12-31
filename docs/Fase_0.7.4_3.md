# Yukikoe 0.7.4 — Checkpoint 3: allegati nella Chat

Nota storica: istruzioni del checkpoint precedente alla release. Per la versione finale seguire Leggimi 0.7.4.txt e docs/INSTALL.md.

Prerequisito: fase 2B già installata e collaudata. VERSION rimane 0.7.3.
Nessuna migrazione SQLite, nuova dipendenza runtime o modifica a Bionic, OCR,
motore documentale, voce, Japanese Engine o Control Center.

## Utilizzo
- Pulsante Allega nella zona del messaggio; selezionare un file locale.
- Trascinare un file nella zona di scrittura (bordo evidenziato).
- Incollare uno screenshot dagli appunti nel campo di testo. Incollare solo testo
  mantiene il comportamento normale del campo.
- Un solo allegato per turno. Prima dell'invio si può rimuoverlo. Se si seleziona
  un secondo file, il primo non viene sostituito implicitamente.
- Immagini PNG, JPEG, WebP: 4 MiB al massimo; server: 8 MP e 4096 px per lato.
  L'anteprima locale è mostrata solo se il controllo preliminare dell'header
  consente di leggere dimensioni compatibili. Il server valida e normalizza
  comunque l'immagine in modo indipendente. Nessun ridimensionamento lato
  browser imposto: si preserva la qualità per l'analisi.
- Documenti PDF, Word DOCX, Excel XLSX, CSV, TXT, Markdown, JSON: 10 MiB.
  Anteprima di nome, tipo e dimensione; niente rendering Office/PDF nel browser.
- Se non viene digitata una domanda, Yuki usa la richiesta predefinita della 2B.
- Un rifiuto HTTP prima della conferma del turno ripristina il testo e allegato
  nel compositore. Un'interruzione di rete non equivale a mancata archiviazione:
  nessun reinvio automatico; verificare lo storico prima di riprovare.
- Dopo il salvataggio, le immagini archiviate sono visualizzabili su richiesta
  con Mostra immagine; Scarica recupera l'allegato originale (documento) o
  normalizzato (immagine), con estensione coerente con il MIME. L'anteprima
  non è un OCR. Al massimo una immagine archiviata aperta per volta. Nessun
  prefetch di tutti gli allegati dello storico.
- In temporanea i documenti non sono recuperabili dopo l'invio; restano solo i
  metadati mostrati nel turno e il testo della conversazione. Le ultime cinque
  anteprime di immagini restano in RAM del browser mentre la chat è aperta,
  quelle più vecchie vengono rilasciate. Cambio conversazione, modalità o
  nuova chat rilasciano anche il file pendente e le anteprime; viene svuotata
  la bozza. Non si persiste nulla nel browser tramite localStorage/IndexedDB.
- Nessun allegato viene reinviato automaticamente nei turni successivi.
- Limiti e avvisi per documenti e OCR sono quelli della fase 2B.

## Backend
Il contratto POST /api/send è invariato. L'evento NDJSON session aggiunge
attachments solo quando un allegato è stato archiviato, con i metadati già
esposti in /api/history, senza byte. In temporanea non sono restituiti ID di
allegati. /api/attachment mantiene controllo sessione, token, Origin,
integrità hash e gate condiviso. Il frontend usa fetch POST e URL blob locali,
non route GET pubbliche. Il CSP ammette blob: solo anche per le immagini;
script, rete e altre policy restano invariate. I download sono azioni
esplicite dell'utente, non aperti o eseguiti automaticamente.

## Collaudo
Prima di applicare il checkpoint, chiudere Yukikoe (Bionic può restare acceso).
Eseguire apply_update.py --check, poi --apply solo se il controllo è riuscito.
A progetto aggiornato:
  python -m unittest discover -s tests -v
I test Python includono integrazione HTTP/storage e metadati dell'evento.
Cinque test browser Playwright sono facoltativi e saltati normalmente:
  YUKI_UI_TESTS=1 python -m unittest tests.test_chat_ui -v
Richiedono Playwright e Chromium installati in un ambiente di test, non
installarli in .venv di produzione soltanto per questa fase.
Se Node è già disponibile, test delle funzioni client senza dipendenze:
  node --test tests/test_chat_ui.js
I test Node utilizzano uno stub DOM: non sostituiscono un vero test del browser.

Avviare Yukikoe, ricaricare la pagina Chat:
1. Temporanea: Allega una foto già collaudata, controllare anteprima, Rimuovi,
   allegare di nuovo e inviare senza domanda. Verificare risposta e anteprima.
2. Trascinare prova.docx o prova.pdf nella zona di scrittura, inserire domanda.
3. Incollare uno screenshot nel campo di testo, verificare che diventi allegato.
4. Archiviata: allegare prova.xlsx, chiedere il prezzo della tastiera, verificare
   Scarica e riaprire la conversazione dallo storico. Aprire anche l'anteprima di
   una precedente immagine archiviata. Verificare una seconda immagine.
5. Provare due file insieme, un formato non supportato e un'immagine corrotta
   (file di testo rinominato .png) per verificare messaggi e recupero bozza.
6. Verificare che un cambio conversazione scarti l'allegato pendente e che
   ricerca, eliminazione, invio testo e stop audio siano ancora funzionanti.
7. Collaudare dal client LAN sul browser usato abitualmente e se disponibile su
   schermo piccolo. Il certificato LAN esistente non è stato modificato.
8. Non pubblicare prima della fase 4: versione, documentazione e ultima verifica
   privacy, backup e test.

## Limiti
Una richiesta alla volta come in 2B. Stop interrompe il client e richiede
l'annullamento al server; un parser già in esecuzione prima della registrazione
della richiesta può terminare solo al proprio timeout. I file grandi richiedono
memoria per la codifica base64, già limitata dal backend. Il browser può avere
cache e gestione interna della memoria proprie, non controllabili da Yukikoe.
