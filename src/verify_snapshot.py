"""Verify the file structure and snapshot fingerprint; not business-value validation."""
import argparse, csv, hashlib, json
from datetime import date
from pathlib import Path
from .generate_data import SCHEMAS

def verify_snapshot(root: Path) -> dict:
    root=Path(root)
    manifest=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    if manifest.get("snapshot_type") != "full":
        raise ValueError("only full snapshots supported")
    if date.fromisoformat(manifest["period_start"]) > date.fromisoformat(manifest["snapshot_date"]):
        raise ValueError("invalid snapshot period")
    metadata=manifest["files"]
    if set(metadata) != set(SCHEMAS):
        raise ValueError("manifest file list does not match data contract")
    for name, cols in SCHEMAS.items():
        p=root/name
        info=metadata[name]
        if hashlib.sha256(p.read_bytes()).hexdigest() != info["sha256"]:
            raise ValueError(f"{name}: checksum mismatch")
        if tuple(info["columns"]) != cols:
            raise ValueError(f"{name}: manifest schema mismatch")
        with p.open(encoding="utf-8",newline="") as f:
            reader=csv.reader(f)
            if tuple(next(reader, [])) != cols:
                raise ValueError(f"{name}: header mismatch")
            count=0
            for row in reader:
                if len(row)!=len(cols):
                    raise ValueError(f"{name}: malformed CSV row {count+2}")
                count+=1
        if count != info["rows"]:
            raise ValueError(f"{name}: row-count mismatch")
    return manifest

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",default="data/raw/dirty")
    args=p.parse_args()
    try:
        m=verify_snapshot(Path(args.input))
    except (OSError,ValueError,KeyError) as exc:
        p.exit(1,f"SNAPSHOT FAILED: {exc}\n")
    print("Snapshot integrity passed.")
    for name,info in m["files"].items():
        print(f"{name}: {info['rows']:,} rows")
    print("Business data-quality validation is a separate later step.")
if __name__=="__main__":
    main()
