#!/usr/bin/env python3
"""Build the culture inventory from SCB BNT04/BNTT01 and Malmö's SNI 2007 list.

Default: rebuild offline from the committed, checksummed SCB snapshots.
--refresh downloads the same explicit selection before rebuilding.
--validate-only checks the published files against those raw observations.

Counts describe companies in SCB's key-ratio calculation material, not all
cultural companies. Missing values are never zero; a sector sum is complete
only if every expected five-digit code has a published count. Medians remain
at the original SNI level and are never aggregated.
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
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "data" / "culture"
DEFAULT_CLASSIFICATION = ROOT / "data" / "culture_classification.json"
DEFAULT_OUTPUT = ROOT / "data" / "culture.json"
API_ROOT = "https://api.scb.se/OV0104/v1/doris/sv/ssd/NV/NV0109/NV0109O/"
WEB_ROOT = "https://www.statistikdatabasen.scb.se/pxweb/sv/ssd/START__NV__NV0109__NV0109O/"
YEARS = list(range(2015, 2025))
REGIONS = [
    ("2580", "Luleå", "municipality"),
    ("2582", "Boden", "municipality"),
    ("1280", "Malmö", "municipality"),
    ("0780", "Växjö", "municipality"),
    ("1488", "Trollhättan", "municipality"),
    ("1487", "Vänersborg", "municipality"),
    ("2180", "Gävle", "municipality"),
    ("2281", "Sundsvall", "municipality"),
    ("25", "Norrbottens län", "county"),
    ("00", "Riket", "country"),
]
TABLES = {
    "BNT04": {"count": "000004PV", "margin": "000004QA", "region": True},
    "BNTT01": {"count": "0000028K", "margin": "0000032G", "region": False},
}
MAX_BYTES = 5_000_000
STATUS_LABELS = {
    "published": "Publicerad uppgift",
    "suppressed_or_unavailable": "Inte tillgänglig, för osäker eller borttagen av sekretesskäl",
    "not_in_table": "SNI-koden finns inte i denna SCB-tabell",
}
POPULATION = (
    "Företag i SCB:s underlag för branschnyckeltal: huvudsakligen aktiebolag och ekonomiska "
    "föreningar med minst 10 000 kronor i omsättning och tillgängliga, godkända "
    "räkenskapsuppgifter. Enskilda näringsidkare, handelsbolag och finansiella "
    "företag ingår inte. Antalet är inte en fullständig företagsräkning."
)


class DataError(ValueError):
    """The input cannot be interpreted without changing its statistical meaning."""


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def encode(value: dict, *, pretty: bool = False) -> bytes:
    options = {"indent": 2} if pretty else {"separators": (",", ":")}
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, **options) + "\n").encode("utf-8")


def load_json(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_BYTES:
        raise DataError("JSON-källan är tom eller för stor.")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise DataError("JSON-källan måste vara ett objekt.")
    return data


def dotted(code: str) -> str:
    if not re.fullmatch(r"\d{5}", code):
        raise DataError(f"Inte en femsiffrig SNI 2007-kod: {code}")
    return code[:2] + "." + code[2:]


def validate_classification(classification: dict, *, production: bool = True) -> None:
    if classification.get("codeSystem") != "SNI2007":
        raise DataError("Kodurvalet måste vara SNI 2007; SNI 2025 får inte skarvas in.")
    sectors = classification.get("sectors", [])
    codes = classification.get("codes", [])
    sector_ids = [sector["id"] for sector in sectors]
    code_ids = [code["code"] for code in codes]
    if not sectors or len(set(sector_ids)) != len(sector_ids) or "total" in sector_ids:
        raise DataError("Sektorindelningen är tom eller innehåller dubbletter.")
    if not codes or len(set(code_ids)) != len(code_ids):
        raise DataError("Kodurvalet är tomt eller innehåller dubbletter.")
    if "46650" in code_ids:
        raise DataError("Malmös manuella tillägg 46650 får inte inkluderas som hel bransch.")
    for code in codes:
        dotted(code["code"])
        if code["sectorId"] not in sector_ids:
            raise DataError("En SNI-kod saknar giltig sektor.")
    assigned = []
    for sector in sectors:
        expected = [item["code"] for item in codes if item["sectorId"] == sector["id"]]
        if not sector["codes"] or sorted(sector["codes"]) != sorted(expected):
            raise DataError("Sektorernas kodlistor stämmer inte med klassifikationen.")
        assigned.extend(sector["codes"])
    if sorted(assigned) != sorted(code_ids):
        raise DataError("En kod saknas eller dubbelräknas mellan sektorer.")
    if production and (len(codes) != 93 or len(sectors) != 16):
        raise DataError("Malmöbilagans basurval ska ha 93 unika koder och 16 sektorer.")


class JsonStat:
    """Interpret JSON-stat 2 by dimension codes, including sparse cells/statuses."""

    def __init__(self, dataset: dict):
        if dataset.get("class") != "dataset" or dataset.get("version") != "2.0":
            raise DataError("Källan måste vara JSON-stat 2.")
        self.data = dataset
        self.ids = dataset.get("id", [])
        self.sizes = dataset.get("size", [])
        if not self.ids or len(self.ids) != len(set(self.ids)) or len(self.ids) != len(self.sizes):
            raise DataError("Ogiltiga JSON-stat-dimensioner.")
        self.positions = {}
        self.labels = {}
        self.codes = {}
        for key, size in zip(self.ids, self.sizes):
            if type(size) is not int or size < 1:
                raise DataError("Ogiltig dimensionsstorlek.")
            category = dataset["dimension"][key]["category"]
            index = category.get("index")
            if isinstance(index, list):
                index = {code: position for position, code in enumerate(index)}
            if not isinstance(index, dict) or len(index) != size or set(index.values()) != set(range(size)):
                raise DataError(f"Ogiltigt kategoriindex för {key}.")
            self.positions[key] = index
            self.codes[key] = [code for code, _ in sorted(index.items(), key=lambda item: item[1])]
            self.labels[key] = category.get("label", {})
        self.cells = math.prod(self.sizes)
        self.values = dataset.get("value")
        self.statuses = dataset.get("status", {})
        self._validate_container(self.values, "värden", allow_global=False)
        self._validate_container(self.statuses, "status", allow_global=True)

    def _validate_container(self, value, name: str, *, allow_global: bool) -> None:
        if isinstance(value, list):
            if len(value) != self.cells:
                raise DataError(f"Antalet {name} stämmer inte med dimensionerna.")
        elif isinstance(value, dict):
            if any(not str(key).isdigit() or int(key) >= self.cells for key in value):
                raise DataError(f"Ogiltigt cellindex bland {name}.")
        elif not (allow_global and isinstance(value, str)):
            raise DataError(f"Ogiltig behållare för {name}.")

    def cell(self, coordinates: dict) -> tuple:
        if set(coordinates) != set(self.ids):
            raise DataError("Cellkoordinaterna matchar inte källans dimensioner.")
        position = 0
        for key, size in zip(self.ids, self.sizes):
            try:
                position = position * size + self.positions[key][coordinates[key]]
            except KeyError as error:
                raise DataError(f"Saknad källkoordinat: {key}={coordinates[key]}") from error
        number = self.values[position] if isinstance(self.values, list) else self.values.get(str(position))
        if isinstance(self.statuses, list):
            status = self.statuses[position] or ""
        elif isinstance(self.statuses, str):
            status = self.statuses
        else:
            status = self.statuses.get(str(position), "") or ""
        return number, status


def interpret(number, status: str, *, count: bool) -> tuple:
    if status not in {"", ".."}:
        raise DataError(f"Okänd SCB-status måste granskas: {status!r}")
    if number is None:
        return None, "suppressed_or_unavailable"
    if status:
        raise DataError("Numeriskt värde och saknas-status förekommer i samma cell.")
    if type(number) not in {int, float} or not math.isfinite(number):
        raise DataError("Källvärdet är inte ett ändligt tal.")
    if count:
        if number < 0 or number != int(number):
            raise DataError("Företagsantal måste vara ett icke-negativt heltal.")
        return int(number), "published"
    return number, "published"


def aggregate(rows: list[dict], year: int) -> dict:
    known = [row["companies"] for row in rows if row["companies"] is not None]
    return {
        "year": year,
        "companies": sum(known) if len(known) == len(rows) else None,
        "knownCompanies": sum(known),
        "knownCodes": len(known),
        "expectedCodes": len(rows),
    }


def metadata_variables(metadata: dict) -> dict:
    result = {}
    for variable in metadata.get("variables", []):
        if variable["code"] in result or len(variable["values"]) != len(variable["valueTexts"]):
            raise DataError("SCB:s metadata innehåller ogiltiga dimensioner.")
        result[variable["code"]] = dict(zip(variable["values"], variable["valueTexts"]))
    return result


def make_query(table: str, metadata: dict, classification: dict, years: list[int]) -> dict:
    variables = metadata_variables(metadata)
    required = {"SNI2007", "Storleksklass", "AKvartil", "ContentsCode", "Tid"}
    if TABLES[table]["region"]:
        required.add("Region")
    if set(variables) != required:
        raise DataError(f"Oväntade dimensioner i {table}; granska källans definition.")
    codes = [dotted(item["code"]) for item in classification["codes"]]
    selections = {
        "SNI2007": [code for code in codes if code in variables["SNI2007"]],
        "Storleksklass": ["TOT"],
        "AKvartil": ["Med"],
        "ContentsCode": [TABLES[table]["count"], TABLES[table]["margin"]],
        "Tid": [str(year) for year in years],
    }
    if TABLES[table]["region"]:
        selections["Region"] = [code for code, _, kind in REGIONS if kind != "country"]
    for key, selected in selections.items():
        if not selected or not set(selected).issubset(variables[key]):
            raise DataError(f"Urvalet {key} saknas i {table}.")
    return {
        "query": [
            {"code": variable["code"], "selection": {"filter": "item", "values": selections[variable["code"]]}}
            for variable in metadata["variables"]
        ],
        "response": {"format": "json-stat2"},
    }


def build(classification_raw: bytes, snapshots: dict, *, production: bool = True) -> tuple[dict, dict]:
    classification = load_json(classification_raw)
    validate_classification(classification, production=production)
    years = YEARS
    code_ids = [item["code"] for item in classification["codes"]]
    sources, code_series, coverage = [], {}, {}
    for table, spec in TABLES.items():
        snapshot = snapshots[table]
        raw = snapshot["raw"]
        dataset = load_json(raw)
        stat = JsonStat(dataset)
        variables = metadata_variables(load_json(snapshot["metadataRaw"]))
        query = make_query(table, load_json(snapshot["metadataRaw"]), classification, years)
        requested = {row["code"]: row["selection"]["values"] for row in query["query"]}
        if set(stat.ids) != set(requested) or any(set(stat.codes[key]) != set(values) for key, values in requested.items()):
            raise DataError(f"{table} returnerade andra celler än det dokumenterade urvalet.")
        for indicator, label in [(spec["count"], "Antal företag"), (spec["margin"], "Rörelsemarginal (procent)")]:
            if stat.labels["ContentsCode"].get(indicator) != label:
                raise DataError(f"{table} har ändrat indikatorns betydelse.")
        units = dataset["dimension"]["ContentsCode"]["category"].get("unit", {})
        if units.get(spec["count"], {}).get("base") != "antal" or units.get(spec["margin"], {}).get("base") != "procent":
            raise DataError(f"{table} har oväntade måttenheter.")
        source = {
            "id": table, "table": table, "name": "SCB:s branschnyckeltal",
            "url": WEB_ROOT + table + "/", "apiUrl": API_ROOT + table,
            "updated": dataset.get("updated"), "fetchedAt": snapshot["fetchedAt"],
            "sha256": sha256(raw), "metadataSha256": sha256(snapshot["metadataRaw"]),
            "population": POPULATION, "unit": "företag i SCB:s underlag",
            "statisticalUnit": "juridisk enhet",
            "methodUrl": "https://www.scb.se/NV0109",
            "countIndicator": spec["count"], "operatingMarginIndicator": spec["margin"],
            "sizeClass": "TOT", "quartile": "Med", "codeSystem": "SNI2007",
            "missingCodes": [code for code in code_ids if dotted(code) not in variables["SNI2007"]],
            "notes": dataset.get("note", []),
        }
        if not source["updated"] or not source["fetchedAt"]:
            raise DataError("Källans uppdaterings- eller hämtningsdatum saknas.")
        sources.append(source)
        for region_id, region_name, kind in REGIONS:
            if (kind != "country") != spec["region"]:
                continue
            if spec["region"] and (stat.labels["Region"].get(region_id) != region_name or variables["Region"].get(region_id) != region_name):
                raise DataError(f"Regionkoden {region_id} matchar inte {region_name}.")
            code_series[region_id] = {}
            for code in code_ids:
                rows = []
                for year in years:
                    if dotted(code) not in variables["SNI2007"]:
                        companies, count_status, margin, margin_status = None, "not_in_table", None, "not_in_table"
                    else:
                        point = {"SNI2007": dotted(code), "Storleksklass": "TOT", "AKvartil": "Med", "Tid": str(year)}
                        if spec["region"]:
                            point["Region"] = region_id
                        companies, count_status = interpret(*stat.cell({**point, "ContentsCode": spec["count"]}), count=True)
                        margin, margin_status = interpret(*stat.cell({**point, "ContentsCode": spec["margin"]}), count=False)
                    rows.append({
                        "year": year, "companies": companies, "status": count_status,
                        "operatingMarginMedian": margin, "operatingMarginStatus": margin_status,
                    })
                code_series[region_id][code] = rows
    sectors = [{"id": "total", "label": "Samtliga 93 koder i urvalet", "codes": code_ids, "isTotal": True}]
    sectors += [{**sector, "isTotal": False} for sector in classification["sectors"]]
    series = {}
    for region_id, _, _ in REGIONS:
        series[region_id] = {
            sector["id"]: [aggregate([code_series[region_id][code][index] for code in sector["codes"]], year) for index, year in enumerate(years)]
            for sector in sectors
        }
        coverage[region_id] = series[region_id]["total"]
    payload = {
        "schemaVersion": 1,
        "title": "Kulturella och kreativa branscher – öppet företagsunderlag",
        "source": sources[0], "sources": sources,
        "classification": {
            "file": "data/culture_classification.json", "sha256": sha256(classification_raw),
            "codeSystem": "SNI2007", "expectedCodes": len(code_ids), "sectors": len(classification["sectors"]),
            "source": classification["source"], "excludedLocalAddition": "46650",
        },
        "years": years,
        "regions": [{"id": code, "name": name, "type": kind, "sourceTable": "BNTT01" if kind == "country" else "BNT04"} for code, name, kind in REGIONS],
        "sectors": sectors, "codes": classification["codes"],
        "series": series, "codeSeries": code_series,
        "statusLabels": STATUS_LABELS,
        "method": {
            "population": POPULATION,
            "statisticalUnit": "Juridiska enheter enligt SCB:s branschnyckeltal. SCB:s regionala indelning för företag används; detta är inte en kartläggning av arbetsställen.",
            "industry": "Företagets huvud-SNI i SNI 2007; varje femsiffrig kod räknas en gång.",
            "countLabel": "Företag i SCB:s underlag",
            "completeSum": "En summa visas bara när samtliga koder i gruppen har publicerade antal. Även då avser den SCB:s underlag, inte alla kulturföretag.",
            "partialSum": "Känd delsumma omfattar endast publicerade koder. Den får inte tolkas som sektorns storlek eller tillväxt; kodtäckningen varierar mellan regioner och år.",
            "missing": "Saknade värden skiljs från noll. SCB:s '..' kan betyda otillgängligt, för osäkert eller sekretess. Ej förekommande SNI-koder hålls separat.",
            "operatingMargin": "Publicerad median i procent per exakt SNI-kod och alla storleksklasser. Medianer summeras eller medelvärdesbildas aldrig till sektorer.",
            "comparison": "Malmös rapportvärden kan inte jämföras direkt med detta mer begränsade SCB-underlag. Jämförelseområdena på sidan använder samma SCB-definition.",
            "latestYear": "SNI 2007-tabellerna slutar 2024. Uppgifter med SNI 2025 förs inte in utan kontrollerad kodnyckel.",
        },
    }
    report = {
        "schemaVersion": 1,
        "sourceSha256": {source["table"]: source["sha256"] for source in sources},
        "metadataSha256": {source["table"]: source["metadataSha256"] for source in sources},
        "classificationSha256": sha256(classification_raw),
        "years": years, "regions": len(REGIONS), "sectors": len(sectors) - 1, "expectedCodes": len(code_ids),
        "sourceCells": sum(JsonStat(load_json(snapshot["raw"])).cells for snapshot in snapshots.values()),
        "missingCodesBySource": {source["table"]: source["missingCodes"] for source in sources},
        "coverage": coverage,
        "controls": {code: code_series["2580"][code][-1] for code in ["71110", "74102", "90010", "90030", "58210", "91020"] if code in code_ids},
        "checks": {
            "uniquePrimaryCodes": True, "missingNotConvertedToZero": True,
            "mediansNotAggregated": True, "noNationalApportionment": True,
            "noSuppressedCellReconstruction": True, "rawSnapshotReplay": True,
        },
    }
    return payload, report


def download(url: str, query: dict | None = None) -> bytes:
    request = urllib.request.Request(url, data=encode(query) if query else None, headers={
        "Accept": "application/json", "Content-Type": "application/json",
        "User-Agent": "Lulea-statistik/naringsliv (+https://github.com/Lulea-statistik/naringsliv)",
    })
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                if "html" in response.headers.get("Content-Type", "").lower():
                    raise DataError("SCB returnerade HTML i stället för statistik.")
                raw = response.read(MAX_BYTES + 1)
                load_json(raw)
                return raw
        except urllib.error.HTTPError as error:
            if error.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise DataError(f"SCB kunde inte hämtas: HTTP {error.code}.") from error
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == 2:
                raise DataError(f"SCB kunde inte hämtas: {error}.") from error
        time.sleep(attempt + 1)
    raise DataError("SCB-hämtning misslyckades.")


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


def read_snapshots(directory: Path) -> dict:
    manifest = load_json((directory / "manifest.json").read_bytes())
    if set(manifest.get("tables", {})) != set(TABLES):
        raise DataError("Källmanifestet måste innehålla både regional och nationell tabell.")
    result = {}
    for table, item in manifest["tables"].items():
        raw = (directory / (table + ".json")).read_bytes()
        metadata_raw = (directory / (table + "_metadata.json")).read_bytes()
        query_raw = (directory / (table + "_query.json")).read_bytes()
        if sha256(raw) != item["sha256"] or sha256(metadata_raw) != item["metadataSha256"] or sha256(query_raw) != item["querySha256"]:
            raise DataError(f"Kontrollsumman för {table} skiljer sig från manifestet.")
        result[table] = {"raw": raw, "metadataRaw": metadata_raw, "query": load_json(query_raw), "fetchedAt": item["fetchedAt"]}
    return result


def run(args: argparse.Namespace) -> None:
    classification_raw = args.classification.read_bytes()
    classification = load_json(classification_raw)
    validate_classification(classification)
    manifest = None
    if args.refresh:
        snapshots, manifest = {}, {"schemaVersion": 1, "tables": {}}
        previous = read_snapshots(args.input_dir) if (args.input_dir / "manifest.json").exists() else {}
        for table in TABLES:
            metadata_raw = download(API_ROOT + table)
            query = make_query(table, load_json(metadata_raw), classification, YEARS)
            raw = download(API_ROOT + table, query)
            fetched = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
            if table in previous and previous[table]["raw"] == raw:
                fetched = previous[table]["fetchedAt"]
            snapshots[table] = {"raw": raw, "metadataRaw": metadata_raw, "query": query, "fetchedAt": fetched}
            manifest["tables"][table] = {"url": API_ROOT + table, "fetchedAt": fetched, "sha256": sha256(raw), "metadataSha256": sha256(metadata_raw), "querySha256": sha256(encode(query, pretty=True))}
    else:
        snapshots = read_snapshots(args.input_dir)
    for table, snapshot in snapshots.items():
        expected_query = make_query(table, load_json(snapshot["metadataRaw"]), classification, YEARS)
        expected = {row["code"]: set(row["selection"]["values"]) for row in expected_query["query"]}
        actual = {row["code"]: set(row["selection"]["values"]) for row in snapshot["query"]["query"]}
        if expected != actual or snapshot["query"].get("response") != {"format": "json-stat2"}:
            raise DataError(f"Det sparade {table}-urvalet matchar inte kodlistan.")
    payload, report = build(classification_raw, snapshots)
    data_bytes = encode(payload)
    report["dataSha256"] = sha256(data_bytes)
    report_bytes = encode(report, pretty=True)
    report_path = args.report or args.output.with_name("culture_validation.json")
    if args.validate_only or args.check:
        if args.output.read_bytes() != data_bytes or report_path.read_bytes() != report_bytes:
            raise DataError("Publicerade kulturdata avviker från källorna eller valideringsrapporten.")
        print("Offlinevalidering godkänd: 93 SNI-koder, 16 delbranscher, 10 regioner och 2015–2024; saknade uppgifter bevaras.")
        return
    # Validate everything before changing either the snapshots or published files.
    if manifest:
        for table, snapshot in snapshots.items():
            atomic_write(args.input_dir / (table + ".json"), snapshot["raw"])
            atomic_write(args.input_dir / (table + "_metadata.json"), snapshot["metadataRaw"])
            atomic_write(args.input_dir / (table + "_query.json"), encode(snapshot["query"], pretty=True))
        atomic_write(args.input_dir / "manifest.json", encode(manifest, pretty=True))
    atomic_write(args.output, data_bytes)
    atomic_write(report_path, report_bytes)
    print(f"Kulturdata byggda: {report['sourceCells']} källceller, 93 koder och 10 regioner, 2015–2024.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--classification", type=Path, default=DEFAULT_CLASSIFICATION)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--report", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--refresh", action="store_true", help="Hämta aktuellt SCB-urval före ombearbetning.")
    modes.add_argument("--validate-only", action="store_true", help="Kontrollera publicerade filer mot rådata helt offline.")
    modes.add_argument("--check", action="store_true", help="Alias för offlinekontroll utan skrivning.")
    args = parser.parse_args(argv)
    try:
        run(args)
    except (DataError, OSError, json.JSONDecodeError, KeyError) as error:
        print(f"Fel: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
