"""Local games administration. Run with Yuki and DB Browser closed for writes."""
import argparse,json,sys
from pathlib import Path
import agents.games_db as games

def main():
    p=argparse.ArgumentParser(description="Yuki Games 0.7.0 - preparazione archivio")
    p.add_argument("--root",type=Path,default=games.DEFAULT_ROOT,help="Directory giochi; default data/games nel progetto")
    sub=p.add_subparsers(dest="action",required=True)
    for name in ("preview","import"):
        q=sub.add_parser(name);q.add_argument("csv",type=Path)
    sub.add_parser("verify");sub.add_parser("stats")
    q=sub.add_parser("search");q.add_argument("query");q.add_argument("--mode",choices=("exact","partial","code","id"),default="exact");q.add_argument("--platform");q.add_argument("--family");q.add_argument("--limit",type=int,default=20);q.add_argument("--offset",type=int,default=0)
    q=sub.add_parser("export-original");q.add_argument("out",type=Path);q.add_argument("--batch",type=int,default=1)
    q=sub.add_parser("export");q.add_argument("out",type=Path);q.add_argument("--include-archived",action="store_true")
    q=sub.add_parser("backup");q.add_argument("out",type=Path)
    q=sub.add_parser("restore");q.add_argument("archive",type=Path);q.add_argument("destination",type=Path)
    a=p.parse_args()
    try:
        if a.action=="preview":res=games.preview(a.root,a.csv)
        elif a.action=="import":res=games.initial_import(a.root,a.csv)
        elif a.action=="verify":res=games.verify(a.root)
        elif a.action=="stats":res=games.stats(a.root)
        elif a.action=="search":res=games.search(a.root,a.query,a.mode,a.platform,a.family,a.limit,a.offset)
        elif a.action=="export-original":games.export_original(a.root,a.out,a.batch);res={"exported":str(a.out)}
        elif a.action=="export":games.export_catalog(a.root,a.out,a.include_archived);res={"exported":str(a.out)}
        elif a.action=="backup":res=games.backup(a.root,a.out)
        elif a.action=="restore":res=games.restore(a.archive,a.destination)
        print(json.dumps(res,ensure_ascii=False,indent=2))
    except (OSError,ValueError,RuntimeError,KeyError,UnicodeError,games.sqlite3.Error,games.zipfile.BadZipFile,games.csv.Error) as e:
        print("Errore:",e,file=sys.stderr);return 1
    return 0
if __name__=="__main__":sys.exit(main())
