"""Create a report from a freshly verified dirty/severe portfolio demo and run regression tests."""
from pathlib import Path
from datetime import datetime,timezone
import subprocess,sys,webbrowser
from src.ingest import ingest
from src.quality import process
from src.warehouse import build
from src.reporting import export
ROOT=Path(__file__).resolve().parent
def main():
    if sys.version_info<(3,10):print("Python 3.10+ required.");return 1
    logs=ROOT/"logs";logs.mkdir(exist_ok=True)
    log=logs/("phase7_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")+".txt")
    with log.open("w",encoding="utf-8") as out:
        def emit(s): print(s,flush=True);out.write(s+"\n");out.flush()
        try:
            stage=ROOT/"data/staging.sqlite";wh=ROOT/"data/warehouse.sqlite"
            trusted=None
            for profile,expected in (("dirty","PASS"),("severe","BLOCKED")):
                inr=ingest(ROOT/"data/raw"/profile,stage,ROOT/"data/landing",logs/"ingestion")
                if inr["status"] not in ("SUCCESS","SKIPPED"):raise RuntimeError(str(inr))
                q=process(stage,inr["batch_id"],logs=logs/"quality")
                emit(f"{profile}: {q['status']}")
                if q["status"]!=expected:raise RuntimeError(str(q))
                if expected=="PASS":trusted=q["batch_id"]
            w=build(stage,wh,ROOT/"data/bi",logs/"warehouse")
            if w["status"]!="SUCCESS" or w["batch_id"]!=trusted or w.get("export_warning"):raise RuntimeError(str(w))
            r=export(wh,stage,ROOT/"data/report")
            emit("Campaign days: "+str(r["campaign_days"]))
            emit("Report: data/report/Marketing_Intelligence_Dashboard.html")
            emit("Power BI CSVs: data/report/")
            emit("\n== Run regression tests ==")
            done=subprocess.run([sys.executable,"-m","unittest","discover","-s","tests","-v"],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
            emit(done.stdout.rstrip())
            if done.returncode:raise RuntimeError("tests failed")
            emit("PHASE 7 REPORT EXPORT COMPLETE — all cumulative regression tests passed.")
            emit("Native Power BI Desktop assembly remains a separate manual step; see powerbi/BUILD_IN_POWER_BI.md.")
            emit("Runner log: "+str(log.relative_to(ROOT)))
            return 0
        except Exception as exc:emit("PHASE 7 FAILED — "+str(exc));return 1
if __name__=="__main__":sys.exit(main())
