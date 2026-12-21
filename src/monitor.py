"""Phase 9: independent pipeline health, freshness and publication-integrity monitor."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from .orchestrate import (
    ROOT, DASHBOARD, REPORT_FILES, BI_FILES, PipelineBusy,
    atomic_bytes, atomic_json, exclusive_lock, file_hash,
)

HEALTH_EXIT = {"HEALTHY": 0, "RUNNING": 0, "CRITICAL": 1, "WARNING": 2, "UNKNOWN": 3, "BUSY": 3}
VALID_RUN = re.compile(r"^[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}$")
VALID_STATUSES = {"RUNNING","SUCCESS","FAILED","BLOCKED","BUSY"}
RUN_META = re.compile(rb'<meta name="pipeline-run-id" content="([^"]+)">')
HEX_SHA = re.compile(r"^[0-9a-f]{64}$")


def parse_time(value):
    if not isinstance(value, str):
        raise ValueError("missing timestamp")
    result = datetime.fromisoformat(value.replace("Z","+00:00"))
    if result.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return result.astimezone(timezone.utc)


def read_json(path):
    value=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value,dict):
        raise ValueError("expected a JSON object")
    return value


def read_runs(root):
    """A corrupt audit is reported, not silently interpreted as success."""
    runs, errors = [], []
    for path in (root/"logs/automation").glob("*.json"):
        try:
            r=read_json(path)
            rid=r.get("run_id")
            if not isinstance(rid,str) or not VALID_RUN.fullmatch(rid) or path.stem!=rid:
                raise ValueError("invalid run identity")
            if r.get("status") not in VALID_STATUSES:
                raise ValueError("invalid run status")
            if not isinstance(r.get("steps", []),list) or not isinstance(r.get("published",False),bool):
                raise ValueError("invalid audit fields")
            parse_time(r.get("started_at"))
            if r["status"]!="RUNNING":
                if parse_time(r.get("finished_at")) < parse_time(r["started_at"]):
                    raise ValueError("finish precedes start")
            runs.append(r)
        except (OSError,ValueError,TypeError) as exc:
            errors.append({"file":path.name,"error":str(exc)})
    runs.sort(key=lambda r:(parse_time(r["started_at"]),r["run_id"]),reverse=True)
    return runs,errors


def verify_release(root, runs):
    """Read the atomic released HTML, then check its immutable bundle."""
    result={"present":False,"verified":False,"run_id":None,"snapshot_date":None,
            "published_at":None,"errors":[]}
    current=root/"data/automation/Current_Dashboard.html"
    if not current.is_file():
        return result
    result["present"]=True
    try:
        content=current.read_bytes()
        match=RUN_META.search(content)
        if match is None:
            raise ValueError("current dashboard has no pipeline-run-id")
        rid=match.group(1).decode("ascii")
        if not VALID_RUN.fullmatch(rid):
            raise ValueError("invalid release run ID")
        result["run_id"]=rid
        directory=root/"data/automation/runs"/rid
        manifest=read_json(directory/"manifest.json")
        if manifest.get("run_id")!=rid:
            raise ValueError("manifest run ID mismatch")
        result["snapshot_date"]=manifest.get("snapshot_date")
        r=next((x for x in runs if x["run_id"]==rid),None)
        if r is None:
            result["errors"].append("release has no corresponding run audit")
        elif not r.get("published"):
            # A recent RUNNING publish can be observed in the tiny interval
            # after atomic release but before the pipeline updates its audit.
            result["audit_pending"]=r["status"]=="RUNNING"
            if not result["audit_pending"]:
                result["errors"].append("release audit does not record publication")
        elif r.get("finished_at"):
            result["published_at"]=r["finished_at"]
        if r and (r.get("batch_id"),r.get("quality_run_id"),r.get("warehouse_run_id")) != (
            manifest.get("batch_id"),manifest.get("quality_run_id"),manifest.get("warehouse_run_id")):
            result["errors"].append("release audit lineage differs from manifest")
        if r and r.get("status")=="RUNNING":
            result["audit_pending"]=True

        for folder,names,key in (("report",REPORT_FILES,"report_artifacts"),("bi",BI_FILES,"bi_artifacts")):
            expected=manifest.get(key)
            if not isinstance(expected,dict):
                raise ValueError("manifest is missing "+key)
            for name in names:
                expected_entry=expected.get(name)
                sha=expected_entry.get("sha256") if isinstance(expected_entry,dict) else None
                if not isinstance(sha,str) or not HEX_SHA.fullmatch(sha):
                    result["errors"].append(f"{folder}/{name}: invalid manifest fingerprint")
                    continue
                artifact=directory/folder/name
                try:
                    actual=file_hash(artifact)
                except OSError:
                    result["errors"].append(f"{folder}/{name}: missing or unreadable")
                    continue
                if actual!=sha:
                    result["errors"].append(f"{folder}/{name}: fingerprint mismatch")
                if folder=="report" and name==DASHBOARD and hashlib.sha256(content).hexdigest()!=sha:
                    result["errors"].append("current dashboard fingerprint mismatch")
        try:
            if file_hash(directory/"warehouse.sqlite")!=manifest.get("warehouse_sha256"):
                result["errors"].append("warehouse.sqlite: fingerprint mismatch")
        except OSError:
            result["errors"].append("warehouse.sqlite: missing or unreadable")
        result["verified"]=not result["errors"] and not result.get("audit_pending")
    except (OSError,ValueError,TypeError,UnicodeError) as exc:
        result["errors"].append(str(exc))
    return result


def assess(workspace=ROOT, max_age_hours=30, max_run_minutes=60, at=None):
    """Pure assessment: read audit/output state without updating files."""
    if not math.isfinite(max_age_hours) or max_age_hours<=0:
        raise ValueError("max_age_hours must be positive")
    if not math.isfinite(max_run_minutes) or max_run_minutes<=0:
        raise ValueError("max_run_minutes must be positive")
    root=Path(workspace).resolve()
    now=at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("assessment timestamp needs timezone")
    now=now.astimezone(timezone.utc)
    runs,errors=read_runs(root)
    release=verify_release(root,runs)
    if release["run_id"] and not any(r["run_id"]==release["run_id"] for r in runs):
        # The pipeline may have published between the audit read and opening
        # the current HTML. Take one fresh observation before raising an alert.
        runs,errors=read_runs(root)
        release=verify_release(root,runs)
    latest=runs[0] if runs else None
    effective=next((r for r in runs if r["status"]!="BUSY"),None)
    terminal=next((r for r in runs if r["status"] in {"SUCCESS","FAILED","BLOCKED"}),None)
    last_success=next((r for r in runs if r["status"]=="SUCCESS" and r.get("published") is True),None)
    issues=[]
    def issue(code,severity,message):
        issues.append({"code":code,"severity":severity,"message":message})
    if errors:
        issue("AUDIT_UNREADABLE","WARNING",f"{len(errors)} run audit file(s) unreadable or invalid.")
    if any(parse_time(r["started_at"])>now for r in runs):
        issue("CLOCK_SKEW","WARNING","At least one run starts in the future relative to the monitor clock.")
    if latest and latest["status"]=="BUSY":
        issue("LOCK_CONTENTION","WARNING","Latest attempt was skipped because another run held the pipeline lock.")
    running=bool(effective and effective["status"]=="RUNNING")
    stale_run=False
    if running:
        age=(now-parse_time(effective["started_at"])).total_seconds()/60
        stale_run=age>max_run_minutes
        if stale_run:issue("RUN_TIMEOUT","CRITICAL",f"Latest active run has remained RUNNING for {age:.1f} minutes.")
    if terminal and terminal["status"] in {"FAILED","BLOCKED"}:
        code="PIPELINE_BLOCKED" if terminal["status"]=="BLOCKED" else "PIPELINE_FAILED"
        issue(code,"CRITICAL",terminal.get("error") or f"Latest completed run is {terminal['status']}.")
    if release["present"]:
        if release["errors"]:
            issue("RELEASE_INTEGRITY","CRITICAL","; ".join(release["errors"]))
        if release.get("audit_pending") and (not running or stale_run):
            issue("RELEASE_AUDIT_PENDING","CRITICAL","Dashboard was released but its run audit did not finish.")
        if release["published_at"]:
            age=(now-parse_time(release["published_at"])).total_seconds()/3600
            release["age_hours"]=round(max(0,age),3)
            if age<0:
                issue("CLOCK_SKEW_RELEASE","WARNING","Release publication timestamp is in the future.")
            elif age>max_age_hours:
                issue("STALE_RELEASE","CRITICAL",f"Last released dashboard is {age:.1f} hours old; SLA is {max_age_hours:g} hours.")
        elif not release.get("audit_pending"):
            issue("RELEASE_TIMESTAMP_MISSING","CRITICAL","Cannot determine release time from the run audit.")
        if last_success and release["run_id"]!=last_success["run_id"] and not (
            running and release.get("audit_pending")):
            issue("RELEASE_MISMATCH","CRITICAL","Current HTML does not correspond to the last successful release.")
    elif last_success:
        issue("RELEASE_MISSING","CRITICAL","A successful run exists, but Current_Dashboard.html is missing.")
    elif not running:
        issue("NO_RELEASE","CRITICAL" if terminal else "UNKNOWN","No verified pipeline dashboard has been released yet.")
    if not runs:
        issue("NO_RUNS","UNKNOWN","No valid pipeline run audit found.")
    severity={x["severity"] for x in issues}
    status=next((x for x in ("CRITICAL","WARNING","UNKNOWN") if x in severity),"RUNNING" if running else "HEALTHY")
    history=[]
    for r in runs[:100]:
        history.append({
            "run_id":r["run_id"],"status":r["status"],"started_at":r["started_at"],
            "finished_at":r.get("finished_at"),"duration_seconds":r.get("duration_seconds"),
            "quarantined_rows":r.get("quarantined_rows"),"published":r.get("published",False),
            "steps":[{"name":str(x.get("name","")),"status":str(x.get("status","")),
                      "duration_seconds":x.get("duration_seconds")} for x in r.get("steps",[]) if isinstance(x,dict)],
        })
    counts={name:sum(r["status"]==name for r in runs) for name in sorted(VALID_STATUSES)}
    completed=counts["SUCCESS"]+counts["FAILED"]+counts["BLOCKED"]
    return {
        "status":status,"checked_at":now.isoformat(),"max_age_hours":max_age_hours,
        "max_run_minutes":max_run_minutes,"release":release,"issues":issues,
        "audit_errors":errors,"run_counts":counts,"total_runs":len(runs),
        "success_rate":(counts["SUCCESS"]/completed if completed else None),
        "latest_run":history[0] if history else None,
        "last_success_run_id":last_success["run_id"] if last_success else None,
        "history":history,
    }


def render_monitor(result):
    """Static, responsive operations report; no external assets or credentials."""
    def e(value):return html.escape(str(value if value is not None else "—"),quote=True)
    def stamp(value):
        return e(value.replace("T"," ")[:19]+" UTC") if value else "—"
    def duration(n):
        return f"{n:.1f} s" if isinstance(n,(int,float)) and math.isfinite(n) else "—"
    status=result["status"]
    release=result["release"]
    rate=result["success_rate"]
    counts=result["run_counts"]
    age=release.get("age_hours")
    age_text=f"{age:.1f}h" if age is not None else "—"
    status_color="good" if status=="HEALTHY" else "bad" if status=="CRITICAL" else "caution"
    def card(label,value,note,style=""):
        return f'<article class="card kpi {style}"><div class="label">{e(label)}</div><strong>{e(value)}</strong><p>{e(note)}</p></article>'
    total=card("Pipeline health",status,"Latest independent check",status_color)+card("Runs",result["total_runs"],f"{counts['SUCCESS']} successful; {counts['BLOCKED']} blocked") + card("Success rate",f"{rate:.1%}" if rate is not None else "—","SUCCESS / completed attempts") + card("Release age",age_text,f"SLA: {result['max_age_hours']:g} hours")
    if result["issues"]:
        issue_html="".join(f'<div class="issue"><b>{e(x["severity"])}</b><div><strong>{e(x["code"].replace("_"," ").title())}</strong><p>{e(x["message"])}</p></div></div>' for x in result["issues"])
    else:issue_html='<p class="muted">No active issues detected.</p>'
    rows=[]
    for r in result["history"]:
        rid=r["run_id"]
        row_color="good" if r["status"]=="SUCCESS" else "bad" if r["status"] in ("FAILED","BLOCKED") else "caution"
        step_text=" · ".join(f"{x['name']}: {x['status']}" for x in r["steps"]) or "—"
        rows.append(f'<tr><td><a href="../../logs/automation/{e(rid)}.json">{stamp(r["started_at"])}</a><small>{e(rid[-8:])}</small></td><td><span class="pill {row_color}">{e(r["status"])}</span></td><td>{duration(r["duration_seconds"])}</td><td>{e(r["quarantined_rows"])}</td><td>{e("Yes" if r["published"] else "No")}</td><td class="steps">{e(step_text)}</td></tr>')
    table="".join(rows) or '<tr><td colspan="6">No run history</td></tr>'
    checked=e(result["checked_at"].replace("T"," ")[:19]+" UTC")
    release_state="Verified" if release["verified"] else "Pending audit" if release.get("audit_pending") else "Not verified"
    try:
        template=(ROOT/"powerbi/dashboard_template.html").read_text(encoding="utf-8")
        font_css="\n".join(re.findall(r"@font-face\{[^}]+\}",template))
        license_match=re.search(r'<template id="dm-sans-font-license">.*?</template>',template,re.S)
        font_license=license_match.group(0) if license_match else ""
    except OSError:
        font_css=""
        font_license=""
    dashboard_link='<a class="button" href="../automation/Current_Dashboard.html">Open last released dashboard</a>' if release["present"] else '<span class="button">No released dashboard</span>'
    # The monitor is an operations view, not a replacement marketing dashboard.
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Marketing Intelligence | Pipeline monitor</title><style>
{font_css}
:root{{font-family:"DM Sans",system-ui,"Segoe UI",Arial,sans-serif;color:#40374F;background:#F8F7FC;font-size:15px}}
*{{box-sizing:border-box}}body{{margin:0}}main{{max-width:1280px;margin:0 auto;padding:28px 24px 45px}}
header{{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap}}h1{{margin:0;font-size:30px;letter-spacing:-.7px}}h2{{font-size:17px;margin:0 0 12px}}
p{{margin:4px 0;color:#6C6278;line-height:1.5}}.muted,small{{color:#6C6278}}small{{display:block;font-size:12px;margin-top:4px}}
a{{color:#705398;text-decoration:none;font-weight:650}}a:hover{{text-decoration:underline}}.button{{display:inline-block;border:1px solid #D8CDEA;border-radius:10px;background:#E4DCF5;padding:10px 15px;color:#503B75}}
.cards{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:20px 0 14px}}.card{{min-width:0;border:1px solid #E8E2EE;border-radius:14px;background:#fff;box-shadow:0 3px 12px #51436308;padding:16px}}
.kpi strong{{display:block;font-size:clamp(20px,3vw,27px);margin:10px 0 4px;overflow-wrap:anywhere}}.kpi p{{font-size:12px}}.label{{font-size:12px;font-weight:650;color:#645972}}
.good{{background:#D6EBE0;color:#31654D}}.bad{{background:#F5DCE5;color:#8E3850}}.caution{{background:#F7DFD2;color:#805229}}.pill{{border-radius:999px;padding:5px 9px;font-size:12px;font-weight:700;display:inline-block;white-space:nowrap}}
.panel-grid{{display:grid;grid-template-columns:1.15fr 1fr;gap:14px;margin:12px 0}}.issue{{display:flex;align-items:flex-start;gap:10px;padding:10px 0;border-bottom:1px solid #E8E2EE}}.issue b{{font-size:11px;color:#8E3850;padding:5px 6px;flex:none}}.issue p{{font-size:13px;overflow-wrap:anywhere}}
dl{{display:grid;grid-template-columns:minmax(100px,1fr) minmax(100px,1.25fr);gap:9px;margin:0;font-size:13px}}dt{{color:#6C6278}}dd{{margin:0;text-align:right;overflow-wrap:anywhere;font-weight:650}}
.table-scroll{{overflow-x:auto;max-width:100%;-webkit-overflow-scrolling:touch}}table{{border-collapse:collapse;width:100%;text-align:left;font-size:13px}}th,td{{padding:11px 9px;border-bottom:1px solid #E8E2EE;vertical-align:top}}th{{font-size:11px;text-transform:uppercase;background:#F3EFF8;white-space:nowrap}}td:first-child{{white-space:nowrap}}.steps{{min-width:220px;font-size:12px;color:#6C6278}}.caption{{font-size:12px;margin-top:12px}}
@media(max-width:900px){{.cards{{grid-template-columns:repeat(2,minmax(0,1fr))}}.panel-grid{{grid-template-columns:1fr}}}}
@media(max-width:480px){{main{{padding:17px 11px 30px}}h1{{font-size:24px}}.cards{{gap:8px}}.card{{padding:12px}}.kpi strong{{font-size:20px}}.kpi p{{font-size:11px}}.label{{font-size:12px}}.button{{width:100%;text-align:center}}header{{gap:9px}}}}
</style>{font_license}</head><body><main><header><div><h1>Pipeline monitor</h1><p>Marketing Intelligence · Checked {checked}</p></div>{dashboard_link}</header>
<section class="cards">{total}</section>
<div class="panel-grid"><section class="card"><h2>Active issues</h2>{issue_html}</section>
<section class="card"><h2>Current release</h2><dl><dt>Integrity</dt><dd>{e(release_state)}</dd><dt>Run ID</dt><dd>{e(release["run_id"])}</dd><dt>Snapshot date</dt><dd>{e(release["snapshot_date"])}</dd><dt>Published</dt><dd>{stamp(release["published_at"])}</dd><dt>Release age</dt><dd>{e(age_text)}</dd></dl><p class="caption">Publication freshness uses actual pipeline completion, not the historical sample-data date. The complete bundle is verified against its SHA-256 manifest.</p></section></div>
<section class="card"><h2>Run history</h2><div class="table-scroll" tabindex="0"><table><thead><tr><th>Started (UTC)</th><th>Status</th><th>Duration</th><th>Quarantined</th><th>Published</th><th>Steps</th></tr></thead><tbody>{table}</tbody></table></div><p class="caption">Latest 100 attempts. Open a run timestamp to inspect its local JSON audit.</p></section>
<p class="caption">Synthetic portfolio data. This report is refreshed by the local monitor task; reload to see the latest check. Local incident records are not email alerts.</p>
</main></body></html>"""


def monitor(workspace=ROOT, max_age_hours=30, max_run_minutes=60, at=None):
    root=Path(workspace).resolve()
    out=root/"data/monitoring"
    logs=root/"logs/monitoring"
    try:
        with exclusive_lock(out/"monitor.lock"):
            result=assess(root,max_age_hours,max_run_minutes,at)
            state_path=out/"incident_state.json"
            prior=[]
            if state_path.exists():
                try:
                    state=read_json(state_path)
                    prior=state.get("signature",[])
                    if not isinstance(prior,list) or not all(isinstance(x,str) for x in prior):raise ValueError("invalid signature")
                except (OSError,ValueError,TypeError):
                    prior=[]
                    result["issues"].append({"code":"MONITOR_STATE_UNREADABLE","severity":"WARNING","message":"Previous incident state could not be read; incident deduplication resets."})
                    if result["status"] not in ("CRITICAL","UNKNOWN"):result["status"]="WARNING"
            # Signature tracks issue types/severity, not changing messages or timestamps.
            signature=sorted(x["severity"]+":"+x["code"] for x in result["issues"])
            if signature!=prior:
                when=result["checked_at"].replace(":","").replace("+","").replace(".","")
                event={"type":"RECOVERY" if not signature else "INCIDENT_OPENED" if not prior else "INCIDENT_CHANGED",
                       "checked_at":result["checked_at"],"status":result["status"],"signature":signature,
                       "previous_signature":prior,"issues":result["issues"]}
                # Deterministic id for this state transition on this check.
                suffix=hashlib.sha256(json.dumps(event,sort_keys=True).encode()).hexdigest()[:10]
                event_path=logs/"incidents"/f"{when}-{suffix}.json"
                atomic_json(event_path,event)
                result["incident_event"]=str(event_path)
            atomic_bytes(out/"Pipeline_Monitor.html",render_monitor(result).encode("utf-8"))
            atomic_json(out/"health.json",result)
            atomic_json(state_path,{"signature":signature,"last_checked_at":result["checked_at"]})
            return result
    except PipelineBusy as exc:
        return {"status":"BUSY","error":str(exc),"issues":[]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace",default=str(ROOT))
    p.add_argument("--max-age-hours",type=float,default=30)
    p.add_argument("--max-run-minutes",type=float,default=60)
    a=p.parse_args()
    try:
        r=monitor(a.workspace,a.max_age_hours,a.max_run_minutes)
        print(json.dumps(r,ensure_ascii=False,indent=2))
        return HEALTH_EXIT.get(r["status"],1)
    except (OSError,ValueError) as exc:
        print("MONITOR FAILED:",exc,file=sys.stderr)
        return 1


if __name__=="__main__":
    sys.exit(main())
