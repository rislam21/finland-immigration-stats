"""
Compute the project's four analyses from the processed Parquet data and write
docs/data/insights.json, which the website (docs/index.html) and the notebook
both read.

    1. Approval rates   - first residence permits by grounds and by nationality
    2. Rule changes     - monthly applications around Finland's 2024-2026 changes
    3. Who is coming    - top nationalities and how the mix has shifted
    4. Citizenship and asylum trends

Definitions
- Approval rate = positive decisions / (positive + negative decisions).
  Withdrawn, expired and inadmissible cases are left out, so the rate answers
  "when Migri decided on the merits, how often was it a yes?"
- Positive includes "Positive, fixed-term" and "Positive, with restrictions".
- "Last 12 months" = the 12 most recent months in the data.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"
OUT = ROOT / "docs" / "data" / "insights.json"

POSITIVE = ["Positive", "Positive, fixed-term", "Positive, with restrictions"]
FIRST = "First residence permit to Finland"
GROUNDS = ["Work", "Studies", "Family"]

# Policy changes, each checked against migri.fi / valtioneuvosto.fi
POLICY_EVENTS = [
    {"date": "2024-10-01", "area": "Citizenship",
     "label": "Citizenship: residence requirement 5 → 8 years",
     "source": "https://migri.fi/en/-/longer-period-of-residence-required-for-citizenship-as-of-1-october-2024"},
    {"date": "2025-01-01", "area": "Work",
     "label": "Work: new minimum income for employed-person permits; TE Office permit work moves to Migri",
     "source": "https://migri.fi/press-releases"},
    {"date": "2025-06-11", "area": "Work",
     "label": "Work: 3/6-month unemployment rule",
     "source": "https://migri.fi/en/-/changes-to-work-based-residence-permits-protection-period-for-unemployment-and-new-notification-obligation-for-employers"},
    {"date": "2025-06-16", "area": "Family",
     "label": "Family: stricter family reunification rules",
     "source": "https://migri.fi/en/-/legislative-amendments-and-new-requirements-for-family-reunification"},
    {"date": "2026-01-08", "area": "Permanent",
     "label": "Permanent permit: 4 → 6 years, language and work-history requirements",
     "source": "https://migri.fi/en/-/aliens-act-s-provisions-on-permanent-residence-permit-amended-as-of-8-january-2026"},
    {"date": "2026-06-12", "area": "Asylum",
     "label": "Asylum: EU Pact on Migration and Asylum applies",
     "source": "https://migri.fi/en/-/applying-for-international-protection-and-the-processing-of-the-applications-changes-as-of-12-june"},
    {"date": "2026-12-08", "area": "Studies",
     "label": "Studies: permit can be withdrawn if student receives social assistance",
     "source": "https://www.kela.fi/news/foreign-students-your-residence-permit-may-be-withdrawn-if-you-get-social-assistance"},
]


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    a = pd.read_parquet(PROCESSED / "applications")
    d = pd.read_parquet(PROCESSED / "decisions")
    for df in (a, d):
        df["year"] = df["month"].dt.year
    return a, d


def total_rows(df: pd.DataFrame) -> pd.Series:
    return df["decision"].isna() if "decision" in df else pd.Series(True, index=df.index)


def approval(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Positive, negative, all decisions and approval rate grouped by `by`."""
    pos = df[df.decision_en.isin(POSITIVE)].groupby(by, observed=True)["count"].sum()
    neg = df[df.decision_en == "Negative"].groupby(by, observed=True)["count"].sum()
    tot = df[df.decision.isna()].groupby(by, observed=True)["count"].sum()
    out = pd.DataFrame({"positive": pos, "negative": neg, "decisions": tot}).fillna(0)
    out["approval"] = out.positive / (out.positive + out.negative)
    return out


def records(df: pd.DataFrame, digits: int = 4) -> list[dict]:
    df = df.copy()
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            df[c] = df[c].dt.strftime("%Y-%m")
        elif pd.api.types.is_float_dtype(df[c]):
            df[c] = df[c].round(digits)
    df = df.astype(object).where(df.notna(), None)
    return df.to_dict(orient="records")


def main() -> None:
    a, d = load()
    latest = d.month.max()
    last12 = pd.date_range(end=latest, periods=12, freq="MS")
    prev12 = pd.date_range(end=last12[0] - pd.offsets.MonthBegin(1), periods=12, freq="MS")
    full_years = sorted(y for y in d.year.unique() if (d[d.year == y].month.dt.month.nunique() == 12))
    out: dict = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "latest_month": latest.strftime("%Y-%m"),
        "first_month": d.month.min().strftime("%Y-%m"),
        "last12": [last12[0].strftime("%Y-%m"), last12[-1].strftime("%Y-%m")],
        "full_years": [int(y) for y in full_years],
        "policy_events": POLICY_EVENTS,
    }

    # ---------------- Headline numbers -------------------------------------
    am = a[(a.level == "month") & (a.dimension == "total")]
    dm = d[(d.level == "month") & (d.dimension == "total")]
    apps12 = am[am.month.isin(last12)]["count"].sum()
    apps_prev = am[am.month.isin(prev12)]["count"].sum()
    dec12 = dm[dm.month.isin(last12) & dm.decision.isna()]["count"].sum()
    appr12 = approval(dm[dm.month.isin(last12)].assign(k=1), ["k"]).iloc[0]
    out["headline"] = {
        "applications_12m": int(apps12),
        "applications_prev_12m": int(apps_prev),
        "applications_change": round(float(apps12 / apps_prev - 1), 4),
        "decisions_12m": int(dec12),
        "approval_12m": round(float(appr12.approval), 4),
    }

    # ---------------- 1. Approval rates ------------------------------------
    fp = d[(d.level == "basis_level") & (d.case_type_en == FIRST) & (d.dimension == "total")
           & d.basis_level_en.isin(GROUNDS)]
    ar = approval(fp, ["year", "basis_level_en"]).reset_index()
    out["approval_by_grounds_year"] = records(ar.rename(columns={"basis_level_en": "grounds"}))

    # by nationality, first permits, last 12 months (countries with >= 300 decisions)
    fn = d[(d.level == "case_type") & (d.case_type_en == FIRST) & (d.dimension == "nationality")
           & d.month.isin(last12)]
    an = approval(fn, ["dimension_value_en"]).reset_index().rename(columns={"dimension_value_en": "country"})
    an = an[(an.decisions >= 300) & (an.country != "Unspecified")].sort_values("approval")
    out["approval_by_country_12m"] = records(an)

    # work-based first permits by nationality, last 12 months vs previous 12 months
    fw = d[(d.level == "basis_level") & (d.case_type_en == FIRST) & (d.basis_level_en == "Work")
           & (d.dimension == "nationality")]
    w_now = approval(fw[fw.month.isin(last12)], ["dimension_value_en"])
    w_prev = approval(fw[fw.month.isin(prev12)], ["dimension_value_en"])
    w = w_now.join(w_prev, rsuffix="_prev").reset_index().rename(columns={"dimension_value_en": "country"})
    w = w[(w.decisions >= 150) & (w.country != "Unspecified")].sort_values("decisions", ascending=False).head(12)
    out["work_approval_by_country"] = records(w[["country", "decisions", "approval", "approval_prev"]])

    # ---------------- 2. Rule changes: monthly first-permit applications ---
    fa = a[(a.level == "basis_level") & (a.case_type_en == FIRST) & (a.dimension == "total")
           & a.basis_level_en.isin(GROUNDS)]
    mon = fa.pivot_table(index="month", columns="basis_level_en", values="count", aggfunc="sum",
                         observed=True).fillna(0).astype(int)
    out["first_permit_apps_monthly"] = records(mon.reset_index())
    # Jan-Nov (or whatever months the latest year has) compared across years
    months_in_latest = sorted(fa[fa.year == latest.year].month.dt.month.unique())
    ytd = (fa[fa.month.dt.month.isin(months_in_latest)]
           .pivot_table(index="year", columns="basis_level_en", values="count", aggfunc="sum", observed=True))
    out["first_permit_apps_ytd"] = {
        "months": f"Jan–{pd.Timestamp(2000, months_in_latest[-1], 1):%b}",
        "rows": records(ytd.reset_index().astype({"year": int})),
    }

    # ---------------- 3. Who is coming -------------------------------------
    fnat = a[(a.level == "case_type") & (a.case_type_en == FIRST) & (a.dimension == "nationality")
             & (a.dimension_value_en != "Unspecified")]
    top = (fnat[fnat.month.isin(last12)].groupby("dimension_value_en", observed=True)["count"].sum()
           .sort_values(ascending=False).head(10))
    out["top_countries_12m"] = [{"country": k, "applications": int(v)} for k, v in top.items()]
    yearly = (fnat[fnat.dimension_value_en.isin(top.index[:6].tolist() + ["Russian Federation"])]
              .pivot_table(index="year", columns="dimension_value_en", values="count", aggfunc="sum",
                           observed=True).fillna(0).astype(int))
    yearly = yearly[yearly.index.isin(full_years)]
    out["country_trend_yearly"] = records(yearly.reset_index().astype({"year": int}))

    # grounds mix for the top countries (last 12 months)
    fgn = a[(a.level == "basis_level") & (a.case_type_en == FIRST) & (a.dimension == "nationality")
            & a.month.isin(last12) & a.dimension_value_en.isin(top.index[:8])]
    mix = fgn.pivot_table(index="dimension_value_en", columns="basis_level_en", values="count",
                          aggfunc="sum", observed=True).fillna(0)
    mix["Other"] = mix.drop(columns=[c for c in GROUNDS if c in mix]).sum(axis=1)
    mix = mix[GROUNDS + ["Other"]].reindex(top.index[:8]).astype(int)
    out["grounds_mix_top_countries"] = records(mix.reset_index().rename(columns={"dimension_value_en": "country"}))

    # temporary protection (Ukraine) monthly
    tp = a[(a.level == "case_type") & (a.case_type_en == "Temporary protection") & (a.dimension == "total")]
    out["temporary_protection_monthly"] = records(tp.groupby("month")["count"].sum().reset_index())

    # ---------------- 4. Citizenship and asylum ----------------------------
    ca = a[(a.level == "case_type") & (a.case_type_en == "Citizenship application") & (a.dimension == "total")]
    out["citizenship_apps_monthly"] = records(ca.groupby("month")["count"].sum().reset_index())
    cd = d[(d.level == "case_type") & (d.case_type_en == "Citizenship application") & (d.dimension == "total")]
    out["citizenship_decisions_yearly"] = records(approval(cd, ["year"]).reset_index())

    asy_a = a[(a.level == "case_type") & (a.case_type_en == "Asylum applications") & (a.dimension == "total")]
    asy_d = d[(d.level == "case_type") & (d.case_type_en == "Asylum applications") & (d.dimension == "total")
              & d.sub_decision.notna()]
    groups = {
        "Protection granted": ["Asylum", "Subsidiary protection", "Humanitarian protection", "Others"],
        "Rejected": ["Negative", "Manifestly unfounded",
                     "Subsequent application (before 12 June 2026)(no new grounds)",
                     "Subsequent application (no new grounds)"],
        "Another EU country responsible": ["Dublin", "Transfer decision (another member state is responsible)",
                                           "Received protection from an EU Member State"],
    }
    lookup = {s: g for g, subs in groups.items() for s in subs}
    asy_d = asy_d.assign(outcome=asy_d.sub_decision_en.astype(str).map(lookup).fillna("Withdrawn, expired or other"))
    oy = asy_d.pivot_table(index="year", columns="outcome", values="count", aggfunc="sum").fillna(0).astype(int)
    oy["recognition_rate"] = oy["Protection granted"] / (oy["Protection granted"] + oy["Rejected"])
    oy["applications"] = asy_a.groupby("year")["count"].sum()
    out["asylum_yearly"] = records(oy.reset_index().astype({"year": int}))

    # ---------------- 5. Permanent residence -------------------------------
    PERM = "Permanent residence permit"
    pa = a[(a.level == "case_type") & (a.case_type_en == PERM) & (a.dimension == "total")]
    out["permanent_apps_monthly"] = records(pa.groupby("month")["count"].sum().reset_index())
    pd_ = d[(d.level == "case_type") & (d.case_type_en == PERM) & (d.dimension == "total")]
    py = approval(pd_, ["year"]).join(pa.groupby("year")["count"].sum().rename("applications"))
    out["permanent_yearly"] = records(py.reset_index())
    pn = a[(a.level == "case_type") & (a.case_type_en == PERM) & (a.dimension == "nationality")
           & a.month.isin(last12) & (a.dimension_value_en != "Unspecified")]
    ptop = pn.groupby("dimension_value_en", observed=True)["count"].sum().nlargest(10)
    out["permanent_top_countries_12m"] = [{"country": k, "applications": int(v)} for k, v in ptop.items()]
    # Same-months comparison and the pre-rule rush
    pm = pa.groupby("month")["count"].sum()
    ytd_m = sorted(pa[pa.year == latest.year].month.dt.month.unique())
    pytd = pa[pa.month.dt.month.isin(ytd_m)].groupby("year")["count"].sum()
    out["permanent_ytd"] = {"months": f"Jan–{pd.Timestamp(2000, ytd_m[-1], 1):%b}",
                            "rows": [{"year": int(y), "applications": int(v)} for y, v in pytd.items()]}
    peak = pm.idxmax()
    out["permanent_peak_month"] = {"month": peak.strftime("%Y-%m"), "applications": int(pm.max())}

    # ---------------- 6. Arriving vs staying (estimate by permit type) -----
    # Migri has no "place of submission" field. First permits are usually applied
    # for from abroad; extended and permanent permits by people already in Finland.
    TYPES = {"First residence permit to Finland": "First permit (≈ from abroad)",
             "Extended residence permit": "Extended permit (in Finland)",
             "Permanent residence permit": "Permanent permit (in Finland)"}
    at = a[(a.level == "case_type") & (a.dimension == "total") & a.case_type_en.isin(TYPES)]
    tm = (at.pivot_table(index="month", columns="case_type_en", values="count", aggfunc="sum", observed=True)
          .fillna(0).rename(columns=TYPES)[list(TYPES.values())])
    roll = tm.rolling(12).sum().dropna().astype(int)  # rolling 12-month totals smooth out seasonality
    out["arrive_stay_rolling12"] = records(roll.reset_index())
    ty = tm.groupby(tm.index.year).sum().astype(int)
    ty_ytd = tm[tm.index.month.isin(ytd_m)].groupby(tm[tm.index.month.isin(ytd_m)].index.year).sum().astype(int)
    out["arrive_stay_yearly"] = records(ty.rename_axis("year").reset_index())
    out["arrive_stay_ytd"] = {"months": f"Jan–{pd.Timestamp(2000, ytd_m[-1], 1):%b}",
                              "rows": records(ty_ytd.rename_axis("year").reset_index())}
    out["arrive_stay_labels"] = list(TYPES.values())

    # ---------------- Country explorer profiles (top 8, last 12 months) -----
    top8 = top.index[:8].tolist()
    prof_mix = (a[(a.level == "basis_level") & (a.case_type_en == FIRST) & (a.dimension == "nationality")
                  & a.month.isin(last12) & a.dimension_value_en.isin(top8)]
                .pivot_table(index="dimension_value_en", columns="basis_level_en", values="count",
                             aggfunc="sum", observed=True).fillna(0))
    appr_all = approval(fn, ["dimension_value_en"])  # first permits, all grounds, last 12 months
    hist = (fnat[fnat.dimension_value_en.isin(top8) & fnat.year.isin(full_years)]
            .pivot_table(index="dimension_value_en", columns="year", values="count", aggfunc="sum",
                         observed=True).fillna(0).astype(int))
    w_now_all = approval(fw[fw.month.isin(last12)], ["dimension_value_en"])
    w_prev_all = approval(fw[fw.month.isin(prev12)], ["dimension_value_en"])
    profiles = []
    for rank, c in enumerate(top8, 1):
        mix_row = prof_mix.loc[c] if c in prof_mix.index else pd.Series(dtype=float)
        work_ok = (c in w_now_all.index and c in w_prev_all.index
                   and w_now_all.loc[c, "decisions"] >= 100 and w_prev_all.loc[c, "decisions"] >= 100)
        profiles.append({
            "country": c, "rank": rank, "applications": int(top[c]),
            "work": int(mix_row.get("Work", 0)), "studies": int(mix_row.get("Studies", 0)),
            "family": int(mix_row.get("Family", 0)),
            "other": int(mix_row.drop([g for g in GROUNDS if g in mix_row.index]).sum()) if len(mix_row) else 0,
            "approval": round(float(appr_all.loc[c, "approval"]), 4) if c in appr_all.index else None,
            "decisions": int(appr_all.loc[c, "decisions"]) if c in appr_all.index else 0,
            "work_approval": round(float(w_now_all.loc[c, "approval"]), 4) if work_ok else None,
            "work_approval_prev": round(float(w_prev_all.loc[c, "approval"]), 4) if work_ok else None,
            "history": {str(y): int(v) for y, v in hist.loc[c].items()} if c in hist.index else {},
        })
    out["country_profiles"] = profiles

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size/1024:.0f} KB)")


if __name__ == "__main__":
    main()
