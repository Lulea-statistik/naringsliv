/* En bred inventeringsram med publicerade värden per exakt SNI-kod.
   Saknade värden är inte noll. Inga ofullständiga sektortotaler eller
   sammanvägda medianer presenteras. */
(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const PAGE_SIZE = 10;
  const TOTAL_ID = "total";
  const LOCAL_COLOR = "#175bb2";
  const COMPARISON_COLOR = "#b95a31";
  const TABLE_URL = "https://www.statistikdatabasen.scb.se/pxweb/sv/ssd/START__NV__NV0109__NV0109O/BNT04/";
  const NATIONAL_URL = "https://www.statistikdatabasen.scb.se/pxweb/sv/ssd/START__NV__NV0109__NV0109O/BNTT01/";
  const REPORT_URL = "https://kreativsektor.se/wp-content/uploads/2025/12/KKB-Malmo-stad-Kreativ-Sektor-20251210.pdf";
  const WORKBOOK_URL = "https://kreativsektor.se/wp-content/uploads/2025/12/tabeller-till-KKB-Malmo-20251210.xlsx";
  const STATUS_KEYS = new Set(["published", "suppressed_or_unavailable", "not_in_table"]);
  const integerFormat = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 0 });
  const decimalFormat = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const axisFormat = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 1 });
  const dateFormat = new Intl.DateTimeFormat("sv-SE", { year: "numeric", month: "long", day: "numeric", timeZone: "Europe/Stockholm" });
  const el = (id) => document.getElementById(id);

  let data;
  let classification;
  let state;
  let regions = new Map();
  let sectors = new Map();
  let codes = new Map();
  let observations = new Map();
  let tableRows = [];
  let tablePage = 0;
  let chartState;
  let hoveredYear = null;
  let resizeObserver;
  let resizeFrame = 0;
  let bound = false;

  function number(value) { return Number.isFinite(value) ? integerFormat.format(value) : "—"; }
  function percent(value) { return Number.isFinite(value) ? decimalFormat.format(value) + " %" : "—"; }
  function sniLabel(code) { return code.slice(0, 2) + "." + code.slice(2); }
  function setText(id, value) { el(id).textContent = value; }
  function dateLabel(raw) {
    const date = raw ? new Date(raw) : null;
    return date && !Number.isNaN(date.getTime()) ? dateFormat.format(date) : "uppgift saknas";
  }
  function rowFor(regionId, code, year) { return observations.get(regionId)?.get(code)?.get(year) ?? null; }
  function selectedCodes() { return state.sector === TOTAL_ID ? [...codes.keys()] : sectors.get(state.sector).codes; }
  function codeTitle(code) { return sniLabel(code) + " · " + codes.get(code).label; }
  function metricValue(row) { return state.metric === "margin" ? row?.operatingMarginMedian : row?.companies; }
  function metricStatus(row) { return state.metric === "margin" ? row?.operatingMarginStatus : row?.status; }
  function metricLabel() { return state.metric === "margin" ? "Rörelsemarginal, median" : "Företag i SCB:s underlag"; }
  function metricFormatted(value) { return state.metric === "margin" ? percent(value) : number(value); }
  function normalized(text) { return String(text).toLocaleLowerCase("sv-SE").normalize("NFD").replace(/[\u0300-\u036f]/g, ""); }
  function statusLabel(status) {
    if (status === "published") return "Publicerat";
    if (status === "not_in_table") return "Kod saknas i källtabellen";
    return "Ej publicerat";
  }
  function statusDescription(status) {
    return data.statusLabels?.[status] || (status === "published" ? "Publicerad uppgift" : "Uppgiften är inte publicerad.");
  }
  function sourceFor(regionId) {
    return data.sources?.find((source) => source.table === regions.get(regionId)?.sourceTable) || data.source;
  }
  function makeNode(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function svgNode(tag, attributes = {}, text) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function safeLink(id, url, fallback) {
    try { const parsed = new URL(url || fallback); el(id).href = parsed.protocol === "https:" ? parsed.href : fallback; }
    catch { el(id).href = fallback; }
  }
  function coverage(regionId, codeIds, year) {
    const knownCodes = codeIds.reduce((count, code) => count + (Number.isSafeInteger(rowFor(regionId, code, year)?.companies) ? 1 : 0), 0);
    return { knownCodes, expectedCodes: codeIds.length };
  }

  function validateAndIndex(payload, definition) {
    if (payload?.schemaVersion !== 1 || definition?.schemaVersion !== 1 || definition.codeSystem !== "SNI2007" || payload.source?.codeSystem !== "SNI2007" || !Array.isArray(payload.years) || !payload.years.length || !Array.isArray(payload.regions) || !payload.codeSeries || !Array.isArray(definition.sectors) || !Array.isArray(definition.codes)) {
      throw new Error("Datapaketets format eller branschindelning kunde inte läsas.");
    }
    if (payload.years.some((year, index) => !Number.isInteger(year) || year < 2008 || year > 2024 || (index > 0 && year <= payload.years[index - 1]))) {
      throw new Error("Årsserien stämmer inte med den dokumenterade SNI 2007-avgränsningen.");
    }
    regions = new Map();
    sectors = new Map();
    codes = new Map();
    observations = new Map();
    for (const region of payload.regions) {
      if (typeof region.id !== "string" || typeof region.name !== "string" || regions.has(region.id)) throw new Error("Områdesindelningen är ogiltig.");
      regions.set(region.id, region);
    }
    for (const sector of definition.sectors) {
      if (typeof sector.id !== "string" || typeof sector.label !== "string" || typeof sector.description !== "string" || !Array.isArray(sector.codes) || sectors.has(sector.id)) throw new Error("Inventeringsramens delbranscher är ogiltiga.");
      sectors.set(sector.id, sector);
    }
    for (const code of definition.codes) {
      if (!/^[0-9]{5}$/.test(code.code) || typeof code.label !== "string" || !sectors.has(code.sectorId) || codes.has(code.code)) throw new Error("En SNI-kod är ogiltig eller förekommer flera gånger.");
      codes.set(code.code, code);
    }
    const allocatedCodes = [...sectors.values()].flatMap((sector) => sector.codes);
    if (!regions.has("2580") || !regions.has("1280") || sectors.size !== 16 || codes.size !== 93 || codes.has("46650") || allocatedCodes.length !== codes.size || new Set(allocatedCodes).size !== codes.size || allocatedCodes.some((code) => !codes.has(code))) {
      throw new Error("Datapaketet stämmer inte med inventeringsramens 16 delbranscher och 93 baskoder.");
    }
    for (const sector of sectors.values()) {
      if (sector.codes.some((code) => codes.get(code).sectorId !== sector.id)) throw new Error("SNI-kodernas branschfördelning är motsägelsefull.");
    }
    for (const region of payload.regions) {
      const byCode = new Map();
      for (const code of codes.keys()) {
        const rows = payload.codeSeries[region.id]?.[code];
        if (!Array.isArray(rows) || rows.length !== payload.years.length) throw new Error("En SNI-serie saknas eller har fel årstäckning.");
        const byYear = new Map();
        for (const [index, row] of rows.entries()) {
          if (!row || row.year !== payload.years[index] || byYear.has(row.year) || !STATUS_KEYS.has(row.status) || !STATUS_KEYS.has(row.operatingMarginStatus) || (row.companies !== null && (!Number.isSafeInteger(row.companies) || row.companies < 0)) || (row.operatingMarginMedian !== null && !Number.isFinite(row.operatingMarginMedian)) || (row.status === "published") !== (row.companies !== null) || (row.operatingMarginStatus === "published") !== (row.operatingMarginMedian !== null)) {
            throw new Error("En observation har ett ogiltigt år, värde eller publiceringsstatus.");
          }
          byYear.set(row.year, row);
        }
        byCode.set(code, byYear);
      }
      observations.set(region.id, byCode);
    }
    if (Array.isArray(payload.codes) && (payload.codes.length !== codes.size || payload.codes.some((code) => !codes.has(code.code) || code.sectorId !== codes.get(code.code).sectorId))) {
      throw new Error("Statistiken och den separata kodlistan använder olika branschurval.");
    }
    return payload;
  }

  function preferredCode(codeIds, requested) {
    if (codeIds.includes(requested)) return requested;
    if (codeIds.includes("71110")) return "71110";
    return codeIds.find((code) => Number.isFinite(rowFor(state.region, code, state.year)?.companies)) || codeIds[0];
  }
  function initialState() {
    const params = new URLSearchParams(location.search);
    const year = Number(params.get("year"));
    const sector = sectors.has(params.get("sector")) ? params.get("sector") : TOTAL_ID;
    return {
      region: regions.has(params.get("region")) ? params.get("region") : "2580",
      comparison: regions.has(params.get("compare")) ? params.get("compare") : "1280",
      sector,
      year: data.years.includes(year) ? year : data.years[data.years.length - 1],
      code: params.get("code"),
      metric: params.get("metric") === "margin" ? "margin" : "companies",
      showComparison: params.get("chartCompare") === "1",
      publication: ["published", "all", "missing"].includes(params.get("rows")) ? params.get("rows") : "published",
      search: (params.get("q") || "").slice(0, 200)
    };
  }
  function addOption(select, value, label) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    select.append(option);
  }
  function populateControls() {
    const options = [...regions.values()].sort((a, b) => {
      const priority = { "2580": 0, "2582": 1, "1280": 2, "25": 3, "00": 4 };
      return (priority[a.id] ?? 9) - (priority[b.id] ?? 9) || a.name.localeCompare(b.name, "sv");
    });
    for (const id of ["region-select", "comparison-select"]) {
      el(id).replaceChildren();
      for (const region of options) addOption(el(id), region.id, region.name);
    }
    el("sector-select").replaceChildren();
    addOption(el("sector-select"), TOTAL_ID, "Alla 16 delbranscher");
    for (const sector of sectors.values()) addOption(el("sector-select"), sector.id, sector.label);
    el("year-select").replaceChildren();
    for (const year of [...data.years].reverse()) addOption(el("year-select"), year, year);
  }
  function syncControls() {
    el("region-select").value = state.region;
    el("comparison-select").value = state.comparison;
    el("sector-select").value = state.sector;
    el("year-select").value = state.year;
    el("publication-select").value = state.publication;
    el("code-search").value = state.search;
    el("metric-select").value = state.metric;
    el("show-comparison").checked = state.showComparison;
    el("show-comparison").disabled = state.region === state.comparison;
    el("all-sectors-button").disabled = state.sector === TOTAL_ID;
    el("detail-code-select").replaceChildren();
    for (const code of [...selectedCodes()].sort()) addOption(el("detail-code-select"), code, codeTitle(code));
    el("detail-code-select").value = state.code;
  }
  function updateUrl() {
    try {
      const url = new URL(location.href);
      url.search = "";
      for (const [key, value] of [["region", state.region], ["compare", state.comparison], ["sector", state.sector], ["year", state.year], ["code", state.code]]) url.searchParams.set(key, value);
      if (state.metric !== "companies") url.searchParams.set("metric", state.metric);
      if (state.showComparison) url.searchParams.set("chartCompare", "1");
      if (state.publication !== "published") url.searchParams.set("rows", state.publication);
      if (state.search) url.searchParams.set("q", state.search);
      history.replaceState(null, "", url);
    } catch { /* En lokal förhandsvisning kan sakna stöd för History API. */ }
  }
  function sourceInfo() {
    setText("source-updated", "Företagsdata " + data.years[0] + "–" + data.years[data.years.length - 1] + " · SNI 2007");
    safeLink("source-table-link", data.source.url, TABLE_URL);
    safeLink("source-national-link", data.sources?.find((source) => source.table === "BNTT01")?.url, NATIONAL_URL);
    safeLink("source-report-link", classification.source.reportUrl, REPORT_URL);
    safeLink("source-workbook-link", classification.source.workbookUrl, WORKBOOK_URL);
    setText("method-source-dates", "SCB:s tabeller uppdaterade: " + dateLabel(data.source.updated) + ". Hämtade för denna bearbetning: " + dateLabel(data.source.fetchedAt) + ". Malmörapportens kodbilaga granskad: " + dateLabel(classification.source.reviewDate) + ". Referensår " + data.years[0] + "–" + data.years[data.years.length - 1] + ".");
  }

  function setFraction(id, known, expected) {
    const node = el(id);
    node.replaceChildren(document.createTextNode(number(known)));
    node.append(makeNode("span", "number-unit", "/ " + number(expected)));
  }
  function renderOverview() {
    const regionName = regions.get(state.region).name;
    const comparisonName = regions.get(state.comparison).name;
    const codeIds = selectedCodes();
    const current = coverage(state.region, codeIds, state.year);
    const comparison = coverage(state.comparison, codeIds, state.year);
    const title = state.sector === TOTAL_ID ? "Alla 16 delbranscher" : sectors.get(state.sector).label;
    const sectorsCount = state.sector === TOTAL_ID ? sectors.size : 1;
    setText("overview-title", regionName + ", " + state.year);
    setText("overview-context", title + " · publiceringsläge");
    setFraction("kpi-coverage", current.knownCodes, current.expectedCodes);
    setText("kpi-coverage-detail", "SNI-koder med publicerat antal företag i " + regionName + ".");
    el("kpi-coverage-bar").style.width = current.knownCodes / current.expectedCodes * 100 + "%";
    setText("kpi-missing", number(current.expectedCodes - current.knownCodes));
    setText("kpi-missing-detail", "Saknat värde betyder inte att branschen saknar företag.");
    setText("kpi-sectors", number(sectorsCount));
    setText("kpi-sectors-detail", number(codeIds.length) + " baskoder inom den valda inventeringsramen.");
    setText("kpi-comparison-title", comparisonName + ": publicerade värden");
    setFraction("kpi-comparison", comparison.knownCodes, comparison.expectedCodes);
    setText("kpi-comparison-detail", "Samma kodurval och företagsdefinition. Täckningen kan skilja sig.");
    setText("quality-note", "Antalen ovan avser SNI-koder, inte företag. Kodtäckningen mäter inte hur stor andel av kultursektorn som är kartlagd. Skillnader i täckning ska inte tolkas som skillnader i sektorstorlek.");
    document.title = "Kultur och kreativa branscher – " + regionName + " " + state.year;
  }
  function coverageRow(known, expected, comparison = false) {
    const row = makeNode("span", "coverage-row");
    row.setAttribute("aria-hidden", "true");
    const track = makeNode("span", "coverage-track");
    const fill = makeNode("span", "coverage-fill" + (comparison ? " comparison" : ""));
    fill.style.width = known / expected * 100 + "%";
    track.append(fill);
    row.append(track, makeNode("span", "coverage-figure" + (comparison ? " comparison" : ""), known + "/" + expected));
    return row;
  }
  function renderSectors() {
    const localName = regions.get(state.region).name;
    const comparisonName = regions.get(state.comparison).name;
    const sameRegion = state.region === state.comparison;
    setText("breadth-region", localName);
    setText("breadth-comparison", comparisonName);
    el("breadth-comparison-legend").hidden = sameRegion;
    const container = el("sector-cards");
    container.replaceChildren();
    let index = 0;
    for (const sector of sectors.values()) {
      index++;
      const current = coverage(state.region, sector.codes, state.year);
      const comparison = coverage(state.comparison, sector.codes, state.year);
      const button = makeNode("button", "sector-card");
      button.type = "button";
      button.dataset.sector = sector.id;
      button.setAttribute("aria-pressed", String(state.sector === sector.id));
      button.setAttribute("aria-label", sector.label + ". " + sector.description + " " + localName + ": " + current.knownCodes + " av " + current.expectedCodes + " koder med publicerat antal. " + (sameRegion ? "" : comparisonName + ": " + comparison.knownCodes + " av " + comparison.expectedCodes + ". ") + "Välj delbranschen.");
      const heading = makeNode("span", "sector-card-heading");
      heading.append(makeNode("span", "sector-card-title", sector.label), makeNode("span", "sector-index", String(index).padStart(2, "0")));
      const coverageBox = makeNode("span", "sector-coverage");
      coverageBox.append(coverageRow(current.knownCodes, current.expectedCodes));
      if (!sameRegion) coverageBox.append(coverageRow(comparison.knownCodes, comparison.expectedCodes, true));
      button.append(heading, makeNode("span", "sector-card-description", sector.description), coverageBox, makeNode("span", "sector-coverage-caption", "Koder med publicerat antal · " + state.year));
      container.append(button);
    }
    setText("classification-summary", sectors.size + " delbranscher · " + codes.size + " baskoder i SNI 2007");
  }

  function matchesSearch(code) {
    if (!state.search.trim()) return true;
    const definition = codes.get(code);
    const haystack = normalized(code + " " + sniLabel(code) + " " + definition.label + " " + sectors.get(definition.sectorId).label);
    const terms = normalized(state.search.trim()).split(/\s+/);
    return terms.every((term) => haystack.includes(term) || (/^[0-9.]+$/.test(term) && code.includes(term.replace(/\./g, ""))));
  }
  function createTableRows() {
    return [...selectedCodes()].sort().filter((code) => {
      const published = Number.isSafeInteger(rowFor(state.region, code, state.year)?.companies);
      return matchesSearch(code) && (state.publication === "all" || (state.publication === "published" ? published : !published));
    }).map((code) => ({ code, definition: codes.get(code), row: rowFor(state.region, code, state.year), comparison: rowFor(state.comparison, code, state.year) }));
  }
  function tableHeader(text, detail) {
    const th = makeNode("th", "", text);
    th.scope = "col";
    if (detail) th.append(makeNode("span", "table-scope-label", detail));
    return th;
  }
  function valueCell(value, status, margin = false, local = false) {
    const td = makeNode("td", local ? "local-value" : "", margin ? percent(value) : number(value));
    td.title = statusDescription(status);
    if (!Number.isFinite(value)) td.setAttribute("aria-label", statusLabel(status) + ". " + statusDescription(status));
    return td;
  }
  function renderTable() {
    tableRows = createTableRows();
    const maxPage = Math.max(0, Math.ceil(tableRows.length / PAGE_SIZE) - 1);
    tablePage = Math.min(maxPage, Math.max(0, tablePage));
    const localName = regions.get(state.region).name;
    const comparisonName = regions.get(state.comparison).name;
    const headingRow = document.createElement("tr");
    headingRow.append(tableHeader("SNI-kod och verksamhet"), tableHeader(localName, "Företag i underlaget"), tableHeader(comparisonName, "Företag i underlaget"), tableHeader(localName, "Rörelsemarginal, median"), tableHeader(comparisonName, "Rörelsemarginal, median"), tableHeader("Publicering", localName));
    el("table-head").replaceChildren(headingRow);
    setText("table-caption", "Publicerade företagsvärden efter SNI 2007, " + localName + " och " + comparisonName + ", " + state.year);
    const allCount = selectedCodes().length;
    const publicationText = { published: "Visar koder med publicerat antal i valt område.", all: "Visar alla koder i urvalet, även där uppgifter saknas.", missing: "Visar koder utan publicerat antal i valt område." }[state.publication];
    setText("table-description", state.year + " · " + allCount + " koder i " + (state.sector === TOTAL_ID ? "hela branschramen" : sectors.get(state.sector).label) + ". " + publicationText + " Välj en rad för att följa just den SNI-koden över tid.");
    const body = el("table-body");
    body.replaceChildren();
    const start = tablePage * PAGE_SIZE;
    for (const item of tableRows.slice(start, start + PAGE_SIZE)) {
      const tr = document.createElement("tr");
      if (item.code === state.code) tr.className = "highlight";
      const th = document.createElement("th");
      th.scope = "row";
      const button = makeNode("button", "table-code-button");
      button.type = "button";
      button.dataset.code = item.code;
      button.setAttribute("aria-label", "Visa tidsserie för " + codeTitle(item.code));
      button.append(makeNode("span", "code-prefix", sniLabel(item.code)), document.createTextNode(item.definition.label));
      th.append(button, makeNode("span", "code-sector", sectors.get(item.definition.sectorId).label));
      const status = item.row?.status;
      const statusCell = document.createElement("td");
      const badge = makeNode("span", "publication-badge " + (status === "published" ? "published" : "unavailable"), statusLabel(status));
      badge.title = statusDescription(status);
      statusCell.append(badge);
      tr.append(th, valueCell(item.row?.companies, status, false, true), valueCell(item.comparison?.companies, item.comparison?.status), valueCell(item.row?.operatingMarginMedian, item.row?.operatingMarginStatus, true, true), valueCell(item.comparison?.operatingMarginMedian, item.comparison?.operatingMarginStatus, true), statusCell);
      body.append(tr);
    }
    if (!tableRows.length) {
      const tr = document.createElement("tr");
      const td = makeNode("td", "table-empty", state.publication === "published" ? "Inga publicerade antalsvärden matchar urvalet. Välj Alla koder i urvalet för att se branschramen och de saknade uppgifterna." : "Inga koder matchar sökningen och urvalet.");
      td.colSpan = 6;
      tr.append(td);
      body.append(tr);
    }
    const end = Math.min(start + PAGE_SIZE, tableRows.length);
    setText("pagination-label", tableRows.length ? "Visar " + (start + 1) + "–" + end + " av " + tableRows.length + " kodrader" : "Inga kodrader att visa");
    el("previous-page").disabled = tablePage === 0;
    el("next-page").disabled = tablePage >= maxPage;
    el("csv-button").disabled = !tableRows.length;
    el("csv-button").title = "Hämta alla " + tableRows.length + " kodrader i det aktuella tabellurvalet";
  }

  function axisBounds(values) {
    const minimum = state.metric === "margin" ? Math.min(0, ...values) : 0;
    const maximum = Math.max(0, ...values);
    const span = Math.max(1, maximum - minimum);
    const desiredStep = span / 5;
    const magnitude = 10 ** Math.floor(Math.log10(desiredStep));
    const fraction = desiredStep / magnitude;
    let step = (fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10) * magnitude;
    if (state.metric === "companies") step = Math.max(1, step);
    else step = Math.max(.1, step);
    const low = Math.floor(minimum / step) * step;
    const high = Math.max(low + step, Math.ceil(maximum / step) * step);
    return { low, high, step };
  }
  function renderTrend() {
    const code = codes.get(state.code);
    const regionName = regions.get(state.region).name;
    const comparisonName = regions.get(state.comparison).name;
    const comparing = state.showComparison && state.region !== state.comparison;
    const rows = data.years.map((year) => ({ year, row: rowFor(state.region, state.code, year), comparison: rowFor(state.comparison, state.code, year) }));
    const values = rows.flatMap((item) => comparing ? [metricValue(item.row), metricValue(item.comparison)] : [metricValue(item.row)]).filter(Number.isFinite);
    const stage = el("trend-stage");
    const svg = el("trend-chart");
    const width = Math.max(280, Math.round(stage.clientWidth));
    const height = width < 500 ? 270 : 310;
    const axis = axisBounds(values);
    const bounds = { left: 62, right: width - 18, top: 28, bottom: height - 38 };
    const x = (index) => rows.length <= 1 ? (bounds.left + bounds.right) / 2 : bounds.left + index / (rows.length - 1) * (bounds.right - bounds.left);
    const y = (value) => bounds.bottom - (value - axis.low) / (axis.high - axis.low) * (bounds.bottom - bounds.top);
    svg.replaceChildren();
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.setAttribute("width", width);
    svg.setAttribute("height", height);
    svg.append(svgNode("title", { id: "trend-svg-title" }, codeTitle(state.code) + ". " + metricLabel()));
    svg.append(svgNode("desc", { id: "trend-svg-description" }, regionName + (comparing ? " och " + comparisonName : "") + ". " + metricLabel() + ", " + data.years[0] + "–" + data.years[data.years.length - 1] + ". Endast publicerade värden för denna SNI-kod. Linjen bryts där uppgifter saknas. Inte en serie för hela kultursektorn."));
    svg.append(svgNode("text", { x: bounds.left, y: 14, class: "chart-axis-title" }, state.metric === "margin" ? "Rörelsemarginal, median (%)" : "Företag i SCB:s underlag"));
    for (let tick = axis.low; tick <= axis.high + axis.step / 1000; tick += axis.step) {
      const cleaned = Math.abs(tick) < 1e-8 ? 0 : tick;
      svg.append(svgNode("line", { x1: bounds.left, x2: bounds.right, y1: y(cleaned), y2: y(cleaned), class: cleaned === 0 ? "chart-zero" : "chart-grid" }));
      svg.append(svgNode("text", { x: bounds.left - 10, y: y(cleaned) + 3.5, "text-anchor": "end", class: "chart-axis-label" }, axisFormat.format(cleaned)));
    }
    const labelInterval = Math.max(1, Math.ceil(rows.length / Math.max(2, Math.floor(width / 72))));
    for (let index = 0; index < rows.length; index++) {
      if (index % labelInterval === 0 || index === rows.length - 1) svg.append(svgNode("text", { x: x(index), y: height - 14, "text-anchor": "middle", class: "chart-axis-label" }, rows[index].year));
    }
    function addSeries(key, color) {
      let path = "";
      let connected = false;
      for (let index = 0; index < rows.length; index++) {
        const value = metricValue(rows[index][key]);
        if (!Number.isFinite(value)) { connected = false; continue; }
        path += (connected ? " L" : " M") + x(index).toFixed(2) + " " + y(value).toFixed(2);
        connected = true;
      }
      if (path) svg.append(svgNode("path", { d: path, stroke: color, class: "chart-line" }));
      for (let index = 0; index < rows.length; index++) {
        const value = metricValue(rows[index][key]);
        if (!Number.isFinite(value)) continue;
        svg.append(svgNode("circle", { cx: x(index), cy: y(value), r: rows[index].year === state.year ? 4.7 : 3.2, fill: rows[index].year === state.year ? color : "white", stroke: color, class: "chart-dot" }));
      }
    }
    if (comparing) addSeries("comparison", COMPARISON_COLOR);
    addSeries("row", LOCAL_COLOR);
    const cursor = svgNode("line", { x1: 0, x2: 0, y1: bounds.top, y2: bounds.bottom, class: "chart-cursor", visibility: "hidden" });
    svg.append(cursor);
    chartState = { rows, width, bounds, x, cursor, comparing };
    el("trend-tooltip").hidden = true;
    el("trend-empty").hidden = values.length > 0;
    setText("detail-subtitle", codeTitle(state.code) + " · " + sectors.get(code.sectorId).label);
    setText("trend-region", regionName);
    setText("trend-comparison", comparisonName);
    el("trend-comparison-legend").hidden = !comparing;
    const current = rowFor(state.region, state.code, state.year);
    const currentValue = metricValue(current);
    setText("trend-current", state.year + ": " + (Number.isFinite(currentValue) ? metricFormatted(currentValue) + (state.metric === "companies" ? " företag i underlaget" : "") : statusLabel(metricStatus(current))));
    setText("trend-footnote-code", "SNI 2007 · " + sniLabel(state.code));
    setText("trend-footnote-unit", metricLabel());
    el("code-review-note").hidden = !code.reviewNote;
    setText("code-review-note", code.reviewNote ? "Avgränsning: " + code.reviewNote : "");
    if (document.activeElement === stage) {
      let index = rows.findIndex((row) => row.year === hoveredYear);
      if (index < 0) index = rows.findIndex((row) => row.year === state.year);
      showTrendYear(index);
    }
  }
  function showTrendYear(index) {
    if (!chartState?.rows.length) return;
    index = Math.max(0, Math.min(chartState.rows.length - 1, index));
    const item = chartState.rows[index];
    const tooltip = el("trend-tooltip");
    tooltip.replaceChildren(makeNode("div", "tooltip-year", String(item.year)));
    const descriptions = [];
    function addRow(regionId, row, comparison) {
      const line = makeNode("div", "tooltip-row " + (comparison ? "comparison" : "local"));
      const name = regions.get(regionId).name;
      const value = metricValue(row);
      const formatted = Number.isFinite(value) ? metricFormatted(value) : "Ej publicerat";
      const valueElement = makeNode("strong", "", formatted);
      valueElement.title = statusDescription(metricStatus(row));
      line.append(makeNode("span", "", name), valueElement);
      tooltip.append(line);
      descriptions.push(name + ": " + formatted);
    }
    addRow(state.region, item.row, false);
    if (chartState.comparing) addRow(state.comparison, item.comparison, true);
    tooltip.append(makeNode("p", "tooltip-detail", metricLabel() + ". SNI " + sniLabel(state.code) + "."));
    tooltip.hidden = false;
    const position = chartState.x(index);
    const stage = el("trend-stage");
    const actualPosition = position / chartState.width * stage.clientWidth;
    tooltip.style.left = Math.max(3, Math.min(actualPosition + 10, stage.clientWidth - tooltip.offsetWidth - 4)) + "px";
    chartState.cursor.setAttribute("x1", position);
    chartState.cursor.setAttribute("x2", position);
    chartState.cursor.setAttribute("visibility", "visible");
    if (hoveredYear !== item.year) {
      hoveredYear = item.year;
      setText("trend-readout", item.year + ". " + metricLabel() + ", SNI " + sniLabel(state.code) + ". " + descriptions.join(". "));
    }
  }
  function hideTrendTooltip() {
    el("trend-tooltip").hidden = true;
    chartState?.cursor.setAttribute("visibility", "hidden");
  }

  function csvCell(value) {
    const text = value === null || value === undefined ? "" : String(value);
    return /[;"\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
  }
  function csvDecimal(value) { return Number.isFinite(value) ? String(value).replace(".", ",") : ""; }
  function downloadCsv(filename, header, rows) {
    const text = "\uFEFF" + [header, ...rows].map((row) => row.map(csvCell).join(";")).join("\r\n") + "\r\n";
    const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function exportRows(items, filename) {
    const localSource = sourceFor(state.region);
    const comparisonSource = sourceFor(state.comparison);
    const header = ["Område", "Områdeskod", "Jämförelseområde", "Jämförelseområdeskod", "År", "SNI-version", "SNI-kod", "Verksamhet", "Delbransch", "Företag i SCB:s underlag", "Antal publiceringsstatus", "Rörelsemarginal median (%)", "Rörelsemarginal publiceringsstatus", "Jämförelse företag i SCB:s underlag", "Jämförelse antal publiceringsstatus", "Jämförelse rörelsemarginal median (%)", "Jämförelse rörelsemarginal publiceringsstatus", "Population", "Källa", "Jämförelsekälla", "Källa uppdaterad", "Avgränsningsanmärkning"];
    const rows = items.map((item) => {
      const code = codes.get(item.code);
      const row = rowFor(state.region, item.code, item.year);
      const comparison = rowFor(state.comparison, item.code, item.year);
      return [regions.get(state.region).name, state.region, regions.get(state.comparison).name, state.comparison, item.year, "SNI 2007", item.code, code.label, sectors.get(code.sectorId).label, row?.companies, row?.status || "", csvDecimal(row?.operatingMarginMedian), row?.operatingMarginStatus || "", comparison?.companies, comparison?.status || "", csvDecimal(comparison?.operatingMarginMedian), comparison?.operatingMarginStatus || "", data.source.population, localSource.url, comparisonSource.url, localSource.updated, code.reviewNote || ""];
    });
    downloadCsv(filename, header, rows);
    setText("selection-message", "CSV-filen innehåller " + rows.length + " rader. Saknade värden är tomma, och publiceringsstatus samt företagsavgränsning följer med.");
  }
  function exportTable() {
    if (!tableRows.length) return;
    exportRows(tableRows.map((item) => ({ code: item.code, year: state.year })), "kultur_SNI2007_" + state.region + "_" + state.year + ".csv");
  }
  function exportSeries() {
    exportRows(data.years.map((year) => ({ code: state.code, year })), "kultur_SNI2007_" + state.region + "_" + state.code + "_" + data.years[0] + "_" + data.years[data.years.length - 1] + ".csv");
  }
  function exportClassification() {
    const header = ["SNI-version", "SNI-kod", "Verksamhet", "Delbransch", "Ingår i baskoderna", "Granskningsanmärkning", "Källrad i Excel", "Källa"];
    const rows = [...codes.values()].map((code) => ["SNI 2007", code.code, code.label, sectors.get(code.sectorId).label, "Ja", code.reviewNote || "", code.sourceRow, classification.source.workbookUrl]);
    for (const code of classification.additionalReviewCodes || []) rows.push(["SNI 2007", code.code, code.label, sectors.get(code.sectorId)?.label || "", "Nej – kräver lokal företagsgranskning", code.reviewNote || "", code.sourceRow, classification.source.workbookUrl]);
    downloadCsv("kultur_inventeringsram_SNI2007.csv", header, rows);
    setText("selection-message", "SNI-listan innehåller de 93 baskoderna samt Malmös separata granskningskod, tydligt markerad som exkluderad.");
  }

  function render(options = {}) {
    if (options.resetPage !== false) tablePage = 0;
    state.code = preferredCode(selectedCodes(), state.code);
    hoveredYear = null;
    hideTrendTooltip();
    setText("selection-message", "");
    syncControls();
    renderOverview();
    renderSectors();
    renderTable();
    renderTrend();
    updateUrl();
  }
  function selectSector(id, focusCard = false) {
    state.sector = id;
    state.search = "";
    render();
    if (focusCard) el("sector-cards").querySelector('button[data-sector="' + CSS.escape(id) + '"]')?.focus({ preventScroll: true });
    setText("selection-message", id === TOTAL_ID ? "Alla 16 delbranscher visas." : "Urvalet är nu " + sectors.get(id).label + ". Tabellen och tidsdiagrammets kodval har uppdaterats.");
  }
  function selectCode(code) {
    state.code = code;
    hoveredYear = null;
    el("detail-code-select").value = state.code;
    renderTable();
    renderTrend();
    updateUrl();
    setText("selection-message", "Tidsdiagrammet visar nu " + codeTitle(code) + ".");
  }
  function bindEvents() {
    if (bound) return;
    bound = true;
    el("filters").addEventListener("submit", (event) => event.preventDefault());
    for (const [id, key] of [["region-select", "region"], ["comparison-select", "comparison"]]) {
      el(id).addEventListener("change", () => { state[key] = el(id).value; render(); });
    }
    el("sector-select").addEventListener("change", () => selectSector(el("sector-select").value));
    el("year-select").addEventListener("change", () => { state.year = Number(el("year-select").value); render(); });
    el("all-sectors-button").addEventListener("click", () => selectSector(TOTAL_ID));
    el("sector-cards").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-sector]");
      if (!button) return;
      selectSector(button.dataset.sector, document.activeElement === button);
    });
    el("publication-select").addEventListener("change", () => { state.publication = el("publication-select").value; tablePage = 0; renderTable(); updateUrl(); });
    el("code-search").addEventListener("input", () => { state.search = el("code-search").value.slice(0, 200); tablePage = 0; renderTable(); updateUrl(); });
    el("table-body").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-code]");
      if (!button) return;
      const code = button.dataset.code;
      const focused = document.activeElement === button;
      selectCode(code);
      if (focused) el("table-body").querySelector('button[data-code="' + CSS.escape(code) + '"]')?.focus({ preventScroll: true });
    });
    el("detail-code-select").addEventListener("change", () => selectCode(el("detail-code-select").value));
    el("metric-select").addEventListener("change", () => { state.metric = el("metric-select").value; hoveredYear = null; renderTrend(); updateUrl(); });
    el("show-comparison").addEventListener("change", () => { state.showComparison = el("show-comparison").checked; hoveredYear = null; renderTrend(); updateUrl(); });
    el("previous-page").addEventListener("click", () => { tablePage--; renderTable(); });
    el("next-page").addEventListener("click", () => { tablePage++; renderTable(); });
    el("csv-button").addEventListener("click", exportTable);
    el("series-csv-button").addEventListener("click", exportSeries);
    el("classification-csv-button").addEventListener("click", exportClassification);
    el("share-button").addEventListener("click", async () => {
      updateUrl();
      try { await navigator.clipboard.writeText(location.href); setText("selection-message", "Länken till området, delbranschen och den valda SNI-koden har kopierats."); }
      catch { setText("selection-message", "Urvalet finns i webbadressen. Kopiera adressen från webbläsaren för att dela det."); }
    });
    const stage = el("trend-stage");
    stage.addEventListener("pointermove", (event) => {
      if (!chartState) return;
      const rect = el("trend-chart").getBoundingClientRect();
      const px = (event.clientX - rect.left) / rect.width * chartState.width;
      const fraction = (px - chartState.bounds.left) / (chartState.bounds.right - chartState.bounds.left);
      showTrendYear(Math.round(fraction * (chartState.rows.length - 1)));
    });
    stage.addEventListener("pointerleave", () => { if (document.activeElement !== stage) hideTrendTooltip(); });
    stage.addEventListener("focus", () => { if (chartState) showTrendYear(chartState.rows.findIndex((item) => item.year === state.year)); });
    stage.addEventListener("blur", hideTrendTooltip);
    stage.addEventListener("keydown", (event) => {
      if (!chartState || !["ArrowLeft", "ArrowRight", "Home", "End", "Escape"].includes(event.key)) return;
      event.preventDefault();
      if (event.key === "Escape") { hideTrendTooltip(); return; }
      let index = chartState.rows.findIndex((item) => item.year === hoveredYear);
      if (index < 0) index = chartState.rows.length - 1;
      if (event.key === "ArrowLeft") index--;
      if (event.key === "ArrowRight") index++;
      if (event.key === "Home") index = 0;
      if (event.key === "End") index = chartState.rows.length - 1;
      showTrendYear(index);
    });
    document.querySelectorAll('a[href="#metod"]').forEach((link) => link.addEventListener("click", () => { el("method-details").open = true; }));
    if ("ResizeObserver" in window) {
      let lastWidth = stage.clientWidth;
      resizeObserver = new ResizeObserver(() => {
        const width = stage.clientWidth;
        if (!data || width < 50 || Math.abs(width - lastWidth) < 2) return;
        lastWidth = width;
        cancelAnimationFrame(resizeFrame);
        resizeFrame = requestAnimationFrame(renderTrend);
      });
      resizeObserver.observe(stage);
    } else {
      window.addEventListener("resize", () => { cancelAnimationFrame(resizeFrame); resizeFrame = requestAnimationFrame(renderTrend); });
    }
  }

  async function load() {
    el("loading").hidden = false;
    el("error-panel").hidden = true;
    el("dashboard").hidden = true;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 25000);
    try {
      const [payload, definition] = await Promise.all(["data/culture.json", "data/culture_classification.json"].map(async (url) => {
        const response = await fetch(url, { cache: "no-cache", signal: controller.signal });
        if (!response.ok) throw new Error("En underlagsfil kunde inte hämtas (HTTP " + response.status + ").");
        return response.json();
      }));
      data = validateAndIndex(payload, definition);
      classification = definition;
      state = initialState();
      state.code = preferredCode(selectedCodes(), state.code);
      populateControls();
      sourceInfo();
      el("dashboard").hidden = false;
      el("loading").hidden = true;
      bindEvents();
      render();
      if (location.hash === "#metod") el("method-details").open = true;
    } catch (error) {
      el("dashboard").hidden = true;
      el("loading").hidden = true;
      el("error-panel").hidden = false;
      const message = error.name === "AbortError" ? "Det tog för lång tid att hämta underlaget. Kontrollera anslutningen och försök igen." : error instanceof SyntaxError ? "En underlagsfil kunde inte tolkas. Försök igen senare." : error.message;
      setText("error-message", message || "Ett oväntat fel uppstod. Försök igen.");
      setText("source-updated", "Underlag inte inläst");
    } finally { clearTimeout(timer); }
  }
  el("retry-button").addEventListener("click", load);
  load();
})();
