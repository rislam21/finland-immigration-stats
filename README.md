# Finland Immigration Statistics

Monthly applications and decisions handled by the Finnish Immigration Service (Migri), January 2015 onwards. The data is pulled automatically from [statistics.migri.fi](https://statistics.migri.fi), stored as tidy Parquet tables and analysed.

**🌐 Website:** [rislam21.github.io/finland-immigration-stats](https://rislam21.github.io/finland-immigration-stats/) · **📓 Notebook:** [`notebooks/analysis.ipynb`](notebooks/analysis.ipynb) · **📝 Project log:** [`PROJECT_LOG.md`](PROJECT_LOG.md)

## Analyses

1. **Approval rates:** first residence permits by grounds (work, studies, family) and by nationality
2. **Rule changes:** monthly applications around Finland's 2024–2026 rule changes
3. **Who is coming:** an interactive country explorer for the top nationalities (applications, approval, why they apply), and how the mix has shifted
4. **Citizenship and asylum:** the rush before the 8-year rule, approval rates and asylum outcomes
5. **Permanent residence:** the rush before the January 2026 rules, the decision backlog and top nationalities
6. **Arriving vs staying:** applications from abroad vs from people already in Finland (estimated from permit type, since Migri doesn't publish place of submission)

Headline findings (data through Nov 2026) are in the [project log](PROJECT_LOG.md#phase-3-analysis-19-dec-2026). The website recomputes them after every update.

## What's covered

- **Applications** and **decisions**, monthly
- **Case groups:** residence permit, international protection, citizenship, removal from the country, travel documents, right of residence
- Drill-down by **case type** (e.g. first permit, extended permit) and **grounds** (e.g. work → specialist)
- **Decision outcomes** (positive, negative, withdrawn, …)
- Breakdowns by **sex**, **age group** and **nationality** (~200 countries)

## How it works

```
statistics.migri.fi ──► fetch_migri.py ──► data/processed/*.parquet ──► analysis.py ──► docs/data/insights.json ──► website
                                                                    └─► notebooks/analysis.ipynb
```

- `scripts/fetch_migri.py` finds the service's current data file (its name changes on every update), downloads it, flattens the tree into long format and adds English labels.
- `scripts/analysis.py` computes the six analyses into `docs/data/insights.json`.
- `docs/index.html` is the website (GitHub Pages, `docs/` folder). It draws the charts and writes the findings from that JSON.
- `scripts/build_notebook.py` regenerates and runs the notebook.
- A GitHub Action (`.github/workflows/update-data.yml`) runs twice a week. When Migri has published new numbers, it commits the data and rebuilds the website data.

```bash
pip install -r requirements.txt
python scripts/fetch_migri.py      # download + process
python scripts/analysis.py         # website data
python scripts/build_notebook.py   # notebook (pip install -r requirements-notebook.txt)
```

## Data layout

```
docs/
  index.html               # website
  data/insights.json       # analysis results the website reads
notebooks/analysis.ipynb
data/
  processed/
    applications/<year>.parquet
    decisions/<year>.parquet
    metadata.json          # source file, fetch time, latest month
  lookups/*.csv            # code → English / Finnish / Swedish labels
```

Each row is one count:

| column | meaning |
|---|---|
| `kind` | `applications` or `decisions` |
| `month` | first day of the month |
| `level` | aggregation level: `month`, `case_group`, `case_type`, `basis_level`, `basis` |
| `case_group`, `case_type`, `basis_level`, `basis` | codes (plus `*_en` labels) |
| `dimension` | `total`, `sex`, `age` or `nationality` |
| `dimension_value` | e.g. `f`, `18-34`, `22` (plus `dimension_value_en`) |
| `decision`, `sub_decision` | outcome codes (decisions only; empty = all outcomes) |
| `count` | number of applications or decisions |

### Rules to avoid double counting

1. **Pick one `level`.** Every level carries its own totals, so summing across levels counts the same cases several times.
2. **Pick one `dimension`.** Sex, age and nationality are separate breakdowns of the same total, not a cross-tabulation (you can't get "women from Bangladesh aged 18–34").
3. **For totals, use `decision` empty.** Outcome rows split the total.
4. **Grounds may skip a level.** Some case types go straight to `basis` without a `basis_level`.

```python
import pandas as pd

dec = pd.read_parquet("data/processed/decisions")

# Monthly decisions by case group
by_group = dec[(dec.level == "case_group") & (dec.dimension == "total") & dec.decision.isna()]

# Approval rate for residence permits by nationality, 2025
rp = dec[(dec.level == "case_group") & (dec.case_group_en == "Residence permit")
         & (dec.dimension == "nationality") & (dec.month.dt.year == 2025)]
total = rp[rp.decision.isna()].groupby("dimension_value_en", observed=True)["count"].sum()
positive = rp[rp.decision_en == "Positive"].groupby("dimension_value_en", observed=True)["count"].sum()
rate = (positive / total).sort_values()
```

## Caveats (from Migri)

- Decisions are counted in the month they were entered in the register, so applications and decisions in the same month can't be compared directly.
- One person can get several decisions.
- Extended residence permits and EU registrations moved from the police to Migri in 2017, so 2015–2016 figures for those aren't complete.

Source: Finnish Immigration Service, [statistics.migri.fi](https://statistics.migri.fi).
