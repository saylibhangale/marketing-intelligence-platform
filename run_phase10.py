"""Phase 10: reproducible portfolio demonstration in an isolated workspace."""
from __future__ import annotations

import csv
import html
import json
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter

from src.monitor import assess, monitor, parse_time
from src.orchestrate import atomic_json, atomic_bytes, file_hash
from src.scheduled_run import execute

ROOT = Path(__file__).resolve().parent
METRICS = ("leads", "mqls", "sqls", "won_leads", "won_deals", "revenue_cents",
           "impressions", "clicks", "spend_cents")


def require(value, message):
    if not value:
        raise RuntimeError(message)


def fact_totals(warehouse):
    """Compute KPI totals directly from facts, independently of the report mart."""
    require(Path(warehouse).is_file(), "Warehouse missing")
    with closing(sqlite3.connect(Path(warehouse).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        leads, mqls, sqls = db.execute(
            "SELECT COUNT(*), COUNT(mql_date), COUNT(sql_date) FROM fact_lead"
        ).fetchone()
        won_leads, won_deals, revenue = db.execute(
            "SELECT COUNT(DISTINCT lead_id), COUNT(*), COALESCE(SUM(won_revenue_cents),0) "
            "FROM fact_opportunity WHERE status='WON'"
        ).fetchone()
        impressions, clicks, spend = db.execute(
            "SELECT COALESCE(SUM(impressions),0), COALESCE(SUM(clicks),0), "
            "COALESCE(SUM(spend_cents),0) FROM fact_campaign_daily"
        ).fetchone()
    return dict(zip(METRICS, (leads,mqls,sqls,won_leads,won_deals,revenue,impressions,clicks,spend)))


def csv_totals(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        require(set(METRICS + ("spend_missing", "campaign_id", "report_date")).issubset(reader.fieldnames or []),
                "CSV missing required columns")
        totals = dict.fromkeys(METRICS, 0)
        seen = set()
        for row in reader:
            key = (row["campaign_id"],row["report_date"])
            require(key not in seen, "Duplicate report grain")
            seen.add(key)
            require(int(row["spend_missing"]) == 0, "Demo expects complete spend coverage")
            for field in METRICS:
                totals[field] += int(row[field])
        require(seen, "Empty campaign extract")
    return totals, len(seen)


def reconcile(run):
    base = Path(run["run_directory"])
    facts = fact_totals(base / "warehouse.sqlite")
    exported, count = csv_totals(base / "report/CampaignDaily.csv")
    require(facts == exported, "Independent fact aggregates differ from CSV")
    require(all(run["totals"][k] == v for k,v in facts.items()), "Facts differ from report totals")
    require(count == run["campaign_days"], "Campaign-day count mismatch")
    require(facts["leads"] >= 10000, "Demo did not reach the target lead count")
    return facts


def event_type(health):
    path = health.get("incident_event")
    require(path, "Expected incident transition was not recorded")
    return json.loads(Path(path).read_text(encoding="utf-8"))["type"]


def run_summary(result, scenario):
    p, m = result["pipeline"], result["monitor"]
    return {"scenario":scenario, "run_id":p["run_id"], "pipeline":p["status"],
            "health":m["status"], "published":p["published"], "exit_code":result["exit_code"],
            "seconds":p["duration_seconds"], "quarantined":p.get("quarantined_rows",0),
            "steps":[{"name":s["name"],"status":s["status"],"seconds":s.get("duration_seconds")} for s in p["steps"]]}


def test_summary(output):
    matches = re.findall(r"^Ran (\d+) tests? in ([\d.]+)s\s*$", output, re.MULTILINE)
    require(matches and re.search(r"^OK\s*$", output, re.MULTILINE),
            "Test suite did not report unconditional success")
    return {"passed": int(matches[-1][0]), "seconds": float(matches[-1][1])}


def render(evidence):
    esc = lambda x: html.escape(str(x),quote=True)
    m = evidence["totals"]
    rows = "".join("<tr>" + "".join(f"<td>{esc(r[k])}</td>" for k in
                    ("scenario","pipeline","health","quarantined","seconds")) + "</tr>" for r in evidence["runs"])
    check_rows = "".join(f"<li>{esc(c)}</li>" for c in evidence["checks"])
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Marketing Intelligence • Project evidence</title><style>
*{{box-sizing:border-box}}body{{font:15px/1.6 system-ui,sans-serif;background:#f8f7fc;color:#30283c;margin:0}}main{{max-width:1000px;margin:auto;padding:28px 18px}}h1{{font-size:clamp(25px,4vw,38px);line-height:1.15}}h2{{font-size:21px}}p{{color:#625970}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}}.card,section{{border:1px solid #e7deef;border-radius:14px;background:white;padding:18px;margin:12px 0}}.card strong{{display:block;font-size:25px;color:#315f49}}a{{color:#634b8a}}nav{{display:flex;gap:18px;flex-wrap:wrap}}.table{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;text-align:left}}td,th{{padding:10px;border-bottom:1px solid #e7deef}}small{{color:#625970}}
</style><main><p>PHASE 10 • SYNTHETIC DATA PORTFOLIO</p><h1>Marketing Intelligence &amp; Automated Data Quality Platform</h1>
<p>Reproducible local Python and SQL demonstration • {esc(evidence["generated_utc"])}</p>
<div class="cards"><div class="card">Tests passed<strong>{evidence["tests"]["passed"]}</strong></div><div class="card">Validated leads<strong>{m["leads"]:,}</strong></div><div class="card">Accepted marketing spend<strong>${m["spend_cents"]/100:,.2f}</strong></div><div class="card">Attributed won revenue<strong>${m["revenue_cents"]/100:,.2f}</strong></div></div>
<section><h2>Explore the demonstration</h2><nav><a href="data/automation/Current_Dashboard.html">Marketing dashboard</a><a href="data/monitoring/Pipeline_Monitor.html">Operations monitor</a><a href="evidence.json">Evidence JSON</a><a href="regression_tests.txt">Test log</a></nav><p>Revenue is attributed to lead acquisition cohorts. It is synthetic, not measured business impact.</p></section>
<section><h2>Operational scenarios</h2><div class="table"><table><thead><tr><th>Scenario</th><th>Pipeline</th><th>Monitor</th><th>Quarantine rows</th><th>Seconds</th></tr></thead><tbody>{rows}</tbody></table></div><p>One deliberate bad batch exercises the rejection path; it is not a production incident.</p></section>
<section><h2>Verified controls</h2><ul>{check_rows}</ul></section>
<section><h2>Scope</h2><p>SQLite, Python, SQL, generated HTML and local monitoring are verified. Native Power BI, PostgreSQL/dbt runtime, Windows task registration, Airflow, cloud scheduling and external notifications must be verified independently. This is not an employer deployment.</p><small>Timing depends on the machine and workload.</small></section></main></html>"""


def main():
    if sys.version_info < (3,10):
        print("Python 3.10+ is required.")
        return 1
    started=perf_counter()
    root=ROOT/"demo/phase10"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    root.mkdir(parents=True,exist_ok=False)
    print("Phase 10 isolated evidence folder:",root,flush=True)
    try:
        dirty, severe = ROOT/"data/raw/dirty",ROOT/"data/raw/severe"
        good=execute(dirty,root)
        require(good["exit_code"]==0 and good["monitor"]["status"]=="HEALTHY" and good["monitor"]["release"]["verified"],"Healthy run failed")
        facts=reconcile(good["pipeline"])
        current=Path(good["pipeline"]["current_dashboard"])
        digest=file_hash(current)
        print("PASS: healthy publication and independent SQL-to-CSV reconciliation.",flush=True)
        bad=execute(severe,root)
        require(bad["pipeline"]["status"]=="BLOCKED" and bad["exit_code"]!=0 and not bad["pipeline"]["published"] and bad["monitor"]["status"]=="CRITICAL" and file_hash(current)==digest,
                "Quality block, monitor or last-good preservation failed")
        require(event_type(bad["monitor"])=="INCIDENT_OPENED","Missing incident open")
        again=monitor(root)
        require(again["status"]=="CRITICAL" and "incident_event" not in again,"Incident was duplicated")
        print("PASS: severe input blocked; dashboard unchanged; incident deduplicated.",flush=True)
        recovered=execute(dirty,root)
        require(recovered["exit_code"]==0 and recovered["monitor"]["status"]=="HEALTHY" and recovered["monitor"]["release"]["verified"],"Recovery failed")
        require(event_type(recovered["monitor"])=="RECOVERY","Recovery event missing")
        require(recovered["pipeline"]["batch_id"]==good["pipeline"]["batch_id"] and
                recovered["pipeline"]["steps"][0]["status"]=="SKIPPED" and reconcile(recovered["pipeline"])==facts,
                "Replay changes verified facts or is not skipped")
        delayed=assess(root,at=parse_time(recovered["monitor"]["release"]["published_at"])+timedelta(hours=31))
        require(delayed["status"]=="CRITICAL" and any(i["code"]=="STALE_RELEASE" for i in delayed["issues"]),
                "Missed-run simulation failed")
        require(assess(root)["status"]=="HEALTHY","Simulation changed live health")
        print("PASS: safe replay, recovery, artifact integrity and stale-release simulation.",flush=True)
        print("Running the complete regression suite. Please wait.",flush=True)
        done=subprocess.run([sys.executable,"-m","unittest","discover","-s","tests","-v"],cwd=ROOT,
                            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
        atomic_bytes(root/"regression_tests.txt",done.stdout.encode("utf-8"))
        print(done.stdout.rstrip(),flush=True)
        require(done.returncode==0,"Regression suite failed.")
        tests=test_summary(done.stdout)
        evidence={"status":"PASS","generated_utc":datetime.now(timezone.utc).isoformat(),
                  "data":"Deterministic fictional marketing data","tests":tests,
                  "totals":facts,"runs":[run_summary(good,"Valid dirty fixture"),run_summary(bad,"Severe quality failure"),run_summary(recovered,"Replay and recovery")],
                  "checks":["Independent warehouse fact, campaign-day CSV and published KPI totals match",
                            "At least 10,000 leads; no duplicate campaign-day grain; complete spend coverage",
                            "Severe quality failure preserves the last-good dashboard byte-for-byte",
                            "Incident opened, repeated check deduplicated, recovery recorded",
                            "Replay skipped repeat ingestion and preserves all KPI totals",
                            "Release artifacts reverified; simulated 31-hour stale release flagged",
                            "Full regression suite passed"],
                  "dashboard_sha256":file_hash(current),"elapsed_seconds":round(perf_counter()-started,3)}
        atomic_json(root/"evidence.json",evidence)
        atomic_bytes(root/"index.html",render(evidence).encode("utf-8"))
        print("PHASE 10 COMPLETE - portfolio demo and regression evidence verified.",flush=True)
        print("Open:",root/"index.html",flush=True)
        return 0
    except Exception as exc:
        atomic_json(root/"failure.json",{"status":"FAIL","error":str(exc)})
        print("PHASE 10 FAILED -",exc,flush=True)
        return 1


if __name__=="__main__":
    sys.exit(main())
