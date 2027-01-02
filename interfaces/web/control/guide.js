"use strict";
/* Catalogo di prodotto versionato: dati statici, nessuna attività simulata.
   Per aggiornare la roadmap e la wiki, modificare soltanto questi array. */
const YUKI_GUIDE={
 modules:[
  {id:"mod-games",icon:"▦",name:"Videogiochi",version:"0.7.6",active:true,summary:"Catalogo locale delle edizioni possedute e metadati approvati opzionali.",tasks:["Import CSV / catalogo precedente e verifica dei conteggi","Ricerca per titolo, piattaforma, lingua ed edizione","Foto personali facoltative: file esterni con riferimenti nel database"]},
  {id:"mod-notes",icon:"◧",name:"Note / Obsidian",version:"Futura",summary:"Note in testo semplice e documentazione delle versioni.",tasks:["Configurazione del vault autorizzato","Una nota per ogni nuova versione Yukikoe","Ricerca e scrittura controllata di note"]},
  {id:"mod-finance",icon:"€",name:"Finanze",version:"0.9",summary:"Archivio dei movimenti, dei conti e delle spese da Excel.",tasks:["Analisi del foglio originale e import di prova","Categorie, valuta e importi esatti; verifica dei totali","Ricerca spese per importo e periodo, collegamento ai documenti"]},
  {id:"mod-food",icon:"◉",name:"Alimentazione",version:"0.9",summary:"Diario personale e registrazioni dal foglio Excel esistente.",tasks:["Analisi del formato originale e import conservativo","Registrazioni di pasti e misure, senza inventare dati","Storico, correzioni ed esportazione"]},
  {id:"mod-japanese",icon:"文",name:"Giapponese",version:"Da definire",summary:"Supporto allo studio, al lessico e alla grammatica Tobira.",tasks:["Progettare il database di studio partendo dai materiali autorizzati","Ricerca lessico, grammatica e frasi con riferimenti alla pagina","Tracciare progressi, errori e ripassi"]},
  {id:"mod-documents",icon:"▧",name:"Documenti",version:"0.10",summary:"Archivio locale indicizzato di documenti e bollette.",tasks:["Import PDF manuale, estrazione e verifica dei campi","Deduplicazione, indice e percorsi relativi ai documenti","Distinguere emissione e pagamento; collegare movimenti confermati"]},
  {id:"mod-mail",icon:"✉",name:"Posta elettronica",version:"0.11",summary:"Import selettivo dalla sola casella Gmail dedicata a Yuki.",tasks:["Autorizzazione in lettura alla casella Yuki, non alla posta principale","Area di attesa e analisi sicura degli allegati","Proposte di archiviazione con conferma; nessun invio o cancellazione automatica"]}
 ],
 agents:[
  {icon:"✳",name:"Orchestrazione",summary:"Coordinamento delle richieste, scelta degli strumenti e gestione di attività e permessi.",version:"Da definire"},
  {icon:"◎",name:"Agente di ricerca avanzata",summary:"Controllo incrociato e selezione delle fonti oltre allo strumento Internet già operativo.",version:"0.8.0"},
  {icon:"✓",name:"Verifica informazioni",summary:"Controllo delle fonti, confronto delle risposte e segnalazione delle incertezze.",version:"Da definire"},
  {icon:"↝",name:"Itinerari e distanze",summary:"Interrogazione di un servizio cartografico per distanze e tempi, senza stime inventate da Qwen.",version:"Da definire"},
  {icon:"▤",name:"Accesso ai dati",summary:"Query parametrizzate su SQLite e autorizzazioni per le modifiche.",version:"Da definire"},
  {icon:"▧",name:"Analisi documentale",summary:"Estrazione e verifica delle informazioni in PDF e bollette.",version:"0.10"},
  {icon:"✉",name:"Gestione posta",summary:"Analisi della casella dedicata e proposte di archiviazione.",version:"0.11"}
 ],
 roadmap:[
  ["0.4 – 0.5.4.1","Fondazioni vocali","done","TinyASR, Qwen, Sara residente, Alice, streaming e calcolatrice di base."],
  ["0.6.1","Ripristino e manutenzione","done","Inventario, backup e ripristino in cartella separata. Installazione su Mac pulito ancora da verificare."],
  ["0.6.2","Control Center","done","Monitor operativo e controllo voce, privacy e attività."],
  ["0.6.2.1","Accesso LAN","done","HTTPS autenticato e certificati locali, verificato sul PC."],
  ["0.6.2.2","Telemetria avanzata","done","Token reali, latenze, RAM processi, pressione memoria, temperature e potenza macmon."],
  ["0.6.2.3","Architettura interfaccia","done","Workspace Agenti e Memoria, pagine Moduli, roadmap e wiki. Correzione lettura swap da collaudare su Mac."],
  ["0.6.3","SQLite e memoria persistente","done","SQLite e TXT, sessioni, ricordi confermati, decisioni, ricerca, backup. In collaudo sul Mac."],
  ["0.6.3.1","Importazione e portabilità","planned","Import ChatGPT e portabilità dello storico; allegati Chat realizzati nella 0.7.4."],
  ["0.6.3.2","Ora e ricerca Internet","done","Ora esatta locale e ricerca Tavily / SearXNG. Prima integrazione in collaudo."],
  ["0.6.4","Yukikoe Chat","done","Chat separata, profili, reasoning, voce nel browser, sessioni archiviate e temporanee; collaudo Mac."],
  ["0.6.5","Struttura modulare","done","Sorgenti separati da dati privati, nomi stabili e preparazione GitHub."],
  ["Futura","Obsidian","planned","Note locali, documentazione versionata e registro di progetto."],
  ["0.7.0","Collezione videogiochi","done","Ricerca locale da Chat e voce, edizioni, conteggi, generi e lingue importati. Modifiche, foto e verifica metadati successive."],
  ["0.7.1","Sintesi multilingue e interruzione","done","Kokoro italiano, inglese e giapponese con modello condiviso, Stop audio, riepiloghi vocali. Collaudo acustico sul Mac necessario."],
  ["0.7.2","Identità Yukikoe e telemetria privata","done","Nuova identità pubblica, compatibilità Yuki, token e latenze in RAM anche in temporanea, senza cronologia."],
  ["0.7.3","Ricerca e gestione Chat","done","Ricerca archivio e conversazione, eliminazione con conferma."],
  ["0.7.4","Allegati e OCR","done","Immagini, documenti, anteprime e download dall’archivio, OCR Apple Vision."],
  ["0.7.5","Microfono nella Chat","done","Registrazione esplicita, trascrizione locale, rilascio del microfono e tasto OCR con giapponese predefinito."],
  ["Futura","Client mobile","planned","Valutare PWA e prototipo Android indipendente; motori sul Mac, LAN HTTPS, accesso remoto protetto da progettare."],
  ["0.7.6","Catalogo giochi e voce","current","Metadati opzionali, tre comandi di possesso, ricerca titoli e TTS con lingua più uniforme."],
  ["Prossima fase","Motore giapponese","planned","Integrare dizionario e analisi morfologica offline. Meteo rinviato."],
  ["0.8.0","Agenti specializzati","planned","Insegnante giapponese, lettura guidata, progressi Tobira, ripassi, pronuncia e kanji; verifica delle fonti."],
  ["0.9","Finanze e alimentazione","planned","Import dei fogli Excel reali in archivi distinti, controlli ed esportazioni."],
  ["0.10","Documenti","planned","PDF, archivio e collegamento ai movimenti verificati."],
  ["0.11","Gmail dedicata","planned","Import selettivo e in lettura dalla casella Yuki."],
  ["0.12","Accesso extra-LAN","planned","Eventuale accesso remoto protetto, senza pubblicare API o database."],
  ["1.0","Integrazione e collaudo","planned","Validazione complessiva; priorità e date da definire."]
 ],
 backlog:[
  ["Calcolatrice","Già disponibile","Mantenere Python per i calcoli supportati; migliorare più avanti i casi linguistici non riconosciuti, senza fidarsi di risposte numeriche non verificate."],
  ["Mappe e itinerari","Da implementare","Necessità osservata nel test Como → Milano → Roma → Venezia: recuperare distanze e durata da una fonte cartografica."],
  ["Ricerca web / verifica","In collaudo","Tavily / SearXNG; fonti salvate, verifica incrociata futura."],
  ["Memoria personale","In collaudo","Sessioni, ricordi confermati, controllo e rimozione; allegati Chat operativi; import storico ancora futuro."],
  ["Chat dal browser","Già disponibile","Porta 8766, profili, reasoning, streaming, dettatura locale e voce in uscita, allegati e OCR, archivio e modalità temporanea. Verificare affidabilità nell’uso quotidiano."],
  ["Utilizzo quotidiano","Da valutare","Annotare necessità reali, errori, prestazioni e funzioni utilizzate prima di estendere il nucleo."],
  ["Agenti, permessi e audit","Da progettare","Registro di esecuzione per agente, fonti, tempi, tool e autorizzazioni; niente esecuzione arbitraria."],
  ["Studio giapponese / Tobira","Da progettare","Schema dedicato a grammatica, lessico, frasi, pagine e progressi; versione da definire."],
  ["Ripristino completo","Da collaudare","Verificare reinstallazione su Mac pulito, inventario, modelli e backup; segregare credenziali."]
 ],
 wiki:[
  {name:"Avvio e accesso",items:[
   ["Entrare nell'ambiente Yukikoe","Terminale macOS","cd ~/Yuki\nsource .venv/bin/activate","Percorso di esempio: usa la cartella di installazione effettiva. Da eseguire prima dei comandi Python, in una nuova finestra del Terminale."],
   ["Avvio locale","Terminale macOS","python yuki_voice.py","Control Center su http://127.0.0.1:8765; voce e domande da Terminale."],
   ["Avvio LAN HTTPS","Terminale macOS","python yuki_voice.py --lan","Apri dal PC l'indirizzo stampato sul Mac. Utente yuki e password di sessione. Certificato già verificato della 0.6.2.1 riutilizzato se invariato."],
   ["Scegli IP del Mac","Terminale macOS","python yuki_voice.py --lan 192.168.1.50","Sostituisci l'IP di esempio con quello reale del Mac."],
   ["Limita a un PC","Terminale macOS","python yuki_voice.py --lan --client 192.168.1.100","Sostituisci l'IP di esempio con quello reale del PC. Il Mac rimane ammesso."],
   ["Cambia porta Control Center","Terminale macOS","python yuki_voice.py --lan --port 8767","Usa il nuovo URL stampato. Chat resta su 8766."],
   ["Cambia porta Chat","Terminale macOS","python yuki_voice.py --lan --chat-port 8768","Chat usa una porta distinta dal monitor."],
   ["Avvio senza Chat","Terminale macOS","python yuki_voice.py --lan --no-chat","Mantiene il Control Center."],
   ["Yukikoe Chat","Browser","https://192.168.1.50:8766","Usa IP reale del Mac; utente yuki e password fissa configurata. Sul Mac http://127.0.0.1:8766 non richiede password."],
   ["Avvio senza interfaccia","Terminale macOS","python yuki_voice.py --no-dashboard","Disattiva il Control Center; aggiungi --no-chat per solo Terminale. Non combinare con --lan."],
   ["Solo monitor hardware","Terminale macOS","python yuki_control.py","Non avvia voce o inferenza. Ctrl+C per uscire; evitare due monitor sulla stessa porta."],
   ["Compatibilità senza usage","Terminale macOS","python yuki_voice.py --lan --no-usage","Disattiva la richiesta del conteggio token al server; usa stime se il server non restituisce usage."],
   ["Guida opzioni CLI","Terminale macOS","python yuki_voice.py --help","Elenca le opzioni effettivamente supportate."]
  ]},
  {name:"Voce, testo e calcoli",items:[
   ["Parla (microfono)","Prompt Yuki","", "Premi Invio a prompt vuoto, parla e premi ancora Invio per terminare la registrazione."],
   ["Dettatura web","Chat","","Premi Microfono, autorizza il browser, parla, poi Trascrivi. Il testo è aggiunto alla bozza: correggilo e premi Invia. TinyASR locale, lingua italiana; massimo 60 secondi."],
   ["Annulla dettatura","Chat","","Scarta la registrazione o la trascrizione locale. Il server può terminare la trascrizione già in corso; nessun invio automatico. Serve localhost o HTTPS LAN attendibile."],
   ["Domanda scritta","Prompt Yuki","Qual è la capitale del Giappone?","Scrivi direttamente una domanda e premi Invio."],
   ["Sara","Prompt Yuki","/sara","Seleziona Sara, voce Kokoro residente."],
   ["Alice","Prompt Yuki","/alice","Seleziona la voce macOS Alice."],
   ["Mute / solo testo","Prompt Yuki","/mute","Nessun audio per le prossime richieste. /sara o /alice riattivano la voce."],
   ["Interrompi risposta","Terminale macOS","Ctrl+C","Durante la risposta interrompe testo/audio e torna al prompt; a prompt inattivo termina Yuki."],
   ["Test inglese","Chat o prompt Yuki","/tts [en]Hello, this is Steam.[/en]","Forza la pronuncia inglese; serve preparare Kokoro multilingue."],
   ["Test giapponese","Chat o prompt Yuki","/tts [ja]こんにちは。新聞を読みます。[/ja]","Forza la voce giapponese."],
   ["Test della voce (TTS)","Prompt Yuki","/tts Ciao, sono Yuki.","Sintetizza il testo senza chiedere a Qwen. Se sei in mute seleziona prima /sara o /alice."],
   ["Calcolatrice Python","Prompt Yuki","/calc 85 - 25 + 32 * 17","Forza la sintassi di calcolo supportata; risultato 604. La rilevazione automatica copre alcuni formati, non tutte le domande."],
   ["Uscire da Yuki","Prompt Yuki","q","Alternativa: /quit. Chiude anche il Control Center e invalida la password LAN della sessione."]
  ]},
  {name:"Ora e Internet",items:[
   ["Ora locale","Prompt Yuki","Che ore sono?","Usa l'orologio del Mac, senza interrogare Qwen."],
   ["Ora nel mondo","Prompt Yuki","/time Brindisi","Ora e data in italiano, con fuso orario IANA."],
   ["Ricerca esplicita","Prompt Yuki","/web Ultime 5 notizie in Italia","Invia solo la domanda al provider esterno. Le fonti sono mostrate nel Terminale e salvate in archivio."],
   ["Ricerca automatica","Terminale macOS","python yuki_voice.py --lan --web-auto --time-online","Attiva trigger pubblici mirati e geocoding delle città non presenti. Automatico web escluso in modalità temporanea."],
   ["SearXNG privato","Terminale macOS","python yuki_voice.py --lan --web-provider searxng","Richiede YUKI_SEARXNG_URL già configurato; formato JSON abilitato sul proprio server."]
  ]},
  {name:"Catalogo videogiochi",items:[
   ["Guida","Chat o prompt Yuki","/giochi aiuto","Comandi locali: nessuna inferenza né ricerca web."],
   ["Statistiche","Chat o prompt Yuki","/giochi statistiche","Dettaglio a video, riepilogo vocale. Quanti giochi ho? restituisce solo il totale."],
   ["Piattaforme possedute","Chat o prompt Yuki","Su quali piattaforme ho giochi?","Elenco delle etichette reali da SQLite; comando /giochi piattaforme."],
   ["Titolo","Chat o prompt Yuki","Ho il gioco Final Fantasy X?","Anche Possiedo il gioco TITOLO e Tra i miei giochi c’è TITOLO; /giochi cerca per ricerca esplicita."],
   ["Piattaforma","Chat o prompt Yuki","Quanti giochi ho per PS2?","PS2 include PS2-J; il filtro PS2-J è specifico."],
   ["Codice","Chat o prompt Yuki","/giochi codice 000123","Il codice è testo: conserva gli zeri iniziali."],
   ["Genere","Chat o prompt Yuki","/giochi genere RPG | PS2","Metadati importati non verificati."],
   ["Lingua","Chat o prompt Yuki","/giochi lingua giapponese | pagina 2","Otto risultati per pagina."],
   ["Metadati assenti","Chat o prompt Yuki","/giochi mancanti genere","Non completa i dati automaticamente."]
  ]},
  {name:"Allegati e OCR",items:[
   ["Allega","Chat","", "Scegli, trascina o incolla una sola immagine o documento. Immagini 4 MiB; documenti 10 MiB."],
   ["OCR rapido","Chat","","Allega un file, scegli JA (default), Auto, IT o EN, premi OCR per preparare il comando e poi Invia. La bozza non OCR è conservata."],
   ["OCR automatico","Chat","/ocr","Allega il file e invia: estrazione diretta senza Qwen; OCR Apple Vision se disponibile. Lingue giapponese, italiano e inglese."],
   ["OCR giapponese","Chat","/ocr ja","Allega una foto, screenshot o PDF. Il testo riconosciuto può contenere errori."],
   ["OCR italiano","Chat","/ocr it","Forza italiano per le pagine o immagini elaborate da Apple Vision."],
   ["OCR inglese","Chat","/ocr en","Forza inglese per le pagine o immagini elaborate da Apple Vision."],
   ["Compila OCR nativo","Terminale macOS","swiftc -O scripts/apple_vision_ocr.swift -o scripts/apple_vision_ocr -framework Vision -framework CoreGraphics -framework ImageIO","Richiede strumenti Swift; eseguire dalla radice del progetto. Il binario resta locale."],
   ["Recupera allegati","Chat","", "Mostra immagine o Scarica nelle conversazioni archiviate; file temporanei non recuperabili."],
   ["PDF e limiti","Chat","", "PDF cifrati rifiutati; al massimo quattro pagine candidate OCR per richiesta. Suddividere i file lunghi."]
  ]},
  {name:"Memoria e sessioni",items:[
   ["Sessione archiviata","Prompt Yuki","/nuova Titolo | Progetto","Apre una sessione con titolo, progetto facoltativo e salvataggio SQLite + TXT."],
   ["Modalità archivio","Prompt Yuki","/archivio","Nuovo contesto archiviato. La sessione nasce alla prima domanda."],
   ["Sessione temporanea","Prompt Yuki","/temporanea","Chiude la sessione precedente; niente scritture di conversazioni/ricordi o cronologia monitor; metriche numeriche in RAM."],
   ["Modalità iniziale","Prompt Yuki","/default archive","Conferma con SI. Vale dalla prossima sessione; temporary torna al default privato."],
   ["Chiudi sessione","Prompt Yuki","/chiudi","Chiude il contesto e torna alla modalità predefinita."],
   ["Elenco e ripresa","Prompt Yuki","/sessioni","In archivio mostra gli ID. /riprendi ID riapre una sessione."],
   ["Proteggi copia","Prompt Yuki","/importante","Protegge la sessione dalla rimozione ordinaria del TXT. /importante no revoca."],
   ["Ricerca archivio","Prompt Yuki","/cerca Sara","Cerca nei testi originali. Sintassi /cerca testo | AAAA-MM-GG | progetto | offset. /leggi ID mostra i messaggi."],
   ["Ricordo confermato","Prompt Yuki","/ricorda preference | Yuki | voce | Sara","Tipi fact, preference, note. Conferma manuale e fonte facoltativa."],
   ["Decisione confermata","Prompt Yuki","/decisione Yuki | voce | Sara | Più naturale | Alice","Registra scelta, motivo e alternativa. Conferma manuale."],
   ["Ricordi e storico","Prompt Yuki","/ricordi voce","Cerca ricordi. /storico ID mostra tutte le revisioni."],
   ["Correzione","Prompt Yuki","/correggi ID | Alice | Nuova preferenza","Mostra prima e dopo, poi richiede conferma."],
   ["Dimentica ricordo","Prompt Yuki","/dimentica ID","Rimuove revisioni. Conversazioni originali e backup restano."],
   ["Esportazione","Prompt Yuki","/esporta ID","TXT in data/export. Non sovrascrive file esistenti."],
   ["Elimina sessione","Prompt Yuki","/elimina ID","Solo sessione chiusa; conferma esplicita. Blocca in presenza di ricordi collegati."],
   ["Diagnostica archivio","Prompt Yuki","/stato","Modalità e conteggi. /ripara verifica le copie. /aiuto mostra i comandi."],
   ["Rimuovi solo TXT","Prompt Yuki","/rimuovi-txt ID | PERCORSO_SNAPSHOT","Richiede snapshot coerente del nucleo; /rigenera ID ricrea il TXT. Vedi Leggimi."],
   ["Snapshot memoria","Terminale macOS","python yuki_tools.py snapshot ~/Yuki_snapshot","Chiudi Yuki. Crea snapshot verificato della memoria in una cartella nuova."],
   ["Avvio archiviato","Terminale macOS","python yuki_voice.py --lan --memory-mode archive","Override per questa esecuzione. Il default resta invariato."]
  ]},
  {name:"Diagnostica e sensori",items:[
   ["Installa sensori macmon","Terminale macOS","brew install macmon","Opzionale, esegui con Yuki chiuso e riavvia. Nessuna installazione automatica dall'interfaccia."],
   ["Verifica swap","Terminale macOS","sysctl -n vm.swapusage","Mostra capacità e uso della swap se il contatore è accessibile."],
   ["Test macmon","Terminale macOS","macmon pipe -s 1 -i 1000","Richiede macmon già installato; produce un campione JSON, compresi i sensori disponibili."],
   ["Diagnostica JSON","Control Center","", "Impostazioni → Esporta JSON. Scarica metriche di sistema e richieste archiviate, senza telemetria temporanea, testi o token di controllo."]
  ]},
  {name:"Backup e ripristino",items:[
   ["Crea inventario","Terminale macOS","python yuki_tools.py inventory","Rileva versioni e dipendenze in data/inventory. Non effettua inferenza."],
   ["Backup solo codice","Terminale macOS","python yuki_tools.py backup","Chiudi Yuki prima del backup; lo ZIP viene scritto nella cartella superiore."],
   ["Backup solo dati","Terminale macOS","python yuki_tools.py backup --data-only","Memoria, catalogo, originali e inventario privati. Non pubblicare questo ZIP."],
   ["Backup con dati","Terminale macOS","python yuki_tools.py backup --include-data","Include cartelle dati previste. Archivio non cifrato: proteggilo, non pubblicarlo."],
   ["Verifica integrità ZIP","Terminale macOS","python yuki_tools.py verify PERCORSO_ZIP","Sostituisci PERCORSO_ZIP con il percorso reale, tra virgolette se contiene spazi."],
   ["Ripristino di prova","Terminale macOS","python yuki_tools.py restore PERCORSO_ZIP ~/Yuki_ripristino_test","Sostituisci il percorso; usa una cartella nuova. Non installa né esegue il codice."],
   ["Verifica prerequisiti nuovo Mac","Terminale macOS","bash scripts/install_macos.sh --check","Legge l'inventario; vedi Leggimi prima di usare --install. Non serve sull'installazione funzionante."]
  ]}
 ]
};
const GUIDE_TABS={agents:"Agenti",memory:"Memoria",modules:"Moduli",roadmap:"Roadmap",wiki:"Wiki comandi",...Object.fromEntries(YUKI_GUIDE.modules.map(m=>[m.id,m.name]))};
function guideStatus(text,tone=""){return node("span","guide-status "+tone,text);}
function guideCard(title,description,icon,version){
 const e=node("article","guide-item");
 if(icon)e.append(node("span","module-icon",icon));
 e.append(node("h3","",title),node("p","",description));
 if(version)e.append(guideStatus(version,"planned"));
 return e;
}
function guideButton(label,action){
 const b=node("button","btn",label);b.type="button";b.addEventListener("click",action);return b;
}
function renderAgentCatalog(){
 const el=$("agent-catalog");
 el.replaceChildren(...YUKI_GUIDE.agents.map(a=>guideCard(a.name,a.summary,a.icon,"Pianificato · "+a.version)));
}
function renderGuideActivity(d){
 const item=d.telemetry?.active;
 set("agent-current",!d.integrated?"Monitor indipendente: sessione vocale non collegata.":item?routeName(item.route)+" · "+(phases[d.phase]?.[0]||"Elaborazione"):"In attesa di richieste.");
 set("agent-qwen-count",integer(d.counts.qwen));set("agent-calc-count",integer(d.counts.calculator));set("agent-tts-count",integer(d.counts.tts));set("agent-errors",integer(d.counts.errors));set("agent-web-count",integer(d.counts.web??0));set("agent-time-count",integer(d.counts.time??0));set("agent-games-count",integer(d.counts.games??0));
 $("agent-tools").replaceChildren(
 service("✳","Qwen / Bionic","Modello locale",d.api.ok?"API raggiungibile":d.api.ok===false?"API offline":"Verifica",d.api.ok?"good":"warn"),
 service("▦","Videogiochi","SQLite · sola lettura",!d.integrated?"Non collegato":item?.route==="games"?"In uso":d.games?.present?"DB presente":"DB assente",d.integrated&&d.games?.present?"good":"warn"),
 service("∑","Calcolatrice","Python · locale",!d.integrated?"Non collegata":item?.route==="calculator"?"Richiesta in corso":"Disponibile",d.integrated?"good":""),
 service("◷","Ora e fusi","Python · "+(d.web?.time_online?"geocoding opzionale":"offline"),item?.route==="time"?"In uso":d.integrated?"Disponibile":"Non collegata",d.integrated?"good":""),
 service("◎","Ricerca Internet",(d.web?.provider||"—")+" · "+integer(d.counts.web??0)+" richieste",item?.route==="web"?"In uso":d.web?.provider?(d.web.auto?"Automatica + manuale":"Manuale"):"Non collegata",d.web?.provider?"good":""),
 service("≋","TinyASR","Trascrizione",d.tinyasr?"CLI trovata":"CLI non trovata",d.tinyasr?"good":"warn"),
 service("◈","Kokoro / Sara","Sintesi",d.sara?"Residente":"Non residente",d.sara?"good":"")
 );
 set("mem-count",integer(d.recent.length+(d.current?1:0)));
 const m=d.memory||{}, mode=m.mode==="archive"?"Archivio":m.mode==="temporary"?"Temporanea":"Non collegata";
 set("mem-mode",mode);set("hero-memory",mode);
 set("mem-mode-detail",m.mode==="archive"?"SQLite e TXT per le nuove domande.":m.mode==="temporary"?"Contesto in RAM; solo metriche numeriche, senza cronologia.":"Avvia Yukikoe Voice.");
 set("mem-capture",m.mode==="temporary"?"Disattivata in temporanea":d.history_enabled?"Attiva per nuove richieste":"Disattivata");
 set("mem-db",m.status && m.status!=="unavailable"?"SQLite locale":"Non collegato");
 const state=m.status==="error"?"Errore archivio":m.conflicts?"Conflitto TXT":m.pending?"TXT in attesa":m.status==="ready"||m.status==="ok"?"Operativo":m.status==="removed"?"TXT rimosso":"Non collegato";
 set("mem-state",state);$("mem-state").className="status-pill "+(m.status==="error"||m.conflicts?"bad":m.pending?"warn":m.status==="ready"||m.status==="ok"?"good":"warn");
 for(const [id,key] of [["mem-sessions","sessions"],["mem-turns","turns"],["mem-records","records"],["mem-decisions","decisions"],["mem-pending","pending"],["mem-conflicts","conflicts"],["mem-removed","removed"]])set(id,integer(m[key]));
 set("mem-backup",m.last_backup?new Date(m.last_backup).toLocaleString("it-IT"):"Nessun backup registrato");
}
function renderModule(tab){
 const item=YUKI_GUIDE.modules.find(m=>m.id===tab),el=$("module-content");
 $("module-back").classList.toggle("hidden",!item);
 set("module-title",item?item.name:"Moduli");set("module-subtitle",item?item.summary:"Aree funzionali del progetto. Seleziona un modulo per vedere le funzioni previste.");
 if(!item){
  el.className="module-grid";el.replaceChildren(...YUKI_GUIDE.modules.map(m=>{
   const e=node("article","card module");e.append(node("span","module-icon",m.icon),node("h3","",m.name),node("p","",m.summary),guideStatus((m.active?"Operativo · ":"Pianificato · ")+m.version,m.active?"done":"planned"),guideButton("Dettagli",()=>chooseTab(m.id)));return e;
  }));return;
 }
 el.className="module-detail";
 const e=node("article","card");const header=node("div","module-detail-header");
 header.append(node("span","module-icon",item.icon),node("h3","",item.name),guideStatus((item.active?"Operativo · ":"Pianificato · ")+item.version,item.active?"done":"planned"));
 e.append(header,node("p","",item.active?"Ricerca dal Terminale e dalla Chat in sola lettura. Generi e lingue importati non verificati; modifica e foto future.":"Questo modulo non è ancora implementato. Non legge né modifica alcun dato."));
 const ul=node("ul","feature-list");for(const t of item.tasks)ul.append(node("li","",t));
 e.append(ul,guideButton("Vedi roadmap",()=>chooseTab("roadmap")));el.replaceChildren(e);
}
function renderRoadmap(){
 const f=$("roadmap-filter").value||"all",rows=YUKI_GUIDE.roadmap.filter(x=>f==="all"||x[2]===f);
 set("roadmap-count",rows.length+" tappe");
 $("roadmap-list").replaceChildren(...rows.map(([version,title,state,description])=>{
  const e=node("article","card roadmap-row"),mark=node("span","roadmap-marker "+state,state==="done"?"✓":state==="current"?"●":"○");
  const info=node("div","roadmap-info"),head=node("div","roadmap-title");
  head.append(node("span","roadmap-version",version),node("h3","",title));
  info.append(head,node("p","",description));
  e.append(mark,info,guideStatus(({done:"Realizzato",current:"Versione corrente",planned:"Pianificato"})[state],state));return e;
 }));
}
function renderBacklog(){
 $("backlog-list").replaceChildren(...YUKI_GUIDE.backlog.map(([title,status,description])=>{
  const e=guideCard(title,description);e.append(guideStatus(status,status==="Già disponibile"?"done":"planned"));return e;
 }));
}
async function copyGuide(command,code){
 try{
  if(!navigator.clipboard?.writeText)throw Error("Clipboard non disponibile");
  await navigator.clipboard.writeText(command);toast("Comando copiato");
 }catch{
  try{const selection=window.getSelection(),r=document.createRange();r.selectNodeContents(code);selection.removeAllRanges();selection.addRange(r);toast("Comando selezionato. Copialo manualmente.");}
  catch{toast("Copia manualmente il comando visualizzato.");}
 }
}
function commandBlock(command){
 const e=node("div","command-block"),code=node("pre","command-code",command);
 const button=guideButton("Copia",()=>copyGuide(command,code));
 button.setAttribute("aria-label","Copia comando");e.append(code,button);return e;
}
function wikiMatches(item,q){
 const hay=item.join(" ").toLocaleLowerCase("it");
 return q.split(/\s+/).every(w=>hay.includes(w));
}
function renderWiki(){
 const q=($("wiki-search").value||"").trim().toLocaleLowerCase("it");
 const groups=YUKI_GUIDE.wiki.map(g=>({name:g.name,items:g.items.filter(i=>wikiMatches([...i,g.name],q))})).filter(g=>g.items.length);
 set("wiki-count",groups.reduce((n,g)=>n+g.items.length,0)+" voci");
 const el=$("wiki-list");el.replaceChildren();
 if(!groups.length){el.append(node("p","conversation-empty","Nessun comando corrisponde alla ricerca."));return;}
 for(const g of groups){
  const card=node("article","card wiki-group");card.append(node("h3","",g.name));
  for(const [title,where,command,description] of g.items){
   const item=node("div","wiki-item"),head=node("div","wiki-item-head");
   head.append(node("strong","",title),node("span","guide-status",where));
   item.append(head,node("p","",description));if(command)item.append(commandBlock(command));
   card.append(item);
  }
  el.append(card);
 }
}
function initGuide(){
 renderAgentCatalog();renderModule("modules");renderRoadmap();renderBacklog();renderWiki();
 $("roadmap-filter").addEventListener("change",renderRoadmap);
 $("wiki-search").addEventListener("input",renderWiki);
 $("wiki-quick").replaceChildren(commandBlock("cd ~/Yuki\nsource .venv/bin/activate\npython yuki_voice.py --lan"));
}
