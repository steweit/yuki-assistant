"use strict";
const $=id=>document.getElementById(id);
let token="",sessions=[],sid=null,temporary=true,busy=false,rid=null,aborter=null,pairs=[],audioQueue=[],audio=null,audioIndex=0,playing=false,streamFinished=false,audioStopped=false;
const thread=$("thread"), composer=$("composer");
let focusedHistory=false, menuSession=null, renameTarget=null, deleteTarget=null, searchScope=null, searchPage=0, searchTerm="", searchSeq=0;

function el(tag,cl,text){const n=document.createElement(tag);if(cl)n.className=cl;if(text!==undefined)n.textContent=text;return n}
const IMAGE_TYPES={".png":"image/png",".jpg":"image/jpeg",".jpeg":"image/jpeg",".webp":"image/webp"};
const DOCUMENT_TYPES={".pdf":"application/pdf",".docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",".xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",".csv":"text/csv",".txt":"text/plain",".text":"text/plain",".md":"text/markdown",".markdown":"text/markdown",".json":"application/json"};
const MIB=1024*1024;
let pendingAttachment=null,previewUrls=[],archivePreview=null,attachmentRequest=null,dragDepth=0;
function ext(name){return name.slice(name.lastIndexOf(".")).toLowerCase()}
function isImage(mime){return Object.values(IMAGE_TYPES).includes(mime)}
function sizeLabel(n){return n>=MIB?(n/MIB).toFixed(2)+" MiB":n>=1024?(n/1024).toFixed(1)+" KiB":n+" B"}
function attachmentError(msg=""){const n=$("attachment-error");n.textContent=msg;n.hidden=!msg}
function attachmentEnabled(){return !!token&&!busy&&!focusedHistory}
function syncAttachmentControls(){
 const enabled=attachmentEnabled();
 for(const id of ["attach","attachment-input"])$(id).disabled=!enabled;
 const remove=$("attachment-preview").querySelector("button");
 if(remove)remove.disabled=!enabled;
 if(!enabled){dragDepth=0;composer.classList.remove("drag-over")}
 if(typeof syncVoiceControls==="function")syncVoiceControls();
}
function fileMeta(file){
 const name=file.name.trim().normalize("NFC");
 if(!name||[...name].length>120||/[\\/\p{C}]/u.test(name))throw Error("Nome del file non valido (massimo 120 caratteri).");
 const suffix=ext(name),mime=IMAGE_TYPES[suffix]||DOCUMENT_TYPES[suffix];
 if(!mime)throw Error("Formato non supportato. Usa PNG, JPEG, WebP, PDF, DOCX, XLSX, CSV, TXT, MD o JSON.");
 const image=isImage(mime),limit=(image?4:10)*MIB;
 if(file.size<1||file.size>limit)throw Error("File vuoto o troppo grande (massimo "+(image?4:10)+" MiB).");
 return {name,mime,bytes:file.size,image};
}
function attachmentCard(meta,detail=""){
 const card=el("div","attachment-card"),main=el("div","attachment-main"),label=el("div","attachment-label");
 const symbol=el("span","attachment-kind",isImage(meta.mime)?"IMG":ext(meta.name).slice(1).toUpperCase().slice(0,8));
 label.append(el("div","attachment-name",meta.name),el("div","attachment-detail",sizeLabel(meta.bytes)+(detail?" · "+detail:"")));
 main.append(symbol,label);card.append(main);return {card,main,symbol,label};
}
function clearPending(){
 if(pendingAttachment?.url)URL.revokeObjectURL(pendingAttachment.url);
 pendingAttachment=null;$("attachment-input").value="";$("attachment-preview").replaceChildren();$("attachment-preview").hidden=true;
 attachmentError();syncAttachmentControls();
}
function renderPending(){
 const p=pendingAttachment,container=$("attachment-preview");container.replaceChildren();container.hidden=!p;
 if(!p)return;
 const {card,main,symbol}=attachmentCard(p.meta,"Da inviare");
 if(p.url){const img=el("img","attachment-thumb");img.alt="Anteprima";img.src=p.url;img.addEventListener("error",()=>{img.replaceWith(symbol);attachmentError("Anteprima non leggibile; il server verificherà il file.")},{once:true});symbol.replaceWith(img)}
 const remove=el("button","subtle attachment-remove","Rimuovi");remove.type="button";remove.addEventListener("click",clearPending);main.append(remove);
 container.append(card);syncAttachmentControls();
}
// Only decode a local preview after a small header check. The backend remains
// authoritative for full validation, animation, EXIF and normalized size.
function previewDimensions(bytes,mime){
 const d=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength),n=bytes.length;
 const match=(offset,values)=>values.every((v,i)=>bytes[offset+i]===v);
 if(mime==="image/png"&&n>=24&&match(0,[137,80,78,71,13,10,26,10])&&match(12,[73,72,68,82])){
  // acTL precedes the first IDAT in valid APNG; skip animated previews.
  for(let i=8;i+8<=n;){if(match(i+4,[97,99,84,76]))return null;if(match(i+4,[73,68,65,84]))break;const size=d.getUint32(i);i+=size+12}
  return [d.getUint32(16),d.getUint32(20)];
 }
 if(mime==="image/jpeg"&&match(0,[255,216])){
  for(let i=2;i+4<n;){
   if(bytes[i++]!==255)return null;
   while(i<n&&bytes[i]===255)i++;
   const marker=bytes[i++];if(marker===218||marker===217||i+2>n)return null;
   const length=d.getUint16(i);if(length<2||i+length>n)return null;
   if([192,193,194,195,197,198,199,201,202,203,205,206,207].includes(marker)&&length>=7)
    return [d.getUint16(i+5),d.getUint16(i+3)];
   i+=length;
  }
 }
 if(mime==="image/webp"&&n>=30&&match(0,[82,73,70,70])&&match(8,[87,69,66,80])){
  if(match(12,[86,80,56,88])){if(bytes[20]&2)return null;return [1+bytes[24]+(bytes[25]<<8)+(bytes[26]<<16),1+bytes[27]+(bytes[28]<<8)+(bytes[29]<<16)];}
  if(match(12,[86,80,56,76])&&bytes[20]===47)return [1+((bytes[21]|bytes[22]<<8)&16383),1+((bytes[22]>>6|bytes[23]<<2|bytes[24]<<10)&16383)];
  if(match(12,[86,80,56,32])&&match(23,[157,1,42]))return [d.getUint16(26,true)&16383,d.getUint16(28,true)&16383];
 }
 return null;
}
async function preparePreview(p){
 try{
  const header=new Uint8Array(await p.file.slice(0,262144).arrayBuffer()),dims=previewDimensions(header,p.meta.mime);
  if(pendingAttachment!==p)return;
  p.previewAllowed=!!dims&&dims[0]>0&&dims[1]>0&&dims[0]<=4096&&dims[1]<=4096&&dims[0]*dims[1]<=8000000;
  if(p.previewAllowed){
   p.url=URL.createObjectURL(new Blob([p.file],{type:p.meta.mime}));renderPending()
  }else if(!busy)attachmentError("Anteprima non disponibile. Il server verificherà formato e dimensioni.");
 }catch{if(pendingAttachment===p&&!busy)attachmentError("Anteprima non disponibile.")}
}
function selectFiles(files){
 if(!attachmentEnabled())return;
 attachmentError();
 if(files.length!==1){attachmentError("È possibile allegare un solo file per messaggio.");return}
 if(pendingAttachment){attachmentError("Rimuovi prima l'allegato già selezionato.");return}
 try{
   const file=files[0],meta=fileMeta(file);
   // MIME from the allowlist, not the browser; authoritative byte validation is server-side.
   pendingAttachment={file,meta,url:null,previewAllowed:false};renderPending();
   if(meta.image)preparePreview(pendingAttachment);
 }catch(e){attachmentError(e.message)}
}
function fileBase64(file,signal){
 return new Promise((resolve,reject)=>{
  const reader=new FileReader();
  const stop=()=>reader.abort();
  const cleanup=()=>signal.removeEventListener("abort",stop);
  reader.onload=()=>{cleanup();resolve(String(reader.result).split(",",2)[1])};
  reader.onerror=()=>{cleanup();reject(Error("Impossibile leggere l'allegato."))};
  reader.onabort=()=>{cleanup();reject(new DOMException("Interrotta","AbortError"))};
  if(signal.aborted){reject(new DOMException("Interrotta","AbortError"));return}
  signal.addEventListener("abort",stop,{once:true});reader.readAsDataURL(file);
 });
}
function clearArchivePreview(){
 if(archivePreview){URL.revokeObjectURL(archivePreview.url);archivePreview.img.remove();archivePreview.button.textContent="Mostra immagine";archivePreview=null}
}
function clearAttachmentView(){
 if(attachmentRequest){attachmentRequest.abort();attachmentRequest=null}
 clearArchivePreview();
 for(const p of previewUrls){URL.revokeObjectURL(p.url);p.img.remove()}
 previewUrls=[];clearPending();
}
function showLocalAttachment(view,p){
 const {card,main}=attachmentCard(p.meta,p.meta.image?"Anteprima locale":"File inviato");
 view.row.querySelector(".bubble").append(card);
 if(p.url){
   const img=el("img","attachment-image");img.alt=p.meta.name;img.src=p.url;card.append(img);
   previewUrls.push({url:p.url,img});
   while(previewUrls.length>5){const old=previewUrls.shift();URL.revokeObjectURL(old.url);old.img.remove()}
 }
 return card;
}
function forgetLocalPreview(card){
 const img=card.querySelector("img"),at=previewUrls.findIndex(p=>p.img===img);
 if(at>=0){URL.revokeObjectURL(previewUrls[at].url);previewUrls.splice(at,1)}
 card.remove();
}
function downloadName(meta){
 if(isImage(meta.mime)){const suffix=meta.mime==="image/jpeg"?".jpg":".png";return meta.name.replace(/\.[^.]*$/,"")+suffix}
 return meta.name;
}
async function archiveAction(session,meta,card,feedback,button,preview){
 if(busy||attachmentRequest){feedback.textContent="Attendi la fine dell’operazione in corso.";return;}
 if(preview&&archivePreview?.button===button){clearArchivePreview();return}
 clearArchivePreview();
 const controller=new AbortController();attachmentRequest=controller;
 button.disabled=true;feedback.textContent="Recupero…";
 try{
  const response=await fetch("/api/attachment",{method:"POST",headers:{"Content-Type":"application/json","X-Yuki-Token":token},body:JSON.stringify({session,attachment:meta.id}),signal:controller.signal});
  if(!response.ok){let msg="Allegato non disponibile ("+response.status+").";try{msg=(await response.json()).error||msg}catch{}throw Error(msg)}
  const mime=(response.headers.get("Content-Type")||"").split(";")[0];
  if(mime!==meta.mime)throw Error("Tipo di allegato non coerente.");
  const blob=await response.blob();
  if(blob.size!==meta.bytes)throw Error("Dimensione allegato non coerente.");
  if(controller.signal.aborted||!card.isConnected||sid!==session)return;
  const url=URL.createObjectURL(blob);
  if(preview){
   const img=el("img","attachment-image");img.alt=meta.name;img.src=url;card.append(img);
   archivePreview={url,img,button};button.textContent="Nascondi immagine";
   img.addEventListener("error",()=>{if(archivePreview?.img===img){clearArchivePreview();feedback.textContent="Immagine non leggibile."}},{once:true});
  }else{
   const link=el("a");link.href=url;link.download=downloadName(meta);document.body.append(link);link.click();link.remove();
   setTimeout(()=>URL.revokeObjectURL(url),15000);
  }
  feedback.textContent="";
 }catch(e){if(e.name!=="AbortError"&&card.isConnected)feedback.textContent=e.message}
 finally{if(attachmentRequest===controller)attachmentRequest=null;button.disabled=busy}
}
function showArchivedAttachment(view,session,meta){
 const {card}=attachmentCard(meta,meta.width&&meta.height?meta.width+" × "+meta.height+" px":"Archiviato");
 const actions=el("div","attachment-actions"),feedback=el("div","attachment-feedback");feedback.setAttribute("role","status");
 if(isImage(meta.mime)){
  const preview=el("button","subtle","Mostra immagine");preview.type="button";preview.disabled=busy;
  preview.addEventListener("click",()=>archiveAction(session,meta,card,feedback,preview,true));actions.append(preview)
 }
 const download=el("button","subtle","Scarica");download.type="button";download.disabled=busy;
 download.addEventListener("click",()=>archiveAction(session,meta,card,feedback,download,false));actions.append(download);
 card.append(actions,feedback);view.row.querySelector(".bubble").append(card);
}
$("attach").addEventListener("click",()=>{if(attachmentEnabled())$("attachment-input").click()});
$("attachment-input").addEventListener("change",e=>{selectFiles([...e.target.files]);e.target.value=""});
function fileDrag(e){return Array.from(e.dataTransfer?.types||[]).includes("Files")}
document.addEventListener("dragover",e=>{if(fileDrag(e)){e.preventDefault();e.dataTransfer.dropEffect=attachmentEnabled()&&composer.contains(e.target)?"copy":"none"}});
document.addEventListener("drop",e=>{if(fileDrag(e)){e.preventDefault();dragDepth=0;composer.classList.remove("drag-over");if(composer.contains(e.target))selectFiles([...e.dataTransfer.files])}});
composer.addEventListener("dragenter",e=>{if(fileDrag(e)){e.preventDefault();if(attachmentEnabled()){dragDepth++;composer.classList.add("drag-over")}}});
composer.addEventListener("dragleave",e=>{if(fileDrag(e)){dragDepth=Math.max(0,dragDepth-1);if(!dragDepth)composer.classList.remove("drag-over")}});
$("message").addEventListener("paste",e=>{
 const files=[...(e.clipboardData?.files||[])];
 if(!files.length)for(const item of Array.from(e.clipboardData?.items||[])){if(item.kind==="file"){const file=item.getAsFile();if(file)files.push(file)}}
 if(!files.length)return;
 e.preventDefault();selectFiles(files);
});

function status(text,kind=""){const n=$("status");n.className="status "+kind;n.replaceChildren(el("i"),document.createTextNode(text))}
function scroll(){thread.scrollTop=thread.scrollHeight}
function disable(v){busy=v;for(const id of ["profile","voice","reasoning","temporary","new","message","send","search-all","find-current","latest"])$(id).disabled=v;$( "message").disabled=v||focusedHistory;$( "send").disabled=v||focusedHistory;$( "stop").hidden=!v||!!voiceJob;$( "rename").disabled=v||!sid||temporary;$( "delete-current").disabled=v||(!sid&&!thread.querySelector(".message"));syncAttachmentControls();for(const b of thread.querySelectorAll(".attachment-actions button"))b.disabled=v;renderSessions()}
async function api(url,obj){const options=obj===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Yuki-Token":token},body:JSON.stringify(obj)};const r=await fetch(url,options);if(!r.ok){let msg="Errore HTTP "+r.status;try{msg=(await r.json()).error||msg}catch{}throw Error(msg)}return r.json()}
function updateSettings(){temporary=$("temporary").checked;$("mode-note").textContent=temporary?"◈ Temporanea · messaggi solo in memoria, non in SQLite né TXT.":"◈ Archiviata · salvataggio locale SQLite e TXT.";$("reasoning").parentElement.querySelector("small").textContent=$("reasoning").checked?"Attivato":"Disattivato"}
function renderSessions(){const filter=$("filter").value.trim().toLowerCase();const items=sessions.filter(s=>s.title.toLowerCase().includes(filter));const h=$("history");h.replaceChildren();if(!items.length)h.append(el("p","empty",filter?"Nessun risultato":"Nessuna conversazione archiviata."));for(const s of items){const row=el("div","session-row"),b=el("button",s.id===sid&&!temporary?"active":"",""+s.title),menu=el("button","session-menu","⋯");b.disabled=busy;b.append(el("span","date",String(s.local_date||"").slice(0,10)+(s.important?" · Protetta":"")));b.addEventListener("click",()=>loadSession(s));menu.disabled=busy;menu.setAttribute("aria-label","Azioni: "+s.title);menu.addEventListener("click",()=>{menuSession=s;$("session-dialog-title").textContent=s.title;$("session-dialog").showModal()});row.append(b,menu);h.append(row)}}
async function refresh(){try{sessions=await api("/api/sessions");renderSessions()}catch(e){status(e.message,"error")}}
const welcome=$("welcome");
function reset(){if(voiceJob)cancelVoice();voiceFeedback();clearAttachmentView();$("message").value="";focusedHistory=false;$("focus-bar").hidden=true;clearAudio();thread.replaceChildren(welcome);welcome.hidden=false;pairs=[];sid=null;$("chat-title").textContent=temporary?"Conversazione temporanea":"Nuova conversazione";$("metrics").hidden=true;$("rename").disabled=true;$("delete-current").disabled=true;$("message").disabled=busy;$("send").disabled=busy;syncAttachmentControls();renderSessions()}
function inline(parent,txt){const parts=txt.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);for(const p of parts){if(p.startsWith("**")&&p.endsWith("**"))parent.append(el("strong","",p.slice(2,-2)));else if(p.startsWith("`")&&p.endsWith("`"))parent.append(el("code","",p.slice(1,-1)));else parent.append(document.createTextNode(p))}}
function renderText(node,text){node.replaceChildren();const lines=text.split("\n");let list=null;let i=0;
while(i<lines.length){const line=lines[i];if(line.startsWith("\x60\x60\x60")){const code=[];i++;while(i<lines.length&&!lines[i].startsWith("\x60\x60\x60"))code.push(lines[i++]);if(i<lines.length)i++;const pre=el("pre");pre.append(el("code","",code.join("\n")));node.append(pre);list=null;continue}
if(line.includes("|")&&i+1<lines.length&&/^\s*\|?\s*:?-{3,}/.test(lines[i+1])&&lines[i+1].includes("|")){const wrap=el("div","table-scroll"),table=el("table"),thead=el("thead"),tr=el("tr");const cells=x=>x.trim().replace(/^\||\|$/g,"").split("|").map(x=>x.trim());for(const c of cells(line)){const th=el("th");inline(th,c);tr.append(th)}thead.append(tr);table.append(thead);i+=2;const tb=el("tbody");while(i<lines.length&&lines[i].includes("|")&&lines[i].trim()){const row=el("tr");for(const c of cells(lines[i++])){const td=el("td");inline(td,c);row.append(td)}tb.append(row)}table.append(tb);wrap.append(table);node.append(wrap);list=null;continue}
const m=line.match(/^\s*(?:([-*])|(\d+)\.)\s+(.+)/);if(m){const type=m[1]?"ul":"ol";if(!list||list.tagName.toLowerCase()!==type){list=el(type);node.append(list)}const li=el("li");inline(li,m[3]);list.append(li)}else{list=null;if(line.trim()){const head=line.match(/^#{1,3}\s+(.+)/);const p=el(head?"h3":"p");inline(p,head?head[1]:line);node.append(p)}}i++}}
function addMessage(role,text=""){welcome.hidden=true;const row=el("article","message "+role),bubble=el("div","bubble");let content=bubble,meta=null,copy=null;if(role==="assistant"){row.append(el("div","avatar","✳"));bubble.append(el("div","author","YUKI"));content=el("div","content");bubble.append(content);meta=el("div","message-meta");copy=el("button","copy","Copia");copy.type="button";meta.append(copy);bubble.append(meta);copy.addEventListener("click",async()=>{try{await navigator.clipboard.writeText(content.dataset.raw||"");copy.textContent="Copiato";setTimeout(()=>copy.textContent="Copia",1200)}catch{copy.textContent="Copia non disponibile"}})}row.append(bubble);thread.append(row);if(role==="user"){content=el("div","user-text",text);bubble.append(content)}else{content.dataset.raw=text;renderText(content,text)}scroll();return {row,content,meta}}
async function loadSession(s,focus=null,query=""){if(busy)return;voiceFeedback();try{disable(true);const h=await api("/api/history?id="+encodeURIComponent(s.id)+(focus?"&focus="+encodeURIComponent(focus):""));clearAudio();clearAttachmentView();$("message").value="";thread.replaceChildren(welcome);welcome.hidden=true;pairs=[];temporary=false;$("temporary").checked=false;updateSettings();sid=s.id;focusedHistory=!!h.focused;$("focus-bar").hidden=!focusedHistory;$("chat-title").textContent=s.title;if(h.limited)thread.append(el("p","empty",h.focused?"Finestra attorno al messaggio cercato.":"Visualizzati gli ultimi 200 messaggi. Usa la ricerca per trovare messaggi più vecchi."));let target=null;for(const m of h.messages){const view=addMessage(m.role==="user"?"user":"assistant",m.body);if(m.role==="user")for(const a of m.attachments||[])showArchivedAttachment(view,s.id,a);if(m.role!=="user"&&m.state!=="complete")view.meta.append(el("span","warning",m.state));if(query)highlight(view.content,query);if(m.id===focus)target=view.row}if(target){target.classList.add("search-target");requestAnimationFrame(()=>target.scrollIntoView({block:"center",behavior:"instant"}))}$("metrics").hidden=true;$("sidebar").classList.remove("open");status("Pronta")}catch(e){status(e.message,"error")}finally{disable(false)}}
function clearAudio(){if(audio){audio.onended=null;audio.onerror=null;audio.pause();audio.src="";audio=null}for(const url of audioQueue)URL.revokeObjectURL(url);audioQueue=[];audioIndex=0;playing=false;streamFinished=false;$("audio-panel").hidden=true;$("audio-status").textContent=""}
function playNext(){if(audioStopped)return;if(!audioQueue.length||audioIndex>=audioQueue.length){playing=false;audio=null;$("audio-status").textContent=streamFinished?"Fine audio":"In attesa di audio…";return}if(audio)audio.pause();audio=new Audio(audioQueue[audioIndex]);const current=audio;audio.onended=()=>{if(audio!==current||audioStopped)return;audioIndex++;playNext()};audio.onerror=()=>{$("audio-status").textContent="Audio non riproducibile";playing=false};audio.play().then(()=>{if(audio!==current||audioStopped)return;playing=true;$("audio-status").textContent="Riproduzione in corso"}).catch(()=>{playing=false;$("audio-status").textContent="Premi Riproduci"})}
function queueAudio(data){if(audioStopped)return;const raw=atob(data),bytes=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);audioQueue.push(URL.createObjectURL(new Blob([bytes],{type:"audio/wav"})));$("audio-panel").hidden=false;if(!playing&&audioIndex===audioQueue.length-1&&!audio)playNext()}
$("play").addEventListener("click",()=>{if(audioIndex>=audioQueue.length)audioIndex=0;playNext()});
$("pause").addEventListener("click",()=>{if(audio){audio.pause();playing=false;$("audio-status").textContent="In pausa"}});
$("stop-audio").addEventListener("click",async()=>{
 const id=rid;audioStopped=true;clearAudio();streamFinished=true;
 if(id){try{await api("/api/stop-audio",{request_id:id})}catch{status("Audio fermato localmente; sintesi remota non confermata.","error")}}
});

function makeRequestId(){
 const b=crypto.getRandomValues(new Uint8Array(16));b[6]=(b[6]&15)|64;b[8]=(b[8]&63)|128;
 const h=Array.from(b,x=>x.toString(16).padStart(2,"0")).join("");
 return h.slice(0,8)+"-"+h.slice(8,12)+"-"+h.slice(12,16)+"-"+h.slice(16,20)+"-"+h.slice(20)
}
function showSources(view,sources){const box=el("div","sources");box.append(el("strong","","Fonti consultate"));for(const s of sources){try{const u=new URL(s.url);if(!["http:","https:"].includes(u.protocol))continue;const a=el("a","",s.title||u.hostname);a.href=u.href;a.target="_blank";a.rel="noopener noreferrer";box.append(a)}catch{}}view.content.after(box)}
async function send(){if(busy||!token||focusedHistory)return;voiceFeedback();if(attachmentRequest){attachmentError("Attendi il recupero dell’allegato prima di inviare.");return}clearHighlights();attachmentError();const draft=$("message").value.trim(),selected=pendingAttachment;if(!draft&&!selected)return;
const q=draft||(selected.meta.image?"Descrivi l'immagine allegata.":"Analizza il documento allegato.");clearAudio();audioStopped=false;const currentMode=temporary;const oldSid=sid;rid=makeRequestId();aborter=new AbortController();let answer="",done=false,info=null,accepted=false,rejected=false,localCard=null,requestStarted=false;disable(true);$("message").value="";const user=addMessage("user",q),view=addMessage("assistant");view.content.textContent="…";status("Elaborazione","busy");$("metrics").hidden=true;
try{
let attachments=[];
if(selected){
 const encoded=await fileBase64(selected.file,aborter.signal);
 attachments=[{name:selected.meta.name,mime:selected.meta.mime,data:encoded}];
 // Transfer the preview URL to the thread; retain the File only until the request is accepted.
 pendingAttachment=null;renderPending();localCard=showLocalAttachment(user,selected);
}
requestStarted=true;
const response=await fetch("/api/send",{method:"POST",headers:{"Content-Type":"application/json","X-Yuki-Token":token},body:JSON.stringify({message:q,profile:$("profile").value,voice:$("voice").value,reasoning:$("reasoning").checked,temporary:currentMode,session:currentMode?null:sid,history:currentMode?pairs.slice(-5):[],request_id:rid,attachments}),signal:aborter.signal});attachments=[];if(!response.ok){rejected=true;const error=await response.json();throw Error(error.error||"Errore HTTP "+response.status)}const reader=response.body.getReader(),decoder=new TextDecoder();let buf="";
const event=e=>{if(e.type==="session"){accepted=true;sid=e.id;
if(!currentMode&&selected&&e.attachments?.length){if(localCard)forgetLocalPreview(localCard);localCard=null;for(const meta of e.attachments)showArchivedAttachment(user,sid,meta)}
if(!currentMode&&!oldSid)$("chat-title").textContent=q.slice(0,70);view.meta.append(el("span","",({web:"Internet",time:"Ora locale",calculator:"Calcolatrice",games:"Videogiochi · SQLite",tts:"Test vocale",ocr:"OCR locale",qwen:"Qwen"})[e.route]||e.route))}
else if(e.type==="delta"){answer+=e.text;view.content.dataset.raw=answer;renderText(view.content,answer);scroll()}
else if(e.type==="sources")showSources(view,e.sources)
else if(e.type==="status"){status(e.text,"busy");if(e.text==="Preparazione audio…"&&!audioStopped){$("audio-panel").hidden=false;$("audio-status").textContent="Preparazione audio…"}}
else if(e.type==="metrics"){info=e;const m=$("metrics");m.hidden=false;m.textContent="Risposta: "+e.elapsed.toFixed(2)+" s"+(e.first===null?"":" · Primo testo: "+e.first.toFixed(2)+" s")+(e.usage?" · Input: "+(e.usage.prompt_tokens??"n.d.")+" · Output: "+(e.usage.completion_tokens??"n.d.")+" · Totale: "+(e.usage.total_tokens??"n.d."):" · Token: n.d.");if(e.state!=="complete")view.meta.append(el("span","warning",e.state==="truncated"?"Risposta troncata":"Fonte non disponibile"))}
else if(e.type==="audio")queueAudio(e.data)
else if(e.type==="warning")view.meta.append(el("span","warning",e.text))
else if(e.type==="done"){done=true;streamFinished=true}
else if(e.type==="error")throw Error(e.text)};
while(true){const {value,done:end}=await reader.read();if(end)break;buf+=decoder.decode(value,{stream:true});let cut;while((cut=buf.indexOf("\n"))>=0){const line=buf.slice(0,cut);buf=buf.slice(cut+1);if(line)event(JSON.parse(line))}}
if(!done)throw Error("Flusso interrotto");if(currentMode&&answer&&info?.state==="complete"){pairs.push([q,answer]);pairs=pairs.slice(-5)}status("Pronta");if(!currentMode)await refresh()
}catch(e){
if(selected&&!accepted&&(rejected||!requestStarted)){
 if(localCard)forgetLocalPreview(localCard);
 if(pendingAttachment===selected)clearPending();
 selected.url=selected.previewAllowed?URL.createObjectURL(new Blob([selected.file],{type:selected.meta.mime})):null;
 pendingAttachment=selected;renderPending();$("message").value=draft;
 user.row.remove();view.row.remove();if(!thread.querySelector(".message"))welcome.hidden=false;
 attachmentError(e.name==="AbortError"?"Invio interrotto.":e.message);
}else if(selected&&!accepted&&localCard&&!currentMode){localCard.append(el("div","attachment-feedback","Archiviazione non confermata: controlla lo storico prima di riprovare."))}
if(!answer)view.content.textContent=e.name==="AbortError"?"Richiesta interrotta.":e.message;else view.meta.append(el("span","warning",e.name==="AbortError"?"Interrotta":e.message));status(e.name==="AbortError"?"Interrotta":"Errore","error");if(!currentMode)await refresh()}
finally{streamFinished=true;rid=null;aborter=null;disable(false);$("message").focus();scroll()}}
composer.addEventListener("submit",e=>{e.preventDefault();send()});$("message").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();send()}});
$("stop").addEventListener("click",async()=>{if(!rid)return;const id=rid,controller=aborter;status("Arresto richiesto…","busy");audioStopped=true;clearAudio();if(controller)controller.abort();try{await api("/api/stop",{request_id:id})}catch{}});
$("new").addEventListener("click",()=>{reset();$("sidebar").classList.remove("open");$("message").focus()});$("temporary").addEventListener("change",()=>{updateSettings();reset()});$("reasoning").addEventListener("change",updateSettings);$("filter").addEventListener("input",renderSessions);$("menu").addEventListener("click",()=>$("sidebar").classList.toggle("open"));for(const b of document.querySelectorAll("[data-prompt]"))b.addEventListener("click",()=>{if(busy||focusedHistory)return;$("message").value=b.dataset.prompt;$("message").focus()});
function currentSession(){return sessions.find(s=>s.id===sid)||{id:sid,title:$("chat-title").textContent}}
function showRename(s){renameTarget=s;$("rename-input").value=s.title;$("rename-error").textContent="";$("rename-dialog").showModal()}
$("rename").addEventListener("click",()=>{if(sid&&!temporary)showRename(currentSession())});
$("cancel-rename").addEventListener("click",()=>$("rename-dialog").close());
$("rename-form").addEventListener("submit",async e=>{e.preventDefault();if(busy||!renameTarget)return;const target=renameTarget,title=$("rename-input").value;disable(true);try{await api("/api/rename",{session:target.id,title});if(sid===target.id)$("chat-title").textContent=title.trim();$("rename-dialog").close();await refresh()}catch(e){$("rename-error").textContent=e.message}finally{disable(false)}});
$("session-close").addEventListener("click",()=>$("session-dialog").close());
$("session-rename").addEventListener("click",()=>{$("session-dialog").close();if(menuSession)showRename(menuSession)});
$("session-delete").addEventListener("click",()=>{$("session-dialog").close();if(menuSession)showDelete(menuSession)});
function showDelete(s){deleteTarget=s;$("delete-error").textContent="";$("delete-description").textContent=s.id?"Eliminare “"+s.title+"” da SQLite e dal file TXT? Non è reversibile. I backup esterni restano.":"Eliminare il contesto temporaneo dal browser? Non è archiviato.";$("delete-dialog").showModal()}
$("delete-current").addEventListener("click",()=>showDelete(temporary?{id:null,title:"Temporanea"}:currentSession()));
$("cancel-delete").addEventListener("click",()=>$("delete-dialog").close());
$("confirm-delete").addEventListener("click",async()=>{if(busy||!deleteTarget)return;const target=deleteTarget;disable(true);$("confirm-delete").disabled=true;$("cancel-delete").disabled=true;try{if(target.id)await api("/api/delete",{session:target.id,confirmed:true});if(!target.id||target.id===sid){reset();$("message").value=""}$("delete-dialog").close();if(target.id)await refresh();status("Conversazione eliminata")}catch(e){$("delete-error").textContent=e.message;await refresh()}finally{$("confirm-delete").disabled=false;$("cancel-delete").disabled=false;disable(false)}});
$("latest").addEventListener("click",()=>{if(sid&&!busy)loadSession(currentSession())});
function literal(query){const bs=String.fromCharCode(92);return new RegExp(Array.from(query,c=>(".*+?^${}()|[]"+bs).includes(c)?bs+c:c).join(""),"giu")}
function clearHighlights(){for(const m of thread.querySelectorAll("mark.find-hit")){const p=m.parentNode;m.replaceWith(document.createTextNode(m.textContent));p.normalize()}for(const row of thread.querySelectorAll(".search-target"))row.classList.remove("search-target")}
function highlight(root,query){if(!query)return;const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT),nodes=[];let n;while((n=walker.nextNode()))nodes.push(n);for(const node of nodes){const value=node.nodeValue,regex=literal(query);let m,last=0,fragment=document.createDocumentFragment(),found=false;while((m=regex.exec(value))){found=true;fragment.append(document.createTextNode(value.slice(last,m.index)),el("mark","find-hit",m[0]));last=m.index+m[0].length}if(found){fragment.append(document.createTextNode(value.slice(last)));node.replaceWith(fragment)}}}
function showSearch(scope){searchScope=scope;searchPage=0;searchTerm="";searchSeq++;$("search-title").textContent=scope==="all"?"Cerca nell’archivio":"Cerca nella conversazione";$("search-query").value="";$("search-results").replaceChildren();$("search-status").textContent=scope==="all"?"Cerca nei messaggi archiviati, non nelle conversazioni temporanee.":"Cerca parole o frasi nei messaggi.";$("search-prev").disabled=true;$("search-next").disabled=true;$("search-dialog").showModal();$("search-query").focus()}
$("search-all").addEventListener("click",()=>showSearch("all"));
$("find-current").addEventListener("click",()=>showSearch(temporary||!sid?"local":sid));
$("search-close").addEventListener("click",()=>$("search-dialog").close());
$("search-dialog").addEventListener("close",()=>{searchSeq++;$("search-results").replaceChildren();$("search-query").value="";searchTerm=""});
function chooseLocal(row,query){$("search-dialog").close();clearHighlights();for(const item of thread.querySelectorAll(".message"))highlight(item.querySelector(".content")||item.querySelector(".user-text")||item.querySelector(".bubble"),query);row.classList.add("search-target");row.scrollIntoView({block:"center"})}
async function runSearch(offset){const query=searchTerm,scope=searchScope,seq=++searchSeq;const results=$("search-results");results.replaceChildren();$("search-status").textContent="Ricerca…";$("search-prev").disabled=$("search-next").disabled=true;
try{let items,more=false;if(scope==="local"){items=[...thread.querySelectorAll(".message")].map(row=>({row,body:(row.querySelector(".content")||row.querySelector(".user-text")||row.querySelector(".bubble")).textContent,role:row.classList.contains("user")?"user":"assistant"})).filter(x=>literal(query).test(x.body));more=items.length>offset+30;items=items.slice(offset,offset+30).map(x=>{const at=x.body.search(literal(query));return {...x,title:x.role==="user"?"Tu":"Yuki",snippet:x.body.slice(Math.max(0,at-60),at+query.length+100)}})}else{const response=await api("/api/search",{query,session:scope==="all"?null:scope,offset});items=response.results;more=response.more}if(seq!==searchSeq||!$("search-dialog").open)return;
searchPage=offset;$("search-status").textContent=items.length?"Risultati "+(offset+1)+"–"+(offset+items.length)+(more?" · altri disponibili":""):"Nessun risultato";$("search-prev").disabled=offset===0;$("search-next").disabled=!more;
for(const item of items){const b=el("button","search-result");b.type="button";b.append(el("strong","",item.title),el("small","",item.local_date?item.local_date.slice(0,10)+" · "+(item.role==="user"?"Tu":"Yuki"):"Messaggio"),el("span","",item.snippet));b.addEventListener("click",()=>{if(item.row)chooseLocal(item.row,query);else{$("search-dialog").close();loadSession({id:item.session,title:item.title},item.message,query)}});results.append(b)}
}catch(e){if(seq===searchSeq)$("search-status").textContent=e.message}}
$("search-form").addEventListener("submit",e=>{e.preventDefault();const q=$("search-query").value.trim();if(q){searchTerm=q;runSearch(0)}});
$("search-prev").addEventListener("click",()=>runSearch(Math.max(0,searchPage-30)));
$("search-next").addEventListener("click",()=>runSearch(searchPage+30));
async function init(){try{const data=await api("/api/bootstrap");token=data.token;sessions=data.sessions;$("model").textContent=data.model+" · Bionic";updateSettings();reset();disable(false);status("Pronta");$("message").focus()}catch(e){status(e.message,"error");$("send").disabled=true;syncAttachmentControls()}}
// Voice capture owns a fresh recorder per job. A cancelled job can never write a draft.
let VoiceRecorder=null,voiceSupport=null,voiceJob=null;
function voiceFeedback(message="",error=false){
 const n=$("voice-feedback");n.textContent=message;n.hidden=!message;n.classList.toggle("error",error);
}
function syncVoiceControls(){
 const ready=!!token&&!busy&&!focusedHistory;
 $("record").disabled=!ready||!voiceSupport?.supported||!voiceSupport?.hasAudioWorklet;
 $("record").hidden=!!voiceJob;
 $("record-stop").hidden=voiceJob?.phase!=="recording";
 $("record-cancel").hidden=!voiceJob;
 $("ocr-language").disabled=!ready;
 $("ocr-quick").disabled=!ready||!pendingAttachment;
}
window.installVoiceRecorder=Recorder=>{
 VoiceRecorder=Recorder;voiceSupport=Recorder.checkSupport();
 if(!voiceSupport.supported||!voiceSupport.hasAudioWorklet)
  $("record").title=voiceSupport.reason||"AudioWorklet non disponibile. Usa un browser recente.";
 syncVoiceControls();
};
function releaseVoice(job,message,error=false){
 if(voiceJob!==job)return;
 voiceJob=null;clearTimeout(job.timer);job.controller?.abort();
 // dispose releases tracks synchronously before awaiting AudioContext.close().
 job.recorder?.dispose().catch(()=>{});
 disable(false);voiceFeedback(message,error);
 $("message").focus();
}
function cancelVoice(message="Registrazione annullata."){
 const job=voiceJob;if(!job)return;
 if(job.phase==="transcribing")message="Trascrizione annullata nel browser. Il server potrebbe essere ancora occupato per alcuni secondi.";
 releaseVoice(job,message);
}
async function startVoice(){
 if(busy||!token||focusedHistory||!VoiceRecorder||!voiceSupport?.supported||!voiceSupport.hasAudioWorklet)return;
 if(attachmentRequest){voiceFeedback("Attendi il recupero dell’allegato.",true);return}
 clearAudio();
 const job={phase:"permission",recorder:null,controller:null,timer:null};
 voiceJob=job;
 disable(true);voiceFeedback("In attesa del microfono…");
 try{
  job.recorder=new VoiceRecorder({
   maxDurationMs:60000,minDurationMs:300,workletOnly:true,stopOnHidden:true,
   onStateChange:(state,previous)=>{
    if(voiceJob!==job)return;
    if(state==="recording"){clearTimeout(job.timer);job.phase="recording";syncVoiceControls();voiceFeedback("Registrazione · 0 / 60 s")}
    else if(state==="idle"&&["recording","requesting_permission"].includes(previous)&&job.phase!=="stopping")cancelVoice();
   },
   onDuration:({durationMs})=>{if(voiceJob===job&&job.phase==="recording")voiceFeedback("Registrazione · "+Math.min(60,Math.floor(durationMs/1000))+" / 60 s")},
   onMaxDuration:()=>{if(voiceJob===job)finishVoice(job)},
   onError:e=>{if(voiceJob===job)releaseVoice(job,e.message||"Errore microfono.",true)}
  });
  job.timer=setTimeout(()=>{if(voiceJob===job)releaseVoice(job,"Tempo di inizializzazione del microfono superato.",true)},40000);
  await job.recorder.start();
 }catch(e){if(voiceJob===job)releaseVoice(job,e.message||"Impossibile avviare il microfono.",true)}
}
async function finishVoice(job=voiceJob){
 if(!job||voiceJob!==job||job.phase!=="recording")return;
 job.phase="stopping";syncVoiceControls();voiceFeedback("Preparazione audio…");
 try{
  const result=await job.recorder.stop();
  if(voiceJob!==job)return;
  if(!result?.wavBlob||result.wavBlob.size<9644||result.wavBlob.size>1920044)throw Error("Registrazione troppo breve o non valida.");
  job.phase="transcribing";syncVoiceControls();voiceFeedback("Trascrizione locale…");
  job.controller=new AbortController();
  job.timer=setTimeout(()=>{if(voiceJob===job)releaseVoice(job,"Tempo massimo di trascrizione superato. Riprova quando il server è libero.",true)},115000);
  const response=await fetch("/api/transcribe",{method:"POST",headers:{"Content-Type":"audio/wav","X-Yuki-Token":token},body:result.wavBlob,signal:job.controller.signal});
  if(voiceJob!==job)return;
  const data=await response.json();
  if(voiceJob!==job)return;
  if(!response.ok)throw Error(data.error||"Errore HTTP "+response.status);
  if(typeof data.text!=="string"||!data.text.trim())throw Error("Nessun testo riconosciuto.");
  const input=$("message"),draft=input.value;
  const combined=draft+(draft&&!/\s$/.test(draft)?" ":"")+data.text.trim();
  if(combined.length>12000)throw Error("Trascrizione troppo lunga per il messaggio. Bozza originale conservata.");
  input.value=combined;
  releaseVoice(job,"Trascrizione inserita. Controlla il testo prima di inviarlo.");
 }catch(e){if(voiceJob===job)releaseVoice(job,e.message||"Trascrizione non riuscita.",true)}
}
function prepareOCR(){
 if(!attachmentEnabled()||!pendingAttachment)return;
 const input=$("message"),draft=input.value.trim();
 if(draft&&!/^\/ocr(?:\s+(?:auto|ja|it|en))?$/i.test(draft)){
  attachmentError("Bozza conservata: svuota il messaggio prima di preparare il comando OCR.");return;
 }
 const lang=$("ocr-language").value;
 if(!["ja","auto","it","en"].includes(lang))return;
 input.value="/ocr "+lang;attachmentError();input.focus();
}
$("record").addEventListener("click",startVoice);
$("record-stop").addEventListener("click",()=>finishVoice());
$("record-cancel").addEventListener("click",()=>cancelVoice());
$("ocr-quick").addEventListener("click",prepareOCR);
$("ocr-language").addEventListener("change",()=>{if(/^\/ocr(?:\s+(?:auto|ja|it|en))?$/i.test($("message").value.trim()))prepareOCR()});
document.addEventListener("visibilitychange",()=>{if(document.hidden&&voiceJob)cancelVoice()});
window.addEventListener("pagehide",()=>{if(voiceJob)cancelVoice()});

$("send").disabled=true;syncAttachmentControls();init();
