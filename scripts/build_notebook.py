"""Generate and execute notebooks/analysis.ipynb (run from the repo root)."""

from pathlib import Path

import nbformat as nbf
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]
md, code = nbf.v4.new_markdown_cell, nbf.v4.new_code_cell

cells = [
md("""# Finland immigration statistics — analysis

Data: Finnish Immigration Service (Migri), [statistics.migri.fi](https://statistics.migri.fi), downloaded by `scripts/fetch_migri.py`.

Four questions:

1. **Approval rates** — how often are first residence permits approved, by grounds and nationality?
2. **Rule changes** — how did applications move around Finland's 2024–2026 rule changes?
3. **Who is coming** — which nationalities apply, and why?
4. **Citizenship and asylum** — volumes and outcomes over time.

**Approval rate** = positive ÷ (positive + negative). Withdrawn, expired and inadmissible cases are left out. "Positive" includes *fixed-term* and *with restrictions*."""),
code("""import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick

pd.set_option("display.width", 160)
plt.rcParams.update({"figure.figsize": (10, 4.2), "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": "#e6e6e6", "axes.axisbelow": True, "font.size": 10})
COLORS = {"Work": "#257de0", "Studies": "#f47230", "Family": "#00b894"}
POSITIVE = ["Positive", "Positive, fixed-term", "Positive, with restrictions"]
FIRST = "First residence permit to Finland"

a = pd.read_parquet("../data/processed/applications")
d = pd.read_parquet("../data/processed/decisions")
for df in (a, d):
    df["year"] = df.month.dt.year

latest = d.month.max()
last12 = pd.date_range(end=latest, periods=12, freq="MS")
prev12 = pd.date_range(end=last12[0] - pd.offsets.MonthBegin(1), periods=12, freq="MS")
full_years = [y for y in sorted(d.year.unique()) if d[d.year == y].month.nunique() == 12]
print(f"Data: {d.month.min():%b %Y} – {latest:%b %Y} | {len(a):,} application rows, {len(d):,} decision rows")
print(f"Last 12 months: {last12[0]:%b %Y} – {last12[-1]:%b %Y}")"""),
code("""def approval(df, by):
    pos = df[df.decision_en.isin(POSITIVE)].groupby(by, observed=True)["count"].sum()
    neg = df[df.decision_en == "Negative"].groupby(by, observed=True)["count"].sum()
    tot = df[df.decision.isna()].groupby(by, observed=True)["count"].sum()
    out = pd.DataFrame({"positive": pos, "negative": neg, "decisions": tot}).fillna(0)
    out["approval"] = out.positive / (out.positive + out.negative)
    return out

# Sanity check: totals match the Migri site's headline numbers
T = lambda x: x[(x.level == "month") & (x.dimension == "total") & x.decision.isna()]
T(d).groupby("year")["count"].sum().tail(3).to_frame("decisions").join(T(a).groupby("year")["count"].sum().rename("applications"))"""),

md("## 1. Approval rates\n### By grounds (first residence permits)"),
code("""fp = d[(d.level == "basis_level") & (d.case_type_en == FIRST) & (d.dimension == "total")
       & d.basis_level_en.isin(COLORS)]
ag = approval(fp, ["year", "basis_level_en"]).approval.unstack()

ax = ag.plot(color=[COLORS[c] for c in ag.columns], marker="o", lw=2, ms=4)
ax.yaxis.set_major_formatter(mtick.PercentFormatter(1)); ax.set_ylim(.6, 1)
ax.set_title("Approval rate, first residence permits (latest year partial)"); ax.set_xlabel(""); ax.legend(title="")
plt.show()
ag.style.format("{:.1%}")"""),
md("""Work-based permits have the lowest approval rate and have fallen the most since the 2021–2022 peak. Migri's own mid-2025 review reported the same direction: about 23% of first work-permit decisions in January–June 2025 were negative, against 19% the year before."""),
md("### By nationality (last 12 months, ≥ 300 decisions)"),
code("""fn = d[(d.level == "case_type") & (d.case_type_en == FIRST) & (d.dimension == "nationality") & d.month.isin(last12)]
an = approval(fn, "dimension_value_en")
an = an[(an.decisions >= 300) & (an.index != "Unspecified")].sort_values("approval")

ax = an.approval.plot.barh(figsize=(9, 8), color="#257de0", width=.75)
ax.xaxis.set_major_formatter(mtick.PercentFormatter(1)); ax.set_xlim(.5, 1); ax.set_ylabel("")
ax.set_title("Approval rate by nationality, first residence permits, last 12 months")
plt.show()"""),
md("### Work permits: change by nationality"),
code("""fw = d[(d.level == "basis_level") & (d.case_type_en == FIRST) & (d.basis_level_en == "Work") & (d.dimension == "nationality")]
w = approval(fw[fw.month.isin(last12)], "dimension_value_en").join(
    approval(fw[fw.month.isin(prev12)], "dimension_value_en")[["approval"]], rsuffix="_prev")
w = w[(w.decisions >= 150) & (w.index != "Unspecified")].sort_values("decisions", ascending=False).head(12)
w["change_pts"] = (w.approval - w.approval_prev) * 100
w[["decisions", "approval_prev", "approval", "change_pts"]].style.format(
    {"decisions": "{:,.0f}", "approval_prev": "{:.0%}", "approval": "{:.0%}", "change_pts": "{:+.0f}"})"""),

md("## 2. Rule changes\nMonthly first-permit applications. Dashed lines = rule changes (see `scripts/analysis.py` for sources)."),
code("""EVENTS = {"2024-10-01": "Citizenship 8 yrs", "2025-01-01": "Work income threshold",
          "2025-06-11": "3/6-month rule", "2025-06-16": "Family reunification", "2026-01-08": "Permanent permit 6 yrs"}
fa = a[(a.level == "basis_level") & (a.case_type_en == FIRST) & (a.dimension == "total") & a.basis_level_en.isin(COLORS)]
mon = fa.pivot_table(index="month", columns="basis_level_en", values="count", aggfunc="sum", observed=True)
mon = mon[mon.index >= "2019-01-01"]

ax = mon.plot(color=[COLORS[c] for c in mon.columns], lw=1.8)
for dt, lab in EVENTS.items():
    if "Citizenship" in lab: continue
    ax.axvline(pd.Timestamp(dt), color="#888", ls="--", lw=1)
ax.set_title("First residence permit applications per month"); ax.set_xlabel(""); ax.legend(title="")
plt.show()"""),
code("""months = sorted(fa[fa.year == latest.year].month.dt.month.unique())
ytd = fa[fa.month.dt.month.isin(months)].pivot_table(index="year", columns="basis_level_en", values="count",
                                                      aggfunc="sum", observed=True)
print(f"Same months each year: {months[0]}–{months[-1]}")
ytd.tail(5).plot.bar(color=[COLORS[c] for c in ytd.columns], rot=0, width=.8)
plt.title(f"First permit applications, months {months[0]}–{months[-1]} of each year"); plt.xlabel(""); plt.legend(title="")
plt.show()
ytd.tail(5).join(ytd.pct_change().tail(5).add_suffix(" Δ%")).style.format("{:,.0f}", subset=list(ytd.columns)).format("{:+.0%}", subset=[c + " Δ%" for c in ytd.columns], na_rep="")"""),
md("""Work applications fell sharply in 2023–2025, while the income threshold went up and the 3/6-month unemployment rule came in, and they recovered slightly in 2026. Student and family applications are well down in 2026. This shows **timing, not cause**: the economy, processing capacity and other rules (e.g. seasonal workers) also move these numbers."""),

md("## 3. Who is coming"),
code("""fnat = a[(a.level == "case_type") & (a.case_type_en == FIRST) & (a.dimension == "nationality")
         & (a.dimension_value_en != "Unspecified")]
top = fnat[fnat.month.isin(last12)].groupby("dimension_value_en", observed=True)["count"].sum().nlargest(10)
top.sort_values().plot.barh(color="#257de0", width=.75, figsize=(8, 4.5))
plt.title("Top 10 nationalities, first permit applications, last 12 months"); plt.ylabel(""); plt.show()"""),
code("""fgn = a[(a.level == "basis_level") & (a.case_type_en == FIRST) & (a.dimension == "nationality")
        & a.month.isin(last12) & a.dimension_value_en.isin(top.index[:8])]
mix = fgn.pivot_table(index="dimension_value_en", columns="basis_level_en", values="count", aggfunc="sum", observed=True).fillna(0)
mix = mix[list(COLORS)].reindex(top.index[:8])
share = mix.div(mix.sum(axis=1), axis=0)
ax = share.iloc[::-1].plot.barh(stacked=True, color=list(COLORS.values()), width=.75, figsize=(9, 4.5))
ax.xaxis.set_major_formatter(mtick.PercentFormatter(1)); ax.set_ylabel(""); ax.legend(title="", loc="lower right")
plt.title("Why they apply: grounds mix, last 12 months"); plt.show()"""),
code("""keep = list(top.index[:3]) + ["Russian Federation"]
tr = fnat[fnat.dimension_value_en.isin(keep) & fnat.year.isin(full_years)].pivot_table(
    index="year", columns="dimension_value_en", values="count", aggfunc="sum", observed=True)[keep]
tr.plot(marker="o", lw=2, ms=4, color=["#257de0", "#f47230", "#00b894", "#6a4ce2"])
plt.title("First permit applications per year (full years)"); plt.xlabel(""); plt.legend(title=""); plt.show()
tr"""),
md("""South Asia and South-East Asia now dominate first permit applications. Bangladesh in particular has grown roughly tenfold since 2015, mainly through students and their families. Russia went from the largest source in 2022 to a small one."""),

md("## 4. Citizenship and asylum"),
code("""ca = a[(a.level == "case_type") & (a.case_type_en == "Citizenship application") & (a.dimension == "total")]
cm = ca.groupby("month")["count"].sum()
ax = cm[cm.index >= "2019-01-01"].plot(color="#257de0", lw=1.8)
ax.axvline(pd.Timestamp("2024-10-01"), color="#888", ls="--", lw=1)
ax.set_title("Citizenship applications per month (dashed: 8-year residence rule, 1 Oct 2024)"); ax.set_xlabel("")
plt.show()
print(f"Jul–Sep 2024 average: {cm['2024-07':'2024-09'].mean():,.0f}/month | Jan–Jun 2025 average: {cm['2025-01':'2025-06'].mean():,.0f}/month")
cd = d[(d.level == "case_type") & (d.case_type_en == "Citizenship application") & (d.dimension == "total")]
approval(cd, "year").style.format({"positive": "{:,.0f}", "negative": "{:,.0f}", "decisions": "{:,.0f}", "approval": "{:.1%}"})"""),
code("""groups = {
    "Protection granted": ["Asylum", "Subsidiary protection", "Humanitarian protection", "Others"],
    "Rejected": ["Negative", "Manifestly unfounded", "Subsequent application (before 12 June 2026)(no new grounds)",
                 "Subsequent application (no new grounds)"],
    "Another EU country responsible": ["Dublin", "Transfer decision (another member state is responsible)",
                                       "Received protection from an EU Member State"],
}
lookup = {s: g for g, subs in groups.items() for s in subs}
asy = d[(d.level == "case_type") & (d.case_type_en == "Asylum applications") & (d.dimension == "total") & d.sub_decision.notna()]
asy = asy.assign(outcome=asy.sub_decision_en.astype(str).map(lookup).fillna("Withdrawn, expired or other"))
oy = asy.pivot_table(index="year", columns="outcome", values="count", aggfunc="sum").fillna(0)
order = ["Protection granted", "Rejected", "Another EU country responsible", "Withdrawn, expired or other"]
oy[order].plot.bar(stacked=True, color=["#00b894", "#f47230", "#257de0", "#b9b7b0"], rot=0, width=.8)
plt.title("Asylum decisions by outcome (latest year partial)"); plt.xlabel(""); plt.legend(title=""); plt.show()
oy["recognition_rate"] = oy["Protection granted"] / (oy["Protection granted"] + oy["Rejected"])
oy["applications"] = a[(a.level == "case_type") & (a.case_type_en == "Asylum applications") & (a.dimension == "total")].groupby("year")["count"].sum()
oy[["applications"] + order + ["recognition_rate"]].style.format("{:,.0f}").format("{:.0%}", subset=["recognition_rate"])"""),
md("## 5. Permanent residence\nPermanent residence permits, including the long-term resident's EU permit (P-EU). From 8 Jan 2026: 6-year residence requirement (was 4), plus language and work-history requirements."),
code("""PERM = "Permanent residence permit"
pa = a[(a.level == "case_type") & (a.case_type_en == PERM) & (a.dimension == "total")]
pm = pa.groupby("month")["count"].sum()
ax = pm[pm.index >= "2019-01-01"].plot(color="#257de0", lw=1.8)
ax.axvline(pd.Timestamp("2026-01-08"), color="#888", ls="--", lw=1)
ax.set_title("Permanent residence applications per month (dashed: stricter rules, 8 Jan 2026)"); ax.set_xlabel("")
plt.show()
print(f"Peak month: {pm.idxmax():%b %Y} ({pm.max():,}) | average since Feb 2026: {pm['2026-02':].mean():,.0f}/month")
pdx = d[(d.level == "case_type") & (d.case_type_en == PERM) & (d.dimension == "total")]
py = approval(pdx, "year").join(pa.groupby("year")["count"].sum().rename("applications"))
py[["applications", "decisions", "positive", "negative", "approval"]].style.format("{:,.0f}").format("{:.1%}", subset=["approval"])"""),
code("""pn = a[(a.level == "case_type") & (a.case_type_en == PERM) & (a.dimension == "nationality")
       & a.month.isin(last12) & (a.dimension_value_en != "Unspecified")]
pn.groupby("dimension_value_en", observed=True)["count"].sum().nlargest(10).sort_values().plot.barh(color="#257de0", width=.75, figsize=(8, 4.5))
plt.title("Top 10 nationalities, permanent residence applications, last 12 months"); plt.ylabel(""); plt.show()"""),
md("""Applications peaked in December 2025, just before the stricter rules, and have stayed high since. Many applicants already meet the 6-year requirement. Decisions lag applications, so most 2026 decisions are probably still on applications filed under the old rules."""),
md("## 6. Arriving vs staying (estimate)\nMigri has no 'place of submission' field. First permits are usually applied for from abroad; extended and permanent permits by people already in Finland. Permit type is used as a stand-in, so treat this as an estimate."),
code("""TYPES = {"First residence permit to Finland": "First (≈ abroad)", "Extended residence permit": "Extended (in Finland)",
         "Permanent residence permit": "Permanent (in Finland)"}
at = a[(a.level == "case_type") & (a.dimension == "total") & a.case_type_en.isin(TYPES)]
tm = at.pivot_table(index="month", columns="case_type_en", values="count", aggfunc="sum", observed=True).fillna(0).rename(columns=TYPES)[list(TYPES.values())]
roll = tm.rolling(12).sum().dropna()
ax = roll[roll.index >= "2016-01-01"].plot(color=["#257de0", "#f47230", "#00b894"], lw=2)
ax.set_title("Applications by permit type, rolling 12-month total"); ax.set_xlabel(""); ax.legend(title="")
plt.show()
ytd_t = tm[tm.index.month.isin(months)].groupby(tm[tm.index.month.isin(months)].index.year).sum().astype(int)
ytd_t["share in Finland"] = (ytd_t.iloc[:, 1] + ytd_t.iloc[:, 2]) / ytd_t.sum(axis=1)
ytd_t.tail(5).style.format("{:,.0f}").format("{:.0%}", subset=["share in Finland"])"""),
md("""Applications from abroad (first permits) peaked in 2022–2024 and are now falling, while extensions and permanent permits keep rising. A growing share of Migri's work comes from people already living in Finland."""),
md("""The 2015 asylum wave shows up as a 2016 peak in decisions, when most were rejected. Since 2017, roughly half to 60% of decisions on the merits have granted some form of protection.

## Caveats
- Decisions are counted in the month they're registered, so applications and decisions in the same month aren't the same people.
- One person can get several decisions; the latest year is partial.
- Nationality, sex and age are separate breakdowns, not a cross-tabulation."""),
]

nb = nbf.v4.new_notebook(cells=cells, metadata={"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}})
out = ROOT / "notebooks" / "analysis.ipynb"
out.parent.mkdir(exist_ok=True)
NotebookClient(nb, timeout=600, kernel_name="python3", resources={"metadata": {"path": str(out.parent)}}).execute()
nbf.write(nb, out)
print(f"wrote {out.relative_to(ROOT)}")
