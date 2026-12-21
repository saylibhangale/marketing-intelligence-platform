"""Phase 9 demonstration: healthy, blocked, deduplicated alert, recovered, stale SLA."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
import subprocess
import sys
from src.scheduled_run import execute
from src.monitor import assess, monitor, parse_time
from src.orchestrate import file_hash

ROOT=Path(__file__).resolve().parent


def main():
    if sys.version_info<(3,10):
        print("Python 3.10+ is required.")
        return 1
    logs=ROOT/"logs"
    logs.mkdir(exist_ok=True)
    log=logs/("phase9_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")+".txt")
    with log.open("w",encoding="utf-8") as out:
        def emit(s):
            print(s,flush=True)
            out.write(str(s)+"\n")
            out.flush()
        try:
            emit("== Phase 9 scheduled-run and watchdog demonstration ==")
            good=execute("data/raw/dirty",ROOT)
            if good["exit_code"]!=0 or good["monitor"]["status"]!="HEALTHY":
                raise RuntimeError("Healthy run failed: "+str(good["monitor"]))
            current=Path(good["pipeline"]["current_dashboard"]);digest=file_hash(current)
            emit("Normal run: SUCCESS | Monitor: HEALTHY | Artifact integrity verified.")
            bad=execute("data/raw/severe",ROOT)
            if bad["pipeline"]["status"]!="BLOCKED" or bad["monitor"]["status"]!="CRITICAL" or file_hash(current)!=digest:
                raise RuntimeError("Blocked batch did not preserve dashboard and raise health incident.")
            emit("Severe input: BLOCKED | Monitor: CRITICAL | Last-good dashboard unchanged.")
            event=bad["monitor"].get("incident_event")
            if event:emit("Local incident: "+event)
            again=monitor(ROOT)
            if again["status"]!="CRITICAL" or "incident_event" in again:
                raise RuntimeError("Repeated monitor check did not deduplicate incident.")
            emit("Repeated watchdog check: same incident, no duplicate event.")
            recovery=execute("data/raw/dirty",ROOT)
            if recovery["exit_code"]!=0 or recovery["monitor"]["status"]!="HEALTHY":
                raise RuntimeError("Recovery did not restore healthy state.")
            emit("Recovery: SUCCESS | Monitor: HEALTHY.")
            released_at=parse_time(recovery["monitor"]["release"]["published_at"])
            delayed=assess(ROOT,at=released_at+timedelta(hours=31))
            if delayed["status"]!="CRITICAL" or not any(x["code"]=="STALE_RELEASE" for x in delayed["issues"]):
                raise RuntimeError("Missed-run freshness test failed.")
            emit("Simulated 31-hour missed refresh: STALE_RELEASE flagged; real monitor remains HEALTHY.")
            emit("Operations monitor: data/monitoring/Pipeline_Monitor.html")
            emit("Marketing dashboard: data/automation/Current_Dashboard.html")
            emit("\n== Run all regression tests ==")
            done=subprocess.run([sys.executable,"-m","unittest","discover","-s","tests","-v"],cwd=ROOT,
                                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
            emit(done.stdout.rstrip())
            if done.returncode:
                raise RuntimeError("Regression tests failed")
            emit("PHASE 9 COMPLETE - scheduler command, integrity, freshness, incidents and recovery verified.")
            emit("Register the Windows tasks separately if you want unattended daily/hourly runs.")
            emit("Runner log: "+str(log.relative_to(ROOT)))
            return 0
        except Exception as exc:
            emit("PHASE 9 FAILED - "+str(exc))
            return 1


if __name__=="__main__":
    sys.exit(main())
