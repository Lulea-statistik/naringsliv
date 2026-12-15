#!/usr/bin/env python3
"""Build aggregate gender statistics from Bolagsverket's representative register.

Only aggregate rows are accepted. Counts describe registered assignments in a
particular role, not distinct people, distinct companies, ownership or activity.
The raw source is never written to the repository by this script.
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
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

SOURCE_URL = "https://www.bolagsverket.se/statistik/foretradare_historik.csv"
DOCUMENTATION_URL = (
    "https://bolagsverket.se/download/18.46f4138717c599ee403aac07/"
    "1638951733337/beskrivning-av-foretradare-csv-fil.xlsx"
)
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data" / "foretradare.json"
MAX_DOWNLOAD_BYTES = 150_000_000
DIMENSIONS = (
    "Ar", "Foretagsform", "Lan", "Kommun", "PrivatPublikt",
    "Arbetstagarrepresentant", "Utlandsbosatt", "Bosatt_EES", "Kon",
    "Alder_intervall", "JurFys", "Samordningsnr",
)
ROLE_CODES = (
    "AK", "BO", "DELG", "EFT", "EVD", "EVVD", "FO", "IN", "KD", "KP",
    "LE", "LI", "LS", "OF", "PO", "REP", "REV", "REVH", "REVL", "REVS",
    "REVSL", "REVST", "REVT", "SU", "SVD", "VD", "VLE", "VOF", "VVD",
)
HEADERS = list(DIMENSIONS) + ["Antal_" + code for code in ROLE_CODES]
SEX_INDEX = {"Kvinna": 0, "Man": 1, "Okänt": 2, "Org": 2}
ALLOWED_FLAGS = {
    "PrivatPublikt": {"", "PRIV", "PUBL"},
    "Arbetstagarrepresentant": {"", "A"},
    "Utlandsbosatt": {"", "U"},
    "Bosatt_EES": {"", "E"},
    "Alder_intervall": {"Yngre än 50 år", "50 år och äldre", "Okänd"},
    "JurFys": {"F", "J", "O"},
    "Samordningsnr": {"J", "N"},
}
METRICS = [
    {
        "id": "ab_vd", "label": "Vd-uppdrag i aktiebolag", "shortLabel": "Vd",
        "form": "AB", "columns": ["Antal_VD", "Antal_EVD"],
        "unit": "registrerade uppdrag",
        "description": "Vd (VD) och extern vd (EVD) i aktiebolag. Vice vd ingår inte.",
    },
    {
        "id": "ab_ordforande", "label": "Ordförandeuppdrag i aktiebolag",
        "shortLabel": "Ordförande", "form": "AB", "columns": ["Antal_OF"],
        "unit": "registrerade uppdrag",
        "description": "Registrerade ordförandeuppdrag (OF) i aktiebolag.",
    },
    {
        "id": "enskild_innehavare", "label": "Innehavare av enskild näringsverksamhet",
        "shortLabel": "Innehavare", "form": "E", "columns": ["Antal_IN"],
        "unit": "registrerade innehavare",
        "description": (
            "Innehavare (IN) av enskild näringsverksamhet som är registrerad hos "
            "Bolagsverket. Täcker inte samtliga enskilda näringsidkare i Sverige."
        ),
    },
    {
        "id": "ab_ledamot", "label": "Ledamotsuppdrag i aktiebolag",
        "shortLabel": "Ledamot", "form": "AB", "columns": ["Antal_LE"],
        "unit": "registrerade uppdrag",
        "description": "Registrerade ledamotsuppdrag (LE) i aktiebolag; suppleanter ingår inte.",
    },
]
METRICS_BY_FORM = {
    form: [metric for metric in METRICS if metric["form"] == form]
    for form in {metric["form"] for metric in METRICS}
}


class DataError(ValueError):
    """The input cannot be safely interpreted or the published package is invalid."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError) as error:
            raise DataError("Ogiltigt Last-Modified-datum.") from error
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def source_reader(raw: bytes) -> csv.DictReader:
    if not raw or len(raw) > MAX_DOWNLOAD_BYTES:
        raise DataError("Källfilen är tom eller överskrider tillåten storlek.")
    prefix = raw[:4096].lower()
    if b"<html" in prefix or b"<!doctype" in prefix or b"captcha" in prefix:
        raise DataError("Källan returnerade HTML/robotskydd i stället för CSV. Befintliga data behålls.")
    try:
        text = raw.decode("cp1252", errors="strict")
    except UnicodeDecodeError as error:
        raise DataError("Källfilen kan inte avkodas som Windows-1252.") from error
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=";")
    if reader.fieldnames != HEADERS:
        raise DataError("CSV-rubrikerna har ändrats eller filen har fel avgränsare. Manuell kontroll krävs.")
    return reader


def download_source() -> tuple[bytes, str | None]:
    request = urllib.request.Request(
        SOURCE_URL,
        headers={
            "User-Agent": "Lulea-statistik/naringsliv (+https://github.com/Lulea-statistik/naringsliv)",
            "Accept": "text/csv,text/plain,application/octet-stream;q=0.9,*/*;q=0.1",
        },
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                mime = response.headers.get("Content-Type", "").lower()
                if "html" in mime:
                    raise DataError("Källan returnerade en HTML-sida. Befintliga data behålls.")
                length = response.headers.get("Content-Length")
                if length and int(length) > MAX_DOWNLOAD_BYTES:
                    raise DataError("Den annonserade källfilen är för stor.")
                raw = response.read(MAX_DOWNLOAD_BYTES + 1)
                if len(raw) > MAX_DOWNLOAD_BYTES:
                    raise DataError("Källfilen överskrider tillåten storlek.")
                if length and len(raw) != int(length):
                    raise DataError("Källfilen är ofullständig jämfört med HTTP Content-Length. Befintliga data behålls.")
                return raw, normalize_date(response.headers.get("Last-Modified"))
        except urllib.error.HTTPError as error:
            if error.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise DataError(f"Hämtningen misslyckades: HTTP {error.code}.") from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            if attempt == 2:
                raise DataError(f"Hämtningen misslyckades efter tre försök: {error}") from error
        time.sleep(2 ** attempt)
    raise DataError("Hämtningen kunde inte slutföras.")


def sort_name(name: str) -> str:
    return name.casefold().translate(str.maketrans({"å": "{a", "ä": "{b", "ö": "{c"}))


def empty_counts() -> list[int]:
    return [0, 0, 0]


def serialize_series(counts: dict, region_order: list[str] | None = None) -> dict:
    result = {}
    for region_id in region_order or sorted(counts):
        metric_series = {}
        for metric in METRICS:
            by_year = counts.get(region_id, {}).get(metric["id"], {})
            if by_year:
                metric_series[metric["id"]] = [[year, *by_year[year]] for year in sorted(by_year)]
        result[region_id] = metric_series
    return result


def aggregate(raw: bytes, *, last_modified: str | None = None, fetched_at: str | None = None) -> tuple[dict, dict]:
    """Validate disjoint CSV cells and sum each role independently.

    Presence is recorded even for zero counts. Missing region/form/year cells
    are not generated, so the client can distinguish absence from zero.
    """
    counts = defaultdict(lambda: defaultdict(lambda: defaultdict(empty_counts)))
    missing_municipality = defaultdict(lambda: defaultdict(lambda: defaultdict(empty_counts)))
    missing_county = defaultdict(lambda: defaultdict(empty_counts))
    org_counts = defaultdict(lambda: defaultdict(int))
    county_names: set[str] = set()
    municipality_names: set[str] = set()
    municipal_counties = defaultdict(dict)
    years: set[int] = set()
    dimensions = {name: Counter() for name in DIMENSIONS if name not in {"Ar", "Lan", "Kommun"}}
    row_keys: set[tuple] = set()
    source_rows = selected_rows = missing_municipality_rows = 0
    min_year, max_year = 1900, datetime.now(timezone.utc).year + 1

    for line, row in enumerate(source_reader(raw), start=2):
        if None in row or any(value is None for value in row.values()):
            raise DataError(f"Rad {line}: fel antal kolumner.")
        values = {name: sys.intern(row[name].strip()) for name in DIMENSIONS}
        key = tuple(values[name] for name in DIMENSIONS)
        if key in row_keys:
            raise DataError(f"Rad {line}: dubblerad dimensionsnyckel; summeringen skulle dubbelräkna.")
        row_keys.add(key)
        if not re.fullmatch(r"\d{4}", values["Ar"]):
            raise DataError(f"Rad {line}: ogiltigt år.")
        year = int(values["Ar"])
        if not min_year <= year <= max_year:
            raise DataError(f"Rad {line}: år utanför tillåtet intervall.")
        sex = values["Kon"]
        if sex not in SEX_INDEX:
            raise DataError(f"Rad {line}: okänd könskod {sex!r}; manuell kontroll krävs.")
        for name, allowed in ALLOWED_FLAGS.items():
            if values[name] not in allowed:
                raise DataError(f"Rad {line}: oväntat värde för {name}: {values[name]!r}.")
        county, municipality = values["Lan"], values["Kommun"]
        if county != "Saknas" and not county.endswith(" län"):
            raise DataError(f"Rad {line}: län måste vara ett namngivet län eller 'Saknas'.")
        if municipality != "Saknas" and not municipality.endswith(" kommun"):
            raise DataError(f"Rad {line}: kommun måste vara ett kommunnamn eller 'Saknas'.")
        role_counts = {}
        for column in HEADERS[len(DIMENSIONS):]:
            value = row[column].strip()
            if not re.fullmatch(r"\d+", value):
                raise DataError(f"Rad {line}: {column} är inte ett icke-negativt heltal.")
            role_counts[column] = int(value)
        source_rows += 1
        years.add(year)
        for name in dimensions:
            dimensions[name][values[name]] += 1
        county_id = "county:" + county if county != "Saknas" else None
        municipality_id = "municipality:" + municipality if municipality != "Saknas" else None
        if county_id:
            county_names.add(county)
        if municipality_id:
            municipality_names.add(municipality)
            existing = municipal_counties[municipality].get(year)
            if existing is not None and existing != county_id:
                raise DataError(f"Rad {line}: samma kommun och år förekommer i olika län.")
            municipal_counties[municipality][year] = county_id
        else:
            missing_municipality_rows += 1
        metrics = METRICS_BY_FORM.get(values["Foretagsform"], [])
        if not metrics:
            continue
        selected_rows += 1
        region_ids = ["SE"] + ([county_id] if county_id else []) + ([municipality_id] if municipality_id else [])
        for metric in metrics:
            count = sum(role_counts[column] for column in metric["columns"])
            index = SEX_INDEX[sex]
            for region_id in region_ids:
                counts[region_id][metric["id"]][year][index] += count
            if municipality_id is None:
                missing_municipality[county_id or "unknownCounty"][metric["id"]][year][index] += count
            if county_id is None:
                missing_county[metric["id"]][year][index] += count
            if sex == "Org":
                org_counts[metric["id"]][year] += count

    if not source_rows or not selected_rows:
        raise DataError("Källfilen saknar användbara uppgifter.")
    sorted_years = sorted(years)
    if sorted_years != list(range(sorted_years[0], sorted_years[-1] + 1)):
        raise DataError("Källfilens årsföljd innehåller luckor.")
    regions = [{"id": "SE", "name": "Riket", "type": "country"}]
    regions += [
        {"id": "county:" + name, "name": name, "sourceName": name, "type": "county"}
        for name in sorted(county_names, key=sort_name)
    ]
    for name in sorted(municipality_names, key=sort_name):
        history = municipal_counties[name]
        region = {
            "id": "municipality:" + name, "name": name.removesuffix(" kommun"),
            "sourceName": name, "type": "municipality", "countyId": history[max(history)],
        }
        if len(set(history.values())) > 1:
            region["countyByYear"] = {str(year): history[year] for year in sorted(history)}
        regions.append(region)
    payload = {
        "schemaVersion": 1,
        "source": {
            "url": SOURCE_URL, "publisher": "Bolagsverket",
            "title": "Könsfördelning bland företrädare – historiska uppgifter",
            "documentationUrl": DOCUMENTATION_URL,
            "license": "CC BY 2.5 SE", "licenseUrl": "https://creativecommons.org/licenses/by/2.5/se/",
            "fetchedAt": fetched_at or utc_now(), "lastModified": normalize_date(last_modified),
            "sha256": sha256(raw), "sizeBytes": len(raw), "encoding": "Windows-1252",
        },
        "years": sorted_years,
        "metrics": METRICS,
        "regions": regions,
        "series": serialize_series(counts, [region["id"] for region in regions]),
        "coverage": {
            "sourceRows": source_rows, "selectedSourceRows": selected_rows,
            "municipalityCount": len(municipality_names), "countyCount": len(county_names),
            "missingMunicipalitySourceRows": missing_municipality_rows,
        },
        "method": {
            "shareDenominator": "Kvinna + Man",
            "unknownGender": "Kon=Okänt och Kon=Org; ingår i totalantal men inte i andelen med känt kön.",
            "geography": "Företagets säteskommun och säteslän. Saknad kommun ingår fortfarande i sitt län och i riket.",
            "period": "År enligt källfilen. Exakt referensdag per år anges inte i filbeskrivningen; senaste år är ett registerläge, inte ett helårsflöde.",
            "population": "Registrerade företrädare i företagsform AB respektive E, utan krav på aktivitet eller anställda. AB omfattar privata och publika aktiebolag.",
            "unit": "Rollerna redovisas separat. Samma person kan företräda flera företag och inneha flera roller. Ingen summering till unika personer eller företag görs.",
            "unavailable": ["bransch/SNI", "unik union av kvinnlig vd eller ordförande", "ägande i aktiebolag"],
            "zeroAndMissing": "Noll visas endast när källrader finns för region, företagsform och år. Saknad observation lämnas som saknad.",
        },
    }
    report = {
        "schemaVersion": 1, "sourceSha256": payload["source"]["sha256"],
        "sourceRows": source_rows, "selectedSourceRows": selected_rows,
        "sourceDimensions": {name: dict(sorted(values.items())) for name, values in dimensions.items()},
        "geographyResiduals": {
            "missingMunicipalityByCounty": serialize_series(missing_municipality),
            "missingCounty": {
                metric_id: [[year, *by_year[year]] for year in sorted(by_year)]
                for metric_id, by_year in missing_county.items()
            },
        },
        "legalEntitiesInUnknown": {
            metric_id: [[year, by_year[year]] for year in sorted(by_year)]
            for metric_id, by_year in org_counts.items()
        },
        "checks": {
            "duplicateDimensionKeys": 0, "negativeOrInvalidCounts": 0,
            "continuousYears": True, "referenceDayKnown": False,
        },
    }
    verify_structure(payload)
    verify_geography(payload, report)
    return payload, report


def verify_structure(payload: dict) -> None:
    if payload.get("schemaVersion") != 1 or payload.get("metrics") != METRICS:
        raise DataError("Okänt datapaketschema eller ändrade måttdefinitioner.")
    years = payload.get("years", [])
    if not years or years != sorted(set(years)) or any(type(year) is not int for year in years):
        raise DataError("Datapaketets år måste vara unika sorterade heltal.")
    if years != list(range(years[0], years[-1] + 1)):
        raise DataError("Datapaketets årsföljd har en lucka.")
    regions = payload.get("regions", [])
    ids = [region.get("id") for region in regions]
    if len(set(ids)) != len(ids) or ids.count("SE") != 1:
        raise DataError("Regionidentiteterna är dubblerade eller riket saknas.")
    if set(ids) != set(payload.get("series", {})):
        raise DataError("Regionlistan och tidsserierna överensstämmer inte.")
    metric_ids = {metric["id"] for metric in METRICS}
    for region in regions:
        if region.get("type") not in {"country", "county", "municipality"} or not region.get("name"):
            raise DataError("Ogiltig regionbeskrivning.")
        if region["type"] == "municipality":
            county_ids = [region.get("countyId"), *region.get("countyByYear", {}).values()]
            if any(value is not None and value not in ids for value in county_ids):
                raise DataError("En kommuns länshänvisning saknas.")
        for metric_id, observations in payload["series"][region["id"]].items():
            if metric_id not in metric_ids:
                raise DataError("Tidsserien innehåller ett okänt mått.")
            previous = -1
            for point in observations:
                if not isinstance(point, list) or len(point) != 4:
                    raise DataError("En observation måste innehålla år, kvinnor, män och okänt.")
                year, *counts = point
                if year not in years or type(year) is not int or year <= previous:
                    raise DataError("Tidsserien innehåller osorterade/dubblerade år.")
                if any(type(value) is not int or value < 0 for value in counts):
                    raise DataError("Ett antal i datapaketet är inte ett icke-negativt heltal.")
                previous = year
    source = payload.get("source", {})
    if not re.fullmatch(r"[0-9a-f]{64}", source.get("sha256", "")):
        raise DataError("Källfilens kontrollsumma saknas eller är ogiltig.")
    if source.get("url") != SOURCE_URL or source.get("sizeBytes", 0) <= 0:
        raise DataError("Källhänvisningen är ogiltig.")


def index_series(series: dict) -> dict:
    return {
        (region_id, metric_id, row[0]): row[1:]
        for region_id, metrics in series.items()
        for metric_id, rows in metrics.items()
        for row in rows
    }


def verify_geography(payload: dict, report: dict) -> None:
    """Check every year/metric/sex, preserving unmapped municipal source cells."""
    index = index_series(payload["series"])
    county_ids = [region["id"] for region in payload["regions"] if region["type"] == "county"]
    municipalities = [region for region in payload["regions"] if region["type"] == "municipality"]
    residuals = report.get("geographyResiduals", {})
    missing_municipality = index_series(residuals.get("missingMunicipalityByCounty", {}))
    missing_county = {
        (metric_id, row[0]): row[1:]
        for metric_id, rows in residuals.get("missingCounty", {}).items() for row in rows
    }
    checks = 0
    for metric in METRICS:
        metric_id = metric["id"]
        for year in payload["years"]:
            country = index.get(("SE", metric_id, year))
            if country is None:
                continue
            counties_total = [
                sum(index.get((county_id, metric_id, year), [0, 0, 0])[sex] for county_id in county_ids)
                + missing_county.get((metric_id, year), [0, 0, 0])[sex]
                for sex in range(3)
            ]
            if country != counties_total:
                raise DataError(f"Länssumman avviker från riket: {metric_id}, {year}.")
            municipalities_total = [
                sum(index.get((region["id"], metric_id, year), [0, 0, 0])[sex] for region in municipalities)
                + sum(values[sex] for (county_id, metric_key, year_key), values in missing_municipality.items()
                      if metric_key == metric_id and year_key == year)
                for sex in range(3)
            ]
            if country != municipalities_total:
                raise DataError(f"Kommunsumman inklusive restposter avviker från riket: {metric_id}, {year}.")
            for county_id in county_ids:
                expected = [
                    sum(index.get((region["id"], metric_id, year), [0, 0, 0])[sex]
                        for region in municipalities
                        if region.get("countyByYear", {}).get(str(year), region.get("countyId")) == county_id)
                    + missing_municipality.get((county_id, metric_id, year), [0, 0, 0])[sex]
                    for sex in range(3)
                ]
                actual = index.get((county_id, metric_id, year), [0, 0, 0])
                if actual != expected:
                    raise DataError(f"Kommunerna och restposterna stämmer inte med länet: {county_id}, {metric_id}, {year}.")
                checks += 1
    report.setdefault("checks", {})["geographicIdentitiesChecked"] = checks


def independent_reference_check(raw: bytes, payload: dict) -> dict:
    """Second CSV pass: directly total source columns, without the aggregation helpers."""
    references = defaultdict(lambda: Counter())
    role_totals = defaultdict(lambda: Counter())
    for row in csv.DictReader(io.StringIO(raw.decode("cp1252")), delimiter=";"):
        form = row["Foretagsform"].strip()
        if form not in {"AB", "E"}:
            continue
        year, sex = int(row["Ar"]), row["Kon"].strip()
        county, municipality = row["Lan"].strip(), row["Kommun"].strip()
        targets = ["SE"]
        if county != "Saknas":
            targets.append("county:" + county)
        if municipality == "Luleå kommun":
            targets.append("municipality:Luleå kommun")
        values = {
            "ab_vd": int(row["Antal_VD"]) + int(row["Antal_EVD"]),
            "ab_ordforande": int(row["Antal_OF"]),
            "ab_ledamot": int(row["Antal_LE"]),
        } if form == "AB" else {"enskild_innehavare": int(row["Antal_IN"])}
        sex_slot = 0 if sex == "Kvinna" else 1 if sex == "Man" else 2
        for region_id in targets:
            for metric_id, value in values.items():
                references[(region_id, metric_id, year)][sex_slot] += value
                role_totals[(region_id, metric_id, year)]["all"] += value
    published = index_series(payload["series"])
    for key, counts in references.items():
        expected = [counts[0], counts[1], counts[2]]
        if published.get(key) != expected or sum(expected) != role_totals[key]["all"]:
            raise DataError(f"Oberoende kontroll mot CSV misslyckades för {key}.")
    compact = {}
    for region_id in ["SE", "municipality:Luleå kommun", "county:Norrbottens län"]:
        if region_id in payload["series"]:
            compact[region_id] = payload["series"][region_id]
    return {"observationsChecked": len(references), "allCountySeriesChecked": True, "referenceSeries": compact}


def verify_production_coverage(payload: dict) -> None:
    coverage = payload["coverage"]
    if coverage["municipalityCount"] != 290 or coverage["countyCount"] != 21:
        raise DataError("Förväntade 290 kommuner och 21 län saknas. Kontrollera hämtning och eventuell indelningsändring.")
    if payload["years"][0] != 2003 or payload["years"][-1] < 2026:
        raise DataError("Årstäckningen är mindre än det verifierade underlaget 2003–2026.")
    if coverage["sourceRows"] < 300_000:
        raise DataError("Källfilen är oväntat liten. Ingen uppdatering skrivs.")


def encode_payload(payload: dict) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def verify_report(payload: dict, report: dict, data_bytes: bytes) -> None:
    if report.get("schemaVersion") != 1 or report.get("dataSha256") != sha256(data_bytes):
        raise DataError("Datapaketets kontrollsumma överensstämmer inte med valideringsrapporten.")
    if report.get("sourceSha256") != payload["source"]["sha256"]:
        raise DataError("Källfilens kontrollsumma överensstämmer inte mellan data och rapport.")
    verify_structure(payload)
    verify_production_coverage(payload)
    verify_geography(payload, report)
    references = report.get("independentSourceCheck", {}).get("referenceSeries", {})
    if "SE" not in references or "municipality:Luleå kommun" not in references:
        raise DataError("Rapportens oberoende källkontroll saknas.")
    for region_id, series in references.items():
        if payload["series"].get(region_id) != series:
            raise DataError(f"Datapaketet avviker från källkontrollen för {region_id}.")
    if report.get("sourceRows") != payload["coverage"]["sourceRows"]:
        raise DataError("Antal källrader överensstämmer inte mellan data och rapport.")


def atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    except BaseException:
        Path(temporary_name).unlink(missing_ok=True)
        raise


def run(args: argparse.Namespace) -> None:
    output = Path(args.output)
    report_path = Path(args.report) if args.report else output.with_name("validation.json")
    if args.validate_only:
        data_bytes = output.read_bytes()
        payload = json.loads(data_bytes)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        verify_report(payload, report, data_bytes)
        print(f"Offlinevalidering godkänd: {len(payload['years'])} år, 290 kommuner, 21 län och riket.")
        return
    if args.input:
        input_path = Path(args.input)
        if input_path.stat().st_size > MAX_DOWNLOAD_BYTES:
            raise DataError("Den lokala källfilen överskrider tillåten storlek.")
        raw = input_path.read_bytes()
        last_modified = args.last_modified
    else:
        raw, last_modified = download_source()
    fetched_at = utc_now()
    if output.exists():
        previous = json.loads(output.read_text(encoding="utf-8"))
        if previous.get("source", {}).get("sha256") == sha256(raw):
            fetched_at = previous["source"].get("fetchedAt", fetched_at)
            last_modified = last_modified or previous["source"].get("lastModified")
    payload, report = aggregate(raw, last_modified=last_modified, fetched_at=fetched_at)
    verify_production_coverage(payload)
    report["independentSourceCheck"] = independent_reference_check(raw, payload)
    data_bytes = encode_payload(payload)
    report["dataSha256"] = sha256(data_bytes)
    verify_report(payload, report, data_bytes)
    report_bytes = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(report_bytes) > 100_000:
        raise DataError("Valideringsrapporten överskrider storleksgränsen.")
    if args.check:
        if not output.exists() or output.read_bytes() != data_bytes or not report_path.exists() or report_path.read_bytes() != report_bytes:
            raise DataError("Bearbetningen avviker från incheckade data. Kör utan --check för att uppdatera.")
        print("Källbearbetningen överensstämmer med incheckade data.")
        return
    # All source, numeric and geographic checks finish before either file changes.
    if not output.exists() or output.read_bytes() != data_bytes:
        atomic_write(output, data_bytes)
    if not report_path.exists() or report_path.read_bytes() != report_bytes:
        atomic_write(report_path, report_bytes)
    print(
        f"Validerat {payload['coverage']['sourceRows']:,} källrader; "
        f"{payload['years'][0]}–{payload['years'][-1]}, 290 kommuner, 21 län. "
        f"Datapaket {len(data_bytes):,} byte."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", help="Lokal käll-CSV. Utan detta argument hämtas Bolagsverkets fil.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--report", type=Path, help="Valideringsrapport; standard validation.json bredvid utdata.")
    parser.add_argument("--last-modified", help="Källans HTTP Last-Modified vid import av en lokal fil.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--validate-only", action="store_true", help="Validera sparade data offline utan hämtning eller skrivning.")
    modes.add_argument("--check", action="store_true", help="Bearbeta källan och kontrollera att incheckade data är identiska, utan skrivning.")
    args = parser.parse_args(argv)
    try:
        run(args)
    except (DataError, OSError, json.JSONDecodeError, csv.Error) as error:
        print(f"Fel: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
