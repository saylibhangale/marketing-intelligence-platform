"""Phase 8: run one trusted snapshot through the complete local pipeline.

Only a fully validated and exported report becomes Current_Dashboard.html.
The successful or failed run's audit record and immutable candidate outputs
remain available for troubleshooting. No cloud credentials or email required.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sys
from time import perf_counter
from uuid import uuid4

from .ingest import ingest
from .quality import process
from .warehouse import build
from .reporting import export

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = "Marketing_Intelligence_Dashboard.html"
REPORT_FILES = (
    DASHBOARD, "CampaignDaily.csv", "QualityRuns.csv", "QualitySources.csv",
    "QualityRejections.csv", "WarehousePublication.csv", "WarehouseReconciliation.csv",
)
BI_FILES = (
    "mart_campaign_cohort_daily.csv", "mart_campaign_summary.csv",
    "mart_channel_summary.csv", "publication.json",
)
EXIT_CODES = {"SUCCESS": 0, "FAILED": 1, "BLOCKED": 2, "BUSY": 3}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def atomic_bytes(path: Path, data: bytes):
    """Write beside the target and replace only after the new file is complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with tmp.open("xb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def atomic_json(path, obj):
    atomic_bytes(Path(path), (json.dumps(obj, ensure_ascii=False, indent=2)+"\n").encode("utf-8"))


class PipelineBusy(RuntimeError):
    pass


@contextmanager
def exclusive_lock(path: Path):
    """An OS-held lock; automatically released when the process exits.

    Never delete the lock file: another process could otherwise lock a
    different file with the same name. Windows locks one byte; POSIX uses flock.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if handle.seek(0, os.SEEK_END) == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        acquired = False
        try:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except (BlockingIOError, PermissionError):
                raise PipelineBusy("Another Phase 8 run holds the workspace lock.") from None
            except OSError as exc:
                # Windows often reports a lock violation as errno EACCES or
                # winerror 33; do not hide unrelated disk or filesystem errors.
                if getattr(exc, "winerror", None) in (32, 33) or exc.errno in (11, 13):
                    raise PipelineBusy("Another Phase 8 run holds the workspace lock.") from None
                raise
            yield
        finally:
            if acquired:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def checked_artifacts(directory, names):
    """Require all expected files and record byte-level fingerprints."""
    result = {}
    for name in names:
        p = directory / name
        if not p.is_file() or p.stat().st_size == 0:
            raise RuntimeError(f"Missing or empty output artifact: {name}")
        result[name] = {"bytes": p.stat().st_size, "sha256": file_hash(p)}
    return result


def run_pipeline(source="data/raw/dirty", workspace=ROOT, threshold=.02):
    """Execute one batch; return a machine-readable terminal run report."""
    root = Path(workspace).resolve()
    source = Path(source)
    if not source.is_absolute():
        source = root / source
    data, logs = root / "data", root / "logs"
    automation = data / "automation"
    logdir = logs / "automation"
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8]
    run_dir = automation / "runs" / run_id
    audit_path = logdir / f"{run_id}.json"
    current = automation / "Current_Dashboard.html"
    stage = data / "staging.sqlite"
    report = {
        "run_id": run_id, "status": "RUNNING", "started_at": utc_now(),
        "source": str(source), "threshold": threshold, "steps": [],
        "current_dashboard": str(current), "audit_path": str(audit_path),
        "published": False,
    }
    start_time = perf_counter()

    def persist():
        atomic_json(audit_path, report)

    def begin(name):
        step = {"name": name, "status": "RUNNING", "started_at": utc_now()}
        report["steps"].append(step)
        persist()
        return step, perf_counter()

    def finish(pair, status, **details):
        step, started = pair
        step.update(status=status, finished_at=utc_now(), duration_seconds=round(perf_counter()-started, 3), **details)
        persist()

    active_step = None
    try:
        if not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("threshold must be between 0 and 1")
        with exclusive_lock(automation / "pipeline.lock"):
            persist()
            active_step = begin("ingestion")
            ing = ingest(source, stage, data / "landing", logs / "ingestion")
            if ing["status"] not in ("SUCCESS", "SKIPPED"):
                raise RuntimeError(ing.get("error", "Ingestion did not succeed"))
            batch = ing["batch_id"]
            report["batch_id"] = batch
            finish(active_step, ing["status"], batch_id=batch, ingestion_run_id=ing["run_id"])
            active_step = None

            active_step = begin("quality")
            q = process(stage, batch, threshold, logs / "quality")
            report["quality_run_id"] = q["run_id"]
            report["quarantined_rows"] = q.get("quarantined_rows", 0)
            if q["status"] == "BLOCKED":
                finish(active_step, "BLOCKED", quality_run_id=q["run_id"],
                       quarantined_rows=report["quarantined_rows"], gate_reasons=q.get("gate_reasons", []))
                active_step = None
                report.update(status="BLOCKED", error="Quality gate rejected this batch.",
                              gate_reasons=q.get("gate_reasons", []))
            elif q["status"] != "PASS":
                raise RuntimeError(q.get("error", "Quality validation failed"))
            else:
                if q.get("export_warning"):
                    raise RuntimeError("Quality quarantine export failed: "+q["export_warning"])
                if q.get("batch_id") != batch or q.get("current_published_batch") != batch:
                    raise RuntimeError("Quality publication does not match requested batch")
                finish(active_step, "PASS", quality_run_id=q["run_id"],
                       quarantined_rows=report["quarantined_rows"])
                active_step = None

                # Fresh candidate warehouse per run: a failed reporting or
                # publish stage cannot overwrite the previous released bundle.
                run_dir.mkdir(parents=True, exist_ok=False)
                report["run_directory"] = str(run_dir)
                wh, bi, output = run_dir / "warehouse.sqlite", run_dir / "bi", run_dir / "report"
                active_step = begin("warehouse")
                w = build(stage, wh, bi, logs / "warehouse")
                if w["status"] != "SUCCESS" or w.get("export_warning"):
                    raise RuntimeError(w.get("error") or w.get("export_warning") or "Warehouse build failed")
                if (w.get("batch_id"), w.get("quality_run_id")) != (batch, q["run_id"]):
                    raise RuntimeError("Warehouse used a different trusted snapshot")
                checked_artifacts(bi, BI_FILES)
                report["warehouse_run_id"] = w["run_id"]
                finish(active_step, "SUCCESS", warehouse_run_id=w["run_id"],
                       reconciled=w["mart_reconciliation"]["passed"])
                active_step = None

                active_step = begin("reporting")
                r = export(wh, stage, output)
                pub = r["publication"]
                if r["status"] != "SUCCESS" or (pub.get("batch_id"), pub.get("quality_run_id")) != (batch, q["run_id"]):
                    raise RuntimeError("Report publication identity does not match quality validation")
                report.update(campaign_days=r["campaign_days"], totals=r["totals"], report_directory=str(output))
                checked_artifacts(output, REPORT_FILES)
                finish(active_step, "SUCCESS", campaign_days=r["campaign_days"])
                active_step = None

                active_step = begin("publish")
                # The current HTML is the single atomic release point. The
                # embedded run identifier links it to its immutable CSV bundle.
                html_path = output / DASHBOARD
                html = html_path.read_text(encoding="utf-8")
                if "</head>" not in html or "/*__PAYLOAD__*/" in html:
                    raise RuntimeError("Dashboard template did not render")
                html = html.replace("</head>", f'<meta name="pipeline-run-id" content="{run_id}">\n</head>', 1)
                payload = html.encode("utf-8")
                atomic_bytes(html_path, payload)
                report["artifacts"] = checked_artifacts(output, REPORT_FILES)
                manifest = {
                    "run_id": run_id, "batch_id": batch, "quality_run_id": q["run_id"],
                    "warehouse_run_id": w["run_id"], "snapshot_date": pub["snapshot_date"],
                    "report_artifacts": report["artifacts"], "bi_artifacts": checked_artifacts(bi, BI_FILES),
                    "warehouse_sha256": file_hash(wh),
                }
                atomic_json(run_dir / "manifest.json", manifest)
                atomic_bytes(current, payload)
                # From this point the new dashboard is committed. Lower-level
                # logs may still fail due to a disk/permission problem.
                report["published"] = True
                finish(active_step, "SUCCESS", sha256=report["artifacts"][DASHBOARD]["sha256"])
                active_step = None
                report["status"] = "SUCCESS"
    except PipelineBusy as exc:
        report.update(status="BUSY", error=str(exc))
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        if active_step is not None:
            try:
                finish(active_step, "FAILED", error=message)
            except OSError:
                pass
        report.update(status="FAILED", error=message)
    finally:
        report.update(finished_at=utc_now(), duration_seconds=round(perf_counter()-start_time, 3))
        try:
            persist()
            if report["status"] != "SUCCESS":
                # A run-specific alert avoids a failed job overwriting another
                # job's alert; the JSON audit is the operational record.
                atomic_json(logdir / "alerts" / f"{run_id}.json", {
                    "run_id": run_id, "status": report["status"], "at": report["finished_at"],
                    "source": str(source), "message": report.get("error"),
                    "gate_reasons": report.get("gate_reasons", []),
                    "published": report["published"], "audit_path": str(audit_path),
                })
        except OSError as exc:
            report["logging_error"] = str(exc)
            if report["status"] == "SUCCESS":
                report["status"] = "FAILED"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default="data/raw/dirty", help="Path to a complete source snapshot, relative to project or absolute")
    parser.add_argument("--workspace", default=str(ROOT), help="Pipeline workspace for data and logs")
    parser.add_argument("--threshold", type=float, default=.02, help="Per-source rejection-rate gate (default 0.02)")
    args = parser.parse_args()
    result = run_pipeline(args.source, args.workspace, args.threshold)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return EXIT_CODES.get(result["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
