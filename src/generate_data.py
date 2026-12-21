"""Phase 3: deterministic, related synthetic source snapshots (standard library only)."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

VERSION = "2.0"
SCHEMAS = {
    "campaigns.csv": ("campaign_id", "campaign_name", "channel", "region"),
    "campaign_daily.csv": ("campaign_id", "activity_date", "impressions", "clicks", "spend_cents"),
    "leads.csv": ("lead_id", "customer_id", "campaign_id", "acquired_date", "mql_date", "sql_date"),
    "opportunities.csv": ("opportunity_id", "lead_id", "created_date", "close_date", "status", "won_revenue_cents"),
}
CAMPAIGNS = [
    ("C001", "Brand search", "Paid Search", "US"),
    ("C002", "Product discovery", "Paid Search", "Canada"),
    ("C003", "Spring awareness", "Paid Social", "US"),
    ("C004", "Product retargeting", "Paid Social", "UK"),
    ("C005", "Lead nurture", "Email", "US"),
    ("C006", "Product newsletter", "Email", "Canada"),
    ("C007", "Product demo webinar", "Webinars", "US"),
    ("C008", "Partner webinar", "Webinars", "UK"),
]
# Deliberate illustrative channel assumptions, not measured platform benchmarks.
# impressions/base day, click probability, lead probability, MQL probability, SQL probability.
PARAMS = {
    "Paid Search": (6000, .060, .075, .62, .56),
    "Paid Social": (11000, .030, .068, .40, .45),
    "Email": (3400, .100, .085, .70, .57),
    "Webinars": (4800, .055, .095, .75, .59),
}

def iso(d: date | None) -> str:
    return d.isoformat() if d else ""

def binomial(rng: random.Random, n: int, probability: float) -> int:
    return sum(rng.random() < probability for _ in range(n))

def past_or_none(d: date, snapshot: date) -> date | None:
    return d if d <= snapshot else None

def build_clean(seed: int, start: date, days: int) -> dict[str, list[tuple]]:
    """Parent records are generated first, then dependent records."""
    if days < 1:
        raise ValueError("days must be positive")
    rng = random.Random(seed)
    snapshot = start + timedelta(days=days - 1)
    result = {name: [] for name in SCHEMAS}
    result["campaigns.csv"] = list(CAMPAIGNS)
    customer_count = 0
    for offset in range(days):
        day = start + timedelta(days=offset)
        weekday_factor = 1.0 if day.weekday() < 5 else .65
        for campaign_id, _, channel, _ in CAMPAIGNS:
            base, ctr, lead_rate, mql_rate, sql_rate = PARAMS[channel]
            impressions = max(0, int(base * weekday_factor * rng.uniform(.65, 1.35)))
            clicks = binomial(rng, impressions, ctr)
            # A zero-click campaign still may incur cost; USD integer cents.
            spend = rng.randint(2500, 7500) + clicks * rng.randint(18, 95)
            result["campaign_daily.csv"].append((campaign_id, iso(day), impressions, clicks, spend))
            for _ in range(binomial(rng, clicks, lead_rate)):
                # Repeated customer IDs represent multiple leads for the same account.
                if customer_count and rng.random() < .12:
                    customer_id = f"U{rng.randint(1, customer_count):06d}"
                else:
                    customer_count += 1
                    customer_id = f"U{customer_count:06d}"
                lead_id = f"L{len(result['leads.csv'])+1:06d}"
                mql_date = past_or_none(day + timedelta(days=rng.randint(0, 7)), snapshot) if rng.random() < mql_rate else None
                sql_date = past_or_none(mql_date + timedelta(days=rng.randint(0, 10)), snapshot) if mql_date and rng.random() < sql_rate else None
                result["leads.csv"].append((lead_id,customer_id,campaign_id,iso(day),iso(mql_date),iso(sql_date)))
                if not sql_date or rng.random() >= .72:
                    continue
                # Most SQL leads with opportunities get one; a minority get multiple.
                for _ in range(rng.choices([1, 2, 3], weights=[80, 17, 3])[0]):
                    created = sql_date + timedelta(days=rng.randint(0, 5))
                    if created > snapshot:
                        continue
                    potential_close = created + timedelta(days=rng.randint(2, 35))
                    if potential_close > snapshot or rng.random() < .15:
                        status, close, revenue = "OPEN", None, 0
                    elif rng.random() < .46:
                        status, close, revenue = "WON", potential_close, rng.randint(350, 6500)*100
                    else:
                        status, close, revenue = "LOST", potential_close, 0
                    oid = f"O{len(result['opportunities.csv'])+1:06d}"
                    result["opportunities.csv"].append((oid,lead_id,iso(created),iso(close),status,revenue))
    return result

def inject_defects(data: dict[str, list[tuple]], profile: str, start: date, snapshot: date) -> dict[str, list[str]]:
    """Append deliberately invalid records without altering any clean parent row."""
    expected = {name: [] for name in SCHEMAS}
    if profile == "clean":
        return expected
    if profile not in ("dirty", "severe"):
        raise ValueError("unknown fixture profile")
    leads = data["leads.csv"]
    perf = data["campaign_daily.csv"]
    opps = data["opportunities.csv"]
    if not leads or not opps:
        raise ValueError("dirty/severe fixtures require a sufficiently long snapshot with opportunities")
    def append(name: str, row: tuple, reason: str):
        data[name].append(row)
        expected[name].append(reason)
    d, future = iso(start), iso(snapshot+timedelta(days=1))
    append("leads.csv", leads[0], "duplicate lead_id")
    append("leads.csv", ("ERR-L1","","C001",d,"",""), "missing customer_id")
    append("leads.csv", ("ERR-L2","UERR1","UNKNOWN",d,"",""), "unknown campaign_id")
    append("leads.csv", ("ERR-L3","UERR2","C001",d,"",d), "SQL date without MQL date")
    append("leads.csv", ("ERR-L4","UERR3","C001",future,"",""), "date exceeds snapshot date")
    append("campaign_daily.csv", perf[0], "duplicate campaign-day")
    append("campaign_daily.csv", ("C001",future,200,10,100), "date exceeds snapshot date")
    # Use a distinct unknown campaign key? For a negative spend example use an
    # already-present day; row validation should check negative spend before duplicates.
    append("campaign_daily.csv", ("C002",d,100,5,-100), "negative spend (also repeated campaign-day)")
    first_opp = opps[0]
    append("opportunities.csv", first_opp, "duplicate opportunity_id")
    append("opportunities.csv", ("ERR-O1","UNKNOWN",d,"","OPEN",0), "orphan lead_id")
    append("opportunities.csv", ("ERR-O2",first_opp[1],first_opp[2],"","OPEN",100), "positive revenue on open opportunity")
    if profile == "severe":
        for n in range(max(1, math.ceil(len(leads)*.10))):
            append("leads.csv", (f"SEV-{n:06d}","UERR4","UNKNOWN",d,"",""), "unknown campaign_id")
    return expected

def write_snapshot(output: Path, *, seed: int = 42, start: date = date(2026,9,1),
                   days: int = 90, profile: str = "dirty", force: bool = False) -> dict:
    output = Path(output)
    names = [*SCHEMAS, "manifest.json", "fixture_expectations.json"]
    if not force and any((output/name).exists() for name in names):
        raise FileExistsError(f"{output} already contains a snapshot; choose another directory or pass --force")
    if days < 1:
        raise ValueError("days must be positive")
    data = build_clean(seed, start, days)
    clean_counts = {name: len(rows) for name, rows in data.items()}
    snapshot = start + timedelta(days=days-1)
    expectations = inject_defects(data, profile, start, snapshot)
    output.mkdir(parents=True, exist_ok=True)
    file_meta = {}
    for name, columns in SCHEMAS.items():
        path = output/name
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(columns)
            writer.writerows(data[name])
        file_meta[name] = {
            "rows": len(data[name]),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "columns": list(columns),
        }
    manifest = {"generator_version": VERSION, "seed": seed, "fixture_profile": profile,
                "period_start": iso(start), "snapshot_date": iso(snapshot),
                "snapshot_type": "full", "files": file_meta}
    (output/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n", encoding="utf-8")
    # Separate test oracle: future ETL must validate independently, never trust these counts.
    (output/"fixture_expectations.json").write_text(json.dumps({
        "clean_counts": clean_counts,
        "injected_count": {name: len(items) for name,items in expectations.items()},
        "injected_reasons": expectations,
    },indent=2)+"\n", encoding="utf-8")
    return manifest

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",default="data/raw/dirty")
    p.add_argument("--seed",type=int,default=42)
    p.add_argument("--start",type=date.fromisoformat,default=date(2026,9,1))
    p.add_argument("--days",type=int,default=90)
    p.add_argument("--profile",choices=("clean","dirty","severe"),default="dirty")
    p.add_argument("--force",action="store_true")
    args=p.parse_args()
    try:
        manifest=write_snapshot(Path(args.output), seed=args.seed,start=args.start,days=args.days,profile=args.profile,force=args.force)
    except (ValueError,FileExistsError) as exc:
        p.error(str(exc))
    print(json.dumps(manifest,indent=2))
if __name__ == "__main__":
    main()
