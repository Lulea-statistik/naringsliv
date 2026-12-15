/* Bolagsverkets aggregerade företrädarstatistik. Inga externa bibliotek. */
(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const PAGE_SIZE = 10;
  const LOCAL_COLOR = "#175bb2";
  const COMPARISON_COLOR = "#b95a31";
  const SOURCE_URL = "https://www.bolagsverket.se/statistik/foretradare_historik.csv";
  const ROLE_COPY = {
    ab_vd: { label: "Vd i aktiebolag", short: "Vd", count: "Vd-uppdrag med kvinna", unit: "uppdrag", detail: "AB · vd och extern vd" },
    ab_ordforande: { label: "Ordförande i aktiebolag", short: "Styrelseordförande", count: "Ordförandeuppdrag med kvinna", unit: "uppdrag", detail: "AB · ordinarie ordförande" },
    enskild_innehavare: { label: "Innehavare av enskild firma", short: "Innehavare av enskild firma", count: "Kvinnliga innehavare", unit: "innehavare", detail: "Enskilda näringsidkare registrerade hos Bolagsverket" },
    ab_ledamot: { label: "Styrelseledamot i aktiebolag", short: "Styrelseledamot", count: "Ledamotsuppdrag med kvinna", unit: "uppdrag", detail: "AB · ordinarie ledamot" }
  };
  const integerFormat = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 0 });
  const decimalFormat = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const signedFormat = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: "exceptZero" });
  const dateFormat = new Intl.DateTimeFormat("sv-SE", { year: "numeric", month: "long", day: "numeric", timeZone: "Europe/Stockholm" });
  const el = (id) => document.getElementById(id);

  let data;
  let regionMap = new Map();
  let nameMap = new Map();
  let observations = new Map();
  let state;
  let tableMode = "years";
  let tablePage = 0;
  let tableRows = [];
  let chartState;
  let hoveredYear = null;
  let bound = false;
  let resizeObserver;
  let resizeFrame = 0;

  function number(value) { return Number.isFinite(value) ? integerFormat.format(value) : "—"; }
  function percent(value) { return Number.isFinite(value) ? `${decimalFormat.format(value * 100)} %` : "—"; }
  function points(value) { return Number.isFinite(value) ? signedFormat.format(Math.abs(value) < 0.0000001 ? 0 : value) : "—"; }
  function observation(regionId, metricId, year) { return observations.get(regionId)?.get(metricId)?.get(year) ?? null; }
  function known(row) { return row ? row[1] + row[2] : null; }
  function total(row) { return row ? row[1] + row[2] + row[3] : null; }
  function share(row) { return row && known(row) > 0 ? row[1] / known(row) : null; }
  function difference(first, second) {
    const a = share(first);
    const b = share(second);
    return a === null || b === null ? null : (a - b) * 100;
  }
  function normalized(value) { return String(value).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLocaleLowerCase("sv-SE").trim(); }
  function dateLabel(raw) {
    if (!raw) return "uppgift saknas";
    const date = new Date(raw);
    return Number.isNaN(date.getTime()) ? "uppgift saknas" : dateFormat.format(date);
  }
  function setText(id, value) { el(id).textContent = value; }
  function setNumber(id, value, unit) {
    const target = el(id);
    target.replaceChildren(document.createTextNode(value));
    if (unit && value !== "—") {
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
    if (payload?.schemaVersion !== 1 || !Array.isArray(payload.years) || !payload.years.length || !Array.isArray(payload.regions) || !Array.isArray(payload.metrics) || !payload.series || typeof payload.series !== "object") {
      throw new Error("Datapaketets format kunde inte läsas. Försök igen senare.");
    }
    const years = payload.years;
    if (years.some((year, i) => !Number.isInteger(year) || year < 1900 || year > 2200 || (i > 0 && year <= years[i - 1]))) {
      throw new Error("Datapaketets årtal är ogiltiga.");
    }
    regionMap = new Map();
    nameMap = new Map();
    observations = new Map();
    for (const region of payload.regions) {
      if (!region.id || typeof region.name !== "string" || regionMap.has(region.id) || !["country", "county", "municipality"].includes(region.type)) {
        throw new Error("Datapaketets områdesindelning kunde inte läsas.");
      }
      regionMap.set(region.id, region);
      nameMap.set(normalized(region.name), region.id);
      if (region.sourceName) nameMap.set(normalized(region.sourceName), region.id);
      if (region.type === "municipality") nameMap.set(normalized(`${region.name} kommun`), region.id);
    }
    const supportedMetrics = payload.metrics.filter((metric) => Object.hasOwn(ROLE_COPY, metric.id));
    if (supportedMetrics.length !== Object.keys(ROLE_COPY).length || new Set(supportedMetrics.map((metric) => metric.id)).size !== supportedMetrics.length || !regionMap.has("SE")) {
      throw new Error("Datapaketet saknar ett förväntat mått eller rikstotalen.");
    }
    for (const region of payload.regions) {
      const metricMap = new Map();
      for (const metric of supportedMetrics) {
        const rows = payload.series[region.id]?.[metric.id] ?? [];
        if (!Array.isArray(rows)) throw new Error("En tidsserie i datapaketet är ogiltig.");
        const yearMap = new Map();
        for (const row of rows) {
          if (!Array.isArray(row) || row.length !== 4 || !years.includes(row[0]) || yearMap.has(row[0]) || row.slice(1).some((value) => !Number.isSafeInteger(value) || value < 0)) {
            throw new Error("En observation i datapaketet är ogiltig.");
          }
          yearMap.set(row[0], row);
        }
        metricMap.set(metric.id, yearMap);
      }
      observations.set(region.id, metricMap);
    }
    return payload;
  }

  function initialState() {
    const params = new URLSearchParams(location.search);
    const year = Number(params.get("year"));
    const start = Number(params.get("from"));
    const selectedYear = data.years.includes(year) ? year : data.years[data.years.length - 1];
    const lulea = nameMap.get(normalized("Luleå")) || "SE";
    return {
      region: regionMap.has(params.get("region")) ? params.get("region") : lulea,
      comparison: regionMap.has(params.get("compare")) ? params.get("compare") : "SE",
      metric: Object.hasOwn(ROLE_COPY, params.get("metric")) ? params.get("metric") : "ab_vd",
      year: selectedYear,
      from: data.years.includes(start) && start <= selectedYear ? start : data.years[0],
      focusScale: params.get("scale") === "focus"
    };
  }

  function populateControls() {
    const options = el("region-options");
    options.replaceChildren();
    const regionOrder = { country: 0, county: 1, municipality: 2 };
    const regions = [...data.regions].sort((a, b) => regionOrder[a.type] - regionOrder[b.type] || a.name.localeCompare(b.name, "sv"));
    for (const region of regions) {
      const option = document.createElement("option");
      option.value = region.name;
      option.label = { country: "Hela Sverige", county: "Län", municipality: "Kommun" }[region.type];
      options.append(option);
    }
    const metricSelect = el("metric-select");
    metricSelect.replaceChildren();
    for (const [id, copy] of Object.entries(ROLE_COPY)) {
      const option = document.createElement("option");
      option.value = id;
      option.textContent = copy.label;
      metricSelect.append(option);
    }
    const yearSelect = el("year-select");
    yearSelect.replaceChildren();
    for (const year of [...data.years].reverse()) {
      const option = document.createElement("option");
      option.value = year;
      option.textContent = year;
      yearSelect.append(option);
    }
    const roleCards = el("role-cards");
    roleCards.replaceChildren();
    for (const [id, copy] of Object.entries(ROLE_COPY)) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "role-card";
      button.dataset.metric = id;
      button.setAttribute("aria-pressed", "false");
      const heading = document.createElement("span");
      heading.className = "role-heading";
      const label = document.createElement("span");
      label.className = "role-label";
      label.textContent = copy.short;
      const value = document.createElement("span");
      value.className = "role-share";
      heading.append(label, value);
      const sublabel = document.createElement("span");
      sublabel.className = "role-sublabel";
      sublabel.textContent = copy.detail;
      const track = document.createElement("span");
      track.className = "role-track";
      track.setAttribute("aria-hidden", "true");
      const fill = document.createElement("span");
      fill.className = "role-fill";
      const marker = document.createElement("span");
      marker.className = "role-comparison";
      track.append(fill, marker);
      const counts = document.createElement("span");
      counts.className = "role-counts";
      button.append(heading, sublabel, track, counts);
      roleCards.append(button);
    }
  }

  function syncControls() {
    el("region-input").value = regionMap.get(state.region).name;
    el("comparison-input").value = regionMap.get(state.comparison).name;
    el("metric-select").value = state.metric;
    el("year-select").value = state.year;
    const fromSelect = el("from-year-select");
    fromSelect.replaceChildren();
    if (state.from > state.year) state.from = state.year;
    for (const year of data.years.filter((value) => value <= state.year)) {
      const option = document.createElement("option");
      option.value = year;
      option.textContent = year;
      fromSelect.append(option);
    }
    fromSelect.value = state.from;
    el("scale-button").setAttribute("aria-pressed", String(state.focusScale));
    el("scale-button").title = state.focusScale ? "Visa hela intervallet 0–100 procent" : "Anpassa y-axeln till de synliga värdena";
  }

  function updateUrl() {
    try {
      const url = new URL(location.href);
      url.search = "";
      url.searchParams.set("region", state.region);
      url.searchParams.set("compare", state.comparison);
      url.searchParams.set("metric", state.metric);
      url.searchParams.set("year", state.year);
      url.searchParams.set("from", state.from);
      if (state.focusScale) url.searchParams.set("scale", "focus");
      history.replaceState(null, "", url);
    } catch { /* Lokala förhandsvisningar kan sakna stöd för History API. */ }
  }

  function sourceInfo() {
    const source = data.source || {};
    setText("source-updated", `Källfil uppdaterad ${dateLabel(source.lastModified)}`);
    safeLink("source-csv-link", source.url, SOURCE_URL);
    safeLink("source-documentation-link", source.documentationUrl, "https://bolagsverket.se/download/18.46f4138717c599ee403aac07/1638951733337/beskrivning-av-foretradare-csv-fil.xlsx");
    safeLink("license-link", source.licenseUrl, "https://creativecommons.org/licenses/by/2.5/se/");
    setText("method-source-dates", `Källfil uppdaterad: ${dateLabel(source.lastModified)}. Hämtad för denna bearbetning: ${dateLabel(source.fetchedAt)}. Tillgängliga dataår: ${data.years[0]}–${data.years[data.years.length - 1]}. Bolagsverket uppdaterar filen första vardagen varje månad.`);
    setText("method-time", `Åren avser registerlägen, inte antal nya uppdrag under året. Senaste dataåret är ${data.years[data.years.length - 1]} i källfilen uppdaterad ${dateLabel(source.lastModified)}. Källans dokumentation anger inte den exakta mättidpunkten för varje historiskt år. Senaste dataåret ska därför inte beskrivas som ett helårsutfall.`);
  }

  function renderOverview() {
    const region = regionMap.get(state.region);
    const comparison = regionMap.get(state.comparison);
    const copy = ROLE_COPY[state.metric];
    const current = observation(state.region, state.metric, state.year);
    const benchmark = observation(state.comparison, state.metric, state.year);
    const first = data.years.filter((year) => year >= state.from && year <= state.year)
      .map((year) => observation(state.region, state.metric, year)).find((row) => share(row) !== null);
    setText("overview-title", `${region.name}, ${state.year}`);
    setText("overview-context", `${copy.label} · registerläge`);
    setNumber("kpi-share", share(current) === null ? "—" : decimalFormat.format(share(current) * 100), "%");
    setText("kpi-share-detail", current ? `${number(known(current))} med känt kön i rollen` : "Ingen observation i källan för detta år");
    el("kpi-share-bar").style.width = `${(share(current) ?? 0) * 100}%`;
    setText("kpi-count-title", copy.count);
    setNumber("kpi-count", current ? number(current[1]) : "—");
    setText("kpi-count-detail", current ? `Av totalt ${number(total(current))} registrerade ${copy.unit}` : "Uppgift saknas");
    setText("kpi-change-title", first ? `Förändring sedan ${first[0]}` : "Förändring över tid");
    setNumber("kpi-change", points(difference(current, first)), "pp");
    setText("kpi-change-detail", first ? `${percent(share(first))} vid periodens första mätning` : "Ingen jämförbar startpunkt i urvalet");
    setText("kpi-gap-title", `Skillnad mot ${comparison.name}`);
    setNumber("kpi-gap", points(difference(current, benchmark)), "pp");
    setText("kpi-gap-detail", `${comparison.name}: ${percent(share(benchmark))}`);
    if (!current) {
      setText("quality-note", "Uppgift saknas för det valda området, året och rollen. Det betyder inte att antalet är noll.");
    } else if (current[3] > 0) {
      setText("quality-note", `${number(current[3])} av ${number(total(current))} ${copy.unit} (${percent(current[3] / total(current))}) saknar känt kön. De ingår i antalet men inte i andelen kvinnor.`);
    } else if (total(current) === 0) {
      setText("quality-note", `Källan redovisar noll ${copy.unit} för detta urval. Någon könsandel kan därför inte beräknas.`);
    } else {
      setText("quality-note", `Samtliga ${number(total(current))} registrerade ${copy.unit} i urvalet har känt kön. Andelen kvinnor beräknas av kvinnor och män.`);
    }
    setText("year-help", state.year === data.years[data.years.length - 1] ? "Senaste registerläge, inte helårsutfall" : "Registerläge, inte nya uppdrag");
    document.title = `Kvinnor i företagsledningen – ${region.name} ${state.year}`;
  }

  function renderRoles() {
    const regionName = regionMap.get(state.region).name;
    const comparisonName = regionMap.get(state.comparison).name;
    setText("roles-subtitle", `${regionName} ${state.year}. Den bruna markeringen visar ${comparisonName}.`);
    for (const button of el("role-cards").querySelectorAll("button[data-metric]")) {
      const metric = button.dataset.metric;
      const row = observation(state.region, metric, state.year);
      const benchmark = observation(state.comparison, metric, state.year);
      const value = share(row);
      const comparisonValue = share(benchmark);
      button.setAttribute("aria-pressed", String(metric === state.metric));
      button.querySelector(".role-share").textContent = percent(value);
      button.querySelector(".role-fill").style.width = `${(value ?? 0) * 100}%`;
      const marker = button.querySelector(".role-comparison");
      marker.hidden = comparisonValue === null;
      marker.style.left = `${(comparisonValue ?? 0) * 100}%`;
      button.querySelector(".role-counts").textContent = row ? `${number(row[1])} kvinnor · ${number(row[2])} män · ${number(row[3])} utan känt kön` : "Uppgift saknas";
      button.setAttribute("aria-label", `${ROLE_COPY[metric].label}: ${percent(value)} kvinnor i ${regionName}. ${comparisonName}: ${percent(comparisonValue)}. Visa rollen i diagrammet.`);
    }
  }

  function renderTrend() {
    const stage = el("trend-stage");
    const svg = el("trend-chart");
    const regionName = regionMap.get(state.region).name;
    const comparisonName = regionMap.get(state.comparison).name;
    const showComparison = state.region !== state.comparison;
    const years = data.years.filter((year) => year >= state.from && year <= state.year);
    const rows = years.map((year) => ({ year, local: observation(state.region, state.metric, year), comparison: observation(state.comparison, state.metric, year) }));
    const values = rows.flatMap((row) => [share(row.local), ...(showComparison ? [share(row.comparison)] : [])]).filter((value) => value !== null).map((value) => value * 100);
    const width = Math.max(330, Math.round(stage.clientWidth));
    const height = width < 550 ? 285 : 310;
    const bounds = { left: 47, right: width - 18, top: 26, bottom: height - 35 };
    let min = 0;
    let max = 100;
    if (state.focusScale && values.length) {
      min = Math.max(0, Math.floor(Math.min(...values) / 5) * 5 - 5);
      max = Math.min(100, Math.ceil(Math.max(...values) / 5) * 5 + 5);
      if (max - min < 10) { min = Math.max(0, max - 10); max = Math.min(100, min + 10); }
    }
    const x = (index) => rows.length <= 1 ? (bounds.left + bounds.right) / 2 : bounds.left + index / (rows.length - 1) * (bounds.right - bounds.left);
    const y = (value) => bounds.bottom - (value - min) / (max - min) * (bounds.bottom - bounds.top);
    svg.replaceChildren();
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("width", width);
    svg.setAttribute("height", height);
    svg.append(svgNode("title", { id: "chart-svg-title" }, `${ROLE_COPY[state.metric].label}: andel kvinnor ${state.from}–${state.year}`));
    svg.append(svgNode("desc", { id: "chart-svg-description" }, `${regionName}${showComparison ? ` jämfört med ${comparisonName}` : ""}. Andel kvinnor bland uppdrag med känt kön. Y-axel ${min} till ${max} procent. Detaljerade värden finns i tabellen nedan.`));
    svg.append(svgNode("text", { x: bounds.left, y: 13, class: "chart-axis-title" }, "%"));
    const tickStep = state.focusScale ? (max - min <= 30 ? 5 : 10) : 20;
    const ticks = [];
    for (let tick = min; tick <= max + .001; tick += tickStep) ticks.push(tick);
    if (ticks[ticks.length - 1] !== max) ticks.push(max);
    for (const tick of ticks) {
      svg.append(svgNode("line", { x1: bounds.left, x2: bounds.right, y1: y(tick), y2: y(tick), class: "chart-grid" }));
      svg.append(svgNode("text", { x: bounds.left - 10, y: y(tick) + 4, "text-anchor": "end", class: "chart-axis-label" }, number(tick)));
    }
    const labelCount = width < 500 ? 4 : 7;
    const labelIndices = new Set([0, rows.length - 1]);
    for (let i = 1; i < labelCount - 1; i++) labelIndices.add(Math.round(i / (labelCount - 1) * (rows.length - 1)));
    for (const index of [...labelIndices].sort((a, b) => a - b)) {
      if (!rows[index]) continue;
      svg.append(svgNode("text", { x: x(index), y: height - 12, "text-anchor": "middle", class: "chart-axis-label" }, rows[index].year));
    }
    function addSeries(key, color) {
      let path = "";
      let connected = false;
      for (let index = 0; index < rows.length; index++) {
        const value = share(rows[index][key]);
        if (value === null) { connected = false; continue; }
        path += `${connected ? " L" : " M"}${x(index).toFixed(2)} ${y(value * 100).toFixed(2)}`;
        connected = true;
      }
      if (path) svg.append(svgNode("path", { d: path, stroke: color, class: "chart-line" }));
      for (let index = 0; index < rows.length; index++) {
        const value = share(rows[index][key]);
        if (value === null) continue;
        svg.append(svgNode("circle", { cx: x(index), cy: y(value * 100), r: rows.length < 15 ? 3 : 2.3, fill: "white", stroke: color, class: "chart-dot" }));
      }
    }
    if (showComparison) addSeries("comparison", COMPARISON_COLOR);
    addSeries("local", LOCAL_COLOR);
    const cursor = svgNode("line", { x1: 0, x2: 0, y1: bounds.top, y2: bounds.bottom, class: "chart-cursor", visibility: "hidden" });
    const localDot = svgNode("circle", { r: 4.5, fill: LOCAL_COLOR, stroke: "white", "stroke-width": 2, visibility: "hidden" });
    const comparisonDot = svgNode("circle", { r: 4.5, fill: COMPARISON_COLOR, stroke: "white", "stroke-width": 2, visibility: "hidden" });
    svg.append(cursor, comparisonDot, localDot);
    chartState = { rows, width, height, bounds, x, y, cursor, localDot, comparisonDot, showComparison };
    el("chart-tooltip").hidden = true;
    el("chart-empty").hidden = values.length > 0;
    setText("trend-subtitle", `${ROLE_COPY[state.metric].label} · ${state.from}–${state.year}`);
    setText("legend-region", regionName);
    setText("legend-comparison", comparisonName);
    el("comparison-legend").hidden = !showComparison;
    setText("trend-range", state.focusScale ? `Fokuserad y-axel: ${min}–${max} %` : "Y-axel: 0–100 %");
    if (document.activeElement === stage && rows.length) showChartYear(Math.max(0, rows.findIndex((row) => row.year === hoveredYear)));
  }

  function showChartYear(index) {
    if (!chartState || !chartState.rows.length) return;
    index = Math.max(0, Math.min(chartState.rows.length - 1, index));
    const point = chartState.rows[index];
    const tooltip = el("chart-tooltip");
    const year = document.createElement("div");
    year.className = "tooltip-year";
    year.textContent = point.year;
    tooltip.replaceChildren(year);
    const descriptions = [];
    function addTooltipRow(regionId, row, className) {
      const line = document.createElement("div");
      line.className = `tooltip-row ${className}`;
      const label = document.createElement("span");
      label.textContent = regionMap.get(regionId).name;
      const value = document.createElement("strong");
      value.textContent = percent(share(row));
      line.append(label, value);
      tooltip.append(line);
      descriptions.push(`${label.textContent} ${value.textContent}`);
    }
    addTooltipRow(state.region, point.local, "local");
    if (chartState.showComparison) addTooltipRow(state.comparison, point.comparison, "comparison");
    const detail = document.createElement("p");
    detail.className = "tooltip-detail";
    detail.textContent = point.local ? `${number(point.local[1])} kvinnor · ${number(point.local[2])} män. ${number(point.local[3])} utan känt kön.` : "Uppgift saknas för det valda området.";
    tooltip.append(detail);
    tooltip.hidden = false;
    const position = chartState.x(index);
    const actualPosition = position / chartState.width * el("trend-stage").clientWidth;
    const wanted = actualPosition + 15;
    tooltip.style.left = `${Math.max(4, Math.min(wanted, el("trend-stage").clientWidth - tooltip.offsetWidth - 5))}px`;
    chartState.cursor.setAttribute("x1", position);
    chartState.cursor.setAttribute("x2", position);
    chartState.cursor.setAttribute("visibility", "visible");
    for (const [key, dot] of [["local", chartState.localDot], ["comparison", chartState.comparisonDot]]) {
      const value = share(point[key]);
      const visible = value !== null && (key === "local" || chartState.showComparison);
      dot.setAttribute("visibility", visible ? "visible" : "hidden");
      if (visible) { dot.setAttribute("cx", position); dot.setAttribute("cy", chartState.y(value * 100)); }
    }
    if (hoveredYear !== point.year) {
      hoveredYear = point.year;
      setText("chart-readout", `${point.year}. ${descriptions.join(". ")}. ${detail.textContent}`);
    }
  }

  function hideChartTooltip() {
    el("chart-tooltip").hidden = true;
    if (chartState) for (const item of [chartState.cursor, chartState.localDot, chartState.comparisonDot]) item.setAttribute("visibility", "hidden");
  }

  function rowsForTable() {
    const benchmark = observation(state.comparison, state.metric, state.year);
    if (tableMode === "years") {
      return [...data.years].reverse().filter((year) => year >= state.from && year <= state.year)
        .map((year) => ({ key: year, label: String(year), year, region: state.region, row: observation(state.region, state.metric, year), benchmark: observation(state.comparison, state.metric, year) }));
    }
    const query = normalized(el("municipality-search").value);
    const rows = data.regions.filter((region) => region.type === "municipality" && (!query || normalized(region.name).includes(query)))
      .map((region) => ({ key: region.id, label: region.name, year: state.year, region: region.id, row: observation(region.id, state.metric, state.year), benchmark }));
    const sort = el("table-sort").value;
    rows.sort((a, b) => {
      if (sort === "share") {
        const av = share(a.row);
        const bv = share(b.row);
        if (av === null && bv !== null) return 1;
        if (bv === null && av !== null) return -1;
        if (av !== bv) return bv - av;
      }
      if (sort === "women") {
        const av = a.row?.[1] ?? -1;
        const bv = b.row?.[1] ?? -1;
        if (av !== bv) return bv - av;
      }
      return a.label.localeCompare(b.label, "sv");
    });
    return rows;
  }

  function renderTable() {
    tableRows = rowsForTable();
    tablePage = Math.max(0, Math.min(tablePage, Math.ceil(tableRows.length / PAGE_SIZE) - 1));
    const yearMode = tableMode === "years";
    const comparison = regionMap.get(state.comparison).name;
    const region = regionMap.get(state.region).name;
    el("table-mode-years").setAttribute("aria-pressed", String(yearMode));
    el("table-mode-municipalities").setAttribute("aria-pressed", String(!yearMode));
    el("municipality-controls").hidden = yearMode;
    setText("table-description", yearMode ? `${region} · ${ROLE_COPY[state.metric].label} · ${state.from}–${state.year}. Jämförelse: ${comparison}.` : `${ROLE_COPY[state.metric].label}, ${state.year}. Skillnaden jämför varje kommun med ${comparison}. Välj ett kommunnamn för att visa området ovan.`);
    setText("table-caption", yearMode ? `Antal och andel kvinnor, ${region}, ${ROLE_COPY[state.metric].label}, ${state.from}–${state.year}` : `Kommunjämförelse för ${ROLE_COPY[state.metric].label}, ${state.year}`);
    const columns = yearMode ? ["År", "Kvinnor", "Män", "Utan känt kön", "Andel kvinnor", `${comparison}, andel`, "Skillnad, pp"] : ["Kommun", "Kvinnor", "Män", "Utan känt kön", "Andel kvinnor", "Skillnad, pp"];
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
      if (yearMode ? item.year === state.year : item.region === state.region) tr.className = "highlight";
      const label = document.createElement("th");
      label.scope = "row";
      if (yearMode) label.textContent = item.label;
      else {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "table-region-button";
        button.dataset.region = item.region;
        button.textContent = item.label;
        button.setAttribute("aria-label", `Visa ${item.label} i diagrammen`);
        label.append(button);
      }
      tr.append(label);
      const cells = [item.row ? number(item.row[1]) : "—", item.row ? number(item.row[2]) : "—", item.row ? number(item.row[3]) : "—", percent(share(item.row)), ...(yearMode ? [percent(share(item.benchmark))] : []), points(difference(item.row, item.benchmark))];
      cells.forEach((value, i) => {
        const td = document.createElement("td");
        td.textContent = value;
        if (i === 3) td.className = "share-cell";
        if (value === "—") td.title = "Uppgift saknas eller andel kan inte beräknas";
        tr.append(td);
      });
      body.append(tr);
    }
    if (!tableRows.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = columns.length;
      td.className = "table-empty";
      td.textContent = yearMode ? "Inga år finns i urvalet." : "Ingen kommun matchar sökningen.";
      tr.append(td);
      body.append(tr);
    }
    const end = Math.min(start + PAGE_SIZE, tableRows.length);
    setText("pagination-label", tableRows.length ? `Visar ${start + 1}–${end} av ${tableRows.length} ${yearMode ? "år" : "kommuner"}` : "Inga rader att visa");
    el("previous-page").disabled = tablePage === 0;
    el("next-page").disabled = end >= tableRows.length;
    el("csv-button").disabled = tableRows.length === 0;
    el("csv-button").title = `Hämta alla ${tableRows.length} rader i det aktuella tabellurvalet`;
  }

  function csvCell(value) {
    const text = value === null || value === undefined ? "" : String(value);
    return /[;"\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  }
  function csvDecimal(value) { return Number.isFinite(value) ? value.toFixed(4).replace(".", ",") : ""; }
  function exportCsv() {
    if (!tableRows.length) return;
    const header = ["Område", "Jämförelseområde", "Roll", "Enhet", "Andelens nämnare", "Dataår", "Kvinnor", "Män", "Utan känt kön", "Andel kvinnor (%)", "Jämförelseandel (%)", "Skillnad (procentenheter)", "Källa", "Källfil uppdaterad"];
    const records = tableRows.map((item) => {
      const a = share(item.row);
      const b = share(item.benchmark);
      return [regionMap.get(item.region).name, regionMap.get(state.comparison).name, ROLE_COPY[state.metric].label, `registrerade ${ROLE_COPY[state.metric].unit}`, "Kvinna + Man", item.year, item.row?.[1], item.row?.[2], item.row?.[3], csvDecimal(a === null ? null : a * 100), csvDecimal(b === null ? null : b * 100), csvDecimal(difference(item.row, item.benchmark)), data.source?.url || SOURCE_URL, data.source?.lastModified || ""];
    });
    const text = "\uFEFF" + [header, ...records].map((row) => row.map(csvCell).join(";")).join("\r\n") + "\r\n";
    const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    const regionPart = tableMode === "years" ? normalized(regionMap.get(state.region).name).replace(/[^a-z0-9]+/g, "_") : "kommuner";
    link.download = `bolagsverket_${regionPart}_${state.metric}_${tableMode === "years" ? `${state.from}_` : ""}${state.year}.csv`;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    setText("selection-message", `CSV-filen innehåller ${tableRows.length} rader för det aktuella tabellurvalet.`);
  }

  function render(options = {}) {
    if (options.resetPage !== false) tablePage = 0;
    hoveredYear = null;
    hideChartTooltip();
    syncControls();
    renderOverview();
    renderRoles();
    renderTrend();
    renderTable();
    updateUrl();
  }

  function changeRegion(inputId, property) {
    const input = el(inputId);
    const id = nameMap.get(normalized(input.value));
    if (!id) {
      input.setAttribute("aria-invalid", "true");
      setText("selection-message", "Välj ett kommunnamn, ett län eller Riket från listan. Diagrammen visar det senast giltiga urvalet.");
      return;
    }
    input.removeAttribute("aria-invalid");
    setText("selection-message", "");
    state[property] = id;
    render();
  }

  function bindEvents() {
    if (bound) return;
    bound = true;
    el("filters").addEventListener("submit", (event) => event.preventDefault());
    for (const [id, property] of [["region-input", "region"], ["comparison-input", "comparison"]]) {
      el(id).addEventListener("change", () => changeRegion(id, property));
      el(id).addEventListener("keydown", (event) => {
        if (event.key === "Enter") { event.preventDefault(); changeRegion(id, property); }
        if (event.key === "Escape") {
          el(id).value = regionMap.get(state[property]).name;
          el(id).removeAttribute("aria-invalid");
          setText("selection-message", "");
        }
      });
    }
    el("metric-select").addEventListener("change", () => { state.metric = el("metric-select").value; render(); });
    el("year-select").addEventListener("change", () => { state.year = Number(el("year-select").value); render(); });
    el("from-year-select").addEventListener("change", () => { state.from = Number(el("from-year-select").value); render(); });
    el("scale-button").addEventListener("click", () => { state.focusScale = !state.focusScale; render({ resetPage: false }); });
    el("role-cards").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-metric]");
      if (!button) return;
      state.metric = button.dataset.metric;
      render();
    });
    el("share-button").addEventListener("click", async () => {
      updateUrl();
      try {
        await navigator.clipboard.writeText(location.href);
        setText("selection-message", "Länken till det valda området, rollen och tidsperioden har kopierats.");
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
      showChartYear(Math.round(fraction * (chartState.rows.length - 1)));
    });
    stage.addEventListener("pointerleave", () => { if (document.activeElement !== stage) hideChartTooltip(); });
    stage.addEventListener("focus", () => showChartYear(chartState?.rows.length - 1));
    stage.addEventListener("blur", hideChartTooltip);
    stage.addEventListener("keydown", (event) => {
      if (!chartState || !["ArrowLeft", "ArrowRight", "Home", "End", "Escape"].includes(event.key)) return;
      event.preventDefault();
      if (event.key === "Escape") { hideChartTooltip(); return; }
      let index = chartState.rows.findIndex((row) => row.year === hoveredYear);
      if (index < 0) index = chartState.rows.length - 1;
      if (event.key === "ArrowLeft") index--;
      if (event.key === "ArrowRight") index++;
      if (event.key === "Home") index = 0;
      if (event.key === "End") index = chartState.rows.length - 1;
      showChartYear(index);
    });
    for (const mode of ["years", "municipalities"]) {
      el(`table-mode-${mode}`).addEventListener("click", () => { tableMode = mode; tablePage = 0; renderTable(); });
    }
    el("municipality-search").addEventListener("input", () => { tablePage = 0; renderTable(); });
    el("table-sort").addEventListener("change", () => { tablePage = 0; renderTable(); });
    el("previous-page").addEventListener("click", () => { tablePage--; renderTable(); });
    el("next-page").addEventListener("click", () => { tablePage++; renderTable(); });
    el("table-body").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-region]");
      if (!button) return;
      state.region = button.dataset.region;
      render({ resetPage: false });
      el("region-input").focus({ preventScroll: true });
      el("overview-title").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    });
    el("csv-button").addEventListener("click", exportCsv);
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
      const response = await fetch("data/foretradare.json", { cache: "no-cache", signal: controller.signal });
      if (!response.ok) throw new Error(`Datafilen kunde inte hämtas (HTTP ${response.status}).`);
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
