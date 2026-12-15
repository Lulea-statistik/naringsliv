"""Protect the meaning of suppressed counts, sector sums and published medians."""

import copy
import importlib.util
import itertools
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("culture_builder", ROOT / "scripts" / "build_culture_data.py")
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


def fixture(order=None):
    """Synthetic cells, deliberately including zero, missing and a negative ratio."""
    categories = {
        "Region": ["2580", "1280"],
        "SNI2007": ["71.110", "90.010"],
        "ContentsCode": ["count", "margin"],
        "Tid": ["2023", "2024"],
    }
    ids = order or list(categories)
    dataset = {
        "version": "2.0", "class": "dataset", "id": ids,
        "size": [len(categories[key]) for key in ids],
        "dimension": {
            key: {"category": {"index": {code: index for index, code in enumerate(categories[key])}}}
            for key in ids
        },
        "value": [], "status": {},
    }
    for position, coordinates in enumerate(itertools.product(*(categories[key] for key in ids))):
        point = dict(zip(ids, coordinates))
        if point["SNI2007"] == "90.010" and point["Tid"] == "2023":
            value = None
            dataset["status"][str(position)] = ".."
        elif point["ContentsCode"] == "count":
            value = 0 if point["SNI2007"] == "71.110" else 8
        else:
            value = -4.7
        dataset["value"].append(value)
    return dataset


class InterpretationTests(unittest.TestCase):
    def test_dimension_order_does_not_change_results(self):
        standard = builder.JsonStat(fixture())
        reordered = builder.JsonStat(fixture(["Tid", "ContentsCode", "SNI2007", "Region"]))
        for region, code, measure, year in itertools.product(["2580", "1280"], ["71.110", "90.010"], ["count", "margin"], ["2023", "2024"]):
            point = {"Region": region, "SNI2007": code, "ContentsCode": measure, "Tid": year}
            self.assertEqual(standard.cell(point), reordered.cell(point))

    def test_dense_and_sparse_cells_have_identical_meaning(self):
        dense = fixture()
        sparse = copy.deepcopy(dense)
        sparse["value"] = {str(index): value for index, value in enumerate(dense["value"]) if value is not None}
        a, b = builder.JsonStat(dense), builder.JsonStat(sparse)
        for code, year in itertools.product(["71.110", "90.010"], ["2023", "2024"]):
            point = {"Region": "2580", "SNI2007": code, "ContentsCode": "count", "Tid": year}
            self.assertEqual(a.cell(point), b.cell(point))

    def test_zero_and_missing_are_distinct(self):
        self.assertEqual(builder.interpret(0, "", count=True), (0, "published"))
        self.assertEqual(builder.interpret(None, "..", count=True), (None, "suppressed_or_unavailable"))
        self.assertEqual(builder.interpret(None, "", count=True), (None, "suppressed_or_unavailable"))

    def test_invalid_counts_and_unknown_status_fail_closed(self):
        for value in [-1, 0.1, True, float("nan"), float("inf"), "7"]:
            with self.subTest(value=value), self.assertRaises(builder.DataError):
                builder.interpret(value, "", count=True)
        for value, status in [(7, ".."), (None, "c"), (5, "p")]:
            with self.subTest(value=value, status=status), self.assertRaises(builder.DataError):
                builder.interpret(value, status, count=True)

    def test_margin_is_not_restricted_to_zero_to_one_hundred(self):
        self.assertEqual(builder.interpret(-24.6, "", count=False), (-24.6, "published"))
        self.assertEqual(builder.interpret(110.2, "", count=False), (110.2, "published"))

    def test_malformed_dimensions_and_truncated_cells_are_rejected(self):
        duplicate = fixture()
        duplicate["dimension"]["Region"]["category"]["index"] = {"2580": 0, "1280": 0}
        truncated = fixture()
        truncated["value"].pop()
        bad_sparse = fixture()
        bad_sparse["value"] = {"999": 1}
        for dataset in [duplicate, truncated, bad_sparse]:
            with self.assertRaises(builder.DataError):
                builder.JsonStat(dataset)


class AggregationTests(unittest.TestCase):
    def test_incomplete_sum_is_null_with_visible_subtotal(self):
        rows = [{"companies": 6}, {"companies": None}, {"companies": 0}]
        self.assertEqual(builder.aggregate(rows, 2024), {
            "year": 2024, "companies": None, "knownCompanies": 6, "knownCodes": 2, "expectedCodes": 3,
        })

    def test_all_missing_is_not_zero_companies(self):
        result = builder.aggregate([{"companies": None}, {"companies": None}], 2024)
        self.assertIsNone(result["companies"])
        self.assertEqual(result["knownCompanies"], 0)
        self.assertEqual(result["knownCodes"], 0)

    def test_complete_zero_is_a_valid_observation(self):
        self.assertEqual(builder.aggregate([{"companies": 0}], 2024)["companies"], 0)

    def test_complete_sum_does_not_aggregate_medians(self):
        result = builder.aggregate([
            {"companies": 6, "operatingMarginMedian": 9.4},
            {"companies": 10, "operatingMarginMedian": 0.3},
        ], 2024)
        self.assertEqual(result["companies"], 16)
        self.assertNotIn("operatingMarginMedian", result)
        self.assertEqual(set(result), {"year", "companies", "knownCompanies", "knownCodes", "expectedCodes"})


class ClassificationTests(unittest.TestCase):
    def setUp(self):
        self.classification = json.loads(builder.DEFAULT_CLASSIFICATION.read_bytes())

    def test_actual_classification_has_unique_codes_and_no_malmo_only_addition(self):
        builder.validate_classification(self.classification)
        codes = [item["code"] for item in self.classification["codes"]]
        self.assertEqual(len(set(codes)), 93)
        self.assertNotIn("46650", codes)
        self.assertIn("23490", codes)  # Its absence in SCB must not silently shrink the scope.

    def test_duplicate_cross_sector_assignment_is_rejected(self):
        self.classification["sectors"][1]["codes"].append(self.classification["sectors"][0]["codes"][0])
        with self.assertRaises(builder.DataError):
            builder.validate_classification(self.classification)

    def test_including_malmo_only_wholesale_code_is_rejected(self):
        self.classification["codes"].append({"code": "46650", "sectorId": "design"})
        self.classification["sectors"][3]["codes"].append("46650")
        with self.assertRaises(builder.DataError):
            builder.validate_classification(self.classification)

    def test_a_different_sni_version_is_rejected(self):
        self.classification["codeSystem"] = "SNI2025"
        with self.assertRaises(builder.DataError):
            builder.validate_classification(self.classification)


class PublishedDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshots = builder.read_snapshots(builder.DEFAULT_INPUT)
        cls.data, cls.report = builder.build(builder.DEFAULT_CLASSIFICATION.read_bytes(), cls.snapshots)

    def test_every_saved_observation_replays_from_checked_source(self):
        self.assertEqual(builder.DEFAULT_OUTPUT.read_bytes(), builder.encode(self.data))
        report = json.loads((ROOT / "data" / "culture_validation.json").read_bytes())
        expected = {**self.report, "dataSha256": builder.sha256(builder.encode(self.data))}
        self.assertEqual(report, expected)
        self.assertEqual(self.report["sourceCells"], 18400)

    def test_lulea_reference_values_match_scb_cells(self):
        reference = {"71110": (6, 9.4), "74102": (10, 0.3), "90010": (13, 15.4), "90030": (12, 6.0)}
        for code, (companies, margin) in reference.items():
            row = self.data["codeSeries"]["2580"][code][-1]
            self.assertEqual(row["year"], 2024)
            self.assertEqual(row["companies"], companies)
            self.assertEqual(row["operatingMarginMedian"], margin)
        lulea = self.data["series"]["2580"]["total"][-1]
        self.assertIsNone(lulea["companies"])
        self.assertEqual((lulea["knownCompanies"], lulea["knownCodes"], lulea["expectedCodes"]), (169, 18, 93))

    def test_unavailable_code_is_preserved_in_all_regions_and_years(self):
        for code_series in self.data["codeSeries"].values():
            for row in code_series["23490"]:
                self.assertIsNone(row["companies"])
                self.assertEqual(row["status"], "not_in_table")
                self.assertIsNone(row["operatingMarginMedian"])
        for region in self.data["series"].values():
            self.assertTrue(all(row["companies"] is None for row in region["total"]))

    def test_partial_coverage_changes_do_not_create_a_growth_metric(self):
        start, end = self.data["series"]["2580"]["total"][0], self.data["series"]["2580"]["total"][-1]
        self.assertEqual((start["knownCodes"], end["knownCodes"]), (14, 18))
        for groups in self.data["series"].values():
            for rows in groups.values():
                for row in rows:
                    self.assertNotIn("growth", row)
                    self.assertNotIn("operatingMarginMedian", row)

    def test_source_unit_change_is_rejected(self):
        snapshots = copy.deepcopy(self.snapshots)
        dataset = json.loads(snapshots["BNT04"]["raw"])
        dataset["dimension"]["ContentsCode"]["category"]["unit"]["000004PV"]["base"] = "tusental"
        snapshots["BNT04"]["raw"] = builder.encode(dataset)
        with self.assertRaises(builder.DataError):
            builder.build(builder.DEFAULT_CLASSIFICATION.read_bytes(), snapshots)

    def test_wrong_region_label_is_rejected(self):
        snapshots = copy.deepcopy(self.snapshots)
        dataset = json.loads(snapshots["BNT04"]["raw"])
        dataset["dimension"]["Region"]["category"]["label"]["2580"] = "Annan kommun"
        snapshots["BNT04"]["raw"] = builder.encode(dataset)
        with self.assertRaises(builder.DataError):
            builder.build(builder.DEFAULT_CLASSIFICATION.read_bytes(), snapshots)


if __name__ == "__main__":
    unittest.main()
