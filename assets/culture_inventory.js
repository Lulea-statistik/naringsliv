/* Ett daterat företagsuttag. Kodklassning och branschnyckeltal hålls separata.
   Blandade kodövergångar fördelas aldrig med antagna andelar. */
(() => {
  "use strict";

  const DATA_URL = "data/culture_inventory_2026.json";
  const PAGE_SIZE = 10;
  const STATUSES = new Set(["included", "included_unallocated", "review", "outside", "unclassified"]);
  const STATUS_LABELS = {
    included: "Entydigt fördelad",
    included_unallocated: "Inom kodramen, ej fördelad",
    review: "Kräver avgränsningsbeslut",
    outside: "Utanför den historiska kodramen",
    unclassified: "Saknar klassning"
  };
  const integerFormat = new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 0 });
  const percentFormat = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const headlinePercentFormat = new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const dateFormat = new Intl.DateTimeFormat("sv-SE", { day: "numeric", month: "long", year: "numeric", timeZone: "Europe/Stockholm" });
  const el = (id) => document.getElementById(id);
  const text = (id, value) => { el(id).textContent = value; };
  const number = (value) => integerFormat.format(value);
  const normalized = (value) => String(value).toLocaleLowerCase("sv-SE").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const sni = (code) => code.slice(0, 2) + "." + code.slice(2);
  const isCount = (value) => Number.isSafeInteger(value) && value >= 0;
  let data;
  let sectors = new Map();
  let codeRows = [];
  let reviewRows = [];
  let bound = false;
  const state = { sector: "all", status: "within", query: "", page: 0, reviewQuery: "", reviewPage: 0 };

  function node(tag, className, value) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value !== undefined) element.textContent = value;
    return element;
  }
  function dateLabel() { return dateFormat.format(new Date(data.snapshotDate + "T12:00:00Z")); }
  function share(count, headline = false) { return (headline ? headlinePercentFormat : percentFormat).format(count / data.populationCount * 100) + " %"; }
  function sectorNames(ids) { return ids.map((id) => sectors.get(id).label).join(" · "); }
  function reviewForSector(id) { return data.codes.some((row) => row.status === "review" && row.count > 0 && row.candidateSectorIds.includes(id)); }

  function validate(payload) {
    if (payload?.schemaVersion !== 1 || payload.codeSystem !== "SNI2025" || !/^\d{4}-\d{2}-\d{2}$/.test(payload.snapshotDate) || !isCount(payload.populationCount) || payload.populationCount < 1 || payload.region?.id !== "2580" || typeof payload.region.name !== "string" || payload.source?.userProvided !== true || payload.source?.unitConfirmedByUser !== true || typeof payload.source.description !== "string" || typeof payload.classification?.method !== "string" || !Array.isArray(payload.sectors) || payload.sectors.length !== 16 || !Array.isArray(payload.codes) || !payload.summary) {
      throw new Error("Företagsuttagets format eller avgränsning kunde inte verifieras.");
    }
    const parsedDate = new Date(payload.snapshotDate + "T12:00:00Z");
    if (Number.isNaN(parsedDate.getTime()) || parsedDate.toISOString().slice(0, 10) !== payload.snapshotDate) throw new Error("Företagsuttagets datum är ogiltigt.");
    const summaryKeys = ["included", "includedAllocated", "includedUnallocated", "review", "outside", "unclassified"];
    if (summaryKeys.some((key) => !isCount(payload.summary[key])) || payload.summary.included !== payload.summary.includedAllocated + payload.summary.includedUnallocated || payload.summary.included + payload.summary.review + payload.summary.outside + payload.summary.unclassified !== payload.populationCount) {
      throw new Error("Klassningens kategorier summerar inte till hela företagsuttaget.");
    }
    const sectorMap = new Map();
    const assignedCodes = new Map();
    for (const sector of payload.sectors) {
      if (typeof sector.id !== "string" || typeof sector.label !== "string" || sectorMap.has(sector.id) || !isCount(sector.confirmedCompanies) || !Array.isArray(sector.codes) || sector.codes.some((code) => typeof code !== "string" || !/^\d{5}$/.test(code))) throw new Error("Delbranschernas företagsantal eller kodurval är ogiltigt.");
      sectorMap.set(sector.id, sector);
      for (const code of sector.codes) {
        if (assignedCodes.has(code)) throw new Error("En entydigt fördelad kod förekommer i flera delbranscher.");
        assignedCodes.set(code, sector.id);
      }
    }
    const seen = new Set();
    const sums = { included: 0, included_unallocated: 0, review: 0, outside: 0, unclassified: 0 };
    const sectorSums = new Map([...sectorMap.keys()].map((id) => [id, 0]));
    for (const row of payload.codes) {
      if (typeof row.code !== "string" || !/^\d{5}$/.test(row.code) || seen.has(row.code) || typeof row.label !== "string" || !isCount(row.count) || !STATUSES.has(row.status) || !Array.isArray(row.candidateSectorIds) || row.candidateSectorIds.some((id) => !sectorMap.has(id)) || new Set(row.candidateSectorIds).size !== row.candidateSectorIds.length || !Array.isArray(row.oldCodes) || row.oldCodes.some((code) => typeof code !== "string" || !/^\d{5}$/.test(code)) || typeof row.reason !== "string") {
        throw new Error("En kodrad har ogiltigt antal, klassning eller källkoppling.");
      }
      if (row.status === "included") {
        if (!sectorMap.has(row.sectorId) || assignedCodes.get(row.code) !== row.sectorId) throw new Error("En kod är kopplad till fel delbransch.");
        sectorSums.set(row.sectorId, sectorSums.get(row.sectorId) + row.count);
      } else if (row.sectorId !== null) {
        throw new Error("En kod som inte kan fördelas entydigt har fått ett branschantal.");
      }
      seen.add(row.code);
      sums[row.status] += row.count;
    }
    if (sums.included !== payload.summary.includedAllocated || sums.included_unallocated !== payload.summary.includedUnallocated || sums.review !== payload.summary.review || sums.outside !== payload.summary.outside || sums.unclassified !== payload.summary.unclassified || [...sectorMap.values()].some((sector) => sector.confirmedCompanies !== sectorSums.get(sector.id))) {
      throw new Error("Kodraderna och sammanställningen ger olika företagsantal.");
    }
    sectors = sectorMap;
    return payload;
  }

  function renderSummary() {
    const summary = data.summary;
    text("inventory-title", data.region.name + " · " + dateLabel());
    text("inventory-source-line", data.source.name + "-uttag · " + number(data.populationCount) + " företag · första redovisade bransch (Bransch 1) · SNI 2025");
    text("inventory-included", number(summary.included));
    text("inventory-included-detail", number(summary.includedAllocated) + " kan fördelas på en delbransch. " + number(summary.includedUnallocated) + " är inom kodramen men ännu inte branschfördelade.");
    text("inventory-share", share(summary.included, true));
    text("inventory-share-detail", number(summary.included) + " av samtliga " + number(data.populationCount) + " företag i uttaget från " + dateLabel() + ".");
    text("inventory-review-count", number(summary.review));
    const reviewCodes = data.codes.filter((row) => row.status === "review" && row.count > 0).length;
    text("inventory-review-detail", "Företag i " + number(reviewCodes) + " koder som inte kan översättas entydigt till den historiska kodramen.");
    text("inventory-distribution-description", number(summary.includedAllocated) + " företag kan fördelas entydigt mellan delbranscherna. Staplarna visar dessa antal. En nolla betyder 0 entydigt klassade företag i uttaget, inte att kulturverksamhet saknas.");
    text("inventory-unallocated-text", number(summary.includedUnallocated) + " företag är inom kodramen men kan höra till flera delbranscher. De ingår i " + number(summary.included) + " ovan och hålls utanför branschradernas antal.");
    el("inventory-show-unallocated").disabled = summary.includedUnallocated === 0;
    text("inventory-distribution-note", "Andelarna använder alltid hela uttaget: " + number(data.populationCount) + " företag. En markering om avgränsningsbeslut visar att delbranschen berörs av granskningskoder; dessa företag har inte lagts till i branschantalet.");
    text("inventory-review-description", number(summary.review) + " företag i " + number(reviewCodes) + " SNI 2025-koder. Dessa ingår inte i de " + number(summary.included) + " entydigt klassade företagen ovan.");
    text("inventory-review-caption", "Koder som kräver avgränsningsbeslut, " + data.region.name + ", " + dateLabel() + ". Andel av samtliga " + number(data.populationCount) + " företag i uttaget.");
    text("inventory-reconciliation-description", "De fyra grupperna summerar till " + number(data.populationCount) + " unika företag i uttaget från " + dateLabel() + ".");
    const reconciliation = el("inventory-reconciliation-values");
    reconciliation.replaceChildren();
    for (const [label, count] of [["Entydigt inom kodramen", summary.included], ["Kräver avgränsningsbeslut", summary.review], ["Övriga koder utanför kodramen", summary.outside], ["Saknar klassning", summary.unclassified]]) {
      const group = node("div");
      group.append(node("dt", "", label), node("dd", "", number(count)));
      reconciliation.append(group);
    }
    text("inventory-unclassified-note", "De " + number(summary.unclassified) + " företagen som saknar klassning finns kvar i nämnaren. Även koder utanför den historiska ramen kan omfatta kulturverksamhet; indelningen är en kodklassning.");
    text("inventory-method-lead", "Inventeringen bygger på ett SCB-uttag för " + data.region.name + " daterat " + dateLabel() + ", tillhandahållet för sidan. Det innehåller " + number(data.populationCount) + " rader som uppgiftslämnaren har bekräftat avser unika företag. Redovisad bransch är kodad enligt SNI 2025 och kopplas till Malmörapportens 93 baskoder i SNI 2007.");
    text("inventory-method-classification", data.classification.method);
    text("inventory-method-company-review", data.classification.companyReview || "En entydig kodkoppling innebär inte att varje företag har granskats enligt Malmörapportens metod. Företagens faktiska verksamheter kan fortfarande behöva prövas.");
    text("inventory-method-scope", [data.source.geographyNote, data.source.populationNote, data.source.identityNote].filter((value) => typeof value === "string" && value).join(" ") || "Antalen avser det tillhandahållna uttaget. Uppgifter om fullständig geografisk täckning och företagsformer behöver verifieras i uttagets dokumentation.");
    text("inventory-method-denominator", "Andelarna avser samtliga " + number(data.populationCount) + " företag i detta uttag, inklusive " + number(summary.unclassified) + " som saknar klassning. Sökning och branschval ändrar inte nämnaren. Andelen är inte ett mått på kulturens andel av sysselsättning, omsättning eller förädlingsvärde.");
    text("inventory-source-description", data.source.description);
    text("inventory-provenance", "Originalfilens kontrollsumma (SHA-256): " + (data.source.originalSha256 || "inte angiven") + ". Publiceringen innehåller aggregerade antal per kod.");
    try {
      const url = new URL(data.classification.url);
      if (url.protocol !== "https:") throw new Error("invalid source protocol");
      el("inventory-classification-link").href = url.href;
    } catch { el("inventory-classification-link").hidden = true; }
  }

  function renderSectors() {
    const list = el("inventory-sector-list");
    list.replaceChildren();
    const maximum = Math.max(1, ...data.sectors.map((sector) => sector.confirmedCompanies));
    for (const sector of data.sectors) {
      const item = node("li");
      const button = node("button", "inventory-sector-button");
      button.type = "button";
      button.dataset.inventorySector = sector.id;
      button.setAttribute("aria-pressed", String(state.sector === sector.id));
      const review = reviewForSector(sector.id);
      button.setAttribute("aria-label", sector.label + ": " + number(sector.confirmedCompanies) + " entydigt klassade företag, " + share(sector.confirmedCompanies) + " av uttaget. " + (review ? "Avgränsningsbeslut återstår för andra berörda koder. " : "") + "Visa koder och branschbeskrivning.");
      const name = node("span", "inventory-sector-name", sector.label);
      if (review) name.append(node("span", "inventory-sector-review", "Avgränsningsbeslut återstår"));
      const track = node("span", "inventory-sector-track");
      track.setAttribute("aria-hidden", "true");
      const fill = node("span", "inventory-sector-fill");
      fill.style.width = sector.confirmedCompanies / maximum * 100 + "%";
      track.append(fill);
      button.append(name, track, node("span", "inventory-sector-count", number(sector.confirmedCompanies)), node("span", "inventory-sector-share", share(sector.confirmedCompanies)));
      item.append(button);
      list.append(item);
    }
  }

  function matchesQuery(row, query) {
    if (!query.trim()) return true;
    const haystack = normalized([row.code, sni(row.code), row.label, row.reason, row.sectorId ? sectors.get(row.sectorId).label : "", sectorNames(row.candidateSectorIds)].join(" "));
    return normalized(query.trim()).split(/\s+/).every((part) => haystack.includes(part) || (/^[\d.]+$/.test(part) && row.code.includes(part.replace(/\./g, ""))));
  }
  function classificationCell(row, reviewOnly) {
    const cell = node("td", "inventory-classification-cell");
    if (!reviewOnly) {
      const style = row.status === "included" ? "published" : row.status === "outside" ? "" : "unavailable";
      cell.append(node("span", "publication-badge " + style, STATUS_LABELS[row.status]));
    }
    let label = row.sectorId ? sectors.get(row.sectorId).label : sectorNames(row.candidateSectorIds);
    if (row.candidateSectorIds.length && row.sectorId === null && !reviewOnly) label = "Möjliga kopplingar: " + label;
    cell.append(node("p", "", label || "—"));
    return cell;
  }
  function reasonCell(row) {
    const cell = node("td", "inventory-reason-cell");
    cell.append(node("span", "", row.reason));
    for (const note of row.companyReviewNotes || []) {
      if (typeof note.note === "string" && note.note) cell.append(node("p", "inventory-company-note", "Företagsgranskning: " + note.note));
    }
    if (row.oldCodes.length) {
      const details = node("details");
      details.append(node("summary", "", "Visa kopplade SNI 2007-koder (" + row.oldCodes.length + ")"), node("p", "inventory-old-codes", row.oldCodes.map(sni).join(", ")));
      cell.append(details);
    }
    return cell;
  }
  function renderRows(kind, rows) {
    const reviewOnly = kind === "review";
    const pageKey = reviewOnly ? "reviewPage" : "page";
    const maxPage = Math.max(0, Math.ceil(rows.length / PAGE_SIZE) - 1);
    state[pageKey] = Math.max(0, Math.min(state[pageKey], maxPage));
    const first = state[pageKey] * PAGE_SIZE;
    const body = el("inventory-" + kind + "-body");
    body.replaceChildren();
    for (const row of rows.slice(first, first + PAGE_SIZE)) {
      const tr = node("tr");
      const name = node("th");
      name.scope = "row";
      name.append(node("span", "code-prefix", sni(row.code)), document.createTextNode(row.label));
      tr.append(name, node("td", "local-value", number(row.count)), node("td", "", share(row.count)), classificationCell(row, reviewOnly), reasonCell(row));
      body.append(tr);
    }
    if (!rows.length) {
      const tr = node("tr");
      const cell = node("td", "table-empty", state.sector !== "all" && !reviewOnly ? "Inga företag i uttaget är entydigt klassade till denna delbransch. Granskningskoder och andra verksamheter kan fortfarande beröra branschen." : "Inga kodrader matchar detta urval.");
      cell.colSpan = 5;
      tr.append(cell);
      body.append(tr);
    }
    text("inventory-" + kind + "-pagination", rows.length ? "Visar " + number(first + 1) + "–" + number(Math.min(first + PAGE_SIZE, rows.length)) + " av " + number(rows.length) + " kodrader" : "Inga kodrader att visa");
    el("inventory-" + kind + "-previous").disabled = state[pageKey] === 0;
    el("inventory-" + kind + "-next").disabled = state[pageKey] >= maxPage;
    el("inventory-" + kind + "-csv").disabled = !rows.length;
    el("inventory-" + kind + "-csv").title = "Hämta alla " + rows.length + " kodrader i urvalet, även på andra sidor";
  }
  function renderCodes() {
    codeRows = [...data.codes].filter((row) => {
      const statusMatches = state.status === "all" || (state.status === "within" ? ["included", "included_unallocated"].includes(row.status) : row.status === state.status);
      return row.count > 0 && statusMatches && (state.sector === "all" || row.sectorId === state.sector) && matchesQuery(row, state.query);
    }).sort((a, b) => a.code.localeCompare(b.code));
    const sector = sectors.get(state.sector);
    const description = sector ? sector.label + ". " + (sector.description || "") + (reviewForSector(sector.id) ? " Avgränsningsbeslut återstår för andra koder med koppling till delbranschen." : "") : "Hela uttagets kodfördelning kan granskas genom att välja klassning.";
    text("inventory-code-description", description + " " + number(codeRows.reduce((sum, row) => sum + row.count, 0)) + " företag i det valda kodurvalet. Datum: " + dateLabel() + ".");
    text("inventory-code-caption", "Företag per SNI 2025-kod, " + data.region.name + ", " + dateLabel() + ". Andel av samtliga " + number(data.populationCount) + " företag i uttaget.");
    el("inventory-code-status").value = state.status;
    el("inventory-code-search").value = state.query;
    el("inventory-clear-sector").disabled = state.sector === "all";
    renderRows("code", codeRows);
  }
  function renderReview() {
    reviewRows = data.codes.filter((row) => row.status === "review" && row.count > 0 && matchesQuery(row, state.reviewQuery)).sort((a, b) => a.code.localeCompare(b.code));
    text("inventory-review-selection", number(reviewRows.reduce((sum, row) => sum + row.count, 0)) + " företag i " + number(reviewRows.length) + " koder matchar sökningen. Varje företag räknas en gång här.");
    renderRows("review", reviewRows);
  }

  function csvCell(value) {
    const raw = value === null || value === undefined ? "" : String(value);
    return /[;"\r\n]/.test(raw) ? '"' + raw.replace(/"/g, '""') + '"' : raw;
  }
  function csvShare(count) { return (count / data.populationCount * 100).toFixed(4).replace(".", ","); }
  function download(filename, header, rows) {
    const csv = "\uFEFF" + [header, ...rows].map((row) => row.map(csvCell).join(";")).join("\r\n") + "\r\n";
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const link = node("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    text("inventory-message", "CSV-filen innehåller " + number(rows.length) + " rader. Uttagsdatum, nämnare och klassning följer med.");
  }
  function exportCodes(rows, suffix) {
    const header = ["Område", "Områdeskod", "Uttagsdatum", "SNI-version", "Branschfält", "SNI-kod", "Verksamhet", "Företag i uttaget", "Andel av samtliga företag i uttaget (%)", "Samtliga företag i uttaget", "Klassning", "Klassningskod", "Entydig delbransch", "Möjliga delbranscher", "Skäl", "Anmärkningar om företagsgranskning", "Kopplade SNI 2007-koder", "Källa", "Kodnyckel", "Originalfil SHA-256"];
    const values = rows.map((row) => [data.region.name, data.region.id, data.snapshotDate, "SNI 2025", "första redovisade bransch (Bransch 1)", row.code, row.label, row.count, csvShare(row.count), data.populationCount, STATUS_LABELS[row.status], row.status, row.sectorId ? sectors.get(row.sectorId).label : "", sectorNames(row.candidateSectorIds), row.reason, (row.companyReviewNotes || []).map((note) => note.note).filter(Boolean).join(" | "), row.oldCodes.join(", "), data.source.description, data.classification.url, data.source.originalSha256 || ""]);
    download("kultur_uttag_" + data.region.id + "_" + data.snapshotDate + "_" + suffix + ".csv", header, values);
  }
  function exportSectors() {
    const header = ["Område", "Områdeskod", "Uttagsdatum", "SNI-version", "Delbransch", "Företag i uttaget", "Andel av samtliga företag i uttaget (%)", "Samtliga företag i uttaget", "Klassning", "Entydigt kopplade SNI 2025-koder", "Avgränsningsbeslut återstår", "Källa"];
    const rows = data.sectors.map((sector) => [data.region.name, data.region.id, data.snapshotDate, "SNI 2025", sector.label, sector.confirmedCompanies, csvShare(sector.confirmedCompanies), data.populationCount, "Entydigt fördelade företag inom kodramen", sector.codes.join(", "), reviewForSector(sector.id) ? "Ja; inga kandidater tillagda i branschantalet" : "Nej enligt kodnyckeln", data.source.description]);
    rows.push([data.region.name, data.region.id, data.snapshotDate, "SNI 2025", "Inom kodramen, ej branschfördelade", data.summary.includedUnallocated, csvShare(data.summary.includedUnallocated), data.populationCount, "Säkert inom kodramen, flera möjliga delbranscher", data.codes.filter((row) => row.status === "included_unallocated").map((row) => row.code).join(", "), "Kräver fördelning mellan delbranscher", data.source.description]);
    download("kultur_uttag_" + data.region.id + "_" + data.snapshotDate + "_delbranscher.csv", header, rows);
  }
  function openCodes() {
    el("inventory-code-details").open = true;
    renderSectors();
    renderCodes();
    el("inventory-code-panel").focus({ preventScroll: true });
    el("inventory-code-panel").scrollIntoView({ block: "start", behavior: "auto" });
  }
  function bindEvents() {
    if (bound) return;
    bound = true;
    el("inventory-sector-list").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-inventory-sector]");
      if (!button) return;
      state.sector = button.dataset.inventorySector;
      state.status = "included";
      state.query = "";
      state.page = 0;
      openCodes();
      text("inventory-message", sectors.get(state.sector).label + ": kodfördjupningen har öppnats.");
    });
    el("inventory-show-unallocated").addEventListener("click", () => {
      state.sector = "all";
      state.status = "included_unallocated";
      state.query = "";
      state.page = 0;
      openCodes();
    });
    el("inventory-code-search").addEventListener("input", () => { state.query = el("inventory-code-search").value.slice(0, 200); state.page = 0; renderCodes(); });
    el("inventory-code-status").addEventListener("change", () => { state.status = el("inventory-code-status").value; state.sector = "all"; state.page = 0; renderSectors(); renderCodes(); });
    el("inventory-clear-sector").addEventListener("click", () => { state.sector = "all"; state.page = 0; renderSectors(); renderCodes(); });
    el("inventory-review-search").addEventListener("input", () => { state.reviewQuery = el("inventory-review-search").value.slice(0, 200); state.reviewPage = 0; renderReview(); });
    for (const kind of ["code", "review"]) {
      const key = kind === "code" ? "page" : "reviewPage";
      const render = kind === "code" ? renderCodes : renderReview;
      el("inventory-" + kind + "-previous").addEventListener("click", () => { state[key]--; render(); });
      el("inventory-" + kind + "-next").addEventListener("click", () => { state[key]++; render(); });
    }
    el("inventory-code-csv").addEventListener("click", () => exportCodes(codeRows, "kodurval"));
    el("inventory-review-csv").addEventListener("click", () => exportCodes(reviewRows, "avgransningsbeslut"));
    el("inventory-all-csv").addEventListener("click", () => exportCodes(data.codes.filter((row) => row.count > 0), "alla_koder"));
    el("inventory-sector-csv").addEventListener("click", exportSectors);
    document.querySelectorAll('a[href="#inventory-method"]').forEach((link) => link.addEventListener("click", () => { el("inventory-method-details").open = true; }));
  }

  async function load() {
    el("inventory-loading").hidden = false;
    el("inventory-error").hidden = true;
    el("inventory-content").hidden = true;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 25000);
    try {
      const response = await fetch(DATA_URL, { cache: "no-cache", signal: controller.signal });
      if (!response.ok) throw new Error("Företagsuttaget kunde inte hämtas (HTTP " + response.status + ").");
      data = validate(await response.json());
      renderSummary();
      renderSectors();
      renderCodes();
      renderReview();
      bindEvents();
      el("inventory-loading").hidden = true;
      el("inventory-content").hidden = false;
      if (location.hash === "#inventory-method") el("inventory-method-details").open = true;
    } catch (error) {
      el("inventory-loading").hidden = true;
      el("inventory-content").hidden = true;
      el("inventory-error").hidden = false;
      text("inventory-error-message", error.name === "AbortError" ? "Det tog för lång tid att hämta företagsuttaget. Försök igen." : error instanceof SyntaxError ? "Företagsuttaget kunde inte läsas. Försök igen senare." : error.message || "Ett oväntat fel uppstod vid laddningen.");
    } finally { clearTimeout(timer); }
  }
  el("inventory-retry").addEventListener("click", load);
  load();
})();
