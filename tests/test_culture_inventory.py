"""Statistical safeguards for the user-confirmed 2026 company snapshot."""

import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("inventory_builder", ROOT / "scripts" / "build_culture_inventory.py")
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


def synthetic_base():
    """Synthetic old codes demonstrate complete vs partial correspondence."""
    return {
        "11111": {"sectorId": "sector_a", "reviewNote": ""},
        "22222": {"sectorId": "sector_a", "reviewNote": "Manual company review remains necessary."},
        "33333": {"sectorId": "sector_b", "reviewNote": ""},
    }


class MappingSemanticsTests(unittest.TestCase):
    def test_multiple_old_codes_in_same_sector_count_companies_once(self):
        record = builder.classify_code({"code": "55555", "label": "Synthetic", "count": 12}, {"55555": {"11111", "22222"}}, synthetic_base())
        self.assertEqual(record["status"], "included")
        self.assertEqual(record["sectorId"], "sector_a")
        self.assertEqual(record["count"], 12)
        self.assertEqual(record["oldCodes"], ["11111", "22222"])
        self.assertEqual(len(record["companyReviewNotes"]), 1)

    def test_all_origins_inside_but_in_two_sectors_remain_unallocated(self):
        record = builder.classify_code({"code": "55555", "label": "Synthetic", "count": 13}, {"55555": {"11111", "33333"}}, synthetic_base())
        self.assertEqual(record["status"], "included_unallocated")
        self.assertIsNone(record["sectorId"])
        self.assertEqual(record["candidateSectorIds"], ["sector_a", "sector_b"])
        self.assertEqual(record["count"], 13)
        self.assertNotIn("weights", record)

    def test_one_outside_origin_prevents_automatic_inclusion(self):
        record = builder.classify_code({"code": "55555", "label": "Synthetic", "count": 9}, {"55555": {"11111", "99999"}}, synthetic_base())
        self.assertEqual(record["status"], "review")
        self.assertIsNone(record["sectorId"])
        self.assertEqual(record["oldCodes"], ["11111", "99999"])
        self.assertEqual(record["candidateSectorIds"], ["sector_a"])
        self.assertEqual(record["count"], 9)  # No half-company allocation from two old codes.

    def test_matching_code_number_does_not_override_changed_scope(self):
        record = builder.classify_code({"code": "11111", "label": "Changed scope", "count": 4}, {"11111": {"11111", "99999"}}, synthetic_base())
        self.assertEqual(record["status"], "review")

    def test_unknown_is_separate_from_outside_and_preserves_its_count(self):
        unknown = builder.classify_code({"code": "00000", "label": "Okänd", "count": 27}, {}, synthetic_base())
        outside = builder.classify_code({"code": "99999", "label": "Synthetic", "count": 27}, {"99999": {"99999"}}, synthetic_base())
        self.assertEqual(unknown["status"], "unclassified")
        self.assertEqual(outside["status"], "outside")
        self.assertEqual(unknown["oldCodes"], [])
        self.assertEqual(unknown["count"], 27)

    def test_absent_mapping_is_rejected_instead_of_treated_as_outside(self):
        with self.assertRaises(builder.DataError):
            builder.classify_code({"code": "55555", "label": "Synthetic", "count": 1}, {}, synthetic_base())


class VerifiedSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest, cls.raw_files, cls.classification_raw = builder.read_inputs()
        cls.pairs, cls.labels = builder.verify_crosswalk(cls.raw_files)
        cls.classification = json.loads(cls.classification_raw)
        cls.counts = json.loads(cls.raw_files[builder.COUNTS_FILE])
        cls.reasons = json.loads(cls.raw_files[builder.REASONS_FILE])
        cls.data, cls.report = builder.build(cls.counts, cls.pairs, cls.labels, cls.classification, cls.manifest, cls.reasons)
        cls.records = {row["code"]: row for row in cls.data["codes"]}

    def test_all_published_cells_replay_from_checksums_and_full_key(self):
        self.assertEqual(builder.OUTPUT_PATH.read_bytes(), builder.encode(self.data))
        expected = {**self.report, "dataSha256": builder.sha256(builder.encode(self.data))}
        self.assertEqual(json.loads(builder.REPORT_PATH.read_bytes()), expected)
        self.assertEqual(len(self.pairs), 1404)
        self.assertEqual(len(self.labels), 835)

    def test_every_company_is_in_one_disjoint_status(self):
        self.assertEqual(self.data["summary"], builder.EXPECTED_SUMMARY)
        self.assertEqual(len(self.records), 532)
        self.assertEqual(sum(row["count"] for row in self.records.values()), 10550)
        self.assertEqual(sum(self.data["summary"][key] for key in ["included", "review", "outside", "unclassified"]), 10550)
        self.assertEqual(self.records["00000"]["count"], 27)

    def test_sectors_exclude_unallocated_counts_and_all_review_candidates(self):
        codes_in_sectors = []
        for sector in self.data["sectors"]:
            assigned = [self.records[code] for code in sector["codes"]]
            self.assertTrue(all(row["status"] == "included" and row["sectorId"] == sector["id"] for row in assigned))
            self.assertEqual(sum(row["count"] for row in assigned), sector["confirmedCompanies"])
            codes_in_sectors.extend(sector["codes"])
        self.assertEqual(len(codes_in_sectors), len(set(codes_in_sectors)))
        self.assertEqual(len(self.data["sectors"]), 16)
        self.assertEqual(sum(row["confirmedCompanies"] for row in self.data["sectors"]), 790)
        self.assertEqual(self.records["13300"]["status"], "included_unallocated")
        self.assertEqual(self.records["18122"]["status"], "included_unallocated")
        self.assertEqual(self.records["13300"]["count"] + self.records["18122"]["count"], 13)

    def test_real_cases_preserve_reasons_and_company_review_cautions(self):
        self.assertEqual(self.records["90200"]["count"], 142)
        self.assertEqual(self.records["71110"]["count"], 20)
        self.assertEqual(self.records["74200"]["count"], 62)
        self.assertEqual(self.records["47611"]["status"], "review")
        self.assertIn("bokhandel", self.records["47611"]["reason"].lower())
        self.assertEqual(self.records["77220"]["status"], "review")
        self.assertEqual(self.records["77220"]["oldCodes"], ["77220", "77290"])
        self.assertTrue(self.records["58210"]["companyReviewNotes"])
        self.assertTrue(self.records["74300"]["companyReviewNotes"])

    def test_full_key_cannot_be_replaced_with_culture_only_links(self):
        altered = dict(self.raw_files)
        key = json.loads(altered[builder.PAIRS_FILE])
        key["pairs"] = [row for row in key["pairs"] if row["sni2007"] != "77290"]
        key["pairCount"] = len(key["pairs"])
        altered[builder.PAIRS_FILE] = builder.encode(key)
        with self.assertRaises(builder.DataError):
            builder.verify_crosswalk(altered)

    def test_duplicate_crosswalk_pair_or_missing_reverse_row_is_rejected(self):
        for field in ["pair", "reverse"]:
            altered = dict(self.raw_files)
            key = json.loads(altered[builder.PAIRS_FILE])
            if field == "pair":
                key["pairs"][1] = copy.deepcopy(key["pairs"][0])
            else:
                key["pairs"][1]["reverseSourceRow"] = key["pairs"][0]["reverseSourceRow"]
            altered[builder.PAIRS_FILE] = builder.encode(key)
            with self.assertRaises(builder.DataError):
                builder.verify_crosswalk(altered)

    def test_aggregate_duplicates_unknown_codes_or_bad_counts_are_rejected(self):
        duplicate = copy.deepcopy(self.counts)
        duplicate["counts"].append(copy.deepcopy(duplicate["counts"][0]))
        unknown = copy.deepcopy(self.counts)
        unknown["counts"][-1]["code"] = "99999"
        fractional = copy.deepcopy(self.counts)
        fractional["counts"][0]["count"] = 26.5
        for counts in [duplicate, unknown, fractional]:
            with self.assertRaises(builder.DataError):
                builder.validate_counts(counts, self.labels)

    def test_source_hash_corruption_is_detected_before_rebuild(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            for name in ["manifest.json", *self.manifest["files"]]:
                (directory / name).write_bytes((builder.INPUT_DIR / name).read_bytes())
            path = directory / builder.COUNTS_FILE
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaises(builder.DataError):
                builder.read_inputs(directory)

    def test_user_source_is_counted_by_rows_without_deduplicating_identical_branches(self):
        # A synthetic file is used only to test row semantics, not to change real data.
        raw = ("\t".join(builder.FIELDS) + "\n" + "90200\t90.200\tScenkonst\n" * 3).encode()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.tsv"
            path.write_bytes(raw)
            with patch.object(builder, "ORIGINAL_SHA256", builder.sha256(raw)), patch.object(builder, "validate_counts"):
                result = builder.import_original(path, self.labels)
            self.assertEqual(result["populationCount"], 3)
            self.assertEqual(result["counts"], [{"code": "90200", "label": "Scenkonst", "count": 3}])

    def test_another_original_file_is_not_accepted_under_this_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "different.tsv"
            path.write_text("different file", encoding="utf-8")
            with self.assertRaises(builder.DataError):
                builder.import_original(path, self.labels)


if __name__ == "__main__":
    unittest.main()
