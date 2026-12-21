"""Phase 6: atomically materialize the dimensional warehouse from a successful quality batch."""
from __future__ import annotations
import argparse,csv,json,sqlite3,sys
from contextlib import closing
from datetime import date,timedelta
from pathlib import Path
from uuid import uuid4
from .generate_data import SCHEMAS
from .quality import VALID
from .ingest import now,write_report

DESIGN=Path(__file__).resolve().parents[1]/"design"
FACTS={"campaigns.csv":"dim_campaign","campaign_daily.csv":"fact_campaign_daily","leads.csv":"fact_lead","opportunities.csv":"fact_opportunity"}
MARTS={"mart_campaign_cohort_daily":"campaign_cohort_mart.sql",
       "mart_campaign_summary":"campaign_summary.sql","mart_channel_summary":"channel_summary.sql"}
MONEY={"campaign_daily.csv":"spend_cents","opportunities.csv":"won_revenue_cents"}
DDL=(DESIGN/"warehouse_schema.sql").read_text().replace("CREATE TABLE ","CREATE TABLE IF NOT EXISTS ").replace("CREATE INDEX ","CREATE INDEX IF NOT EXISTS ")
META="""
CREATE TABLE IF NOT EXISTS warehouse_runs (
  run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
  batch_id TEXT, report_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS warehouse_publication (
  singleton INTEGER PRIMARY KEY CHECK(singleton=1), batch_id TEXT NOT NULL,
  quality_run_id TEXT NOT NULL, snapshot_date TEXT NOT NULL, published_at TEXT NOT NULL,
  warehouse_run_id TEXT NOT NULL REFERENCES warehouse_runs(run_id)
);
"""

def snapshot_from_staging(staging):
    """Read a consistent quality-approved snapshot, including its validation audit."""
    path=Path(staging)
    if not path.is_file(): raise ValueError("staging database does not exist; run Phase 5 first")
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("BEGIN")
        row=conn.execute("""SELECT q.batch_id,q.quality_run_id,b.period_start,b.snapshot_date,r.status,r.report_json
            FROM quality_publication q JOIN ingestion_batches b ON b.batch_id=q.batch_id
            JOIN quality_runs r ON q.quality_run_id=r.quality_run_id WHERE q.singleton=1""").fetchone()
        if row is None: raise ValueError("no successfully published quality batch")
        batch,qr,start,end,status,audit=row
        report=json.loads(audit)
        if status!="PASS" or report.get("status")!="PASS" or report.get("batch_id")!=batch or report.get("run_id")!=qr:
            raise ValueError("quality publication is not backed by a matching PASS audit")
        files={}
        for name,fields in SCHEMAS.items():
            cols=",".join('"'+k+'"' for k in fields)
            rows=conn.execute(f"SELECT {cols} FROM {VALID[name]} WHERE batch_id=? ORDER BY source_record_number",(batch,)).fetchall()
            check=report["reconciliation"][name]
            if len(rows)!=check["published_rows"]: raise ValueError(name+": validated count disagrees with quality audit")
            if name in MONEY:
                index=fields.index(MONEY[name])
                if sum(r[index] for r in rows)!=check["published_cents"]: raise ValueError(name+": validated amount disagrees with quality audit")
            files[name]=rows
        return {"batch_id":batch,"quality_run_id":qr,"period_start":start,"snapshot_date":end,"files":files}

def dimension_rows(snapshot):
    start=date.fromisoformat(snapshot["period_start"]); end=date.fromisoformat(snapshot["snapshot_date"])
    days=[start+timedelta(days=i) for i in range((end-start).days+1)]
    customers=sorted({row[1] for row in snapshot["files"]["leads.csv"]})
    return [(d.isoformat(),d.year,d.month) for d in days],[(c,) for c in customers]

def write_facts(cur,snapshot,marker="?"):
    for table in ("fact_opportunity","fact_lead","fact_campaign_daily","dim_customer","dim_campaign","dim_date"):
        cur.execute("DELETE FROM "+table)
    dates,customers=dimension_rows(snapshot)
    cur.executemany("INSERT INTO dim_date VALUES ("+",".join([marker]*3)+")",dates)
    cur.executemany("INSERT INTO dim_customer VALUES ("+marker+")",customers)
    for name,fields in SCHEMAS.items():
        cur.executemany("INSERT INTO "+FACTS[name]+" VALUES ("+",".join([marker]*len(fields))+")",snapshot["files"][name])

def reconcile_facts(cur,snapshot):
    counts={}
    for name,table in FACTS.items():
        cur.execute("SELECT COUNT(*) FROM "+table)
        count=cur.fetchone()[0]; expected=len(snapshot["files"][name])
        if count!=expected: raise RuntimeError(table+": fact count mismatch")
        counts[table]={"expected":expected,"actual":count}
        if name in MONEY:
            cur.execute("SELECT COALESCE(SUM("+MONEY[name]+"),0) FROM "+table)
            amount=int(cur.fetchone()[0])
            expected_money=sum(r[SCHEMAS[name].index(MONEY[name])] for r in snapshot["files"][name])
            if amount!=expected_money: raise RuntimeError(table+": amount mismatch")
            counts[table].update(expected_cents=expected_money,actual_cents=amount)
    dates,customers=dimension_rows(snapshot)
    for table,rows in (("dim_date",dates),("dim_customer",customers)):
        cur.execute("SELECT COUNT(*) FROM "+table)
        count=cur.fetchone()[0]
        if count!=len(rows): raise RuntimeError(table+": dimension count mismatch")
        counts[table]={"expected":len(rows),"actual":count}
    # SQL foreign-key rules cannot enforce the cross-table milestone on their own.
    cur.execute("""SELECT COUNT(*) FROM fact_opportunity o JOIN fact_lead l ON l.lead_id=o.lead_id
                 WHERE l.sql_date IS NULL OR o.created_date<l.sql_date""")
    if cur.fetchone()[0]: raise RuntimeError("opportunity qualification integrity failed")
    return counts

def build_marts(conn):
    for name in reversed(tuple(MARTS)):
        conn.execute("DROP TABLE IF EXISTS "+name)
    for name,file in MARTS.items():
        conn.execute("CREATE TABLE "+name+" AS "+(DESIGN/file).read_text())
    conn.execute("CREATE UNIQUE INDEX idx_mart_cohort_grain ON mart_campaign_cohort_daily(campaign_id,report_date)")

def reconcile_mart(cur,relation="mart_campaign_cohort_daily"):
    # relation is supplied by trusted code only, never CLI input.
    cur.execute("SELECT COUNT(*),SUM(CASE WHEN mql_date IS NOT NULL THEN 1 ELSE 0 END),SUM(CASE WHEN sql_date IS NOT NULL THEN 1 ELSE 0 END) FROM fact_lead")
    leads,mqls,sqls=(int(x or 0) for x in cur.fetchone())
    cur.execute("SELECT COUNT(DISTINCT CASE WHEN status='WON' THEN lead_id END),SUM(CASE WHEN status='WON' THEN 1 ELSE 0 END),COALESCE(SUM(won_revenue_cents),0) FROM fact_opportunity")
    won_leads,won_deals,revenue=(int(x or 0) for x in cur.fetchone())
    cur.execute("SELECT COALESCE(SUM(spend_cents),0),COALESCE(SUM(impressions),0),COALESCE(SUM(clicks),0) FROM fact_campaign_daily")
    spend,impressions,clicks=(int(x or 0) for x in cur.fetchone())
    keys=("leads","mqls","sqls","won_leads","won_deals","revenue_cents","spend_cents","impressions","clicks")
    expected=dict(zip(keys,(leads,mqls,sqls,won_leads,won_deals,revenue,spend,impressions,clicks)))
    cur.execute("SELECT "+",".join("COALESCE(SUM("+k+"),0)" for k in keys)+" FROM "+relation)
    actual=dict(zip(keys,(int(x or 0) for x in cur.fetchone())))
    if expected!=actual: raise RuntimeError("fact-to-mart totals mismatch")
    cur.execute("SELECT COUNT(*) FROM (SELECT campaign_id,report_date FROM "+relation+" GROUP BY campaign_id,report_date HAVING COUNT(*)>1) duplicates")
    if cur.fetchone()[0]: raise RuntimeError("mart grain is not unique")
    cur.execute("SELECT COUNT(*) FROM "+relation+" WHERE won_leads>sqls OR sqls>mqls OR mqls>leads OR won_deals<won_leads")
    if cur.fetchone()[0]: raise RuntimeError("mart funnel inconsistent")
    return {"expected":expected,"actual":actual,"passed":True}

def get_current(conn):
    row=conn.execute("SELECT batch_id FROM warehouse_publication WHERE singleton=1").fetchone()
    return row[0] if row else None

def export_marts(database,output):
    """Write BI-ready CSVs from one consistent warehouse read transaction."""
    out=Path(output); out.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("BEGIN")
        for table in MARTS:
            cursor=conn.execute("SELECT * FROM "+table+" ORDER BY "+({"mart_campaign_cohort_daily":"report_date,campaign_id","mart_campaign_summary":"revenue_rank,campaign_id","mart_channel_summary":"channel"}[table]))
            path=out/(table+".csv")
            tmp=path.with_suffix(".tmp")
            with tmp.open("w",newline="",encoding="utf-8") as f:
                w=csv.writer(f); w.writerow([col[0] for col in cursor.description]); w.writerows(cursor)
            tmp.replace(path)
        row=conn.execute("SELECT batch_id,quality_run_id,snapshot_date,published_at FROM warehouse_publication WHERE singleton=1").fetchone()
        (out/"publication.json").write_text(json.dumps(dict(zip(("batch_id","quality_run_id","snapshot_date","published_at"),row)),indent=2)+"\n",encoding="utf-8")

def build(staging="data/staging.sqlite",database="data/warehouse.sqlite",output="data/bi",logs="logs/warehouse"):
    staging,database=Path(staging),Path(database)
    report={"run_id":str(uuid4()),"started_at":now(),"status":"RUNNING"}
    conn=None
    try:
        if staging.resolve()==database.resolve(): raise ValueError("warehouse and staging database must differ")
        database.parent.mkdir(parents=True,exist_ok=True)
        conn=sqlite3.connect(database,timeout=30,isolation_level=None)
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(DDL+META)
        conn.execute("INSERT INTO warehouse_runs VALUES (?,?,NULL,'RUNNING',NULL,?)",(report["run_id"],report["started_at"],json.dumps(report)))
        snapshot=snapshot_from_staging(staging)
        report.update(batch_id=snapshot["batch_id"],quality_run_id=snapshot["quality_run_id"],snapshot_date=snapshot["snapshot_date"])
        conn.execute("BEGIN IMMEDIATE")
        report["previous_published_batch"]=get_current(conn)
        cur=conn.cursor()
        write_facts(cur,snapshot)
        report["fact_reconciliation"]=reconcile_facts(cur,snapshot)
        build_marts(conn)
        report["mart_reconciliation"]=reconcile_mart(cur)
        for summary in ("mart_campaign_summary","mart_channel_summary"):
            cur.execute("SELECT COALESCE(SUM(leads),0),COALESCE(SUM(revenue_cents),0) FROM "+summary)
            if tuple(cur.fetchone()) != (report["mart_reconciliation"]["actual"]["leads"],report["mart_reconciliation"]["actual"]["revenue_cents"]):
                raise RuntimeError(summary+": aggregation mismatch")
        conn.execute("""INSERT INTO warehouse_publication VALUES(1,?,?,?,?,?)
                        ON CONFLICT(singleton) DO UPDATE SET batch_id=excluded.batch_id,
                        quality_run_id=excluded.quality_run_id,snapshot_date=excluded.snapshot_date,
                        published_at=excluded.published_at,warehouse_run_id=excluded.warehouse_run_id""",
                     (snapshot["batch_id"],snapshot["quality_run_id"],snapshot["snapshot_date"],now(),report["run_id"]))
        report.update(status="SUCCESS",finished_at=now(),current_published_batch=get_current(conn))
        conn.execute("UPDATE warehouse_runs SET finished_at=?,status=?,batch_id=?,report_json=? WHERE run_id=?",
                     (report["finished_at"],report["status"],report["batch_id"],json.dumps(report),report["run_id"]))
        conn.commit()
    except Exception as exc:
        if conn and conn.in_transaction: conn.rollback()
        report.update(status="FAILED",finished_at=now(),error=f"{type(exc).__name__}: {exc}")
        if conn:
            try: conn.execute("UPDATE warehouse_runs SET finished_at=?,status=?,batch_id=?,report_json=? WHERE run_id=?",
                             (report["finished_at"],report["status"],report.get("batch_id"),json.dumps(report),report["run_id"]))
            except sqlite3.Error as error: report["audit_error"]=str(error)
    finally:
        if conn: conn.close()
    if report["status"]=="SUCCESS":
        try: export_marts(database,output)
        except Exception as error: report["export_warning"]=str(error)
    write_report(Path(logs),report)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--staging",default="data/staging.sqlite")
    p.add_argument("--db",default="data/warehouse.sqlite")
    p.add_argument("--output",default="data/bi")
    p.add_argument("--logs",default="logs/warehouse")
    a=p.parse_args()
    r=build(a.staging,a.db,a.output,a.logs)
    print(json.dumps(r,indent=2))
    return int(r["status"]!="SUCCESS" or bool(r.get("export_warning")))
if __name__=="__main__":sys.exit(main())
