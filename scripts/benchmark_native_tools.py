"""Replay the private 40-case JSONL Tool Calling report with the integrated P0 path.
No DB writes. Run from repo: python scripts/benchmark_native_tools.py --reference PATH
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode=True
from agents import games_query as g, games_db as db, games_tool as gt
from interfaces.voice import stream_yuki

def old_args(case):
    a=case["args"];name=case["tool"]
    if name is None: return None
    if name=="games_preview_add": return {"action":"change"}
    result={"action":"count" if name=="games_count" else "search"}
    for old,new in (("title","title"),("title_contains","contains"),("code","code"),("franchise","franchise")):
        if old in a: result.update(query=a[old],match=new)
    for k in ("platform","genre","language","fields","limit"):
        if k in a: result[k]=a[k]
    return result

def canon(a):
    a=dict(a)
    if a.get("action")=="change": return {"action":"change"}
    if "query" in a: a.setdefault("match","title")
    if a.get("match")=="title":
        a["query"]=db.title_tokens(db.norm_title(re.sub(r"\s*\(no box\)\s*$","",a["query"],flags=re.I)))
    elif "query" in a: a["query"]=db.norm(a["query"])
    if "platform" in a:
        f=gt.platform_filter(a["platform"])
        # Exact label aliases normalized to public IDs.
        a["platform"]=f.get("family") or db.PLATFORMS.get(f.get("platform"),(db.ALIASES.get(f.get("platform")),None))[0]
    if "genre" in a: a["genre"]=gt.GENRES.get(db.norm(a["genre"]),db.norm(a["genre"]))
    if "language" in a: a["language"]=sorted(g.language_codes(a["language"]))
    if "fields" in a:a["fields"]=sorted(a["fields"])
    if a.get("page")==1:a.pop("page")
    if a.get("limit")==20:a.pop("limit")
    return a

def equivalent(expected,actual):
    l,r=canon(expected),canon(actual)
    if l.get("match")==r.get("match")=="title" and l.get("query")!=r.get("query"):
        if db._spacing_equivalent(l["query"],r["query"]): r["query"]=l["query"]
    return l==r

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reference",required=True,type=Path)
    p.add_argument("--limit",type=int,default=40,choices=range(1,41),metavar="1..40")
    p.add_argument("--output",type=Path,default=Path.home()/"Yukikoe-workspace"/("benchmark_native_p0_"+time.strftime("%Y%m%d-%H%M%S")+".jsonl"))
    args=p.parse_args()
    ref=[json.loads(line) for line in args.reference.read_text().splitlines() if line.strip()]
    cases=[x for x in ref if "question" in x and "id" in x]
    if len(cases)!=40: p.error("Riferimento non contiene le 40 domande originali")
    games=gt.GamesTool()
    snap=games.snapshot()
    if snap.status!="ready" or ref[0].get("revision")!=snap.revision or ref[0].get("owned")!=db.stats(games.root)["owned"]:
        p.error("Catalogo/review diverso dal benchmark originale: confronto non valido")
    out=args.output.expanduser().resolve()
    repo=Path(__file__).resolve().parents[1]
    if repo in out.parents or out.suffix!=".jsonl": p.error("Report .jsonl fuori dal repository")
    out.parent.mkdir(parents=True,exist_ok=True)
    stats=Counter()
    with out.open("x",encoding="utf-8") as file:
        for case in cases[:args.limit]:
            r=g.registry(games); captured={}
            dispatch=r.dispatch
            def wrapped(calls):
                name,res=dispatch(calls)
                captured.update(name=name,ok=res.ok)
                if name=="games_query":
                    captured["args"]=json.loads(calls[0]["function"]["arguments"])
                return name,res
            r.dispatch=wrapped
            rec={"id":case["id"],"question":case["question"]}
            info={};start=time.perf_counter()
            try:
                answer="".join(stream_yuki(case["question"],info=info,tool_registry=r))
                rec.update(answer=answer,tool=captured,usage=info.get("usage"))
                expected=old_args(case)
                if expected is None: passed=not captured and bool(answer.strip())
                else:
                    actual=captured.get("args")
                    passed=bool(actual) and equivalent(expected,actual)
                    if actual and expected["action"]=="change":
                        passed=passed and captured.get("ok") is False
                    elif actual and captured.get("ok"):
                        # Use actual IDs and expected approved fields from the first report;
                        # compare full result even when the response is paginated.
                        rows,mode,uncertain,snap,_=g.records(games,actual)
                        ref_result=case["expected"]
                        rec["expected_ids"]=ref_result["ids"]
                        rec["actual_ids"]=[x["id"] for x in rows]
                        rec["result_ok"]=rec["expected_ids"]==rec["actual_ids"] and bool(ref_result["confirmed"])== (not uncertain and (bool(rows) or actual.get("match","title")!="title" or not actual.get("query")))
                        passed=passed and rec["result_ok"]
                        for ref_row in ref_result.get("records",[]):
                            row=next((x for x in rows if x["id"]==ref_row["id"]),None)
                            for key,value in ref_row.get("fields",{}).items():
                                if row is None or value["value"] is not None and not g.field(row,key,snap).startswith(str(value["value"])):
                                    passed=False
                    else: passed=False
                rec["status"]="PASS" if passed else "FAIL"
            except Exception as exc:
                rec.update(status="ERROR",error=str(exc))
            rec["seconds"]=round(time.perf_counter()-start,3)
            stats[rec["status"]]+=1
            file.write(json.dumps(rec,ensure_ascii=False)+"\n");file.flush()
            print(f'[{rec["id"]:02}/40] {rec["status"]} {rec["seconds"]:.2f}s — {case["question"]}',flush=True)
        file.write(json.dumps({"type":"summary",**stats},ensure_ascii=False)+"\n")
    print(dict(stats));print("Report:",out)

if __name__=="__main__":main()
