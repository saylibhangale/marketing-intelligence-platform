"""Phase 5: validate one staged batch, quarantine bad rows and publish typed data atomically."""
from __future__ import annotations
import argparse
import csv
import json
import math
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path
from uuid import uuid4

from .generate_data import SCHEMAS
from .ingest import TABLES, connect, now, write_report

VALID = {name:"valid_"+name.removesuffix(".csv") for name in SCHEMAS}
MONEY = {"campaign_daily.csv":"spend_cents","opportunities.csv":"won_revenue_cents"}
DDL = """
CREATE TABLE IF NOT EXISTS quality_runs (
    quality_run_id TEXT PRIMARY KEY NOT NULL,
    batch_id TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK(status IN ('RUNNING','PASS','BLOCKED','ERROR')),
    report_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quality_rejections (
    quality_run_id TEXT NOT NULL REFERENCES quality_runs(quality_run_id),
    batch_id TEXT NOT NULL,
    source_file TEXT NOT NULL,
    source_record_number INTEGER NOT NULL,
    rule_codes_json TEXT NOT NULL,
    reasons_json TEXT NOT NULL,
    raw_record_json TEXT NOT NULL,
    PRIMARY KEY(quality_run_id,source_file,source_record_number)
);
CREATE TABLE IF NOT EXISTS valid_campaigns (
    batch_id TEXT NOT NULL REFERENCES ingestion_batches(batch_id),
    source_record_number INTEGER NOT NULL,
    campaign_id TEXT NOT NULL, campaign_name TEXT NOT NULL, channel TEXT NOT NULL, region TEXT NOT NULL,
    PRIMARY KEY(batch_id,campaign_id), UNIQUE(batch_id,source_record_number)
);
CREATE TABLE IF NOT EXISTS valid_campaign_daily (
    batch_id TEXT NOT NULL REFERENCES ingestion_batches(batch_id),
    source_record_number INTEGER NOT NULL, campaign_id TEXT NOT NULL, activity_date TEXT NOT NULL,
    impressions INTEGER NOT NULL CHECK(impressions>=0),
    clicks INTEGER NOT NULL CHECK(clicks BETWEEN 0 AND impressions),
    spend_cents INTEGER NOT NULL CHECK(spend_cents>=0),
    PRIMARY KEY(batch_id,campaign_id,activity_date), UNIQUE(batch_id,source_record_number),
    FOREIGN KEY(batch_id,campaign_id) REFERENCES valid_campaigns(batch_id,campaign_id)
);
CREATE TABLE IF NOT EXISTS valid_leads (
    batch_id TEXT NOT NULL REFERENCES ingestion_batches(batch_id),
    source_record_number INTEGER NOT NULL, lead_id TEXT NOT NULL, customer_id TEXT NOT NULL,
    campaign_id TEXT NOT NULL, acquired_date TEXT NOT NULL, mql_date TEXT, sql_date TEXT,
    CHECK(mql_date IS NULL OR mql_date>=acquired_date),
    CHECK(sql_date IS NULL OR (mql_date IS NOT NULL AND sql_date>=mql_date)),
    PRIMARY KEY(batch_id,lead_id), UNIQUE(batch_id,source_record_number),
    FOREIGN KEY(batch_id,campaign_id) REFERENCES valid_campaigns(batch_id,campaign_id)
);
CREATE TABLE IF NOT EXISTS valid_opportunities (
    batch_id TEXT NOT NULL REFERENCES ingestion_batches(batch_id),
    source_record_number INTEGER NOT NULL, opportunity_id TEXT NOT NULL, lead_id TEXT NOT NULL,
    created_date TEXT NOT NULL, close_date TEXT, status TEXT NOT NULL, won_revenue_cents INTEGER NOT NULL,
    CHECK(close_date IS NULL OR close_date>=created_date),
    CHECK((status='OPEN' AND close_date IS NULL AND won_revenue_cents=0)
       OR (status='LOST' AND close_date IS NOT NULL AND won_revenue_cents=0)
       OR (status='WON' AND close_date IS NOT NULL AND won_revenue_cents>0)),
    PRIMARY KEY(batch_id,opportunity_id), UNIQUE(batch_id,source_record_number),
    FOREIGN KEY(batch_id,lead_id) REFERENCES valid_leads(batch_id,lead_id)
);
CREATE TABLE IF NOT EXISTS quality_publication (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    batch_id TEXT NOT NULL REFERENCES ingestion_batches(batch_id),
    quality_run_id TEXT NOT NULL REFERENCES quality_runs(quality_run_id),
    published_at TEXT NOT NULL
);
"""
CHANNELS={"Paid Search","Paid Social","Email","Webinars"}

def parse_int(value):
    value=value.strip()
    if not re.fullmatch(r"[+-]?[0-9]+",value): raise ValueError("not an integer")
    n=int(value)
    if not -(2**63)<=n<2**63: raise ValueError("integer outside SQLite range")
    return n

def validate_rows(data, period_start, snapshot_date):
    """Pure validation; one reject row may carry multiple reasons."""
    accepted={n:[] for n in SCHEMAS}
    rejects=[]
    campaigns=set()
    lead_by_id={}
    seen={name:set() for name in SCHEMAS}
    for name,rows in data.items():
        for record_no, raw in rows:
            cleaned={k:v.strip() for k,v in raw.items()}
            errors=[]
            def error(code,reason):
                errors.append((code,reason))
            def required(field):
                v=cleaned[field]
                if not v: error("REQUIRED",f"{field} is missing")
                return v
            def number(field):
                try:
                    v=parse_int(raw[field])
                except ValueError:
                    error("INTEGER",f"{field} must be an in-range integer")
                    return None
                if v<0: error("NEGATIVE",f"{field} must not be negative")
                cleaned[field]=v
                return v
            def day(field, optional=False):
                v=cleaned[field]
                if not v and optional:
                    cleaned[field]=None
                    return None
                if not v:
                    error("REQUIRED",f"{field} is missing")
                    return None
                try:
                    d=date.fromisoformat(v)
                    if d.isoformat()!=v: raise ValueError("format")
                except ValueError:
                    error("DATE_FORMAT",f"{field} must be YYYY-MM-DD")
                    return None
                if not period_start<=d<=snapshot_date:
                    error("DATE_RANGE",f"{field} falls outside snapshot period")
                return d
            if name=="campaigns.csv":
                cid=required("campaign_id")
                required("campaign_name"); required("region")
                if required("channel") not in CHANNELS: error("CHANNEL","unknown channel")
                key=(cid,)
            elif name=="campaign_daily.csv":
                cid=required("campaign_id")
                if cid not in campaigns: error("CAMPAIGN_FK","campaign not in accepted master")
                activity=day("activity_date")
                impressions=number("impressions"); clicks=number("clicks"); number("spend_cents")
                if impressions is not None and clicks is not None and clicks>impressions:
                    error("CLICKS","clicks exceed impressions")
                key=(cid,cleaned["activity_date"])
            elif name=="leads.csv":
                lid=required("lead_id"); required("customer_id"); cid=required("campaign_id")
                if cid not in campaigns: error("CAMPAIGN_FK","campaign not in accepted master")
                acquired=day("acquired_date"); mql=day("mql_date",True); sql=day("sql_date",True)
                if acquired and mql and mql<acquired: error("FUNNEL_DATE","MQL precedes acquisition")
                if sql and (not mql or sql<mql): error("FUNNEL_DATE","SQL requires an earlier or equal MQL date")
                key=(lid,)
            else:
                oid=required("opportunity_id"); lid=required("lead_id")
                created=day("created_date"); close=day("close_date",True)
                status=required("status"); revenue=number("won_revenue_cents")
                parent=lead_by_id.get(lid)
                if parent is None: error("LEAD_FK","lead not in accepted CRM records")
                elif not parent["sql_date"]: error("LEAD_NOT_SQL","opportunity requires a qualified SQL lead")
                elif created and created<date.fromisoformat(parent["sql_date"]):
                    error("OPPORTUNITY_DATE","opportunity created before lead reached SQL")
                if close and created and close<created: error("OPPORTUNITY_DATE","close precedes creation")
                if status not in {"OPEN","LOST","WON"}: error("STATUS","invalid opportunity status")
                if status=="OPEN" and cleaned["close_date"] is not None: error("STATUS_DATE","OPEN must have no close date")
                if status in {"LOST","WON"} and close is None: error("STATUS_DATE","closed opportunity requires close date")
                if revenue is not None and ((status=="WON" and revenue<=0) or (status in {"OPEN","LOST"} and revenue!=0)):
                    error("REVENUE_STATUS","only WON must have positive booked revenue; OPEN/LOST must have zero")
                key=(oid,)
            # Keep the first *valid* occurrence, not necessarily the first raw occurrence.
            if key in seen[name]: error("DUPLICATE_KEY","business key already accepted in this snapshot")
            if errors:
                rejects.append({"source_file":name,"source_record_number":record_no,
                    "rule_codes":[x[0] for x in errors],"reasons":[x[1] for x in errors],"raw_record":raw})
                continue
            seen[name].add(key)
            accepted[name].append((record_no,cleaned))
            if name=="campaigns.csv": campaigns.add(cleaned["campaign_id"])
            elif name=="leads.csv": lead_by_id[cleaned["lead_id"]]=cleaned
    return accepted,rejects

def current_batch(conn):
    r=conn.execute("SELECT batch_id FROM quality_publication WHERE singleton=1").fetchone()
    return r[0] if r else None

def select_batch(conn,batch):
    if batch and batch!="latest":
        row=conn.execute("SELECT batch_id,period_start,snapshot_date,manifest_json FROM ingestion_batches WHERE batch_id=?",(batch,)).fetchone()
    else:
        row=conn.execute("SELECT batch_id,period_start,snapshot_date,manifest_json FROM ingestion_batches ORDER BY loaded_at DESC,batch_id DESC LIMIT 1").fetchone()
    if not row: raise ValueError("no matching staged batch; run ingestion first")
    return row

def load_raw(conn,batch,manifest):
    rows={}
    for name,fields in SCHEMAS.items():
        cols=",".join('"'+x+'"' for x in fields)
        records=conn.execute(f"SELECT source_record_number,{cols} FROM {TABLES[name]} WHERE batch_id=? ORDER BY source_record_number",(batch,)).fetchall()
        if len(records)!=manifest["files"][name]["rows"]: raise ValueError(f"{name}: staged count differs from manifest")
        rows[name]=[(row[0],dict(zip(fields,row[1:]))) for row in records]
    return rows

def calculate(data,accepted,rejects):
    by_source={n:[] for n in SCHEMAS}
    for r in rejects: by_source[r["source_file"]].append(r)
    counts={}
    for n in SCHEMAS:
        raw=len(data[n]); good=len(accepted[n]); bad=len(by_source[n])
        counts[n]={"raw":raw,"accepted":good,"quarantined":bad,
                   "reject_rate":bad/raw if raw else 0.0,"count_reconciled":raw==good+bad}
        if n in MONEY:
            field=MONEY[n]
            raw_sum=bad_sum=unparseable=0
            for _,r in data[n]:
                try: raw_sum+=parse_int(r[field])
                except ValueError: unparseable+=1
            for r in by_source[n]:
                try: bad_sum+=parse_int(r["raw_record"][field])
                except ValueError: pass
            good_sum=sum(r[field] for _,r in accepted[n])
            counts[n].update(raw_parseable_cents=raw_sum,accepted_cents=good_sum,quarantined_parseable_cents=bad_sum,
                unparseable_money_rows=unparseable,amount_reconciled=raw_sum==good_sum+bad_sum)
    return counts

def gate(counts,threshold):
    reasons=[]
    for name,c in counts.items():
        if not c["count_reconciled"] or ("amount_reconciled" in c and not c["amount_reconciled"]):
            reasons.append(name+": reconciliation failed")
        if name=="campaigns.csv" and c["quarantined"]:
            reasons.append(name+": invalid campaign master")
        if name!="campaigns.csv" and c["reject_rate"]>threshold:
            reasons.append(name+": rejection rate exceeds threshold")
        if name in ("campaigns.csv","campaign_daily.csv","leads.csv") and not c["accepted"]:
            reasons.append(name+": no accepted rows")
    return reasons

def publish(conn,batch,accepted,counts):
    for name in reversed(tuple(SCHEMAS)):
        conn.execute(f"DELETE FROM {VALID[name]} WHERE batch_id=?",(batch,))
    for name,fields in SCHEMAS.items():
        columns=("batch_id","source_record_number",*fields)
        quoted=",".join('"'+c+'"' for c in columns)
        params=",".join("?" for _ in columns)
        conn.executemany(f"INSERT INTO {VALID[name]} ({quoted}) VALUES ({params})",
                         ((batch,i,*(row[k] for k in fields)) for i,row in accepted[name]))
        actual=conn.execute(f"SELECT COUNT(*) FROM {VALID[name]} WHERE batch_id=?",(batch,)).fetchone()[0]
        counts[name]["published_rows"]=actual
        if actual!=counts[name]["accepted"]: raise RuntimeError("accepted-to-target count mismatch")
        if name in MONEY:
            amount=conn.execute(f"SELECT COALESCE(SUM({MONEY[name]}),0) FROM {VALID[name]} WHERE batch_id=?",(batch,)).fetchone()[0]
            counts[name]["published_cents"]=amount
            if amount!=counts[name]["accepted_cents"]: raise RuntimeError("accepted-to-target amount mismatch")

def process(database,batch="latest",threshold=.02,logs="logs/quality"):
    report={"run_id":str(uuid4()),"requested_batch":batch,"started_at":now(),"status":"RUNNING","threshold":threshold}
    conn=None
    try:
        if not math.isfinite(threshold) or not 0<=threshold<=1: raise ValueError("threshold must be between 0 and 1")
        conn=connect(Path(database))
        conn.executescript(DDL)
        conn.execute("INSERT INTO quality_runs VALUES (?,NULL,?,NULL,'RUNNING',?)",
                     (report["run_id"],report["started_at"],json.dumps(report)))
        conn.execute("BEGIN IMMEDIATE")
        selected,start,end,manifest=select_batch(conn,batch)
        report.update(batch_id=selected,snapshot_date=end,previous_published_batch=current_batch(conn))
        data=load_raw(conn,selected,json.loads(manifest))
        accepted,rejects=validate_rows(data,date.fromisoformat(start),date.fromisoformat(end))
        counts=calculate(data,accepted,rejects)
        report["reconciliation"]=counts
        report["quarantined_rows"]=len(rejects)
        report["rule_counts"]={}
        for r in rejects:
            for code in set(r["rule_codes"]):
                report["rule_counts"][code]=report["rule_counts"].get(code,0)+1
        conn.executemany("INSERT INTO quality_rejections VALUES (?,?,?,?,?,?,?)",
            ((report["run_id"],selected,r["source_file"],r["source_record_number"],json.dumps(r["rule_codes"]),
              json.dumps(r["reasons"]),json.dumps(r["raw_record"])) for r in rejects))
        reasons=gate(counts,threshold)
        if reasons:
            report.update(status="BLOCKED",gate_reasons=reasons)
            for c in counts.values(): c["published_rows"]=0
        else:
            publish(conn,selected,accepted,counts)
            report["status"]="PASS"
            conn.execute("""INSERT INTO quality_publication VALUES (1,?,?,?)
                ON CONFLICT(singleton) DO UPDATE SET batch_id=excluded.batch_id,
                quality_run_id=excluded.quality_run_id,published_at=excluded.published_at""",
                (selected,report["run_id"],now()))
        report.update(finished_at=now(),current_published_batch=current_batch(conn))
        conn.execute("UPDATE quality_runs SET batch_id=?,finished_at=?,status=?,report_json=? WHERE quality_run_id=?",
                     (selected,report["finished_at"],report["status"],json.dumps(report),report["run_id"]))
        conn.commit()
        # Export a per-run review CSV. DB audit + quarantine remain authoritative.
        try:
            logdir=Path(logs)
            logdir.mkdir(parents=True,exist_ok=True)
            path=logdir/f'{report["run_id"]}_quarantine.csv'
            with path.open("w",newline="",encoding="utf-8") as f:
                w=csv.writer(f)
                w.writerow(["source_file","source_record_number","rule_codes","reasons","raw_record_json"])
                w.writerows((r["source_file"],r["source_record_number"],"|".join(r["rule_codes"]),
                             " | ".join(r["reasons"]),json.dumps(r["raw_record"])) for r in rejects)
        except OSError as exc:
            report["export_warning"]=str(exc)
    except Exception as exc:
        if conn and conn.in_transaction: conn.rollback()
        report.update(status="ERROR",finished_at=now(),error=f"{type(exc).__name__}: {exc}")
        if conn:
            try:
                conn.execute("UPDATE quality_runs SET batch_id=?,finished_at=?,status='ERROR',report_json=? WHERE quality_run_id=?",
                             (report.get("batch_id"),report["finished_at"],json.dumps(report),report["run_id"]))
            except sqlite3.Error as err: report["audit_error"]=str(err)
    finally:
        if conn: conn.close()
        write_report(Path(logs),report)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="data/staging.sqlite")
    p.add_argument("--batch",default="latest",help="exact batch ID or latest staged batch (not latest quality PASS)")
    p.add_argument("--threshold",type=float,default=.02)
    p.add_argument("--logs",default="logs/quality")
    a=p.parse_args()
    r=process(a.db,a.batch,a.threshold,a.logs)
    print(json.dumps(r,indent=2))
    return {"PASS":0,"BLOCKED":2,"ERROR":1}[r["status"]]
if __name__=="__main__": sys.exit(main())
