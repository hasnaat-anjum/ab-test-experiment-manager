"""Tests for analysis/recommendations, report rendering and the CLI."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from pathlib import Path

from abtest.analysis import analyze
from abtest.cli import main
from abtest.demo import build_demo_experiment
from abtest.reports import (render_csv, render_html, render_json,
                            render_markdown, render_text)
from abtest.store import make_experiment, upsert_result


def build_exp(control_rate, variant_rate, days=14, daily=1000,
              planned_n=None, revenue=False, splits=(50, 50)):
    """Deterministic experiment: exact rates, no randomness."""
    planned = ({"baseline_rate": control_rate, "relative_mde": 0.10,
                "per_variant_n": planned_n} if planned_n else None)
    exp = make_experiment(name="Test Exp", start_date="2026-12-01",
                          variants=[("Control", splits[0]),
                                    ("Variant B", splits[1])],
                          planned=planned, status="running")
    start = date(2026, 12, 1)
    for i in range(days):
        day = (start + timedelta(days=i)).isoformat()
        for name, rate, split in (("Control", control_rate, splits[0]),
                                  ("Variant B", variant_rate, splits[1])):
            visitors = int(daily * split / 50)
            conversions = round(visitors * rate)
            upsert_result(exp, {
                "date": day, "variant": name, "visitors": visitors,
                "conversions": conversions,
                "revenue": conversions * 50.0 if revenue else None})
    return exp


class TestRecommendations(unittest.TestCase):
    def test_ship_clear_winner(self):
        a = analyze(build_exp(0.05, 0.065, revenue=True))
        self.assertEqual(a["recommendation"]["action"], "ship")
        self.assertEqual(a["recommendation"]["variant"], "Variant B")
        variant = a["variants"][1]
        self.assertTrue(variant["significant"])
        self.assertGreater(variant["prob_better_bayesian"], 0.99)
        self.assertGreater(variant["projected_monthly_impact"], 0)

    def test_stop_losing_variant(self):
        a = analyze(build_exp(0.06, 0.04))
        self.assertEqual(a["recommendation"]["action"], "stop_losing")

    def test_keep_running_when_early(self):
        a = analyze(build_exp(0.05, 0.055, days=3, daily=300,
                              planned_n=20000))
        self.assertEqual(a["recommendation"]["action"], "keep_running")
        joined = " ".join(a["warnings"])
        self.assertIn("weekly cycle", joined)
        self.assertIn("Peeking", joined)

    def test_inconclusive_after_full_sample_no_difference(self):
        # Planned n reached (14k/variant), identical rates.
        a = analyze(build_exp(0.05, 0.05, planned_n=14000))
        self.assertEqual(a["recommendation"]["action"], "inconclusive")

    def test_srm_blocks_shipping(self):
        # Variant gets double the traffic it should -> broken split.
        exp = build_exp(0.05, 0.09, splits=(50, 50))
        for row in exp["results"]:
            if row["variant"] == "Variant B":
                row["visitors"] *= 2
                row["conversions"] *= 2
        a = analyze(exp)
        self.assertTrue(a["srm"]["mismatch"])
        self.assertEqual(a["recommendation"]["action"], "inconclusive")
        self.assertIn("MISMATCH", " ".join(a["warnings"]))

    def test_no_data_is_inconclusive(self):
        exp = make_experiment(name="Empty",
                              variants=[("Control", 50), ("B", 50)])
        a = analyze(exp)
        self.assertEqual(a["recommendation"]["action"], "inconclusive")
        self.assertEqual(a["total_visitors"], 0)

    def test_bonferroni_makes_threshold_stricter(self):
        exp = build_demo_experiment()  # 3 variants -> 2 comparisons
        a = analyze(exp)
        self.assertAlmostEqual(a["alpha_bonferroni"], 0.025)
        for v in a["variants"][1:]:
            self.assertAlmostEqual(v["p_value_bonferroni"],
                                   min(1.0, v["p_value"] * 2))

    def test_demo_winner_and_numbers(self):
        a = analyze(build_demo_experiment())
        self.assertEqual(a["recommendation"]["action"], "ship")
        self.assertEqual(a["recommendation"]["variant"], "Benefit Headline")
        self.assertEqual(a["runtime_days"], 14)
        control, benefit, discount = a["variants"]
        self.assertGreater(benefit["conversion_rate"],
                           control["conversion_rate"])
        self.assertLess(discount["conversion_rate"],
                        control["conversion_rate"])
        self.assertFalse(a["srm"]["mismatch"])
        self.assertIsNotNone(benefit["projected_monthly_impact"])


class TestReports(unittest.TestCase):
    def setUp(self):
        self.analysis = analyze(build_demo_experiment())

    def test_text_report(self):
        text = render_text(self.analysis)
        self.assertIn("Benefit Headline", text)
        self.assertIn("RECOMMENDATION", text)
        self.assertIn("SRM check", text)

    def test_markdown_report(self):
        md = render_markdown(self.analysis)
        self.assertIn("# A/B Test Report", md)
        self.assertIn("| Benefit Headline |", md)
        self.assertIn("## Recommendation", md)

    def test_json_report_round_trips(self):
        data = json.loads(render_json(self.analysis))
        self.assertEqual(data["experiment_id"], "landing-page-headline-test")
        self.assertEqual(data["recommendation"]["action"], "ship")

    def test_csv_report(self):
        lines = render_csv(self.analysis).strip().splitlines()
        self.assertEqual(len(lines), 4)  # header + 3 variants
        self.assertTrue(lines[0].startswith("variant,is_control"))

    def test_html_report_is_self_contained(self):
        page = render_html(self.analysis)
        self.assertIn("<!DOCTYPE html>", page)
        self.assertIn("Benefit Headline", page)
        self.assertNotIn("<script", page)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)

    def test_html_escapes_experiment_name(self):
        exp = make_experiment(name="<b>X</b> & Y",
                              variants=[("Control", 50), ("B", 50)])
        page = render_html(analyze(exp))
        self.assertIn("&lt;b&gt;", page)
        self.assertNotIn("<b>X</b>", page)


class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = str(Path(self.tmp.name) / "data.json")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--data", self.data, *argv])
        return code, out.getvalue(), err.getvalue()

    def test_plan_command(self):
        code, out, _ = self.run_cli("plan", "--baseline", "0.10",
                                    "--mde", "0.20", "--daily-visitors",
                                    "2000")
        self.assertEqual(code, 0)
        self.assertIn("Visitors per variant", out)
        self.assertIn("Sensitivity", out)

    def test_full_workflow(self):
        code, out, _ = self.run_cli(
            "create", "--name", "Pricing CTA",
            "--variants", "Control:50,Green Button:50",
            "--baseline", "0.05", "--mde", "0.10", "--start", "2026-12-01")
        self.assertEqual(code, 0)
        self.assertIn("pricing-cta", out)

        csv_path = Path(self.tmp.name) / "results.csv"
        rows = ["date,variant,visitors,conversions,revenue"]
        for i in range(14):
            day = (date(2026, 12, 1) + timedelta(days=i)).isoformat()
            rows.append(f"{day},Control,1000,50,2450")
            rows.append(f"{day},Green Button,1000,65,3185")
        csv_path.write_text("\n".join(rows))

        code, out, _ = self.run_cli("import-csv", "pricing-cta", str(csv_path))
        self.assertEqual(code, 0)
        self.assertIn("Imported 28", out)

        code, out, _ = self.run_cli("analyze", "pricing-cta")
        self.assertEqual(code, 0)
        self.assertIn("Ship 'Green Button'", out)

        report_path = Path(self.tmp.name) / "report.html"
        code, _, _ = self.run_cli("report", "pricing-cta", "--format", "html",
                                  "--out", str(report_path))
        self.assertEqual(code, 0)
        self.assertIn("Green Button", report_path.read_text())

        code, out, _ = self.run_cli("decide", "pricing-cta", "--variant",
                                    "Green Button", "--note", "Clear winner")
        self.assertEqual(code, 0)
        code, out, _ = self.run_cli("show", "pricing-cta")
        self.assertIn("decided", out)
        self.assertIn("Clear winner", out)

        code, out, _ = self.run_cli("list")
        self.assertIn("pricing-cta", out)
        code, _, _ = self.run_cli("delete", "pricing-cta")
        self.assertEqual(code, 0)

    def test_add_result_and_error_handling(self):
        self.run_cli("create", "--name", "X Test")
        code, out, _ = self.run_cli(
            "add-result", "x-test", "--date", "2026-12-01",
            "--variant", "Control", "--visitors", "500",
            "--conversions", "25")
        self.assertEqual(code, 0)
        code, _, err = self.run_cli("analyze", "does-not-exist")
        self.assertEqual(code, 1)
        self.assertIn("error:", err)

    def test_demo_command(self):
        code, out, _ = self.run_cli("demo")
        self.assertEqual(code, 0)
        self.assertIn("Landing Page Headline Test", out)
        self.assertIn("Ship 'Benefit Headline'", out)


if __name__ == "__main__":
    unittest.main()
