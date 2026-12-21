import json
import shutil
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from src.monitor import assess, monitor, parse_time, HEALTH_EXIT
from src.orchestrate import run_pipeline, exclusive_lock, atomic_json, file_hash
from src.scheduled_run import execute

ROOT=Path(__file__).resolve().parents[1]


class MonitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template_dir=tempfile.TemporaryDirectory()
        cls.base=Path(cls.template_dir.name)
        cls.first=run_pipeline(ROOT/"data/raw/dirty",cls.base)
        if cls.first["status"]!="SUCCESS":
            raise RuntimeError(cls.first)
        cls.now=parse_time(cls.first["finished_at"])+timedelta(minutes=1)

    @classmethod
    def tearDownClass(cls):
        cls.template_dir.cleanup()

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"workspace"
        shutil.copytree(self.base,self.root)
        self.current=self.root/"data/automation/Current_Dashboard.html"

    def codes(self,r):
        return {x["code"] for x in r["issues"]}

    def active(self,status="RUNNING",offset_minutes=1):
        dt=self.now+timedelta(minutes=offset_minutes)
        rid=dt.strftime("%Y%m%dT%H%M%S%fZ")+"-1234abcd"
        r={"run_id":rid,"status":status,"started_at":dt.isoformat(),"published":False,"steps":[]}
        if status!="RUNNING":r["finished_at"]=(dt+timedelta(seconds=1)).isoformat()
        atomic_json(self.root/"logs/automation"/(rid+".json"),r)
        return r

    def test_healthy_verified_release_and_static_report(self):
        r=monitor(self.root,at=self.now)
        self.assertEqual(r["status"],"HEALTHY",r)
        self.assertTrue(r["release"]["verified"])
        self.assertEqual(r["success_rate"],1)
        self.assertEqual(r["release"]["run_id"],self.first["run_id"])
        self.assertTrue((self.root/"data/monitoring/health.json").is_file())
        report=(self.root/"data/monitoring/Pipeline_Monitor.html").read_text()
        self.assertIn("Pipeline monitor",report)
        self.assertIn("Current_Dashboard.html",report)
        self.assertIn("HEALTHY",report)
        self.assertIn("@font-face",report)
        self.assertEqual(json.loads((self.root/"data/monitoring/health.json").read_text())["status"],"HEALTHY")

    def test_missed_schedule_freshness_sla(self):
        r=assess(self.root,max_age_hours=30,at=self.now+timedelta(hours=31))
        self.assertEqual(r["status"],"CRITICAL")
        self.assertIn("STALE_RELEASE",self.codes(r))
        self.assertTrue(r["release"]["verified"])
        self.assertGreater(r["release"]["age_hours"],30)

    def test_altered_current_html_is_critical(self):
        self.current.write_bytes(self.current.read_bytes()+b"\n<!-- changed -->")
        r=assess(self.root,at=self.now)
        self.assertEqual(r["status"],"CRITICAL")
        self.assertIn("RELEASE_INTEGRITY",self.codes(r))
        self.assertFalse(r["release"]["verified"])

    def test_missing_snapshot_artifact_is_critical(self):
        p=self.root/"data/automation/runs"/self.first["run_id"]/"report/CampaignDaily.csv"
        p.unlink()
        r=assess(self.root,at=self.now)
        self.assertIn("RELEASE_INTEGRITY",self.codes(r))
        self.assertTrue(any("CampaignDaily.csv" in x for x in r["release"]["errors"]))

    def test_missing_current_after_success_is_critical(self):
        self.current.unlink()
        r=assess(self.root,at=self.now)
        self.assertEqual(r["status"],"CRITICAL")
        self.assertIn("RELEASE_MISSING",self.codes(r))

    def test_running_and_timeout(self):
        self.active()
        r=assess(self.root,at=self.now+timedelta(minutes=2))
        self.assertEqual(r["status"],"RUNNING")
        r=assess(self.root,max_run_minutes=60,at=self.now+timedelta(minutes=70))
        self.assertEqual(r["status"],"CRITICAL")
        self.assertIn("RUN_TIMEOUT",self.codes(r))

    def test_busy_excluded_from_success_rate(self):
        self.active("BUSY")
        r=assess(self.root,at=self.now+timedelta(minutes=2))
        self.assertEqual(r["status"],"WARNING")
        self.assertEqual(r["success_rate"],1)
        self.assertIn("LOCK_CONTENTION",self.codes(r))

    def test_blocked_pipeline_and_restored_health(self):
        before=file_hash(self.current)
        blocked=execute(ROOT/"data/raw/severe",self.root)
        self.assertEqual(blocked["pipeline"]["status"],"BLOCKED")
        self.assertEqual(blocked["monitor"]["status"],"CRITICAL")
        self.assertEqual(blocked["exit_code"],2)
        self.assertIn("PIPELINE_BLOCKED",self.codes(blocked["monitor"]))
        self.assertEqual(file_hash(self.current),before)
        self.assertAlmostEqual(blocked["monitor"]["success_rate"],.5)
        recovered=execute(ROOT/"data/raw/dirty",self.root)
        self.assertEqual(recovered["exit_code"],0,recovered)
        self.assertEqual(recovered["monitor"]["status"],"HEALTHY")
        event=json.loads(Path(recovered["monitor"]["incident_event"]).read_text())
        self.assertEqual(event["type"],"RECOVERY")

    def test_incident_deduplication_and_recovery(self):
        old=self.current.read_bytes()
        self.current.write_bytes(old+b"<!-- changed -->")
        a=monitor(self.root,at=self.now)
        self.assertEqual(a["status"],"CRITICAL")
        self.assertIn("incident_event",a)
        b=monitor(self.root,at=self.now+timedelta(minutes=1))
        self.assertNotIn("incident_event",b)
        self.current.write_bytes(old)
        c=monitor(self.root,at=self.now+timedelta(minutes=2))
        self.assertEqual(c["status"],"HEALTHY")
        self.assertEqual(json.loads(Path(c["incident_event"]).read_text())["type"],"RECOVERY")
        self.assertEqual(len(list((self.root/"logs/monitoring/incidents").glob("*.json"))),2)

    def test_corrupt_audit_warns_and_does_not_claim_clean_health(self):
        (self.root/"logs/automation/broken.json").write_text("{bad json")
        r=assess(self.root,at=self.now)
        self.assertEqual(r["status"],"WARNING")
        self.assertIn("AUDIT_UNREADABLE",self.codes(r))
        self.assertEqual(len(r["audit_errors"]),1)

    def test_new_workspace_unknown_not_healthy(self):
        r=assess(self.root/"empty",at=self.now)
        self.assertEqual(r["status"],"UNKNOWN")
        self.assertIn("NO_RUNS",self.codes(r))
        self.assertIn("NO_RELEASE",self.codes(r))

    def test_concurrent_monitor_refused(self):
        with exclusive_lock(self.root/"data/monitoring/monitor.lock"):
            r=monitor(self.root,at=self.now)
        self.assertEqual(r["status"],"BUSY")

    def test_pending_release_audit_is_not_verified(self):
        log=self.root/"logs/automation"/(self.first["run_id"]+".json")
        r=json.loads(log.read_text())
        r["status"]="RUNNING";r["published"]=False;r.pop("finished_at",None)
        atomic_json(log,r)
        current=assess(self.root,at=self.now)
        self.assertEqual(current["status"],"RUNNING")
        self.assertFalse(current["release"]["verified"])
        stale=assess(self.root,at=self.now+timedelta(hours=2))
        self.assertIn("RELEASE_AUDIT_PENDING",self.codes(stale))

    def test_invalid_thresholds_rejected(self):
        with self.assertRaises(ValueError):assess(self.root,max_age_hours=0)
        with self.assertRaises(ValueError):assess(self.root,max_run_minutes=float("inf"))
        self.assertEqual(HEALTH_EXIT["CRITICAL"],1)

    def test_wrapper_keeps_pipeline_failure_code(self):
        with patch("src.scheduled_run.run_pipeline",return_value={"status":"BLOCKED"}),patch("src.scheduled_run.monitor",return_value={"status":"CRITICAL"}):
            self.assertEqual(execute()["exit_code"],2)

if __name__=="__main__":unittest.main()
