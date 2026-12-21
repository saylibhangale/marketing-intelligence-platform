"""Optional integration: copy the quality-approved snapshot into a dedicated PostgreSQL schema."""
import os, json, argparse
from .warehouse import snapshot_from_staging,write_facts,reconcile_facts,reconcile_mart,DESIGN,DDL
from .ingest import now

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--staging",default="data/staging.sqlite")
    a=p.parse_args()
    dsn=os.environ.get("MARKETING_PG_DSN")
    if not dsn: p.error("Set MARKETING_PG_DSN to the dedicated demo database connection string")
    try:
        import psycopg
    except ImportError:
        p.error("Install optional requirements-postgres.txt first")
    snapshot=snapshot_from_staging(a.staging)
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS marketing_warehouse")
            cur.execute("SET LOCAL search_path TO marketing_warehouse")
            cur.execute(DDL)
            cur.execute("""CREATE TABLE IF NOT EXISTS source_publication(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),batch_id TEXT NOT NULL,
                quality_run_id TEXT NOT NULL,snapshot_date DATE NOT NULL,published_at TEXT NOT NULL)""")
            write_facts(cur,snapshot,marker="%s")
            facts=reconcile_facts(cur,snapshot)
            # Validate the shared SQL before committing PostgreSQL facts.
            cur.execute("CREATE TEMP VIEW phase6_check_mart AS "+(DESIGN/"campaign_cohort_mart.sql").read_text())
            mart=reconcile_mart(cur,"phase6_check_mart")
            cur.execute("""INSERT INTO source_publication VALUES(1,%s,%s,%s,%s)
                ON CONFLICT(singleton) DO UPDATE SET batch_id=excluded.batch_id,quality_run_id=excluded.quality_run_id,
                snapshot_date=excluded.snapshot_date,published_at=excluded.published_at""",
                (snapshot["batch_id"],snapshot["quality_run_id"],snapshot["snapshot_date"],now()))
    print(json.dumps({"status":"SUCCESS","batch_id":snapshot["batch_id"],"facts":facts,"mart":mart},indent=2))
if __name__=="__main__": main()
