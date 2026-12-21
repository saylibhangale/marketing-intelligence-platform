"""Show staging batch counts and ingestion attempt history."""
import argparse, sqlite3
from contextlib import closing
from pathlib import Path
from .ingest import TABLES

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="data/staging.sqlite")
    a=p.parse_args()
    db=Path(a.db)
    if not db.exists(): p.error("Run ingestion first; staging database does not exist.")
    with closing(sqlite3.connect(db)) as conn:
        for batch,day,loaded in conn.execute("SELECT batch_id,snapshot_date,loaded_at FROM ingestion_batches ORDER BY loaded_at"):
            print(f"\nBatch {batch[:16]}... | snapshot {day} | loaded {loaded}")
            for name,table in TABLES.items():
                n=conn.execute(f"SELECT COUNT(*) FROM {table} WHERE batch_id=?",(batch,)).fetchone()[0]
                print(f"  {name:24} {n:>8,}")
        print("\nIngestion attempts")
        for run,batch,status,start in conn.execute("SELECT run_id,batch_id,status,started_at FROM ingestion_runs ORDER BY started_at"):
            print(f"{status:8} | {start} | {run} | {(batch or 'no batch')[:16]}")
if __name__=="__main__": main()
