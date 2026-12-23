"""Report renderers: terminal text, Markdown, JSON, CSV, standalone HTML.

All renderers take the dict produced by :func:`abtest.analysis.analyze`
so every format shows identical numbers. The HTML report is fully
self-contained (inline CSS, no JavaScript, no external assets) so it
can be emailed or archived as a single file.
"""

from __future__ import annotations

import csv
import html
import io
import json


def _pct(x, digits=2):
    return "—" if x is None else f"{x * 100:.{digits}f}%"


def _signed_pct(x, digits=1):
    if x is None:
        return "—"
    if x == float("inf"):
        return "+∞"
    return f"{x * 100:+.{digits}f}%"


def _money(x):
    return "—" if x is None else f"${x:,.2f}"


def _p_value(p):
    if p is None:
        return "—"
    return "<0.0001" if p < 0.0001 else f"{p:.4f}"


# --------------------------------------------------------------------------
# Terminal / plain text
# --------------------------------------------------------------------------

def render_text(a: dict) -> str:
    lines = []
    lines.append(f"A/B TEST: {a['experiment_name']}  ({a['experiment_id']})")
    lines.append("=" * 72)
    if a["hypothesis"]:
        lines.append(f"Hypothesis : {a['hypothesis']}")
    meta = " | ".join(x for x in [
        f"Page: {a['page']}" if a["page"] else "",
        f"Channel: {a['channel']}" if a["channel"] else "",
        f"Started: {a['start_date']}",
        f"Status: {a['status']}",
        f"Runtime: {a['runtime_days']} day(s)",
        f"Visitors: {a['total_visitors']:,}",
    ] if x)
    lines.append(meta)
    lines.append("")
    header = (f"{'Variant':<22}{'Visitors':>10}{'Conv.':>8}{'Rate':>9}"
              f"{'Rel. lift':>11}{'Adj. p':>9}{'P(better)':>11}")
    lines.append(header)
    lines.append("-" * len(header))
    for v in a["variants"]:
        if v["is_control"]:
            lines.append(f"{v['name'] + ' (control)':<22}{v['visitors']:>10,}"
                         f"{v['conversions']:>8,}{_pct(v['conversion_rate']):>9}"
                         f"{'—':>11}{'—':>9}{'—':>11}")
        else:
            lines.append(f"{v['name']:<22}{v['visitors']:>10,}"
                         f"{v['conversions']:>8,}{_pct(v['conversion_rate']):>9}"
                         f"{_signed_pct(v['relative_lift']):>11}"
                         f"{_p_value(v['p_value_bonferroni']):>9}"
                         f"{_pct(v['prob_better_bayesian'], 1):>11}")
            lines.append(
                f"    {a['confidence']:.0%} CI for lift: "
                f"{_signed_pct(v['relative_ci_low'])} to "
                f"{_signed_pct(v['relative_ci_high'])} relative "
                f"({v['ci_low'] * 100:+.2f} to {v['ci_high'] * 100:+.2f} "
                "percentage points)")
            if v.get("revenue_per_visitor") is not None:
                lines.append(
                    f"    Revenue/visitor {_money(v['revenue_per_visitor'])} "
                    f"({v['rpv_lift']:+.2f} vs control) -> projected monthly "
                    f"impact {_money(v['projected_monthly_impact'])}")
    lines.append("")
    srm = a["srm"]
    lines.append(f"SRM check: chi-square = {srm['chi_square']:.2f} "
                 f"(df {srm['df']}), p = {_p_value(srm['p_value'])} -> "
                 + ("MISMATCH — split is broken!" if srm["mismatch"]
                    else "split looks healthy"))
    if a["progress"]:
        p = a["progress"]
        lines.append(f"Progress: {p['percent_complete']:.0f}% of planned "
                     f"{p['planned_per_variant_n']:,}/variant "
                     f"({p['remaining_per_variant']:,} visitors/variant left, "
                     f"~{p['estimated_days_remaining']} day(s))")
        if "achieved_power_for_planned_mde" in p:
            lines.append(f"Achieved power for planned MDE: "
                         f"{p['achieved_power_for_planned_mde']:.1%}")
    for w in a["warnings"]:
        lines.append(f"WARNING: {w}")
    rec = a["recommendation"]
    lines.append("")
    lines.append(f"RECOMMENDATION: {rec['headline']}")
    for reason in rec["reasons"]:
        lines.append(f"  - {reason}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Markdown
# --------------------------------------------------------------------------

def render_markdown(a: dict) -> str:
    lines = [f"# A/B Test Report: {a['experiment_name']}", ""]
    if a["hypothesis"]:
        lines += [f"**Hypothesis:** {a['hypothesis']}", ""]
    lines += [
        f"- **Status:** {a['status']}  |  **Started:** {a['start_date']}  |  "
        f"**Runtime:** {a['runtime_days']} day(s)  |  "
        f"**Total visitors:** {a['total_visitors']:,}",
    ]
    if a["page"] or a["channel"]:
        lines.append(f"- **Page:** {a['page'] or '—'}  |  "
                     f"**Channel:** {a['channel'] or '—'}")
    lines += ["", "## Results", "",
              "| Variant | Visitors | Conversions | Rate | Rel. lift | "
              f"{a['confidence']:.0%} CI (relative) | Adj. p-value | "
              "P(better) | Revenue/visitor |",
              "|---|---:|---:|---:|---:|---|---:|---:|---:|"]
    for v in a["variants"]:
        if v["is_control"]:
            lines.append(
                f"| {v['name']} (control) | {v['visitors']:,} | "
                f"{v['conversions']:,} | {_pct(v['conversion_rate'])} | — | — "
                f"| — | — | {_money(v['revenue_per_visitor'])} |")
        else:
            lines.append(
                f"| {v['name']} | {v['visitors']:,} | {v['conversions']:,} | "
                f"{_pct(v['conversion_rate'])} | {_signed_pct(v['relative_lift'])} | "
                f"{_signed_pct(v['relative_ci_low'])} to "
                f"{_signed_pct(v['relative_ci_high'])} | "
                f"{_p_value(v['p_value_bonferroni'])} | "
                f"{_pct(v['prob_better_bayesian'], 1)} | "
                f"{_money(v['revenue_per_visitor'])} |")
            if v.get("projected_monthly_impact") is not None:
                lines.append(
                    f"| ↳ projected monthly revenue impact if shipped | | | | "
                    f"| | | | **{_money(v['projected_monthly_impact'])}** |")
    srm = a["srm"]
    lines += ["", "## Health checks", "",
              f"- **Sample ratio mismatch:** chi-square = {srm['chi_square']:.2f} "
              f"(df {srm['df']}), p = {_p_value(srm['p_value'])} — "
              + ("**MISMATCH, do not trust results**" if srm["mismatch"]
                 else "split looks healthy")]
    if a["progress"]:
        p = a["progress"]
        lines.append(
            f"- **Progress:** {p['percent_complete']:.0f}% of planned "
            f"{p['planned_per_variant_n']:,}/variant "
            f"(~{p['estimated_days_remaining']} day(s) remaining)")
        if "achieved_power_for_planned_mde" in p:
            lines.append(f"- **Achieved power for planned MDE:** "
                         f"{p['achieved_power_for_planned_mde']:.1%}")
    if a["warnings"]:
        lines += ["", "## Warnings", ""] + [f"- ⚠️ {w}" for w in a["warnings"]]
    rec = a["recommendation"]
    lines += ["", "## Recommendation", "", f"**{rec['headline']}**", ""]
    lines += [f"- {r}" for r in rec["reasons"]]
    lines += ["", "---",
              "*Generated by A/B Test Experiment Manager. P-values are "
              "two-proportion z-tests with Bonferroni correction; "
              "P(better) is the Bayesian posterior probability with "
              "uniform priors.*"]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# JSON / CSV
# --------------------------------------------------------------------------

def render_json(a: dict) -> str:
    def clean(obj):
        if isinstance(obj, float) and obj == float("inf"):
            return None
        if isinstance(obj, dict):
            return {k: clean(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [clean(v) for v in obj]
        return obj
    return json.dumps(clean(a), indent=2) + "\n"


def render_csv(a: dict) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["variant", "is_control", "split_percent", "visitors",
                     "conversions", "conversion_rate", "absolute_lift",
                     "relative_lift", "p_value", "p_value_bonferroni",
                     "ci_low", "ci_high", "prob_better_bayesian",
                     "revenue", "revenue_per_visitor",
                     "projected_monthly_impact"])
    for v in a["variants"]:
        writer.writerow([
            v["name"], v["is_control"], v["split"], v["visitors"],
            v["conversions"], f"{v['conversion_rate']:.6f}",
            "" if v["is_control"] else f"{v['absolute_lift']:.6f}",
            "" if v["is_control"] or v["relative_lift"] == float("inf")
            else f"{v['relative_lift']:.6f}",
            "" if v["is_control"] else f"{v['p_value']:.6g}",
            "" if v["is_control"] else f"{v['p_value_bonferroni']:.6g}",
            "" if v["is_control"] else f"{v['ci_low']:.6f}",
            "" if v["is_control"] else f"{v['ci_high']:.6f}",
            "" if v["is_control"] else f"{v['prob_better_bayesian']:.6f}",
            "" if v["revenue"] is None else f"{v['revenue']:.2f}",
            "" if v["revenue_per_visitor"] is None
            else f"{v['revenue_per_visitor']:.4f}",
            "" if v["is_control"] or v.get("projected_monthly_impact") is None
            else f"{v['projected_monthly_impact']:.2f}",
        ])
    return buf.getvalue()


# --------------------------------------------------------------------------
# Self-contained HTML (inline CSS, no JavaScript)
# --------------------------------------------------------------------------

def render_html(a: dict) -> str:
    e = html.escape
    rec = a["recommendation"]
    action_color = {"ship": "#137333", "keep_running": "#b06000",
                    "stop_losing": "#a50e0e",
                    "inconclusive": "#5f6368"}.get(rec["action"], "#5f6368")

    rows = []
    for v in a["variants"]:
        if v["is_control"]:
            cells = (f"<td>{e(v['name'])} <span class='tag'>control</span></td>"
                     f"<td>{v['visitors']:,}</td><td>{v['conversions']:,}</td>"
                     f"<td>{_pct(v['conversion_rate'])}</td>"
                     "<td>—</td><td>—</td><td>—</td>"
                     f"<td>{_money(v['revenue_per_visitor'])}</td>")
        else:
            sig = " <span class='tag good'>significant</span>" if v["significant"] else ""
            cells = (f"<td>{e(v['name'])}{sig}</td>"
                     f"<td>{v['visitors']:,}</td><td>{v['conversions']:,}</td>"
                     f"<td>{_pct(v['conversion_rate'])}</td>"
                     f"<td>{_signed_pct(v['relative_lift'])}"
                     f"<div class='sub'>{a['confidence']:.0%} CI "
                     f"{_signed_pct(v['relative_ci_low'])} to "
                     f"{_signed_pct(v['relative_ci_high'])}</div></td>"
                     f"<td>{_p_value(v['p_value_bonferroni'])}</td>"
                     f"<td>{_pct(v['prob_better_bayesian'], 1)}</td>"
                     f"<td>{_money(v['revenue_per_visitor'])}"
                     + (f"<div class='sub'>~{_money(v['projected_monthly_impact'])}/mo "
                        "if shipped</div>"
                        if v.get("projected_monthly_impact") is not None else "")
                     + "</td>")
        rows.append(f"<tr>{cells}</tr>")

    warnings = "".join(f"<li>⚠️ {e(w)}</li>" for w in a["warnings"])
    reasons = "".join(f"<li>{e(r)}</li>" for r in rec["reasons"])
    srm = a["srm"]
    progress = ""
    if a["progress"]:
        p = a["progress"]
        progress = (f"<p><strong>Progress:</strong> {p['percent_complete']:.0f}% "
                    f"of planned {p['planned_per_variant_n']:,}/variant "
                    f"(~{p['estimated_days_remaining']} day(s) remaining)</p>")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>A/B Test Report: {e(a['experiment_name'])}</title>
<style>
  body {{ font-family: -apple-system, "Segoe UI", Roboto, Helvetica, Arial,
         sans-serif; margin: 0; background: #f6f8fa; color: #1f2328; }}
  .wrap {{ max-width: 920px; margin: 32px auto; padding: 0 20px 48px; }}
  .card {{ background: #fff; border: 1px solid #d8dee4; border-radius: 12px;
           padding: 24px 28px; margin-bottom: 20px; }}
  h1 {{ font-size: 26px; margin: 0 0 8px; }}
  h2 {{ font-size: 18px; margin: 0 0 12px; }}
  .meta {{ color: #57606a; font-size: 14px; line-height: 1.6; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 15px; }}
  th, td {{ text-align: right; padding: 10px 8px;
            border-bottom: 1px solid #eaeef2; vertical-align: top; }}
  th:first-child, td:first-child {{ text-align: left; }}
  th {{ color: #57606a; font-weight: 600; font-size: 13px;
        text-transform: uppercase; letter-spacing: .04em; }}
  .tag {{ background: #eaeef2; color: #57606a; border-radius: 20px;
          padding: 1px 8px; font-size: 12px; }}
  .tag.good {{ background: #d3f8db; color: #137333; }}
  .sub {{ color: #57606a; font-size: 12px; margin-top: 2px; }}
  .rec {{ border-left: 6px solid {action_color}; }}
  .rec h2 {{ color: {action_color}; }}
  ul {{ margin: 8px 0; padding-left: 20px; line-height: 1.6; }}
  .foot {{ color: #57606a; font-size: 13px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <h1>{e(a['experiment_name'])}</h1>
    <div class="meta">
      {('<strong>Hypothesis:</strong> ' + e(a['hypothesis']) + '<br>') if a['hypothesis'] else ''}
      Status: {e(a['status'])} · Started: {e(a['start_date'])} ·
      Runtime: {a['runtime_days']} day(s) ·
      Total visitors: {a['total_visitors']:,}
      {('<br>Page: ' + e(a['page'])) if a['page'] else ''}
      {(' · Channel: ' + e(a['channel'])) if a['channel'] else ''}
    </div>
  </div>
  <div class="card">
    <h2>Results</h2>
    <table>
      <tr><th>Variant</th><th>Visitors</th><th>Conv.</th><th>Rate</th>
          <th>Rel. lift</th><th>Adj. p</th><th>P(better)</th>
          <th>Revenue/visitor</th></tr>
      {''.join(rows)}
    </table>
    <p class="meta">SRM check: chi-square = {srm['chi_square']:.2f}
       (df {srm['df']}), p = {_p_value(srm['p_value'])} —
       {'<strong>mismatch, do not trust results</strong>' if srm['mismatch'] else 'split looks healthy'}.</p>
    {progress}
    {('<h2>Warnings</h2><ul>' + warnings + '</ul>') if warnings else ''}
  </div>
  <div class="card rec">
    <h2>Recommendation: {e(rec['headline'])}</h2>
    <ul>{reasons}</ul>
  </div>
  <p class="foot">Generated by A/B Test Experiment Manager. P-values are
     two-proportion z-tests with Bonferroni correction; P(better) is the
     Bayesian posterior probability with uniform priors.</p>
</div>
</body>
</html>
"""


RENDERERS = {"text": render_text, "markdown": render_markdown,
             "md": render_markdown, "json": render_json,
             "csv": render_csv, "html": render_html}
