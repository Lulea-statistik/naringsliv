/* Eurostats publicerade treårsöverlevnad. Antal och procentsatser hålls separata. */
(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const TOTAL_ID = "B-S_X_O_S94";
  const RATE_INDICATOR = "ENT_SRVLR_BRTH_Y3_PC";
  const COUNT_INDICATOR = "ENT_SRVL_Y3_NR";
  const TABLE_URL = "https://ec.europa.eu/eurostat/databrowser/view/bd_hgnace_r/default/table?lang=en";
  const METADATA_URL = "https://ec.europa.eu/eurostat/cache/metadata/en/bd_sims.htm";
  const PAGE_SIZE = 10;
  const LOCAL_COLOR = "#175bb2";
  const INDUSTRY_CODES = { "B-E": "B–E", K_L: "K–L", M_N: "M–N", P_Q: "P–Q", R_S_X_S94: "R–S exkl. S94" };
  const FLAGS = {
    b: "tidsseriebrott", c: "sekretessbelagd", d: "avvikande definition",
    e: "skattat värde", f: "prognos", p: "preliminärt", r: "reviderat",
    u: "låg tillförlitlighet", n: "inte statistiskt signifikant", z: "ej tillämpligt"
  };
  const integerFormat = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 0 });
  const decimalFormat = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const signedFormat = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: "exceptZero" });
  const dateFormat = new Intl.DateTimeFormat("sv-SE", { year: "numeric", month: "long", day: "numeric", timeZone: "Europe/Stockholm" });
  const el = (id) => document.getElementById(id);

  let data;
  let state;
  let regions = new Map();
  let industries = new Map();
  let observations = new Map();
  let rateYears = [];
  let tableMode = "industries";
  let tablePage = 0;
  let tableRows = [];
  let chartState;
  let hoveredYear = null;
  let bound = false;
  let resizeObserver;
  let resizeFrame = 0;

  function number(value) { return Number.isFinite(value) ? integerFormat.format(value) : "—"; }
  function percent(value) { return Number.isFinite(value) ? decimalFormat.format(value) + " %" : "—"; }
  function points(value) { return Number.isFinite(value) ? signedFormat.format(Math.abs(value) < 0.0000001 ? 0 : value) : "—"; }
  function rowFor(region, industry, year) { return observations.get(region)?.get(industry)?.get(year) ?? null; }
  function difference(a, b) { return Number.isFinite(a?.rate) && Number.isFinite(b?.rate) ? a.rate - b.rate : null; }
  function setText(id, value) { el(id).textContent = value; }
  function dateLabel(raw) {
    if (!raw) return "uppgift saknas";
    const date = new Date(raw);
    return Number.isNaN(date.getTime()) ? "uppgift saknas" : dateFormat.format(date);
  }
  function statusText(raw) {
    if (!raw?.trim()) return "";
    return raw.trim().split(/\s+/).map((code) => FLAGS[code] || data.statusLabels?.[code] || ("källflagga " + code)).join(", ");
  }
  function statusSummary(row) {
    if (!row) return "";
    const values = [];
    if (row.rateStatus) values.push("Överlevnadsgrad: " + statusText(row.rateStatus));
    if (row.countStatus) values.push("Antal: " + statusText(row.countStatus));
    return values.join(". ");
  }
  function appendFlag(target, raw) {
    if (!raw) return;
    const span = document.createElement("span");
    span.className = "source-status";
    span.textContent = raw;
    span.title = statusText(raw);
    span.setAttribute("aria-label", "Källflagga: " + statusText(raw));
    target.append(span);
  }
  function setNumber(id, text, unit) {
    const target = el(id);
    target.replaceChildren(document.createTextNode(text));
    if (unit && text !== "—") {
      const span = document.createElement("span");
      span.className = "number-unit";
      span.textContent = unit;
      target.append(span);
    }
  }
  function svgNode(name, attributes = {}, text) {
    const node = document.createElementNS(SVG_NS, name);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function safeLink(id, url, fallback) {
    try {
      const parsed = new URL(url || fallback);
      el(id).href = parsed.protocol === "https:" ? parsed.href : fallback;
    } catch { el(id).href = fallback; }
  }

  function validateAndIndex(payload) {
    if (payload?.schemaVersion !== 1 || !Array.isArray(payload.years) || !payload.years.length || !Array.isArray(payload.regions) || !Array.isArray(payload.industries) || !payload.series) {
      throw new Error("Datapaketets format kunde inte läsas.");
    }
    if (payload.source?.rateIndicator !== RATE_INDICATOR || payload.source?.countIndicator !== COUNT_INDICATOR) {
      throw new Error("Datapaketet innehåller inte de förväntade överlevnadsmåtten.");
    }
    if (payload.years.some((year, index) => !Number.isInteger(year) || year < 2022 || year > 2200 || (index > 0 && year <= payload.years[index - 1]))) {
      throw new Error("Datapaketets uppföljningsår är ogiltiga.");
    }
    regions = new Map();
    industries = new Map();
    observations = new Map();
    for (const region of payload.regions) {
      if (typeof region.id !== "string" || typeof region.name !== "string" || regions.has(region.id)) throw new Error("Områdesindelningen är ogiltig.");
      regions.set(region.id, region);
    }
    for (const industry of payload.industries) {
      if (typeof industry.id !== "string" || typeof industry.label !== "string" || typeof industry.isTotal !== "boolean" || industries.has(industry.id)) throw new Error("Branschindelningen är ogiltig.");
      industries.set(industry.id, industry);
    }
    if (!regions.has("SE") || !regions.has("SE332") || !industries.get(TOTAL_ID)?.isTotal || payload.industries.filter((item) => item.isTotal).length !== 1 || payload.industries.filter((item) => !item.isTotal).length !== 10) {
      throw new Error("Datapaketet saknar ett förväntat område eller en branschgrupp.");
    }
    for (const region of payload.regions) {
      const byIndustry = new Map();
      for (const industry of payload.industries) {
        const rows = payload.series[region.id]?.[industry.id] ?? [];
        if (!Array.isArray(rows)) throw new Error("En tidsserie i datapaketet är ogiltig.");
        const byYear = new Map();
        for (const row of rows) {
          if (!row || !payload.years.includes(row.year) || row.cohortYear !== row.year - 3 || byYear.has(row.year) ||
              (row.rate !== null && (!Number.isFinite(row.rate) || row.rate < 0 || row.rate > 100)) ||
              (row.survivors !== null && (!Number.isSafeInteger(row.survivors) || row.survivors < 0)) ||
              typeof row.rateStatus !== "string" || typeof row.countStatus !== "string") {
            throw new Error("En observation har ett ogiltigt år, värde eller källstatus.");
          }
          byYear.set(row.year, row);
        }
        byIndustry.set(industry.id, byYear);
      }
      observations.set(region.id, byIndustry);
    }
    rateYears = payload.years.filter((year) => payload.regions.some((region) => region.id !== "SE" && payload.industries.some((industry) => Number.isFinite(rowFor(region.id, industry.id, year)?.rate))));
    if (!rateYears.length) throw new Error("Datapaketet saknar publicerade överlevnadsgrader för länen.");
    if (payload.rateYears && JSON.stringify(payload.rateYears) !== JSON.stringify(rateYears)) throw new Error("Datapaketets årstäckning för överlevnadsgrad överensstämmer inte med värdena.");
    return payload;
  }

  function initialState() {
    const params = new URLSearchParams(location.search);
    const year = Number(params.get("year"));
    tableMode = params.get("table") === "years" ? "years" : "industries";
    return {
      region: regions.has(params.get("region")) ? params.get("region") : "SE332",
      comparison: regions.has(params.get("compare")) ? params.get("compare") : "SE",
      industry: industries.has(params.get("industry")) ? params.get("industry") : TOTAL_ID,
      year: rateYears.includes(year) ? year : rateYears[rateYears.length - 1],
      sort: ["code", "rate", "gap"].includes(params.get("sort")) ? params.get("sort") : "code"
    };
  }
  function addOption(select, value, label) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    select.append(option);
  }
  function populateControls() {
    const regionOptions = [...data.regions].sort((a, b) => a.id === "SE" ? -1 : b.id === "SE" ? 1 : a.name.localeCompare(b.name, "sv"));
    for (const id of ["region-select", "comparison-select"]) {
      el(id).replaceChildren();
      for (const region of regionOptions) addOption(el(id), region.id, region.name);
    }
    el("industry-select").replaceChildren();
    for (const industry of data.industries) addOption(el("industry-select"), industry.id, industry.isTotal ? "Totalt – samtliga ingående branscher" : industry.label);
    el("year-select").replaceChildren();
    for (const year of [...rateYears].reverse()) addOption(el("year-select"), year, year);
  }
  function syncControls() {
    el("region-select").value = state.region;
    el("comparison-select").value = state.comparison;
    el("industry-select").value = state.industry;
    el("year-select").value = state.year;
    el("industry-sort").value = state.sort;
  }
  function updateUrl() {
    try {
      const url = new URL(location.href);
      url.search = "";
      url.searchParams.set("region", state.region);
      url.searchParams.set("compare", state.comparison);
      url.searchParams.set("industry", state.industry);
      url.searchParams.set("year", state.year);
      if (state.sort !== "code") url.searchParams.set("sort", state.sort);
      if (tableMode !== "industries") url.searchParams.set("table", tableMode);
      history.replaceState(null, "", url);
    } catch { /* En lokal förhandsvisning kan sakna stöd för History API. */ }
  }
  function sourceInfo() {
    setText("source-updated", "Källa uppdaterad " + dateLabel(data.source.updated));
    safeLink("source-table-link", data.source.tableUrl, TABLE_URL);
    safeLink("source-metadata-link", data.source.metadataUrl, METADATA_URL);
    setText("method-source-dates", "Källa uppdaterad: " + dateLabel(data.source.updated) + ". Hämtad för denna bearbetning: " + dateLabel(data.source.fetchedAt) + ". Publicerade överlevnadsgrader för uppföljningsår " + rateYears.join(", ") + ". Antal överlevande företag för " + data.years[0] + "–" + data.years[data.years.length - 1] + ".");
    setText("method-rate-coverage", "Publicerade överlevnadsgrader finns för uppföljningsår " + rateYears.join(", ") + ". Antal överlevande företag finns för " + data.years[0] + "–" + data.years[data.years.length - 1] + ". Årvalet innehåller endast år med procentsatser. Saknade procentsatser beräknas inte från någon annan källa. Saknade eller sekretessmarkerade uppgifter visas med streck, medan nollvärden behålls. Källflaggor följer respektive mått. Totalen är inte ett oviktat medel av branscherna.");
    setText("table-note", "Procenttal finns för " + rateYears.join(", ") + "; antal överlevande företag för " + data.years[0] + "–" + data.years[data.years.length - 1] + ". Ett streck betyder att uppgift saknas. Noll är ett redovisat nollvärde. Källflaggor följer med i CSV-exporten. Antal och procent är två separat publicerade mått.");
    const statusCodes = new Set();
    for (const region of observations.values()) for (const industry of region.values()) for (const row of industry.values()) {
      for (const raw of [row.rateStatus, row.countStatus]) if (raw) for (const code of raw.split(/\s+/)) statusCodes.add(code);
    }
    setText("method-flags", statusCodes.size ? "Källflaggor i datapaketet: " + [...statusCodes].sort().map((code) => code + " = " + statusText(code)).join("; ") + "." : "Datapaketets observationer saknar särskilda statusflaggor från Eurostat.");
  }

  function renderOverview() {
    const region = regions.get(state.region);
    const comparison = regions.get(state.comparison);
    const industry = industries.get(state.industry);
    const current = rowFor(state.region, state.industry, state.year);
    const benchmark = rowFor(state.comparison, state.industry, state.year);
    const cohort = state.year - 3;
    setText("overview-title", region.name + ", " + state.year);
    setText("overview-context", industry.isTotal ? "Totalt för ingående branscher" : industry.label);
    setText("cohort-start", cohort);
    setText("cohort-end", state.year);
    setText("year-help", "Företag som startade " + cohort);
    setNumber("kpi-rate", Number.isFinite(current?.rate) ? decimalFormat.format(current.rate) : "—", "%");
    el("kpi-rate-bar").style.width = (current?.rate ?? 0) + "%";
    setText("kpi-rate-detail", Number.isFinite(current?.rate) ? "Av företagen som startade " + cohort : "Överlevnadsgrad saknas för urvalet");
    appendFlag(el("kpi-rate-detail"), current?.rateStatus);
    setNumber("kpi-count", number(current?.survivors));
    setText("kpi-count-detail", Number.isFinite(current?.survivors) ? "Startade " + cohort + ", aktiva " + state.year : "Antal överlevande företag saknas");
    appendFlag(el("kpi-count-detail"), current?.countStatus);
    setText("kpi-gap-title", "Skillnad mot " + comparison.name);
    setNumber("kpi-gap", points(difference(current, benchmark)), "pp");
    setText("kpi-gap-detail", comparison.name + ": " + percent(benchmark?.rate));
    appendFlag(el("kpi-gap-detail"), benchmark?.rateStatus);
    setNumber("kpi-cohort", String(cohort));
    setText("kpi-cohort-detail", "Tre kalenderår till uppföljningen " + state.year);
    const flags = [];
    if (statusSummary(current)) flags.push(region.name + ": " + statusSummary(current) + ".");
    if (state.comparison !== state.region && statusSummary(benchmark)) flags.push(comparison.name + ": " + statusSummary(benchmark) + ".");
    setText("quality-note", flags.length ? flags.join(" ") : "Län och bransch vid företagens start. Överlevnadsgraden är Eurostats publicerade värde; totalen är inte ett medelvärde av branschernas andelar.");
    document.title = "Företagens överlevnad – " + region.name + " " + state.year;
  }

  function industryRows() {
    const rows = data.industries.filter((industry) => !industry.isTotal).map((industry, index) => ({
      industry, order: index, year: state.year,
      row: rowFor(state.region, industry.id, state.year),
      benchmark: rowFor(state.comparison, industry.id, state.year)
    }));
    rows.sort((a, b) => {
      const av = state.sort === "gap" ? difference(a.row, a.benchmark) : a.row?.rate;
      const bv = state.sort === "gap" ? difference(b.row, b.benchmark) : b.row?.rate;
      if (state.sort !== "code") {
        if (!Number.isFinite(av) && Number.isFinite(bv)) return 1;
        if (!Number.isFinite(bv) && Number.isFinite(av)) return -1;
        if (Number.isFinite(av) && Number.isFinite(bv) && av !== bv) return bv - av;
      }
      return a.order - b.order;
    });
    return rows;
  }
  function renderIndustries() {
    const regionName = regions.get(state.region).name;
    const comparisonName = regions.get(state.comparison).name;
    const sameRegion = state.region === state.comparison;
    setText("industry-subtitle", "Startår " + (state.year - 3) + " → uppföljning " + state.year + ". Andel aktiva efter tre år.");
    setText("industry-legend-region", regionName);
    setText("industry-legend-comparison", comparisonName);
    el("industry-comparison-legend").hidden = sameRegion;
    const container = el("industry-bars");
    container.replaceChildren();
    for (const item of industryRows()) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "industry-row";
      button.dataset.industry = item.industry.id;
      button.setAttribute("aria-pressed", String(item.industry.id === state.industry));
      const heading = document.createElement("span");
      heading.className = "industry-row-heading";
      const label = document.createElement("span");
      label.className = "industry-row-label";
      const code = document.createElement("span");
      code.className = "industry-row-code";
      code.textContent = INDUSTRY_CODES[item.industry.id] || item.industry.id;
      label.append(code, document.createTextNode(item.industry.shortLabel || item.industry.label));
      const value = document.createElement("span");
      value.className = "industry-row-rate";
      value.textContent = percent(item.row?.rate);
      appendFlag(value, item.row?.rateStatus);
      heading.append(label, value);
      const track = document.createElement("span");
      track.className = "industry-track";
      track.setAttribute("aria-hidden", "true");
      const fill = document.createElement("span");
      fill.className = "industry-fill";
      fill.style.width = (item.row?.rate ?? 0) + "%";
      fill.hidden = !Number.isFinite(item.row?.rate);
      const marker = document.createElement("span");
      marker.className = "industry-benchmark";
      marker.style.left = (item.benchmark?.rate ?? 0) + "%";
      marker.hidden = sameRegion || !Number.isFinite(item.benchmark?.rate);
      track.append(fill, marker);
      const meta = document.createElement("span");
      meta.className = "industry-row-meta";
      const count = document.createElement("span");
      count.textContent = number(item.row?.survivors) + " överlevande företag";
      appendFlag(count, item.row?.countStatus);
      const benchmark = document.createElement("span");
      benchmark.textContent = sameRegion ? "" : comparisonName + ": " + percent(item.benchmark?.rate);
      if (!sameRegion) appendFlag(benchmark, item.benchmark?.rateStatus);
      meta.append(count, benchmark);
      button.append(heading, track, meta);
      button.setAttribute("aria-label", item.industry.label + ". " + regionName + ": " + percent(item.row?.rate) + ". " + number(item.row?.survivors) + " överlevande företag. " + (sameRegion ? "" : comparisonName + ": " + percent(item.benchmark?.rate) + ". ") + statusSummary(item.row) + " Välj branschen.");
      button.title = item.industry.label + ". " + regionName + ": " + percent(item.row?.rate) + ". " + comparisonName + ": " + percent(item.benchmark?.rate) + ". " + statusSummary(item.row);
      container.append(button);
    }
  }

  function renderTrend() {
    const stage = el("trend-stage");
    const svg = el("trend-chart");
    const regionName = regions.get(state.region).name;
    const industry = industries.get(state.industry);
    const rows = data.years.map((year) => ({ year, row: rowFor(state.region, state.industry, year) }));
    const values = rows.map((row) => row.row?.survivors).filter(Number.isFinite);
    const width = Math.max(280, Math.round(stage.clientWidth));
    const height = width < 400 ? 270 : 300;
    const bounds = { left: 56, right: width - 18, top: 25, bottom: height - 38 };
    const largest = Math.max(1, ...values);
    const magnitude = Math.pow(10, Math.floor(Math.log10(largest / 5)));
    const fraction = largest / 5 / magnitude;
    const tickStep = Math.max(1, (fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10) * magnitude);
    const max = Math.max(tickStep, Math.ceil(largest / tickStep) * tickStep);
    const x = (index) => rows.length <= 1 ? (bounds.left + bounds.right) / 2 : bounds.left + index / (rows.length - 1) * (bounds.right - bounds.left);
    const y = (value) => bounds.bottom - value / max * (bounds.bottom - bounds.top);
    svg.replaceChildren();
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.setAttribute("width", width);
    svg.setAttribute("height", height);
    svg.append(svgNode("title", { id: "trend-svg-title" }, industry.label + ": antal företag som överlevt tre år"));
    svg.append(svgNode("desc", { id: "trend-svg-description" }, regionName + ". Antal överlevande företag, uppföljningsår " + data.years[0] + "–" + data.years[data.years.length - 1] + ". Varje punkt avser företag startade tre år tidigare. Skala 0–" + number(max) + " företag. Detta är antal, inte överlevnadsgrad. Värden finns i tabellen."));
    svg.append(svgNode("text", { x: bounds.left, y: 13, class: "chart-axis-title" }, "Antal företag"));
    for (let tick = 0; tick <= max + tickStep / 1000; tick += tickStep) {
      svg.append(svgNode("line", { x1: bounds.left, x2: bounds.right, y1: y(tick), y2: y(tick), class: "chart-grid" }));
      svg.append(svgNode("text", { x: bounds.left - 10, y: y(tick) + 3.5, "text-anchor": "end", class: "chart-axis-label" }, number(tick)));
    }
    const interval = Math.max(1, Math.ceil(rows.length / Math.max(2, Math.floor(width / 90))));
    for (let index = 0; index < rows.length; index++) {
      if (index % interval === 0 || index === rows.length - 1) svg.append(svgNode("text", { x: x(index), y: height - 14, "text-anchor": "middle", class: "chart-axis-label" }, rows[index].year));
    }
    function addSeries(key, color) {
      let path = "";
      let connected = false;
      for (let index = 0; index < rows.length; index++) {
        const value = rows[index][key]?.survivors;
        if (!Number.isFinite(value)) { connected = false; continue; }
        path += (connected ? " L" : " M") + x(index).toFixed(2) + " " + y(value).toFixed(2);
        connected = true;
      }
      if (path) svg.append(svgNode("path", { d: path, stroke: color, class: "chart-line" }));
      for (let index = 0; index < rows.length; index++) {
        const value = rows[index][key]?.survivors;
        if (!Number.isFinite(value)) continue;
        svg.append(svgNode("circle", { cx: x(index), cy: y(value), r: rows[index].year === state.year ? 5 : 3.5, fill: rows[index].year === state.year ? color : "white", stroke: color, class: "chart-dot" }));
      }
    }
    addSeries("row", LOCAL_COLOR);
    const cursor = svgNode("line", { x1: 0, x2: 0, y1: bounds.top, y2: bounds.bottom, class: "chart-cursor", visibility: "hidden" });
    svg.append(cursor);
    chartState = { rows, width, bounds, x, cursor };
    el("trend-tooltip").hidden = true;
    el("trend-empty").hidden = values.length > 0;
    setText("trend-subtitle", (industry.isTotal ? "Totalt för ingående branscher" : industry.label) + " · antal överlevare " + data.years[0] + "–" + data.years[data.years.length - 1]);
    setText("trend-legend-region", regionName);
    setText("cohort-explanation-text", "Punkten " + state.year + " visar antalet företag som startade " + (state.year - 3) + " och var aktiva tre år senare. Övriga punkter följer andra startår. Fler överlevare kan bero på fler företagsstarter och betyder inte automatiskt högre överlevnadsgrad.");
    if (document.activeElement === stage) showTrendYear(Math.max(0, rows.findIndex((row) => row.year === hoveredYear)));
  }
  function showTrendYear(index) {
    if (!chartState?.rows.length) return;
    index = Math.max(0, Math.min(chartState.rows.length - 1, index));
    const item = chartState.rows[index];
    const tooltip = el("trend-tooltip");
    const heading = document.createElement("div");
    heading.className = "tooltip-year";
    heading.textContent = "Start " + (item.year - 3) + " → uppföljning " + item.year;
    tooltip.replaceChildren(heading);
    const descriptions = [];
    function addRow(regionId, row, className) {
      const line = document.createElement("div");
      line.className = "tooltip-row " + className;
      const name = document.createElement("span");
      name.textContent = regions.get(regionId).name;
      const value = document.createElement("strong");
      value.textContent = number(row?.survivors) + " företag";
      appendFlag(value, row?.countStatus);
      line.append(name, value);
      tooltip.append(line);
      descriptions.push(name.textContent + " " + number(row?.survivors) + " överlevande företag" + (row?.countStatus ? ", " + statusText(row.countStatus) : ""));
    }
    addRow(state.region, item.row, "local");
    const detail = document.createElement("p");
    detail.className = "tooltip-detail";
    detail.textContent = "Antal som är aktiva tre år efter start. Varje punkt avser en egen startgrupp.";
    tooltip.append(detail);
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
      setText("trend-readout", heading.textContent + ". " + descriptions.join(". ") + ". " + detail.textContent);
    }
  }
  function hideTrendTooltip() {
    el("trend-tooltip").hidden = true;
    chartState?.cursor.setAttribute("visibility", "hidden");
  }

  function rowsForTable() {
    if (tableMode === "industries") return industryRows();
    const industry = industries.get(state.industry);
    return [...data.years].reverse().map((year) => ({ industry, year, row: rowFor(state.region, industry.id, year), benchmark: rowFor(state.comparison, industry.id, year) }));
  }
  function renderTable() {
    tableRows = rowsForTable();
    tablePage = Math.max(0, Math.min(tablePage, Math.ceil(tableRows.length / PAGE_SIZE) - 1));
    const branchMode = tableMode === "industries";
    const regionName = regions.get(state.region).name;
    const comparisonName = regions.get(state.comparison).name;
    el("table-mode-industries").setAttribute("aria-pressed", String(branchMode));
    el("table-mode-years").setAttribute("aria-pressed", String(!branchMode));
    setText("table-description", branchMode ? regionName + ", startår " + (state.year - 3) + " och uppföljning " + state.year + ". Välj en bransch för att visa dess nyckeltal. Jämförelse: " + comparisonName + "." : regionName + " · " + industries.get(state.industry).label + ". Varje rad avser en egen startgrupp som följts i tre år.");
    setText("table-caption", "Treårsöverlevnad i " + regionName + (branchMode ? " per bransch " + state.year : " för " + industries.get(state.industry).label));
    const columns = branchMode ? ["Bransch", "Överlevnad", "Överlevande företag", comparisonName + ", andel", "Skillnad, pp"] : ["Uppföljningsår", "Startår", "Överlevnad", "Överlevande företag", comparisonName + ", andel", "Skillnad, pp"];
    const header = document.createElement("tr");
    for (const label of columns) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = label;
      header.append(th);
    }
    el("table-head").replaceChildren(header);
    const body = el("table-body");
    body.replaceChildren();
    const start = tablePage * PAGE_SIZE;
    for (const item of tableRows.slice(start, start + PAGE_SIZE)) {
      const tr = document.createElement("tr");
      if (branchMode ? item.industry.id === state.industry : item.year === state.year) tr.className = "highlight";
      const label = document.createElement("th");
      label.scope = "row";
      if (branchMode) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "table-region-button";
        button.dataset.industry = item.industry.id;
        button.textContent = item.industry.label;
        button.setAttribute("aria-label", "Visa " + item.industry.label + " i nyckeltal och tidsdiagram");
        label.append(button);
      } else label.textContent = item.year;
      tr.append(label);
      const cells = [
        ...(!branchMode ? [{ text: String(item.year - 3) }] : []),
        { text: percent(item.row?.rate), flag: item.row?.rateStatus, share: true },
        { text: number(item.row?.survivors), flag: item.row?.countStatus },
        { text: percent(item.benchmark?.rate), flag: item.benchmark?.rateStatus },
        { text: points(difference(item.row, item.benchmark)) }
      ];
      for (const cell of cells) {
        const td = document.createElement("td");
        td.textContent = cell.text;
        if (cell.share) td.className = "share-cell";
        if (cell.text === "—") td.title = "Uppgift saknas";
        appendFlag(td, cell.flag);
        tr.append(td);
      }
      body.append(tr);
    }
    if (!tableRows.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = columns.length;
      td.className = "table-empty";
      td.textContent = "Inga observationer finns för detta urval.";
      tr.append(td);
      body.append(tr);
    }
    const end = Math.min(start + PAGE_SIZE, tableRows.length);
    setText("pagination-label", tableRows.length ? "Visar " + (start + 1) + "–" + end + " av " + tableRows.length + (branchMode ? " branschgrupper" : " uppföljningsår") : "Inga rader att visa");
    el("previous-page").disabled = tablePage === 0;
    el("next-page").disabled = end >= tableRows.length;
    el("csv-button").disabled = tableRows.length === 0;
    el("csv-button").title = "Hämta alla " + tableRows.length + " rader i det aktuella tabellurvalet";
  }
  function csvCell(value) {
    const text = value === null || value === undefined ? "" : String(value);
    return /[;"\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
  }
  function csvDecimal(value) { return Number.isFinite(value) ? value.toFixed(2).replace(".", ",") : ""; }
  function exportCsv() {
    if (!tableRows.length) return;
    const header = ["Område", "Områdeskod", "Jämförelseområde", "Bransch", "Branschkod NACE Rev. 2", "Startår", "Uppföljningsår", "Uppföljning kalenderår", "Överlevnadsgrad (%)", "Överlevnadsgrad källstatus", "Överlevande företag (antal)", "Antal källstatus", "Jämförelsegrad (%)", "Jämförelsegrad källstatus", "Jämförelse överlevande företag", "Jämförelse antal källstatus", "Skillnad (procentenheter)", "Mått", "Län och bransch", "Källa", "Källtabell", "Källa uppdaterad"];
    const records = tableRows.map((item) => [
      regions.get(state.region).name, state.region, regions.get(state.comparison).name,
      item.industry.label, item.industry.id, item.year - 3, item.year, 3,
      csvDecimal(item.row?.rate), item.row?.rateStatus || "", item.row?.survivors, item.row?.countStatus || "",
      csvDecimal(item.benchmark?.rate), item.benchmark?.rateStatus || "", item.benchmark?.survivors, item.benchmark?.countStatus || "",
      csvDecimal(difference(item.row, item.benchmark)), "Publicerad andel företag som överlevt tre år av företag startade samma år", "Indelning vid företagens start",
      "Eurostat", data.source.tableUrl || TABLE_URL, data.source.updated || ""
    ]);
    const text = "\uFEFF" + [header, ...records].map((row) => row.map(csvCell).join(";")).join("\r\n") + "\r\n";
    const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "overlevnad_" + state.region + "_" + (tableMode === "industries" ? "branscher_" + state.year : state.industry + "_" + data.years[0] + "_" + data.years[data.years.length - 1]) + ".csv";
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    setText("selection-message", "CSV-filen innehåller " + tableRows.length + " rader med startår, uppföljningsår och källstatus.");
  }
  function render(options = {}) {
    if (options.resetPage !== false) tablePage = 0;
    hoveredYear = null;
    hideTrendTooltip();
    setText("selection-message", "");
    syncControls();
    renderOverview();
    renderIndustries();
    renderTrend();
    renderTable();
    updateUrl();
  }
  function selectIndustry(event) {
    const button = event.target.closest("button[data-industry]");
    if (!button) return;
    state.industry = button.dataset.industry;
    const focused = document.activeElement === button;
    const source = button.closest("#industry-bars") ? "industry-bars" : "table-body";
    render();
    if (focused) el(source).querySelector('button[data-industry="' + CSS.escape(state.industry) + '"]')?.focus({ preventScroll: true });
  }
  function bindEvents() {
    if (bound) return;
    bound = true;
    el("filters").addEventListener("submit", (event) => event.preventDefault());
    for (const [id, key] of [["region-select", "region"], ["comparison-select", "comparison"], ["industry-select", "industry"]]) {
      el(id).addEventListener("change", () => { state[key] = el(id).value; render(); });
    }
    el("year-select").addEventListener("change", () => { state.year = Number(el("year-select").value); render(); });
    el("industry-sort").addEventListener("change", () => { state.sort = el("industry-sort").value; render(); });
    el("industry-bars").addEventListener("click", selectIndustry);
    el("table-body").addEventListener("click", selectIndustry);
    for (const mode of ["industries", "years"]) {
      el("table-mode-" + mode).addEventListener("click", () => { tableMode = mode; tablePage = 0; renderTable(); updateUrl(); });
    }
    el("previous-page").addEventListener("click", () => { tablePage--; renderTable(); });
    el("next-page").addEventListener("click", () => { tablePage++; renderTable(); });
    el("csv-button").addEventListener("click", exportCsv);
    el("share-button").addEventListener("click", async () => {
      updateUrl();
      try {
        await navigator.clipboard.writeText(location.href);
        setText("selection-message", "Länken till området, branschen och uppföljningsåret har kopierats.");
      } catch {
        setText("selection-message", "Urvalet finns i webbadressen. Kopiera adressen från webbläsaren för att dela det.");
      }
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
    stage.addEventListener("focus", () => showTrendYear(chartState?.rows.findIndex((row) => row.year === state.year)));
    stage.addEventListener("blur", hideTrendTooltip);
    stage.addEventListener("keydown", (event) => {
      if (!chartState || !["ArrowLeft", "ArrowRight", "Home", "End", "Escape"].includes(event.key)) return;
      event.preventDefault();
      if (event.key === "Escape") { hideTrendTooltip(); return; }
      let index = chartState.rows.findIndex((row) => row.year === hoveredYear);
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
      const response = await fetch("data/survival.json", { cache: "no-cache", signal: controller.signal });
      if (!response.ok) throw new Error("Datafilen kunde inte hämtas (HTTP " + response.status + ").");
      data = validateAndIndex(await response.json());
      state = initialState();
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
      const message = error.name === "AbortError" ? "Det tog för lång tid att hämta statistiken. Kontrollera anslutningen och försök igen." : error instanceof SyntaxError ? "Datafilen kunde inte tolkas. Försök igen senare." : error.message;
      setText("error-message", message || "Ett oväntat fel uppstod. Försök igen.");
      setText("source-updated", "Statistik inte inläst");
    } finally { clearTimeout(timer); }
  }
  el("retry-button").addEventListener("click", load);
  load();
})();
