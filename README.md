# Finland Immigration Statistics

Monthly applications and decisions handled by the Finnish Immigration Service (Migri), January 2015 onwards. The data is pulled automatically from [statistics.migri.fi](https://statistics.migri.fi) and stored as tidy Parquet tables for analysis.

## What's covered

- **Applications** and **decisions**, monthly
- **Case groups:** residence permit, international protection, citizenship, removal from the country, travel documents, right of residence
- Drill-down by **case type** (e.g. first permit, extended permit) and **grounds** (e.g. work → specialist)
- **Decision outcomes** (positive, negative, withdrawn, …)
- Breakdowns by **sex**, **age group** and **nationality** (~200 countries)

## How it works

`scripts/fetch_migri.py` finds the service's current data file (its name changes on every update), downloads it, flattens the tree into long format and adds English labels. A GitHub Action (`.github/workflows/update-data.yml`) runs it twice a week and commits only when Migri has published new numbers.

```bash
pip install -r requirements.txt
python scripts/fetch_migri.py
```

## Data layout

```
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
