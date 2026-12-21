"""Phase 4: snapshot landing, structural validation, atomic raw staging, run audit."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .generate_data import SCHEMAS
from .verify_snapshot import verify_snapshot

TABLES = {name: "stg_" + name.removesuffix(".csv") for name in SCHEMAS}
META = """
CREATE TABLE IF NOT EXISTS ingestion_batches (
    batch_id TEXT PRIMARY KEY NOT NULL,
    snapshot_date TEXT NOT NULL,
    period_start TEXT NOT NULL,
    archive_path TEXT NOT NULL,
    loaded_at TEXT NOT NULL,
    manifest_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ingestion_runs (
    run_id TEXT PRIMARY KEY NOT NULL,
    batch_id TEXT,
    source_path TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK(status IN ('RUNNING','SUCCESS','SKIPPED','FAILED')),
    report_json TEXT NOT NULL
);
"""

def now():
    return datetime.now(timezone.utc).isoformat()

def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect(path,timeout=30,isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript(META)
    # Columns are fixed by our source schema, never by untrusted CSV headers.
    for name,fields in SCHEMAS.items():
        columns=", ".join(f'"{field}" TEXT NOT NULL' for field in fields)
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {TABLES[name]} (
            batch_id TEXT NOT NULL REFERENCES ingestion_batches(batch_id),
            source_record_number INTEGER NOT NULL,
            ingested_at TEXT NOT NULL,
            {columns},
            PRIMARY KEY(batch_id, source_record_number)
        )""")
    return conn

def fingerprint(manifest: dict) -> str:
    """Identity depends on period and verified file metadata, not machine or run ID."""
    identity={k:manifest[k] for k in ("snapshot_type","period_start","snapshot_date","files")}
    encoded=json.dumps(identity,sort_keys=True,separators=(",",":")).encode()
    return hashlib.sha256(encoded).hexdigest()

def land_snapshot(source: Path, landing: Path) -> tuple[str, dict, Path]:
    """Copy only contracted files to a temporary directory; verify before publication."""
    landing.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".incoming-",dir=landing) as tmp:
        candidate=Path(tmp)/"snapshot"
        candidate.mkdir()
        for name in ("manifest.json",*SCHEMAS):
            shutil.copyfile(source/name,candidate/name)
        manifest=verify_snapshot(candidate)
        batch=fingerprint(manifest)
        dest=landing/batch
        if not dest.exists():
            try:
                candidate.rename(dest)
            except OSError:
                if not dest.exists():
                    raise
        # Replays must verify the archived contents, not silently trust or overwrite them.
        saved_manifest=verify_snapshot(dest)
        if fingerprint(saved_manifest)!=batch:
            raise ValueError("existing archive fingerprint mismatch")
        return batch,saved_manifest,dest

def load_stage(conn: sqlite3.Connection, archive: Path, batch: str, loaded_at: str, manifest: dict) -> dict:
    """Preserve source order and literal strings, including invalid business values."""
    counts={}
    for name,fields in SCHEMAS.items():
        with (archive/name).open(encoding="utf-8",newline="") as f:
            reader=csv.reader(f)
            if tuple(next(reader,[]))!=fields:
                raise ValueError(f"{name}: header changed")
            cols=("batch_id","source_record_number","ingested_at",*fields)
            placeholders=",".join("?" for _ in cols)
            quoted=",".join('"'+c+'"' for c in cols)
            # Record numbering starts at 1, excluding header; not physical line number.
            records=((batch,i,loaded_at,*row) for i,row in enumerate(reader,start=1))
            conn.executemany(f"INSERT INTO {TABLES[name]} ({quoted}) VALUES ({placeholders})",records)
        count=conn.execute(f"SELECT COUNT(*) FROM {TABLES[name]} WHERE batch_id=?",(batch,)).fetchone()[0]
        expected=manifest["files"][name]["rows"]
        if count!=expected:
            raise ValueError(f"{name}: staged {count}, expected {expected}")
        counts[name]={"manifest_rows":expected,"staged_rows":count,"matched":True}
    return counts

def stage_counts(conn,batch,manifest):
    counts={}
    for name in SCHEMAS:
        count=conn.execute(f"SELECT COUNT(*) FROM {TABLES[name]} WHERE batch_id=?",(batch,)).fetchone()[0]
        expected=manifest["files"][name]["rows"]
        if count!=expected: raise ValueError(f"existing staging count mismatch for {name}")
        counts[name]={"manifest_rows":expected,"staged_rows":count,"matched":True}
    return counts

def persist_run(conn,report):
    conn.execute("""UPDATE ingestion_runs SET batch_id=?,finished_at=?,status=?,report_json=? WHERE run_id=?""",
                 (report.get("batch_id"),report.get("finished_at"),report["status"],json.dumps(report),report["run_id"]))

def write_report(logs,report):
    logs.mkdir(parents=True,exist_ok=True)
    path=logs/f'{report["run_id"]}.json'
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    tmp.replace(path)

def ingest(source: Path, database: Path, landing: Path, logs: Path) -> dict:
    """Run one complete ingestion attempt; only successful transactions publish staging."""
    source,database,landing,logs=map(Path,(source,database,landing,logs))
    report={"run_id":str(uuid4()),"source_path":str(source),"started_at":now(),"status":"RUNNING"}
    conn=None
    try:
        conn=connect(database)
        conn.execute("""INSERT INTO ingestion_runs(run_id,batch_id,source_path,started_at,finished_at,status,report_json)
            VALUES (?,NULL,?, ?,NULL,'RUNNING',?)""",
            (report["run_id"],str(source),report["started_at"],json.dumps(report)))
        batch,manifest,archive=land_snapshot(source,landing)
        report.update(batch_id=batch,snapshot_date=manifest["snapshot_date"],archive_path=str(archive))
        conn.execute("BEGIN IMMEDIATE")
        prev=conn.execute("SELECT 1 FROM ingestion_batches WHERE batch_id=?",(batch,)).fetchone()
        if prev:
            report["reconciliation"]=stage_counts(conn,batch,manifest)
            report["status"]="SKIPPED"
            report["reason"]="Snapshot already staged; no duplicate records inserted."
        else:
            loaded_at=now()
            conn.execute("INSERT INTO ingestion_batches VALUES (?,?,?,?,?,?)",
                         (batch,manifest["snapshot_date"],manifest["period_start"],str(archive),loaded_at,json.dumps(manifest)))
            report["reconciliation"]=load_stage(conn,archive,batch,loaded_at,manifest)
            report["status"]="SUCCESS"
        report["finished_at"]=now()
        persist_run(conn,report)
        conn.commit()
    except Exception as exc:
        if conn and conn.in_transaction: conn.rollback()
        report.update(status="FAILED",finished_at=now(),error=f"{type(exc).__name__}: {exc}")
        if conn:
            try: persist_run(conn,report)
            except sqlite3.Error as audit_exc: report["audit_error"]=str(audit_exc)
    finally:
        if conn: conn.close()
        write_report(logs,report)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",default="data/raw/dirty")
    p.add_argument("--db",default="data/staging.sqlite")
    p.add_argument("--landing",default="data/landing")
    p.add_argument("--logs",default="logs/ingestion")
    a=p.parse_args()
    report=ingest(a.input,a.db,a.landing,a.logs)
    print(json.dumps(report,indent=2))
    return int(report["status"]=="FAILED")
if __name__=="__main__": sys.exit(main())
