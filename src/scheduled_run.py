"""One scheduled Phase 9 batch, followed by an independent health check."""
from __future__ import annotations
import argparse
import json
import sys
from .orchestrate import ROOT, EXIT_CODES, run_pipeline
from .monitor import HEALTH_EXIT, monitor


def execute(source="data/raw/dirty",workspace=ROOT,threshold=.02,max_age_hours=30,max_run_minutes=60):
    # Monitor even blocked/failed pipeline attempts. Return the original
    # pipeline code if that run failed, so Task Scheduler records the reason.
    result=run_pipeline(source,workspace,threshold)
    try:
        health=monitor(workspace,max_age_hours,max_run_minutes)
    except (OSError,ValueError) as exc:
        health={"status":"CRITICAL","error":f"Monitor failed: {exc}"}
    pipeline_code=EXIT_CODES.get(result["status"],1)
    health_code=HEALTH_EXIT.get(health["status"],1)
    return {"pipeline":result,"monitor":health,"exit_code":pipeline_code or health_code}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",default="data/raw/dirty")
    p.add_argument("--workspace",default=str(ROOT))
    p.add_argument("--threshold",type=float,default=.02)
    p.add_argument("--max-age-hours",type=float,default=30)
    p.add_argument("--max-run-minutes",type=float,default=60)
    a=p.parse_args()
    result=execute(a.source,a.workspace,a.threshold,a.max_age_hours,a.max_run_minutes)
    print(json.dumps({"pipeline_status":result["pipeline"]["status"],
                      "run_id":result["pipeline"]["run_id"],
                      "audit_path":result["pipeline"]["audit_path"],
                      "monitor_status":result["monitor"]["status"],
                      "monitor_error":result["monitor"].get("error"),
                      "exit_code":result["exit_code"]},indent=2))
    return result["exit_code"]


if __name__=="__main__":
    sys.exit(main())
