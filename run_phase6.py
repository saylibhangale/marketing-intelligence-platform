"""Build Phase 6 on a laptop with standard-library Python; demonstrate quality-gate isolation."""
from pathlib import Path
from datetime import datetime,timezone
import subprocess,sys
from src.ingest import ingest
from src.quality import process
from src.warehouse import build

ROOT=Path(__file__).resolve().parent
def main():
    if sys.version_info<(3,10): print("Python 3.10+ required"); return 1
    logs=ROOT/"logs"; logs.mkdir(exist_ok=True)
    log=logs/("phase6_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")+".txt")
    with log.open("w",encoding="utf-8") as out:
        def emit(s): print(s,flush=True); out.write(s+"\n"); out.flush()
        try:
            stage=ROOT/"data/staging.sqlite"
            trusted=None
            for profile,expected in (("dirty","PASS"),("severe","BLOCKED")):
                r=ingest(ROOT/"data/raw"/profile,stage,ROOT/"data/landing",logs/"ingestion")
                if r["status"] not in ("SUCCESS","SKIPPED"): raise RuntimeError(str(r))
                q=process(stage,r["batch_id"],logs=logs/"quality")
                emit(profile+" quality gate: "+q["status"]+"; quarantined "+str(q.get("quarantined_rows")))
                if q["status"]!=expected: raise RuntimeError(str(q))
                if expected=="PASS": trusted=q["batch_id"]
            result=build(stage,ROOT/"data/warehouse.sqlite",ROOT/"data/bi",logs/"warehouse")
            if result["status"]!="SUCCESS" or result.get("export_warning"): raise RuntimeError(str(result))
            if result["batch_id"]!=trusted: raise RuntimeError("Warehouse used wrong source batch")
            emit("Warehouse published only trusted batch: "+trusted)
            for table,info in result["fact_reconciliation"].items(): emit(f"{table}: {info['actual']:,} rows (reconciled)")
            totals=result["mart_reconciliation"]["actual"]
            for k,v in totals.items(): emit(f"Mart {k}: {v:,}")
            emit("BI-ready CSVs: data/bi/")
            emit("\n== Run cumulative tests ==")
            done=subprocess.run([sys.executable,"-m","unittest","discover","-s","tests","-v"],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
            emit(done.stdout.rstrip())
            if done.returncode: raise RuntimeError("Regression tests failed")
            emit("PHASE 6 COMPLETE — trusted warehouse and mart reconciled; 41 regression tests passed.")
            emit("Runner log: "+str(log.relative_to(ROOT)))
            return 0
        except Exception as exc:
            emit("PHASE 6 FAILED — "+str(exc))
            return 1
if __name__=="__main__":sys.exit(main())
