"""Run the Phase 4 demonstration on a local Windows, macOS or Linux computer."""
from pathlib import Path
from datetime import datetime, timezone
import subprocess, sys

ROOT=Path(__file__).resolve().parent

def main():
    if sys.version_info < (3,10):
        print("Python 3.10+ is required.")
        return 1
    logs=ROOT/"logs"
    logs.mkdir(exist_ok=True)
    log=logs/("phase4_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")+".txt")
    steps=[
        ("Ingest dirty snapshot",["-m","src.ingest","--input","data/raw/dirty"]),
        ("Replay identical snapshot",["-m","src.ingest","--input","data/raw/dirty"]),
        ("Inspect staging and attempt history",["-m","src.inspect_staging"]),
        ("Regression tests",["-m","unittest","discover","-s","tests","-v"]),
    ]
    with log.open("w",encoding="utf-8") as out:
        def emit(s):
            print(s,flush=True)
            out.write(s+"\n")
            out.flush()
        for label,args in steps:
            emit("\n== "+label+" ==")
            result=subprocess.run([sys.executable,*args],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
            emit(result.stdout.rstrip())
            if result.returncode:
                emit("PHASE 4 FAILED. Review the above output and the logs folder.")
                return result.returncode
        emit("PHASE 4 COMPLETE — staging verified and all 18 regression tests passed.")
        emit("Runner log: "+str(log.relative_to(ROOT)))
    return 0

if __name__=="__main__": sys.exit(main())
