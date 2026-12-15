"""Synthetic JSON-stat examples exercise interpretation, not live API availability."""

import copy
import importlib.util
import itertools
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_survival_data.py"
SPEC = importlib.util.spec_from_file_location("survival_builder", SCRIPT)
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


def fixture(order=None):
    """Two synthetic areas and all documented industries, with a sparse rate series."""
    categories = {
        "freq": {"A": "Annual"},
        "indic_sbs": {
            builder.COUNT_INDICATOR: "Enterprise survivals (3-calendar year survival only) - number",
            builder.RATE_INDICATOR: "Survival rate - 3 years old enterprise survivals divided by enterprise births three years ago - percentage",
        },
        "nace_r2": {code: labels[0] for code, labels in builder.INDUSTRY_COPY.items()},
        "geo": {"SE": "Sweden", "SE332": "Norrbottens län"},
        "time": {"2022": "2022", "2023": "2023", "2024": "2024"},
    }
    ids = order or ["freq", "indic_sbs", "nace_r2", "geo", "time"]
    dataset = {
        "version": "2.0", "class": "dataset", "label": "Synthetic test data",
        "updated": "2026-11-09T23:00:00+0100", "id": ids,
        "size": [len(categories[dimension]) for dimension in ids],
        "dimension": {
            dimension: {"category": {
                "index": {code: position for position, code in enumerate(labels)},
                "label": labels,
            }}
            for dimension, labels in categories.items()
        },
        "value": {},
    }
    for position, combination in enumerate(itertools.product(*(categories[key] for key in ids))):
        point = dict(zip(ids, combination))
        industry = list(builder.INDUSTRY_COPY).index(point["nace_r2"])
        if point["indic_sbs"] == builder.COUNT_INDICATOR:
            dataset["value"][str(position)] = 55 if industry == 0 else industry
        elif point["time"] == "2024":
            dataset["value"][str(position)] = 66.5 if industry == 0 else 41.25 + industry
    return dataset


def position(dataset, **point):
    result = 0
    for dimension, size in zip(dataset["id"], dataset["size"]):
        result = result * size + dataset["dimension"][dimension]["category"]["index"][point[dimension]]
    return str(result)


def coordinates(indicator=builder.RATE_INDICATOR, year="2024", region="SE332", industry="F"):
    return {"freq": "A", "indic_sbs": indicator, "nace_r2": industry, "geo": region, "time": year}


def build(dataset):
    return builder.build(json.dumps(dataset).encode(), fetched_at="2026-12-15T00:00:00Z", production=False)


class SourceInterpretationTests(unittest.TestCase):
    def test_dimension_order_does_not_change_interpreted_observations(self):
        standard = fixture()
        reordered = fixture(["geo", "time", "nace_r2", "indic_sbs", "freq"])
        a, _ = build(standard)
        b, _ = build(reordered)
        self.assertEqual(a["series"], b["series"])
        self.assertEqual(a["series"]["SE332"][builder.TOTAL_INDUSTRY][-1]["rate"], 66.5)
        self.assertEqual(a["series"]["SE332"][builder.TOTAL_INDUSTRY][-1]["cohortYear"], 2021)

    def test_zero_missing_and_status_are_distinct(self):
        dataset = fixture()
        zero_position = position(dataset, **coordinates())
        missing_position = position(dataset, **coordinates(year="2023"))
        dataset["value"][zero_position] = 0
        dataset["value"].pop(missing_position, None)
        dataset["status"] = {zero_position: "p", missing_position: "c"}
        dataset["extension"] = {"status": {"label": {"p": "Provisional", "c": "Confidential"}}}
        data, report = build(dataset)
        rows = data["series"]["SE332"]["F"]
        self.assertIsNone(rows[1]["rate"])
        self.assertEqual(rows[1]["rateStatus"], "c")
        self.assertEqual(rows[2]["rate"], 0)
        self.assertEqual(rows[2]["rateStatus"], "p")
        self.assertEqual(data["statusLabels"], {"p": "Provisional", "c": "Confidential"})
        self.assertEqual(report["sourceStatusLabels"], data["statusLabels"])

    def test_dense_values_and_global_status_have_the_same_meaning(self):
        sparse = fixture()
        dense = copy.deepcopy(sparse)
        cells = 1
        for size in dense["size"]:
            cells *= size
        dense["value"] = [sparse["value"].get(str(index)) for index in range(cells)]
        dense["status"] = "p"
        payload, _ = build(dense)
        self.assertEqual(payload["series"]["SE332"]["F"][-1]["survivors"], 2)
        self.assertEqual(payload["series"]["SE332"]["F"][0]["rateStatus"], "p")
        self.assertIsNone(payload["series"]["SE332"]["F"][0]["rate"])

    def test_direct_rate_is_not_replaced_by_stock_share_or_count_calculation(self):
        dataset = fixture()
        key = position(dataset, **coordinates())
        dataset["value"][key] = 83.125
        data, _ = build(dataset)
        observation = data["series"]["SE332"]["F"][-1]
        self.assertEqual(observation["rate"], 83.125)
        self.assertNotIn("births", observation)
        self.assertFalse(data["method"]["denominatorReconstructed"])
        indicator = dataset["dimension"]["indic_sbs"]["category"]
        indicator["index"]["ENT_SRVLR_Y3_PC"] = indicator["index"].pop(builder.RATE_INDICATOR)
        indicator["label"]["ENT_SRVLR_Y3_PC"] = indicator["label"].pop(builder.RATE_INDICATOR)
        with self.assertRaisesRegex(builder.DataError, "Fel indikator"):
            build(dataset)

    def test_available_rate_years_do_not_invent_rates_for_count_only_years(self):
        data, report = build(fixture())
        self.assertEqual(data["years"], [2022, 2023, 2024])
        self.assertEqual(data["rateYears"], [2024])
        self.assertEqual(data["coverage"]["byYear"]["2022"], {"rate": 0, "survivors": 22, "expected": 22})
        self.assertEqual(report["coverage"]["missingRate"], 44)

    def test_new_national_rate_without_county_rate_does_not_replace_county_year(self):
        dataset = fixture()
        dataset["value"][position(dataset, **coordinates(year="2023"))] = 51.25
        for industry in builder.INDUSTRY_COPY:
            dataset["value"].pop(position(dataset, **coordinates(industry=industry)), None)
        data, _ = build(dataset)
        self.assertEqual(data["rateYears"], [2023])
        self.assertEqual(data["coverage"]["byYear"]["2024"]["rate"], 11)
        self.assertIsNotNone(data["series"]["SE"][builder.TOTAL_INDUSTRY][-1]["rate"])

    def test_geography_uses_metadata_labels_and_excludes_other_levels(self):
        source = builder.JsonStat(fixture())
        regions = builder.swedish_regions(source, production=False)
        self.assertEqual(regions[1], {"id": "SE332", "name": "Norrbottens län", "type": "county", "sourceLabel": "Norrbottens län"})
        with self.assertRaisesRegex(builder.DataError, "21 svenska län"):
            builder.swedish_regions(source)


class RejectionTests(unittest.TestCase):
    def test_duplicate_or_out_of_range_category_indices_fail(self):
        dataset = fixture()
        dataset["dimension"]["geo"]["category"]["index"]["SE332"] = 0
        with self.assertRaises(builder.DataError):
            build(dataset)
        dataset = fixture()
        dataset["value"]["999999"] = 10
        with self.assertRaises(builder.DataError):
            build(dataset)

    def test_invalid_rate_and_non_integer_count_fail(self):
        for value in (101, -1, True, "66.5", float("inf")):
            with self.subTest(value=value):
                dataset = fixture()
                dataset["value"][position(dataset, **coordinates())] = value
                with self.assertRaises(builder.DataError):
                    build(dataset)
        dataset = fixture()
        dataset["value"][position(dataset, **coordinates(indicator=builder.COUNT_INDICATOR))] = 1.5
        with self.assertRaisesRegex(builder.DataError, "heltal"):
            build(dataset)

    def test_html_or_download_failure_cannot_overwrite_existing_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "survival.json"
            report = Path(temporary) / "survival_validation.json"
            output.write_text('{"preserve":true}')
            report.write_text('{"preserve":true}')
            source = Path(temporary) / "bad.json"
            source.write_text('<html>Unavailable</html>')
            result = builder.main(["--input", str(source), "--output", str(output)])
            self.assertEqual(result, 1)
            self.assertEqual(output.read_text(), '{"preserve":true}')
            self.assertEqual(report.read_text(), '{"preserve":true}')
            with patch.object(builder, "download", side_effect=builder.DataError("Källan är otillgänglig")):
                self.assertEqual(builder.main(["--output", str(output)]), 1)
            self.assertEqual(output.read_text(), '{"preserve":true}')

    def test_entirely_empty_production_response_cannot_replace_data(self):
        dataset = fixture()
        dataset["value"] = {}
        # Isolate the empty-data guard from the separately tested 21-county gate.
        original_regions = builder.swedish_regions
        with patch.object(builder, "swedish_regions", side_effect=lambda source, production=True: original_regions(source, production=False)):
            with self.assertRaisesRegex(builder.DataError, "saknar publicerade"):
                builder.build(json.dumps(dataset).encode())

    def test_wrong_cohort_year_and_claimed_rate_coverage_fail_validation(self):
        data, _ = build(fixture())
        data["series"]["SE332"]["F"][-1]["cohortYear"] = 2022
        with self.assertRaisesRegex(builder.DataError, "Kohortåret"):
            builder.validate_payload(data, production=False)
        data, _ = build(fixture())
        data["rateYears"] = [2022, 2023, 2024]
        with self.assertRaisesRegex(builder.DataError, "årstäckningen"):
            builder.validate_payload(data, production=False)


if __name__ == "__main__":
    unittest.main()
