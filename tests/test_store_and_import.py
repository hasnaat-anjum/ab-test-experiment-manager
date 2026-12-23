"""Tests for experiment validation, JSON persistence and CSV import."""

import json
import tempfile
import unittest
from pathlib import Path

from abtest.csv_import import import_csv_text
from abtest.store import Store, make_experiment, slugify, upsert_result


def make_exp(**kwargs):
    defaults = dict(name="Pricing CTA Test",
                    variants=[("Control", 50), ("Green Button", 50)])
    defaults.update(kwargs)
    return make_experiment(**defaults)


class TestMakeExperiment(unittest.TestCase):
    def test_slug_and_control_flag(self):
        exp = make_exp()
        self.assertEqual(exp["id"], "pricing-cta-test")
        self.assertTrue(exp["variants"][0]["is_control"])
        self.assertFalse(exp["variants"][1]["is_control"])
        self.assertEqual(slugify("  Hello, World! "), "hello-world")

    def test_split_must_total_100(self):
        with self.assertRaises(ValueError):
            make_exp(variants=[("Control", 50), ("B", 40)])

    def test_needs_two_variants(self):
        with self.assertRaises(ValueError):
            make_exp(variants=[("Control", 100)])

    def test_duplicate_variant_names_rejected(self):
        with self.assertRaises(ValueError):
            make_exp(variants=[("Control", 50), ("control", 50)])

    def test_bad_start_date_rejected(self):
        with self.assertRaises(ValueError):
            make_exp(start_date="01/12/2026")


class TestResults(unittest.TestCase):
    def test_upsert_and_dedup_replace(self):
        exp = make_exp()
        row = {"date": "2026-12-01", "variant": "Control",
               "visitors": 1000, "conversions": 50, "revenue": None}
        self.assertFalse(upsert_result(exp, row))
        row2 = dict(row, visitors=1100, conversions=55)
        self.assertTrue(upsert_result(exp, row2))  # replaced, not duplicated
        self.assertEqual(len(exp["results"]), 1)
        self.assertEqual(exp["results"][0]["visitors"], 1100)

    def test_variant_name_case_insensitive(self):
        exp = make_exp()
        upsert_result(exp, {"date": "2026-12-01", "variant": "green button",
                            "visitors": 100, "conversions": 5, "revenue": None})
        self.assertEqual(exp["results"][0]["variant"], "Green Button")

    def test_conversions_cannot_exceed_visitors(self):
        exp = make_exp()
        with self.assertRaises(ValueError):
            upsert_result(exp, {"date": "2026-12-01", "variant": "Control",
                                "visitors": 10, "conversions": 11,
                                "revenue": None})

    def test_unknown_variant_rejected(self):
        exp = make_exp()
        with self.assertRaises(ValueError):
            upsert_result(exp, {"date": "2026-12-01", "variant": "Nope",
                                "visitors": 10, "conversions": 1,
                                "revenue": None})


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "data.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_load_round_trip_and_backup(self):
        store = Store(self.path)
        store.add(make_exp())
        store.save()
        store.save()  # second save creates the .bak of the first
        self.assertTrue(Path(str(self.path) + ".bak").exists())
        reloaded = Store(self.path)
        self.assertEqual(len(reloaded.experiments), 1)
        self.assertEqual(reloaded.require("pricing-cta-test")["name"],
                         "Pricing CTA Test")
        # File on disk is valid, human-readable JSON.
        json.loads(self.path.read_text())

    def test_duplicate_id_rejected(self):
        store = Store(self.path)
        store.add(make_exp())
        with self.assertRaises(ValueError):
            store.add(make_exp())

    def test_delete_and_missing_lookup(self):
        store = Store(self.path)
        store.add(make_exp())
        store.delete("pricing-cta-test")
        self.assertEqual(store.experiments, [])
        with self.assertRaises(KeyError):
            store.require("pricing-cta-test")

    def test_missing_file_starts_empty(self):
        self.assertEqual(Store(self.path).experiments, [])


class TestCsvImport(unittest.TestCase):
    def test_basic_import_with_revenue(self):
        exp = make_exp()
        summary = import_csv_text(exp, (
            "date,variant,visitors,conversions,revenue\n"
            "2026-12-01,Control,1000,50,2450.00\n"
            "2026-12-01,Green Button,990,61,2989.50\n"))
        self.assertEqual(summary["imported"], 2)
        self.assertEqual(summary["errors"], [])
        self.assertEqual(exp["results"][0]["revenue"], 2450.00)

    def test_header_aliases_and_thousands_separators(self):
        exp = make_exp()
        summary = import_csv_text(exp, (
            "Day,Variation,Sessions,Orders,Sales\n"
            "2026-12-01,Control,\"1,000\",50,\"$2,450\"\n"))
        self.assertEqual(summary["imported"], 1)
        self.assertEqual(exp["results"][0]["visitors"], 1000)
        self.assertEqual(exp["results"][0]["revenue"], 2450.0)

    def test_bad_rows_reported_good_rows_kept(self):
        exp = make_exp()
        summary = import_csv_text(exp, (
            "date,variant,visitors,conversions\n"
            "2026-12-01,Control,1000,50\n"
            "2026-12-01,Ghost Variant,1000,50\n"
            "not-a-date,Control,1000,50\n"
            "2026-12-02,Control,10,99\n"
            "2026-12-02,Green Button,1000,60\n"))
        self.assertEqual(summary["imported"], 2)
        self.assertEqual(len(summary["errors"]), 3)
        self.assertEqual([e["line"] for e in summary["errors"]], [3, 4, 5])

    def test_reimport_replaces_instead_of_duplicating(self):
        exp = make_exp()
        csv_text = ("date,variant,visitors,conversions\n"
                    "2026-12-01,Control,1000,50\n")
        import_csv_text(exp, csv_text)
        summary = import_csv_text(exp, csv_text.replace("1000", "1200"))
        self.assertEqual(summary["replaced"], 1)
        self.assertEqual(len(exp["results"]), 1)
        self.assertEqual(exp["results"][0]["visitors"], 1200)

    def test_missing_required_column(self):
        exp = make_exp()
        with self.assertRaises(ValueError):
            import_csv_text(exp, "date,variant,visitors\n2026-12-01,Control,5\n")


if __name__ == "__main__":
    unittest.main()
