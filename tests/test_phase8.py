import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.orchestrate import (
    DASHBOARD, EXIT_CODES, exclusive_lock, file_hash, run_pipeline,
)

ROOT = Path(__file__).resolve().parents[1]


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.dirty = ROOT / "data/raw/dirty"
        self.severe = ROOT / "data/raw/severe"
        self.current = self.root / "data/automation/Current_Dashboard.html"

    def run_dirty(self):
        return run_pipeline(self.dirty, self.root)

    def assert_alert(self, result):
        alert_path = self.root / "logs/automation/alerts" / (result["run_id"] + ".json")
        self.assertTrue(alert_path.is_file())
        alert = json.loads(alert_path.read_text())
        self.assertEqual(alert["status"], result["status"])
        return alert

    def test_success_publishes_verified_bundle(self):
        r = self.run_dirty()
        self.assertEqual(r["status"], "SUCCESS", r)
        self.assertTrue(r["published"])
        self.assertEqual([s["name"] for s in r["steps"]],
                         ["ingestion", "quality", "warehouse", "reporting", "publish"])
        self.assertEqual(r["campaign_days"], 720)
        self.assertEqual(r["totals"]["leads"], 17097)
        self.assertEqual(r["totals"]["revenue_cents"], 492849900)
        self.assertEqual(r["totals"]["spend_cents"], 15219646)
        self.assertIn(r["run_id"], self.current.read_text())
        report_dir = Path(r["report_directory"])
        self.assertEqual(self.current.read_bytes(), (report_dir / DASHBOARD).read_bytes())
        manifest = json.loads((Path(r["run_directory"]) / "manifest.json").read_text())
        self.assertEqual(manifest["quality_run_id"], r["quality_run_id"])
        self.assertEqual(manifest["report_artifacts"][DASHBOARD]["sha256"], file_hash(self.current))
        self.assertEqual(json.loads(Path(r["audit_path"]).read_text())["status"], "SUCCESS")
        self.assertTrue((Path(r["run_directory"]) / "warehouse.sqlite").is_file())

    def test_replay_is_idempotent_business_data(self):
        first = self.run_dirty()
        second = self.run_dirty()
        self.assertEqual(first["status"], "SUCCESS", first)
        self.assertEqual(second["status"], "SUCCESS", second)
        self.assertEqual(second["steps"][0]["status"], "SKIPPED")
        self.assertEqual(first["batch_id"], second["batch_id"])
        self.assertEqual(first["totals"], second["totals"])
        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertTrue(Path(first["run_directory"]).is_dir())

    def test_quality_block_preserves_last_good_release(self):
        first = self.run_dirty()
        before = self.current.read_bytes()
        bad = run_pipeline(self.severe, self.root)
        self.assertEqual(first["status"], "SUCCESS", first)
        self.assertEqual(bad["status"], "BLOCKED", bad)
        self.assertFalse(bad["published"])
        self.assertEqual([s["name"] for s in bad["steps"]], ["ingestion", "quality"])
        self.assertGreater(bad["quarantined_rows"], 0)
        self.assertEqual(before, self.current.read_bytes())
        self.assertTrue(self.assert_alert(bad)["gate_reasons"])

    def test_failed_reporting_does_not_release_candidate(self):
        first = self.run_dirty()
        self.assertEqual(first["status"], "SUCCESS", first)
        before = self.current.read_bytes()
        with patch("src.orchestrate.export", side_effect=OSError("simulated report failure")):
            bad = self.run_dirty()
        self.assertEqual(bad["status"], "FAILED", bad)
        self.assertEqual(bad["steps"][-1]["name"], "reporting")
        self.assertEqual(bad["steps"][-1]["status"], "FAILED")
        self.assertFalse(bad["published"])
        self.assertEqual(self.current.read_bytes(), before)
        self.assertIn("simulated report failure", self.assert_alert(bad)["message"])

    def test_publish_failure_preserves_previous_dashboard(self):
        from src.orchestrate import atomic_bytes as actual_atomic_bytes
        first = self.run_dirty()
        self.assertEqual(first["status"], "SUCCESS", first)
        before = self.current.read_bytes()
        def fail_current(path, content):
            if Path(path) == self.current:
                raise PermissionError("simulated locked dashboard")
            return actual_atomic_bytes(path, content)
        with patch("src.orchestrate.atomic_bytes", side_effect=fail_current):
            failed = self.run_dirty()
        self.assertEqual(failed["status"], "FAILED")
        self.assertFalse(failed["published"])
        self.assertEqual(failed["steps"][-1]["name"], "publish")
        self.assertEqual(before, self.current.read_bytes())
        self.assert_alert(failed)

    def test_missing_source_stops_at_ingestion(self):
        bad = run_pipeline(self.root / "does-not-exist", self.root)
        self.assertEqual(bad["status"], "FAILED", bad)
        self.assertEqual([s["name"] for s in bad["steps"]], ["ingestion"])
        self.assertFalse(self.current.exists())
        self.assert_alert(bad)

    def test_concurrent_run_is_refused(self):
        lock = self.root / "data/automation/pipeline.lock"
        with exclusive_lock(lock):
            r = self.run_dirty()
        self.assertEqual(r["status"], "BUSY", r)
        self.assertEqual(r["steps"], [])
        self.assert_alert(r)
        self.assertEqual(self.run_dirty()["status"], "SUCCESS")

    def test_wrong_report_identity_prevents_release(self):
        from src.reporting import export as real_export
        def wrong_identity(*args, **kwargs):
            r = real_export(*args, **kwargs)
            r["publication"]["quality_run_id"] = "other-run"
            return r
        with patch("src.orchestrate.export", side_effect=wrong_identity):
            failed = self.run_dirty()
        self.assertEqual(failed["status"], "FAILED")
        self.assertFalse(failed["published"])
        self.assertFalse(self.current.exists())
        self.assertIn("identity", failed["error"])

    def test_invalid_threshold_and_exit_codes(self):
        bad = run_pipeline(self.dirty, self.root, threshold=1.5)
        self.assertEqual(bad["status"], "FAILED")
        self.assertFalse(self.current.exists())
        self.assert_alert(bad)
        self.assertEqual(EXIT_CODES, {"SUCCESS":0,"FAILED":1,"BLOCKED":2,"BUSY":3})


if __name__ == "__main__":
    unittest.main()
