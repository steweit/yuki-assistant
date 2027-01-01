# Yukikoe 0.7.5 — fase 2: dettatura web e OCR rapido

Nota storica: checkpoint precedente alla release. Per la versione finale
seguire Leggimi 0.7.5.txt e docs/INSTALL.md.

Prerequisito: fase 1B (backend POST /api/transcribe) funzionante. VERSION resta
0.7.4 fino alla chiusura della release. Non installa altri modelli o servizi.

- Microfono: solo su richiesta, browser in contesto sicuro (localhost o HTTPS
  con certificato attendibile). AudioWorklet, mono PCM16 16 kHz, max 60 s,
  min 300 ms, solo memoria. Nessuna riproduzione o registrazione in background.
  Nessun MediaRecorder fallback attivato nella Chat: browser incapace = tasto
  disabilitato. Il modulo MIT proviene dal prototipo 0.2 collaudato su Mac.
- Trascrivi: rilascia microfono e AudioContext, invia il WAV al solo server
  Yukikoe, /api/transcribe; nessun invio al modello Qwen e nessuna conversazione
  creata. TinyASR genera testo, aggiunto alla bozza (non la sostituisce). Il testo
  si può correggere e poi inviare esplicitamente. "Annulla" scarta la registrazione
  o la risposta tardiva; durante una trascrizione il server può rimanere occupato
  fino alla conclusione o al timeout. Non esiste un comando di kill remoto ASR.
- 60 s: stop e trascrizione automatici (non invio del messaggio).
- Navigazione e invio bloccati durante dettatura; perdita visibilità/pagina chiusa
  annulla. Rilascio anche se il browser risponde tardi al permesso.
- Stop locale della riproduzione TTS prima di attivare il microfono.
- OCR rapido: allegare immagine o documento, selezionare JA (default), Auto,
  IT o EN, premere OCR per preparare /ocr ja (o la lingua scelta), poi Invia.
  Non sovrascrive una bozza non OCR. OCR usa il backend già integrato.
- Limiti: connessione LAN HTTP non abilita il microfono. Il browser deve
  considerare attendibile il certificato HTTPS di Yukikoe anche sul client.
  Non si aggiungono deroghe al CSP o richieste a servizi esterni.

Test: python -m unittest discover -s tests -v
Node 22+: node --test tests/test_chat_ui.js tests/test_audio_dsp.mjs tests/test_audio_recorder.mjs
Test browser opzionale (microfono simulato): YUKI_UI_TESTS=1 python -m unittest tests.test_chat_ui -v
Collaudo fisico da effettuare su Mac e client LAN (permesso, stop, annulla,
ripetizioni, 60s, trascrizione, nessuna persistenza audio).
