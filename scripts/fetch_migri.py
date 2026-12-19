"""
Download the Finnish Immigration Service (Migri) statistics and flatten them
into tidy Parquet tables.

Source: https://statistics.migri.fi (the public statistics service).
The service is a single-page app. All of its numbers live in one JSON file
whose name is a content hash (it changes on every update), and all of its
labels live inside the app's JavaScript bundle. This script:

1. reads index.html to find the current JS bundle,
2. reads the bundle to find the current data file name and the label tables,
3. downloads the data file (~56 MB) and flattens the tree into long format,
4. writes yearly Parquet files, lookup CSVs and a metadata file.

Usage:
    python scripts/fetch_migri.py                 # download and process
    python scripts/fetch_migri.py --raw FILE.json --bundle FILE.js
                                                  # process local copies
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

BASE_URL = "https://statistics.migri.fi/"
ROOT = Path(__file__).resolve().parents[1]
OUT_PROCESSED = ROOT / "data" / "processed"
OUT_LOOKUPS = ROOT / "data" / "lookups"

# Group names used in the source tree -> our column names
LEVELS = {
    "ASIARYHMA_ID": "case_group",            # e.g. Residence permit
    "ASIA_TYYPPI_ID": "case_type",           # e.g. First residence permit
    "KASITTELYPERUSTE_TASO_ID": "basis_level",  # e.g. Work
    "KASITTELYPERUSTE_ID": "basis",          # e.g. Specialist
}
DIMENSIONS = {"sexes": "sex", "ages": "age", "nationalities": "nationality"}
HEADERS = {"User-Agent": "finland-immigration-stats (github.com/rislam21)"}


# --------------------------------------------------------------------------
# Download helpers
# --------------------------------------------------------------------------
def get(url: str) -> requests.Response:
    r = requests.get(url, headers=HEADERS, timeout=180)
    r.raise_for_status()
    return r


def find_bundle_name(html: str) -> str:
    m = re.search(r"(index-[0-9a-f]+\.js)", html)
    if not m:
        raise RuntimeError("Could not find the JS bundle in index.html")
    return m.group(1)


def find_data_name(bundle: str) -> str:
    names = sorted(set(re.findall(r"([0-9a-f]{32}\.json)", bundle)))
    if len(names) != 1:
        raise RuntimeError(f"Expected one data file in the bundle, found {names}")
    return names[0]


def extract_labels(bundle: str) -> dict:
    """Return the label object embedded as JSON.parse('...') in the bundle."""
    for m in re.finditer(r"JSON\.parse\('((?:[^'\\]|\\.)*)'\)", bundle):
        literal = m.group(1)
        # Undo JavaScript single-quoted string escaping (\\ and \')
        text = re.sub(r"\\(['\\])", r"\1", literal)
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and {"countries", "caseGroups"} <= obj.keys():
            return obj
    raise RuntimeError("Could not find the label tables in the bundle")


# --------------------------------------------------------------------------
# Flattening
# --------------------------------------------------------------------------
def month_from_code(code: str) -> pd.Timestamp:
    """Month codes count months since January 1970 (540 = January 2015)."""
    n = int(code)
    return pd.Timestamp(year=1970 + n // 12, month=n % 12 + 1, day=1)


def flatten(tree: dict, kind: str) -> pd.DataFrame:
    """
    One row per (node, dimension value, decision outcome).

    Every node in the tree (month total, case group, case type, basis level,
    basis) carries its own totals, so a row describes one aggregation level.
    Filter on `level` to avoid double counting.

    dimension = "total" | "sex" | "age" | "nationality"
    decision / sub_decision are only filled for kind == "decisions";
    decision = None means "all outcomes".
    """
    rows: list[tuple] = []
    path_cols = list(LEVELS.values())

    def emit(base: tuple, dim: str, dim_value, stats: dict):
        rows.append(base + (dim, dim_value, None, None, stats.get("count", 0)))
        for dcode, dstats in (stats.get("decisions") or {}).items():
            c = dstats.get("count", 0)
            if c:
                rows.append(base + (dim, dim_value, dcode, None, c))
            for scode, sc in (dstats.get("subDecisions") or {}).items():
                if sc:
                    rows.append(base + (dim, dim_value, dcode, scode, sc))

    def walk(node: dict, month, level: str, path: dict):
        base = (month, level) + tuple(path.get(c) for c in path_cols)
        emit(base, "total", None, node)
        for src, dim in DIMENSIONS.items():
            for value, stats in (node.get(src) or {}).items():
                emit(base, dim, value, stats)
        for code, child in (node.get("children") or {}).items():
            col = LEVELS.get(child.get("group"))
            if col is None:
                raise RuntimeError(f"Unknown group {child.get('group')!r}")
            walk(child, month, col, {**path, col: code})

    for mcode, node in tree.items():
        walk(node, month_from_code(mcode), "month", {})

    cols = ["month", "level", *path_cols, "dimension", "dimension_value",
            "decision", "sub_decision", "count"]
    df = pd.DataFrame(rows, columns=cols)
    df.insert(0, "kind", kind)
    df["count"] = df["count"].astype("int64")
    return df


# --------------------------------------------------------------------------
# Lookups
# --------------------------------------------------------------------------
def build_lookups(labels: dict) -> dict[str, pd.DataFrame]:
    def table(d: dict) -> pd.DataFrame:
        return pd.DataFrame(
            [{"code": str(k), "en": v.get("en"), "fi": v.get("fi"), "sv": v.get("sv")}
             for k, v in d.items()]
        )

    cg = labels["caseGroups"]
    out = {
        "case_group": table(cg["ASIARYHMA_ID"]),
        "case_type": table(cg["ASIA_TYYPPI_ID"]),
        "basis_level": table(cg["KASITTELYPERUSTE_TASO_ID"]),
        "basis": table(cg["KASITTELYPERUSTE_ID"]),
        "decision": table(cg["PAATOS_TYYPPI_ID"]),
        "nationality": table(labels["countries"]),
        "sex": table(labels["sexes"]),
        "age": table(labels["ages"]),
    }
    if "TP_PAATOSRYHMA_ID" in cg:
        out["sub_decision"] = table(cg["TP_PAATOSRYHMA_ID"])
    return out


def add_english_labels(df: pd.DataFrame, lookups: dict[str, pd.DataFrame]) -> pd.DataFrame:
    for col in ["case_group", "case_type", "basis_level", "basis", "decision", "sub_decision"]:
        if col in lookups:
            m = dict(zip(lookups[col]["code"], lookups[col]["en"]))
            df[f"{col}_en"] = df[col].map(m)
    # dimension_value label depends on the dimension
    label = pd.Series(pd.NA, index=df.index, dtype="object")
    for dim in ["sex", "age", "nationality"]:
        m = dict(zip(lookups[dim]["code"], lookups[dim]["en"]))
        mask = df["dimension"] == dim
        label[mask] = df.loc[mask, "dimension_value"].map(m)
    df["dimension_value_en"] = label
    return df


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", help="local copy of the data JSON")
    ap.add_argument("--bundle", help="local copy of the JS bundle")
    args = ap.parse_args()

    if args.bundle:
        bundle = Path(args.bundle).read_text(encoding="utf-8")
        bundle_name = Path(args.bundle).name
    else:
        bundle_name = find_bundle_name(get(BASE_URL).text)
        print(f"bundle: {bundle_name}")
        bundle = get(BASE_URL + bundle_name).text

    data_name = find_data_name(bundle)
    if args.raw:
        data = json.loads(Path(args.raw).read_text(encoding="utf-8"))
    else:
        print(f"data file: {data_name} (downloading...)")
        data = get(BASE_URL + data_name).json()

    labels = extract_labels(bundle)
    lookups = build_lookups(labels)
    OUT_LOOKUPS.mkdir(parents=True, exist_ok=True)
    for name, t in lookups.items():
        t.to_csv(OUT_LOOKUPS / f"{name}.csv", index=False)

    summary = {}
    for kind in ["applications", "decisions"]:
        df = flatten(data[kind], kind)
        df = add_english_labels(df, lookups)
        # Categorical columns keep the Parquet files small
        for c in df.columns:
            if c not in ("month", "count"):
                df[c] = df[c].astype("category")
        out_dir = OUT_PROCESSED / kind
        out_dir.mkdir(parents=True, exist_ok=True)
        for old in out_dir.glob("*.parquet"):
            old.unlink()
        for year, part in df.groupby(df["month"].dt.year):
            part.to_parquet(out_dir / f"{year}.parquet", index=False, compression="zstd")
        totals = df[(df.level == "month") & (df.dimension == "total") & df.decision.isna()]
        summary[kind] = {
            "rows": int(len(df)),
            "first_month": str(df.month.min().date()),
            "last_month": str(df.month.max().date()),
            "latest_month_total": int(totals.sort_values("month")["count"].iloc[-1]),
        }
        print(kind, summary[kind])

    meta = {
        "source": BASE_URL,
        "data_file": data_name,
        "bundle_file": bundle_name,
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **summary,
    }
    (OUT_PROCESSED / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
