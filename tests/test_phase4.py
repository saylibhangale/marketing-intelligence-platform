import json, shutil, sqlite3, tempfile, unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from src.ingest import ingest, TABLES, load_stage
from src.generate_data import write_snapshot

ROOT=Path(__file__).resolve().parents[1]

class IngestionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.db=self.root/"stage.sqlite"
        self.landing=self.root/"landing"
        self.logs=self.root/"logs"
        self.source=ROOT/"data/raw/dirty"
    def run_ingest(self,source=None):
        return ingest(source or self.source,self.db,self.landing,self.logs)
    def query(self,sql,params=()):
        with closing(sqlite3.connect(self.db)) as conn: return conn.execute(sql,params).fetchall()
    def test_all_rows_staged_with_lineage_and_counts(self):
        r=self.run_ingest()
        self.assertEqual(r["status"],"SUCCESS")
        self.assertEqual(len(r["batch_id"]),64)
        self.assertEqual(self.query("SELECT COUNT(*) FROM stg_leads")[0][0],17102)
        self.assertEqual(self.query("SELECT COUNT(*) FROM stg_campaign_daily")[0][0],723)
        self.assertTrue(all(v["matched"] for v in r["reconciliation"].values()))
        self.assertEqual(self.query("SELECT lead_id FROM stg_leads WHERE source_record_number=1")[0][0],"L000001")
        self.assertTrue((self.logs/(r["run_id"]+".json")).exists())
    def test_staging_preserves_bad_business_values(self):
        self.assertEqual(self.run_ingest()["status"],"SUCCESS")
        self.assertEqual(self.query("SELECT customer_id FROM stg_leads WHERE lead_id='ERR-L1'"),[("",)])
        self.assertEqual(self.query("SELECT spend_cents FROM stg_campaign_daily WHERE spend_cents LIKE '-%'"),[("-100",)])
        self.assertGreater(self.query("SELECT COUNT(*) FROM stg_leads WHERE lead_id='L000001'")[0][0],1)
    def test_identical_replay_skips_without_duplication(self):
        first=self.run_ingest(); second=self.run_ingest()
        self.assertEqual(first["status"],"SUCCESS")
        self.assertEqual(second["status"],"SKIPPED")
        self.assertEqual(first["batch_id"],second["batch_id"])
        self.assertNotEqual(first["run_id"],second["run_id"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM ingestion_batches"),[(1,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM stg_leads"),[(17102,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM ingestion_runs"),[(2,)])
    def test_missing_file_fails_and_writes_audit(self):
        bad=self.root/"bad"; shutil.copytree(self.source,bad)
        (bad/"opportunities.csv").unlink()
        r=self.run_ingest(bad)
        self.assertEqual(r["status"],"FAILED")
        self.assertEqual(self.query("SELECT COUNT(*) FROM ingestion_batches"),[(0,)])
        self.assertEqual(self.query("SELECT status FROM ingestion_runs"),[("FAILED",)])
        self.assertTrue((self.logs/(r["run_id"]+".json")).exists())
    def test_tampered_file_fails_without_replacing_good_batch(self):
        good=self.run_ingest()
        bad=self.root/"bad"; shutil.copytree(self.source,bad)
        with (bad/"leads.csv").open("a") as f: f.write("TAMPERED\n")
        r=self.run_ingest(bad)
        self.assertEqual(r["status"],"FAILED")
        self.assertIn("checksum",r["error"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM stg_leads"),[(17102,)])
        self.assertTrue((self.landing/good["batch_id"]/"leads.csv").exists())
    def test_landing_preserves_source_files(self):
        r=self.run_ingest()
        archive=Path(r["archive_path"])
        for name in (*TABLES,"manifest.json"):
            self.assertEqual((archive/name).read_bytes(),(self.source/name).read_bytes())
        self.assertFalse((archive/"fixture_expectations.json").exists())
    def test_transaction_rolls_back_partial_stage(self):
        def simulate_failure(conn,archive,batch,loaded_at,manifest):
            load_stage(conn,archive,batch,loaded_at,manifest)
            raise RuntimeError("simulated failure after inserts")
        with patch("src.ingest.load_stage",side_effect=simulate_failure):
            r=self.run_ingest()
        self.assertEqual(r["status"],"FAILED")
        self.assertIn("simulated failure",r["error"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM ingestion_batches"),[(0,)])
        for table in TABLES.values():
            self.assertEqual(self.query(f"SELECT COUNT(*) FROM {table}"),[(0,)])
        self.assertEqual(self.run_ingest()["status"],"SUCCESS")
    def test_different_snapshot_has_new_batch(self):
        a=self.run_ingest()
        b=self.run_ingest(ROOT/"data/raw/clean")
        self.assertEqual(b["status"],"SUCCESS")
        self.assertNotEqual(a["batch_id"],b["batch_id"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM ingestion_batches"),[(2,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM stg_leads"),[(34199,)])
    def test_corrupt_archived_snapshot_blocks_replay(self):
        good=self.run_ingest()
        with (Path(good["archive_path"])/"leads.csv").open("a") as f: f.write("TAMPERED\n")
        r=self.run_ingest()
        self.assertEqual(r["status"],"FAILED")
        self.assertEqual(self.query("SELECT COUNT(*) FROM stg_leads"),[(17102,)])
    def test_severe_is_staged_not_silently_filtered(self):
        r=self.run_ingest(ROOT/"data/raw/severe")
        self.assertEqual(r["status"],"SUCCESS")
        self.assertEqual(self.query("SELECT COUNT(*) FROM stg_leads"),[(18813,)])
if __name__=="__main__": unittest.main()
