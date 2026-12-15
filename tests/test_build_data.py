"""Synthetic cases for the statistical and update failure modes.

These are deliberately small examples, not observations from Bolagsverket.
"""

import copy
import csv
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_data.py"
SPEC = importlib.util.spec_from_file_location("build_data", SCRIPT)
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)


def example_row(**changes):
    row = {key: "0" for key in build.HEADERS}
    row.update({
        "Ar": "2026", "Foretagsform": "AB", "Lan": "Norrbottens län",
        "Kommun": "Luleå kommun", "PrivatPublikt": "PRIV",
        "Arbetstagarrepresentant": "", "Utlandsbosatt": "", "Bosatt_EES": "",
        "Kon": "Kvinna", "Alder_intervall": "Yngre än 50 år", "JurFys": "F",
        "Samordningsnr": "N",
    })
    row.update({key: str(value) for key, value in changes.items()})
    return row


def example_csv(*rows):
    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, fieldnames=build.HEADERS, delimiter=";")
    writer.writeheader()
    writer.writerows(rows)
    return text.getvalue().encode("cp1252")


def parse(*rows):
    return build.aggregate(
        example_csv(*rows), last_modified="Tue, 01 Dec 2026 11:16:01 GMT",
        fetched_at="2026-12-15T08:00:00Z",
    )


class StatisticalTests(unittest.TestCase):
    def test_external_ceo_is_included_and_roles_are_kept_separate(self):
        payload, report = parse(
            example_row(Antal_VD=2, Antal_EVD=3, Antal_OF=7, Antal_LE=11),
            example_row(Kon="Man", Antal_VD=5, Antal_EVD=13, Antal_OF=17),
            example_row(Kon="Okänt", JurFys="O", Antal_VD=1, Antal_EVD=2),
        )
        local = payload["series"]["municipality:Luleå kommun"]
        self.assertEqual(local["ab_vd"], [[2026, 5, 18, 3]])
        self.assertEqual(local["ab_ordforande"], [[2026, 7, 17, 0]])
        self.assertEqual(local["ab_ledamot"], [[2026, 11, 0, 0]])
        self.assertNotIn("ab_vd_eller_ordforande", local)
        self.assertEqual(payload["source"]["lastModified"], "2026-12-01T11:16:01Z")

    def test_unknown_and_organisations_are_retained_without_gender_inference(self):
        payload, report = parse(
            example_row(Foretagsform="E", Antal_IN=4),
            example_row(Foretagsform="E", Kon="Okänt", JurFys="O", Antal_IN=2),
            example_row(Foretagsform="E", Kon="Org", JurFys="J", Antal_IN=3),
        )
        self.assertEqual(payload["series"]["SE"]["enskild_innehavare"], [[2026, 4, 0, 5]])
        self.assertEqual(report["legalEntitiesInUnknown"]["enskild_innehavare"], [[2026, 3]])
        with self.assertRaisesRegex(build.DataError, "könskod"):
            parse(example_row(Kon="Ny okänd kod", Antal_VD=10))

    def test_missing_municipality_is_included_in_county_and_country(self):
        payload, report = parse(
            example_row(Foretagsform="E", Antal_IN=4),
            example_row(Foretagsform="E", Kommun="Saknas", Antal_IN=9),
        )
        self.assertEqual(payload["series"]["SE"]["enskild_innehavare"], [[2026, 13, 0, 0]])
        self.assertEqual(payload["series"]["county:Norrbottens län"]["enskild_innehavare"], [[2026, 13, 0, 0]])
        self.assertEqual(payload["series"]["municipality:Luleå kommun"]["enskild_innehavare"], [[2026, 4, 0, 0]])
        self.assertNotIn("municipality:Saknas", payload["series"])
        residual = report["geographyResiduals"]["missingMunicipalityByCounty"]["county:Norrbottens län"]
        self.assertEqual(residual["enskild_innehavare"], [[2026, 9, 0, 0]])

    def test_missing_year_or_form_is_not_fabricated_as_zero(self):
        payload, report = parse(
            example_row(Ar=2025, Antal_VD=0),
            example_row(Ar=2026, Antal_VD=1),
            example_row(Ar=2026, Foretagsform="E", Antal_IN=0),
            example_row(Ar=2026, Kommun="Boden kommun", Antal_VD=2),
        )
        local = payload["series"]["municipality:Luleå kommun"]
        self.assertEqual(local["ab_vd"][0], [2025, 0, 0, 0])
        self.assertEqual(local["enskild_innehavare"], [[2026, 0, 0, 0]])
        self.assertNotIn("enskild_innehavare", payload["series"]["municipality:Boden kommun"])

    def test_county_change_preserves_one_municipal_time_series(self):
        payload, report = parse(
            example_row(Ar=2006, Kommun="Heby kommun", Lan="Västmanlands län", Antal_VD=3),
            example_row(Ar=2007, Kommun="Heby kommun", Lan="Uppsala län", Antal_VD=5),
        )
        region = next(region for region in payload["regions"] if region["id"] == "municipality:Heby kommun")
        self.assertEqual(region["countyId"], "county:Uppsala län")
        self.assertEqual(region["countyByYear"], {"2006": "county:Västmanlands län", "2007": "county:Uppsala län"})
        self.assertEqual(payload["series"][region["id"]]["ab_vd"], [[2006, 3, 0, 0], [2007, 5, 0, 0]])
        build.verify_geography(payload, report)

    def test_duplicate_partition_and_total_rows_are_rejected(self):
        row = example_row(Antal_VD=7)
        with self.assertRaisesRegex(build.DataError, "dubblerad"):
            parse(row, row)
        with self.assertRaisesRegex(build.DataError, "kommunnamn"):
            parse(example_row(Kommun="Totalt", Antal_VD=9))

    def test_negative_missing_and_non_numeric_counts_fail_closed(self):
        for value in ["-1", "", "..", "1.5", "1 000"]:
            with self.subTest(value=value), self.assertRaisesRegex(build.DataError, "icke-negativt heltal"):
                parse(example_row(Antal_VD=value))

    def test_source_reference_audit_detects_changed_values(self):
        raw = example_csv(example_row(Antal_VD=2, Antal_EVD=3, Antal_OF=4))
        payload, report = build.aggregate(raw)
        audit = build.independent_reference_check(raw, payload)
        self.assertTrue(audit["allCountySeriesChecked"])
        damaged = copy.deepcopy(payload)
        damaged["series"]["municipality:Luleå kommun"]["ab_vd"][0][1] += 1
        with self.assertRaisesRegex(build.DataError, "Oberoende kontroll"):
            build.independent_reference_check(raw, damaged)
        with self.assertRaisesRegex(build.DataError, "Kommunsumman"):
            build.verify_geography(damaged, report)


class FailureTests(unittest.TestCase):
    def test_html_or_changed_schema_cannot_replace_published_files(self):
        for raw in [
            b"<!doctype html><html>Please enable JavaScript. Captcha.</html>",
            b"Ar;Kon;personnummer\n2026;Kvinna;not-a-real-identifier\n",
        ]:
            with self.subTest(raw=raw), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                source, output, report = root / "source.csv", root / "data.json", root / "validation.json"
                source.write_bytes(raw)
                output.write_text('{"previous":true}', encoding="utf-8")
                report.write_text('{"previous":true}', encoding="utf-8")
                result = build.main(["--input", str(source), "--output", str(output), "--report", str(report)])
                self.assertEqual(result, 1)
                self.assertEqual(output.read_text(), '{"previous":true}')
                self.assertEqual(report.read_text(), '{"previous":true}')

    def test_download_errors_preserve_existing_data(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "data.json"
            output.write_text('{"previous":true}', encoding="utf-8")
            with mock.patch.object(build, "download_source", side_effect=build.DataError("Källan är otillgänglig")):
                self.assertEqual(build.main(["--output", str(output)]), 1)
            self.assertEqual(output.read_text(), '{"previous":true}')

    def test_non_integer_counts_in_saved_json_are_rejected(self):
        payload, report = parse(example_row(Antal_VD=3))
        for bad_value in [True, -3, 1.5, None]:
            with self.subTest(value=bad_value):
                changed = copy.deepcopy(payload)
                changed["series"]["SE"]["ab_vd"][0][1] = bad_value
                with self.assertRaises(build.DataError):
                    build.verify_structure(changed)


if __name__ == "__main__":
    unittest.main()
