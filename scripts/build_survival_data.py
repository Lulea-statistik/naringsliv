#!/usr/bin/env python3
"""Import Eurostat's published three-year cohort survival rates for Sweden.

Rates are read directly from ENT_SRVLR_BRTH_Y3_PC. Neither the share of the
current enterprise stock (ENT_SRVLR_Y3_PC) nor Bolagsverket registrations can
replace this indicator. No cohort denominator is inferred from rounded rates.
Only follow-up years from 2022 are published; older series are not spliced in.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data" / "survival.json"
API_URL = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/bd_hgnace_r"
DATASET = "bd_hgnace_r"
RATE_INDICATOR = "ENT_SRVLR_BRTH_Y3_PC"
COUNT_INDICATOR = "ENT_SRVL_Y3_NR"
TOTAL_INDUSTRY = "B-S_X_O_S94"
FIRST_YEAR = 2022
MAX_RESPONSE_BYTES = 5_000_000
EXPECTED_DIMENSIONS = {"freq", "indic_sbs", "nace_r2", "geo", "time"}
INDUSTRY_COPY = {
    TOTAL_INDUSTRY: ("Samtliga branscher i underlaget", "Samtliga branscher"),
    "B-E": ("Industri: utvinning, tillverkning, energi, vatten och avfall", "Industri"),
    "F": ("Byggverksamhet", "Byggverksamhet"),
    "G": ("Handel och reparation av motorfordon och motorcyklar", "Handel"),
    "H": ("Transport och magasinering", "Transport"),
    "I": ("Hotell- och restaurangverksamhet", "Hotell och restaurang"),
    "J": ("Informations- och kommunikationsverksamhet", "Information och kommunikation"),
    "K_L": ("Finans-, försäkrings- och fastighetsverksamhet", "Finans och fastigheter"),
    "M_N": ("Juridik, ekonomi, vetenskap, teknik, uthyrning och stödtjänster", "Företagstjänster"),
    "P_Q": ("Utbildning, vård och omsorg", "Utbildning, vård och omsorg"),
    "R_S_X_S94": ("Kultur, nöje, fritid och annan service, exklusive intresseorganisationer", "Kultur och annan service"),
}
NATIONAL_METADATA_URL = "https://ec.europa.eu/eurostat/cache/metadata/EN/bd_simsbd21_se.htm"
METADATA_URL = "https://ec.europa.eu/eurostat/cache/metadata/en/bd_sims.htm"
GEOGRAPHY_METHOD_URL = "https://ec.europa.eu/eurostat/statistics-explained/index.php?title=Business_demography_statistics"


class DataError(ValueError):
    """The source or saved package cannot be safely interpreted."""


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def query_url(geographies: list[str] | None = None, *, discovery: bool = False) -> str:
    pairs = [("lang", "EN"), ("freq", "A"), ("indic_sbs", RATE_INDICATOR)]
    if discovery:
        pairs.append(("nace_r2", TOTAL_INDUSTRY))
    else:
        pairs.append(("indic_sbs", COUNT_INDICATOR))
    pairs.append(("sinceTimePeriod", str(FIRST_YEAR)))
    pairs.extend(("geo", code) for code in geographies or [])
    return API_URL + "?" + urllib.parse.urlencode(pairs)


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "Lulea-statistik/naringsliv (+https://github.com/Lulea-statistik/naringsliv)",
    })
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                if "html" in response.headers.get("Content-Type", "").lower():
                    raise DataError("Källan returnerade HTML i stället för statistik. Befintliga data behålls.")
                advertised = response.headers.get("Content-Length")
                if advertised and int(advertised) > MAX_RESPONSE_BYTES:
                    raise DataError("Källsvaret är oväntat stort.")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES or not raw:
                    raise DataError("Källsvaret är tomt eller för stort.")
                if advertised and len(raw) != int(advertised):
                    raise DataError("HTTP-svaret är ofullständigt.")
                return raw
        except urllib.error.HTTPError as error:
            if error.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise DataError(f"Eurostat kunde inte hämtas: HTTP {error.code}.") from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            if attempt == 2:
                raise DataError(f"Eurostat kunde inte hämtas efter tre försök: {error}") from error
        time.sleep(2 ** attempt)
    raise DataError("Eurostats data kunde inte hämtas.")


def load_json(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_RESPONSE_BYTES:
        raise DataError("JSON-källan är tom eller för stor.")
    prefix = raw[:1000].lower()
    if b"<html" in prefix or b"<!doctype" in prefix:
        raise DataError("Källan innehåller HTML i stället för JSON-stat.")
    try:
        obj = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise DataError("Källan kunde inte läsas som JSON.") from error
    if not isinstance(obj, dict) or obj.get("class") != "dataset" or obj.get("version") != "2.0":
        raise DataError("Källan är inte en JSON-stat 2.0-datamängd.")
    return obj


class JsonStat:
    """Read cells using the source's dimension/index order, including sparse data."""

    def __init__(self, dataset: dict):
        self.dataset = dataset
        self.ids = dataset.get("id", [])
        self.sizes = dataset.get("size", [])
        if not self.ids or len(self.ids) != len(self.sizes) or len(set(self.ids)) != len(self.ids):
            raise DataError("JSON-stat har ogiltiga dimensioner.")
        if any(type(size) is not int or size < 1 for size in self.sizes):
            raise DataError("JSON-stat har ogiltig dimensionsstorlek.")
        self.positions = {}
        self.codes = {}
        self.labels = {}
        for dimension, size in zip(self.ids, self.sizes):
            category = dataset.get("dimension", {}).get(dimension, {}).get("category", {})
            index = category.get("index")
            if isinstance(index, list) and all(isinstance(code, str) for code in index):
                index = {code: position for position, code in enumerate(index)}
            if not isinstance(index, dict) or len(index) != size or any(type(pos) is not int for pos in index.values()):
                raise DataError(f"Ogiltigt kategoriindex för {dimension}.")
            if sorted(index.values()) != list(range(size)) or any(not isinstance(code, str) for code in index):
                raise DataError(f"Dubblerat eller ofullständigt kategoriindex för {dimension}.")
            labels = category.get("label", {})
            if not isinstance(labels, dict) or any(not isinstance(labels.get(code), str) for code in index):
                raise DataError(f"Kategorietiketter saknas för {dimension}.")
            self.positions[dimension] = index
            self.codes[dimension] = sorted(index, key=index.get)
            self.labels[dimension] = labels
        self.cell_count = math.prod(self.sizes)
        if self.cell_count > 500_000:
            raise DataError("Källans urval är oväntat stort.")
        self.values = self._vector(dataset.get("value", {}), "värden")
        statuses = dataset.get("status", {})
        self.global_status = statuses if isinstance(statuses, str) else ""
        self.statuses = {} if isinstance(statuses, str) else self._vector(statuses or {}, "status")
        if any(value is not None and not isinstance(value, str) for value in self.statuses.values()):
            raise DataError("En statusflagga är inte text.")

    def _vector(self, vector, name: str) -> dict[int, object]:
        if isinstance(vector, list):
            if len(vector) != self.cell_count:
                raise DataError(f"Fel antal {name} i JSON-stat.")
            return dict(enumerate(vector))
        if not isinstance(vector, dict):
            raise DataError(f"JSON-stat {name} måste vara lista eller gles vektor.")
        result = {}
        for key, value in vector.items():
            if not isinstance(key, str) or not re.fullmatch(r"0|[1-9]\d*", key):
                raise DataError(f"Ogiltig position bland JSON-stat {name}.")
            position = int(key)
            if position >= self.cell_count:
                raise DataError(f"En position bland JSON-stat {name} ligger utanför datamängden.")
            result[position] = value
        return result

    def cell(self, **coordinates) -> tuple[object, str]:
        if set(coordinates) != set(self.ids):
            raise DataError("Cellfrågan måste ange samtliga dimensioner exakt en gång.")
        position = 0
        for dimension, size in zip(self.ids, self.sizes):
            code = coordinates[dimension]
            if code not in self.positions[dimension]:
                raise DataError(f"Okänd kategori {code!r} i {dimension}.")
            position = position * size + self.positions[dimension][code]
        value = self.values.get(position)
        status = self.statuses.get(position, self.global_status) or ""
        return value, status


def swedish_regions(source: JsonStat, *, production: bool = True) -> list[dict]:
    labels = source.labels.get("geo", {})
    if labels.get("SE") not in {"Sweden", "Sverige"}:
        raise DataError("Rikets geografikod kunde inte verifieras mot källetiketten.")
    counties = [code for code in source.codes.get("geo", [])
                if re.fullmatch(r"SE\d{3}", code) and labels[code].endswith(" län")]
    if production and len(counties) != 21:
        raise DataError("Källans metadata innehåller inte de förväntade 21 svenska länen.")
    if len(set(labels[code] for code in counties)) != len(counties):
        raise DataError("Flera länskoder har samma länsnamn.")
    return [{"id": "SE", "name": "Riket", "type": "country", "sourceLabel": labels["SE"]}] + [
        {"id": code, "name": labels[code], "type": "county", "sourceLabel": labels[code]}
        for code in sorted(counties)
    ]


def number_or_missing(value, *, rate: bool):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise DataError("Källvärdet är inte ett ändligt icke-negativt tal.")
    if rate and value > 100:
        raise DataError("Överlevnadsgraden ligger utanför 0–100 procent.")
    if not rate and (value != int(value) or value > 9_007_199_254_740_991):
        raise DataError("Överlevarantalet är inte ett säkert heltal.")
    return value if rate else int(value)


def build(raw: bytes, *, fetched_at: str | None = None, production: bool = True) -> tuple[dict, dict]:
    dataset = load_json(raw)
    source = JsonStat(dataset)
    if set(source.ids) != EXPECTED_DIMENSIONS or source.codes["freq"] != ["A"]:
        raise DataError("Eurostats dimensioner eller frekvens har ändrats; manuell kontroll krävs.")
    if set(source.codes["indic_sbs"]) != {RATE_INDICATOR, COUNT_INDICATOR}:
        raise DataError("Fel indikator. Treårsgrad ska vara ENT_SRVLR_BRTH_Y3_PC, inte andel av beståndet.")
    if set(source.codes["nace_r2"]) != set(INDUSTRY_COPY):
        raise DataError("Branschindelningen har ändrats eller är ofullständig.")
    updated = dataset.get("updated")
    try:
        datetime.fromisoformat(updated)
    except (TypeError, ValueError) as error:
        raise DataError("Källans uppdateringsdatum saknas eller är ogiltigt.") from error
    regions = swedish_regions(source, production=production)
    if set(source.codes["geo"]) != {region["id"] for region in regions}:
        raise DataError("Dataurvalet innehåller andra geonivåer än riket och svenska län.")
    if any(not re.fullmatch(r"\d{4}", year) for year in source.codes["time"]):
        raise DataError("Tidsdimensionen innehåller annat än kalenderår.")
    years = sorted(int(year) for year in source.codes["time"] if int(year) >= FIRST_YEAR)
    if not years or years != list(range(FIRST_YEAR, years[-1] + 1)):
        raise DataError("Årsserien från 2022 saknas eller innehåller luckor.")
    if production and years[-1] < 2024:
        raise DataError("Årstäckningen är mindre än det verifierade underlaget 2022–2024.")
    industries = [
        {"id": code, "label": labels[0], "shortLabel": labels[1], "isTotal": code == TOTAL_INDUSTRY,
         "sourceLabel": source.labels["nace_r2"][code]}
        for code, labels in INDUSTRY_COPY.items()
    ]
    series = {}
    statuses = Counter()
    missing = Counter()
    for region in regions:
        by_industry = {}
        for industry in industries:
            observations = []
            for year in years:
                coordinates = {"freq": "A", "nace_r2": industry["id"], "geo": region["id"], "time": str(year)}
                rate, rate_status = source.cell(indic_sbs=RATE_INDICATOR, **coordinates)
                count, count_status = source.cell(indic_sbs=COUNT_INDICATOR, **coordinates)
                rate = number_or_missing(rate, rate=True)
                count = number_or_missing(count, rate=False)
                if rate is None:
                    missing["rate"] += 1
                if count is None:
                    missing["survivors"] += 1
                for status in (rate_status, count_status):
                    if status:
                        statuses[status] += 1
                observations.append({"year": year, "cohortYear": year - 3, "rate": rate, "survivors": count,
                                     "rateStatus": rate_status, "countStatus": count_status})
            by_industry[industry["id"]] = observations
        series[region["id"]] = by_industry
    by_year = {
        str(year): {
            "rate": sum(row["rate"] is not None for groups in series.values() for rows in groups.values() for row in rows if row["year"] == year),
            "survivors": sum(row["survivors"] is not None for groups in series.values() for rows in groups.values() for row in rows if row["year"] == year),
            "expected": len(regions) * len(industries),
        }
        for year in years
    }
    rate_years = [year for year in years if any(
        row["rate"] is not None
        for region_id, groups in series.items() if region_id != "SE"
        for rows in groups.values() for row in rows if row["year"] == year
    )]
    if production and (not rate_years or not any(item["survivors"] for item in by_year.values())):
        raise DataError("Källan saknar publicerade överlevnadsgrader eller antal. Befintliga data behålls.")
    source_status = dataset.get("extension", {}).get("status", {})
    status_labels = source_status.get("label", {}) if isinstance(source_status, dict) else {}
    if not isinstance(status_labels, dict) or any(not isinstance(key, str) or not isinstance(value, str) for key, value in status_labels.items()):
        raise DataError("Källans statusbeskrivningar är ogiltiga.")
    coverage = {"years": years, "rateYears": rate_years, "countyCount": len(regions) - 1,
                "industryCount": len(industries) - 1, "observations": len(regions) * len(industries) * len(years),
                "missingRate": missing["rate"], "missingSurvivors": missing["survivors"],
                "statusFlags": dict(statuses), "byYear": by_year}
    payload = {
        "schemaVersion": 1,
        "source": {
            "publisher": "Eurostat", "dataset": DATASET, "title": dataset.get("label", DATASET),
            "url": query_url([region["id"] for region in regions]),
            "tableUrl": "https://ec.europa.eu/eurostat/databrowser/view/bd_hgnace_r/default/table?lang=en",
            "metadataUrl": METADATA_URL, "nationalMetadataUrl": NATIONAL_METADATA_URL,
            "geographyMetadataUrl": GEOGRAPHY_METHOD_URL,
            "doiUrl": "https://doi.org/10.2908/BD_HGNACE_R",
            "copyrightUrl": "https://ec.europa.eu/eurostat/help/copyright-notice",
            "attribution": "Källa: Eurostat, bd_hgnace_r. Bearbetning och presentation: Luleå-statistik.",
            "updated": updated, "fetchedAt": fetched_at or utc_now(),
            "sha256": sha256(raw), "sizeBytes": len(raw), "format": "JSON-stat 2.0",
            "rateIndicator": RATE_INDICATOR, "countIndicator": COUNT_INDICATOR,
        },
        "years": years, "rateYears": rate_years, "regions": regions, "industries": industries, "series": series,
        "statusLabels": status_labels, "coverage": coverage,
        "method": {
            "measure": "Eurostats publicerade treårsöverlevnadsgrad i procent. Överlevare under uppföljningsåret jämförs med företagen födda tre år tidigare.",
            "rateIsPublished": True, "denominatorReconstructed": False,
            "followUpYears": "År 2022–2024 avser startår 2019–2021. Startåret för varje observation är uppföljningsåret minus tre.",
            "statisticalUnit": "Enligt Sveriges Eurostatmetadata följs företag födda 2017–2021 fortsatt som juridiska enheter för jämförbarhet. Detta gäller de startår 2019–2021 som följs upp 2022–2024; definitionen extrapoleras inte till senare startår.",
            "geography": "Riket och svenska län (NUTS 3). Län och bransch följer företagets startår, även om företaget senare byter län eller bransch.",
            "municipalityDataAvailable": False,
            "coverage": "Industri, byggverksamhet och marknadstjänster, NACE Rev. 2 B–S utom O och S94. Jordbruk, offentlig förvaltning och intresseorganisationer ingår inte i totalen.",
            "totalRate": "Totalen är Eurostats publicerade totalgrad, inte ett medelvärde av länens eller branschernas procentsatser.",
            "missing": "Null betyder saknad eller ej publicerad observation. Noll bevaras som noll. Källans statusflaggor bevaras oförändrade.",
            "rateCoverage": f"Publicerade treårsgrader finns för uppföljningsår {', '.join(map(str, rate_years))}. Antalsserien omfattar {years[0]}–{years[-1]}. Saknade grader fylls inte ut eller räknas fram.",
            "rateYearSelection": "Årsvalet rateYears omfattar endast år med minst en publicerad länsgrad. Ett nytt riksvärde utan länsvärden gör inte länssidans årsval tomt eller ersätter dess senaste användbara år.",
            "bolagsverket": "ftgstat_oppna.csv saknar bransch/SNI och kohortuppföljning. Dess registrerings- och avslutsantal används inte för överlevnadsgraden.",
        },
    }
    report = {
        "schemaVersion": 1, "sourceSha256": payload["source"]["sha256"],
        "sourceDimensions": {key: {"index": source.positions[key], "labels": source.labels[key]} for key in source.ids},
        "sourceUpdated": updated, "rateIndicator": RATE_INDICATOR, "countIndicator": COUNT_INDICATOR,
        "coverage": coverage, "sourceStatusLabels": status_labels,
        "checks": {"rateReadDirectly": True, "noReconstructedDenominators": True, "dimensionOrderRespected": True,
                   "noMunicipalityValues": True, "earlierYearsExcluded": [int(y) for y in source.codes["time"] if int(y) < FIRST_YEAR],
                   "newCohortsRequireMethodReview": [year - 3 for year in years if year - 3 > 2021]},
        "referenceSeries": {key: value for key, value in series.items() if key in {"SE", "SE332"}},
        "rejectedBolagsverketSource": {
            "url": "https://www.bolagsverket.se/statistik/ftgstat_oppna.csv",
            "documentationUrl": "https://bolagsverket.se/download/18.46f4138717c599ee403aac05/1638951733112/beskrivning-av-csv-fil.xlsx",
            "auditedSha256": "ca3801bf26eaaf727c5ed183f785345499100dfe54fd4c4d81abf1417565a8f2",
            "auditedLastModified": "2026-12-01T11:15:01Z", "rows": 407295,
            "containsIndustry": False, "containsCohortFollowUp": False,
            "events": {"1": "Nyregistrerade", "2": "Alla registrerade", "3": "Avslutade"},
            "reason": "Företagsformer är inte branscher. Nyregistrerade och avslutade under en period avser inte samma startkohort.",
        },
    }
    validate_payload(payload, production=production)
    report["checks"]["sourceCellsCompared"] = compare_source_cells(source, payload)
    report["countReconciliation"] = reconcile_counts(payload)
    return payload, report


def compare_source_cells(source: JsonStat, payload: dict) -> int:
    """Round-trip every published observation to its explicitly addressed cell."""
    checked = 0
    for region_id, industries in payload["series"].items():
        for industry_id, rows in industries.items():
            for row in rows:
                point = {"freq": "A", "geo": region_id, "nace_r2": industry_id, "time": str(row["year"])}
                for indicator, value_key, flag_key in [(RATE_INDICATOR, "rate", "rateStatus"), (COUNT_INDICATOR, "survivors", "countStatus")]:
                    value, status = source.cell(indic_sbs=indicator, **point)
                    if row[value_key] != value or row[flag_key] != status:
                        raise DataError("Ett publicerat värde eller dess status skiljer sig från källcellen.")
                    checked += 1
    return checked


def reconcile_counts(payload: dict) -> dict:
    """Report count identities; never average rates or manufacture totals."""
    region_ids = [region["id"] for region in payload["regions"]]
    branches = [industry["id"] for industry in payload["industries"] if not industry["isTotal"]]
    differences = []
    checked = 0
    for region in region_ids:
        for index, year in enumerate(payload["years"]):
            total = payload["series"][region][TOTAL_INDUSTRY][index]["survivors"]
            parts = [payload["series"][region][branch][index]["survivors"] for branch in branches]
            if total is not None and all(part is not None for part in parts):
                checked += 1
                if total != sum(parts):
                    differences.append({"region": region, "year": year, "totalMinusIndustries": total - sum(parts)})
    geographic_residuals = []
    counties = [region["id"] for region in payload["regions"] if region["type"] == "county"]
    for industry in [TOTAL_INDUSTRY, *branches]:
        for index, year in enumerate(payload["years"]):
            national = payload["series"]["SE"][industry][index]["survivors"]
            parts = [payload["series"][county][industry][index]["survivors"] for county in counties]
            if national is not None and all(part is not None for part in parts):
                residual = national - sum(parts)
                if residual:
                    geographic_residuals.append({"industry": industry, "year": year, "nationalMinusCounties": residual})
    return {"industryIdentitiesChecked": checked, "industryDifferences": differences,
            "geographicResiduals": geographic_residuals,
            "note": "Källans totalvärden används även vid restposter; procentsatser summeras eller medelvärdesbildas aldrig."}


def validate_payload(payload: dict, *, production: bool = True) -> None:
    if payload.get("schemaVersion") != 1:
        raise DataError("Okänt dataschema.")
    src = payload.get("source", {})
    if src.get("dataset") != DATASET or src.get("rateIndicator") != RATE_INDICATOR or src.get("countIndicator") != COUNT_INDICATOR:
        raise DataError("Fel datakälla eller indikator i datapaketet.")
    if not re.fullmatch(r"[0-9a-f]{64}", src.get("sha256", "")):
        raise DataError("Källans kontrollsumma är ogiltig.")
    years = payload.get("years", [])
    if not years or any(type(year) is not int for year in years) or years != list(range(FIRST_YEAR, years[-1] + 1)):
        raise DataError("Årsserien i datapaketet är ogiltig.")
    regions = payload.get("regions", [])
    ids = [region.get("id") for region in regions]
    if len(ids) != len(set(ids)) or ids.count("SE") != 1 or (production and len(ids) != 22):
        raise DataError("Geografitäckningen i datapaketet är ogiltig.")
    for region in regions:
        if region["id"] == "SE":
            if region.get("type") != "country" or region.get("sourceLabel") not in {"Sweden", "Sverige"}:
                raise DataError("Riket saknar verifierad källetikett.")
        elif region.get("type") != "county" or not re.fullmatch(r"SE\d{3}", region["id"]) or not region.get("sourceLabel", "").endswith(" län"):
            raise DataError("En region är inte ett verifierat svenskt län.")
    industries = payload.get("industries", [])
    industry_ids = [industry.get("id") for industry in industries]
    if len(industry_ids) != len(set(industry_ids)) or set(industry_ids) != set(INDUSTRY_COPY):
        raise DataError("Branschindelningen är ofullständig eller dubblerad.")
    if [industry["id"] for industry in industries if industry.get("isTotal")] != [TOTAL_INDUSTRY]:
        raise DataError("Branschtotalen är felaktigt markerad.")
    if set(payload.get("series", {})) != set(ids):
        raise DataError("Regionlistan och data överensstämmer inte.")
    for region_id, series in payload["series"].items():
        if set(series) != set(industry_ids):
            raise DataError("En regions branschserier är ofullständiga.")
        for rows in series.values():
            if [row.get("year") for row in rows] != years:
                raise DataError("En tidsserie innehåller saknade eller dubblerade år.")
            for row in rows:
                if row.get("cohortYear") != row["year"] - 3:
                    raise DataError("Kohortåret måste vara uppföljningsåret minus tre.")
                number_or_missing(row.get("rate"), rate=True)
                number_or_missing(row.get("survivors"), rate=False)
                if not isinstance(row.get("rateStatus"), str) or not isinstance(row.get("countStatus"), str):
                    raise DataError("Källans statusflagga saknas.")
    actual_by_year = {
        str(year): {
            "rate": sum(row["rate"] is not None for groups in payload["series"].values() for rows in groups.values() for row in rows if row["year"] == year),
            "survivors": sum(row["survivors"] is not None for groups in payload["series"].values() for rows in groups.values() for row in rows if row["year"] == year),
            "expected": len(ids) * len(industry_ids),
        }
        for year in years
    }
    rate_years = [year for year in years if any(
        row["rate"] is not None
        for region_id, groups in payload["series"].items() if region_id != "SE"
        for rows in groups.values() for row in rows if row["year"] == year
    )]
    if payload.get("rateYears") != rate_years or payload.get("coverage", {}).get("byYear") != actual_by_year:
        raise DataError("Den angivna årstäckningen för procent och antal stämmer inte med observationerna.")
    if production and (not rate_years or not any(item["survivors"] for item in actual_by_year.values())):
        raise DataError("Datapaketet saknar publicerade grader eller antal.")
    if not isinstance(payload.get("statusLabels"), dict):
        raise DataError("Statusbeskrivningar saknas.")


def encode(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def validate_report(payload: dict, report: dict, raw_payload: bytes) -> None:
    validate_payload(payload)
    if report.get("schemaVersion") != 1 or report.get("sourceSha256") != payload["source"]["sha256"]:
        raise DataError("Källkontrollsummorna i data och rapport skiljer sig.")
    if report.get("dataSha256") != sha256(raw_payload):
        raise DataError("Datapaketets kontrollsumma stämmer inte med rapporten.")
    if report.get("rateIndicator") != RATE_INDICATOR or report.get("countIndicator") != COUNT_INDICATOR:
        raise DataError("Rapporten avser fel indikatorer.")
    if report.get("coverage") != payload.get("coverage") or report.get("sourceStatusLabels") != payload.get("statusLabels"):
        raise DataError("Rapportens datatäckning eller statusbeskrivningar avviker från datapaketet.")
    references = report.get("referenceSeries", {})
    if set(references) != {"SE", "SE332"}:
        raise DataError("Kontrollserier för riket och Norrbotten saknas.")
    for key, value in references.items():
        if payload["series"].get(key) != value:
            raise DataError("Data avviker från de källkontrollerade referensserierna.")
    if report.get("countReconciliation") != reconcile_counts(payload):
        raise DataError("Antalens avstämning överensstämmer inte med rapporten.")
    geo_labels = report.get("sourceDimensions", {}).get("geo", {}).get("labels", {})
    if any(geo_labels.get(region["id"]) != region["sourceLabel"] for region in payload["regions"]):
        raise DataError("Länskoderna överensstämmer inte med källans etiketter.")


def atomic_write(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def run(args: argparse.Namespace) -> None:
    output = Path(args.output)
    report_path = Path(args.report) if args.report else output.with_name("survival_validation.json")
    if args.validate_only:
        raw_data = output.read_bytes()
        validate_report(json.loads(raw_data), json.loads(report_path.read_bytes()), raw_data)
        print("Offlinevalidering godkänd: publicerad treårsgrad, 21 län och riket, inga rekonstruerade nämnare.")
        return
    if args.input:
        path = Path(args.input)
        if path.stat().st_size > MAX_RESPONSE_BYTES:
            raise DataError("Den lokala JSON-filen är för stor.")
        raw = path.read_bytes()
    else:
        geography_source = JsonStat(load_json(download(query_url(discovery=True))))
        regions = swedish_regions(geography_source)
        raw = download(query_url([region["id"] for region in regions]))
    fetched_at = utc_now()
    if output.exists():
        previous = json.loads(output.read_bytes())
        if previous.get("source", {}).get("sha256") == sha256(raw):
            fetched_at = previous["source"].get("fetchedAt", fetched_at)
    payload, report = build(raw, fetched_at=fetched_at)
    encoded = encode(payload)
    report["dataSha256"] = sha256(encoded)
    validate_report(payload, report, encoded)
    report_bytes = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if args.check:
        if not output.exists() or output.read_bytes() != encoded or not report_path.exists() or report_path.read_bytes() != report_bytes:
            raise DataError("Källbearbetningen avviker från incheckade data.")
        print("Ombearbetningen ger identiska data och valideringsrapport.")
        return
    # All source and numeric checks finish before either published file changes.
    if not output.exists() or output.read_bytes() != encoded:
        atomic_write(output, encoded)
    if not report_path.exists() or report_path.read_bytes() != report_bytes:
        atomic_write(report_path, report_bytes)
    print(f"Validerat {report['coverage']['observations']} observationer: {payload['years'][0]}–{payload['years'][-1]}, 21 län, riket och 10 branschgrupper.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Lokal JSON-stat-fil från det dokumenterade Eurostaturvalet.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--report", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--validate-only", action="store_true", help="Validera sparat datapaket helt offline, utan skrivning.")
    modes.add_argument("--check", action="store_true", help="Bearbeta källa och verifiera identiska filer utan skrivning.")
    args = parser.parse_args(argv)
    try:
        run(args)
    except (DataError, OSError, json.JSONDecodeError) as error:
        print(f"Fel: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
