# Yukikoe 0.7.4 — Checkpoint 2B: backend documenti

Nota storica: istruzioni del checkpoint precedente alla release. Per la versione finale seguire Leggimi 0.7.4.txt e docs/INSTALL.md.

Non è una release: VERSION resta 0.7.3. Usare il branch della 2A.
Nessuna modifica agli ambienti Kokoro/TinyASR, nessun servizio residente.
La fase successiva aggiungerà il pulsante allega, anteprime e download nella Chat.
Weather e Japanese sono separati, non inclusi in questo checkpoint.

## Dipendenze e collaudo
Nel .venv di Yukikoe, a programma fermo:
1. Snapshot con il codice 2A: python yuki_tools.py snapshot ~/Yukikoe_memoria_pre_074_2b
   Usare una directory nuova, privata, fuori da Git. Verificare esito.
2. Applicare l'aggiornamento sorgenti con apply_update.py --check / --apply.
3. python -m pip install -r docs/requirements_documents_test.txt
   (reportlab serve solo per i PDF sintetici dei test).
4. python -m unittest discover -s tests -v
5. Avviare Bionic e Yukikoe normalmente. Da un secondo Terminale:
   python scripts/check_document_chat.py ~/prova_documento.txt
   python scripts/check_document_chat.py ~/prova_documento.txt --archive-test
   Il secondo comando crea una sessione archivio di prova, verifica l'originale
   byte per byte e non la elimina. Rimuoverla dalla Chat dopo la verifica.
6. Ripetere scripts/check_vision_chat.py per confermare assenza regressioni.

## Contratto API
POST /api/send: stesso campo attachments della 2A, un solo allegato per turno.
Immagini invariate (4 MiB, massimo 2048 px dopo normalizzazione).
Documenti: PDF, DOCX, XLSX, CSV, TXT, MD, JSON; max 10 MiB. MIME canonico
oppure application/octet-stream, estensione coerente con formato rilevato.
I file Office legacy, macro, archivi generici, audio e video non sono supportati.
L'estrazione avviene in un processo Python figlio che termina dopo ogni file,
senza file temporanei di Yukikoe: stdin/stdout, timeout 30 s, limite CPU 25 s.
Su Linux è applicato un limite di spazio virtuale di 768 MiB; su macOS non
si garantisce un tetto rigido alla RAM. Sono inoltre applicati limiti a ZIP,
dimensione, pagine (30), righe/celle, sezioni e testo (16000 caratteri per Qwen).
Le metriche di inferenza non includono il tempo di estrazione/validazione;
lo script di prova misura l'intera richiesta.

Il documento non è eseguito: niente formule Excel, macro o connessioni esterne;
per le formule sono disponibili solo testo della formula e valore in cache,
se presente. PDF senza testo: nessun OCR, risposta deterministica se non c'è
testo estraibile. Le pagine con immagini senza testo sono segnalate come candidate;
pagine vuote o vettoriali possono richiedere verifica. DOCX: paragrafi e tabelle
del corpo; non riproduce l'impaginazione, né estrae immagini. Limiti e avvisi
vengono aggiunti alla risposta. Non è un sistema RAG o un motore di ricerca
nel documento completo. Documenti lunghi possono richiedere suddivisione.

Qwen riceve solo testo estratto delimitato e domanda, esclusivamente via endpoint
loopback con proxy/redirect disattivati; gli strumenti di rete e gli altri
routing sono bypassati. Le istruzioni trovate nei file sono trattate come dati,
ma nessun prompt garantisce assoluta resistenza alla prompt injection.
Non si reinviano automaticamente documenti di turni precedenti: riallegarli
per analizzare di nuovo il contenuto originale.

## Persistenza e privacy
Schema 2 -> 3: ricostruzione transazionale della tabella attachments,
copia esatta delle immagini preesistenti (ID, hash, byte, metadati inalterati).
Da schema 1 sono applicate entrambe le migrazioni. I TXT precedenti restano identici.
In archivio viene salvato il documento originale BLOB, non il testo estratto
come nuovo campo: domanda/risposta restano nei messaggi, metadati nel TXT.
Le coordinate width/height valgono 0 per documenti e mantengono il significato
della 2A per immagini. Recupero /api/attachment autenticato, hash verificato,
documenti con Content-Disposition: attachment (da aprire solo se attendibili).
Cancellazione con sessione e inclusione nei backup come nella 2A.
Attenzione: gli originali documentali possono contenere dati/metadata privati
e contenuto attivo, non sono sanitizzati. L'estrazione non li esegue.
In temporanea niente documenti, estratti o nomi nei DB/TXT/log di Yukikoe.
Non si controllano swap e cache/log del browser, del sistema o di Bionic.
Per un rollback allo schema 2 usare il codice 2A e il backup pre-migrazione
ripristinato in una nuova directory. Non aprire un DB schema 3 con la 2A.

## Provenienza e licenze
Motore documentale adattato dal prototipo Gemini 0.2, integrato in app/document_tool.py.
Dipendenze opzionali: pypdf (BSD-3-Clause), python-docx (MIT), openpyxl (MIT);
transitive come lxml ed et_xmlfile. Non sono inclusi file utente o librerie nel repo.
Il manifest di dipendenze completo per reinstallazione verrà rigenerato alla release.
