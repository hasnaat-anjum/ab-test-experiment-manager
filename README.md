# A/B Test Experiment Manager

**Plan, track, and analyze A/B tests from your terminal — with real statistics, a decision log, and shareable reports. No SaaS subscription, no dependencies, your data stays in one local JSON file.**

![Python](https://img.shields.io/badge/python-3.9%2B-blue) ![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![License](https://img.shields.io/badge/license-MIT-green) ![Tests](https://img.shields.io/badge/tests-62%20passing-brightgreen)

---

## What it does

A complete experiment workflow in one CLI:

1. **Plan** — sample-size calculator: give it your baseline conversion rate, the smallest lift worth detecting (MDE), confidence, power, and daily visitors. It tells you visitors per variant, total, estimated days, and an MDE sensitivity table so you can see what a bolder test would cost.
2. **Track** — create multi-variant experiments (control + any number of variants, custom traffic splits, hypothesis, page, channel, start date). Add daily results manually or import a CSV exported from your analytics/e-commerce platform. Re-importing is safe: the same date + variant replaces instead of duplicating, and bad rows are reported by line number without blocking the good ones.
3. **Analyze** — per-variant conversion rate, absolute and relative lift, two-proportion z-test p-value, confidence interval for the lift, **Bonferroni correction** when testing multiple variants, **Bayesian probability** that a variant truly beats control, a **sample-ratio-mismatch (SRM) chi-square check** that catches broken randomization, achieved power, remaining sample/days, revenue-per-visitor and projected monthly revenue impact — finished with a plain-English recommendation: **ship / keep running / stop (variant losing) / inconclusive**, with the reasons spelled out and peeking + minimum-duration (full weekly cycle) warnings.
4. **Report & decide** — export terminal, Markdown, JSON, CSV, or a self-contained HTML report (inline CSS, no JavaScript) you can email to a client or manager. Log the shipping decision so the experiment history becomes a permanent decision record.

## The problem it fills

Free online A/B calculators give you one p-value and then forget your test exists — no planning, no history, no SRM check, no multiple-variant correction, no revenue impact, no record of what you decided and why. Full experimentation platforms solve that, but they're paid SaaS priced for product teams, and your data lives on their servers.

Marketers, freelancers, and small-business owners running landing-page, pricing, email, or ad tests in tools like Google Analytics, Shopify, WooCommerce, or an email platform already *have* the numbers — they just need trustworthy math and a memory. This tool is that missing middle: export a CSV, import it, get a defensible ship/stop decision and a report you can share.

## Who benefits

- **Digital marketers & CRO freelancers** running client tests who need client-ready reports
- **Small e-commerce / SaaS owners** testing headlines, pricing, CTAs, and checkout flows
- **Agencies** that want an auditable experiment + decision history per client (one data file each)
- **Students & analysts** who want to see exactly how the statistics work — every formula is implemented from scratch and commented

## Quick start

Requires Python 3.9+. **No dependencies to install** (standard library only).

```bash
git clone https://github.com/hasnaat-anjum/ab-test-experiment-manager.git
cd ab-test-experiment-manager

# See it work end-to-end with fictional demo data:
python main.py demo
```

The demo seeds a 14-day, 3-variant landing-page headline test (with revenue) and analyzes it: the benefit-led headline wins at +23.9% relative lift, and the tool recommends shipping it with the projected monthly revenue impact.

## How to use

Global option `--data <file>` (before the subcommand) chooses the JSON data file; default is `abtest-data.json` in the current directory. Use one file per client/project.

### 1. Plan the test before you launch

```bash
python main.py plan --baseline 0.05 --mde 0.10 --daily-visitors 2000
```

```
Sample-size plan (95% confidence, 80% power, 2 variants)
  Baseline rate        : 5.00%
  Minimum detectable   : 10.0% relative (5.00% -> 5.50%)
  Visitors per variant : 31,234
  Total visitors       : 62,468
  At 2,000/day          : ~32 day(s) (run at least 7 for a full weekly cycle)

  Sensitivity — visitors per variant by MDE:
      5.0% relative MDE :    122,124/variant  (~123 days)
      7.5% relative MDE :     54,903/variant  (~55 days)
     10.0% relative MDE :     31,234/variant  (~32 days)  <- your MDE
     15.0% relative MDE :     14,193/variant  (~15 days)
     20.0% relative MDE :      8,158/variant  (~9 days)
```

Rates accept either form: `--baseline 0.05` or `--baseline 5` both mean 5%. Options: `--confidence`, `--power`, `--variants` (including control).

### 2. Create the experiment

```bash
python main.py create --name "Pricing Page CTA" \
  --hypothesis "A green, benefit-led CTA will lift trial signups" \
  --page /pricing --channel "Organic + paid" \
  --variants "Control:50,Green Button:50" \
  --baseline 0.05 --mde 0.10
```

The first variant is the control. Passing `--baseline`/`--mde` stores the planned sample size, which powers the progress %, peeking warning, and days-remaining estimates. Other commands: `list`, `show <id>`, `delete <id>`.

### 3. Add results

Manually, one day at a time:

```bash
python main.py add-result pricing-page-cta --date 2026-12-01 \
  --variant "Control" --visitors 1000 --conversions 50 --revenue 2450
```

Or import a CSV (see [`examples/sample-results.csv`](examples/sample-results.csv)):

```bash
python main.py import-csv pricing-page-cta results.csv
```

CSV columns: `date, variant, visitors, conversions` and optional `revenue`. Common header aliases are accepted (`day`, `variation`, `sessions`, `orders`, `sales`, …), thousands separators and currency symbols are cleaned, invalid rows are reported with line numbers, and re-importing the same file replaces rows instead of duplicating them.

### 4. Analyze

```bash
python main.py analyze pricing-page-cta
```

You get the results table (rate, relative lift, Bonferroni-adjusted p-value, Bayesian P(better), lift confidence interval), revenue-per-visitor with projected monthly impact, the SRM health check, progress vs. planned sample, warnings, and the recommendation with reasons. `--confidence 90` changes the confidence level.

### 5. Export a report and log the decision

```bash
python main.py report pricing-page-cta --format html --out report.html
python main.py report pricing-page-cta --format markdown --out report.md
python main.py report pricing-page-cta --format json
python main.py report pricing-page-cta --format csv --out results.csv

python main.py decide pricing-page-cta --variant "Green Button" \
  --note "Shipped after 14 days, +24% lift, revenue impact positive"
```

A sample Markdown report is in [`examples/sample-report.md`](examples/sample-report.md).

## Features

- **Planning:** sample-size calculator with confidence/power options, days estimate, MDE sensitivity table
- **Experiments:** unlimited variants with custom traffic splits, hypothesis/page/channel metadata, planned → running → decided lifecycle, decision log
- **Data:** manual entry + forgiving CSV import (header aliases, row-level error reporting, dedup/replace, optional revenue)
- **Statistics:** two-proportion z-test, lift confidence intervals, Bonferroni correction, Bayesian P(variant beats control) via deterministic numerical integration (no randomness — same data, same answer), SRM chi-square check, achieved power, remaining sample/days
- **Revenue:** revenue-per-visitor, lift vs. control, projected monthly impact at current traffic
- **Guardrails:** peeking warning, minimum 7-day (full weekly cycle) warning, too-few-visitors warning, SRM blocks a ship recommendation
- **Reports:** terminal, Markdown, JSON, CSV, self-contained HTML (inline CSS, zero JavaScript/external assets)
- **Persistence:** atomic JSON writes with automatic `.bak` backup; human-readable data file you can version-control
- **Demo:** `python main.py demo` seeds a realistic fictional experiment and analyzes it

## Statistics notes & limitations (honest version)

- The z-test and sample-size formulas use the standard **normal approximation** for two proportions. With very low conversion counts (roughly < 30 conversions per variant), treat p-values as approximate.
- Bayesian probabilities use **uniform Beta(1, 1) priors** — no prior knowledge baked in. The posterior integral is computed numerically (Simpson's rule), deterministically.
- **Bonferroni** correction is conservative; it controls false positives across variants at the cost of some power. That's the safe default for marketing decisions.
- Revenue impact assumes current daily traffic continues and uses revenue-per-visitor differences; it does not model seasonality or variance in order values (no significance test on revenue itself).
- This is a **fixed-horizon** tool: it warns about peeking rather than implementing sequential testing. Decide at the planned sample size (and after a full weekly cycle) for the stated error rates to hold.
- It analyzes aggregated daily counts, not user-level data, so it cannot do CUPED/variance reduction or segment analysis.

## Project structure

```
ab-test-experiment-manager/
├── main.py                  # entry point (python main.py ...)
├── abtest/
│   ├── cli.py               # argparse CLI: plan/create/import/analyze/report/...
│   ├── stats.py             # z-test, sample size, power, Bayesian, SRM (from scratch)
│   ├── analysis.py          # aggregates + recommendation engine
│   ├── store.py             # experiment model + atomic JSON persistence
│   ├── csv_import.py        # forgiving CSV import with row errors
│   ├── reports.py           # text / Markdown / JSON / CSV / HTML renderers
│   └── demo.py              # seeded fictional demo experiment
├── examples/
│   ├── sample-results.csv   # 14 days x 3 variants, importable
│   └── sample-report.md     # generated report for the demo
└── tests/                   # 62 unittest tests
```

## Running the tests

```bash
python -m unittest discover -s tests -v
```

Tests cover the statistics against known values (normal quantiles, z-test, sample size, chi-square, Bayesian probabilities), SRM detection, CSV import edge cases, persistence/backup, every recommendation branch, all report formats, and the full CLI workflow.

## Technologies

Python 3.9+ standard library only — `argparse`, `csv`, `json`, `math`, `html`. No `requirements.txt` installs needed; the file exists only to state that. Also installable as a package (`pip install .` gives an `abtest` command) via `pyproject.toml`.

## License

MIT — see [LICENSE](LICENSE).

---

Built by [Hasnaat Anjum](https://github.com/hasnaat-anjum) as part of a daily open-source project series for freelancers, sellers, and marketers.
