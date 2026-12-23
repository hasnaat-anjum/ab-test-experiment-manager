"""Turn an experiment + its daily results into a full analysis.

The output is a plain dict so every report format (terminal, Markdown,
JSON, CSV, HTML) renders exactly the same numbers.
"""

from __future__ import annotations

import math
from datetime import date

from . import stats

MIN_VISITORS_PER_VARIANT = 100   # below this, rates are too noisy to judge
MIN_RUNTIME_DAYS = 7             # always cover a full weekly cycle


def aggregate(exp: dict) -> dict[str, dict]:
    """Total visitors / conversions / revenue per variant."""
    totals = {v["name"]: {"visitors": 0, "conversions": 0,
                          "revenue": 0.0, "has_revenue": False, "days": set()}
              for v in exp["variants"]}
    for row in exp["results"]:
        t = totals.get(row["variant"])
        if t is None:
            continue
        t["visitors"] += row["visitors"]
        t["conversions"] += row["conversions"]
        t["days"].add(row["date"])
        if row.get("revenue") is not None:
            t["revenue"] += row["revenue"]
            t["has_revenue"] = True
    for t in totals.values():
        t["days"] = len(t["days"])
    return totals


def _runtime_days(exp: dict) -> int:
    """Calendar days covered by the data (first to last result, inclusive)."""
    dates = sorted({r["date"] for r in exp["results"]})
    if not dates:
        return 0
    first, last = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
    return (last - first).days + 1


def analyze(exp: dict, confidence: float = 0.95) -> dict:
    """Full statistical analysis of one experiment."""
    if not 0.5 < confidence < 1.0:
        raise ValueError("confidence must be between 0.5 and 1, e.g. 0.95")
    alpha = 1.0 - confidence
    totals = aggregate(exp)
    control = next(v for v in exp["variants"] if v["is_control"])
    c = totals[control["name"]]
    comparisons = [v for v in exp["variants"] if not v["is_control"]]
    n_comparisons = max(1, len(comparisons))
    # Bonferroni: testing k variants against control inflates false
    # positives, so each test must clear alpha/k.
    alpha_bonferroni = alpha / n_comparisons

    runtime = _runtime_days(exp)
    total_visitors = sum(t["visitors"] for t in totals.values())
    daily_visitors = total_visitors / runtime if runtime else 0.0

    variant_rows = []
    for v in exp["variants"]:
        t = totals[v["name"]]
        rate = t["conversions"] / t["visitors"] if t["visitors"] else 0.0
        row = {
            "name": v["name"], "is_control": v["is_control"],
            "split": v["split"], "visitors": t["visitors"],
            "conversions": t["conversions"], "conversion_rate": rate,
            "revenue": t["revenue"] if t["has_revenue"] else None,
            "revenue_per_visitor": (t["revenue"] / t["visitors"]
                                    if t["has_revenue"] and t["visitors"] else None),
        }
        if not v["is_control"]:
            zt = stats.two_proportion_ztest(c["conversions"], c["visitors"],
                                            t["conversions"], t["visitors"])
            ci_low, ci_high = stats.difference_ci(
                c["conversions"], c["visitors"],
                t["conversions"], t["visitors"], confidence)
            control_rate = c["conversions"] / c["visitors"] if c["visitors"] else 0.0
            row.update({
                "absolute_lift": zt.absolute_lift,
                "relative_lift": zt.relative_lift,
                "z": zt.z, "p_value": zt.p_value,
                "p_value_bonferroni": min(1.0, zt.p_value * n_comparisons),
                "significant": zt.p_value < alpha_bonferroni,
                "ci_low": ci_low, "ci_high": ci_high,
                # Relative-lift CI: absolute CI scaled by the control rate.
                "relative_ci_low": ci_low / control_rate if control_rate else None,
                "relative_ci_high": ci_high / control_rate if control_rate else None,
                "prob_better_bayesian": stats.bayesian_probability_better(
                    c["conversions"], c["visitors"],
                    t["conversions"], t["visitors"]),
            })
            # Revenue impact: what shipping this variant would mean monthly,
            # assuming today's traffic volume continues.
            if row["revenue_per_visitor"] is not None and c["has_revenue"] and c["visitors"]:
                control_rpv = c["revenue"] / c["visitors"]
                row["rpv_lift"] = row["revenue_per_visitor"] - control_rpv
                row["projected_monthly_impact"] = (
                    row["rpv_lift"] * daily_visitors * 30)
            else:
                row["rpv_lift"] = None
                row["projected_monthly_impact"] = None
        variant_rows.append(row)

    srm = stats.srm_chi_square(
        [totals[v["name"]]["visitors"] for v in exp["variants"]],
        [v["split"] for v in exp["variants"]])

    # Planning vs reality: how much sample is left, and at what power?
    planned = exp.get("planned") or {}
    planned_n = planned.get("per_variant_n")
    min_variant_n = min((totals[v["name"]]["visitors"] for v in exp["variants"]),
                        default=0)
    progress = {}
    if planned_n:
        remaining_per_variant = max(0, planned_n - min_variant_n)
        # Days left assumes traffic keeps arriving at the observed rate
        # and the smallest variant keeps its share of it.
        smallest_share = min(v["split"] for v in exp["variants"]) / 100.0
        daily_smallest = daily_visitors * smallest_share
        progress = {
            "planned_per_variant_n": planned_n,
            "smallest_variant_visitors": min_variant_n,
            "remaining_per_variant": remaining_per_variant,
            "percent_complete": min(100.0, 100.0 * min_variant_n / planned_n),
            "estimated_days_remaining": (
                math.ceil(remaining_per_variant / daily_smallest)
                if remaining_per_variant and daily_smallest > 0 else 0),
        }
        if planned.get("baseline_rate") and planned.get("relative_mde"):
            progress["achieved_power_for_planned_mde"] = stats.achieved_power(
                planned["baseline_rate"], planned["relative_mde"],
                min_variant_n, alpha)

    warnings = _warnings(exp, variant_rows, runtime, srm, progress)
    recommendation = _recommend(exp, variant_rows, runtime, srm, progress,
                                alpha_bonferroni)

    return {
        "experiment_id": exp["id"], "experiment_name": exp["name"],
        "hypothesis": exp["hypothesis"], "page": exp["page"],
        "channel": exp["channel"], "start_date": exp["start_date"],
        "status": exp["status"], "decision": exp.get("decision"),
        "confidence": confidence, "alpha": alpha,
        "alpha_bonferroni": alpha_bonferroni,
        "runtime_days": runtime, "total_visitors": total_visitors,
        "daily_visitors": daily_visitors,
        "variants": variant_rows,
        "srm": {"chi_square": srm.chi_square, "df": srm.df,
                "p_value": srm.p_value, "mismatch": srm.mismatch,
                "expected": srm.expected, "observed": srm.observed},
        "progress": progress,
        "warnings": warnings,
        "recommendation": recommendation,
    }


def _warnings(exp, variant_rows, runtime, srm, progress) -> list[str]:
    warnings = []
    if srm.mismatch:
        warnings.append(
            f"SAMPLE RATIO MISMATCH: visitor counts do not match the intended "
            f"traffic split (chi-square p = {srm.p_value:.4g} < 0.01). "
            "Randomization is probably broken — do not trust these results "
            "until the split is fixed.")
    if 0 < runtime < MIN_RUNTIME_DAYS:
        warnings.append(
            f"Only {runtime} day(s) of data. Run at least {MIN_RUNTIME_DAYS} "
            "days (one full weekly cycle) so weekday/weekend behaviour is "
            "covered before deciding.")
    if progress and progress.get("percent_complete", 100) < 100:
        warnings.append(
            f"Peeking warning: only {progress['percent_complete']:.0f}% of the "
            "planned sample has been collected. Checking results early and "
            "stopping when they 'look significant' inflates false positives — "
            "wait for the planned sample size.")
    for row in variant_rows:
        if 0 < row["visitors"] < MIN_VISITORS_PER_VARIANT:
            warnings.append(
                f"'{row['name']}' has only {row['visitors']} visitors — far too "
                "few for a stable conversion rate.")
    if exp["status"] == "decided" and exp.get("decision"):
        warnings.append(
            f"This experiment is already decided: shipped "
            f"'{exp['decision']['variant']}' on {exp['decision']['date']}.")
    return warnings


def _recommend(exp, variant_rows, runtime, srm, progress,
               alpha_bonferroni) -> dict:
    """Plain-English ship / keep-running / stop call, with reasons."""
    challengers = [r for r in variant_rows if not r["is_control"]]
    reasons: list[str] = []

    if not challengers or all(r["visitors"] == 0 for r in variant_rows):
        return {"action": "inconclusive", "variant": None,
                "headline": "No data yet — add results before deciding.",
                "reasons": ["No visitors recorded for any variant."]}

    if srm.mismatch:
        return {"action": "inconclusive", "variant": None,
                "headline": "Do not ship — sample ratio mismatch detected.",
                "reasons": ["The traffic split is broken (SRM p < 0.01), so "
                            "any winner would be an artefact of bad "
                            "randomization. Fix the split and restart."]}

    enough_data = all(r["visitors"] >= MIN_VISITORS_PER_VARIANT
                      for r in variant_rows)
    planned_done = (not progress) or progress.get("percent_complete", 0) >= 100
    full_week = runtime >= MIN_RUNTIME_DAYS

    winners = [r for r in challengers
               if r["significant"] and r["absolute_lift"] > 0
               and r["prob_better_bayesian"] >= 0.95]
    losers = [r for r in challengers
              if r["significant"] and r["absolute_lift"] < 0]

    if winners and enough_data:
        best = max(winners, key=lambda r: r["conversion_rate"])
        reasons.append(
            f"'{best['name']}' converts at {best['conversion_rate']:.2%} vs "
            f"control, a {best['relative_lift']:+.1%} relative lift.")
        reasons.append(
            f"Statistically significant after Bonferroni correction "
            f"(adjusted p = {best['p_value_bonferroni']:.4g}) and Bayesian "
            f"probability of beating control is "
            f"{best['prob_better_bayesian']:.1%}.")
        if not full_week:
            reasons.append(
                f"Caution: only {runtime} day(s) of data — ideally confirm "
                f"over a full {MIN_RUNTIME_DAYS}-day weekly cycle first.")
        if not planned_done:
            reasons.append(
                "Caution: planned sample size not reached yet; early "
                "stopping can overstate the lift.")
        return {"action": "ship", "variant": best["name"],
                "headline": f"Ship '{best['name']}' — it beats the control.",
                "reasons": reasons}

    if losers and len(losers) == len(challengers) and enough_data:
        worst = min(losers, key=lambda r: r["conversion_rate"])
        reasons.append(
            f"Every challenger is significantly worse than control "
            f"(worst: '{worst['name']}' at {worst['relative_lift']:+.1%} "
            "relative lift). Keeping them live only loses conversions.")
        return {"action": "stop_losing", "variant": None,
                "headline": "Stop the test — variant(s) are losing to control.",
                "reasons": reasons}

    if planned_done and full_week and enough_data:
        best = max(challengers, key=lambda r: r["conversion_rate"])
        reasons.append(
            "Planned sample size reached and a full weekly cycle covered, "
            "but no variant is significantly better than control "
            f"(best: '{best['name']}', adjusted p = "
            f"{best['p_value_bonferroni']:.3g}, Bayesian probability "
            f"{best['prob_better_bayesian']:.1%}).")
        reasons.append(
            "Treat as no detectable difference: keep the control, or "
            "re-test with a bolder change / larger sample.")
        return {"action": "inconclusive", "variant": None,
                "headline": "Inconclusive — no significant winner.",
                "reasons": reasons}

    # Default: keep running, and say exactly what is still missing.
    if not enough_data:
        reasons.append("Too few visitors per variant for a stable read "
                       f"(minimum {MIN_VISITORS_PER_VARIANT} each).")
    if not full_week:
        reasons.append(f"Only {runtime} of {MIN_RUNTIME_DAYS} minimum days "
                       "(full weekly cycle) collected.")
    if progress and not planned_done:
        reasons.append(
            f"{progress['percent_complete']:.0f}% of planned sample "
            f"collected; about {progress['estimated_days_remaining']} "
            "more day(s) at the current traffic rate.")
    best = max(challengers, key=lambda r: r["conversion_rate"])
    reasons.append(
        f"Current leader '{best['name']}' is at {best['relative_lift']:+.1%} "
        f"relative lift but is not significant yet "
        f"(adjusted p = {best['p_value_bonferroni']:.3g}).")
    return {"action": "keep_running", "variant": None,
            "headline": "Keep running — not enough evidence to decide yet.",
            "reasons": reasons}
