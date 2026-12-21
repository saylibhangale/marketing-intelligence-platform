import csv,json,re,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from src.ingest import ingest
from src.quality import process
from src.warehouse import build,build_marts,snapshot_from_staging,MARTS,DESIGN

ROOT=Path(__file__).resolve().parents[1]

class WarehouseTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.staging=self.root/"staging.sqlite"
        self.db=self.root/"warehouse.sqlite"
        self.bi=self.root/"bi"
    def stage(self,profile):
        result=ingest(ROOT/"data/raw"/profile,self.staging,self.root/"landing",self.root/"ingestion")
        self.assertIn(result["status"],("SUCCESS","SKIPPED"))
        return process(self.staging,result["batch_id"],logs=self.root/"quality")
    def load(self):
        return build(self.staging,self.db,self.bi,self.root/"warehouse_logs")
    def query(self,sql,params=()):
        with closing(sqlite3.connect(self.db)) as conn: return conn.execute(sql,params).fetchall()
    def test_dimensions_and_facts_reconcile(self):
        q=self.stage("dirty"); self.assertEqual(q["status"],"PASS")
        r=self.load(); self.assertEqual(r["status"],"SUCCESS")
        self.assertEqual(r["batch_id"],q["batch_id"])
        self.assertEqual(r["fact_reconciliation"]["dim_date"]["actual"],90)
        self.assertEqual(r["fact_reconciliation"]["dim_customer"]["actual"],15005)
        self.assertEqual(r["fact_reconciliation"]["dim_campaign"]["actual"],8)
        self.assertEqual(r["fact_reconciliation"]["fact_lead"]["actual"],17097)
        self.assertEqual(r["fact_reconciliation"]["fact_opportunity"]["actual"],4779)
    def test_cohort_grain_and_financial_reconciliation(self):
        self.stage("dirty"); r=self.load()
        self.assertTrue(r["mart_reconciliation"]["passed"])
        a=r["mart_reconciliation"]["actual"]
        self.assertEqual(a["leads"],17097)
        self.assertEqual(a["won_leads"],1358)
        self.assertEqual(a["won_deals"],1449)
        self.assertEqual(a["spend_cents"],15219646)
        self.assertEqual(a["revenue_cents"],492849900)
        self.assertEqual(self.query("SELECT COUNT(*) FROM mart_campaign_cohort_daily"),[(720,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM (SELECT campaign_id,report_date FROM mart_campaign_cohort_daily GROUP BY campaign_id,report_date HAVING COUNT(*)>1)"),[(0,)])
    def test_blocked_snapshot_cannot_replace_trusted_batch(self):
        good=self.stage("dirty"); self.assertEqual(self.load()["status"],"SUCCESS")
        bad=self.stage("severe"); self.assertEqual(bad["status"],"BLOCKED")
        second=self.load()
        self.assertEqual(second["batch_id"],good["batch_id"])
        self.assertEqual(second["status"],"SUCCESS")
        self.assertEqual(self.query("SELECT COUNT(*) FROM fact_lead"),[(17097,)])
    def test_rerun_idempotency(self):
        self.stage("clean"); first=self.load(); second=self.load()
        self.assertEqual(first["status"],"SUCCESS")
        self.assertEqual(first["batch_id"],second["batch_id"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM fact_lead"),[(17097,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM warehouse_runs"),[(2,)])
    def test_warehouse_rollback_preserves_prior_batch_and_mart(self):
        old=self.stage("clean"); self.assertEqual(self.load()["status"],"SUCCESS")
        self.stage("dirty")
        def fail(conn):
            build_marts(conn)
            raise RuntimeError("simulated mart materialization failure")
        with patch("src.warehouse.build_marts",side_effect=fail):
            r=self.load()
        self.assertEqual(r["status"],"FAILED")
        self.assertEqual(self.query("SELECT batch_id FROM warehouse_publication"),[(old["batch_id"],)])
        self.assertEqual(self.query("SELECT SUM(leads) FROM mart_campaign_cohort_daily"),[(17097,)])
    def test_no_pass_is_not_loaded(self):
        self.assertEqual(self.stage("severe")["status"],"BLOCKED")
        r=self.load()
        self.assertEqual(r["status"],"FAILED")
        self.assertIn("successfully published quality batch",r["error"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM fact_lead"),[(0,)])
    def test_bi_exports_and_publication_manifest(self):
        q=self.stage("dirty"); self.assertEqual(self.load()["status"],"SUCCESS")
        for mart in MARTS: self.assertTrue((self.bi/(mart+".csv")).is_file())
        with (self.bi/"mart_campaign_cohort_daily.csv").open(newline="",encoding="utf-8") as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),720)
        self.assertEqual(sum(int(r["leads"]) for r in rows),17097)
        self.assertEqual(json.loads((self.bi/"publication.json").read_text())["batch_id"],q["batch_id"])
    def test_kpis_weighted_and_roas_paid_only(self):
        self.stage("clean"); self.assertEqual(self.load()["status"],"SUCCESS")
        for ch,sqls,mqls,rate,roi,revenue,spend,roas in self.query("SELECT channel,sqls,mqls,mql_to_sql_rate,campaign_roi_proxy,revenue_cents,spend_cents,roas FROM mart_channel_summary"):
            self.assertAlmostEqual(rate,sqls/mqls)
            self.assertAlmostEqual(roi,(revenue-spend)/spend)
            if ch in ("Paid Search","Paid Social"): self.assertAlmostEqual(roas,revenue/spend)
            else: self.assertIsNone(roas)
        self.assertEqual(self.query("SELECT MIN(revenue_rank) FROM mart_campaign_summary"),[(1,)])
    def test_missing_spend_is_not_treated_as_zero(self):
        self.stage("dirty")
        with closing(sqlite3.connect(self.staging)) as conn:
            batch=conn.execute("SELECT batch_id FROM quality_publication").fetchone()[0]
            conn.execute("DELETE FROM valid_campaign_daily WHERE batch_id=? AND campaign_id='C001' AND activity_date='2026-09-01'",(batch,))
            conn.commit()
        # An unauthorized edit to validated tables cannot bypass financial/count reconciliation.
        r=self.load(); self.assertEqual(r["status"],"FAILED")
        self.assertIn("validated count",r["error"])
        # Independently prove the missing-spend math without corrupting trusted data.
        self.stage("clean"); self.assertEqual(self.load()["status"],"SUCCESS")
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("DELETE FROM fact_campaign_daily WHERE campaign_id='C001' AND activity_date='2026-09-01'")
            build_marts(conn); conn.commit()
        self.assertEqual(self.query("SELECT missing_spend_days,spend_cents,cost_per_lead_usd,campaign_roi_proxy FROM mart_campaign_summary WHERE campaign_id='C001'"),[(1,None,None,None)])
    def test_dbt_sql_models_and_singular_tests_equivalent_locally(self):
        self.stage("dirty"); self.assertEqual(self.load()["status"],"SUCCESS")
        map_names={"stg_campaigns":"dim_campaign","stg_campaign_daily":"fact_campaign_daily","stg_leads":"fact_lead","stg_opportunities":"fact_opportunity"}
        def render(sql):
            return re.sub(r"\{\{\s*ref\('([^']+)'\)\s*\}\}",lambda m:map_names.get(m.group(1),m.group(1)),sql)
        with closing(sqlite3.connect(self.db)) as conn:
            for model,source in MARTS.items():
                sql=render((ROOT/"dbt/models/marts"/(model+".sql")).read_text())
                self.assertEqual(sql,(DESIGN/source).read_text())
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM ("+sql+") model").fetchone(),conn.execute("SELECT COUNT(*) FROM "+model).fetchone())
            for test in (ROOT/"dbt/tests").glob("*.sql"):
                self.assertEqual(conn.execute(render(test.read_text())).fetchall(),[],test.name)
    def test_failed_export_is_reported(self):
        self.stage("clean")
        with patch("src.warehouse.export_marts",side_effect=OSError("simulated export failure")):
            r=self.load()
        self.assertEqual(r["status"],"SUCCESS")
        self.assertIn("simulated export failure",r["export_warning"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM fact_lead"),[(17097,)])
if __name__=="__main__": unittest.main()
