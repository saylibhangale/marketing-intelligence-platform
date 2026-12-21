"""One-command Phase 3 runner: generate missing fixtures, verify them, and test."""
from datetime import datetime, timezone
from pathlib import Path
import json
import platform
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
LOGS=ROOT/"logs"

def main():
    if sys.version_info < (3,10):
        print("Python 3.10 or newer is required.")
        return 1
    LOGS.mkdir(exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    log=LOGS/f"phase3_{stamp}.txt"
    result=LOGS/f"phase3_{stamp}.json"
    summary={"status":"RUNNING","started_utc":datetime.now(timezone.utc).isoformat(),"platform":platform.system(),"python_version":platform.python_version(),"steps":[]}
    def report(line):
        print(line,flush=True)
        with log.open("a",encoding="utf-8") as out:
            out.write(line+"\n")
    def call(label,args):
        report("\n== "+label+" ==")
        cmd=[sys.executable,*args]
        done=subprocess.run(cmd,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
        report(done.stdout.rstrip())
        summary["steps"].append({"name":label,"exit_code":done.returncode})
        if done.returncode:
            raise RuntimeError(label+" failed; inspect the output above")
    try:
        for profile in ("clean","dirty","severe"):
            location=ROOT/"data"/"raw"/profile
            relative=location.relative_to(ROOT).as_posix()
            if not (location/"manifest.json").exists():
                call("Generate "+profile+" snapshot",["-m","src.generate_data","--profile",profile,"--output",relative])
            else:
                report("Using existing "+profile+" snapshot; no files overwritten.")
            call("Verify "+profile+" snapshot",["-m","src.verify_snapshot","--input",relative])
            manifest=json.loads((location/"manifest.json").read_text(encoding="utf-8"))
            if manifest["fixture_profile"]!=profile:
                raise RuntimeError("Snapshot profile mismatch: "+profile)
        call("Run automated tests",["-m","unittest","discover","-s","tests","-v"])
        summary["status"]="PASS"
        report("\nPHASE 3 COMPLETE — snapshots verified and automated tests passed.")
    except Exception as exc:
        summary["status"]="FAIL"
        summary["error"]=str(exc)
        report("\nPHASE 3 FAILED — "+str(exc))
    summary["finished_utc"]=datetime.now(timezone.utc).isoformat()
    result.write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    report("Log: "+str(log.relative_to(ROOT)))
    report("Summary: "+str(result.relative_to(ROOT)))
    return 0 if summary["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
