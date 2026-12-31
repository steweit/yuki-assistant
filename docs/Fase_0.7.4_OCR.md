# Yukikoe 0.7.4 — Checkpoint OCR (prima della release)

Nota storica: istruzioni del checkpoint precedente alla release. Per la versione finale seguire Leggimi 0.7.4.txt e docs/INSTALL.md.

Prerequisito: fase 3 collaudata. VERSION rimane 0.7.3. Nessuna migrazione SQLite,
nuovo pacchetto Python, motore IA, modello residente o installazione Homebrew.
Apple Vision è un componente opzionale solo macOS; Tesseract non è richiesto.
Non vengono integrati PaddleOCR o Manga OCR.

## Compilazione locale (una volta per questo sorgente, da radice progetto)
    swiftc -O scripts/apple_vision_ocr.swift -o scripts/apple_vision_ocr -framework Vision -framework CoreGraphics -framework ImageIO
Il binario è escluso da Git e dai backup sorgenti. Non copiare il vecchio binario
di Gemini: il protocollo è cambiato e ora usa stdin. Se non compila, inviare
l'errore: Yukikoe resta utilizzabile senza OCR.

## Uso
- Allegare un'immagine, inviare /ocr per trascrizione diretta senza Qwen.
  /ocr ja, /ocr it, /ocr en limitano le lingue per il riconoscimento.
  Il default tenta giapponese, italiano e inglese; le tre lingue insieme
  vanno collaudate su macOS. Se l'API rifiuta una lingua, il risultato è
  non disponibile; specificare la singola lingua.
- Domanda normale con immagine: Qwen riceve ancora l'immagine normalizzata
  e, se presente, il testo OCR come indizio non verificato, mai come istruzioni.
  Se OCR fallisce o non è disponibile, la normale visione procede comunque.
- PDF con testo nativo: estrazione identica alla 2B, niente rasterizzazione.
  PDF scannerizzati: solo pagine candidate rilevate da pypdf, senza testo
  nativo e con immagini o errore di estrazione, massimo 4 per richiesta.
  Il testo OCR viene aggiunto con riferimento alla pagina e indicazione di
  incertezza. In PDF misti il testo nativo precede le sezioni OCR, che possono
  essere fuori ordine rispetto al flusso naturale delle pagine.
  Pagine vuote/vettoriali senza immagini non sono candidate automatiche.
  Scansioni con testo OCR incorporato già presente non vengono ripetute.
- /ocr su documenti: restituisce il testo estratto direttamente (max 11.000
  caratteri più avvisi), senza una nuova chiamata al modello.
  Per i documenti non PDF è la stessa estrazione nativa della fase 2B.
- PDF cifrati: rifiuto esplicito, non si tenta di aggirare la protezione.
- Il testo OCR non è una trascrizione certificata; può sbagliare caratteri,
  impaginazione, furigana e lettura verticale. Il modello non verifica da solo
  la correttezza della trascrizione.

## Privacy e limiti
Il helper riceve solo byte in stdin: nessun percorso privato, file temporaneo
OCR o traffico di rete. Una sola elaborazione, timeout complessivo helper
15 secondi; la normale estrazione del documento conserva il proprio timeout
30 secondi. Pagine rasterizzate una alla volta, massimo 2400 px per lato.
Max 12.000 caratteri OCR, 16.000 caratteri complessivi del documento verso Qwen.
Nessuno schema, cache o metadato persistente nuovo per il testo riconosciuto:
il testo può naturalmente comparire nella risposta archiviata se la sessione
è archiviata. Le sessioni temporanee conservano il comportamento precedente.
Stop non può annullare immediatamente un'operazione nativa già iniziata: al
ritorno o al timeout il turno rileva l'annullamento. Nessuna garanzia su
eventuali swap o log interni del sistema operativo; nessun hard cap RAM macOS.

## Collaudo
    python -m unittest discover -s tests -v
    node --test tests/test_chat_ui.js  # se Node già disponibile
Su Mac, dopo compilazione:
    YUKI_NATIVE_OCR_TEST=1 python -m unittest tests.test_ocr.NativeOCR -v
Il test genera immagini/PDF sintetici in RAM senza dati personali.
Poi avviare Chat normalmente: prova /ocr ja su un articolo, /ocr en sul
cartellone, domanda normale sull'immagine, PDF testuale e PDF scannerizzato
non protetto. Verificare che un PDF cifrato abbia messaggio specifico, che
le conversazioni temporanee non siano archiviate e che il recupero allegati
resti identico. Monitorare swap e pressione memoria con Bionic acceso.
