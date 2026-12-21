"""Run clean, dirty, severe quality demonstrations and cumulative regression tests."""
from datetime import datetime, timezone
from pathlib import Path
import json, subprocess, sys
from src.ingest import ingest
from src.quality import process

ROOT=Path(__file__).resolve().parent
def main():
    if sys.version_info<(3,10):
        print("Python 3.10+ required.")
        return 1
    logs=ROOT/"logs"; logs.mkdir(exist_ok=True)
    path=logs/("phase5_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")+".txt")
    db=ROOT/"data/staging.sqlite"
    last_good=None
    with path.open("w",encoding="utf-8") as out:
        def emit(s):
            print(s,flush=True); out.write(s+"\n"); out.flush()
        try:
            for profile,expected in (("clean","PASS"),("dirty","PASS"),("severe","BLOCKED")):
                emit("\n== "+profile.upper()+" SNAPSHOT ==")
                ing=ingest(ROOT/"data/raw"/profile,db,ROOT/"data/landing",logs/"ingestion")
                if ing["status"] not in ("SUCCESS","SKIPPED"): raise RuntimeError(str(ing))
                emit("Ingestion: "+ing["status"])
                r=process(db,ing["batch_id"],.02,logs/"quality")
                emit("Quality gate: "+r["status"])
                for name,c in r.get("reconciliation",{}).items():
                    emit(f"{name}: raw={c['raw']:,}, accepted={c['accepted']:,}, quarantined={c['quarantined']:,}, rejection rate={c['reject_rate']:.3%}, published this run={c.get('published_rows',0):,}")
                emit("Current published batch: "+str(r.get("current_published_batch")))
                emit("Audit JSON: logs/quality/"+r["run_id"]+".json")
                emit("Quarantine CSV: logs/quality/"+r["run_id"]+"_quarantine.csv")
                if r["status"]!=expected: raise RuntimeError("Unexpected quality status: "+str(r))
                if expected=="PASS": last_good=r["batch_id"]
                elif r["current_published_batch"]!=last_good: raise RuntimeError("Blocked batch changed the trusted publication")
            emit("\n== Regression tests ==")
            result=subprocess.run([sys.executable,"-m","unittest","discover","-s","tests","-v"],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
            emit(result.stdout.rstrip())
            if result.returncode: raise RuntimeError("Regression tests failed.")
            emit("PHASE 5 COMPLETE — clean/dirty passed, severe correctly blocked, and all 30 regression tests passed.")
            emit("Runner log: "+str(path.relative_to(ROOT)))
            return 0
        except Exception as exc:
            emit("PHASE 5 FAILED — "+str(exc))
            return 1
if __name__=="__main__": sys.exit(main())
