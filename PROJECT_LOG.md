# Project log

A running record of how this project was built: decisions, problems and results. Newest phase at the bottom.

---

## Goal

Build an automated pipeline on the Finnish Immigration Service's (Migri) public statistics and use it to answer four questions:

1. How often are residence permits approved, by grounds and nationality?
2. How did applications move around Finland's 2024–2026 rule changes?
3. Which nationalities apply, and on what grounds?
4. What are the trends in citizenship and asylum?
5. How did permanent residence applications respond to the January 2026 rule change? *(added in Phase 5)*
6. How many applications come from abroad vs from people already in Finland? *(added in Phase 6)*

Deliverables: a reproducible data pipeline, an analysis notebook, and a public website that updates itself.

---

## Phase 1: Finding the data (19 Dec 2026)

**Question:** does Migri publish data that can be downloaded automatically?

- Migri's statistics page points to the statistics service at [statistics.migri.fi](https://statistics.migri.fi). Each chart has a "Download CSV" button, but there's no documented API.
- The service is a single-page JavaScript app. Watching its network requests in the browser showed that **every number comes from one JSON file** (~56 MB), named after a content hash (e.g. `2ae6ac4a32acc6a46858019c1b5a70b1.json`).
- The hash changes on every update, so the URL can't be hard-coded. The JS bundle (`index-<hash>.js`) contains the current file name, and `index.html` names the bundle. That gives a reliable discovery chain: **index.html → bundle → data file**.
- The bundle also embeds the **label tables** (country names, permit types, decision outcomes in Finnish, Swedish and English) as `JSON.parse('…')` strings.

**Structure of the data file**

```
applications / decisions
  └─ month code (months since Jan 1970: 540 = Jan 2015)
       ├─ count, sexes{}, ages{}, nationalities{}, [decisions{}]
       └─ children: case group (ASIARYHMA_ID)
            └─ case type (ASIA_TYYPPI_ID)
                 └─ grounds level (KASITTELYPERUSTE_TASO_ID)   ← sometimes skipped
                      └─ grounds (KASITTELYPERUSTE_ID)
```

- Every node carries its own totals. Decision nodes also carry outcome counts (`decisions{}`) and, for some outcomes, sub-outcomes (`subDecisions{}`, e.g. asylum vs subsidiary protection).
- Sex, age and nationality are **separate marginal breakdowns**, not a cross-tabulation.

---

## Phase 2: Pipeline (19 Dec 2026)

**`scripts/fetch_migri.py`**

- Follows the discovery chain, downloads the data file, and flattens the tree into one long table: one row per (month, node, dimension value, outcome).
- Adds English labels, stores code columns as categoricals, and writes **one Parquet file per year** (zstd). That keeps each file small and avoids GitHub's 100 MB limit as the history grows.
- Writes lookup CSVs (code → en/fi/sv) and `metadata.json` (source file, fetch time, latest month).

**Design decisions**

| Decision | Why |
|---|---|
| Long format with a `level` column | One schema covers every level of the tree; analysts filter instead of joining |
| Keep codes and labels | Codes are stable; labels are for reading |
| Drop zero outcome counts | Cuts rows sharply without losing information |
| Parquet per year | Small, fast, diff-friendly; GitHub-safe |
| Deterministic output | Re-running on the same data produces byte-identical files, so the Action can tell "no new data" |

**Testing before real data.** The workspace couldn't reach migri.fi at first, so the parser was tested on a synthetic file in the same shape (including escaped quotes in the label strings and sub-decisions), and Parquet reads were checked across years with different category sets.

**Automation.** `.github/workflows/update-data.yml` runs twice a week (Mon/Thu) and on demand. It commits only when the processed data actually changes.

**First real run:** 535,409 application rows and 1,417,290 decision rows, Jan 2015 – Nov 2026, 5.5 MB of Parquet.

**Validation against the live site.** Five figures read directly from statistics.migri.fi matched exactly:

| Check | Site | Pipeline |
|---|---|---|
| Decisions, Jan–Nov 2026 | 156,293 | 156,293 |
| Applications, Jan–Nov 2026 | 159,101 | 159,101 |
| Positive decisions, Nov 2026 | 13,753 | 13,753 |
| Residence permit decisions, Nov 2026 | 11,154 | 11,154 |
| Applications from Bangladesh, Nov 2026 | 1,089 | 1,089 |

Every code in the data also has a label (no unmapped codes).

---

## Phase 3: Analysis (19 Dec 2026)

**`scripts/analysis.py`** computes all four analyses into `docs/data/insights.json`, which the website reads. **`notebooks/analysis.ipynb`** walks through the same work with charts (regenerate with `python scripts/build_notebook.py`).

**Definitions**

- *Approval rate* = positive ÷ (positive + negative). Withdrawn, expired and inadmissible cases are left out. "Positive" includes *fixed-term* and *with restrictions*.
- *Asylum recognition rate* = protection granted (asylum, subsidiary, humanitarian, other permit) ÷ (granted + rejected). Transfers to other EU countries are left out.
- Year-on-year comparisons use the **same months** of each year, because the latest year is partial and student applications are strongly seasonal.

**Rule-change timeline** (each checked against migri.fi, valtioneuvosto.fi or kela.fi):

| Date | Change |
|---|---|
| 1 Oct 2024 | Citizenship: residence requirement 5 → 8 years |
| 1 Jan 2025 | New minimum income for employed-person permits; TE Office permit work moves to Migri |
| 11 Jun 2025 | 3/6-month unemployment rule for work-based permits |
| 16 Jun 2025 | Stricter family reunification rules |
| 8 Jan 2026 | Permanent residence: 4 → 6 years, plus language and work-history requirements |
| 12 Jun 2026 | EU Pact on Migration and Asylum applies |
| 8 Dec 2026 | Student permits can be withdrawn if the student receives social assistance |

**Findings (data through Nov 2026)**

1. **Approval rates.** Work is the hardest route: 73% of first work-permit decisions were positive in 2025, down from 86% in 2021–2022. Studies (91%) and family (90%) were higher. By nationality, the last 12 months ranged from 64% (Iraq) to 99% (Japan). For work permits, approval fell most for Bangladesh (66% → 46%) and Vietnam (67% → 49%) and rose for India (71% → 82%). This matches Migri's own mid-2025 note that negative first work-permit decisions rose from 19% to 23%.
2. **Rule changes.** Work applications in Jan–Nov fell from 19,961 (2022) to 10,533 (2025), then rose 11% in 2026. In Jan–Nov 2026, student applications were down 26% and family applications down 30% on 2025. The summer 2026 student peak was about a third below 2025.
3. **Who is coming.** India, Bangladesh and the Philippines are the top sources of first permit applications. Bangladesh grew from 373 (2015) to 4,154 (2025), mostly students and families. Russia fell from the largest source in 2022 (7,898) to 1,193 in 2025. Somalia's applications are almost all family-based.
4. **Citizenship and asylum.** Applications rushed ahead of the 8-year rule: about 2,000 a month in Jul–Sep 2024, then about 700 a month in Jan–Jun 2025. Citizenship approval fell from 89% (2025) to 84% (Jan–Nov 2026). Asylum applications peaked at 32,477 in 2015. The resulting 2016 decisions had a 35% recognition rate; in 2025 it was 53%.

**Limits.** The data shows timing, not cause. The economy, processing capacity and other rules (e.g. the Seasonal Workers Act change in Feb 2025) also move these numbers. Decisions are counted in the month they're registered, so applications and decisions in the same month aren't the same people.

---

## Phase 4: Website (19 Dec 2026)

- `docs/index.html`: a single static page (Chart.js) published with GitHub Pages from the `docs/` folder.
- It reads `docs/data/insights.json`, and the "key findings" sentences are **computed from the data in the browser**, so the text stays correct after each update.
- Accessibility: legends on every multi-series chart, a "Show data" table under each chart, dark mode with its own palette, and works on mobile.
- The workflow now reruns `analysis.py` whenever new data lands, so the site updates itself.

---

## Phase 5: Permanent residence (19 Dec 2026)

Permanent residence permits were already in the data as their own case type (`Permanent residence permit`). It covers the national permanent permit and the long-term resident's EU permit (P-EU). This phase adds them as a fifth analysis to `analysis.py`, the website (section 5) and the notebook.

**Findings (data through Nov 2026)**

- Applications peaked in **December 2025 at 2,407**, the highest month on record, just before stricter rules applied to applications from 8 Jan 2026 (6-year residence requirement instead of 4, plus language and work history).
- Demand hasn't dropped: about 1,550 applications a month since February 2026, and Jan–Nov 2026 is **+8%** on the same months of 2025 (17,545 vs 16,308).
- Decisions lag: 11,759 in Jan–Nov 2026 against 14,912 in 2025. Approval is still high but edging down (95.1% in 2025 → 93.6% in 2026).
- Largest applicant groups in the last 12 months: Russia, India, the Philippines, Pakistan and Bangladesh. In 2025 the list was Russia, Ukraine, Iraq, Syria, India. The shift towards South Asia likely reflects the 2019–2022 work and study arrivals reaching the residence requirement (an interpretation, not tested).

Most 2026 decisions are probably still on applications filed under the old rules, so the real effect of the new requirements should show in 2027 data.

---

## Phase 6: Arriving vs staying (19 Dec 2026)

**Question:** how many applications are submitted from abroad, and how many inside Finland?

**Problem:** the Migri data has **no "place of submission" field**. None of the 137 grounds labels or other codes record it.

**Workaround: permit type as a stand-in.** Migri itself describes a first residence permit as one that immigrants usually apply for from abroad before moving, and work permits must as a rule be applied for abroad. Extended and permanent permits are applied for by people already living in Finland. So:

- First residence permit → **≈ from abroad** (upper bound; some are applied for in Finland)
- Extended + permanent permit → **in Finland**

Rolling 12-month totals are used for the trend chart, because student first permits peak every summer.

**Findings (data through Nov 2026)**

- In 2022, first-permit applications were 53% higher than extensions (51,367 vs 33,552). By 2024–2025 the two were about level.
- Jan–Nov 2026 vs Jan–Nov 2025: first permits **−20%**, extensions **+13%**, permanent permits **+8%**.
- In the 12 months to Nov 2026, about **65%** of these applications came from people already in Finland.

**For an exact split:** Migri does custom statistics requests for a fee (tietopalvelut(at)migri.fi). Applications by place of submission (Finnish mission/VFS abroad vs Migri service point in Finland) could be asked for.

---

## Phase 7: Website redesign (19 Dec 2026)

Three template options were mocked up as interactive designs: an **editorial story** (A), a **dark dashboard** (B) and a **country explorer** (C). The chosen direction was **A with C's country picker built in as a chapter**.

**What changed on the site**

- Editorial layout: a big headline, a strip of four key numbers, a sticky chapter menu, and six chapters with alternating backgrounds. Headings use Space Grotesk and body text Inter.
- **Chapter 1** gets a route picker (Work / Studies / Family) that highlights that line on the approval chart and shows its latest rate.
- **Chapter 2** shows the same-months comparison as small-multiple bars, one panel per route.
- **Chapter 3 is the new country explorer.** You pick one of the eight largest nationalities, and the page shows its applications, approval rate, work-permit approval before → now, a per-year history, and why people apply (work / studies / family). A comparison table highlights the selected country.
- The **headline and every finding are computed from the data in the browser**, including each country's short description. So the text stays correct after each automatic update. The headline only claims "fewer applying from abroad, more staying" while the data shows it.
- Dark mode, mobile layout, "Show data" tables under each chart and keyboard-usable controls are kept.

**Data:** `analysis.py` now also writes `country_profiles` (the top 8 countries for the last 12 months: grounds mix, approval, work-permit approval for both 12-month periods where each has at least 100 decisions, and yearly history).

---

## Next ideas

- Processing times (Migri publishes these separately)
- A forecast of monthly applications by grounds
- Breakdowns by sex and age for work and study permits
- A Power BI version of the dashboard for the portfolio
