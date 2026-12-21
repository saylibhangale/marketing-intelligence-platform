import csv, json, sqlite3, tempfile, unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from src.ingest import ingest
from src.quality import process, VALID, validate_rows, publish

ROOT=Path(__file__).resolve().parents[1]

class QualityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.db=self.root/"staging.sqlite"
    def stage(self,profile):
        r=ingest(ROOT/"data/raw"/profile,self.db,self.root/"landing",self.root/"ingest_logs")
        self.assertIn(r["status"],("SUCCESS","SKIPPED"))
        return r["batch_id"]
    def quality(self,batch="latest",threshold=.02):
        return process(self.db,batch,threshold,self.root/"quality_logs")
    def query(self,sql,params=()):
        with closing(sqlite3.connect(self.db)) as conn:
            return conn.execute(sql,params).fetchall()
    def test_clean_passes_without_rejections(self):
        r=self.quality(self.stage("clean"))
        self.assertEqual(r["status"],"PASS")
        self.assertEqual(r["quarantined_rows"],0)
        self.assertEqual(sum(c["published_rows"] for c in r["reconciliation"].values()),22604)
    def test_dirty_passes_exact_expected_reject_counts(self):
        batch=self.stage("dirty")
        r=self.quality(batch)
        self.assertEqual(r["status"],"PASS")
        self.assertEqual(r["quarantined_rows"],11)
        self.assertEqual([c["quarantined"] for c in r["reconciliation"].values()],[0,3,5,3])
        self.assertEqual(sum(c["accepted"] for c in r["reconciliation"].values()),22604)
        self.assertEqual(self.query("SELECT COUNT(*) FROM quality_rejections WHERE quality_run_id=?",(r["run_id"],)),[(11,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM valid_leads WHERE batch_id=?",(batch,)),[(17097,)])
    def test_reconciliation_amounts_and_typed_values(self):
        r=self.quality(self.stage("dirty"))
        for c in r["reconciliation"].values(): self.assertTrue(c["count_reconciled"])
        for name,expected in (("campaign_daily.csv",15219646),("opportunities.csv",492849900)):
            c=r["reconciliation"][name]
            self.assertTrue(c["amount_reconciled"])
            self.assertEqual(c["accepted_cents"],expected)
            self.assertEqual(c["published_cents"],expected)
        self.assertEqual(self.query("SELECT DISTINCT typeof(spend_cents) FROM valid_campaign_daily"),[("integer",)])
    def test_multi_rule_row_quarantined_once(self):
        r=self.quality(self.stage("dirty"))
        row=self.query("SELECT rule_codes_json FROM quality_rejections WHERE quality_run_id=? AND source_file='campaign_daily.csv' AND raw_record_json LIKE '%-100%'",(r["run_id"],))
        self.assertEqual(len(row),1)
        self.assertEqual(set(json.loads(row[0][0])),{"NEGATIVE","DUPLICATE_KEY"})
    def test_severe_blocks_and_preserves_published_batch(self):
        good=self.stage("dirty")
        self.assertEqual(self.quality(good)["status"],"PASS")
        severe=self.stage("severe"); r=self.quality(severe)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertGreater(r["reconciliation"]["leads.csv"]["reject_rate"],.02)
        self.assertEqual(r["reconciliation"]["leads.csv"]["quarantined"],1716)
        self.assertEqual(self.query("SELECT batch_id FROM quality_publication"),[(good,)])
        for table in VALID.values():
            self.assertEqual(self.query(f"SELECT COUNT(*) FROM {table} WHERE batch_id=?",(severe,)),[(0,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM quality_rejections WHERE quality_run_id=?",(r["run_id"],)),[(1722,)])
    def test_rerun_does_not_duplicate_valid_rows(self):
        batch=self.stage("dirty")
        a=self.quality(batch); b=self.quality(batch)
        self.assertEqual((a["status"],b["status"]),("PASS","PASS"))
        self.assertNotEqual(a["run_id"],b["run_id"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM valid_leads WHERE batch_id=?",(batch,)),[(17097,)])
    def test_bad_campaign_master_blocks_even_under_threshold(self):
        batch=self.stage("clean")
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE stg_campaigns SET campaign_name='' WHERE batch_id=? AND campaign_id='C001'",(batch,))
            conn.commit()
        r=self.quality(batch,threshold=1.0)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertIn("campaigns.csv: invalid campaign master",r["gate_reasons"])
        self.assertGreater(r["reconciliation"]["leads.csv"]["quarantined"],0)
    def test_missing_batch_is_error(self):
        r=self.quality("missing")
        self.assertEqual(r["status"],"ERROR")
        self.assertIn("no matching staged batch",r["error"])
    def test_unparseable_money_excluded_from_numeric_sum_but_quarantined(self):
        batch=self.stage("clean")
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE stg_campaign_daily SET spend_cents='invalid' WHERE batch_id=? AND source_record_number=1",(batch,))
            conn.commit()
        r=self.quality(batch)
        self.assertEqual(r["status"],"PASS")
        c=r["reconciliation"]["campaign_daily.csv"]
        self.assertEqual(c["unparseable_money_rows"],1)
        self.assertEqual(c["quarantined"],1)
        self.assertTrue(c["amount_reconciled"])
    def test_publish_failure_rolls_back_and_preserves_old_batch(self):
        old=self.stage("clean")
        self.assertEqual(self.quality(old)["status"],"PASS")
        new=self.stage("dirty")
        def fail(conn,batch,accepted,counts):
            publish(conn,batch,accepted,counts)
            raise RuntimeError("simulated target failure")
        with patch("src.quality.publish",side_effect=fail):
            r=self.quality(new)
        self.assertEqual(r["status"],"ERROR")
        self.assertIn("simulated target failure",r["error"])
        self.assertEqual(self.query("SELECT batch_id FROM quality_publication"),[(old,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM valid_leads WHERE batch_id=?",(new,)),[(0,)])
    def test_strict_threshold_blocks_one_feed_not_aggregate(self):
        r=self.quality(self.stage("dirty"),threshold=.001)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertIn("campaign_daily.csv: rejection rate exceeds threshold",r["gate_reasons"])
    def test_export_contains_quarantine_row_lineage(self):
        r=self.quality(self.stage("dirty"))
        with (self.root/"quality_logs"/(r["run_id"]+"_quarantine.csv")).open(newline="",encoding="utf-8") as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),11)
        self.assertTrue(all(row["source_record_number"] and row["reasons"] for row in rows))
if __name__=="__main__": unittest.main()
