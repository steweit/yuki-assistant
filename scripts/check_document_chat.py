"""Integration smoke test against an already-running Yukikoe Chat on this Mac."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import time
import urllib.request
import urllib.error
import uuid

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document",type=Path)
    parser.add_argument("--question",default="Riassumi il documento e indica tre informazioni verificabili nel testo.")
    parser.add_argument("--archive-test",action="store_true",
        help="Create one archived test conversation and verify attachment retrieval. Does not delete it.")
    parser.add_argument("--port",type=int,default=8766)
    args=parser.parse_args()
    base=f"http://127.0.0.1:{args.port}"
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    try:
        if not 1<=args.port<=65535 or not args.document.is_file() or args.document.stat().st_size>10*1024*1024:
            raise ValueError("Serve un documento locale fino a 10 MiB e una porta valida.")
        with args.document.open("rb") as f:data=f.read(10*1024*1024+1)
        if len(data)>10*1024*1024:raise ValueError("File troppo grande.")
        if args.document.suffix.lower() not in (".pdf",".docx",".xlsx",".csv",".txt",".text",".md",".markdown",".json"):
            raise ValueError("Formato documento non supportato.")
        mime="application/octet-stream"
        with opener.open(base+"/api/bootstrap",timeout=10) as r:boot=json.load(r)
        token=boot["token"]
        def post(path,obj,timeout=220):
            req=urllib.request.Request(base+path,data=json.dumps(obj).encode("utf-8"),
                headers={"Content-Type":"application/json","Origin":base,"X-Yuki-Token":token},method="POST")
            return opener.open(req,timeout=timeout)
        q=args.question
        print("Modalità:", "Archivio di prova (sarà conservato)" if args.archive_test else "Temporanea",flush=True)
        started=time.monotonic();sid=None;done=False;state=None;answer=[]
        with post("/api/send",{"message":q,"attachments":[{"name":args.document.name,"mime":mime,
                "data":base64.b64encode(data).decode("ascii")}],"request_id":str(uuid.uuid4()),
                "profile":"balanced","voice":"silenziosa","reasoning":False,"temporary":not args.archive_test}) as r:
            for line in r:
                event=json.loads(line)
                kind=event["type"]
                if kind=="session":
                    sid=event["id"];print("Route:",event["route"],"· Sessione:",sid,flush=True)
                    if event["route"]!="qwen":raise RuntimeError("Route non documentale.")
                elif kind=="status":print("\n"+event["text"],flush=True)
                elif kind=="delta":
                    answer.append(event["text"]);print(event["text"],end="",flush=True)
                elif kind=="metrics":print("\nMetriche:",event,flush=True)
                elif kind=="error":raise RuntimeError(event["text"])
                elif kind=="done":done=True;state=event["state"]
        print("\nTempo totale:",round(time.monotonic()-started,2),"s")
        if not done or state!="complete" or not "".join(answer).strip():
            raise RuntimeError("Test non concluso o risposta incompleta.")
        if args.archive_test:
            if not sid:raise RuntimeError("Sessione archivio mancante.")
            with opener.open(base+"/api/history?id="+sid,timeout=10) as r:history=json.load(r)
            meta=history["messages"][0]["attachments"][0]
            print("Metadati archiviati:",meta)
            with post("/api/attachment",{"session":sid,"attachment":meta["id"]},timeout=10) as r:
                received=r.read(10*1024*1024+1)
                if r.headers.get("Content-Type")!=meta["mime"]:raise RuntimeError("MIME incoerente.")
            if received!=data or len(received)!=meta["bytes"] or hashlib.sha256(received).hexdigest()!=meta["sha256"]:
                raise RuntimeError("Documento archiviato non coerente.")
            print("RECUPERO ALLEGATO: OK. Elimina la conversazione di prova dalla Chat quando hai finito.")
        elif sid:
            raise RuntimeError("La sessione temporanea non deve avere un ID.")
        print("COLLAUDO API OK — confronta la risposta con il documento originale.")
        return 0
    except urllib.error.HTTPError as e:
        print("HTTP",e.code)
        try:print(json.loads(e.read(4096)).get("error",""))
        except (ValueError,TypeError,AttributeError):pass
    except (OSError,ValueError,KeyError,RuntimeError) as e:
        print("ERRORE:",e)
    return 1

if __name__=="__main__":
    raise SystemExit(main())
