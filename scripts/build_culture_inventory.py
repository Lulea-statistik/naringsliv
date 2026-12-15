#!/usr/bin/env python3
"""Build the 2026 Luleå culture inventory from aggregated SCB company counts.

The checked-in local input contains 532 industry totals, never the user's
10,550 company rows. The complete official SCB correspondence is checked in
both directions before interpreting any code. No allocation weights are
invented. Inclusion means membership of the historical 93-code frame; it
does not assert that individual companies underwent Malmö's manual review.

Default: rebuild offline. --validate-only: verify all sources and outputs.
--source PATH: also verify/import the original user file, without saving it.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INPUT_DIR = ROOT / "data" / "culture_inventory"
CLASSIFICATION_PATH = ROOT / "data" / "culture_classification.json"
OUTPUT_PATH = ROOT / "data" / "culture_inventory_2026.json"
REPORT_PATH = ROOT / "data" / "culture_inventory_validation.json"
COUNTS_FILE = "counts_sni2025_2026-10-30.json"
PAIRS_FILE = "scb_sni2007_sni2025_pairs.json"
CATALOG_FILE = "scb_sni2025_codes.json"
REASONS_FILE = "review_reasons.json"
ORIGINAL_SHA256 = "7ffeb93d8e492251405c26642bb2a96ba2c70cf95504cbcd52c2d77d85b97b98"
SNAPSHOT_DATE = "2026-10-30"
POPULATION_COUNT = 10550
CODE_COUNT = 532
FIELDS = ["Bransch 1, kod", "Bransch 1, kod med punkt", "Bransch 1"]
SOURCE_FILES = {PAIRS_FILE, CATALOG_FILE, REASONS_FILE}
EXPECTED_SUMMARY = {
    "included": 803, "includedAllocated": 790, "includedUnallocated": 13,
    "review": 128, "outside": 9592, "unclassified": 27,
}
STATUS_LABELS = {
    "included": "Inom kodramen, fördelat till delbransch",
    "included_unallocated": "Inom kodramen, utan fördelning mellan delbranscher",
    "review": "Kräver avgränsningsbeslut",
    "outside": "Utanför den valda kodramen",
    "unclassified": "Okänd bransch",
}
REASONS = {
    "included": "Alla inkommande SNI 2007-koder ingår i samma delbransch i de 93 baskoderna. Kodramen är verifierad; företagen har inte granskats enligt Malmös manuella metod.",
    "included_unallocated": "Alla inkommande SNI 2007-koder ingår i de 93 baskoderna, men i flera delbranscher. Företagen räknas en gång i totalen och fördelas inte mellan delbranscher.",
    "review": "SNI 2025-koden har även ursprung utanför de 93 baskoderna. Kodnyckeln saknar fördelningsandelar. Ett avgränsningsbeslut eller företagsgranskning krävs; detta betyder inte att verksamheten saknar kulturanknytning.",
    "outside": "Ingen inkommande SNI 2007-kod ingår i de 93 baskoderna. Det säger inte att all verksamhet utanför kodramen saknar kulturanknytning.",
    "unclassified": "00000 är utdragets markering för okänd bransch. Företagen behålls i populationen och förs inte till någon kulturbransch.",
}
# SCB's live SNI search uses the user-file wording; its Excel file has a hyphen.
LABEL_VARIANTS = {
    "47642": {"Detaljhandel via internet eller postorder med spel och leksaker", "Detaljhandel via internet eller postorder med spel- och leksaker"},
}


class DataError(ValueError):
    """The sources cannot be combined while preserving their documented meaning."""


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def encode(value: dict, *, pretty: bool = False) -> bytes:
    options = {"indent": 2} if pretty else {"separators": (",", ":")}
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, **options) + "\n").encode("utf-8")


def verify_crosswalk(raw_files: dict[str, bytes]) -> tuple[list[dict], dict[str, str]]:
    # Both original XLSX files were independently compared before archiving
    # these transparent pairs. CI replays their checksummed JSON without an
    # Excel dependency, download or access to the user's individual rows.
    stored = json.loads(raw_files[PAIRS_FILE])
    pairs = stored.get("pairs", [])
    pair_set = {(row["sni2007"], row["sni2025"]) for row in pairs}
    if len(pairs) != 1404 or len(pair_set) != 1404 or stored.get("pairCount") != 1404:
        raise DataError("SCB:s fullständiga nyckel måste innehålla 1 404 unika par.")
    if any({row[field] for row in pairs} != set(range(2, 1406)) for field in ["forwardSourceRow", "reverseSourceRow"]):
        raise DataError("Källraderna i fram- eller baknyckeln är ofullständiga eller dubblerade.")
    if any(not re.fullmatch(r"\d{5}", code) for pair in pair_set for code in pair):
        raise DataError("Kodnyckeln innehåller ogiltiga kodformat.")
    old_codes, new_codes = {old for old, _ in pair_set}, {new for _, new in pair_set}
    if len(old_codes) != 821 or len(new_codes) != 835:
        raise DataError("Kodnyckeln saknar delar av hela kodsystemet.")
    codebook = json.loads(raw_files[CATALOG_FILE])
    labels = {row["code"]: row["label"] for row in codebook["codes"]}
    if len(codebook["codes"]) != 835 or set(labels) != new_codes:
        raise DataError("SNI 2025-katalogens 835 koder matchar inte kodnyckeln.")
    if stored.get("containsPartialFlags") is not False or stored.get("containsAllocationWeights") is not False:
        raise DataError("Kodnyckelns vikt-/delkodsegenskaper måste granskas.")
    return pairs, labels


def validate_classification(classification: dict, old_universe: set[str]) -> dict[str, dict]:
    if classification.get("codeSystem") != "SNI2007":
        raise DataError("Den historiska ramen måste använda SNI 2007.")
    records = classification.get("codes", [])
    base = {record["code"]: record for record in records}
    sectors = classification.get("sectors", [])
    sector_ids = [sector["id"] for sector in sectors]
    if len(base) != 93 or len(records) != 93 or len(sector_ids) != 16 or len(set(sector_ids)) != 16:
        raise DataError("Kulturklassifikationen ska innehålla 93 unika baskoder och 16 delbranscher.")
    if "46650" in base or not set(base).issubset(old_universe):
        raise DataError("Malmös manuella tillägg eller koder utanför SCB-nyckeln finns i basramen.")
    all_codes = []
    for sector in sectors:
        expected = sorted(code for code, record in base.items() if record["sectorId"] == sector["id"])
        if not expected or sorted(sector["codes"]) != expected:
            raise DataError("Koderna kan inte entydigt hänföras till de 16 ursprungliga delbranscherna.")
        all_codes.extend(sector["codes"])
    if sorted(all_codes) != sorted(base):
        raise DataError("En baskod saknas eller dubbelräknas mellan delbranscher.")
    return base


def validate_counts(counts: dict, labels: dict[str, str], *, production: bool = True) -> None:
    if counts.get("snapshotDate") != SNAPSHOT_DATE or counts.get("codeSystem") != "SNI2025" or counts.get("region") != {"id": "2580", "name": "Luleå"}:
        raise DataError("Kodunderlaget har fel datum, geografi eller SNI-version.")
    if counts.get("originalSha256") != ORIGINAL_SHA256 or counts.get("unitConfirmedByUser") is not True:
        raise DataError("Originalets kontrollsumma eller användarens bekräftelse av enheten saknas.")
    records = counts.get("counts", [])
    codes = [record["code"] for record in records]
    if not codes or len(codes) != len(set(codes)) or codes != sorted(codes):
        raise DataError("Aggregerade kodposter ska vara unika och sorterade.")
    for record in records:
        code, label, count = record["code"], record["label"], record["count"]
        if not re.fullmatch(r"\d{5}", code) or type(count) is not int or count < 1:
            raise DataError("Företagsantal måste vara positiva heltal per femsiffrig kod.")
        expected_label = "Okänd" if code == "00000" else labels.get(code)
        if expected_label is None:
            raise DataError(f"Kod {code} saknas i den fullständiga SNI 2025-katalogen.")
        if label != expected_label and not {label, expected_label}.issubset(LABEL_VARIANTS.get(code, set())):
            raise DataError(f"Kodtexten för {code} behöver granskas mot SCB:s katalog.")
    total = sum(row["count"] for row in records)
    if counts.get("populationCount") != total:
        raise DataError("Kodunderlagets populationstal matchar inte summan av kodantalen.")
    if production and (len(records) != CODE_COUNT or sum(row["count"] for row in records) != POPULATION_COUNT):
        raise DataError("Utdraget ska innehålla 532 kodgrupper och 10 550 företag.")
    if production and next((row["count"] for row in records if row["code"] == "00000"), None) != 27:
        raise DataError("De 27 företagen med okänd bransch ska finnas kvar i underlaget.")


def import_original(path: Path, labels: dict[str, str]) -> dict:
    raw = path.read_bytes()
    if sha256(raw) != ORIGINAL_SHA256:
        raise DataError("Filen är inte det verifierade SCB-utdraget från användaren. Ändra inte original eller referensdatum automatiskt.")
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), delimiter="\t")
    if next(reader, None) != FIELDS:
        raise DataError("Användarfilens tre kolumner matchar inte det granskade utdraget.")
    frequencies, code_labels = Counter(), {}
    whitespace_rows, row_count = 0, 0
    for row in reader:
        if len(row) != 3 or not re.fullmatch(r"\d{5}", row[0]) or row[1] != row[0][:2] + "." + row[0][2:]:
            raise DataError("Originalet innehåller en ofullständig eller felkodad rad.")
        code, _, raw_label = row
        label = raw_label.strip()
        if code in code_labels and code_labels[code] != label:
            raise DataError(f"Flera kodtexter har hittats för {code}.")
        code_labels[code] = label
        frequencies[code] += 1  # Each user-confirmed company row is counted; no row deduplication.
        row_count += 1
        whitespace_rows += raw_label != label
    result = {
        "schemaVersion": 1, "snapshotDate": SNAPSHOT_DATE,
        "region": {"id": "2580", "name": "Luleå"}, "codeSystem": "SNI2025",
        "originalSha256": ORIGINAL_SHA256, "originalBytes": len(raw),
        "unitConfirmedByUser": True, "branchField": "första redovisade bransch (Bransch 1)",
        "sourceColumns": FIELDS, "populationCount": row_count,
        "audit": {"distinctCodeGroups": len(frequencies), "trimmedLabelRows": whitespace_rows, "unknownCompanies": frequencies["00000"]},
        "counts": [{"code": code, "label": code_labels[code], "count": count} for code, count in sorted(frequencies.items())],
    }
    validate_counts(result, labels)
    return result


def classify_code(record: dict, incoming: dict[str, set[str]], base: dict[str, dict], review_reasons: dict | None = None) -> dict:
    code = record["code"]
    if code == "00000":
        old_codes, candidates, status = [], [], "unclassified"
    else:
        if code not in incoming or not incoming[code]:
            raise DataError(f"Hela kodnyckeln saknar inkommande länkar till {code}; koden kan inte automatiskt läggas utanför kultur.")
        old_codes = sorted(incoming[code])
        inside = [old for old in old_codes if old in base]
        candidates = sorted({base[old]["sectorId"] for old in inside})
        if not inside:
            status = "outside"
        elif len(inside) != len(old_codes):
            status = "review"
        else:
            status = "included" if len(candidates) == 1 else "included_unallocated"
    return {
        **record, "status": status,
        "sectorId": candidates[0] if status == "included" else None,
        "candidateSectorIds": candidates, "reason": (review_reasons or {}).get(code, REASONS[status]) if status == "review" else REASONS[status], "oldCodes": old_codes,
        "companyReviewNotes": [{"sni2007": old, "note": base[old]["reviewNote"]} for old in old_codes if old in base and base[old].get("reviewNote")],
    }


def build(counts: dict, pairs: list[dict], labels: dict[str, str], classification: dict, manifest: dict, review_reasons: dict) -> tuple[dict, dict]:
    validate_counts(counts, labels)
    base = validate_classification(classification, {row["sni2007"] for row in pairs})
    incoming = defaultdict(set)
    for pair in pairs:
        incoming[pair["sni2025"]].add(pair["sni2007"])
    expected_review = {new for new, old in incoming.items() if old & set(base) and not old.issubset(base)}
    if set(review_reasons) != expected_review or len(expected_review) != 30 or any(not isinstance(reason, str) or not reason.strip() for reason in review_reasons.values()):
        raise DataError("Alla 30 blandade kodövergångar behöver dokumenterade avgränsningsskäl.")
    codes = [classify_code(record, incoming, base, review_reasons) for record in counts["counts"]]
    by_status = Counter()
    for record in codes:
        by_status[record["status"]] += record["count"]
    summary = {
        "included": by_status["included"] + by_status["included_unallocated"],
        "includedAllocated": by_status["included"], "includedUnallocated": by_status["included_unallocated"],
        "review": by_status["review"], "outside": by_status["outside"], "unclassified": by_status["unclassified"],
    }
    if summary != EXPECTED_SUMMARY or sum(summary[key] for key in ["included", "review", "outside", "unclassified"]) != POPULATION_COUNT:
        raise DataError("Klassningen avviker från den oberoende granskningen eller dubbelräknar/tappar företag.")
    sectors = []
    for sector in classification["sectors"]:
        assigned = [record for record in codes if record["sectorId"] == sector["id"]]
        sectors.append({
            "id": sector["id"], "label": sector["label"], "description": sector.get("description", ""),
            "confirmedCompanies": sum(record["count"] for record in assigned),
            "codes": [record["code"] for record in assigned],
        })
    if sum(sector["confirmedCompanies"] for sector in sectors) != summary["includedAllocated"]:
        raise DataError("Delbranscherna ska summera till de 790 entydigt fördelade företagen.")
    source = {
        "name": "SCB", "description": "Användartillhandahållet SCB-utdrag över verksamma företag i Luleå den 30 oktober 2026. Användaren har bekräftat att varje datarad är ett unikt företag.",
        "userProvided": True, "originalSha256": ORIGINAL_SHA256, "unitConfirmedByUser": True,
        "branchField": "första redovisade bransch (Bransch 1)",
        "geographyNote": "Luleå enligt användarens urval. Filen saknar adress-/kommunfält och dokumenterar inte den registermässiga geografiprincipen.",
        "populationNote": "Definitionen av verksam och vilka företagsformer som ingår framgår inte av filen. Antalen avser det lämnade utdraget.",
        "identityNote": "Unikhet är bekräftad av användaren; företags-ID saknas i filen och kan inte kontrolleras maskinellt.",
        "publishedInput": "532 aggregerade kodposter. Originalets 10 550 företagsrader publiceras inte.",
    }
    inventory = {
        "schemaVersion": 1, "snapshotDate": SNAPSHOT_DATE,
        "region": {"id": "2580", "name": "Luleå"}, "codeSystem": "SNI2025", "populationCount": POPULATION_COUNT,
        "source": source, "summary": summary, "sectors": sectors, "codes": codes, "statusLabels": STATUS_LABELS,
        "classification": {
            "url": manifest["officialSources"]["forward"]["url"],
            "method": "De 93 hela SNI 2007-baskoderna i Malmöbilagan översätts med SCB:s fullständiga kodnyckel. Alla inkommande ursprung prövas för varje SNI 2025-kod. En kod förs in endast om alla ursprung ingår i baskoderna. Om ursprungen finns i flera delbranscher räknas företagen en gång i unionen utan fördelning. Blandat ursprung inom och utanför baskoderna kräver avgränsningsbeslut. Inga vikter eller företagsandelar antas.",
            "baseCodeSystem": "SNI2007", "baseCodeCount": 93, "baseSectorCount": 16,
            "baseSourceUrl": classification["source"]["workbookUrl"],
            "baseClassificationSha256": manifest["classificationSha256"],
            "crosswalkPairs": len(pairs), "excludedManualAddition": "46650",
            "reviewMeaning": "Granskningsfallen har blandat ursprung i förhållande till den historiska kodramen. De är inte automatiskt icke-kulturella verksamheter; exempelvis bokhandel kan kräva ett uttryckligt nytt avgränsningsbeslut.",
            "companyReview": "Inom kodramen betyder inte att varje företag har granskats enligt Malmörapportens metod. Bilagans befintliga granskningsnoter följer med per kod, bland annat för översättning, musik/filmhandel och dataspel.",
            "timeComparison": "Detta är ett tvärsnitt den 30 oktober 2026. Det ska inte användas som tillväxt jämfört med SCB:s mer begränsade BNT-underlag 2015–2024.",
        },
    }
    report = {
        "schemaVersion": 1, "snapshotDate": SNAPSHOT_DATE, "originalSha256": ORIGINAL_SHA256,
        "classificationSha256": manifest["classificationSha256"],
        "sourceFiles": {name: info["sha256"] for name, info in sorted(manifest["files"].items())},
        "crosswalk": {"pairs": len(pairs), "codes2007": len({row["sni2007"] for row in pairs}), "codes2025": len(incoming), "forwardAndReverseIdentical": True, "reachableFromBaseCodes": sum(bool(set(base) & old) for old in incoming.values())},
        "populationCount": POPULATION_COUNT, "codeGroups": len(codes), "knownCodeGroups": len(codes) - 1,
        "summary": summary, "codeGroupsByStatus": dict(sorted(Counter(record["status"] for record in codes).items())),
        "sectorTotals": {sector["id"]: sector["confirmedCompanies"] for sector in sectors},
        "controls": {code: next(record for record in codes if record["code"] == code) for code in ["00000", "13300", "18122", "47611", "58210", "71110", "74200", "77220", "90200"]},
        "checks": {"aggregateInputOnly": True, "allInputCodesChecked": True, "allInputCountsConserved": True, "allIncomingOldCodesUsed": True, "noAllocationWeights": True, "noDoubleCountingAcrossSectors": True, "unknownIndustryRetained": True},
        "originalVerification": "Originalets SHA256 sparas som proveniens. --source jämför originalfilens hash och samtliga aggregerade antal; offlinevalideringen verifierar sparade aggregat och officiella kodnycklar.",
    }
    return inventory, report


def read_inputs(directory: Path = INPUT_DIR, *, include_counts: bool = True) -> tuple[dict, dict, bytes]:
    manifest = json.loads((directory / "manifest.json").read_bytes())
    expected_files = SOURCE_FILES | {COUNTS_FILE}
    if set(manifest.get("files", {})) != expected_files or manifest.get("originalSha256") != ORIGINAL_SHA256:
        raise DataError("Indatamanifestet är ofullständigt eller avser ett annat original.")
    raw_files = {}
    for name in sorted(expected_files):
        if name == COUNTS_FILE and not include_counts:
            continue
        raw = (directory / name).read_bytes()
        if sha256(raw) != manifest["files"][name]["sha256"]:
            raise DataError(f"Kontrollsumman för {name} avviker från manifestet.")
        raw_files[name] = raw
    stored_pairs = json.loads(raw_files[PAIRS_FILE])
    stored_catalog = json.loads(raw_files[CATALOG_FILE])
    if stored_pairs.get("source") != manifest["officialSources"]["forward"] or stored_pairs.get("reverseVerificationSource") != manifest["officialSources"]["reverse"] or stored_catalog.get("source") != manifest["officialSources"]["catalog"]:
        raise DataError("Den officiella kodnyckelns proveniens skiljer sig mellan underlagsfilerna.")
    classification_raw = CLASSIFICATION_PATH.read_bytes()
    if sha256(classification_raw) != manifest.get("classificationSha256"):
        raise DataError("Den historiska klassifikationen har ändrats och behöver granskas innan ombearbetning.")
    return manifest, raw_files, classification_raw


def atomic_write(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def run(args: argparse.Namespace) -> None:
    manifest, raw_files, classification_raw = read_inputs(include_counts=not bool(args.source) or args.validate_only)
    pairs, labels = verify_crosswalk(raw_files)
    counts = import_original(args.source, labels) if args.source else json.loads(raw_files[COUNTS_FILE])
    counts_raw = encode(counts, pretty=True) if args.source else raw_files[COUNTS_FILE]
    if args.source:
        manifest["files"][COUNTS_FILE]["sha256"] = sha256(counts_raw)
        manifest["files"][COUNTS_FILE]["bytes"] = len(counts_raw)
    inventory, report = build(counts, pairs, labels, json.loads(classification_raw), manifest, json.loads(raw_files[REASONS_FILE]))
    inventory_raw = encode(inventory)
    report["dataSha256"] = sha256(inventory_raw)
    report_raw = encode(report, pretty=True)
    if args.validate_only:
        if OUTPUT_PATH.read_bytes() != inventory_raw or REPORT_PATH.read_bytes() != report_raw or (INPUT_DIR / COUNTS_FILE).read_bytes() != counts_raw:
            raise DataError("Publicerade filer eller aggregerade antal skiljer sig från den kontrollerade ombearbetningen.")
        print("Validering godkänd: 10 550 företag, 532 kodgrupper, 1 404 SCB-par och bevarade granskningsfall; ingen dubbelräkning.")
        return
    # All source, mapping and conservation checks finish before any file changes.
    if args.source:
        atomic_write(INPUT_DIR / COUNTS_FILE, counts_raw)
        atomic_write(INPUT_DIR / "manifest.json", encode(manifest, pretty=True))
    atomic_write(OUTPUT_PATH, inventory_raw)
    atomic_write(REPORT_PATH, report_raw)
    print("Kulturinventering byggd: 803 inom kodramen (790 fördelade + 13 ofördelade), 128 granskningsfall, 9 592 utanför och 27 okända.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Verifiera/importera originalfilen. Endast aggregerade kodantal sparas.")
    parser.add_argument("--validate-only", action="store_true", help="Verifiera källor, klassning och publicerade filer utan skrivning eller nätverk.")
    args = parser.parse_args(argv)
    try:
        run(args)
    except (DataError, OSError, json.JSONDecodeError, KeyError) as error:
        print(f"Fel: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
