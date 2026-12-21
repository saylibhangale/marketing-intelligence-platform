"""Phase 8 demonstration: success, replay, blocked batch, regression tests."""
from pathlib import Path
from datetime import datetime, timezone
import subprocess
import sys
from src.orchestrate import run_pipeline, file_hash

ROOT = Path(__file__).resolve().parent


def main():
    if sys.version_info < (3, 10):
        print("Python 3.10+ is required.")
        return 1
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    log = logs / ("phase8_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".txt")
    with log.open("w", encoding="utf-8") as out:
        def emit(s):
            print(s, flush=True)
            out.write(str(s) + "\n")
            out.flush()
        try:
            emit("== Phase 8 automated pipeline demonstration ==")
            first = run_pipeline("data/raw/dirty", ROOT)
            if first["status"] != "SUCCESS":
                raise RuntimeError(str(first))
            emit(f"Trusted snapshot: {first['status']} | {first['campaign_days']} campaign-days | {first['totals']['leads']:,} leads")
            emit("Run audit: " + first["audit_path"])
            second = run_pipeline("data/raw/dirty", ROOT)
            if second["status"] != "SUCCESS" or second["steps"][0]["status"] != "SKIPPED" or first["totals"] != second["totals"]:
                raise RuntimeError("Replay did not preserve business totals: " + str(second))
            emit("Replay: SUCCESS — duplicate ingestion skipped; KPI totals unchanged.")
            current = Path(second["current_dashboard"])
            fingerprint = file_hash(current)
            blocked = run_pipeline("data/raw/severe", ROOT)
            if blocked["status"] != "BLOCKED" or blocked["published"] or file_hash(current) != fingerprint:
                raise RuntimeError("Quality-gate isolation test failed: " + str(blocked))
            emit("Severe snapshot: BLOCKED as expected; dashboard unchanged.")
            emit("Failure alert: logs/automation/alerts/" + blocked["run_id"] + ".json")
            emit("Current report: " + str(current.relative_to(ROOT)))
            emit("CSV and warehouse snapshot: " + str(Path(second["run_directory"]).relative_to(ROOT)))
            emit("\n== Run all regression tests ==")
            done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                                  cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding="utf-8", errors="replace")
            emit(done.stdout.rstrip())
            if done.returncode:
                raise RuntimeError("Regression tests failed")
            emit("PHASE 8 COMPLETE - automation, last-good dashboard and alerts verified.")
            emit("Runner log: " + str(log.relative_to(ROOT)))
            return 0
        except Exception as exc:
            emit("PHASE 8 FAILED - " + str(exc))
            return 1


if __name__ == "__main__":
    sys.exit(main())
