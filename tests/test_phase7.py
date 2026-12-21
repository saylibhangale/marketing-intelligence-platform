import csv,json,re,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from src.ingest import ingest
from src.quality import process
from src.warehouse import build
from src.reporting import extract,export,summarize

ROOT=Path(__file__).resolve().parents[1]
class ReportingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.root=Path(cls.temp.name)
        cls.stage=cls.root/"staging.sqlite";cls.warehouse=cls.root/"warehouse.sqlite";cls.out=cls.root/"report"
        for profile,expected in (("dirty","PASS"),("severe","BLOCKED")):
            r=ingest(ROOT/"data/raw"/profile,cls.stage,cls.root/"landing",cls.root/"ingestion")
            q=process(cls.stage,r["batch_id"],logs=cls.root/"quality")
            assert q["status"]==expected
            if expected=="PASS":cls.good=q
            else:cls.bad=q
        result=build(cls.stage,cls.warehouse,cls.root/"bi",cls.root/"wlogs")
        assert result["status"]=="SUCCESS"
        cls.report=export(cls.warehouse,cls.stage,cls.out)
        cls.data=extract(cls.warehouse,cls.stage)
    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()
    def read(self,name):
        with (self.out/(name+".csv")).open(newline="",encoding="utf-8") as f:return list(csv.DictReader(f))
    def test_curated_marketing_data_matches_trusted_snapshot(self):
        self.assertEqual(self.report["publication"]["batch_id"],self.good["batch_id"])
        self.assertEqual(len(self.read("CampaignDaily")),720)
        t=self.report["totals"]
        self.assertEqual((t["leads"],t["won_leads"],t["won_deals"],t["revenue_cents"],t["spend_cents"]),(17097,1358,1449,492849900,15219646))
    def test_rates_are_ratios_of_sums(self):
        t=summarize(self.data["mart"])
        self.assertAlmostEqual(t["mql_to_sql"],5510/10267)
        self.assertAlmostEqual(t["cost_per_lead"],152196.46/17097)
        self.assertAlmostEqual(t["roi_proxy"],(492849900-15219646)/15219646)
    def test_missing_spend_returns_undefined_metrics(self):
        rows=[dict(self.data["mart"][0])]
        rows[0]["spend_cents"]=None;rows[0]["spend_missing"]=1
        result=summarize(rows)
        self.assertIsNone(result["spend_cents"]);self.assertIsNone(result["cost_per_lead"]);self.assertIsNone(result["roi_proxy"])
    def test_audit_rows_separate_runs(self):
        runs={r["quality_run_id"]:r for r in self.read("QualityRuns")}
        self.assertEqual(runs[self.good["run_id"]]["status"],"PASS")
        self.assertEqual(runs[self.bad["run_id"]]["status"],"BLOCKED")
        self.assertEqual(runs[self.good["run_id"]]["is_published"],"1")
        self.assertEqual(runs[self.bad["run_id"]]["is_published"],"0")
        detail=[r for r in self.read("QualitySources") if r["quality_run_id"]==self.bad["run_id"] and r["source_file"]=="leads.csv"][0]
        self.assertEqual((int(detail["quarantined"]),int(detail["published_rows"])),(1716,0))
    def test_quarantine_lineage_and_no_raw_payload(self):
        rows=self.read("QualityRejections")
        self.assertEqual(len(rows),1733)
        self.assertTrue(all(r["rule_codes"] and r["source_record_number"] for r in rows))
        self.assertNotIn("raw_record_json",rows[0])
    def test_report_extract_csv_and_warehouse_reconciliation(self):
        self.assertEqual(len(self.read("WarehousePublication")),1)
        self.assertTrue(all(r["matched"]=="1" and r["expected"]==r["actual"] for r in self.read("WarehouseReconciliation")))
        self.assertEqual(len(self.read("QualitySources")),8)
    def test_html_has_standalone_payload_and_all_report_pages(self):
        html=(self.out/"Marketing_Intelligence_Dashboard.html").read_text()
        data=json.loads(re.search(r"const payload=(.*?);\nconst \$",html,re.S).group(1))
        self.assertEqual(len(data["mart"]),720)
        for p in ("Executive overview","Marketing analytics","Data quality monitoring"): self.assertIn(p,html)
        self.assertNotIn("/*__PAYLOAD__*/",html)
        self.assertNotIn("<script src=",html)
    def test_html_has_read_only_snapshot_before_javascript(self):
        html=(self.out/"Marketing_Intelligence_Dashboard.html").read_text()
        initial=html.split("<script>",1)[0]
        self.assertIn('class="preview-mode"',initial)
        self.assertIn('id="previewNotice"',initial)
        self.assertIn('id="mobileFiltersToggle"',initial)
        self.assertIn('id="quickLinksToggle"',initial)
        self.assertIn('id="execCards"><div class="kpi strong">',initial)
        self.assertIn("$4,928,499",initial)
        self.assertIn("$152,196.46",initial)
        self.assertIn("17,097",initial)
        self.assertIn('class="static-trend"',initial)
        self.assertIn('id="start" type="date" value="2026-09-01"',initial)
        self.assertNotIn("/*__INITIAL_",html)
        self.assertIn("document.documentElement.classList.remove('preview-mode')",html)
    def test_missing_warehouse_fails(self):
        with self.assertRaisesRegex(ValueError,"Run Phase 6"):
            extract(self.root/"missing.sqlite",self.stage)
if __name__=="__main__":unittest.main()
