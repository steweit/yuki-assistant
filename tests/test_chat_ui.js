"use strict";
// Dependency-free unit tests of the exact client attachment functions.
// A DOM stub is intentional; browser integration tests are in test_chat_ui.py.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const source=fs.readFileSync(path.join(__dirname,"../interfaces/web/chat/chat.js"),"utf8");
const code=source.slice(source.indexOf("const IMAGE_TYPES="),source.indexOf('$("attach").addEventListener'));
class Node {
 constructor(tag="div"){this.tag=tag;this.children=[];this.isConnected=true;this.classList={remove(){}};this.textContent="";this.listeners={}}
 append(...nodes){for(const node of nodes){node.parent=this;this.children.push(node)}}
 replaceChildren(...nodes){this.children=[];this.append(...nodes)}
 querySelector(tag){for(const child of this.children){if(child.tag===tag)return child;const n=child.querySelector(tag);if(n)return n}return null}
 replaceWith(node){if(this.parent){const i=this.parent.children.indexOf(this);this.parent.children[i]=node;node.parent=this.parent}}
 remove(){this.isConnected=false;if(this.parent)this.parent.children=this.parent.children.filter(x=>x!==this)}
 addEventListener(event,fn){this.listeners[event]=fn}
 setAttribute(){}
 click(){this.clicked=true}
}
function setup(){
 const elements=new Map(),urls=new Set(),revoked=[];
 const $=id=>{if(!elements.has(id))elements.set(id,new Node());return elements.get(id)};
 let i=0;
 const ctx=vm.createContext({$,el:(tag,cl,text)=>Object.assign(new Node(tag),{className:cl,textContent:text||""}),
  token:"fixture",busy:false,focusedHistory:false,sid:"archive",composer:new Node("form"),
  Blob,File,DataView,Uint8Array,AbortController,DOMException,URL:{createObjectURL(){const u="blob:"+ ++i;urls.add(u);return u},revokeObjectURL(u){urls.delete(u);revoked.push(u)}},setTimeout,
  document:{body:new Node("body")},console});
 vm.runInContext(code,ctx);
 const run=(expr)=>vm.runInContext(expr,ctx);
 return {ctx,run,$,urls,revoked};
}
function png(w,h){const b=new Uint8Array(24);b.set([137,80,78,71,13,10,26,10]);b.set([73,72,68,82],12);const d=new DataView(b.buffer);d.setUint32(16,w);d.setUint32(20,h);return b}
test("canonical MIME, file name and size limits",()=>{
 const {run,ctx}=setup();
 ctx.f=new File(["x"],"sample.XLSX",{type:""});
 assert.equal(run("fileMeta(f).mime"),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
 ctx.f=new File(["x"],"sample.exe");
 assert.throws(()=>run("fileMeta(f)"),/non supportato/);
 ctx.f=new File(["x"],"a\u202eb.png");
 assert.throws(()=>run("fileMeta(f)"),/Nome/);
 ctx.f=new File([new Uint8Array(4*1024*1024+1)],"big.jpg");
 assert.throws(()=>run("fileMeta(f)"),/4 MiB/);
 ctx.f=new File([new Uint8Array(10*1024*1024+1)],"big.pdf");
 assert.throws(()=>run("fileMeta(f)"),/10 MiB/);
});
test("image header dimensions and MIME mismatch",()=>{
 const {run,ctx}=setup();ctx.b=png(1024,768);
 assert.equal(JSON.stringify(run('previewDimensions(b,"image/png")')),"[1024,768]");
 assert.equal(run('previewDimensions(b,"image/webp")'),null);
 ctx.b=Uint8Array.from([255,216,255,192,0,11,8,1,44,2,88,1,1,17,0]);
 assert.equal(JSON.stringify(run('previewDimensions(b,"image/jpeg")')),"[600,300]");
});
test("one pending file, removal, oversized preview and navigation cleanup",async()=>{
 const {run,ctx,$,urls}=setup();
 ctx.file=new File([png(400,200)],"sample.png");
 run("selectFiles([file])");
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(urls.size,1);
 assert.equal(run("pendingAttachment.meta.name"),"sample.png");
 ctx.other=new File(["x"],"second.txt");
 run("selectFiles([other])");
 assert.match($("attachment-error").textContent,/Rimuovi/);
 run("clearAttachmentView()");
 assert.equal(urls.size,0);
 assert.equal(run("pendingAttachment"),null);
 ctx.file=new File([png(9000,9000)],"oversized.png");
 run("selectFiles([file])");
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(urls.size,0);
 assert.match($("attachment-error").textContent,/Anteprima non disponibile/);
 run("clearPending()");
 ctx.busy=true;
 run("selectFiles([other])");
 assert.equal(run("pendingAttachment"),null);
});
test("normalized archive preview is retrieved, checked and revoked",async()=>{
 const {run,ctx,urls}=setup();
 ctx.meta={name:"sample.webp",mime:"image/png",bytes:3,id:"attachment"};
 ctx.card=new Node();ctx.feedback=new Node();ctx.button=new Node("button");
 let body;
 ctx.fetch=async(url,options)=>{body=JSON.parse(options.body);assert.equal(url,"/api/attachment");assert.equal(options.headers["X-Yuki-Token"],"fixture");return {ok:true,headers:new Map([["Content-Type","image/png"]]),blob:async()=>new Blob(["abc"],{type:"image/png"})}};
 await run('archiveAction("archive",meta,card,feedback,button,true)');
 assert.equal(body.session,"archive");assert.equal(body.attachment,"attachment");
 assert.equal(urls.size,1);assert.equal(ctx.button.textContent,"Nascondi immagine");
 assert.equal(run("downloadName(meta)"),"sample.png");
 await run('archiveAction("archive",meta,card,feedback,button,true)');
 assert.equal(urls.size,0);
 ctx.fetch=async()=>({ok:true,headers:new Map([["Content-Type","text/html"]])});
 await run('archiveAction("archive",meta,card,feedback,button,true)');
 assert.match(ctx.feedback.textContent,/Tipo/);
 assert.equal(urls.size,0);
});

// Exercise the complete client, including bootstrap, NDJSON parser and send()
// with a minimal DOM + HTTP stubs. The HTTP server is tested separately in Python.
function fullClient(reject=false){
 const elements=new Map(),requests=[];
 class Dom extends Node{
  constructor(tag){super(tag);this.dataset={};this.value="";this.checked=false;this.hidden=false;this.disabled=false;this.className="";this.classList={remove(){},add(){},toggle(){},contains:c=>this.className.split(" ").includes(c)}}
  get parentElement(){return this.parent}
  querySelector(q){return this.querySelectorAll(q)[0]||null}
  querySelectorAll(q){
   const out=[];for(const child of this.children){
    if(q.startsWith(".")?child.className?.split(" ").includes(q.slice(1)):child.tag===q)out.push(child);
    if(child.querySelectorAll)out.push(...child.querySelectorAll(q))
   }return out
  }
  focus(){}
 }
 const $=id=>{if(!elements.has(id))elements.set(id,new Dom("div"));return elements.get(id)};
 const parent=new Dom("label");parent.append($("reasoning"),new Dom("small"));
 $("temporary").checked=true;$("profile").value="balanced";$("voice").value="silenziosa";
 const document={getElementById:$,createElement:t=>new Dom(t),createTextNode:t=>Object.assign(new Dom("#text"),{textContent:t}),querySelectorAll:()=>[],addEventListener(){},body:new Dom("body")};
 class Reader{
  readAsDataURL(file){file.arrayBuffer().then(buf=>{if(!this.aborted){this.result="data:application/octet-stream;base64,"+Buffer.from(buf).toString("base64");this.onload()}})}
  abort(){this.aborted=true;this.onabort()}
 }
 const fetch=async(url,opt)=>{
  if(url==="/api/bootstrap")return {ok:true,json:async()=>({token:"t",sessions:[],model:"Qwen"})};
  if(url==="/api/sessions")return {ok:true,json:async()=>[]};
  assert.equal(url,"/api/send");const body=JSON.parse(opt.body);requests.push(body);
  if(reject)return {ok:false,status:400,json:async()=>({error:"File non valido"})};
  const ev=[{type:"session",id:body.temporary?null:"sid",route:"qwen",
      ...(!body.temporary?{attachments:[{id:"aid",name:"test.txt",mime:"text/plain",bytes:3,width:0,height:0}]}:{})},
    {type:"delta",text:"OK"},{type:"metrics",elapsed:1,first:.5,state:"complete"},{type:"done",state:"complete"}];
  return {ok:true,body:new ReadableStream({start(c){c.enqueue(new TextEncoder().encode(ev.map(x=>JSON.stringify(x)).join("\n")+"\n"));c.close()}})}
 };
 const ctx=vm.createContext({document,fetch,File,Blob,FileReader:Reader,AbortController,DOMException,URL,crypto,TextDecoder,TextEncoder,ReadableStream,Uint8Array,DataView,setTimeout,clearTimeout,window:{addEventListener(){}},console});
 vm.runInContext(source,ctx);
 return {ctx,run:expr=>vm.runInContext(expr,ctx),$,requests};
}
test("full client: attachment-only send and no implicit resend",async()=>{
 const {run,ctx,$,requests}=fullClient();
 await new Promise(resolve=>setImmediate(resolve));
 ctx.file=new File(["abc"],"test.txt");
 run("selectFiles([file])");
 await run("send()");
 assert.equal(requests[0].message,"Analizza il documento allegato.");
 assert.equal(requests[0].attachments[0].data,"YWJj");
 assert.equal(requests[0].temporary,true);
 assert.equal(run("pendingAttachment"),null);
 $("message").value="Seguito";
 await run("send()");
 assert.equal(requests[1].attachments.length,0);
 assert.equal(requests[1].history[0][0],"Analizza il documento allegato.");
});
test("full client: archival metadata creates download card, HTTP 400 restores draft",async()=>{
 const x=fullClient();await new Promise(resolve=>setImmediate(resolve));
 x.$("temporary").checked=false;x.run("updateSettings();reset()");
 x.ctx.file=new File(["abc"],"test.txt");x.run("selectFiles([file])");await x.run("send()");
 assert.equal(x.requests[0].temporary,false);
 assert.equal(x.run("sid"),"sid");
 assert.equal(x.$("thread").querySelectorAll(".attachment-actions").length,1);
 const y=fullClient(true);await new Promise(resolve=>setImmediate(resolve));
 y.ctx.file=new File(["abc"],"test.txt");y.run("selectFiles([file])");
 y.$("message").value="Bozza";await y.run("send()");
 assert.equal(y.$("message").value,"Bozza");
 assert.equal(y.run("pendingAttachment.meta.name"),"test.txt");
 assert.equal(y.$("attachment-error").textContent,"File non valido");
 assert.equal(y.$("thread").querySelectorAll(".message").length,0);
});
function mockRecorder(x){
 class Recorder{
  static checkSupport(){return {supported:true,hasAudioWorklet:true}}
  constructor(options){this.options=options;this.disposed=false}
  async start(){this.options.onStateChange("recording","requesting_permission")}
  async stop(){return {wavBlob:new Blob([new Uint8Array(10000)],{type:"audio/wav"})}}
  async dispose(){this.disposed=true}
 }
 x.ctx.window.installVoiceRecorder(Recorder);
}
test("dictation appends draft, locks navigation, never sends and can repeat",async()=>{
 const x=fullClient();await new Promise(r=>setImmediate(r));mockRecorder(x);
 let uploads=0;x.ctx.fetch=async(url,opt)=>{assert.equal(url,"/api/transcribe");assert.equal(opt.headers["Content-Type"],"audio/wav");assert.equal(opt.headers["X-Yuki-Token"],"t");assert.equal(opt.body.size,10000);uploads++;return {ok:true,json:async()=>({text:"dettato"})}};
 x.$("message").value="Bozza";await x.run("startVoice()");
 assert.equal(x.$("new").disabled,true);assert.equal(x.$("stop").hidden,true);
 await x.run("finishVoice()");assert.equal(x.$("message").value,"Bozza dettato");assert.equal(x.requests.length,0);
 await x.run("startVoice()");await x.run("finishVoice()");assert.equal(uploads,2);assert.equal(x.$("message").value,"Bozza dettato dettato");
});
test("cancellation invalidates in-flight transcription, even if a new job starts",async()=>{
 const x=fullClient();await new Promise(r=>setImmediate(r));mockRecorder(x);
 let resolve; x.ctx.fetch=()=>new Promise(r=>resolve=r);
 x.$("message").value="Bozza";await x.run("startVoice()");const pending=x.run("finishVoice()");
 await new Promise(r=>setImmediate(r));x.run("cancelVoice()");await x.run("startVoice()");
 resolve({ok:true,json:async()=>({text:"vecchio"})});await pending;
 assert.equal(x.$("message").value,"Bozza");assert.equal(x.run("voiceJob.phase"),"recording");
 x.run("cancelVoice()");assert.equal(x.$("new").disabled,false);
});
test("automatic end goes through local transcription; OCR defaults to Japanese and preserves draft",async()=>{
 const x=fullClient();await new Promise(r=>setImmediate(r));mockRecorder(x);
 x.ctx.fetch=async()=>({ok:true,json:async()=>({text:"test"})});
 await x.run("startVoice()");x.run("voiceJob.recorder.options.onMaxDuration()");
 await new Promise(r=>setImmediate(r));assert.equal(x.$("message").value,"test");
 x.ctx.file=new File(["abc"],"test.txt");x.run("selectFiles([file])");
 x.$("ocr-language").value="ja";x.run("prepareOCR()");assert.equal(x.$("message").value,"test");
 x.$("message").value="";x.run("prepareOCR()");assert.equal(x.$("message").value,"/ocr ja");
 x.$("ocr-language").value="en";x.run("prepareOCR()");assert.equal(x.$("message").value,"/ocr en");
 assert.equal(x.requests.length,0);
});
