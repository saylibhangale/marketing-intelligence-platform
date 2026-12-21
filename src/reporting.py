"""Phase 7: export report-ready tables, quality audit and a portable three-page dashboard."""
from __future__ import annotations
import argparse,csv,json,sqlite3,sys
from contextlib import closing
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
NUMERIC=("leads","mqls","sqls","won_leads","won_deals","revenue_cents","impressions","clicks","spend_cents","spend_missing")
MART_FIELDS=("report_date","campaign_id","campaign_name","channel","region",*NUMERIC)
RUN_FIELDS=("quality_run_id","batch_id","started_at","finished_at","status","snapshot_date","threshold","quarantined_rows","is_published","is_current_quality","gate_reasons","error")
SOURCE_FIELDS=("quality_run_id","source_file","raw","accepted","quarantined","published_rows","count_reconciled","reject_rate","accepted_cents","published_cents","amount_reconciled","unparseable_money_rows")
REJECT_FIELDS=("quality_run_id","source_file","source_record_number","rule_codes","reasons")
def write_csv(path,fields,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    with tmp.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
        w.writeheader();w.writerows(rows)
    tmp.replace(path)

def extract(warehouse,staging):
    if not Path(warehouse).is_file() or not Path(staging).is_file(): raise ValueError("Run Phase 6 first")
    with closing(sqlite3.connect(warehouse)) as wh:
        wh.row_factory=sqlite3.Row
        wh.execute("BEGIN")
        row=wh.execute("SELECT batch_id,quality_run_id,snapshot_date,published_at FROM warehouse_publication WHERE singleton=1").fetchone()
        if row is None: raise ValueError("No warehouse publication")
        publication=dict(row)
        mart=[dict(r) for r in wh.execute("SELECT * FROM mart_campaign_cohort_daily ORDER BY report_date,campaign_id")]
        audit=wh.execute("SELECT report_json FROM warehouse_runs WHERE run_id=(SELECT warehouse_run_id FROM warehouse_publication WHERE singleton=1)").fetchone()
        audit=json.loads(audit[0])
        if audit["status"]!="SUCCESS" or audit["batch_id"]!=publication["batch_id"]: raise ValueError("warehouse publication audit mismatch")
        for k in ("leads","mqls","sqls","won_leads","won_deals","revenue_cents","spend_cents"):
            if sum(r[k] or 0 for r in mart)!=audit["mart_reconciliation"]["actual"][k]:
                raise ValueError("mart total differs from publication audit: "+k)
    runs=[]; sources=[]; rejects=[]
    with closing(sqlite3.connect(staging)) as st:
        st.row_factory=sqlite3.Row
        st.execute("BEGIN")
        current=st.execute("SELECT quality_run_id FROM quality_publication WHERE singleton=1").fetchone()
        current=current[0] if current else None
        for row in st.execute("SELECT * FROM quality_runs ORDER BY started_at DESC"):
            r=dict(row); details=json.loads(r.pop("report_json"))
            r.update(snapshot_date=details.get("snapshot_date"),threshold=details.get("threshold"),
                     quarantined_rows=details.get("quarantined_rows"),
                     is_published=int(r["quality_run_id"]==publication["quality_run_id"]),
                     is_current_quality=int(r["quality_run_id"]==current),
                     gate_reasons=" | ".join(details.get("gate_reasons",[])),error=details.get("error"))
            runs.append(r)
            for name,c in details.get("reconciliation",{}).items():
                item={"quality_run_id":r["quality_run_id"],"source_file":name}
                item.update(c)
                for key in ("count_reconciled","amount_reconciled"):
                    if key in item:item[key]=int(item[key])
                sources.append(item)
        for row in st.execute("SELECT quality_run_id,source_file,source_record_number,rule_codes_json,reasons_json FROM quality_rejections ORDER BY quality_run_id,source_file,source_record_number"):
            rejects.append({"quality_run_id":row[0],"source_file":row[1],"source_record_number":row[2],
                            "rule_codes":" | ".join(json.loads(row[3])),"reasons":" | ".join(json.loads(row[4]))})
    published=next((r for r in runs if r["is_published"]),None)
    if not published or published["status"]!="PASS" or published["batch_id"]!=publication["batch_id"]:
        raise ValueError("warehouse quality run missing or not PASS")
    return {"mart":mart,"publication":publication,"runs":runs,"sources":sources,"rejects":rejects,"warehouse_audit":audit}

def summarize(rows):
    totals={k:sum(r[k] or 0 for r in rows) for k in NUMERIC}
    complete=bool(rows) and totals["spend_missing"]==0
    spend=totals["spend_cents"] if complete else None
    def div(a,b):return a/b if a is not None and b not in (0,None) else None
    return {**totals,"spend_cents":spend,"mql_to_sql":div(totals["sqls"],totals["mqls"]),
            "lead_to_win":div(totals["won_leads"],totals["leads"]),
            "cost_per_lead":div(spend/100 if spend is not None else None,totals["leads"]),
            "roi_proxy":div(totals["revenue_cents"]-spend if spend is not None else None,spend)}

def initial_preview(template,payload):
    """Render the trusted executive snapshot before JavaScript runs.
    File viewers can display the same figures without simulating filters.
    """
    from collections import defaultdict
    from decimal import Decimal,ROUND_HALF_UP
    from html import escape
    rows=payload["mart"];t=summarize(rows)
    def e(v):return escape(str(v),quote=True)
    def whole(v):return "—" if v is None else f"{v:,}"
    def usd(v,decimals=0):
        if v is None:return "—"
        d=(Decimal(v)/100).quantize(Decimal("0.01") if decimals else Decimal("1"),rounding=ROUND_HALF_UP)
        return f"${d:,.{decimals}f}"
    def pct(v):return "—" if v is None else f"{v*100:.2f}%"
    def card(label,value,note="",style=""):
        return f'<div class="kpi {style}"><div class="kpi-title">{e(label)}<span class="dot"></span></div><div class="kpi-value">{e(value)}</div><div class="kpi-note">{e(note)}</div></div>'
    campaigns=defaultdict(list);channels=defaultdict(list);daily=defaultdict(int)
    for r in rows:
        campaigns[r["campaign_id"]].append(r)
        channels[r["channel"]].append(r)
        daily[r["report_date"]]+=r["revenue_cents"] or 0
    dates=sorted(daily)
    cards="".join([
        card("Won revenue",usd(t["revenue_cents"]),"Attributed booked revenue","strong"),
        card("Marketing spend",usd(t["spend_cents"],2),"Complete spend coverage required"),
        card("Campaign ROI proxy",pct(t["roi_proxy"]),"Revenue less campaign spend"),
        card("Total leads",whole(t["leads"]),whole(t["won_leads"])+" won leads")])
    channel_items=sorted(((name,summarize(rs)) for name,rs in channels.items()),key=lambda x:x[1]["revenue_cents"],reverse=True)
    top=max((v["revenue_cents"] for _,v in channel_items),default=0)
    bars="".join(f'<div class="rankbar"><span class="barlabel" title="{e(name)}">{e(name)}</span><span class="bartrack"><span class="barfill" style="display:block;width:{(v["revenue_cents"]/top*100 if top else 0):.3f}%"></span></span><span class="barvalue">{e(usd(v["revenue_cents"]))}</span></div>' for name,v in channel_items)
    if not bars:bars='<div class="empty">No channels</div>'
    note=""
    if channel_items and t["revenue_cents"]:
        note=channel_items[0][0]+" contributes "+pct(channel_items[0][1]["revenue_cents"]/t["revenue_cents"])+" of selected won revenue."
    table=[]
    for key,rs in sorted(campaigns.items(),key=lambda kv:sum(r["revenue_cents"] or 0 for r in kv[1]),reverse=True):
        r=rs[0];v=summarize(rs)
        table.append(f'<tr><td><span class="linkbtn">{e(r["campaign_name"])}</span><span class="smalltext">{e(key+" · "+r["region"])}</span></td>'+''.join(f'<td>{e(x)}</td>' for x in [r["channel"],whole(v["leads"]),whole(v["won_leads"]),usd(v["revenue_cents"]),usd(v["spend_cents"],2),pct(v["roi_proxy"])])+'</tr>')
    if not table:table=['<tr><td colspan="7" class="empty">No matching records</td></tr>']
    # Compact, data-derived SVG for file previews; the live graph replaces it.
    trend='<div class="empty">No chart data available.</div>'
    if dates:
        W,H,L,R,T,B=320,178,43,10,12,27
        maximum=max(1,max(daily.values()))*1.08
        points=[(L+(W-L-R)*(i/(len(dates)-1) if len(dates)>1 else .5),T+(H-T-B)*(1-daily[d]/maximum)) for i,d in enumerate(dates)]
        grid=[]
        for i in range(4):
            y=T+(H-T-B)*i/3;dollars=maximum*(1-i/3)/100
            label=f"${dollars/1000:.0f}k" if dollars>=1000 else f"${dollars:.0f}"
            grid.append(f'<line x1="{L}" x2="{W-R}" y1="{y:.1f}" y2="{y:.1f}" stroke="#ECE6F2"/><text x="{L-5}" y="{y+4:.1f}" font-size="10" text-anchor="end" fill="#756980">{e(label)}</text>')
        poly=" ".join(f"{x:.2f},{y:.2f}" for x,y in points)
        area=f"{points[0][0]:.2f},{H-B} {poly} {points[-1][0]:.2f},{H-B}"
        labels=[]
        for i in sorted({0,(len(dates)-1)//2,len(dates)-1}):
            x=points[i][0]
            labels.append(f'<text x="{x:.2f}" y="{H-8}" font-size="10" text-anchor="middle" fill="#756980">{e(dates[i][5:])}</text>')
        trend=f'<svg class="static-trend" viewBox="0 0 {W} {H}" role="img" aria-label="Daily won revenue by acquisition date"><polygon points="{area}" fill="#E4DCF5"/>'+''.join(grid)+f'<polyline points="{poly}" fill="none" stroke="#9480BC" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'+''.join(labels)+'</svg>'
    def opts(label,pairs):
        return '<option value="">'+e(label)+'</option>'+"".join(f'<option value="{e(v)}">{e(n)}</option>' for v,n in pairs)
    values={
        "SNAPSHOT":e("Warehouse snapshot: "+payload["publication"]["snapshot_date"]),
        "SCOPE":e("Published snapshot "+payload["publication"]["snapshot_date"]+" · validated marketing data"),
        "FILTER_SUMMARY":e(f"{len(rows):,} campaign-days · {len(campaigns):,} campaigns · {len(channels):,} channels"),
        "FIRST_DATE":e(dates[0] if dates else ""),"LAST_DATE":e(dates[-1] if dates else ""),
        "CHANNEL_OPTIONS":opts("All channels",[(x,x) for x in sorted(channels)]),
        "REGION_OPTIONS":opts("All regions",[(x,x) for x in sorted({r["region"] for r in rows})]),
        "CAMPAIGN_OPTIONS":opts("All campaigns",[(x,rs[0]["campaign_name"]) for x,rs in sorted(campaigns.items())]),
        "CARDS":cards,"TREND":trend,"CHANNELS":bars,"CHANNEL_NOTE":e(note),"RANK":"".join(table),
    }
    for key,value in values.items():
        template=template.replace("/*__INITIAL_"+key+"__*/",value)
    return template

def export(warehouse="data/warehouse.sqlite",staging="data/staging.sqlite",output="data/report"):
    payload=extract(warehouse,staging)
    out=Path(output);out.mkdir(parents=True,exist_ok=True)
    for name,fields,rows in [("CampaignDaily",MART_FIELDS,payload["mart"]),("QualityRuns",RUN_FIELDS,payload["runs"]),("QualitySources",SOURCE_FIELDS,payload["sources"]),("QualityRejections",REJECT_FIELDS,payload["rejects"])]:
        write_csv(out/f"{name}.csv",fields,rows)
    write_csv(out/"WarehousePublication.csv",("batch_id","quality_run_id","snapshot_date","published_at"),[payload["publication"]])
    audit=payload["warehouse_audit"]["mart_reconciliation"]
    write_csv(out/"WarehouseReconciliation.csv",("measure","expected","actual","matched"),[{"measure":k,"expected":v,"actual":audit["actual"][k],"matched":int(v==audit["actual"][k])} for k,v in audit["expected"].items()])
    template=(ROOT/"powerbi/dashboard_template.html").read_text(encoding="utf-8")
    encoded=json.dumps(payload,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    html=initial_preview(template,payload).replace("/*__PAYLOAD__*/",encoded)
    (out/"Marketing_Intelligence_Dashboard.html").write_text(html,encoding="utf-8")
    return {"status":"SUCCESS","campaign_days":len(payload["mart"]),"quality_runs":len(payload["runs"]),"quarantined_across_runs":len(payload["rejects"]),"publication":payload["publication"],"totals":summarize(payload["mart"])}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--warehouse",default="data/warehouse.sqlite")
    p.add_argument("--staging",default="data/staging.sqlite")
    p.add_argument("--output",default="data/report")
    a=p.parse_args()
    try: print(json.dumps(export(a.warehouse,a.staging,a.output),indent=2))
    except Exception as exc:
        print("REPORT FAILED:",exc,file=sys.stderr);return 1
    return 0
if __name__=="__main__":sys.exit(main())
