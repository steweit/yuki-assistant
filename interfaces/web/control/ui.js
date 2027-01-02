"use strict";
const FRONTEND_VERSION="0.7.6";
const $=id=>document.getElementById(id);
const set=(id,v)=>{ $(id).textContent=v; };
const finite=v=>typeof v==="number"&&Number.isFinite(v);
const fmt=(v,n=1)=>finite(v)?v.toLocaleString("it-IT",{minimumFractionDigits:n,maximumFractionDigits:n}):"—";
const secs=v=>finite(v)?fmt(v,2)+" s":"—";
const gb=v=>finite(v)?fmt(v/1024**3,2)+" GiB":"—";
const integer=v=>finite(v)?fmt(v,0):"—";
const tok=(real,est)=>finite(real)?integer(real):finite(est)?"≈ "+integer(est):"—";
const degrees=v=>finite(v)?fmt(v)+" °C":"—";
const watts=v=>finite(v)?fmt(v,2)+" W":"—";
const sumKnown=(a,b)=>finite(a)||finite(b)?(finite(a)?a:0)+(finite(b)?b:0):null;
const clock=v=>finite(v)?new Date(v*1000).toLocaleTimeString("it-IT"):"—";
const voiceName=v=>({sara:"Sara",alice:"Alice",silenziosa:"Silenziosa"})[v]||"—";
const routeName=v=>({qwen:"Qwen",calculator:"Calcolatrice",tts:"Test vocale",time:"Ora e fuso",web:"Ricerca Internet",games:"Videogiochi",ocr:"OCR locale"})[v]||"Elaborazione";
const phases={idle:["Pronta","In attesa di una richiesta dal Terminale."],starting:["Avvio in corso","Preparazione del processo vocale."],listening:["In ascolto","Microfono in registrazione."],transcribing:["Trascrizione","TinyASR sta convertendo il parlato in testo."],routing:["Elaborazione","Selezione dello strumento o preparazione della risposta."],generating:["Qwen in generazione","Streaming del testo dal modello locale."],speaking:["Riproduzione","Elaborazione e riproduzione vocale in corso."],done:["Risposta pronta","Elaborazione terminata."],stopped:["Solo monitor","Avvia Yukikoe Voice per collegare richieste e voce."],error:["Errore","Controlla il Terminale."]};
let data=null,paused=false,loading=false,range=60,activeTab="overview",pending=false,toastTimer,disconnected=true,connectionFailures=0;
const enabled={cpu:true,memory:true,gpu:true};
const seriesColors={cpu:"#a18bfa",memory:"#44d9cd",gpu:"#52a8ff"};
function node(tag,cls,content){let x=document.createElement(tag);if(cls)x.className=cls;if(content!==undefined)x.textContent=content;return x;}
function unit(id,value,suffix,prefix=""){let target=$(id);target.replaceChildren();if(!finite(value)){target.textContent="—";return;}target.append(document.createTextNode(prefix+fmt(value,1)),node("span","unit",suffix));}
function bar(id,v){$(id).style.width=(finite(v)?Math.max(0,Math.min(100,v)):0)+"%";}
function toast(message){set("toast",message);$("toast").classList.remove("hidden");clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("toast").classList.add("hidden"),3200);}
const TAB_LABELS={overview:"Panoramica",activity:"Attività",system:"Sistema",settings:"Impostazioni",...GUIDE_TABS};
function chooseTab(tab){
 if(!Object.hasOwn(TAB_LABELS,tab))return;
 activeTab=tab;
 const moduleTab=tab==="modules"||YUKI_GUIDE.modules.some(m=>m.id===tab),screenId=moduleTab?"modules":tab;
 if(moduleTab)renderModule(tab);
 for(const screen of document.querySelectorAll(".screen"))screen.classList.toggle("hidden",screen.id!==screenId);
 for(const b of document.querySelectorAll(".nav")){const on=b.dataset.tab===tab;b.classList.toggle("active",on);if(on)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");}
 set("crumb",TAB_LABELS[tab]);
 if(tab==="overview")requestAnimationFrame(drawChart);
 window.scrollTo?.(0,0);
}
function updateConnection(ok,retrying=false){disconnected=!ok;const el=$("connection");el.className="status-pill "+(paused||retrying?"warn":ok?"good":"bad");el.replaceChildren(node("i"),document.createTextNode(paused?" In pausa":ok?(data?.access?.mode==="lan"?" Live · LAN HTTPS":" Live · locale"):retrying?" Riconnessione…":" Disconnesso"));$("banner").classList.toggle("hidden",ok&&!paused);if(!ok)set("banner",retrying?"Campione non ricevuto. Nuovo tentativo automatico; i dati visibili non sono aggiornati.":"Connessione interrotta. Nuovi tentativi automatici; i dati visibili sono l'ultimo campione ricevuto.");else if(paused)set("banner","Aggiornamento in pausa. I dati visibili non sono aggiornati.");updateControls();}
let speechDirty=false,speechTesting=false,speechAudio=null,speechUrl=null;
function updateControls(){for(const b of document.querySelectorAll("[data-voice]"))b.disabled=pending||paused||disconnected||!data?.integrated;for(const id of ["history-toggle","clear-history","export"])$(id).disabled=pending||paused||disconnected||!data;for(const lang of ["it","en","ja"])for(const field of ["voice","speed"])$("speech-"+lang+"-"+field).disabled=pending||paused||disconnected||!data?.integrated||speechTesting;$("speech-save").disabled=pending||paused||disconnected||!data?.integrated||speechTesting;for(const b of document.querySelectorAll(".speech-test"))b.disabled=pending||paused||disconnected||!data?.speech_test_available||speechTesting||speechDirty;}
function service(icon,name,detail,status,tone){const row=node("div","service");row.append(node("span","service-icon",icon));const info=node("div","service-name");info.append(node("strong","",name),node("small","",detail));row.append(info);const st=node("span","service-state "+tone);st.append(node("i","dot "+(({good:"dot-green",warn:"dot-amber",bad:"dot-red"})[tone]||"")),document.createTextNode(status));row.append(st);return row;}
function renderServices(d){const a=d.api;const qactive=d.integrated&&d.phase==="generating";const qstatus=qactive?"Genera":a.ok?(a.models.includes(d.expected_model)?"API pronta":"Non in lista"):(a.ok===false?"Non raggiung.":"Verifica");const qTone=qactive?"good":a.ok?(a.models.includes(d.expected_model)?"good":"warn"):(a.ok===false?"bad":"");const sora=d.sara?"Residente":d.kokoro_python?"Ambiente trovato":"Non rilevato";const asr=d.phase==="transcribing"?"Trascrive":d.phase==="listening"?"In ascolto":d.tinyasr?"CLI trovata":"CLI assente";$("services").replaceChildren(
 service("✳","Qwen / Bionic",d.expected_model,qstatus,qTone),
 service("≋","TinyASR","Riconoscimento offline",asr,d.tinyasr||d.phase==="transcribing"?"good":"warn"),
 service("◈","Kokoro / Sara","Sintesi vocale",sora,d.sara?"good":d.kokoro_python?"":"warn"),
 service("▦","Videogiochi","SQLite · sola lettura",!d.integrated?"Non collegato":d.telemetry?.active?.route==="games"?"In uso":d.games?.present?"DB presente":"DB assente",d.integrated&&d.games?.present?"good":"warn"),
 service("∑","Calcolatrice","Python · locale",d.integrated?(d.telemetry?.active?.route==="calculator"?"In uso":"Disponibile"):"Non collegata",d.integrated?"good":""),
 service("◷","Ora e fusi","Python · "+(d.web?.time_online?"geocoding opzionale":"offline"),d.integrated?"Disponibile":"Non collegata",d.integrated?"good":""),
 service("◎","Ricerca Internet",d.web?.provider||"Non configurata",d.telemetry?.active?.route==="web"?"In uso":d.web?.provider?(d.web.auto?"Automatica + manuale":"Manuale"):"Non collegata",d.web?.provider?"good":""),
 service("▣","Control Center",d.access?.mode==="lan"?"HTTPS · LAN autenticata":"HTTP · loopback","Attivo","good")
 );}
function setConversation(d){
 const item=d.telemetry?.active||d.telemetry?.last;
 const box=$("last-conversation");box.replaceChildren();
 if(!item){box.textContent="Le richieste dal Terminale e dalla Chat appariranno qui.";set("last-meta","Nessuna richiesta nella sessione");}
 else if(item.temporary){
  set("last-meta",routeName(item.route)+" · Temporanea · "+(item.result==="running"?"in corso":item.result==="ok"?"completata":item.result));
  box.textContent="Sessione temporanea: solo metriche numeriche in RAM. Nessun testo nella cronologia del monitor.";
 }else{
  const entry=d.current||d.recent[0];
  set("last-meta",routeName(item.route)+(entry?" · "+clock(entry.at):"")+" · "+(item.result==="running"?"in corso":item.result==="ok"?"completata":item.result));
  if(entry?.prompt)box.append(node("div","request-text",entry.prompt));
  if(entry?.answer)box.append(node("div","response-text",entry.answer));
  if(!entry?.prompt&&!entry?.answer)box.textContent="Testi non acquisiti dal monitor. Attivali in Impostazioni per le nuove richieste.";
 }
 set("time-asr",secs(item?.transcription_s));set("time-first",secs(item?.first_text_s));set("time-audio",secs(item?.first_audio_s));set("time-total",secs(item?.total_s));
 set("time-llm",secs(item?.llm_s));set("time-tts",secs(item?.tts_s));set("time-duration",secs(item?.audio_s));
 set("time-parts",finite(item?.parts_queued)?(item.parts??0)+" / "+item.parts_queued:"—");
 set("time-gap",finite(item?.first_audio_s)&&finite(item?.first_text_s)?secs(Math.max(0,item.first_audio_s-(item.transcription_s||0)-item.first_text_s)):"—");
 set("time-input",tok(item?.prompt_tokens,item?.prompt_estimate));set("time-output",tok(item?.tokens,item?.tokens_estimate));set("time-chunks",(item?.route==="qwen"||item?.web_inference)?integer(item.chunks):"—");
 const inp=item?.prompt_tokens??item?.prompt_estimate,out=item?.tokens??item?.tokens_estimate;
 const total=finite(item?.total_tokens)?item.total_tokens:finite(inp)&&finite(out)?inp+out:null;
 set("time-token-total",finite(total)?((finite(item?.total_tokens)||finite(item?.prompt_tokens)&&finite(item?.tokens)?"":"≈ ")+integer(total)):"—");
 set("time-chunk-gap",finite(item?.first_audio_s)&&finite(item?.first_chunk_s)?secs(Math.max(0,item.first_audio_s-item.first_chunk_s)):"—");
 set("time-parts-started",integer(item?.parts_generated));}
function renderHistory(d){const h=$("history-list");h.replaceChildren();if(!d.recent.length&&!d.current)h.append(node("p","conversation-empty","Nessuna richiesta registrata."));for(const item of [...(d.current?[d.current]:[]),...d.recent]){const e=node("div","history-item"),head=node("div","history-head");head.append(node("strong","",routeName(item.route)+" • "+voiceName(item.voice)),node("span","model-chip",item.result==="running"?"In corso":item.result==="ok"?"Completata":item.result),node("time","",clock(item.at)));e.append(head,node("div","history-task",item.prompt||"Testo non acquisito"));if(item.answer)e.append(node("div","history-answer",item.answer));const details=["ASR "+secs(item.transcription_s),"Qwen "+secs(item.llm_s),"Primo audio "+secs(item.first_audio_s),"Totale "+secs(item.total_s)];if(item.route==="qwen"){details.push("Input "+tok(item.prompt_tokens,item.prompt_estimate), "Output "+tok(item.tokens,item.tokens_estimate),"Chunk "+integer(item.chunks));}
 if(finite(item.tts_s))details.push("Sintesi "+secs(item.tts_s));if(finite(item.audio_s))details.push("Audio "+secs(item.audio_s));if(finite(item.parts_queued))details.push("Parti "+(item.parts??0)+"/"+item.parts_queued);if(finite(item.calc_s))details.push("Calcolo "+secs(item.calc_s));if(finite(item.games_s))details.push("SQLite "+secs(item.games_s));if(finite(item.web_s))details.push("Web "+secs(item.web_s)+" · "+(item.web_sources_count??0)+" fonti");e.append(node("div","history-times",details.join("  ·  ")));h.append(e);}
 const log=$("events");log.replaceChildren();if(!d.events.length)log.append(node("p","","Nessun evento."));for(const e of d.events){const r=node("div","event "+e.level);r.append(node("time","",clock(e.at)),node("strong","",e.component),node("span","",e.message));log.append(r);}
}
function render(d){data=d;const hw=d.hardware,a=d.api,mem=hw.memory;
 const lan=d.access?.mode==="lan";set("access-label",lan?"Rete locale protetta":"Ambiente locale");set("access-detail",lan?"HTTPS · "+d.access.network:"Solo questo dispositivo");
 set("access-explain",lan?"Accesso HTTPS con password di sessione. Rete ammessa: "+d.access.network+(d.access.client?" · PC: "+d.access.client:"")+". Le preferenze valgono per tutti i client autenticati.":"Il server ascolta esclusivamente sull'indirizzo di loopback.");
 const accessPill=$("access-pill");accessPill.replaceChildren(node("i"),document.createTextNode(lan?" LAN HTTPS":" Locale"));
 set("subtitle",d.machine.os+" "+d.machine.release+" · "+d.machine.arch+" · "+(d.integrated?"Sessione vocale collegata":"Monitor indipendente"));
 set("clock",clock(d.now));let up=Math.max(0,Math.floor(d.now-d.started));set("uptime","SESSIONE "+Math.floor(up/3600)+"h "+Math.floor(up%3600/60)+"m");
 const ph=phases[d.phase]||["Stato sconosciuto",""];set("phase",ph[0]);set("phase-detail",ph[1]+(d.telemetry?.active?.speech&&d.phase==="generating"?" · Audio già in invio.":""));
 set("hero-model",d.expected_model);set("hero-voice",d.integrated?voiceName(d.active_voice||d.voice):"Non collegata");
 set("hero-api",a.ok?"Disponibile":a.ok===false?"Offline":"Verifica…");
 unit("cpu",hw.cpu,"%");bar("cpu-bar",hw.cpu);set("cpu-detail",d.machine.cores?d.machine.cores+" CPU logiche · totale sistema":"Campionamento locale");
 unit("ram",mem?mem.used/1024**3:null,"GiB");bar("ram-bar",mem?.percent);set("ram-detail",mem?fmt(mem.percent)+"% di "+gb(mem.total)+" · "+(d.machine.os==="Darwin"?"incl. cache":"in uso"):"Misura non disponibile");
 unit("gpu",hw.gpu,"%");bar("gpu-bar",hw.gpu);set("gpu-detail",hw.gpu_source?hw.gpu_source+(finite(hw.gpu_at)?" · "+clock(hw.gpu_at):""):"Contatore non esposto / non rilevato");
 const live=d.telemetry?.active;
 const modelActive=live&&(live.route==="qwen"||live.web_inference);
 const modelRun=modelActive?live:d.telemetry?.model;
 const exactRate=finite(modelRun?.tokens_per_s);
 unit("speed",exactRate?modelRun.tokens_per_s:modelRun?.tokens_estimate_per_s,"tok/s",exactRate?"":"≈ ");
 const scope=modelRun?(modelRun.temporary?" · Temporanea":" · Archivio")+(modelActive?"":" · Ultima inferenza"):"";
 set("speed-detail",modelRun?(exactRate?"Dichiarati dall’API · media":finite(modelRun.tokens_estimate_per_s)?"Stima · 4 caratteri/token":"In attesa della generazione")+scope:"Nessuna risposta Qwen misurata");
 set("char-speed","Caratteri/s "+fmt(modelRun?.chars_per_s)+" · Output "+tok(modelRun?.tokens,modelRun?.tokens_estimate));
 const proc=hw.processes||{},sens=hw.sensors||{},tot=d.telemetry?.token_totals||{};
 const pressure=({normal:"Normale",warning:"Attenzione",critical:"Critica"})[hw.pressure]||"—";
 set("pressure-main",pressure+(finite(hw.pressure_percent)?" · "+integer(hw.pressure_percent)+"%":""));
 $("pressure-main").className="metric-value health "+(hw.pressure||"");
 set("swap-main",gb(hw.swap));set("swap-cap",finite(hw.swap_total)?"/ "+gb(hw.swap_total):"");set("swap-source",hw.swap_source?"· "+hw.swap_source:"");
 set("ram-breakdown","Wired "+gb(mem?.wired)+" · Compressa "+gb(mem?.compressed));
 const models=sumKnown(proc.llama,proc.bionic),yr=sumKnown(proc.yuki,proc.children);
 unit("model-ram",finite(models)?models/1024**3:null,"GiB");set("model-ram-detail","llama-server "+gb(proc.llama)+" · Bionic "+gb(proc.bionic));
 unit("yuki-ram",finite(yr)?yr/1024**3:null,"GiB");set("yuki-ram-detail","Python "+gb(proc.yuki)+" · Figli "+gb(proc.children));
 set("temp-main",degrees(sens.cpu_temp)+" / "+degrees(sens.gpu_temp));set("chip-main","Potenza chip "+watts(sens.chip_power));set("sensor-main","macmon: "+(hw.sensor_status||"non disponibile"));
 set("sensor-status","macmon: "+(hw.sensor_status||"non disponibile")+(finite(hw.sensors_at)?" · campione "+clock(hw.sensors_at):""));set("sensor-cpu-temp",degrees(sens.cpu_temp));set("sensor-gpu-temp",degrees(sens.gpu_temp));set("sensor-chip",watts(sens.chip_power));set("sensor-system",watts(sens.system_power));set("sensor-cpu-power",watts(sens.cpu_power));set("sensor-gpu-power",watts(sens.gpu_power));set("sensor-ane-power",watts(sens.ane_power));
 set("session-in",integer(tot.reported_input));set("session-out",integer(tot.reported_output));set("session-in-est",finite(tot.estimated_input)?"≈ "+integer(tot.estimated_input):"—");set("session-out-est",finite(tot.estimated_output)?"≈ "+integer(tot.estimated_output):"—");
 set("sys-wired",gb(mem?.wired));set("sys-compressed",gb(mem?.compressed));set("sys-file",gb(mem?.file_backed));set("sys-macmon-ram",gb(sens.ram_usage));
 renderServices(d);setConversation(d);renderHistory(d);renderGuideActivity(d);
 set("nav-count",d.recent.length);set("count-requests",d.counts.requests);set("count-qwen",d.counts.qwen);set("count-calc",d.counts.calculator);set("count-games",d.counts.games??0);set("count-errors",d.counts.errors);
 for(const b of document.querySelectorAll("[data-voice]")){const selected=b.dataset.voice===d.voice;b.classList.toggle("selected",selected);b.setAttribute("aria-pressed",selected);}
 set("voice-note",d.integrated?"Il cambio non interrompe la riproduzione corrente.":"Controlli disponibili avviando Yukikoe Voice.");
 if(!speechDirty&&d.speech_config)for(const lang of ["it","en","ja"]){$("speech-"+lang+"-voice").value=d.speech_config[lang].voice;$("speech-"+lang+"-speed").value=d.speech_config[lang].speed;}
 $("history-toggle").setAttribute("aria-checked",d.history_enabled);
 set("sys-os",d.machine.os+" "+d.machine.release);set("sys-arch",d.machine.arch);set("sys-cores",d.machine.cores??"—");set("sys-ram",gb(mem?.total));set("sys-pressure",({normal:"Normale",warning:"Attenzione",critical:"Critica"})[hw.pressure]||"Non esposta");set("sys-swap",gb(hw.swap));set("sys-swap-total",gb(hw.swap_total));set("sys-swap-source",hw.swap_source||"Non esposta");set("sys-gpu",hw.gpu_source||"Non disponibile");set("sys-ram-source",mem?.basis||"—");set("sys-api",a.ok?"Raggiungibile":a.ok===false?"Non raggiungibile":"Verifica in corso");set("sys-model",d.expected_model);set("sys-checked",clock(a.checked));$("model-list").replaceChildren(...(a.models.length?a.models.map(m=>node("span","model-chip",m)):[node("span","note","Nessun modello restituito")]));
 set("updated","Ultimo aggiornamento "+clock(d.now));updateControls();if(activeTab==="overview")drawChart();
}
function drawChart(){const canvas=$("chart"),r=canvas.getBoundingClientRect();if(!r.width||!r.height)return;const ratio=Math.min(2,window.devicePixelRatio||1);canvas.width=Math.round(r.width*ratio);canvas.height=Math.round(r.height*ratio);const ctx=canvas.getContext("2d");ctx.scale(ratio,ratio);const w=r.width,h=r.height,p={l:36,r:12,t:12,b:26},cw=w-p.l-p.r,ch=h-p.t-p.b;const now=data?.samples.at(-1)?.at||data?.now||Date.now()/1000;const points=(data?.samples||[]).filter(s=>s.at>=now-range);const x=t=>p.l+(t-(now-range))/range*cw;const y=v=>p.t+(100-v)/100*ch;
 ctx.font="10px -apple-system, sans-serif";ctx.textAlign="right";ctx.textBaseline="middle";
 for(let v=0;v<=100;v+=25){const yy=y(v);ctx.strokeStyle="#2a3a4e";ctx.beginPath();ctx.moveTo(p.l,yy);ctx.lineTo(w-p.r,yy);ctx.stroke();ctx.fillStyle="#8196ae";ctx.fillText(v+"%",p.l-6,yy);}
 ctx.textAlign="center";for(let i=0;i<=4;i++){const xx=p.l+cw*i/4;ctx.fillStyle="#8196ae";ctx.fillText(i===4?"Ora":"−"+Math.round(range*(1-i/4))+"s",xx,h-9);}
 let valid=false;for(const k of Object.keys(enabled)){if(!enabled[k])continue;ctx.strokeStyle=seriesColors[k];ctx.fillStyle=seriesColors[k];ctx.lineWidth=2;ctx.lineJoin="round";ctx.lineCap="round";let prev=null;for(const s of points){if(!finite(s[k])){prev=null;continue;}valid=true;const px=x(s.at),py=y(s[k]);if(prev&&s.at-prev.at<12){ctx.beginPath();ctx.moveTo(prev.x,prev.y);ctx.lineTo(px,py);ctx.stroke();}else{ctx.beginPath();ctx.arc(px,py,2.4,0,Math.PI*2);ctx.fill();}prev={x:px,y:py,at:s.at};}if(prev){ctx.beginPath();ctx.arc(prev.x,prev.y,3,0,Math.PI*2);ctx.fill();}}
 $("chart-empty").classList.toggle("hidden",valid);set("chart-empty",Object.values(enabled).some(Boolean)?"Raccolta campioni in corso…":"Attiva almeno una serie.");set("samples-count",points.length+" campioni");set("graph-window","Campioni reali · ultimi "+range+" s");}
async function refresh(force=false){if(loading||paused&&!force)return;loading=true;try{const r=await fetch("/api/state",{cache:"no-store",signal:AbortSignal.timeout(6000)});if(!r.ok)throw Error();const d=await r.json();if(paused&&!force)return;
if(d.version!==FRONTEND_VERSION){updateConnection(false);set("banner","Versione interfaccia diversa dal backend. Ricarica la pagina.");return;}
render(d);connectionFailures=0;updateConnection(true);}catch(e){if(!paused||force){connectionFailures++;updateConnection(false,connectionFailures===1);}}finally{loading=false;}}
async function control(action,value){if(!data||pending||paused||disconnected)return;pending=true;updateControls();try{const r=await fetch("/api/control",{method:"POST",headers:{"Content-Type":"application/json","X-Yuki-CSRF":data.csrf},body:JSON.stringify({action,value}),signal:AbortSignal.timeout(3500)});if(!r.ok)throw Error();toast(action==="voice"?"Voce impostata: "+voiceName(value):action==="clear"?"Cronologia rimossa":"Preferenza aggiornata");await refresh(true);}catch(e){toast("Comando non riuscito. Verifica la connessione.");}finally{pending=false;updateControls();}}
for(const b of document.querySelectorAll("[data-tab]"))b.addEventListener("click",()=>chooseTab(b.dataset.tab));
for(const b of document.querySelectorAll("[data-go]"))b.addEventListener("click",()=>chooseTab(b.dataset.go));
for(const b of document.querySelectorAll("[data-range]"))b.addEventListener("click",()=>{range=Number(b.dataset.range);document.querySelectorAll("[data-range]").forEach(x=>x.classList.toggle("on",x===b));drawChart();});
for(const b of document.querySelectorAll("[data-series]"))b.addEventListener("click",()=>{enabled[b.dataset.series]=!enabled[b.dataset.series];b.classList.toggle("on",enabled[b.dataset.series]);b.setAttribute("aria-pressed",enabled[b.dataset.series]);drawChart();});
for(const lang of ["it","en","ja"])for(const field of ["voice","speed"])$("speech-"+lang+"-"+field).addEventListener("input",()=>{speechDirty=true;$("speech-feedback").textContent="Modifiche da salvare";updateControls()});
$("speech-save").addEventListener("click",async()=>{
 if(!data||pending||speechTesting)return;
 const value={};for(const lang of ["it","en","ja"]){const speed=Number($("speech-"+lang+"-speed").value);if(!Number.isFinite(speed)||speed<.65||speed>1.35){$("speech-feedback").textContent="Velocità ammessa: 0,65–1,35";return}value[lang]={voice:$("speech-"+lang+"-voice").value,speed}}
 pending=true;updateControls();
 try{const r=await fetch("/api/control",{method:"POST",headers:{"Content-Type":"application/json","X-Yuki-CSRF":data.csrf},body:JSON.stringify({action:"speech_config",value}),signal:AbortSignal.timeout(3500)});if(!r.ok)throw Error();speechDirty=false;$("speech-feedback").textContent="Impostazioni salvate per questa sessione";await refresh(true)}catch{$("speech-feedback").textContent="Salvataggio non riuscito"}finally{pending=false;updateControls()}
});
for(const button of document.querySelectorAll(".speech-test"))button.addEventListener("click",async()=>{
 if(!data||pending||speechTesting||speechDirty)return;
 speechTesting=true;updateControls();$("speech-feedback").textContent="Sintesi in corso…";
 try{if(speechAudio){speechAudio.pause();speechAudio=null}if(speechUrl){URL.revokeObjectURL(speechUrl);speechUrl=null}
 const r=await fetch("/api/control",{method:"POST",headers:{"Content-Type":"application/json","X-Yuki-CSRF":data.csrf},body:JSON.stringify({action:"speech_test",value:button.dataset.language}),signal:AbortSignal.timeout(90000)});
 if(!r.ok){const e=await r.json();throw Error(e.error||"Prova non disponibile")}
 speechUrl=URL.createObjectURL(await r.blob());speechAudio=new Audio(speechUrl);await speechAudio.play();$("speech-feedback").textContent="Riproduzione della prova nel browser";
 }catch(e){$("speech-feedback").textContent=e.message||"Prova non riuscita"}finally{speechTesting=false;updateControls()}
});
for(const b of document.querySelectorAll("[data-voice]"))b.addEventListener("click",()=>control("voice",b.dataset.voice));
$("history-toggle").addEventListener("click",()=>control("history",!data?.history_enabled));
$("clear-history").addEventListener("click",()=>control("clear",true));
$("pause").addEventListener("click",()=>{paused=!paused;$("pause").setAttribute("aria-pressed",paused);$("pause").textContent=paused?"▶ Riprendi":"Ⅱ Pausa";updateConnection(!disconnected);if(!paused)refresh(true);});
$("refresh").addEventListener("click",()=>refresh(true));
function diagnostics(d){
 // Explicit allowlist of existing archive-only counters and hardware. No
 // telemetry.active/last/model or telemetry.token_totals (temporary data).
 return {version:d.version,machine:d.machine,hardware:d.hardware,samples:d.samples,counts:d.counts,token_totals:d.token_totals,records:d.recent.filter(r=>!r.temporary).map(({prompt,answer,capture,temporary,...record})=>record),api:{ok:d.api.ok,checked:d.api.checked}};
}
$("export").addEventListener("click",()=>{if(!data)return;const safe=diagnostics(data);const url=URL.createObjectURL(new Blob([JSON.stringify(safe,null,2)],{type:"application/json"}));const a=node("a");a.href=url;a.download="Yukikoe_diagnostica_"+FRONTEND_VERSION+".json";a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);toast("Esportazione diagnostica avviata");});
window.addEventListener("resize",()=>{if(activeTab==="overview")drawChart();});
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&!paused)refresh();});
initGuide();updateControls();refresh();setInterval(()=>refresh(),1800);
