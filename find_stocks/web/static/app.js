"use strict";
/* find-stocks Web-App: holt alles über /api vom lokalen Python-Server. */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const view = $("#view");
const S = { profile: null, tab: "heute", last: {}, overview: null, scan: null, positions: null, filter: "alle", charts: {} };
try {
  S.profile = localStorage.getItem("fs.profile"); S.tab = localStorage.getItem("fs.tab") || "heute";
  S.last = JSON.parse(localStorage.getItem("fs.last") || "{}") || {};
} catch (e) {}

/* ---------- Navigation: 5 Bereiche, jeder mit Unterteilen ----------
   S.tab ist die offene Seite (z. B. "sparplaene"), TOP ordnet jede Seite einem Bereich der Tableiste zu.
   Suche, Filter und Einstellungen sind Seiten ohne eigenen Tab. Begriffe: ETF-Basis = Welt-ETF und Sparpläne,
   Einzelaktien = der kleine Teil für die Signale (im Code weiter core/screener). */
const RECHNER_SEITEN = ["immobilie", "kredit", "ziel", "budget", "vorsorge", "absicherung"];
const TOP = {
  heute: { pages: [["heute", ""]] },
  depot: { title: "Depot", sub: "Was du besitzt und wo es steht", pages: [["depot", "Übersicht"], ["rendite", "Rendite"], ["verteilung", "Verteilung"], ["sparplaene", "Sparpläne"], ["aktivitaet", "Buchungen"], ["termine", "Termine"], ["steuer", "Steuer"], ["vermoegen", "Gesamtvermögen"]] },
  screener: { title: "Aktien-Ideen", sub: "Kaufsignale für Einzelaktien, der kleine Teil neben deiner ETF-Basis", pages: [["signale", "Signale"], ["pruefung", "Prüfung"], ["watch", "Watchlist"], ["lernen", "Regeltests"]] },
  markt: { title: "Markt", sub: "Wie es draußen aussieht, unabhängig von deinem Depot", pages: [["zinsen", "Marktlage"], ["heatmap", "Heatmap"], ["news", "News"]] },
  planen: { title: "Planen", sub: "Aufteilung, Einzahlungen und Rechner, alles mit deinen Annahmen", pages: [["planen", "Aufteilung"], ["einzahlung", "Einzahlung"], ["check", "Kosten-Check"],
    ["immobilie", "Immobilie"], ["kredit", "Kredit"], ["ziel", "Ziel"], ["budget", "Budget"], ["vorsorge", "Vorsorge"], ["absicherung", "Absicherung"]] },
};
const OLD_PAGES = { start: "heute", markt: "zinsen", kaufmiete: "immobilie", vermietung: "immobilie", kern: "planen" };   // gespeicherte Seiten aus der Zeit vor dem Umbau
if (S.tab === "vermietung") rechnerSpeichern("immobilie", { modus: "vermietung" });   // Seite hieß früher so, jetzt Modus von Immobilie
S.tab = OLD_PAGES[S.tab] || S.tab;
for (const k of Object.keys(S.last)) S.last[k] = (k === "rechner" && OLD_PAGES[S.last[k]]) || S.last[k];
const topOf = (page) => Object.keys(TOP).find((k) => TOP[k].pages.some(([p]) => p === page)) || null;
// Kopf einer Bereichsseite: Titel, Untertitel und die Unterteile als Umschalter.
// Die Rechner stehen unter Planen als ein Knopf „Rechner“ mit eigener zweiter Zeile.
function head(page) {
  const top = topOf(page), t = TOP[top];
  const btn = (k, l, on) => `<button data-page="${k}" class="${on ? "on" : ""}">${l}</button>`;
  const inR = RECHNER_SEITEN.includes(page);
  const main = t.pages.filter(([k]) => !RECHNER_SEITEN.includes(k)).map(([k, l]) => btn(k, l, k === page))
    .concat(top === "planen" ? [btn(inR ? page : (S.last.rechner || RECHNER_SEITEN[0]), "Rechner", inR)] : []).join("");
  const sub = inR ? `<div class="toolbar subnav-bar"><div class="segmented subnav">${t.pages.filter(([k]) => RECHNER_SEITEN.includes(k)).map(([k, l]) => btn(k, l, k === page)).join("")}</div></div>` : "";
  return `<h1 class="page">${esc(t.title)}</h1><p class="page-sub">${esc(t.sub)}${GLOSSAR_AREAS.includes(top) ? ` · <button class="link-btn" data-glossar type="button">Begriffe erklärt</button>` : ""}</p>
    <div class="toolbar subnav-bar"><div class="segmented subnav">${main}</div></div>${sub}`;
}
// Kurze Erklärungen für Begriffe, die in der App öfter vorkommen
const GLOSSAR_AREAS = ["depot", "screener", "markt", "planen"];
const GLOSSAR = [
  ["ETF-Basis", "Der große, ruhige Teil deines Geldes: Welt-ETF über Sparpläne und ETF-Käufe, dazu Gold. Er läuft einfach weiter."],
  ["Einzelaktien", "Der kleine Teil für die Kaufsignale der App: Cash des Profils plus Aktien und Knock-outs. Er darf eine selbst gesetzte Grenze nicht überschreiten."],
  ["Grenze", "Höchstanteil der Einzelaktien am Ganzen. Liegen sie darüber, geht neues Geld in die ETF-Basis und im Dezember wird umgeschichtet."],
  ["200-Tage-Linie (MA200)", "Durchschnittskurs der letzten 200 Handelstage. Liegt der Index darüber, gilt der Trend als intakt."],
  ["Aufwärtstrend, nervös", "Der Index liegt über (Aufwärtstrend) oder unter (Abwärtstrend) seiner 200-Tage-Linie. Nervös heißt: Er schwankt gerade stärker als üblich."],
  ["Index-Ampel", "Ein Schalter unter Einstellungen › Kauf- und Verkaufsregeln: keine neuen Käufe, solange der Index des Landes unter seiner 200-Tage-Linie liegt."],
  ["Konjunktur-Ampel", "Monatlicher Hinweis aus Arbeitslosigkeit und S&P-500-Trend. Eine Warnung kommt erst, wenn beides schlecht ist. Nur Information für die ETF-Basis."],
  ["Beleg im Markt", "Ob die Regel der Signale im Rückblick mehr brachte als ein Index-ETF desselben Markts mit Dividenden. „Nicht belegt“ heißt: Es ist kein verlässlicher Vorteil messbar."],
  ["Risikoklasse", "Wie stark eine Aktie schwankt, von niedrig bis sehr hoch: typische Tagesschwankung, Kurslücken und Handelsumsatz."],
  ["Stop", "Kurs, bei dem eine Position verkauft wird, um den Verlust zu begrenzen. Beim Broker als Stop-Loss setzen."],
  ["R und R:R", "R ist der Abstand vom Einstieg zum Anfangs-Stop, also das Risiko je Aktie. R:R 1 : 2 heißt: möglicher Gewinn ist doppelt so groß wie das Risiko."],
  ["Halteband", "Ausstieg bei mittelfristigen Signalen: verkauft wird, wenn die Aktie in der Rangliste zu weit nach hinten fällt, nicht über einen nachgezogenen Stop."],
  ["ATR", "Typische Tagesschwankung der Aktie (Durchschnitt der letzten 14 oder 22 Handelstage). Stops und Trailing rechnen in Vielfachen davon, damit ruhige und wilde Aktien passende Abstände bekommen."],
  ["Trailing-Stop", "Stop, der dem Kurs nach oben folgt (hier im Abstand eines Vielfachen der ATR) und nie sinkt."],
  ["Trailing-Take-Profit", "Statt eines festen Kursziels: Ab einem Gewinnziel folgt der Stop enger. Der Gewinn läuft weiter, bis der Kurs um den Abstand vom Hoch zurückfällt."],
  ["Knock-out", "Hebelpapier, mit dem die App Short-Signale umsetzt. Wird bei Erreichen der Schwelle wertlos."],
];
function showGlossar() {
  openSheet(`<div class="sheet-head"><div><h2>Begriffe erklärt</h2><p>Kurz und ohne Fachchinesisch</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="rows" style="padding:0 18px 18px">${GLOSSAR.map(([k, t]) => `<div class="row" style="align-items:flex-start"><span class="k" style="color:inherit"><b>${esc(k)}</b><br><span class="mut">${esc(t)}</span></span></div>`).join("")}</div>`);
}
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = (d) => new Intl.NumberFormat("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d });
const num = (v, d = 2) => (v == null || Number.isNaN(v) ? "–" : nf(d).format(v).replace("-", "−"));
const eur = (v) => (v == null ? "–" : nf(2).format(v).replace("-", "−") + " €");
const pct = (v, d = 1) => { if (v == null) return "–"; const r = +(+v).toFixed(d); return (r > 0 ? "+" : r < 0 ? "−" : "") + nf(d).format(Math.abs(r)) + " %"; };
// Kurz-Zeichen je Handelswährung (wie markets.SYMBOL); unbekannte Währung: Kürzel selbst
const CUR = { EUR: "€", USD: "$", GBp: "p", GBP: "£", JPY: "¥", HKD: "HK$", SGD: "S$", AUD: "A$", CAD: "C$", CHF: "CHF",
  SEK: "skr", DKK: "dkr", NOK: "nkr", INR: "₹", KRW: "₩", TWD: "NT$", CNY: "CN¥" };
const CUR_NAME = { USD: "US-Dollar", EUR: "Euro", GBp: "Pence", GBP: "Pfund", JPY: "Yen", HKD: "Hongkong-Dollar",
  SGD: "Singapur-Dollar", AUD: "Austral-Dollar", CAD: "Kanada-Dollar", CHF: "Franken", SEK: "Schwedische Kronen",
  DKK: "Dänische Kronen", NOK: "Norwegische Kronen", INR: "Rupien", KRW: "Won", TWD: "Taiwan-Dollar", CNY: "Renminbi" };
const cur = (c) => CUR[c] || c || "€";
// Märkte wie markets.py (Reihenfolge wie dort), Kurzname für Auswahllisten
const MARKETS = [["us", "USA"], ["de", "Deutschland/Euro-Großwerte"], ["us_mid", "USA Mittelwerte"], ["us_small", "USA Nebenwerte"],
  ["eu", "Euro-Länder"], ["uk", "Großbritannien"], ["ch_nord", "Schweiz/Skandinavien"], ["jp", "Japan"], ["au", "Australien"],
  ["ca", "Kanada"], ["cn", "China (HK)"], ["asien", "Hongkong/Singapur"], ["in", "Indien"], ["kr", "Südkorea"], ["tw", "Taiwan"]];
// 1 € in Fremdwährung: Pence laufen über das Pfund
const fxLine = (ccy, fx) => (ccy === "GBp" ? `1 € = ${num(1 / fx / 100, 4)} £` : `1 € = ${num(1 / fx, ccy === "KRW" || ccy === "JPY" || ccy === "INR" ? 2 : 4)} ${cur(ccy)}`);
// US-Werte: Kurs in Dollar plus Euro-Wert wie beim Broker (Dollar ÷ Euro-Dollar-Kurs vom selben Tag)
const px2 = (v, ccy, fx) => (v == null ? "–" : ccy && ccy !== "EUR" && fx ? `${num(v)} ${cur(ccy)} <span class="mut">≈ ${num(v * fx)} €</span>` : `${num(v)} ${cur(ccy)}`);
const dmy = (iso) => (iso ? String(iso).slice(0, 10).split("-").reverse().join(".") : "–");   // 2026-12-24 → 24.12.2026
const when = (iso) => {
  if (!iso) return "";
  const d = new Date(iso), now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  return sameDay ? d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" }) : d.toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" });
};

const ICON = {
  arrow: '<svg class="arrow" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M8 16 16 8M9.5 8H16v6.5"/></svg>',
  close: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M6 6l12 12M18 6 6 18"/></svg>',
  copy: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="8.5" y="8.5" width="11" height="11" rx="3"/><path d="M15.5 8.5V7a2.5 2.5 0 0 0-2.5-2.5H7A2.5 2.5 0 0 0 4.5 7v6A2.5 2.5 0 0 0 7 15.5h1.5"/></svg>',
  signal: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M12 12h.01M8.5 8.5a5 5 0 0 0 0 7M15.5 8.5a5 5 0 0 1 0 7M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8"/></svg>',
  shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"><path d="M12 3.5 19 6v5.5c0 4.3-3 7.5-7 9-4-1.5-7-4.7-7-9V6z"/></svg>',
  clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>',
  layers: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"><path d="m12 4 8.5 4.5L12 13 3.5 8.5z"/><path d="m3.5 12.5 8.5 4.5 8.5-4.5"/></svg>',
  refresh: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4.5v4h-4"/></svg>',
};

// Server mit Login (Phase D): CSRF-Token aus dem Cookie bei jedem POST mitschicken; ohne Sitzung zur Anmeldung.
const csrfToken = () => (document.cookie.match(/(?:^|; )fs_csrf=([^;]*)/) || [])[1] || "";
// Gleiche Anfrage, die noch läuft (Doppelklick auf „Verkauf eintragen“): auf deren Antwort warten statt zweimal buchen
const PENDING_POSTS = new Map();
function api(path, opts = {}) {
  if (!opts.body) return apiFetch(path, opts);
  const key = path + "\n" + JSON.stringify(opts.body);
  if (!PENDING_POSTS.has(key)) PENDING_POSTS.set(key, apiFetch(path, opts).finally(() => PENDING_POSTS.delete(key)));
  return PENDING_POSTS.get(key);
}
async function apiFetch(path, opts = {}) {
  const r = await fetch(path, opts.body ? { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken() }, body: JSON.stringify(opts.body) } : {});
  if (r.status === 401 && path.startsWith("/api/")) { location.href = "/anmelden.html"; throw new Error("Bitte anmelden"); }
  const j = await r.json().catch(() => ({ error: "Antwort unlesbar" }));
  if (!r.ok) { const e = new Error(j.error || r.statusText); e.data = j; throw e; }
  return j;
}
const q = (extra = "") => `profil=${encodeURIComponent(S.profile || "")}${extra}`;

function toast(msg) {
  const t = document.createElement("div");
  t.className = "toast"; t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), 3200);
}

/* ---------- Bausteine ---------- */

function bigNumber(v, unit = "%", d = 1) {
  if (v == null) return '<div class="big">–</div>';
  const s = nf(d).format(Math.abs(v)), i = s.lastIndexOf(",");
  const sign = v < 0 ? "−" : "";
  const whole = i >= 0 ? s.slice(0, i) : s, dec = i >= 0 ? s.slice(i) : "";
  return `<div class="big">${sign}${whole}<span class="dec">${dec}</span><span class="unit">${unit}</span></div>`;
}

function status(text, color) { return `<span class="status ${color}">${esc(text)}</span>`; }

// Kopf einer Karte: Titel, eine Zeile darunter, rechts ein Verweis. Pfeile stehen nur dort, wo es wirklich weitergeht.
const kopf = (title, sub = "", go = "", label = "") => `<div class="card-head"><div><h3 class="card-title">${title}</h3>${sub ? `<div class="card-sub">${sub}</div>` : ""}</div>${
  go ? `<button class="go" data-go="${go}" type="button">${label}${CHEV}</button>` : ""}</div>`;
// Name zuerst, Kürzel und Zusatz klein darunter
const nameCell = (name, sub = "") => `<span class="nm">${name}</span>${sub ? `<small class="ns">${sub}</small>` : ""}`;
const nameOf = (x) => shortName(x.name || x.ticker);
const tk = (x) => (nameOf(x) === x.ticker ? "" : esc(x.ticker));   // ohne Namen steht das Kürzel schon als Name da
const fact = (k, v, cls = "") => `<div><span class="k">${k}</span><span class="v ${cls}">${v}</span></div>`;
const vz = (v) => (v == null ? "" : v >= 0 ? "up" : "dn");   // Farbe nur für Gewinn, Verlust und Kursrichtung
// Kopf einer eingeklappten Karte (details.fold); der Pfeil dreht sich beim Öffnen
const foldHead = (title, sub = "") => `<span><span class="card-title">${title}</span>${sub ? `<span class="card-sub" style="display:block">${sub}</span>` : ""}</span>${CHEV}`;
// Zwei Spalten, jede stapelt ihre Karten für sich; am Handy untereinander
const cols = (left, right, wide = false) => `<div class="cols${wide ? " wide" : ""}"><div class="col">${left}</div><div class="col">${right}</div></div>`;
const ART = { etf: "ETF", fonds: "Fonds", etc: "ETC", etp: "ETP", aktie: "Aktie", knockout: "Knock-out" };
const artOf = (p) => ART[p.instrument] || (p.role === "hebel" ? "Hebelprodukt" : "Aktie");

// Chance-Risiko-Verhältnis (R:R): Abstand zum Ziel geteilt durch Abstand zum Stop, ab dem Einstiegs- bzw. aktuellen Kurs
function rr(entry, stop, target) {
  if (entry == null || stop == null || target == null) return null;
  const risk = Math.abs(entry - stop), reward = Math.abs(target - entry);
  return risk > 0 ? reward / risk : null;
}
const rrText = (v) => (v == null || !Number.isFinite(v) ? null : `1 : ${num(v, 1)}`);

function rangeBar(stop, price, target, side, labels = ["Stop", "Ziel"], note = "") {
  if (stop == null || price == null) return "";
  const t = target ?? (side === "long" ? price + 2 * Math.abs(price - stop) : price - 2 * Math.abs(price - stop));
  const lo = Math.min(stop, t), hi = Math.max(stop, t);
  let p = (price - lo) / (hi - lo || 1); p = Math.max(0, Math.min(1, p));
  const posFromStop = side === "long" ? p : 1 - p;
  const fillW = side === "long" ? p : 1 - p;
  return `<div class="range"><div class="range-labels"><span>${labels[0]}</span><span>${labels[1]}</span></div>
    <div class="range-track"><div class="range-fill ${posFromStop > 0.33 ? "ok" : ""}" style="width:${(fillW * 100).toFixed(1)}%"></div>
    <div class="range-dot" style="left:${(fillW * 100).toFixed(1)}%"></div></div><div class="range-ticks"></div>${note ? `<div class="range-note">${note}</div>` : ""}</div>`;
}

function sparkSVG(closes, stop, target) {
  if (!closes || closes.length < 2) return '<svg class="spark"></svg>';
  const W = 300, H = 74, pad = 4;
  const vals = closes.concat([stop, target].filter((x) => x != null));
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const y = (v) => H - pad - ((v - lo) / (hi - lo || 1)) * (H - 2 * pad);
  const x = (i) => (i / (closes.length - 1)) * W;
  const d = closes.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const id = "g" + Math.random().toString(36).slice(2, 8);
  const area = `${d} L${W},${H} L0,${H} Z`;
  const line = (v, col, dash) => v == null ? "" : `<line x1="0" x2="${W}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" stroke="${col}" stroke-width="1" stroke-dasharray="${dash}" opacity=".8"/>`;
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
    <defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".16"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>
    <path d="${area}" fill="url(#${id})"/>${line(stop, "rgba(233,160,95,.9)", "3 4")}${line(target, "rgba(255,255,255,.6)", "2 5")}
    <path d="${d}" fill="none" stroke="rgba(255,255,255,.85)" stroke-width="1.4" vector-effect="non-scaling-stroke"/>
    <circle cx="${W}" cy="${y(closes[closes.length - 1]).toFixed(1)}" r="3" fill="#fff"/></svg>`;
}

async function loadChart(ticker) {
  if (S.charts[ticker]) return S.charts[ticker];
  const c = await api(`/api/chart?ticker=${encodeURIComponent(ticker)}&days=130`);
  S.charts[ticker] = c.close; return c.close;
}
function hydrateCharts(root = view) {
  root.querySelectorAll("[data-chart]").forEach(async (el) => {
    try {
      const closes = await loadChart(el.dataset.chart);
      // Positionen ohne Stop (ETF langfristig) liefern "null": NaN würde die Skala zerstören, die Kurve wäre flach
      const lv = (v) => (v == null || v === "" || !isFinite(+v) ? null : +v);
      el.innerHTML = sparkSVG(closes, lv(el.dataset.stop), lv(el.dataset.target));
    } catch (e) { /* ohne Kurve weiter */ }
  });
}

/* ---------- Großer Chart (TradingView Lightweight Charts, Apache 2.0) ---------- */

const TV_RANGES = [["3M", 66], ["6M", 130], ["1J", 255], ["2J", 510], ["5J", 1260]];
function tvBlock(ticker, lv = {}) {
  const attrs = Object.entries(lv).filter(([, v]) => v != null).map(([k, v]) => `data-${k}="${v}"`).join(" ");
  return `<div class="tv-wrap" data-tv="${esc(ticker)}" ${attrs}>
    <div class="tv-tools">${TV_RANGES.map(([l, d]) => `<button data-days="${d}" class="${d === 255 ? "on" : ""}">${l}</button>`).join("")}
      <button class="vp-btn ${vpOn() ? "on" : ""}" title="Volumenprofil: bei welchen Kursen im gezeigten Zeitraum wie viel gehandelt wurde">Volumenprofil</button>
      <a class="tv-open" href="${tvLink(ticker)}" target="_blank" rel="noopener">In TradingView öffnen ↗</a>
      <span class="tv-legend">MA50 <i style="background:#e4c26b"></i> MA200 <i style="background:#7fb8ff"></i><span class="tv-own" hidden></span></span></div>
    <div class="tv-chart"></div><p class="tv-note vp-note" hidden></p><p class="tv-note" hidden></p></div>`;
}
function vpOn() {
  if (S.vpOff == null) { try { S.vpOff = localStorage.getItem("fs.vp") === "0"; } catch (e) { S.vpOff = false; } }
  return !S.vpOff;
}
// Volumenprofil: Tagesvolumen gleichmäßig auf die Preisstufen zwischen Tief und Hoch verteilt.
// POC = Stufe mit dem meisten Volumen, Value Area = kleinste Spanne um den POC mit 70 % des Volumens.
function volumeProfile(high, low, vol, bins = 32) {
  const idx = high.map((h, i) => i).filter((i) => high[i] != null && low[i] != null && vol[i] > 0);
  if (idx.length < 10) return null;
  const lo = Math.min(...idx.map((i) => low[i])), hi = Math.max(...idx.map((i) => high[i]));
  if (!(hi > lo)) return null;
  const step = (hi - lo) / bins, v = new Array(bins).fill(0);
  for (const i of idx) {
    const a = Math.max(0, Math.floor((low[i] - lo) / step)), b = Math.min(bins - 1, Math.floor((high[i] - lo) / step));
    for (let k = a; k <= b; k++) v[k] += vol[i] / (b - a + 1);
  }
  const total = v.reduce((x, y) => x + y, 0);
  let poc = v.indexOf(Math.max(...v)), va0 = poc, va1 = poc, sum = v[poc];
  while (sum < total * 0.7 && (va0 > 0 || va1 < bins - 1)) {
    const up = va1 < bins - 1 ? v[va1 + 1] : -1, dn = va0 > 0 ? v[va0 - 1] : -1;
    if (up >= dn) sum += v[++va1]; else sum += v[--va0];
  }
  return { lo, step, v, max: Math.max(...v), poc, pocPrice: lo + (poc + 0.5) * step,
           vaLow: lo + va0 * step, vaHigh: lo + (va1 + 1) * step, va0, va1 };
}
function tvLink(t) {
  const sym = t.endsWith(".DE") ? "XETR:" + t.slice(0, -3) : t.replace("-", ".");
  return "https://www.tradingview.com/chart/?symbol=" + encodeURIComponent(sym);
}
async function renderTV(wrap, days = 255) {
  const box = wrap.querySelector(".tv-chart");
  if (!window.LightweightCharts) { box.innerHTML = '<p class="reason">Chart-Bibliothek nicht geladen.</p>'; return; }
  const LW = window.LightweightCharts;
  const ds = wrap.dataset;
  // Trailing-Linie nur mit Horizont (Signal oder Position); mit Einstiegsdatum = nachgezogener Stop der Position
  const tq = ds.hz ? "&" + new URLSearchParams(Object.entries({ hz: ds.hz, k: ds.k, side: ds.side, entry_date: ds.entrydate,
    entry: ds.entrydate ? ds.entry : null, stop: ds.entrydate ? ds.stop0 : null }).filter(([, v]) => v != null && v !== "")).toString() : "";
  let d;
  try { d = await api(`/api/chart?ticker=${encodeURIComponent(ds.tv)}&days=${days}&full=1${tq}&${q()}`); }
  catch (e) { box.innerHTML = `<p class="reason">${esc(e.message)}</p>`; return; }
  if (!d.dates || !d.dates.length) { box.innerHTML = '<p class="reason">Keine Kurse.</p>'; return; }
  wrap._chart?.remove(); box.innerHTML = "";
  const chart = LW.createChart(box, {
    autoSize: true,
    layout: { background: { type: "solid", color: "transparent" }, textColor: "rgba(255,255,255,.55)", fontFamily: "Outfit, system-ui, sans-serif",
              panes: { separatorColor: "rgba(255,255,255,.08)", enableResize: false } },
    grid: { vertLines: { color: "rgba(255,255,255,.04)" }, horzLines: { color: "rgba(255,255,255,.05)" } },
    rightPriceScale: { borderColor: "rgba(255,255,255,.08)" },
    timeScale: { borderColor: "rgba(255,255,255,.08)" },
    crosshair: { mode: LW.CrosshairMode.Normal },
    localization: { locale: "de-DE", priceFormatter: (p) => nf(2).format(p) },
  });
  wrap._chart = chart;
  const T = d.dates;
  const pts = (arr) => arr.map((v, i) => (v == null ? { time: T[i] } : { time: T[i], value: v }));
  const candles = chart.addSeries(LW.CandlestickSeries, {
    upColor: "#86d3a6", downColor: "#e5544f", wickUpColor: "#86d3a6", wickDownColor: "#e5544f", borderVisible: false });
  candles.setData(T.map((t, i) => ({ time: t, open: d.open[i], high: d.high[i], low: d.low[i], close: d.close[i] }))
    .filter((c) => c.open != null && c.close != null));
  const vol = chart.addSeries(LW.HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
  vol.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  vol.setData(T.map((t, i) => ({ time: t, value: d.volume[i] || 0,
    color: (d.close[i] ?? 0) >= (d.open[i] ?? 0) ? "rgba(134,211,166,.28)" : "rgba(229,84,79,.28)" })));
  const line = (data, color, pane = 0, extra = {}) => {
    const s = chart.addSeries(LW.LineSeries, { color, lineWidth: 1.5, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, ...extra }, pane);
    s.setData(pts(data)); return s;
  };
  line(d.ma50, "#e4c26b"); line(d.ma200, "#7fb8ff");
  const lvl = (price, title, color, style = 2) => price && candles.createPriceLine({ price: +price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title });
  lvl(wrap.dataset.entry, "Einstieg", "rgba(255,255,255,.7)", 0);
  const sameMax = wrap.dataset.limit && wrap.dataset.max && Math.abs(+wrap.dataset.limit - +wrap.dataset.max) < 1e-6;
  lvl(wrap.dataset.limit, sameMax ? "Limit = Grenze" : "Limit", sameMax ? "#e48b45" : "rgba(255,255,255,.55)", sameMax ? 1 : 2);
  if (!sameMax) lvl(wrap.dataset.max, "nicht über", "#e48b45", 1);
  lvl(wrap.dataset.stop, "Stop", "#e5544f", 2);
  // Ziel mit Abstand in %: nur ein festes Ziel ist ein Verkaufsziel. Ohne festes Ziel (Mittel, Halteband) eine
  // Orientierung: Ø-Gewinner-Trade aus dem Backtest × Schwankung der Aktie gegen ihren Markt. Kein Verkaufskurs.
  const ref = +(ds.entry || ds.limit || ds.ref || 0), sgn = ds.side === "short" ? -1 : 1;
  const pctTo = (x) => (ref ? ` ${(x / ref - 1) * 100 >= 0 ? "+" : ""}${nf(1).format((x / ref - 1) * 100)} %` : "");
  if (ds.target) lvl(ds.target, "Ziel" + pctTo(+ds.target), "#86d3a6", 2);
  else if (ds.avgwin && ref) {
    const sc = +ds.volscale || 1, t = ref * (1 + sgn * +ds.avgwin * sc / 100);
    lvl(t, (ds.volscale ? "Orientierung" : "Ø Gewinner") + " (kein Ziel)" + pctTo(t), "rgba(134,211,166,.6)", 3);
  }
  // Trailing-Stop mit aktuellem Wert an der Preisachse
  const note = wrap.querySelector(".tv-note:not(.vp-note)");
  if (d.trail && d.trail.some((v) => v != null)) {
    const own = trailPlan(), rules = d.trail_rules || [];
    const info = !d.trail_strategy, col = info ? "rgba(255,255,255,.45)" : "#e48b45";
    line(d.trail, col, 0, { lineWidth: 1.5, lineStyle: info ? 1 : 0, lineType: LW.LineType.WithSteps,
      lastValueVisible: true, title: info ? "Trailing (Info)" : "Trailing" });
    const now = [...d.trail].reverse().find((v) => v != null);
    const k = nf(1).format(d.trail_k), cu = ds.cur ? " " + ds.cur : "";
    note.innerHTML = info
      ? `<i style="background:${col}"></i>Trailing-Stop ${k} × ATR nur zur Info: aktuell <b>${nf(2).format(now)}${cu}</b>. Deine Strategie (Mittel) nutzt ihn nicht: fester Stop beim Broker, Ausstieg über das Halteband. Im Backtest war der feste Stop hier besser.`
      : own ? `<i style="background:${col}"></i>${ds.entrydate ? "Dein nachgezogener Stop seit dem Einstieg" : "Wo dein nachgezogener Stop liegen würde"}: aktuell <b>${nf(2).format(now)}${cu}</b>. Regeln aus deinen Einstellungen: ${rules.map((r) => `${r.name} ${trailAb(r.ab_r)} mit ${nf(1).format(r.k)} × ATR`).join(", ")}. Der Stop sinkt nie.`
      : `<i style="background:${col}"></i>Trailing-Stop ${ds.entrydate ? "seit Einstieg" : `(${sgn > 0 ? "Hoch" : "Tief"} der letzten ${d.trail_lookback} Tage ${sgn > 0 ? "−" : "+"} ${k} × ATR)`}: aktuell <b>${nf(2).format(now)}${cu}</b>. ${ds.entrydate
        ? "Das ist der Stop nach den Regeln der Strategie. Beim Broker als festen Stop nachtragen, wenn deine Nachzieh-Regel einen neuen Stop ergibt."
        : `Nach dem Kauf gilt zuerst der feste Stop${ds.stop ? ` (${nf(2).format(+ds.stop)}${cu})` : ""}; die App zieht ihn dann ${d.trail_from_r > 0 ? `ab +${nf(0).format(d.trail_from_r)} R Gewinn ` : ""}zu dieser Linie nach, nie zurück.`}`;
    note.hidden = false;
  } else if (note) note.hidden = true;
  // Eigene Buchungen als Markierung: K = Kauf, V = Verkauf, D = Dividende (aus dem Depot, je Profil)
  const own = wrap.querySelector(".tv-own");
  const tr = (d.trades || []).filter((x) => x.date >= T[0]);
  if (tr.length && LW.createSeriesMarkers) {
    const MK = { kauf: ["K", "belowBar", "arrowUp", "rgba(255,255,255,.85)"], verkauf: ["V", "aboveBar", "arrowDown", "#e48b45"],
                 dividende: ["D", "belowBar", "circle", "#7fb8ff"] };
    LW.createSeriesMarkers(candles, tr.map((x) => { const [txt, position, shape, color] = MK[x.action]; return { time: x.date, position, shape, color, text: txt }; }));
    const n = (a) => tr.filter((x) => x.action === a).length;
    own.textContent = [n("kauf") && `K = Kauf (${n("kauf")})`, n("verkauf") && `V = Verkauf (${n("verkauf")})`, n("dividende") && `D = Dividende (${n("dividende")})`].filter(Boolean).join(" · ");
    own.title = tr.map((x) => `${x.booked}: ${x.action === "kauf" ? "Kauf" : x.action === "verkauf" ? "Verkauf" : "Dividende"} ${num(x.shares, 3)} × ${nf(2).format(x.price)}${ds.cur ? " " + ds.cur : ""}`).join("\n");
    own.hidden = false;
  } else if (own) own.hidden = true;
  lvl(wrap.dataset.above, "Alarm über", "#86d3a6", 1);
  lvl(wrap.dataset.below, "Alarm unter", "#e48b45", 1);
  // RSI-Pane
  const rsi = line(d.rsi14, "#c9a7ff", 1, { lastValueVisible: true,
    autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }) });
  rsi.createPriceLine({ price: 70, color: "rgba(255,255,255,.25)", lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
  rsi.createPriceLine({ price: 30, color: "rgba(255,255,255,.25)", lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
  // MACD-Pane
  const hist = chart.addSeries(LW.HistogramSeries, { lastValueVisible: false, priceLineVisible: false }, 2);
  hist.setData(T.map((t, i) => (d.macd_hist[i] == null ? { time: t } : { time: t, value: d.macd_hist[i],
    color: d.macd_hist[i] >= 0 ? "rgba(134,211,166,.55)" : "rgba(229,84,79,.55)" })));
  line(d.macd, "rgba(255,255,255,.8)", 2); line(d.macd_signal, "#e48b45", 2);
  // Volumenprofil als Balken rechts im Kurs-Bereich, folgt Zoom und Skala
  const vp = volumeProfile(d.high, d.low, d.volume);
  let pocLine = null;
  const ov = document.createElement("div"); ov.className = "vp-layer"; box.appendChild(ov);
  wrap._vpDraw = () => {
    if (wrap._chart !== chart) return;   // Fenster schon zu oder neuer Zeitraum: Chart ist entfernt
    if (pocLine) { candles.removePriceLine(pocLine); pocLine = null; }
    if (!vp || S.vpOff || !box.isConnected) { ov.innerHTML = ""; return; }
    if (!pocLine) pocLine = candles.createPriceLine({ price: vp.pocPrice, color: "rgba(201,167,255,.75)", lineWidth: 1, lineStyle: 0, axisLabelVisible: true, title: "meistgehandelt" });
    const right = chart.priceScale("right").width(), wmax = Math.max(60, (box.clientWidth - right) * 0.35);
    let html = "";
    vp.v.forEach((x, k) => {
      const y0 = candles.priceToCoordinate(vp.lo + (k + 1) * vp.step), y1 = candles.priceToCoordinate(vp.lo + k * vp.step);
      if (y0 == null || y1 == null) return;
      const inVa = k >= vp.va0 && k <= vp.va1;
      html += `<i style="top:${Math.min(y0, y1) + 0.5}px;height:${Math.max(1, Math.abs(y1 - y0) - 1)}px;width:${(x / vp.max * wmax).toFixed(1)}px;right:${right}px;background:${k === vp.poc ? "rgba(201,167,255,.55)" : inVa ? "rgba(201,167,255,.34)" : "rgba(255,255,255,.18)"}"></i>`;
    });
    ov.innerHTML = html;
  };
  const vpNote = wrap.querySelector(".vp-note");
  if (vpNote) {
    vpNote.hidden = !vp;
    if (vp) vpNote.innerHTML = `<i style="background:rgba(201,167,255,.75)"></i>Volumenprofil im gezeigten Zeitraum: meistgehandelt bei <b>${nf(2).format(vp.pocPrice)}</b>, 70 % des Volumens zwischen ${nf(2).format(vp.vaLow)} und ${nf(2).format(vp.vaHigh)}. Solche Zonen wirken oft als Unterstützung oder Widerstand, sicher ist das nicht.`;
  }
  chart.timeScale().subscribeVisibleLogicalRangeChange(() => requestAnimationFrame(() => wrap._vpDraw?.()));
  wrap._vpRO?.disconnect();
  wrap._vpRO = new ResizeObserver(() => requestAnimationFrame(() => wrap._vpDraw?.())); wrap._vpRO.observe(box);
  const panes = chart.panes();
  const sf = [4.2, 1.1, 1.3];
  panes.forEach((p, i) => p.setStretchFactor?.(sf[i] ?? 1));
  chart.timeScale().fitContent();
  setTimeout(() => wrap._vpDraw?.(), 60);
}
function hydrateTV(root) {
  root.querySelectorAll("[data-tv]").forEach((wrap) => {
    renderTV(wrap);
    wrap.querySelectorAll(".tv-tools button[data-days]").forEach((b) => b.addEventListener("click", () => {
      wrap.querySelectorAll(".tv-tools button[data-days]").forEach((x) => x.classList.toggle("on", x === b));
      renderTV(wrap, +b.dataset.days);
    }));
    const vb = wrap.querySelector(".vp-btn");
    vb?.addEventListener("click", () => {
      S.vpOff = !S.vpOff; try { localStorage.setItem("fs.vp", S.vpOff ? "0" : "1"); } catch (e) {}
      vb.classList.toggle("on", !S.vpOff); wrap._vpDraw?.();
    });
  });
}

function techRows(t, cur_) {
  if (!t || !Object.keys(t).length) return "";
  const row = (k, v) => (v == null ? "" : `<div class="row"><span class="k">${k}</span><span class="v">${v}</span></div>`);
  const rsiTxt = (v) => v == null ? null : `${num(v, 0)}${v > 70 ? " · überkauft" : v < 30 ? " · überverkauft" : ""}`;
  const macdTxt = t.macd_hist == null ? null : (t.macd_hist > 0 ? "über Signallinie (positiv)" : "unter Signallinie (negativ)");
  const pc = (v) => (v == null ? null : pct(v));
  const big = (v) => v == null ? null : v >= 1e9 ? nf(1).format(v / 1e9) + " Mrd." : nf(0).format(v / 1e6) + " Mio.";
  const ratio = (v) => (v == null ? null : nf(1).format(v * 100) + " %");
  return `<div class="sub"><div class="sub-title">Technik</div><div class="rows">
    ${row("RSI 14", rsiTxt(t.rsi14))}${row("MACD (12/26/9)", macdTxt)}
    ${row("Abstand MA50", pc(t.dist_ma50))}${row("Abstand MA200", pc(t.dist_ma200))}
    ${row("Unter 52-Wochen-Hoch", t.below_high_pct == null ? null : nf(1).format(t.below_high_pct) + " %")}
    ${row("Momentum 12-1", t.mom_12_1 == null ? null : pct(t.mom_12_1 * 100))}
    ${row("Volumen vs. 20 Tage", t.vol_ratio == null ? null : nf(1).format(t.vol_ratio) + "×")}
    ${row("ATR (Tagesschwankung)", t.atr_pct == null ? null : nf(1).format(t.atr_pct) + " %")}
  </div>
  <p class="reason" style="padding:0">RSI und MACD zählen nicht im Ranking. Einzige Regel aus dem Backtest: Ausbrüche mit RSI über 80 werden nicht gekauft.</p></div>
  ${["gross_margin","roe","price_to_book","forward_pe","market_cap"].some((k) => t[k] != null) ? `<div class="sub"><div class="sub-title">Fundamental</div><div class="rows">
    ${row("Bruttomarge", ratio(t.gross_margin))}${row("Eigenkapitalrendite", ratio(t.roe))}${row("Gesamtkapitalrendite", ratio(t.roa))}
    ${row("KGV erwartet", t.forward_pe == null ? null : nf(1).format(t.forward_pe))}${row("Kurs/Buchwert", t.price_to_book == null ? null : nf(1).format(t.price_to_book))}
    ${row("Leerverkauft (Float)", ratio(t.short_pct_float))}${row("Beta", t.beta == null ? null : nf(2).format(t.beta))}
    ${row("Börsenwert", big(t.market_cap) ? big(t.market_cap) + " " + cur_ : null)}</div></div>` : ""}`;
}

// Trend eines Index in Worten; Farbe nur für die Richtung
const trendText = (st) => `${st.bull ? "Aufwärtstrend" : "Abwärtstrend"}${st.nervous || st.rebound ? ", nervös" : ""}`;
const jahresSchwankung = (st) => `${num(st.vol20 * 100, 0)} %`;
const TREND_PFEIL = { true: '<svg class="trend up" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 18 18 6M9 6h9v9"/></svg>',
  false: '<svg class="trend dn" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 9v9H9"/></svg>' };

/* ---------- Marktlage: Trend, Konjunktur, Zinsen ---------- */

const marketName = (m) => (MARKETS.find((x) => x[0] === m) || [m, String(m).toUpperCase()])[1];
const marketKnown = (st) => !!st && st.vol20 != null;
const marketsUp = (mk) => { const known = MARKETS.map((x) => x[0]).filter((m) => marketKnown(mk[m])); return { n: known.length, up: known.filter((m) => mk[m].bull).length }; };
const INDEX_NAME = { us: "S&P 500", de: "DAX" };
// Alle Märkte des Signal-Scans in einer Tabelle, gleiche Regel überall: Index gegen seine 200-Tage-Linie
function trendCard(o) {
  const mk = o.markets || {}, keys = MARKETS.map((x) => x[0]).filter((m) => mk[m]), k = marketsUp(mk);
  if (!keys.length) return `<article class="card">${kopf("Trend der Märkte", "Noch keine Daten. Sie kommen mit dem nächsten Tageslauf.")}</article>`;
  const rang = (m) => (m === "us" ? 0 : m === "de" ? 1 : !marketKnown(mk[m]) ? 4 : mk[m].bull ? 2 : 3);
  keys.sort((a, b) => rang(a) - rang(b));   // Reihenfolge innerhalb einer Gruppe wie in MARKETS
  return `<article class="card">${kopf("Trend der Märkte", `${k.up} von ${k.n} Indizes stehen über ihrer 200-Tage-Linie`)}
    <table class="t lead trend-t"><thead><tr><th>Markt</th><th class="l">Trend</th><th class="opt">Schwankung</th></tr></thead><tbody>
    ${keys.map((m) => `<tr><td>${nameCell(esc(marketName(m)), esc(INDEX_NAME[m] || ""))}</td>${marketKnown(mk[m])
      ? `<td class="l txt"><span class="trend-w">${TREND_PFEIL[!!mk[m].bull]}${mk[m].bull ? "Aufwärtstrend" : "Abwärtstrend"}</span>${mk[m].nervous || mk[m].rebound ? ", nervös" : ""}${mk[m].rebound ? '<small class="ns warn">Erholung nach Absturz, Momentum anfällig</small>' : ""}<small class="ns nur-schmal">Schwankung ${jahresSchwankung(mk[m])}</small></td><td class="opt">${jahresSchwankung(mk[m])}</td>`
      : '<td class="l mut">keine Daten</td><td class="opt">–</td>'}</tr>`).join("")}</tbody></table>
    <p class="foot-note">Aufwärtstrend heißt, der Index schließt über dem Schnitt der letzten 200 Handelstage. Nervös heißt, er schwankt stärker als üblich. Schwankung: aufs Jahr gerechnet, aus den letzten 20 Handelstagen.</p>
  </article>`;
}
function ratesCard(o) {
  const rt = o.rates || {}, mac = o.macro || {}, warn = (x) => (x ? ' class="warn"' : "");
  const wert = (v, einheit, d = 2, plus = false) => (v == null ? "–" : `${plus && v > 0 ? "+" : ""}${num(v, d)}${einheit}`);
  const seit = (v, t) => (v ? `<small class="ns">${v > 0 ? "+" : ""}${num(v)} in ${t} Monaten</small>` : "");
  const stand = mac.caution || rt.eu_stress ? status("Vorsicht", "orange") : mac.available || rt.available ? status("ruhig", "grey") : status("keine Daten", "grey");
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Zinsen, Kredit, Inflation</h3><div class="card-sub">Euroraum und USA. Quellen: EZB, FRED, Yahoo</div></div>${stand}</div>
    <table class="t lead"><thead><tr><th>Kennzahl</th><th>Euroraum</th><th>USA</th></tr></thead><tbody>
      <tr><td>Leitzins</td><td>${wert(rt.ecb, " %")}${seit(rt.ecb_change_6m, 6)}</td><td>${wert(rt.fed, " %")}</td></tr>
      <tr><td>Anleihe 10 Jahre</td><td>${rt.eu10 != null ? wert(rt.eu10, " %") : rt.bund10 != null ? `${wert(rt.bund10, " %")}<small class="ns">Bund, Monatswert</small>` : "–"}</td><td>${wert(mac.us10y, " %")}${mac.rates_rising ? '<small class="ns warn">steigend</small>' : ""}</td></tr>
      <tr><td>Zinskurve, 10 Jahre minus 3 Monate</td><td${warn(rt.eu_curve < 0)}>${wert(rt.eu_curve, " PP", 2, true)}</td><td${warn(mac.curve_inverted)}>${wert(mac.curve, " PP", 2, true)}</td></tr>
      <tr><td>Kreditaufschlag für schwache Firmen</td><td${warn(rt.eu_stress)}>${wert(rt.hy_eu, " PP")}${seit(rt.hy_eu_change_3m, 3)}</td><td${warn(mac.credit_stress)}>${rt.hy_us == null && mac.credit_stress ? "angespannt" : wert(rt.hy_us, " PP")}${seit(rt.hy_us_change_3m, 3)}</td></tr>
      <tr><td>Inflation zum Vorjahr</td><td>${wert(rt.infl_eu, " %", 1)}</td><td>${wert(rt.infl_us, " %", 1)}</td></tr>
      <tr><td>Angst-Index VIX</td><td>–</td><td${warn(mac.vix_high)}>${wert(mac.vix, "", 1)}</td></tr>
    </tbody></table>
    <p class="foot-note">Nur zur Einordnung. „Vorsicht“ macht die Positionslimits eine Stufe enger. Das ist nicht getestet; allein schützten Zinskurve und Kreditaufschlag im Test (Runde 11) nicht. PP sind Prozentpunkte.${rt.available ? "" : " Euro-Zinsen kommen mit dem nächsten Tageslauf."}</p>
  </article>`;
}
// Konjunktur-Ampel (im Code makro_ampel): Hinweis für die ETF-Basis, steht unter Markt › Marktlage
function makroCard(o) {
  const amp = o.makro_ampel || {}, sub = "Warnt vor längeren Schwächephasen des S&amp;P 500. Hinweis für die ETF-Basis";
  if (!amp.available) return `<article class="card">${kopf("Konjunktur-Ampel", sub)}<div class="hero"><span class="side">Noch keine Daten</span></div>
    <p class="reason">Die Werte kommen mit dem nächsten Tageslauf${o.auto_time ? ` um ${esc(o.auto_time)} Uhr` : ""}.</p></article>`;
  const zeile = (k, v, schlecht, z = "") => `<div class="row"><span class="k">${k}${z ? `<br><small class="mut">${z}</small>` : ""}</span><span class="v${schlecht ? " warn" : ""}">${v}</span></div>`;
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Konjunktur-Ampel</h3><div class="card-sub">${sub}</div></div>${amp.risk_off ? status("Warnung", "orange") : status("keine Warnung", "grey")}</div>
    <div class="rows">
      ${zeile("Arbeitslosigkeit USA", `${num(amp.unrate, 1)} %, ${amp.unrate_rising ? "steigt" : "stabil"}`, amp.unrate_rising, `Schnitt der letzten 12 Monate ${num(amp.unrate_mean12, 1)} %`)}
      ${zeile("S&amp;P 500", `${amp.index_below ? "unter" : "über"} der 200-Tage-Linie`, amp.index_below)}</div>
    <p class="reason">${esc(amp.text)}. Eine Warnung kommt erst, wenn beides zutrifft.</p>
    ${amp.decided_on ? `<p class="reason">Entschieden wird einmal im Monat, zuletzt am ${dmy(amp.decided_on)}, wieder am ${dmy(amp.next_check)}.${amp.today ? ` Tageswert vom ${dmy(amp.today.date)}, nur zur Info: ${esc(amp.today.text)}.` : ""}</p>` : ""}
    <details class="more-alerts"><summary>Was der Test dazu sagt</summary><p class="reason">${esc(amp.evidence)}</p>
      ${amp.info ? `<p class="reason">Nur zur Info, allein im Test ohne Schutz: Sahm-Regel ${amp.info.sahm != null ? num(amp.info.sahm, 2) : "–"} (Warnung ab 0,5), Baa-Aufschlag ${amp.info.baa != null ? num(amp.info.baa) + " PP" : "–"}, Zinskurve ${amp.info.curve != null ? num(amp.info.curve) + " PP" : "–"}.</p>` : ""}</details>
  </article>`;
}
function tageslaufCard(o) {
  const job = o.job || {};
  return `<article class="card">
    <div class="card-head"><div><h3 class="card-title">Tageslauf</h3><div class="card-sub" id="job-sub">${job.running ? esc(job.step) : o.last_auto ? "zuletzt " + new Date(o.last_auto).toLocaleString("de-DE") + (o.last_auto_seconds ? ` · Dauer ${Math.max(1, Math.round(o.last_auto_seconds / 60))} Min.` : "") : "noch nicht gelaufen"}</div></div>${job.running ? '<span class="spin"></span>' : ""}</div>
    <p class="card-sub" style="margin-top:12px;line-height:1.5">Der Tageslauf lädt alle Märkte, prüft deine Positionen und sucht neue Signale.${o.auto_time ? ` Er startet werktags um ${esc(o.auto_time)} Uhr von selbst, solange die App läuft.` : ""} ${job.error ? '<span class="warn">' + esc(job.error) + "</span>" : ""}</p>
    ${job.warning ? `<p class="foot-note">${esc(job.warning)}</p>` : ""}
    <div class="btn-row">
      <button class="btn ghost" id="quick-prices" ${job.running ? "disabled" : ""}>${ICON.refresh} Depotkurse aktualisieren</button>
      <button class="btn ghost" id="run" ${job.running ? "disabled" : ""}>Tageslauf starten</button>
    </div>
  </article>`;
}
function bindTageslauf() {
  $("#run")?.addEventListener("click", async () => {
    try { await api("/api/run", { body: { news: true } }); toast("Tageslauf gestartet"); pollJob(); }
    catch (e) { toast(e.message); }
  });
  $("#quick-prices")?.addEventListener("click", refreshDepotPrices);
}

/* ---------- Heute: Gesamtwert, was zu tun ist, Verlauf, Positionen, Signale, Termine, Watchlist ---------- */
async function renderHeute() {
  const o = S.overview;
  if (!o || !o.profile) {
    view.innerHTML = `<h1 class="page">Willkommen</h1><p class="page-sub">Lege zuerst ein Profil mit Startkapital an.</p>${profileForm()}`;
    bindProfileForm(); return;
  }
  const job = o.job || {}, p = o.profile, up = marketsUp(o.markets || {});
  const hour = new Date().getHours();
  const lauf = job.running ? esc(job.step) : o.last_auto ? "Tageslauf zuletzt " + new Date(o.last_auto).toLocaleString("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) + " Uhr"
    : o.auto_time ? `Tageslauf werktags ${esc(o.auto_time)} Uhr` : "Tageslauf noch nicht gelaufen";
  view.innerHTML = `
  <h1 class="page">Guten ${hour < 11 ? "Morgen" : hour < 18 ? "Tag" : "Abend"}</h1>
  <p class="page-sub">${o.last_price_date ? `Kurse vom ${dmy(o.last_price_date)}` : "Noch keine Kurse geladen"} · <span id="job-sub">${lauf}</span>${up.n ? ` · <button class="link-btn" data-go="zinsen" type="button">${up.up} von ${up.n} Märkten im Aufwärtstrend</button>` : ""}</p>
  <div class="quick">
    <button class="pill-btn" id="quick-prices" ${job.running ? "disabled" : ""}>Kurse aktualisieren</button>
    <button class="pill-btn" id="h-import">Abrechnung einlesen</button>
    <button class="pill-btn" data-go="watch" title="Kursalarme setzt du in der Watchlist">Kursalarm setzen</button>
  </div>
  <div class="cockpit" id="h-cockpit">
    <div class="cp-col">
      <article class="card" id="h-total">${kopf("Gesamt", "Depot", "depot", "Zum Depot")}
        <div class="hero"><span id="h-big">${bigNumber(o.equity, "€", 2)}</span><span class="side ${vz(o.pnl_pct)}">${pct(o.pnl_pct)} im Depot seit Start</span></div>
        <div class="facts" id="h-facts">${fact("Depot", eur(o.equity))}${fact("Davon Cash", eur(p.cash))}</div>
        <div id="h-kern"></div>
      </article>
      <article class="card" id="h-verlauf">${kopf("Depot gegen Welt-ETF", "Gleiche Einzahlungen in beiden", "rendite", "Rendite")}
        <div id="h-verlauf-body"><div class="skeleton" style="height:150px"></div></div></article>
      <article class="card" id="h-pos">${kopf("Positionen", `${o.positions ?? 0} im Depot`, "depot", "Alle Details")}
        <div id="h-pos-rows"><div class="skeleton" style="height:90px"></div></div></article>
    </div>
    <div class="cp-col">
      <article class="card" id="h-alerts"></article>
      <article class="card" id="h-sig">${kopf("Neue Signale", "Aus dem letzten Scan", "signale", "Alle")}
        <div id="h-sig-rows"><div class="skeleton" style="height:90px"></div></div></article>
      <article class="card" id="h-dates">${kopf("Nächste Termine", "", "termine", "Alle")}
        <div id="h-dates-rows"><div class="skeleton" style="height:60px"></div></div></article>
      <article class="card" id="h-watch">${kopf("Watchlist", "Veränderung zum Vortag", "watch", "Alle")}
        <div id="h-watch-rows"><div class="skeleton" style="height:60px"></div></div></article>
    </div>
  </div>
  <p class="foot-note">${esc(o.disclaimer)}</p>`;
  bindTageslauf();
  drawHeuteTodo(S.positions);
  $("#h-import").addEventListener("click", openTrImport);
  const profile = S.profile;
  const here = () => S.tab === "heute" && S.profile === profile && $("#h-total");
  // Jede Karte lädt für sich: eine langsame Quelle (Scan) hält die anderen nicht auf
  api(`/api/positions?${q()}`).then((ps) => { if (here()) { S.positions = ps; drawHeutePositions(ps); drawHeuteTodo(ps); } })
    .catch((e) => { if (here()) $("#h-pos-rows").innerHTML = `<div class="empty">${esc(e.message)}</div>`; });
  (S.scan ? Promise.resolve(S.scan) : api(`/api/scan?${q()}`)).then((sc) => { if (here()) { S.scan = sc; drawHeuteSignals(sc); } })
    .catch((e) => { if (here()) $("#h-sig-rows").innerHTML = `<div class="empty">Scan nicht geladen: ${esc(e.message)}</div>`; });
  api(`/api/watchlist?${q("&leicht=1")}`).then((ws) => { if (here()) { S.watchRows = ws; drawHeuteWatch(ws); } })
    .catch((e) => { if (here()) $("#h-watch-rows").innerHTML = `<div class="empty">${esc(e.message)}</div>`; });
  api(`/api/rendite?${q()}`).then((r) => { if (here()) drawHeuteVerlauf(r); })
    .catch((e) => { if (here()) $("#h-verlauf-body").innerHTML = `<div class="empty">${esc(e.message)}</div>`; });
  const [kp, cal, plans] = await Promise.all([api(`/api/kernplan?${q()}`).catch(() => null), api(`/api/calendar?${q()}`).catch(() => []), api(`/api/plans?${q()}`).catch(() => null)]);
  if (!here()) return;
  if (kp) {
    const n = kp.now, st = kp.settings, sp = n.screener_pct;
    if (plans?.value) {
      $("#h-big").innerHTML = bigNumber(n.total, "€", 2);
      $("#h-total .card-sub").textContent = "Depot und Sparpläne zusammen";
      $("#h-facts").innerHTML = fact("Depot", eur(o.equity)) + fact("Sparpläne", eur(plans.value)) + fact("Davon Cash", eur(p.cash));
    }
    $("#h-kern").innerHTML = splitBar(sp, n.total, st.max_pct, st.max_pct_own)
      + (st.max_pct_own && sp != null && sp > st.max_pct + 0.05 ? `<p class="warn-line">Einzelaktien liegen über deiner Grenze. Die Rechnung dazu steht unter <button class="link-btn" data-go="planen" type="button">Planen › Aufteilung</button>.</p>` : "");
  }
  const dated = [];
  (plans?.plans || []).forEach((pl) => pl.next && dated.push({ date: pl.next, text: `Sparplan ${esc(shortName(pl.name))}`, sub: eur(pl.amount) }));
  (Array.isArray(cal) ? cal : cal.events || []).forEach((e) => e.date && dated.push({ date: e.date, text: esc([e.name || e.ticker, e.kind === "Termin" && (e.name || e.ticker) ? "" : e.kind].filter(Boolean).join(": ") || "Termin"),
    sub: { depot: "im Depot", watch: "auf der Watchlist", signal: "aktuelles Signal", makro: "" }[e.group] || "" }));
  dated.sort((x, y) => String(x.date).localeCompare(String(y.date)));
  $("#h-dates-rows").innerHTML = dated.length ? dated.slice(0, 5).map((d) => `<div class="li"><span>${nameCell(d.text, d.sub)}</span><span class="r">${tagMonat(d.date)}</span></div>`).join("")
    : '<div class="empty" style="padding:10px 0">Keine Termine in den nächsten Wochen.</div>';
}
const tagMonat = (d) => new Date(d).toLocaleDateString("de-DE", { day: "numeric", month: "short" });

// Aufteilung des Geldes als Balken mit deiner Grenze, überall mit denselben Farben
function splitBar(sp, total, max, own = true) {
  return `<div class="kbar" role="img" aria-label="Aufteilung: ETF-Basis ${sp != null ? num(100 - sp, 0) : "–"} %, Einzelaktien ${sp != null ? num(sp, 0) : "–"} %"><i style="width:${total > 0 ? 100 - (sp || 0) : 100}%;background:${C_CORE}"></i><i style="width:${sp || 0}%;background:${C_SCR}"></i>
      <b class="kmark" style="left:${100 - max}%" title="Grenze für Einzelaktien ${num(max, 0)} %"></b></div>
    <div class="cmp-legend dots"><span><i style="background:${C_CORE}"></i>ETF-Basis ${sp != null ? num(100 - sp, 0) + " %" : "–"}</span><span><i style="background:${C_SCR}"></i>Einzelaktien mit Cash ${sp != null ? num(sp, 0) + " %" : "–"}</span><span>${own ? "Deine Grenze" : "Grenze (Startwert)"} ${num(max, 0)} %</span></div>`;
}

// Vorauswahl: der längste Zeitraum, in dem kaum Geld kam oder ging. Sonst zeigt die Kurve vor allem die Einzahlungen
const zeitraum = (r, key) => r.periods.find((p) => p.key === key)
  || [...r.periods].sort((x, y) => x.start.localeCompare(y.start)).find((p) => Math.abs(p.flows) < p.value_end / 2) || r.periods.at(-1);
const gegenEtf = (w) => (w.etf?.gain == null ? null : w.gain - w.etf.gain);   // Gewinn im Depot minus Gewinn im Welt-ETF
// Depotverlauf gegen den Welt-ETF mit denselben Einzahlungen (Daten wie Depot › Rendite)
function drawHeuteVerlauf(r, key) {
  const box = $("#h-verlauf-body");
  if (!box) return;
  const s = r.series;
  if (!s || !s.etf || !r.periods.length) {
    box.innerHTML = `<div class="empty" style="padding:10px 0">${esc(s && !s.etf ? "Für den Welt-ETF sind noch keine Kurse geladen." : r.note)}</div>`;
    return;
  }
  const sel = zeitraum(r, key), e = sel.etf, diff = gegenEtf(sel);
  box.innerHTML = `<div class="btn-row chips-row">${r.periods.map((p) => `<button class="fchip${p.key === sel.key ? " on" : ""}" data-hk="${p.key}" aria-pressed="${p.key === sel.key}" type="button">${esc(p.label)}</button>`).join("")}</div>
    <div class="facts">${fact("Depot", pct(sel.ttwror * 100), vz(sel.ttwror))}${fact("Welt-ETF", e?.ttwror == null ? "–" : pct(e.ttwror * 100), vz(e?.ttwror))}${fact("Unterschied", diff == null ? "–" : signEur(diff), vz(diff))}</div>
    <div class="proj" id="h-vchart"></div>
    <div class="cmp-legend dots"><span><i style="background:rgba(255,255,255,.85)"></i>Depot</span><span><i style="background:rgba(255,255,255,.45)"></i>Welt-ETF, gestrichelt</span></div>`;
  box.querySelectorAll("[data-hk]").forEach((b) => b.addEventListener("click", () => drawHeuteVerlauf(r, b.dataset.hk)));
  verlaufChart($("#h-vchart"), r, sel);
}
function verlaufChart(el, r, sel) {
  const s = r.series, idx = s.dates.map((d, i) => i).filter((i) => s.dates[i] >= sel.start && s.dates[i] <= sel.end);
  const lbl = idx.map((i) => new Date(s.dates[i]).toLocaleDateString("de-DE", idx.length > 70 ? { month: "short", year: "2-digit" } : { day: "2-digit", month: "2-digit" }));
  drawLines(el, lbl, [...(s.etf ? [{ v: idx.map((i) => s.etf[i]), c: "rgba(255,255,255,.45)", dash: true }] : []), { v: idx.map((i) => s.value[i]), c: "rgba(255,255,255,.85)" }], { fit: true });
}

// Abstand zum Stop in Worten; Orange nur, wenn der Kurs schon darunter liegt
function stopLage(p, kurz = false) {
  if (p.stop == null) return '<span class="mut">kein Stop</span>';
  if (!p.price) return '<span class="mut">–</span>';
  // über dem Stop: so weit darf der Kurs noch fallen; unter dem Stop: so weit liegt er schon darunter
  const weg = p.side !== "short" ? p.price - p.stop : p.stop - p.price, d = weg / (weg > 0 ? p.price : p.stop) * 100;
  return d <= 0 ? `<span class="warn">${kurz ? "unterschritten" : `${num(-d, 1)} % ${p.side !== "short" ? "darunter" : "darüber"}`}</span>` : `<span class="mut">${num(d, 1)} % ${kurz ? "entfernt" : "Abstand"}</span>`;
}

// Positionen als Tabelle: Wert, Ergebnis und Abstand zum Stop
function drawHeutePositions(ps) {
  const box = $("#h-pos-rows");
  if (!box) return;
  if (!ps.length) {
    box.innerHTML = `<div class="empty" style="padding:10px 0">Noch keine offenen Positionen.
      <div class="btn-row" style="justify-content:center;margin-top:12px"><button class="btn ghost" data-page="signale" type="button">Zu den Signalen</button></div></div>`;
    return;
  }
  box.innerHTML = `<table class="t lead"><thead><tr><th>Name</th><th>Wert</th><th>Seit Kauf</th><th class="opt">Stop</th></tr></thead><tbody>
    ${sortBy(ps, regelRang, 1).map((x) => `<tr class="tap" data-hp="${ps.indexOf(x)}"><td>${nameCell(esc(nameOf(x)), [artOf(x), tk(x), x.side === "short" ? "Short" : ""].filter(Boolean).join(" · "))}${x.data_issue ? `<small class="ns warn">${esc(x.data_issue)}</small>` : ""}</td>
      <td>${x.value_eur != null ? eur(x.value_eur) : "kein Kurs"}</td><td class="${vz(x.pnl_pct)}">${pct(x.pnl_pct)}</td><td class="opt">${stopLage(x, true)}</td></tr>`).join("")}</tbody></table>`;
  box.querySelectorAll("[data-hp]").forEach((el) => el.addEventListener("click", () => openPosition(ps[+el.dataset.hp])));
}

// „Zu tun“: Positionen, bei denen gerade eine deiner Regeln greift. Sie bleiben stehen, bis es erledigt ist.
// Dazu ungelesene Hinweise zu Stop und Verkauf, die davon noch nicht abgedeckt sind.
const TODO_AKTION = ["verkaufen", "teilverkauf", "stop"];
const deText = (s) => String(s ?? "").replace(/(\d)\.(\d{2})(?![\d.])/g, "$1,$2");   // „157.74“ aus Servertexten
function drawHeuteTodo(ps) {
  const box = $("#h-alerts"), o = S.overview;
  if (!box || !o) return;
  const live = (ps || []).filter((p) => TODO_AKTION.includes(p.action)), done = new Set(live.map((p) => p.ticker));
  const isTodo = (a) => !a.seen && (a.level === "sell" || a.kind === "stop" || a.kind === "verkauf") && !done.has(a.ticker);
  const hints = (o.alerts || []).filter(isTodo).slice(0, 6), other = (o.alerts || []).filter((a) => !isTodo(a) && !(done.has(a.ticker) && !a.seen)).slice(0, 8);
  const pos = (tk) => (ps || []).find((p) => p.ticker === tk);
  const zeile = (titel, text, knopf) => `<div class="todo"><span class="dot"></span><div><b>${titel}</b><p>${text}</p><div class="todo-b">${knopf}</div></div></div>`;
  const liveRow = (p) => {
    const i = ps.indexOf(p), name = esc(nameOf(p)), long = p.side !== "short", d = p.stop != null && p.price ? (long ? p.stop - p.price : p.price - p.stop) / p.stop * 100 : null;
    if (p.action === "stop") return zeile(`${name}: ${RULE_STATE.stop}`, `Von ${num(p.stop)} auf ${num(p.new_stop)} ${esc(cur(p.currency))}. Danach auch beim Broker ändern.`, `<button class="btn small ghost" data-todo="${i}">Stop ansehen</button>`);
    if (p.action === "teilverkauf") return zeile(`${name}: ${RULE_STATE.teilverkauf}`, esc(deText(p.reason)), `<button class="btn small" data-todo="${i}">Teilverkauf prüfen</button>`);
    return zeile(`${name}: ${d > 0 ? `Stop ist ${long ? "unterschritten" : "überschritten"}` : RULE_STATE.verkaufen}`,
      d > 0 ? `Kurs ${num(d, 1)} % ${long ? "unter" : "über"} dem Stop bei ${num(p.stop)} ${esc(cur(p.currency))}. Deine Regel meldet einen Verkauf.` : esc(deText(p.reason)), `<button class="btn small" data-todo="${i}">Verkauf prüfen</button>`);
  };
  const hintRow = (a) => { const p = pos(a.ticker); return zeile(esc(p ? a.title.replace(a.ticker, nameOf(p)) : a.title), esc(deText(a.detail)),
    `${p ? `<button class="btn small ghost" data-todo="${ps.indexOf(p)}">Ansehen</button>` : ""}<button class="btn small ghost" data-seen="${a.id}">Erledigt</button>`); };
  const n = live.length + hints.length, offen = (ps || []).filter((x) => x.data_issue).length;   // „nichts offen“ wäre sonst falsch beruhigend
  const neu = other.filter((a) => !a.seen).length;
  $("#h-cockpit")?.classList.toggle("hat-todo", n + offen > 0);
  box.innerHTML = `${kopf("Zu tun", n ? `${n} ${n === 1 ? "Punkt" : "Punkte"} aus deinem Depot` : ps ? "Nichts offen" : "Positionen werden geprüft …")}
    ${offen ? `<div class="warn-line" id="h-ungeprueft">${offen} Position${offen === 1 ? "" : "en"} nicht geprüft: Kursdaten fehlen oder sind nicht verlässlich. Kurs und Stop beim Broker prüfen.</div>` : ""}
    ${live.map(liveRow).join("")}${hints.map(hintRow).join("")}
    ${n || !ps ? "" : '<p class="card-sub" style="margin-top:10px">Keine Regel ausgelöst. Ausgelöste Regeln und neue Stops erscheinen hier.</p>'}
    ${other.length ? `<details class="more-alerts"><summary>Weitere Hinweise: ${other.length}${neu ? `, davon ${neu} neu` : ""}</summary>${other.map(alertRow).join("")}
      ${neu ? '<div class="btn-row"><button class="btn small ghost" data-seen="">Alle als gelesen markieren</button></div>' : ""}</details>` : ""}`;
  box.querySelectorAll("[data-todo]").forEach((b) => b.addEventListener("click", () => openPosition(ps[+b.dataset.todo])));
  box.querySelectorAll("[data-seen]").forEach((b) => b.addEventListener("click", () => { b.disabled = true; markSeen(+b.dataset.seen || null).catch((e) => toast(e.message)); }));
}

// Signale kurz: was die Regel heute zeigt, ohne Stückzahl (die rechnet jeder im Signal-Blatt selbst)
function drawHeuteSignals(sc) {
  const box = $("#h-sig-rows");
  if (!box) return;
  const all = sc?.cands || [], ok = all.filter((c) => c.rule_ok !== false), off = all.length - ok.length;
  const sub = $("#h-sig .card-sub");
  if (sub && sc?.time) sub.innerHTML = `Scan vom ${zeitDe(sc.time)}${sc.stand?.alt ? ' · <span class="warn">Kurse veraltet</span>' : ""}`;
  const unbelegt = ok.filter((c) => c.market_evidence === "nicht belegt").length;
  box.innerHTML = (ok.length ? ok.slice(0, 4).map((c) => `<button class="li tap" data-hs="${all.indexOf(c)}" type="button"><span>${nameCell(`${esc(nameOf(c))}${c.side === "short" ? " (Short)" : ""}`, `${esc(hzKurz(c))} · Stop ${num(c.stop)} ${esc(cur(c.currency))}`)}</span>
      <span class="r">${num(c.price)} ${esc(cur(c.currency))}</span></button>`).join("") : '<div class="empty" style="padding:10px 0">Heute keine Signale, bei denen die Regel greift.</div>')
    + (ok.length > 4 || off ? `<p class="foot-note" style="margin:10px 0 0">${[ok.length > 4 ? `${ok.length - 4} weitere unter Aktien-Ideen` : "", off ? `${off} weitere, bei denen die Regel heute nicht greift` : ""].filter(Boolean).join(", ")}.</p>` : "")
    + (unbelegt ? `<p class="foot-note" style="margin:10px 0 0">Bei ${unbelegt === ok.length ? (ok.length === 1 ? "diesem Signal" : "allen Signalen") : `${unbelegt} von ${ok.length} Signalen`} ist nicht belegt, dass die Regel im Markt der Aktie einen Index-ETF schlägt.</p>` : "");
  box.querySelectorAll("[data-hs]").forEach((el) => el.addEventListener("click", () => openSignal(all[+el.dataset.hs])));
}
const HZ_KURZ = { kurz: "Kurz", swing: "Swing", mittel: "Mittel" };
const hzKurz = (c) => HZ_KURZ[c.horizon] || c.horizon_label || "";

// Kursdatum nur nennen, wenn der Kurs alt ist; „Heute“ bleibt dann leer
const kursAlt = (w) => (w.price_stale ? `<small class="cp-sub" style="color:var(--orange)">vom ${tagDe(w.price_date)}</small>` : "");

function drawHeuteWatch(ws) {
  const box = $("#h-watch-rows");
  if (!box) return;
  if (!ws.length) { box.innerHTML = '<div class="empty" style="padding:10px 0">Noch nichts auf der Watchlist.</div>'; return; }
  const rows = [...ws].sort((a, b) => (b.triggered ? 1 : 0) - (a.triggered ? 1 : 0)).slice(0, 5);   // ausgelöste Alarme zuerst
  box.innerHTML = rows.map((w) => `<button class="li tap" data-hw="${ws.indexOf(w)}" type="button"><span>${nameCell(esc(nameOf(w)), `${w.price == null ? "kein Kurs" : `${num(w.price)} ${esc(cur(w.currency))}`}${w.triggered ? ' · <span class="warn">Kursalarm ausgelöst</span>' : w.signal ? " · aktuelles Signal" : ""}`)}${kursAlt(w)}</span>
      <span class="r ${vz(w.change_pct)}">${pct(w.change_pct)}</span></button>`).join("")
    + (ws.length > 5 ? `<p class="foot-note" style="margin:10px 0 0">${ws.length - 5} weitere auf der Watchlist.</p>` : "");
  box.querySelectorAll("[data-hw]").forEach((el) => el.addEventListener("click", () => openWatch(ws[+el.dataset.hw])));
}

function alertRow(a) {
  return `<div class="alert ${esc(a.level)} ${a.seen ? "" : "unseen"}"><span class="dot"></span>
    <div><div class="t">${esc(a.title)}</div>${a.detail ? `<div class="d">${esc(deText(a.detail))}</div>` : ""}</div>
    <span class="time">${when(a.created)}</span></div>`;
}
// Einen Hinweis (id) oder alle des Profils als gelesen speichern
async function markSeen(id = null) { await api("/api/alerts/seen", { body: { profil: S.profile, ...(id ? { id } : {}) } }); await refreshOverview(); }

let jobTimer = null;
async function refreshDepotPrices(event) {
  const button = event.currentTarget;
  button.disabled = true;
  const fullRun = $("#run");
  if (fullRun) fullRun.disabled = true;
  try {
    await api("/api/run/prices", { body: { profil: S.profile } });
    toast("Kursabruf für Depot, Sparpläne und Watchlist gestartet");
    pollJob();
  } catch (e) {
    toast(e.message);
    button.disabled = false;
    if (fullRun) fullRun.disabled = false;
  }
}

function pollJob() {
  clearInterval(jobTimer);
  jobTimer = setInterval(async () => {
    const j = await api("/api/job");
    if (S.overview) S.overview.job = j;
    if (j.mode === "backtest" && $("#bt-box")) $("#bt-box").innerHTML = backtestRunHtml(S.btRows);
    if (!j.running) {
      clearInterval(jobTimer);
      if (j.mode === "view-prices") return;
      if (j.mode === "backtest") {
        S.scan = null; S.hscan = null; S.scrData = null;
        toast(j.error ? "Backtest abgebrochen" : j.warning || j.step || "Backtest fertig");
        await refreshOverview();
        if (S.tab === "lernen") renderLernen();   // neue Trefferquoten und Depot-Simulation zeigen
        return;
      }
      if (j.mode === "pruefung") {   // nur Kennzahlen: Scan, Depot und Screener bleiben gültig
        toast(j.error || j.warning || j.step);
        if (S.tab === "pruefung") renderPruefung();
        return;
      }
      S.scan = null; S.hscan = null; S.positions = null; S.scrData = null; S.search = null;
      await refreshOverview();
      if (["heute", "depot"].includes(S.tab)) PAGES[S.tab]();   // neue Kurse gleich zeigen
      const message = j.mode === "prices" ? (j.error || [j.step, j.warning].filter(Boolean).join(" · "))
        : (j.error ? "Tageslauf mit Fehler beendet" : "Tageslauf fertig");
      toast(message);
    }
    else if ($("#job-sub")) { $("#job-sub").textContent = j.step; }
  }, 2500);
}

/* ---------- Signale ---------- */

// Aktien filtern nach Kennzahlen (und Frag den Screener): erreichbar über den Filter-Knopf in der Suche
function renderFilter() {
  view.innerHTML = `<button class="pill-btn back-btn" data-go="suche"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.5 5.5 8 12l6.5 6.5"/></svg>Zur Suche</button>
    <h1 class="page">Aktien filtern</h1><p class="page-sub">Alle Aktien aus S&amp;P 500, Nasdaq 100 und den DAX-Indizes nach Kennzahlen</p><div id="scr"></div>`;
  return renderScreener($("#scr"));
}

async function renderSignale(force = false) {
  view.innerHTML = `${head("signale")}<div id="sig-bar"></div><div id="bullf"></div><div id="list">${'<div class="skeleton"></div>'.repeat(3)}</div>`;
  drawSigBar();
  drawBull();
  try {
    if (S.hz) {   // gewählter Horizont: eigener Scan, Standard-Scan (S.scan) bleibt unberührt
      if (!S.hscan || S.hscan.horizon !== S.hz || force) {
        ($("#list") || {}).innerHTML = `<div class="empty"><span class="spin"></span><br><br>Scan für ${esc(HZ_KURZ[S.hz] || S.hz)} läuft, etwa eine halbe Minute …</div>`;
        S.hscan = await api(`/api/scan?${q(`&horizont=${S.hz}` + (force ? "&refresh=1" : ""))}`);
      }
    } else if (!S.scan || force) {
      if (force) ($("#list") || {}).innerHTML = `<div class="empty"><span class="spin"></span><br><br>Scan läuft, das dauert bei 600 Aktien etwa eine halbe Minute …</div>`;
      S.scan = await api(`/api/scan?${q(force ? "&refresh=1" : "")}`);
    }
    if (!$("#list")) return;   // Tab inzwischen gewechselt
    drawSignals();
  } catch (e) { ($("#list") || {}).innerHTML = `<div class="empty">Scan fehlgeschlagen: ${esc(e.message)}</div>`; }
}

// Eine Zeile zum Einstellen: Horizont, Auswahl, Sortierung und der Bullenfilter als „Weitere Filter“
const SIG_FILTER = [["alle", "Alle Signale"], ["belegt", "Ohne „nicht belegt“"], ["regel", "Regel erfüllt"], ["long", "Long"], ["short", "Short"]];
function drawSigBar() {
  const box = $("#sig-bar"); if (!box) return;
  const sf = sortPref("signale", { k: "score", dir: 1 }), sel = (id, opts, cur0) => `<select id="${id}" class="pill-btn">${opts.map(([v, l]) => `<option value="${v}" ${cur0 === v ? "selected" : ""}>${l}</option>`).join("")}</select>`;
  const n = BULL_F.filter(([k]) => bullPref()[k]).length;
  box.innerHTML = `<button class="pill-btn bar-auf" type="button" aria-expanded="${!!S.barAuf}">Filter und Sortierung</button>` + sortBar("ssort", SIGNAL_SORT, sf,
    `<label>Horizont ${sel("hzsel", [["", "Automatisch"], ...Object.entries(HZ_KURZ)], S.hz || "")}</label><label>Zeigen ${sel("fsel", SIG_FILTER, S.filter)}</label>`,
    `<button class="pill-btn${n || S.bullOpen ? " on" : ""}" id="bull-auf" type="button" aria-expanded="${!!S.bullOpen}">Weitere Filter${n ? ` (${n})` : ""}</button><button class="pill-btn push" id="rescan" type="button">Neu scannen</button>`);
  $("#ssort").classList.toggle("auf", !!S.barAuf);
  $(".bar-auf").addEventListener("click", (e) => { S.barAuf = !S.barAuf; e.currentTarget.setAttribute("aria-expanded", S.barAuf); $("#ssort").classList.toggle("auf", S.barAuf); });
  $("#fsel").addEventListener("change", (e) => { S.filter = e.target.value; drawSignals(); });
  $("#hzsel").addEventListener("change", (e) => { S.hz = e.target.value; S.hscan = null; renderSignale(); });
  $("#rescan").addEventListener("click", () => renderSignale(true));
  $("#bull-auf").addEventListener("click", () => { S.bullOpen = !S.bullOpen; drawSigBar(); drawBull(); });
  bindSortBar("ssort", sf, (k) => (SIGNAL_SORT.find((c) => c[0] === k) || SIGNAL_SORT[0])[3], () => { drawSigBar(); drawSignals(); });
}

// Signale sortieren. "Score" ist die Reihenfolge des Scanners (Composite-Score).
const SIGNAL_SORT = [
  ["score", "Score", null, 1],
  ["comp_rank", "Rang", (c) => c.comp_rank, -1],
  ["crv", "Chance-Risiko", (c) => c.crv_net ?? rr(c.entry_limit ?? c.price, c.stop, c.tp1 ?? c.tp2), -1],
  ["bt", "Backtest Ø netto", (c) => c.stats?.avg_net_pct, -1],
  ["name", "Name", (c) => (c.name || c.ticker).toLowerCase(), 1],
];

// Stand der Signale: Kursdatum und Scanzeit in der Karte, veraltet zusätzlich als Warnung oben (Urteil kommt vom Server)
function standText(scan) {
  const s = scan.stand || {};
  return `${s.bis ? `Schlusskurse vom ${s.von === s.bis ? "" : `${tagDe(s.von)} bis `}${tagDe(s.bis)}` : "Kein Kursdatum"}, Scan vom ${scan.time ? zeitDe(scan.time) : "–"}`;
}
function signalStand(scan) {
  return scan.stand?.alt ? `<div class="warn-line" style="margin:0 4px 12px">Veraltet: ${standText(scan)}. Kurse und Stops können überholt sein. Neue Kurse lädt der Tageslauf (Einstellungen › App).</div>` : "";
}

function drawSignals() {
  const scan = S.hz ? S.hscan : S.scan;
  const list = $("#list"); if (!list || !scan) return;
  let cs = scan.cands || [];
  let evHidden = 0;
  if (S.filter === "belegt") {
    const beforeEv = cs.length;
    cs = cs.filter((c) => c.evidence !== "nicht belegt" && c.market_evidence !== "nicht belegt");
    evHidden = beforeEv - cs.length;
  }
  if (S.filter === "long" || S.filter === "short") cs = cs.filter((c) => c.side === S.filter);
  const bf = bullPref(), before = cs.length;
  cs = cs.filter((c) => bullOk(c, bf));
  const bullHidden = before - cs.length;
  const sf = sortPref("signale", { k: "score", dir: 1 });
  const scol = SIGNAL_SORT.find((c) => c[0] === sf.k) || SIGNAL_SORT[0];
  // Signale sind für alle gleich (keine Stückzahl, keine Depot-Limits): gesperrt nur, wenn die Regel heute nicht greift
  const ok = cs.filter((c) => c.rule_ok !== false);
  const buy = scol[2] ? sortBy(ok, scol[2], sf.dir) : (sf.dir < 0 ? ok.reverse() : ok), blocked = S.filter === "regel" ? [] : cs.filter((c) => c.rule_ok === false);
  const dw = scan.info?.data_warning, dd = scan.info?.dropped?.dropped_data || 0,
    db = scan.info?.dropped?.dropped_broker || 0;
  const neg = cs.filter((c) => (c.warnings || []).some((w) => w.startsWith("Backtest negativ"))).length;
  const shorts = buy.some((c) => c.side === "short");
  const leer = cs.length ? "Bei allen Signalen greift die Regel heute nicht (siehe unten)." : evHidden ? "Alle heutigen Signale hatten den Status „nicht belegt“ („Alle Signale“ zeigt sie)."
    : scan.info?.scanned ? "Keine Aktie erfüllt heute die Regeln." : "Es wurde keine Aktie geprüft, weil keine brauchbaren Kurse gespeichert sind. Das ist kein Urteil über den Markt.";
  const zusatz = [scan.info?.scanned ? `${scan.info.scanned} Aktien geprüft` : "", evHidden ? `${evHidden} mit Status „nicht belegt“ ausgeblendet` : "", dd ? `${dd} ausgelassen, weil Kursdaten veraltet, lückenhaft oder eingefroren sind` : "",
    db ? `${db} ausgeblendet, die es bei Trade Republic nicht gibt` : ""].filter(Boolean).join(", ");
  list.innerHTML = signalStand(scan) + (dw ? `<div class="warn-line" style="margin:0 4px 12px">${esc(dw)}</div>` : "") + bullLine(bf, bullHidden) +
    `<article class="card">${kopf(buy.length ? `${buy.length} ${shorts ? (buy.length === 1 ? "Signal" : "Signale") : buy.length === 1 ? "Kaufsignal" : "Kaufsignale"}` : "Heute keine Signale", standText(scan))}
      ${buy.length ? `<table class="t lead sig-t"><thead><tr><th>Aktie</th><th>Kurs</th><th>Stop</th><th>Abstand</th><th>Risikoklasse</th><th>Beleg im Markt</th><th></th></tr></thead><tbody>${buy.map(signalRow).join("")}</tbody></table>` : `<div class="empty">${leer}</div>`}
      ${neg ? `<div class="warn-line">${neg} dieser Signale kommen aus Regeln, die im Backtest für diesen Horizont nach Kosten Geld verloren haben.</div>` : ""}
      ${zusatz ? `<p class="foot-note">${zusatz}.</p>` : ""}</article>` +
    (S.filter === "short" && !cs.length ? shortEmptyNote(scan) : "") +
    (blocked.length ? `<article class="card">${kopf(`Gesperrt: ${blocked.length} ${blocked.length === 1 ? "Signal" : "Signale"}`, "Die Regel greift heute nicht, deshalb kein Kauf nach Regel")}
      ${blocked.map((c) => `<button class="li tap" data-b="${cs.indexOf(c)}" type="button"><span>${nameCell(esc(nameOf(c)), esc(c.ticker))}</span><span class="r warn" style="white-space:normal">${esc(c.rule_note || "Regel greift nicht")}</span></button>`).join("")}</article>` : "") +
    `<div id="near"></div>` + signalLegende(buy) + offenlegungCard(scan.offenlegung);
  drawNearSignals();
  list.querySelectorAll("[data-i]").forEach((el) => el.addEventListener("click", () => openSignal(buy[+el.dataset.i])));
  list.querySelectorAll("[data-b]").forEach((el) => el.addEventListener("click", () => openSignal(cs[+el.dataset.b])));
}

// Was unter jedem Signal gleich ist, steht einmal hier: Reihenfolge, Beleg, Risikoklasse und das Testergebnis der Regel
function signalLegende(list) {
  if (!list.length) return "";
  const regeln = new Map();
  list.forEach((c) => regeln.set([c.setup, c.horizon, c.side].join("|"), c));
  // Der Backtest zählt alle Märkte des Scans zusammen, „Beleg im Markt“ jeden Markt für sich
  const bt = (c) => { const st = c.stats; return !st ? "kein Backtest" : `im Backtest über alle Märkte zusammen nach Kosten ${c.robust ? "verlässlich im Plus" : st.avg_net_pct > 0 ? "im Plus, aber nicht verlässlich" : "im Minus"}. ${gegenIndex(c).text}, ${SURV}`; };
  return `<article class="card">${kopf("So liest du die Signale")}
    <div class="legend3"><div><b>Reihenfolge</b><span>Keine Rangliste. Im Depot-Backtest sagte der Score unter den Signalen eines Tages nichts voraus. Was die Regel brachte, zeigte sich nur im Schnitt über viele Signale.</span></div>
      <div><b>Beleg im Markt</b><span>Ob die Regel in diesem Markt im Rückblick mehr brachte als ein Index-ETF mit Dividenden. In den meisten Märkten ist das nicht belegt.</span></div>
      <div><b>Risikoklasse</b><span>Wie stark die Aktie schwankt. Mehr Schwankung heißt mehr Abstand zum Stop und weniger Stück bei gleichem Risiko.</span></div></div>
    <div class="rows">${[...regeln.values()].map((c) => `<div class="row"><span class="k">${esc(c.setup_text)}<br><small class="mut">${esc(c.horizon_label)} · ${bt(c)}.</small></span><span class="v">Regel: ${esc(c.evidence)}</span></div>`).join("")}</div></article>`;
}

// Kurz vor Signal: Aktien, denen für die Standardregel genau eine Bedingung fehlt. Nur Beobachtung, kein Kauf.
// Wird die Bedingung erfüllt, meldet der Tageslauf das normale Kaufsignal samt Push.
async function drawNearSignals() {
  const box = $("#near"); if (!box) return;
  let d;
  try { d = await api(`/api/kurz-vor-signal?${q()}`); } catch (e) { box.remove(); return; }
  if (!box.isConnected) return;
  const items = d.items || [];
  if (d.pending) { box.innerHTML = `<p class="foot-note">„Kurz vor einem Signal“ erscheint, sobald der Scan fertig ist.</p>`; return; }
  if (!items.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<article class="card">${kopf("Kurz vor einem Signal", `${items.length} ${items.length === 1 ? "Aktie, bei der" : "Aktien, bei denen"} genau eine Bedingung fehlt. Vorher kaufen ist nicht belegt.`)}
    <table class="t lead"><thead><tr><th>Aktie</th><th class="l">Was fehlt</th><th class="opt">Stand</th></tr></thead><tbody>
    ${items.map((x, i) => `<tr class="tap" data-near="${i}"><td>${nameCell(esc(nameOf(x)), tk(x))}</td><td class="l txt">${esc(x.label)}<small class="ns nur-schmal">${esc(x.gap_text)}</small></td><td class="opt">${esc(x.gap_text)}</td></tr>`).join("")}</tbody></table>
    <p class="foot-note">Ist die Bedingung zum Tagesschluss erfüllt, kommt das normale Kaufsignal mit Push.</p></article>`;
  box.querySelectorAll("[data-near]").forEach((el) => el.addEventListener("click", () => { const x = items[+el.dataset.near]; openStock(x.ticker, x.name); }));
}

/* ---------- Prüfung: drei Ebenen, Datenlücken und Klumpen der Long-Signale (Lesehilfe, kein Kaufsignal) ---------- */
// Status bewusst ohne Grün/Rot (das heißt in der App Gewinn/Verlust): voller, halber, leerer, gestrichelter Kreis
const EBENE_ZEICHEN = { "erfüllt": "voll", "teilweise": "halb", "nicht erfüllt": "leer", "keine Daten": "ohne" };
const PRUEF_FILTER = [["alle", "Alle"], ["voll", "Ertragsdaten vollständig"], ["luecke", "Ertragsdaten mit Lücken"], ["fehler", "Abruf gescheitert"]];
const tagDe = dmy;
const zeitDe = (iso) => `${new Date(iso).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" })}, ${hhmm(iso)} Uhr`;   // Ortszeit, auch für UTC-Stempel
const grossGeld = (v, c) => {
  const a = Math.abs(v), [t, e] = a >= 1e12 ? [1e12, "Bio."] : a >= 1e9 ? [1e9, "Mrd."] : [1e6, "Mio."];
  return `${num(v / t, 1)} ${e} ${cur(c)}`;
};

async function renderPruefung() {
  view.innerHTML = `${head("pruefung")}<div id="prf">${'<div class="skeleton"></div>'.repeat(3)}</div>`;
  try {
    if (!S.scan) {
      $("#prf").innerHTML = `<div class="empty"><span class="spin"></span><br><br>Scan wird geladen …</div>`;
      S.scan = await api(`/api/scan?${q()}`);
    }
    let d = await api(`/api/kandidaten-pruefung?${q()}`);
    if (d.pending) {   // Server neu gestartet: Er hat den Scan nicht mehr, „keine Kaufsignale“ wäre falsch
      S.scan = await api(`/api/scan?${q()}`);
      d = await api(`/api/kandidaten-pruefung?${q()}`);
    }
    if ($("#prf")) drawPruefung(d);   // Tab inzwischen gewechselt?
  } catch (e) { ($("#prf") || {}).innerHTML = `<div class="empty">Prüfung nicht geladen: ${esc(e.message)}</div>`; }
}

function drawPruefung(d) {
  const f = S.pruefFilter || "alle";
  const items = d.items.filter((x) => f === "alle" || (f === "voll" && x.ertrag_vollstaendig) || (f === "luecke" && !x.ertrag_vollstaendig)
    || (f === "fehler" && x.lade_status.status === "fehler"));
  const voll = d.items.filter((x) => x.ertrag_vollstaendig).length, zelle = (x, k, l) => `<td class="l" data-l="${l}">${ebene(x.checks[k].status)}</td>`;
  const leer = d.items.length ? "Keine Aktie passt zu diesem Filter." : d.pending ? "Der Scan läuft noch. Gleich noch einmal öffnen." : "Heute keine Kaufsignale zum Prüfen.";
  $("#prf").innerHTML = `
    <div class="bar"><label>Ertragsdaten <select id="prf-f" class="pill-btn">${PRUEF_FILTER.map(([k, l]) => `<option value="${k}" ${f === k ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      ${d.laden_erlaubt ? `<button class="pill-btn push" id="prf-load" type="button">Kennzahlen laden</button>` : ""}</div>
    <article class="card">${kopf(`${items.length} ${items.length === 1 ? "Kaufsignal" : "Kaufsignale"} auf drei Ebenen`, `Scan vom ${d.scan_time ? zeitDe(d.scan_time) : "–"}. Ertragsdaten vollständig bei ${voll} von ${d.items.length} Aktien (Quelle: Yahoo)`)}
      ${items.length ? `<table class="t lead sig-t"><thead><tr><th>Aktie</th><th class="l">Ertrag</th><th class="l">Qualität und Bewertung</th><th class="l">Trend</th><th>Kurs</th><th>Stop</th></tr></thead><tbody>
        ${items.map((x) => `<tr class="tap" data-pr="${d.items.indexOf(x)}"><td>${nameCell(esc(nameOf(x)), [tk(x), esc(x.eingabe.sector || "Sektor unbekannt"), esc(x.eingabe.country || "Land unbekannt")].filter(Boolean).join(" · "))}${x.lade_status.status === "fehler" ? `<small class="ns warn">${esc(x.lade_status.text)}</small>` : ""}</td>
          ${zelle(x, "earnings", "Ertrag")}${zelle(x, "quality_valuation", "Qualität und Bewertung")}${zelle(x, "trend", "Trend")}<td data-l="Kurs">${num(x.eingabe.price)} ${esc(cur(x.eingabe.currency))}</td><td class="breit">${num(x.eingabe.stop_price)} ${esc(cur(x.eingabe.currency))}</td></tr>`).join("")}</tbody></table>
        <p class="foot-note">Antippen zeigt die Werte dahinter und was fehlt.${d.shorts ? ` ${d.shorts} Short-Signal${d.shorts === 1 ? "" : "e"} nicht geprüft: Die Ebenen gelten nur für Long.` : ""}</p>` : `<div class="empty">${leer}</div>`}</article>
    ${cols(`<article class="card">${kopf("So liest du die Ebenen")}
      <div class="ebenen-legende">${Object.keys(EBENE_ZEICHEN).map(ebene).join("")}</div>
      <p class="reason">${esc(d.hinweis)}</p><p class="reason">${esc(d.trend_hinweis)}</p><p class="reason">${esc(d.qualitaet_hinweis)}</p></article>`, d.items.length ? klumpenCard(d) : "")}
    ${d.ausgelassen.length ? `<article class="card">${kopf(`Nicht geprüft: ${d.ausgelassen.length}`)}${d.ausgelassen.map((x) => `<div class="li"><span>${nameCell(esc(nameOf(x)), tk(x))}</span><span class="r" style="white-space:normal">${esc(x.grund)}</span></div>`).join("")}</article>` : ""}
    <details class="card fold"><summary>${foldHead("Schattenprotokoll", `${d.protokoll.n} Einträge an ${d.protokoll.tage} Tag${d.protokoll.tage === 1 ? "" : "en"}${d.protokoll.von ? `, seit ${tagDe(d.protokoll.von)}` : ""}`)}</summary><div class="in">
      <p class="reason">Der Tageslauf speichert jeden Tag alle geprüften Signale mit Rohwerten, Ebenen, Stop und Lücken. Dazu kommen täglich ${d.querschnitt_je_tag} Aktien des S&amp;P 500 reihum, unabhängig vom Scan. Einträge werden nie geändert. Erst daraus lässt sich später sagen, ob die Ebenen etwas taugen.</p>
      <div class="btn-row"><button class="btn small ghost" id="prf-export" type="button" ${d.protokoll.n ? "" : "disabled"}>Protokoll als JSON speichern</button></div></div></details>`;
  $("#prf-f").addEventListener("change", (e) => { S.pruefFilter = e.target.value; drawPruefung(d); });
  $("#prf-load")?.addEventListener("click", async (e) => {
    e.currentTarget.disabled = true;
    try { await api("/api/run/pruefung", { body: { profil: S.profile } }); toast("Kennzahlen werden geladen"); pollJob(); syncCheck(); }
    catch (err) { toast(err.message); if ($("#prf-load")) $("#prf-load").disabled = false; }
  });
  $("#prf-export").addEventListener("click", async () => {
    try {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(await api("/api/kandidaten-pruefung/protokoll"), null, 1)], { type: "application/json" }));
      a.download = `kandidaten-protokoll-${d.as_of_date}.json`; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    } catch (err) { toast(err.message); }
  });
  $("#prf").querySelectorAll("[data-pr]").forEach((el) => el.addEventListener("click", () => openPruef(d.items[+el.dataset.pr])));
}
const ebene = (s) => `<span class="ebene"><i class="eb ${EBENE_ZEICHEN[s]}"></i>${esc(s)}</span>`;

function klumpenCard(d) {
  const n = new Set(d.items.map((x) => x.ticker)).size;
  const zeile = (k, titel) => `<div class="row"><span class="k">${titel}</span><span class="v" style="white-space:normal">${Object.entries(d.concentration[k])
    .map(([w, a]) => `${w === "?" ? "unbekannt" : esc(k === "currency" ? (CUR_NAME[w] || w) : w)} ${a}`).join(", ")}</span></div>`;
  return `<article class="card">${kopf("Klumpen in dieser Liste", `Gezählt über ${n} Aktien, ohne dein Depot`, "verteilung", "Depot-Verteilung")}
    <p class="${d.concentration_warning.startsWith("Klumpen") ? "warn-line" : "reason"}">${esc(d.concentration_warning)}</p>
    <div class="rows">${zeile("sector", "Sektor")}${zeile("country", "Land")}${zeile("currency", "Währung")}</div></article>`;
}

// Werte hinter den drei Ebenen einer Aktie und was fehlt
function openPruef(x) {
  const e = x.eingabe, ue = x.ertrag.eps_surprise_pct, rv = x.ertrag.eps_revision_90d_pct, cf = x.ertrag.free_cashflow;
  // Wert nur ohne Zusatz zeigen, wenn er gilt; veraltete Werte stehen da, aber als veraltet; sonst der Grund
  const wert = (k, text) => (k.status === "ok" ? text(k) : k.status === "veraltet" && k.wert != null ? `<span class="mut">${text(k)}</span><br><span class="mut">veraltet: ${esc(k.grund)}</span>` : `<span class="mut">keine Daten: ${esc(k.grund)}</span>`);
  const zeile = (l, v) => `<div class="row"><span class="k">${l}</span><span class="v" style="white-space:normal">${v}</span></div>`;
  const ls = x.lade_status;
  openSheet(`<div class="sheet-head"><div><h2>${esc(nameOf(x))}</h2><p>${esc([x.ticker, e.sector || "Sektor unbekannt", e.country || "Land unbekannt", CUR_NAME[e.currency] || e.currency].join(" · "))}</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="sub"><div class="sub-title">Drei Ebenen</div><div class="rows">
      ${[["earnings", "Ertrag"], ["quality_valuation", "Qualität und Bewertung"], ["trend", "Trend"]].map(([k, l]) => zeile(l, ebene(x.checks[k].status))).join("")}</div></div>
    <div class="sub"><div class="sub-title">Werte dahinter</div><div class="rows">
      ${zeile("Gewinnüberraschung", wert(ue, (k) => `${pct(k.wert)}, gemeldet ${tagDe(k.gemeldet_am)}`))}
      ${zeile("Gewinnschätzung, 90 Tage", wert(rv, (k) => `${pct(k.wert)}${k.roh.hoch_30 != null && k.roh.runter_30 != null ? `, in 30 Tagen ${k.roh.hoch_30} hoch, ${k.roh.runter_30} runter` : ""}`))}
      ${zeile("Free Cashflow, 12 Monate", wert(cf, (k) => `${grossGeld(k.wert, k.waehrung)}, bis ${tagDe(k.stichtag)}`))}
      ${zeile("Kurs", `${num(e.price)} ${cur(e.currency)}`)}${zeile("Stop laut Regel", `${num(e.stop_price)} ${cur(e.currency)}`)}</div>
      <p class="foot-note">Kurs vom ${tagDe(e.data_as_of)}, Kennzahlen ${x.ertrag.abgerufen ? `vom ${zeitDe(x.ertrag.abgerufen)}` : "nicht geladen"}${ls.status === "fehler" ? `. <span class="warn">${esc(ls.text)}</span>` : ""}</p></div>
    ${x.data_gaps.length ? `<div class="sub"><div class="sub-title">Keine Daten bei ${x.data_gaps.length} Feld${x.data_gaps.length === 1 ? "" : "ern"}</div>
      <div class="rows">${x.data_gaps.map((g) => zeile(esc(g.name), esc(g.grund))).join("")}</div></div>` : ""}
    <div class="sub"><div class="btn-row"><button class="btn small" id="prf-stock" type="button">Signal und Chart ansehen</button></div></div>`);
  $("#prf-stock").addEventListener("click", () => openStock(x.ticker, x.name));
}

/* Bullenfilter (wie im Stock-Screener v2): Kaufsignale nur, wenn Land und/oder Sektor im Aufwärtstrend sind.
   Reiner Anzeige-Filter, Standard aus, Wahl bleibt im Browser. Ändert keine Regel, keinen Tageslauf, kein Papier-Profil.
   Gleiche Bedingungen wie in Runde 11 getestet (B1 Sektor, B2 Land, B4 beide): keine Variante bestand. */
const BULL_F = [["land", "Land im Aufwärtstrend", "Nur wenn der Index des Markts über seiner 200-Tage-Linie liegt"],
  ["sektor", "Sektor im Aufwärtstrend", "Nur wenn die Branche im selben Markt im Schnitt über ihrer 200-Tage-Linie liegt (mindestens 5 Aktien, sonst kein Urteil)"]];
const BULL_TEST = { land: "10,3 %", sektor: "10,2 %", beide: "7,4 %", basis: "11,2 %" };
function bullPref() { try { return { land: false, sektor: false, ...JSON.parse(localStorage.getItem("fs.bull") || "{}") }; } catch (e) { return { land: false, sektor: false }; } }
// Short-Signale lässt der Filter in Ruhe; nicht beurteilbar (keine Index- oder Sektordaten) bleibt sichtbar, wie im Test
function bullOk(c, bf) {
  if (c.side !== "long") return true;
  if (bf.land && c.land_trend === false) return false;
  if (bf.sektor && c.sektor_trend === false) return false;
  return true;
}
// Bullenfilter-Karte hinter „Weitere Filter“: zwei Schalter und was der Test dazu sagt
function drawBull() {
  const box = $("#bullf"); if (!box) return;
  const bf = bullPref();
  box.innerHTML = S.bullOpen ? `<article class="card">${kopf("Bullenfilter", "Blendet Kaufsignale gegen den Trend aus. Reiner Anzeige-Filter: Regeln, Tageslauf und Push bleiben gleich.")}
    ${BULL_F.map(([k, l, t]) => `<div class="opt-row"><div><b>${esc(l)}</b><small>${esc(t)}</small></div><button class="sw${bf[k] ? " on" : ""}" data-bull="${k}" aria-pressed="${bf[k]}" type="button">${bf[k] ? "an" : "aus"}</button></div>`).join("")}
    <p class="foot-note">Nicht belegt: Im Test mit allen Märkten seit 2012 (nach Kosten und Steuern) war jeder Filter schlechter als ohne: Land ${BULL_TEST.land}, Sektor ${BULL_TEST.sektor}, beide ${BULL_TEST.beide} pro Jahr statt ${BULL_TEST.basis}. Der größte Rückgang wurde nur wenig kleiner. Ohne Index- oder Branchendaten bleibt ein Signal sichtbar, Shorts bleiben unberührt.</p></article>` : "";
  box.querySelectorAll("[data-bull]").forEach((b) => b.addEventListener("click", () => {
    const p = bullPref(); p[b.dataset.bull] = !p[b.dataset.bull];
    try { localStorage.setItem("fs.bull", JSON.stringify(p)); } catch (e) {}
    drawBull(); drawSigBar(); drawSignals();
  }));
}
function bullLine(bf, hidden) {
  const on = BULL_F.filter(([k]) => bf[k]);
  if (!on.length) return "";
  const test = bf.land && bf.sektor ? BULL_TEST.beide : bf.land ? BULL_TEST.land : BULL_TEST.sektor;
  return `<div class="warn-line" style="margin:0 4px 12px">Bullenfilter an (${on.map(([, l]) => l).join(" und ")}): ${hidden ? `${hidden} Kaufsignal${hidden === 1 ? "" : "e"} ausgeblendet` : "nichts ausgeblendet"}. Nicht belegt: im Test ${test} statt ${BULL_TEST.basis} pro Jahr.</div>`;
}

// Warum der Short-Filter leer ist: Profil-Schalter, Marktlage (nur US/DE unter der 200-Tage-Linie) und negativer Backtest
function shortEmptyNote(scan) {
  const p = S.overview?.profile || {}, mk = scan.info?.markets || S.overview?.markets || {};
  const nb = scan.info?.dropped?.dropped_backtest_short || 0;
  const bear = ["us", "de"].filter((m) => mk[m] && !mk[m].bull).map((m) => (m === "us" ? "den USA" : "Deutschland"));
  const why = [];
  if (!p.allow_short) why.push(`Shorts sind im Profil „${esc(p.name || S.profile || "")}“ ausgeschaltet (<button class="link-btn" data-go="profil" type="button">Einstellungen</button> › Kauf- und Verkaufsregeln).`);
  why.push(bear.length ? `Shorts sucht die App nur bei US- und deutschen Aktien, wenn der Index unter seiner 200-Tage-Linie liegt. Das ist jetzt in ${bear.join(" und ")} der Fall.`
    : "Shorts sucht die App nur bei US- und deutschen Aktien, wenn der Index unter seiner 200-Tage-Linie liegt. Im Moment liegen beide darüber.");
  why.push(`Alle Short-Regeln haben im Backtest nach Kosten (inkl. Knock-out-Finanzierung) in jedem Horizont Geld verloren und werden deshalb ausgeblendet${nb ? ` (heute ${nb} Short-Signale)` : ""}. Die Short-Regeln gelten als nicht belegt.`);
  return `<article class="card">${kopf("Warum hier keine Shorts stehen")}${why.map((w) => `<p class="reason">${w}</p>`).join("")}</article>`;
}

// Mittel steigt über das Halteband aus (Rang fällt), nicht über einen Trailing-Stop. Kurz/Swing ziehen den Stop nach.
const exitName = (hz) => (trailPlan() ? "Trailing" : hz === "mittel" ? "Halteband" : "Trailing");
// Trailing-Stop und Trailing-Take-Profit aus den Einstellungen des Profils (scanner.trail_plan), null = beides aus
function trailPlan(p = S.overview?.profile) {
  const sl = p?.trail_from_r, tp = p?.autopilot ? null : p?.tp_trail_r;
  return sl == null && tp == null ? null : { sl, slK: p.trail_k, tp, tpK: p.tp_trail_k || 2 };
}
const trailAb = (r) => (r > 0 ? `ab +${num(r, r % 1 ? 1 : 0)} R` : "ab Kauf");
// Zeilen zu den laufenden Regeln einer Position: Startkurs oder Abstand in der Währung des Brokers
const trailRows = (p) => (p.trailing || []).map((t) => `<div class="row"><span class="k">${esc(t.name)}<br><small class="mut">${trailAb(t.ab_r)}, Abstand ${num(t.k, 1)} × ATR</small></span><span class="v">${t.aktiv
  ? `aktiv${t.abstand != null ? `<br><small class="mut">Abstand ${num(t.abstand * (p.fx || 1))} €</small>` : ""}` : `startet bei ${px2(t.start, p.currency, p.fx)}`}</span></div>`).join("");
// Welche Regel den Stop gerade führt: die gestartete mit dem engsten Abstand
const trailNow = (p) => (p.trailing || []).filter((t) => t.aktiv && t.abstand != null).sort((a, b) => a.abstand - b.abstand)[0];
function brokerTrailNote(p) {
  const t = trailNow(p);
  return `Beim Broker den Stop-Loss auf den ${p.new_stop != null ? "neuen Stop" : "Wert oben"} setzen. Die App rechnet nach Börsenschluss nach und meldet jeden neuen Stop.`
    + (t && S.overview?.broker_trailing ? ` Trade Republic hat auch eine Trailing-Stop-Order (nur Bestpreis): Der passende Abstand wäre ${num(t.abstand * (p.fx || 1))} €. Sie misst ab dem Höchstkurs nach dem Eintragen, die App ab dem Hoch der letzten Wochen, deshalb kann der Stop des Brokers zuerst tiefer liegen.` : "");
}
const brokerStopNote = (hz) => (hz === "mittel"
  ? "Beim Broker nur einen festen Stop-Loss setzen, keinen Trailing-Stop. Verkauft wird, wenn die App „Halteband verlassen“ meldet."
  : "Beim Broker einen festen Stop-Loss setzen. Die App meldet, wenn deine Nachzieh-Regel einen neuen Stop ergibt (keinen Prozent-Trailing-Stop des Brokers, der folgt einer anderen Regel).");
function sigRR(c, short = false) {
  const target = c.tp1 ?? c.tp2, entry = c.entry_limit ?? c.price, st = c.stats || {};
  if (target != null) {   // festes Ziel: Abstand Ziel / Abstand Stop, dazu nach Kosten
    const g = rrText(rr(entry, c.stop, target)), n = rrText(c.crv_net);
    if (short) return g ? `R:R ${g}` : "";
    return [g ? `Chance-Risiko <b>${g}</b>` : "", n ? `nach Kosten <b>${n}</b>` : ""].filter(Boolean).join(" · ");
  }
  // ohne festes Ziel (Trailing/Halteband): erwartetes Verhältnis aus dem Backtest, Ø Gewinn zu Ø Verlust
  const e = st.avg_win_pct != null && st.avg_loss_pct ? Math.abs(st.avg_win_pct / st.avg_loss_pct) : null;
  if (short) return e ? `R:R ${rrText(e)} erw.` : "";
  const how = trailPlan() ? "Ausstieg über dein Trailing" + (c.horizon === "mittel" ? " oder das Halteband" : "") : c.horizon === "mittel" ? "Ausstieg über das Halteband" : "Ausstieg über nachgezogenen Stop";
  return e ? `Kein festes Ziel (${how}). Erwartetes Chance-Risiko laut Backtest <b>${rrText(e)}</b> (Ø Gewinn ${pct(st.avg_win_pct)} zu Ø Verlust ${pct(-Math.abs(st.avg_loss_pct))})` : `Kein festes Ziel (${how})`;
}

// Vorbehalt für Backtest-Zahlen mit heutigen Indexlisten (Überlebens-Verzerrung, Runde 3/14/23)
// Zwei getrennte Fragen: „robust“ = nach Kosten verlässlich im Plus (gelingt in steigenden Märkten auch Zufallskäufen),
// „mehr als der Index“ = Alpha gegen den Index-ETF mit Dividenden (backtest.gegen_index). Grün nur, wenn beides stimmt
const GEGEN_INDEX = {
  ja: { col: "green", kurz: "ja", text: "Mehr als der Index-ETF mit Dividenden" },
  "nicht belegt": { col: "orange", kurz: "nicht belegt", text: "Kein Beleg für mehr als der Index-ETF mit Dividenden" },
  "keine Daten": { col: "grey", kurz: "keine Daten", text: "Vergleich mit dem Index-ETF mit Dividenden: keine Daten, der Backtest ist seit der Umstellung nicht neu gerechnet" },
};
const gegenIndex = (r) => GEGEN_INDEX[r?.gegen_index] || GEGEN_INDEX["keine Daten"];
const robustFarbe = (r) => (r.gegen_index === "ja" ? "green" : "orange");
const alphaText = (r) => (r.gegen_index && r.gegen_index !== "keine Daten" ? `${pct(r.alpha_div_pct)} (t ${num(r.t_alpha)})` : "–");
const SURV = "mit heutigen Indexlisten gerechnet, das macht das Ergebnis zu gut";

// Belastbarkeit der Regel im Markt der Aktie (Runde 9 und 34, docs/experimente.md)
const MARKET_EV = {
  belastbar: { col: "green", tip: "Schlägt im Rückblick einen Index-ETF des Markts mit Dividenden und den Welt-ETF nach Steuern, in beiden Hälften" },
  schwach: { col: "orange", tip: "Verdient im Rückblick mehr als ein Index-ETF des Markts mit Dividenden, schlägt den Welt-ETF nach Steuern aber nicht verlässlich. Mit heutigen Indexlisten gerechnet, das macht das Ergebnis zu gut" },
  "nicht belegt": { col: "red", tip: "Im Rückblick kein verlässlicher Vorteil gegenüber einem Index-ETF des Markts mit Dividenden" },
  ungetestet: { col: "grey", tip: "Für diese Regel in diesem Markt gibt es keinen eigenen Test" },
};

// Belastbarkeit der Regel insgesamt (signals.SETUPS, docs/experimente.md Runde 3, 9, 22, 27)
const SETUP_EV = {
  belegt: { col: "green", tip: "Im Test nach Kosten belegt" },
  schwach: { col: "orange", tip: "Nur mit heutigen Indexlisten gerechnet; zeitpunktgenau kein Vorteil je Trade (Runde 3 und 9)" },
  "teilweise belegt": { col: "grey", tip: "Nur teilweise getestet" },
  "nicht belegt": { col: "red", tip: "Im Test kein verlässlicher Vorteil nach Kosten" },
  Heuristik: { col: "orange", tip: "Faustregel ohne eigenen Test" },
};

// Eine Zeile der Signal-Tabelle; am Handy wird daraus eine kleine Karte (data-l = Beschriftung)
function signalRow(c, i) {
  const target = c.tp1 ?? c.tp2, geld = esc(cur(c.currency)), mev = MARKET_EV[c.market_evidence] || MARKET_EV.ungetestet;
  const ab = c.price && c.stop != null ? (c.stop / c.price - 1) * 100 : null;
  return `<tr class="tap" data-i="${i}"><td>${nameCell(`${esc(nameOf(c))}${c.side === "short" ? " (Short)" : ""}`, [c.ticker, c.sector || "Sektor unbekannt", c.country, S.hz ? "" : HZ_KURZ[c.horizon]].filter(Boolean).map(esc).join(" · "))}
      ${target ? `<small class="ns">Ziel ${num(target)} ${geld}${sigRR(c, true) ? `, ${sigRR(c, true)}` : ""}</small>` : ""}${c.eigenbestand ? '<small class="ns warn" title="Der Ersteller der Signale hält diese Aktie selbst">Eigenbestand des Erstellers</small>' : ""}</td>
    <td data-l="Kurs">${num(c.price)} ${geld}</td><td data-l="Stop">${num(c.stop)} ${geld}</td><td class="mut breit" data-l="Abstand">${pct(ab)}</td><td data-l="Risiko">${esc(c.risk_class || "–")}</td>
    <td data-l="Beleg im Markt" title="${esc(mev.tip)}"><span class="${mev.col === "red" || mev.col === "orange" ? "warn" : ""}">${esc(c.market_evidence || "ungetestet")}</span></td>
    <td class="breit"><button class="pill-btn" type="button">Ansehen</button></td></tr>`;
}

// Offenlegung zu den Signalen (Art. 20 MAR): Ersteller, Methode, Stand, eigene Bestände
function offenlegungCard(o) {
  if (!o) return "";
  return `<details class="card fold"><summary>${foldHead("Über diese Signale", `Erstellt von ${esc(o.ersteller)}${o.stand ? `, Stand ${when(o.stand)}` : ""}. Methode und Grenzen`)}</summary><div class="in">
    <p class="reason">${esc(o.methode)}</p><p class="foot-note">${esc(o.konflikte_text)}</p></div></details>`;
}

// Positionsgrößen-Rechner: rechnet nur mit dem, was der Nutzer selbst einträgt (kein Startkapital oder Profil-Risiko).
// Gemerkt wird die Eingabe nur auf diesem Gerät.
function sizeCalc(c, k) {
  let last = ""; try { last = localStorage.getItem("fs.calcRisk") || ""; } catch (e) { /* privat */ }
  return `<div class="sub"><div class="sub-title">Positionsgröße selbst rechnen</div>
    <p class="reason" style="padding:0">Wie viel willst du höchstens verlieren, wenn der Stop greift? Die App rechnet daraus die Stückzahl, ohne Gebühren und Kurslücken.</p>
    <div class="form"><div class="field"><label>Höchstverlust bis Stop (€)</label><input id="sc-risk" inputmode="decimal" placeholder="z. B. 50" value="${esc(last)}"></div>
      <div class="field"><label>Abstand Kauf bis Stop</label><input id="sc-gap" disabled value=""></div></div>
    <p class="reason" id="sc-out" style="padding:0"></p>
    <div class="btn-row"><button class="btn ghost" id="sc-take">Stückzahl übernehmen</button></div></div>`;
}
function bindSizeCalc(c, k, after) {
  let shares = null;
  const calc = () => {
    const risk = parseDe($("#sc-risk").value), px = parseDe($("#b-price").value), stop = parseDe($("#b-stop").value);
    const gap = Math.abs(px - stop);
    $("#sc-gap").value = Number.isFinite(gap) && gap > 0 ? `${num(gap)} € je Stück` : "";
    shares = Number.isFinite(risk) && risk > 0 && gap > 0 ? Math.floor((risk / gap) * 1000) / 1000 : null;
    $("#sc-out").innerHTML = shares != null ? `Ergebnis: <b>${num(shares, 3)} Stück</b> · Ordervolumen ≈ ${eur(shares * px)}` : "";
    try { localStorage.setItem("fs.calcRisk", $("#sc-risk").value); } catch (e) { /* privat */ }
  };
  ["#sc-risk", "#b-price", "#b-stop"].forEach((id) => $(id).addEventListener("input", calc)); calc();
  $("#sc-take").addEventListener("click", () => { if (shares != null) { $("#b-shares").value = deIn(shares, 3); after(); } });
}

const FACTOR = { momentum: "Residual-Momentum", high52: "52-Wochen-Hoch", lowvol: "Niedrige Vola", quality: "Qualität", value: "Value", sector: "Sektor-Trend" };

// Startkurse des eigenen Trailings für ein Signal, gerechnet ab Limit (oder Kurs) und Anfangs-Stop
function trailSignalRows(c) {
  const t = trailPlan(), entry = c.entry_limit ?? c.price, r = entry - c.stop;
  if (!t || !r) return "";
  const row = (name, ab, k) => (ab == null ? "" : `<div class="row"><span class="k">${name}<br><small class="mut">${trailAb(ab)}, Abstand ${num(k, 1)} × ATR</small></span><span class="v">${ab > 0 ? "startet bei " + px2(entry + ab * r, c.currency, c.fx) : "ab Kauf"}</span></div>`);
  return row("Trailing-Stop", t.sl, t.slK || c.k) + row("Trailing-Take-Profit", t.tp, t.tpK);
}
function openSignal(c) {
  const usd = c.currency !== "EUR" && c.fx, k = usd ? c.fx : 1;
  const long = c.side === "long", target = c.tp1 ?? c.tp2, st = c.stats;
  const fz = Object.entries(c.factors || {});
  openSheet(`
    <div class="sheet-head"><div><h2>${esc(c.name)}</h2><p>${esc(c.setup_text)}</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="sub copy-row"><span>${esc(c.ticker)} · ${esc(c.sector || "?")} · ${esc(c.country)}</span><span><button class="pill-btn" data-watch="${esc(c.ticker)}">☆ Zur Watchlist</button> <button data-copy="${esc(c.ticker)}" aria-label="Ticker kopieren">${ICON.copy}</button></span></div>
    <div class="sub">
      <div class="sub-title">Einstieg, Stop und Ziel</div>
      <div class="split" style="margin-top:10px">
        <div>${rangeBar(c.stop, c.price, target, c.side, ["Stop " + num(c.stop), target ? "Ziel " + num(target) : exitName(c.horizon)],
          sigRR(c))}</div>
        <div style="text-align:right">${bigNumber(c.comp_rank != null ? c.comp_rank * 100 : null, "%", 1)}<div class="big-label">Composite-Rang</div></div>
      </div>
      ${tvBlock(c.ticker, { limit: c.entry_limit, max: c.entry_max, stop: c.stop, target, ref: c.price, hz: c.horizon, k: c.k, side: c.side,
        avgwin: c.stats?.avg_win_pct, volscale: c.vol_scale, cur: cur(c.currency) })}
    </div>
    ${stockBlock(c.ticker)}
    ${compareBlock(c.ticker)}
    <div class="sub">
      <div class="sub-title">Regel des Signals</div>
      <div class="rows">
        <div class="row"><span class="k">Richtung</span><span class="v">${long ? "Long (Aktie)" : "Short (Turbo Put)"}</span></div>
        <div class="row"><span class="k">Schlusskurs${c.bar_date ? ` vom ${tagDe(c.bar_date)}` : ""}</span><span class="v">${px2(c.price, c.currency, c.fx)}</span></div>
        ${c.entry_limit ? (Math.abs(c.entry_limit - c.entry_max) < 1e-6
          ? `<div class="row"><span class="k">Einstieg: Limit<br><small class="mut">Kauf zur Eröffnung bis Schluss ${long ? "+" : "−"} 0,5 ATR, darüber kein Kauf (wie im Backtest)</small></span><span class="v">${px2(c.entry_limit, c.currency, c.fx)}</span></div>`
          : `<div class="row"><span class="k">Einstieg: Limit</span><span class="v">${px2(c.entry_limit, c.currency, c.fx)}</span></div>
        <div class="row"><span class="k">${long ? "Grenze der Regel (oben)" : "Grenze der Regel (unten)"}</span><span class="v">${px2(c.entry_max, c.currency, c.fx)}</span></div>`) : ""}
        <div class="row"><span class="k">Stop (${num(c.k, 1)} × ATR)</span><span class="v">${px2(c.stop, c.currency, c.fx)}</span></div>
        ${trailSignalRows(c)}
        ${c.currency !== "EUR" ? `<div class="row"><span class="k">Wechselkurs</span><span class="v">${fxLine(c.currency, c.fx)} <span class="mut">(Schlusskurs, beim Broker leicht anders)</span></span></div>` : ""}
        <div class="row"><span class="k">Risikoklasse der Aktie</span><span class="v">${esc(c.risk_class)}</span></div>
        ${c.ko_barrier ? `<div class="row"><span class="k">Knock-out-Barriere mind.</span><span class="v">${num(c.ko_barrier)}</span></div>` : ""}
        <div class="row"><span class="k">Horizont</span><span class="v">${esc(c.horizon_label)}</span></div>
      </div>
      ${c.entry_note ? `<p class="reason" style="padding:0">${esc(c.entry_note)}</p>` : ""}
    </div>
    ${techRows(c.tech, cur(c.currency))}
    ${fz.length ? `<div class="sub"><div class="sub-title">Faktoren (z-Wert, sektorneutral)</div>
      ${fz.map(([k, v]) => `<div class="bar-row"><span class="name">${FACTOR[k] || esc(k)}</span>
        <div class="mini-bar"><i style="left:${v >= 0 ? 50 : 50 + (v / 3) * 50}%;width:${Math.min(50, Math.abs(v / 3) * 50)}%;background:${v >= 0 ? "var(--text)" : "var(--text-3)"}"></i></div>
        <span class="num">${v > 0 ? "+" : ""}${num(v, 1)}</span></div>`).join("")}</div>` : ""}
    <div class="sub"><div class="sub-title">Begründung</div>
      <ul class="reason">${(c.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      ${c.sector_note ? `<p class="reason" style="padding:0">Sektor: ${esc(c.sector_note)}</p>` : ""}
      ${c.expected_note ? `<p class="reason" style="padding:0">${esc(c.expected_note)}</p>` : ""}
      <p class="reason" style="padding:0">Belastbarkeit in diesem Markt: <b>${esc(c.market_evidence || "ungetestet")}</b>. ${esc((MARKET_EV[c.market_evidence] || MARKET_EV.ungetestet).tip)}.</p>
      ${st ? `<p class="reason" style="padding:0">Backtest (${SURV}): ${num(st.win_rate, 0)} % Treffer, Ø netto ${pct(st.avg_net_pct)}, t ${num(st.t_stat)}, n=${st.trades}. ${esc(gegenIndex(c).text)}${c.gegen_index && c.gegen_index !== "keine Daten" ? `: ${pct(st.alpha_div_pct)} je Trade, t ${num(st.t_alpha)}` : ""}.</p>` : ""}
      ${c.news ? `<p class="reason" style="padding:0">News: ${esc(c.news)}</p>` : ""}
      ${c.earnings ? `<div class="warn-line">Quartalszahlen am ${/^\d{4}-\d\d-\d\d/.test(c.earnings) ? tagDe(c.earnings) : esc(c.earnings)}</div>` : ""}
      ${(c.warnings || []).map((w) => `<div class="warn-line">${esc(w)}</div>`).join("")}
      ${c.eigenbestand ? `<div class="warn-line">Interessenkonflikt: Der Ersteller der Signale hält diese Aktie selbst.</div>` : ""}
      <p class="foot-note" style="margin:8px 0 0">Ergebnis fester Regeln, für alle gleich, ohne Blick auf dein Depot. Keine persönliche Empfehlung.</p>
    </div>
    ${sizeCalc(c, k)}
    <div class="sub"><div class="sub-title">Kauf eintragen</div>
      <p class="reason" style="padding:0">Erst beim Broker kaufen, dann hier eintragen. Danach den Stop als Order beim Broker setzen.</p>
      <div class="form">
        <div class="field"><label>Stück</label><input id="b-shares" inputmode="decimal" value=""></div>
        <div class="field"><label>Kaufkurs (${usd ? "€, wie beim Broker" : cur(c.currency)})</label><input id="b-price" inputmode="decimal" value="${deIn((c.entry_limit ?? c.price) * k)}"></div>
        <div class="field full"><label>Stop (${usd ? "€, so beim Broker setzen" : cur(c.currency)})</label><input id="b-stop" inputmode="decimal" value="${deIn(c.stop * k)}"></div>
      </div>
      ${journalFields("b", "kauf", { grund: "Signal der App" })}
      <p class="reason" id="b-sum" style="padding:0"></p>
      <div id="b-warn"></div>
      <div class="btn-row"><button class="btn" id="b-go">Kauf eintragen</button></div>
    </div>`);
  const fxc = 1;   // Kaufkurs-Feld ist immer in Euro (US-Werte) bzw. Euro-Aktie
  const cash = S.overview?.profile?.cash;
  const upd = () => {
    const v = parseDe($("#b-shares").value) * parseDe($("#b-price").value) * (fxc || NaN);
    $("#b-sum").innerHTML = Number.isFinite(v) ? `Ordervolumen ≈ <b>${eur(v)}</b>${cash != null ? ` · frei ${eur(cash)}` : ""}${cash != null && v > cash ? ' <span class="warn">· zu wenig Cash</span>' : ""}` : "";
  };
  // Erst prüfen: harte Limits (Sektor, Anzahl, Gesamtrisiko, schon im Depot, kein Stop) blockieren den Kauf.
  // Nur weiche Hinweise (Korrelation) lassen sich mit einem zweiten Klick bestätigen.
  let confirm = false;
  const resetConfirm = () => { if (!confirm) return; confirm = false; $("#b-warn").innerHTML = ""; $("#b-go").textContent = "Kauf eintragen"; };
  ["#b-shares", "#b-price"].forEach((id) => $(id).addEventListener("input", upd)); upd();
  bindSizeCalc(c, k, upd);
  ["#b-shares", "#b-price", "#b-stop"].forEach((id) => $(id).addEventListener("input", resetConfirm));
  const body = () => ({ profil: S.profile, ticker: c.ticker, side: c.side, horizon: c.horizon, setup: c.setup,
    shares: parseDe($("#b-shares").value), price: parseDe($("#b-price").value), stop: parseDe($("#b-stop").value), tp1: c.tp1, tp2: c.tp2, k: c.k,
    price_currency: usd ? "EUR" : c.currency, confirm, entry_max: c.entry_max, journal: journalRead("b") });
  $("#b-go").addEventListener("click", async () => {
    try {
      const r = await api("/api/buy", { body: body() });
      if (r && r.needs_confirm) {
        if (!$("#b-warn")) return;
        $("#b-warn").innerHTML = `<p class="reason" style="padding:0"><b>Achtung, bitte prüfen:</b></p>`
          + r.warnings.map((w) => `<div class="warn-line">${esc(w)}</div>`).join("");
        $("#b-go").textContent = "Trotzdem eintragen";
        confirm = true;
        return;
      }
      closeSheet(); toast(`${c.ticker} eingetragen. Stop beim Broker setzen!`); S.positions = null; await refreshOverview();
    } catch (e) {
      if (e.data?.check_failed && $("#b-warn")) {
        // Prüfung ausgefallen: normale Buchung gesperrt, nur ein schon beim Broker ausgeführter Kauf darf nachgetragen werden
        confirm = false; $("#b-go").textContent = "Kauf eintragen";
        $("#b-warn").innerHTML = `<p class="reason" style="padding:0"><b>Nicht eingetragen, die Limits ließen sich nicht prüfen:</b></p>`
          + e.data.errors.map((w) => `<div class="warn-line">${esc(w)}</div>`).join("")
          + `<p class="reason" style="padding:0">Nur wenn der Kauf beim Broker schon ausgeführt ist:</p>`
          + `<div class="btn-row"><button class="btn ghost" id="b-late">Bereits ausgeführten Kauf nachtragen</button></div>`;
        $("#b-late").addEventListener("click", async () => {
          try {
            await api("/api/buy", { body: { ...body(), bereits_ausgefuehrt: true } });
            closeSheet(); toast(`${c.ticker} nachgetragen, im Journal vermerkt. Stop beim Broker setzen!`); S.positions = null; await refreshOverview();
          } catch (e2) { toast(e2.message); }
        });
        return;
      }
      if (e.data?.blocked && $("#b-warn")) {
        confirm = false; $("#b-go").textContent = "Kauf eintragen";
        $("#b-warn").innerHTML = `<p class="reason" style="padding:0"><b>Nicht eingetragen, das reißt deine Limits:</b></p>`
          + e.data.errors.map((w) => `<div class="warn-line">${esc(w)}</div>`).join("")
          + `<p class="reason" style="padding:0">Nur wenn der Kauf beim Broker schon ausgeführt ist: trotzdem eintragen. Die gerissenen Limits kommen ins Journal.</p>`
          + `<div class="btn-row"><button class="btn ghost" id="b-late">Bereits ausgeführten Kauf trotzdem eintragen</button></div>`;
        $("#b-late").addEventListener("click", async () => {
          try {
            await api("/api/buy", { body: { ...body(), bereits_ausgefuehrt: true } });
            closeSheet(); toast(`${c.ticker} nachgetragen, Limits im Journal vermerkt. Stop beim Broker setzen!`); S.positions = null; await refreshOverview();
          } catch (e2) { toast(e2.message); }
        });
        return;
      }
      toast(e.message);
    }
  });
}
// Eingaben deutsch („1.234,56“) oder mit Punkt als Dezimaltrenner („0.913“) lesen.
// Früher wurden alle Punkte entfernt: aus 0.913 Stück wurden 913.
const parseDe = (s) => {
  const t = String(s ?? "").trim().replace(/\s/g, "");
  if (t.includes(",")) return parseFloat(t.replace(/\./g, "").replace(",", "."));
  if (/^\d{1,3}(\.\d{3}){2,}$/.test(t)) return parseFloat(t.replace(/\./g, ""));
  return parseFloat(t);
};
// Euro-Beträge (Kapital, Sparrate, Steuer, Rechner): „5.000“ heißt fünftausend. Nicht für Kurse und Stückzahlen,
// dort bleibt ein einzelner Punkt das Dezimalzeichen (parseDe).
const parseEur = (s) => {
  const t = String(s ?? "").replace(/[\s€]/g, "");
  return parseDe(/^[-+]?\d{1,3}(\.\d{3})+$/.test(t) ? t.replace(/\./g, "") : t);
};
// Vorbelegung im deutschen Format, passend zur übrigen Anzeige.
const deIn = (v, d = 2) => (v == null || Number.isNaN(v) ? "" : Number(v).toFixed(d).replace(".", ","));

/* ---------- Depot ---------- */

// Depot: was dir gehört. Übersicht (ETF-Basis und Einzelaktien getrennt), Rendite, Verteilung, Sparpläne, Buchungen, Termine, Steuer, Vermögen.
async function renderDepot() {
  const page = S.tab, warte = '<div class="skeleton"></div>';
  if (page === "rendite") {
    view.innerHTML = `${head(page)}${cols(`<div id="rendite">${warte}</div><div id="khist-box"></div>`, `<div id="vgl"></div><div id="tj-sum"></div>`, true)}<div id="tj-grp"></div>`;
    loadRendite();
    loadKernVerlauf($("#khist-box"));
    loadJournal();
    const box = $("#vgl"), vg = await api(`/api/vergleich?${q()}`).catch(() => null);
    if (box.isConnected) box.innerHTML = vg ? vergleichLive(vg) : "";
    return;
  }
  if (page === "aktivitaet") {
    view.innerHTML = `${head(page)}
      <div class="quick"><button class="pill-btn" data-import type="button">Abrechnungen oder CSV einlesen</button></div>
      ${cols(`<div id="tj">${warte}</div>`, `<div id="cashflow">${warte}</div><div id="pruns"></div>`, true)}<div id="divs"></div>`;
    loadJournal();
    loadCashFlow($("#cashflow"));
    loadPlanRuns($("#pruns"));
    loadDividends($("#divs"), "erhalten");
    return;
  }
  if (page === "verteilung") { view.innerHTML = `${head(page)}<div id="risk">${warte}</div>`; return loadRisk(); }
  if (page === "steuer") { view.innerHTML = `${head(page)}<div id="tax">${warte}</div>`; return loadTax(); }
  if (page === "vermoegen") { view.innerHTML = `${head(page)}<div id="vm">${warte}</div>`; return loadVermoegen(); }
  view.innerHTML = `${head("depot")}
    <div id="psum">${depotSummary(S.positions)}</div>
    <p id="view-price-status" class="foot-note" role="status"></p>
    <div id="plist">${warte.repeat(2)}</div><div id="depot-day"></div>`;
  const profile = S.profile;
  api(`/api/plans?${q()}`).then((r) => {
    S.planSum = { profile, value: r.value || 0, n: r.plans.length, monthly: r.monthly };
    if ($("#psum") && S.profile === profile) $("#psum").innerHTML = depotSummary(S.positions);
  }).catch(() => {});
  loadDepotDay();
  loadDepotPositions();
}
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-import]")) openTrImport();
  const b = e.target.closest("[data-kurse]");
  if (b) refreshDepotPrices({ currentTarget: b });
});

// Vermögensübersicht: Depot aus der App plus eigene Posten (Cash, Immobilie, Sonstiges, Schulden) zum Nettovermögen
async function loadVermoegen() {
  const box = $("#vm");
  let r;
  try { r = await api(`/api/vermoegen?${q()}`); } catch (e) { if (box) box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (!box || !box.isConnected) return;
  const verlauf = r.verlauf.map((p) => p.netto);
  box.innerHTML = cols(`<article class="card">${kopf("Nettovermögen", `${eur(r.vermoegen)} Vermögen minus ${eur(r.schulden)} Schulden`)}
      <div class="hero">${bigNumber(r.netto, "€", 2)}</div>
      ${verlauf.length > 1 ? `<div style="margin-top:10px">${sparkSVG(verlauf)}</div><div class="card-sub">Monatsenden ab ${tagDe(r.verlauf[0].datum)}</div>` : ""}
      ${r.anteile.length ? `<table class="t lead"><thead><tr><th>Woraus es besteht</th><th>Betrag</th><th>Anteil</th></tr></thead><tbody>
        ${r.anteile.map((a) => `<tr><td>${esc(a.name)}</td><td>${eur(a.betrag)}</td><td>${num(a.anteil_pct, 1)} %</td></tr>`).join("")}</tbody></table>` : '<div class="empty">Noch nichts erfasst.</div>'}
      <p class="foot-note">${esc(r.hinweis)}</p></article>`,
    `<article class="card">${kopf("Deine Posten", "Das Depot kommt aus der App. Alles andere trägst du selbst ein und passt den Stand an, wenn er sich ändert.")}
      ${r.posten.length ? r.posten.map((p) => `<div class="vm-row" data-pid="${p.id}"><div class="vm-t"><div class="t">${esc(p.name)}</div>
        <div class="d">${esc(p.art_label)} · Stand ${tagDe(p.datum)} · ${eur(p.betrag)}</div></div>
        <input class="vm-in" inputmode="decimal" aria-label="Neuer Stand" placeholder="Neuer Stand">
        <button class="btn small ghost vm-save" type="button">Speichern</button><button class="btn small ghost vm-del" type="button">Löschen</button></div>`).join("") : '<div class="empty">Noch keine eigenen Posten.</div>'}</article>
    <article class="card">${kopf("Neuer Posten", "Zum Beispiel Tagesgeld, Immobilie oder ein Kredit")}
      <form id="vm-form" class="form"><div class="field"><label for="vm-n">Name</label><input id="vm-n" name="name" required maxlength="60" placeholder="z. B. Tagesgeld"></div>
      <div class="field"><label for="vm-a">Art</label><select id="vm-a" name="art">${r.arten_liste.map((a) => `<option value="${a.art}">${esc(a.label)}</option>`).join("")}</select></div>
      <div class="field"><label for="vm-b">Betrag in €</label><input id="vm-b" name="betrag" inputmode="decimal" required placeholder="1000"></div>
      <div class="field"><label for="vm-d">Stand vom (leer = heute)</label><input id="vm-d" name="datum" type="date"></div>
      <div class="field full"><button class="btn" type="submit">Hinzufügen</button></div></form></article>`);
  const neu = async (path, body, msg) => {
    try { await api(path, { body: { profil: S.profile, ...body } }); toast(msg); loadVermoegen(); } catch (e) { toast(e.message); }
  };
  $("#vm-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = ev.target.elements;
    neu("/api/vermoegen/posten", { name: f.name.value, art: f.art.value, betrag: parseEur(f.betrag.value), datum: f.datum.value }, "Posten angelegt");
  });
  box.onclick = (ev) => {   // ersetzt den alten Handler: sonst löscht nach jedem Neuladen schon der erste Klick
    const row = ev.target.closest("[data-pid]");
    if (!row) return;
    const id = +row.dataset.pid;
    if (ev.target.closest(".vm-save")) neu("/api/vermoegen/stand", { id, betrag: parseEur(row.querySelector(".vm-in").value) }, "Stand gespeichert");
    else if (ev.target.closest(".vm-del")) {
      const b = ev.target.closest(".vm-del");
      if (b.dataset.sure) neu("/api/vermoegen/loeschen", { id }, "Posten gelöscht");
      else { b.dataset.sure = "1"; b.textContent = "Wirklich löschen?"; }
    }
  };
}

// Rendite: TTWROR (wie gut liefen die Anlagen) und IZF (was hat das eingezahlte Geld verdient), gegen den Welt-ETF
async function loadRendite(key) {
  const box = $("#rendite"), profile = S.profile;
  if (!box) return;
  const r = box.data && box.dataset.profile === profile ? box.data : await api(`/api/rendite?${q()}`).catch(() => null);
  if (!box.isConnected || S.profile !== profile) return;
  if (!r) { box.innerHTML = '<div class="empty">Rendite gerade nicht verfügbar.</div>'; return; }
  box.data = r; box.dataset.profile = profile;
  if (!r.periods.length) { box.innerHTML = `<article class="card">${kopf("Depot gegen Welt-ETF", esc(r.note))}</article>`; return; }
  const sel = zeitraum(r, key || box.dataset.key);
  box.dataset.key = sel.key;
  const irr = (w) => (w.irr_pa != null ? w.irr_pa : w.irr_period), pc = (v) => (v == null ? "–" : pct(v * 100));
  const zeile = (name, w) => `<td>${name}</td><td class="${vz(w.ttwror)}">${pc(w.ttwror)}</td><td class="${vz(w.etf?.ttwror)}">${pc(w.etf?.ttwror)}</td><td class="${vz(gegenEtf(w))}">${signEur(gegenEtf(w))}</td>`;
  const e = sel.etf, s = r.series;
  box.innerHTML = `<article class="card">${kopf("Depot gegen Welt-ETF", `Depot mit Sparplänen. Vergleich: ${esc(r.etf_name)} mit denselben Einzahlungen`)}
    <div class="btn-row chips-row">${r.periods.map((p) => `<button class="fchip${p.key === sel.key ? " on" : ""}" data-rk="${p.key}" aria-pressed="${p.key === sel.key}" type="button">${esc(p.label)}</button>`).join("")}</div>
    <div class="proj" id="rchart"></div>
    <div class="cmp-legend dots"><span><i style="background:rgba(255,255,255,.85)"></i>Depot ${eur(sel.value_end)}</span>${e ? `<span><i style="background:rgba(255,255,255,.45)"></i>Welt-ETF, gestrichelt ${eur(e.value_end)}</span>` : ""}</div>
    <div class="facts">${fact("Gewinn im Zeitraum", signEur(sel.gain), vz(sel.gain))}${fact("Gewinn im Welt-ETF", e ? signEur(e.gain) : "–", vz(e?.gain))}${fact("Ein- und Auszahlungen", eur(sel.flows))}
      ${fact(sel.irr_pa != null ? "Zinsfuß im Jahr" : "Zinsfuß im Zeitraum", `${pc(irr(sel))}${e && irr(e) != null ? `<small>Welt-ETF ${pc(irr(e))}</small>` : ""}`)}</div>
    <table class="t lead"><thead><tr><th>Zeitraum</th><th>Depot</th><th>Welt-ETF</th><th>Unterschied</th></tr></thead><tbody>
      ${r.periods.map((p) => `<tr>${zeile(esc(p.label.charAt(0).toUpperCase() + p.label.slice(1)), p)}</tr>`).join("")}</tbody></table>
    ${r.years.length ? `<details class="more-alerts"><summary>Nach Kalenderjahren</summary><table class="t lead"><thead><tr><th>Jahr</th><th>Depot</th><th>Welt-ETF</th><th>Unterschied</th></tr></thead><tbody>
      ${r.years.map((y) => `<tr>${zeile(`${y.year}${y.partial ? ' <span class="mut">Teiljahr</span>' : ""}`, y)}</tr>`).join("")}</tbody></table></details>` : ""}
    <p class="foot-note">Prozentwerte sind zeitgewichtet (TTWROR): wie gut die Anlagen liefen, egal wann wie viel Geld kam. Der Zinsfuß (IZF) zeigt, was dein eingezahltes Geld verdient hat, also auch den Zeitpunkt der Einzahlungen. Unterschied: Gewinn deines Depots minus Gewinn im Welt-ETF, in Euro. ${esc(r.note)}</p></article>`;
  box.querySelectorAll("[data-rk]").forEach((b) => b.addEventListener("click", () => loadRendite(b.dataset.rk)));
  verlaufChart($("#rchart"), r, sel);
}

// Entwicklung beider Teile seit dem Start (Daten wie Planen › Aufteilung)
async function loadKernVerlauf(box) {
  const h = (await api(`/api/kernplan?${q()}`).catch(() => null))?.history;
  if (!box.isConnected || !h || h.dates.length < 2) return;
  box.innerHTML = `<article class="card">${kopf("ETF-Basis und Einzelaktien im Verlauf", `Monatsenden seit ${new Date(h.dates[0]).toLocaleDateString("de-DE", { month: "long", year: "numeric" })}, ${eur(h.paid.at(-1))} eingesetzt`)}
    <div class="proj" id="khist"></div>
    <div class="cmp-legend dots"><span><i style="background:rgba(255,255,255,.8)"></i>Zusammen ${eur(h.core.at(-1) + h.screener.at(-1))}</span><span><i style="background:${C_CORE}"></i>ETF-Basis ${eur(h.core.at(-1))}</span><span><i style="background:${C_SCR}"></i>Einzelaktien mit Cash ${eur(h.screener.at(-1))}</span>
      ${h.all_etf ? `<span><i style="background:${C_ALL}"></i>Alles im Welt-ETF ${eur(h.all_etf.at(-1))}</span>` : ""}<span><i style="background:rgba(255,255,255,.25)"></i>Eingesetzt</span></div>
    <p class="foot-note">„Alles im Welt-ETF“ legt Startkapital, gebuchte Einzahlungen und Sparraten frühestens am jeweiligen Tag zum ersten verfügbaren Schlusskurs an. Der Teil der Einzelaktien ist aus deinen Buchungen nachgerechnet (Short vereinfacht zum Einstand).</p></article>`;
  drawLines($("#khist"), h.dates.map((d) => new Date(d).toLocaleDateString("de-DE", { month: "short", year: "2-digit" })), [
    { v: h.paid, c: "rgba(255,255,255,.25)", dash: true },
    ...(h.all_etf ? [{ v: h.all_etf, c: C_ALL, dash: true }] : []),
    { v: h.core, c: C_CORE }, { v: h.screener, c: C_SCR }], { total: h.core.map((v, i) => v + h.screener[i]) });
}

async function loadCashFlow(box) {
  const r = await api(`/api/rendite?${q()}`).catch(() => null);
  if (!box.isConnected) return;
  box.innerHTML = cashFlowForm(r?.flows || []);
  bindCashFlow(box);
}
function cashFlowForm(flows = []) {
  return `<article class="card">${kopf("Ein- oder Auszahlung eintragen", "Geld, das du aufs Verrechnungskonto überweist oder abhebst. Zählt nicht als Gewinn oder Verlust.")}
    <form id="cf-form" class="form">
      <div class="field"><label for="cf-amt">Betrag in € (minus = Auszahlung)</label><input id="cf-amt" name="amount" inputmode="decimal" placeholder="500 oder -200" required></div>
      <div class="field"><label for="cf-date">Tag</label><input id="cf-date" name="date" type="date" value="${new Date().toISOString().slice(0, 10)}"></div>
      <div class="field full"><button class="btn" type="submit">Buchen</button></div></form>
    ${flows.length ? `<div style="margin-top:12px">${flows.slice(0, 6).map((f) => `<div class="li"><span>${nameCell(f.amount >= 0 ? "Einzahlung" : "Auszahlung", [tagDe(f.date), esc(f.source || "")].filter(Boolean).join(" · "))}</span><span class="r">${eur(Math.abs(f.amount))}</span></div>`).join("")}</div>` : ""}</article>`;
}

function bindCashFlow(box) {
  const form = box.querySelector("#cf-form");
  if (!form) return;
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const btn = form.querySelector("button"); btn.disabled = true;
    try {
      const amount = parseEur(form.elements.amount.value);
      const res = await api("/api/cashflow", { body: { profil: S.profile, amount, date: form.elements.date.value } });
      toast(`${res.amount >= 0 ? "Einzahlung" : "Auszahlung"} ${eur(Math.abs(res.amount))} gebucht`);
      await refreshOverview();   // Cash und Startkapital neu; ohne Übersicht zeigte Heute „Willkommen“ wie ohne Profil
      if (S.tab === "aktivitaet") renderDepot();
    } catch (e) { toast(e.message); btn.disabled = false; }
  });
}

async function loadPlanRuns(box) {
  const r = await api(`/api/plans?${q()}`).catch(() => null);
  if (!box.isConnected || !r || !r.plans.length) return;
  const runs = r.plans.flatMap((p) => (p.runs || []).map((x) => ({ ...x, name: p.name, ticker: p.ticker })))
    .sort((a, b) => b.date.localeCompare(a.date));
  box.innerHTML = `<article class="card">${kopf("Sparplan-Ausführungen", "Geschätzt zum Schlusskurs am Ausführungstag", "sparplaene", "Sparpläne")}
    ${runs.length ? runs.map((x, i) => `<div class="li"${i > 5 ? " data-more hidden" : ""}><span>${nameCell(esc(shortName(x.name)), `${tagDe(x.date)} · ${num(x.shares, 4)} Stück`)}</span><span class="r">${eur(x.amount)}</span></div>`).join("") : '<div class="empty">Noch keine Ausführung.</div>'}
    ${runs.length > 6 ? `<div class="btn-row"><button class="btn small ghost" data-show-all type="button">Alle ${runs.length} zeigen</button></div>` : ""}</article>`;
}

// Erhaltene Dividenden stehen bei den Buchungen, die erwarteten bei den Terminen
async function loadDividends(box, teil) {
  if (!box) return;
  const dv = await api(`/api/dividends?${q()}`).catch(() => null);
  if (!box.isConnected || !dv) return;
  box.innerHTML = teil === "erhalten" ? (dv.received ? receivedCard(dv.received) : "") : dividendCard(dv);
  bindIcal(box);
}

async function loadDepotPositions(fresh = false) {
  const box = $("#plist"), profile = S.profile;
  if (!box) return;
  const request = Symbol();
  box.priceRequest = request;
  try {
    const ps = (!fresh && S.positions) || await api(`/api/positions?${q()}`);
    if (!box.isConnected || S.profile !== profile || box.priceRequest !== request) return;
    S.positions = ps;
    ($("#psum") || {}).innerHTML = depotSummary(ps);
    drawDepotCards();
  } catch (e) {
    if (box.isConnected && box.priceRequest === request && !fresh) box.innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }
}

// Positionen sortieren. "Regelstand": ausgelöste Regeln zuerst, dann Positionen ohne verlässlichen Kurs, dann der Rest.
function regelRang(p) { const i = ["verkaufen", "teilverkauf", "stop"].indexOf(p.action); return i >= 0 ? i : p.data_issue ? 3 : 4; }
const gainEur = (p) => (p.value_eur == null ? null : p.value_eur - p.shares * p.entry * (p.fx_entry || 1));
const DEPOT_SORT = [
  ["empfehlung", "Regelstand", regelRang, 1],
  ["pnl_pct", "Gewinn in %", (p) => p.pnl_pct, -1],
  ["gain_eur", "Gewinn in €", gainEur, -1],
  ["value_eur", "Wert", (p) => p.value_eur, -1],
  ["entry_date", "Kaufdatum", (p) => p.entry_date, -1],
  ["name", "Name", (p) => (p.name || p.ticker).toLowerCase(), 1],
];
// Zwei Gruppen wie unter Planen › Aufteilung: ETFs (und ETCs) zählen zur ETF-Basis, Aktien und Knock-outs zu den Einzelaktien
const isCore = (p) => p.instrument === "etf" || p.instrument === "fonds" || (p.instrument === "etc" && p.role !== "hebel");   // wie rules.zur_basis
const stueck = (n) => num(n, 3).replace(/,?0+$/, "");
function drawDepotCards() {
  const box = $("#plist"), ps = S.positions || [];
  if (!box) return;
  if (!ps.length) {
    box.innerHTML = `<article class="card"><div class="empty">Noch keine offenen Positionen.<br>Lies deine Abrechnungen ein oder trage einen Kauf bei einem Signal ein.
      <div class="btn-row" style="justify-content:center;margin-top:14px"><button class="btn" data-import type="button">Abrechnung einlesen</button><button class="btn ghost" data-page="signale" type="button">Zu den Signalen</button></div></div></article>`;
    return;
  }
  const f = sortPref("depot", { k: "empfehlung", dir: 1 });
  const col = DEPOT_SORT.find((c) => c[0] === f.k) || DEPOT_SORT[0];
  const order = sortBy(ps, col[2], f.dir), tag = S.dayRows?.profile === S.profile ? S.dayRows : null;
  const zahl = (l, art) => `${l.length} ${l.length === 1 ? "Position" : "Positionen"}, <span data-live-gruppe="${art}">${gruppenWert(l)}</span>`;
  const core = order.filter(isCore), rest = order.filter((p) => !isCore(p));
  const gruppe = (titel, farbe, sub, list) => {
    if (!list.length) return "";
    const mitStop = list.some((p) => p.stop != null);
    return `<article class="card">${kopf(`<span class="dot" style="background:${farbe}"></span>${titel}`, sub)}
      <table class="t lead"><thead><tr><th>Name</th><th>Wert</th>${tag ? "<th class=\"opt\">Heute</th>" : ""}<th>Seit Kauf</th>${mitStop ? '<th class="opt">Stop</th><th class="opt">Zum Stop</th>' : ""}<th class="opt"></th></tr></thead>
      <tbody>${list.map((p) => positionRow(p, ps.indexOf(p), mitStop, tag)).join("")}</tbody></table>${positionHints(list)}</article>`;
  };
  box.innerHTML = (ps.length > 1 ? sortBar("dsort", DEPOT_SORT, f) : "")
    + gruppe("Einzelaktien", C_SCR, `${zahl(rest, "einzel")}. Aktien und Knock-outs mit Stop.`, rest)
    + gruppe("ETF-Basis", C_CORE, `${zahl(core, "basis")}. ${core.some((p) => p.stop != null) ? "Langfristig gehalten." : "Langfristig gehalten, kein Stop."}`, core);
  bindSortBar("dsort", f, (k) => (DEPOT_SORT.find((c) => c[0] === k) || DEPOT_SORT[0])[3], drawDepotCards);
  box.querySelectorAll("[data-p]").forEach((el) => el.addEventListener("click", (e) => openPosition(ps[+el.dataset.p], !!e.target.closest("[data-verkauf]"))));
}

// Wert einer Gruppe in Euro, ohne Kurs mit dem Einstand; läuft mit den Live-Kursen mit
const gruppenWert = (l) => eur(l.reduce((a, p) => a + (p.value_eur ?? p.shares * p.entry * (p.fx_entry || 1)), 0));

// Tagesbewegung als Spalte „Heute“ in den Tabellen, Meldungen der letzten Tage als eigene Karte.
// Die nächsten Dividenden stehen unter Termine.
async function loadDepotDay() {
  const box = $("#depot-day");
  if (!box) return;
  const profile = S.profile;
  const request = Symbol();
  box.priceRequest = request;
  try {
    const { rows } = await api(`/api/depot-tag?${q()}`);
    if (!box.isConnected || S.profile !== profile || box.priceRequest !== request || !rows.length) return;
    S.dayRows = { profile, rows: Object.fromEntries(rows.map((r) => [r.ticker, r])), bis: rows.map((r) => r.date).filter(Boolean).sort().at(-1) };
    if (S.positions) drawDepotCards();
    const news = rows.filter((r) => r.news && /^https?:\/\//i.test(r.news.link));
    box.innerHTML = news.length ? `<article class="card">${kopf("Meldungen zu deinen Positionen", "Letzte drei Tage", "news", "Alle News")}
      ${news.map((r) => `<a class="li" href="${esc(r.news.link)}" target="_blank" rel="noopener noreferrer"><span>${nameCell(esc(r.news.title), [esc(nameOf(r)), esc(r.news.source || "")].filter(Boolean).join(" · "))}</span></a>`).join("")}</article>` : "";
  } catch {
    if (box.isConnected && box.priceRequest === request && !box.children.length) box.innerHTML = '<p class="foot-note">Die Tagesbewegung ist gerade nicht verfügbar.</p>';
  }
}

/* ---------- TR-Abrechnungen (PDF) einlesen: Vorschau, Doppelte, Grund/Gefühl, dann buchen ---------- */
const TRI_STATUS = { neu: ["neu", "grey"], pruefen: ["prüfen", "orange"], doppelt: ["schon da", "grey"], "übersprungen": ["übersprungen", "grey"], fehler: ["nicht lesbar", "orange"] };
const readB64 = (f) => new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => bad(r.error); r.readAsDataURL(f); });

function openTrImport() {
  const profile = S.profile;
  openSheet(`
    <div class="sheet-head"><div><h2>Depot importieren</h2><p>Trade Republic (PDF und CSV), Parqet, Portfolio Performance oder eigene CSV</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="sub">
      <p class="reason" style="padding:0">In der TR-App findest du den CSV-Transaktionsexport unter Kontoauszüge. Du kannst CSV und PDF zusammen auswählen. Die Vorschau zeigt erkannte Dubletten und Buchungen, die eine PDF-Abrechnung brauchen.</p>
      <p class="reason" style="padding:0">Umzug von einem anderen Depot-Tracker: in Parqet unter Portfolio › Export als CSV, in Portfolio Performance unter Datei › Exportieren › Umsätze als CSV. Eine eigene Tabelle geht auch, mit Spalten wie Datum, Typ (Kauf, Verkauf, Dividende, Einlage, Entnahme), ISIN, Stück, Kurs, Gebühren, Steuern. Gelesen werden Buchungen in Euro.</p>
      <div class="form"><div class="field full"><label for="tri-f">PDF- oder CSV-Dateien</label><input type="file" id="tri-f" accept=".pdf,.csv,application/pdf,text/csv" multiple style="padding-top:11px"></div></div>
      <div class="btn-row"><button class="btn" id="tri-go">Lesen</button></div></div>
    <div id="tri-out"></div>`);
  $("#tri-go").addEventListener("click", async () => {
    const files = [...($("#tri-f").files || [])];
    if (!files.length) return toast("Bitte PDF- oder CSV-Dateien wählen");
    const go = $("#tri-go"), out = $("#tri-out");
    go.disabled = true; out.innerHTML = '<div class="skeleton"></div>';
    try {
      const body = { profil: profile, files: await Promise.all(files.map(async (f) => ({ name: f.name, data: await readB64(f) }))) };
      const preview = await api("/api/trimport/preview", { body });
      if (S.profile === profile && out.isConnected) renderTrImport(preview, profile);
    } catch (e) { out.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
    finally { go.disabled = false; }
  });
}

function trItem(it, i) {
  const [st, col] = TRI_STATUS[it.status] || [it.status, "grey"];
  const can = ["neu", "pruefen"].includes(it.status);
  const kind = it.kind === "verkauf" ? "verkauf" : "kauf";
  const amount = it.net != null ? `<span style="color:${colorOf(it.net)}">${signEur(it.net)}</span>` : "";
  const detail = it.kind === "dividende"
    ? `${num(it.shares, 4).replace(/,?0+$/, "")} Stück · brutto ${eur(it.gross_eur)} · Quellensteuer ${eur(it.withholding)} · Steuer ${eur(it.tax)}`
    : it.shares != null ? `${num(it.shares, 4).replace(/,?0+$/, "")} × ${num(it.gross_eur / it.shares)} € · Gebühr ${eur(it.fee)}${it.kind === "verkauf" ? ` · Steuer ${eur(it.tax)}` : ""}` : "";
  return `<div class="sub tri" data-i="${i}">
    <div class="sub-title" style="gap:10px">${can ? `<input type="checkbox" data-on ${it.on ? "checked" : ""} style="width:20px;height:20px">` : ""}
      <span>${esc(it.label || "Abrechnung")}${it.name ? ` · ${esc(it.name)}` : ""}</span><span style="margin-left:auto">${status(st, col)}</span></div>
    <div class="rows"><div class="row"><span class="k">${it.date ? tagDe(it.date) : ""}${it.ex_date ? ` <small class="mut">Ex-Tag ${tagDe(it.ex_date)}</small>` : ""}<br><small class="mut">${detail}</small></span><span class="v">${amount}</span></div></div>
    ${(it.skip ? [it.skip] : []).concat(it.errors || []).map((x) => `<div class="warn-line" style="color:${it.status === "fehler" ? "var(--orange)" : "var(--text-2)"}">${esc(x)}</div>`).join("")}
    ${(it.notes || []).map((x) => `<div class="warn-line">${esc(x)}</div>`).join("")}
    ${can && !["einzahlung", "auszahlung"].includes(it.kind) ? `<div class="form">
      <div class="field"><label>Kürzel${it.ticker_source ? ` (${esc(it.ticker_source)})` : ""}</label><input data-tk value="${esc(it.ticker || "")}" placeholder="${esc(it.isin || "")}"></div>
      <div class="field"><label>ISIN</label><input value="${esc(it.isin || "")}" disabled></div>
      ${it.kind !== "dividende" ? `<div class="field"><label>${kind === "kauf" ? "Warum gekauft?" : "Warum verkauft?"}</label><select data-grund>${opts(JC[kind], it.kind === "sparplan" ? JC.kauf[5] : "")}</select></div>
      <div class="field"><label>Gefühl dabei</label><select data-gefuehl>${opts(JC.gefuehl, "")}</select></div>` : ""}
    </div>` : ""}</div>`;
}

function renderTrImport(d, profile) {
  const box = $("#tri-out"); if (!box) return;
  const n = d.items.filter((x) => ["neu", "pruefen"].includes(x.status)).length;
  box.innerHTML = `<p class="page-sub" style="margin:6px 8px 10px">${d.count} Einträge geprüft · ${d.bookable} ausgewählt · Grund und Gefühl kannst du später im Trade-Journal nachtragen</p>
    ${d.items.map(trItem).join("")}
    ${n ? `<div class="btn-row" style="margin:6px 8px 12px"><button class="btn" id="tri-book">Ausgewählte buchen</button></div>
    <p class="foot-note" style="margin:0 10px 12px">Gebucht werden die Beträge der Abrechnung: Gebühr, Steuer und Quellensteuer wie bei TR. Reicht das Cash im Profil für einen Kauf nicht, zählt die App den fehlenden Betrag als Einzahlung und hebt das Startkapital an. Aktien ohne Signal der App kommen ohne Stop ins Depot: Stop danach in der Position setzen.</p>` : ""}`;
  box.querySelectorAll(".tri").forEach((el) => {
    const it = d.items[+el.dataset.i];
    el.querySelector("[data-on]")?.addEventListener("change", (e) => { it.on = e.target.checked; });
    el.querySelector("[data-tk]")?.addEventListener("input", (e) => { it.ticker = e.target.value.trim().toUpperCase(); if (it.ticker && !it.on && it.status === "pruefen" && !it.twin) { it.on = true; el.querySelector("[data-on]").checked = true; } });
  });
  $("#tri-book")?.addEventListener("click", async () => {
    box.querySelectorAll(".tri").forEach((el) => {
      const it = d.items[+el.dataset.i], g = el.querySelector("[data-grund]"), f = el.querySelector("[data-gefuehl]");
      it.journal = { grund: g?.value || "", gefuehl: f?.value || "" };
    });
    $("#tri-book").disabled = true;
    try {
      const r = await api("/api/trimport/book", { body: { profil: profile, items: d.items.filter((item) => item.on) } });
      const msg = `${r.booked.length} gebucht` + (r.failed.length ? `, ${r.failed.length} nicht` : "");
      const dep = r.booked.reduce((a, x) => a + (x.deposit || 0), 0);
      toast(msg + (dep > 0.005 ? ` · Einzahlung ${eur(dep)} angenommen` : ""));
      if (r.failed.length) {
        box.innerHTML = `<div class="sub"><div class="sub-title">${esc(msg)}</div>${r.failed.map((f) => `<div class="warn-line">${esc(f.file || "")}: ${esc(f.error)}</div>`).join("")}</div>`;
      } else closeSheet();
      S.positions = null; S.tj = null; await refreshOverview(); if (topOf(S.tab) === "depot") renderDepot();
    } catch (e) { toast(e.message); if ($("#tri-book")) $("#tri-book").disabled = false; }
  });
}

/* ---------- Trade-Journal: Grund, Gefühl, Notiz je Trade und was davon funktioniert ---------- */
// Gleiche Listen wie find_stocks/tradejournal.py
const JC = {
  kauf: ["Signal der App", "Eigene Analyse", "News / Ereignis", "Tipp / Empfehlung", "Bauchgefühl", "Langfristig (Kern, Sparplan)"],
  verkauf: ["Stop erreicht", "Ziel erreicht", "Eigene Regel ausgelöst", "Zeit abgelaufen", "Gewinn sichern", "Angst / Nervosität",
    "News / Ereignis", "These hat sich geändert", "Geld gebraucht", "Sonstiges"],
  gefuehl: ["ruhig", "zuversichtlich", "unsicher", "aufgeregt / FOMO", "ängstlich", "ungeduldig", "frustriert"],
};
const opts = (list, sel, empty = "–") => `<option value="">${empty}</option>` + list.concat(sel && !list.includes(sel) ? [sel] : [])
  .map((x) => `<option${x === sel ? " selected" : ""}>${esc(x)}</option>`).join("");

function journalFields(pre, kind, d = {}) {
  const plan = d.plan === 1 ? "ja" : d.plan === 0 ? "nein" : "";
  return `<div class="form j-form">
    <div class="field"><label>${kind === "kauf" ? "Warum kaufst du?" : "Warum verkaufst du?"}</label><select id="${pre}-grund">${opts(JC[kind], d.grund)}</select></div>
    <div class="field"><label>Gefühl dabei</label><select id="${pre}-gefuehl">${opts(JC.gefuehl, d.gefuehl)}</select></div>
    <div class="field full"><label>Nach deinen Regeln?</label><select id="${pre}-plan">${opts(["ja", "nein"], plan)}</select></div>
    <div class="field full"><label>Notiz fürs Journal (These, Plan, was dich bewegt)</label><textarea id="${pre}-notiz" rows="2">${esc(d.notiz || "")}</textarea></div>
  </div>`;
}
function journalRead(pre) {
  const v = (k) => ($(`#${pre}-${k}`)?.value || "").trim();
  return { grund: v("grund"), gefuehl: v("gefuehl"), notiz: v("notiz"), plan: v("plan") };
}
function journalRows(e) {
  return [e.grund ? `<div class="row"><span class="k">Grund</span><span class="v">${esc(e.grund)}</span></div>` : "",
    e.gefuehl ? `<div class="row"><span class="k">Gefühl</span><span class="v">${esc(e.gefuehl)}</span></div>` : "",
    e.plan != null ? `<div class="row"><span class="k">Nach Plan</span><span class="v">${e.plan ? "ja" : "nein"}</span></div>` : "",
    e.notiz ? `<p class="reason j-note">${esc(e.notiz)}</p>` : "",
    ...(e.flags || []).map((f) => `<div class="warn-line">${esc(f)}</div>`)].join("");
}

// Trade-Journal: auf Buchungen die Liste zum Nachtragen (#tj), auf Rendite die Auswertung (#tj-sum, #tj-grp)
async function loadJournal(group) {
  const box = $("#tj"), sum = $("#tj-sum"), grp = $("#tj-grp");
  if (!box && !sum) return;
  try {
    const j = S.tj && group ? S.tj : await api(`/api/tradejournal?${q()}`);
    S.tj = j;
    if (box?.isConnected) {
      box.innerHTML = `<article class="card">${kopf("Käufe und Verkäufe", "Antippen, um Grund und Gefühl zu ergänzen")}
        ${j.entries.length ? j.entries.slice(0, 60).map((e, i) => `<button class="li tap" data-j="${i}" type="button"><span>${nameCell(`${esc(nameOf(e))}: ${e.action === "kauf" ? "Kauf" : "Verkauf"}`,
          `${tagDe(e.date)} · ${stueck(e.shares)} Stück · ${e.has_note ? esc([e.grund, e.gefuehl, e.plan === 0 ? "nicht nach Plan" : ""].filter(Boolean).join(" · ")) || "mit Notiz" : "ohne Notiz"}`)}
          ${e.notiz ? `<small class="ns">${esc(e.notiz.length > 90 ? e.notiz.slice(0, 90) + "…" : e.notiz)}</small>` : ""}${e.flags.map((x) => `<small class="ns warn">${esc(x)}</small>`).join("")}</span>
          <span class="r ${vz(e.net_pnl)}">${e.net_pnl != null ? signEur(e.net_pnl) : ""}</span></button>`).join("") : '<div class="empty">Noch keine Käufe oder Verkäufe gebucht.</div>'}</article>`;
      box.querySelectorAll("[data-j]").forEach((el) => el.addEventListener("click", () => openJournalEdit(j.entries[+el.dataset.j])));
    }
    if (!sum?.isConnected) return;
    const s = j.summary, g = j.groups.find((x) => x.key === (group || S.tjGroup || "kauf_grund")) || j.groups[0];
    S.tjGroup = g.key;
    const sold = j.entries.filter((e) => e.action !== "kauf" && e.net_pnl != null);
    sum.innerHTML = `<article class="card">${kopf("Deine abgeschlossenen Käufe", s.n ? `${s.n} ${s.n === 1 ? "Verkauf" : "Verkäufe"}, Ergebnis nach Gebühren, vor Steuer` : "", "aktivitaet", "Buchungen")}
      ${s.n ? `<div class="facts">${fact("Zusammen", signEur(s.sum_eur), vz(s.sum_eur))}${fact("Im Gewinn", `${s.wins} von ${s.n}`)}${fact("Ø je Kauf", pct(s.avg_pct), vz(s.avg_pct))}</div>
        ${sold.slice(0, 5).map((e) => `<div class="li"><span>${nameCell(esc(nameOf(e)), `${tagDe(e.date)}${e.grund ? ` · ${esc(e.grund)}` : ""}`)}</span><span class="r ${vz(e.net_pnl)}">${signEur(e.net_pnl)}</span></div>`).join("")}
        <div class="rows">
          <div class="row"><span class="k">Ø Gewinner und Verlierer</span><span class="v">${pct(s.avg_win_pct)} · ${pct(s.avg_loss_pct)}</span></div>
          <div class="row"><span class="k">Haltedauer Gewinner und Verlierer</span><span class="v">${num(s.avg_days_win, 0)} · ${num(s.avg_days_loss, 0)} Tage</span></div>
          <div class="row"><span class="k">Gewinnfaktor<br><small class="mut">Summe Gewinne geteilt durch Summe Verluste</small></span><span class="v">${num(s.profit_factor)}</span></div></div>
        ${s.n < 10 ? `<p class="foot-note">Erst ${s.n} abgeschlossene${s.n === 1 ? "r Kauf" : " Käufe"}: Unterschiede sind noch weitgehend Zufall. Aussagekräftig wird es ab etwa 20.</p>` : ""}`
      : '<div class="empty">Noch keine abgeschlossenen Käufe. Die Auswertung startet mit dem ersten Verkauf.</div>'}</article>
      <article class="card">${kopf("Was auffällt", `Muster ab ${j.min_n} Käufen je Gruppe`)}
        ${j.insights.length ? j.insights.map((x) => `<p class="reason">${esc(x)}</p>`).join("") : '<p class="reason">Noch nichts Belastbares. Trag bei jedem Kauf und Verkauf Grund und Gefühl ein, dann zeigt sich hier, was bei dir funktioniert.</p>'}
        ${j.flagged ? `<div class="warn-line">${j.flagged} ${j.flagged === 1 ? "Buchung" : "Buchungen"} mit Regel-Abweichung</div>` : ""}
        ${j.missing ? `<p class="foot-note">${j.missing} ${j.missing === 1 ? "Buchung" : "Buchungen"} ohne Notiz. Unter <button class="link-btn" data-go="aktivitaet" type="button">Depot › Buchungen</button> antippen und nachtragen.</p>` : ""}</article>`;
    grp.innerHTML = s.n ? `<article class="card">${kopf(`Ergebnis nach ${esc(g.label)}`, `Gruppen unter ${j.min_n} Käufen sind blass`)}
      <div class="chips-row btn-row">${j.groups.map((x) => `<button class="fchip${x.key === g.key ? " on" : ""}" data-g="${x.key}" aria-pressed="${x.key === g.key}" type="button">${esc(x.label)}</button>`).join("")}</div>
      <table class="t lead"><thead><tr><th>${esc(g.label)}</th><th class="opt">Käufe</th><th>Im Gewinn</th><th>Ø</th><th>Summe</th></tr></thead><tbody>
      ${g.rows.map((r) => `<tr${r.n < j.min_n ? ' style="opacity:.65"' : ""}><td class="txt">${esc(r.name)}</td><td class="opt">${r.n}</td><td>${r.wins} von ${r.n}</td>
        <td class="${vz(r.avg_pct)}">${pct(r.avg_pct)}</td><td class="${vz(r.sum_eur)}">${signEur(r.sum_eur)}</td></tr>`).join("")}</tbody></table></article>` : "";
    grp.querySelectorAll("[data-g]").forEach((b) => b.addEventListener("click", () => loadJournal(b.dataset.g)));
  } catch (e) { const el = box || sum; if (el?.isConnected) el.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

function openJournalEdit(e) {
  openSheet(`
    <div class="sheet-head"><div><h2>${esc(nameOf(e))}: ${e.action === "kauf" ? "Kauf" : "Verkauf"}</h2><p>${tagDe(e.date)} · ${num(e.shares, 3)} × ${num(e.price)}${e.net_pnl != null ? ` · netto ${signEur(e.net_pnl)}` : ""}</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="sub"><div class="sub-title">Journal</div>
      ${journalFields("je", e.action === "kauf" ? "kauf" : "verkauf", e)}
      ${e.flags.length ? `<p class="reason" style="padding:0;margin-top:12px"><b>Von der App erkannt:</b></p>${e.flags.map((f) => `<div class="warn-line">${esc(f)}</div>`).join("")}` : ""}
      ${e.empfehlung ? `<p class="reason" style="padding:0">Stand deiner Regeln beim Verkauf: ${esc(RULE_STATE[e.empfehlung] || e.empfehlung)}</p>` : ""}
      <div class="btn-row"><button class="btn" id="je-go">Speichern</button></div></div>`);
  $("#je-go").addEventListener("click", async () => {
    try {
      await api("/api/tradejournal/note", { body: { profil: S.profile, trade_id: e.id, ...journalRead("je") } });
      closeSheet(); toast("Notiz gespeichert"); S.tj = null; loadJournal();
    } catch (err) { toast(err.message); }
  });
}

// Steuer im Depot: Freibetrag, Verlusttöpfe, was ein Verkauf heute netto bringt
const signEur = (v) => (v == null ? "–" : `${v > 0.005 ? "+" : v < -0.005 ? "−" : ""}${eur(Math.abs(v))}`);
const colorOf = (v) => (v > 0.005 ? "var(--green)" : v < -0.005 ? "var(--red)" : "inherit");

async function loadTax() {
  const box = $("#tax"); if (!box) return;
  try {
    const t = await api(`/api/tax?${q()}`);
    if (!$("#tax")) return;
    const st = t.state, used = st.allowance_used, al = t.allowance || 0;
    const usedPct = al ? Math.min(100, used / al * 100) : 100;
    const rl = t.realized || {}, sold = rl.verkauf || {}, div = rl.dividende || {};
    const ps = t.positions || [];
    const extra = taxExtraCards(t);
    box.innerHTML = cols(`<article class="card">${kopf(`Steuer ${t.year}`, `Satz ${num(st.rate * 100, 3)} % mit Soli${t.church_tax ? ` und ${num(t.church_tax * 100, 0)} % Kirchensteuer` : ""}. Schätzung, keine Steuerberatung.`)}
      <div class="facts">${fact("Freibetrag übrig", eur(st.allowance_left))}${fact("Steuer gezahlt", eur(st.tax_paid))}</div>
      <div class="wbar" title="Freibetrag genutzt"><i style="width:${usedPct.toFixed(1)}%;background:${usedPct >= 100 ? "var(--orange)" : "var(--text-2)"}"></i></div>
      <div class="rows">
        <div class="row"><span class="k">Freistellungsauftrag<br><small class="mut">genutzt ${eur(used)}, Rest verfällt am 31.12.</small></span><span class="v">${eur(al)}</span></div>
        <div class="row"><span class="k">Aktien-Verlusttopf<br><small class="mut">nur gegen Gewinne aus Einzelaktien</small></span><span class="v">${eur(st.stock_loss_pot)}</span></div>
        <div class="row"><span class="k">Allgemeiner Verlusttopf<br><small class="mut">ETFs, Hebelpapiere, Dividenden: gegen alles</small></span><span class="v">${eur(st.general_loss_pot)}</span></div>
        <div class="row"><span class="k">Verkäufe ${t.year} (${sold.n || 0})<br><small class="mut">nach Gebühren und Steuer</small></span><span class="v" style="color:${colorOf(sold.net)}">${signEur(sold.net || 0)}</span></div>
        ${(rl.zinsen || {}).n ? `<div class="row"><span class="k">Zinsen auf Cash ${t.year} (${rl.zinsen.n})<br><small class="mut">netto nach Abgeltungsteuer</small></span><span class="v">${eur(rl.zinsen.net)}</span></div>` : ""}
        ${div.n ? `<div class="row"><span class="k">Dividenden ${t.year} (${div.n})<br><small class="mut">netto nach Quellen- und Abgeltungsteuer</small></span><span class="v">${eur(div.net)}</span></div>` : ""}
        <div class="row"><span class="k">Steuerfrei realisierbar<br><small class="mut">Gewinn mit Aktien · mit ETFs (30 % Teilfreistellung)</small></span><span class="v">${eur(t.room.aktie)} · ${eur(t.room.etf)}</span></div>
      </div>
      <div class="btn-row"><button class="btn small ghost" id="tx-edit">Steuerstand anpassen</button></div></article>
    <article class="card">${kopf("Wenn du heute verkaufst", "Jede Position einzeln, nach Kauf- und Verkaufsgebühr")}
      ${ps.length ? `<table class="t lead"><thead><tr><th>Position</th><th class="opt">Vor Steuer</th><th>Steuer</th><th>Netto</th></tr></thead><tbody>
        ${ps.map((x) => `<tr title="${esc(x.note)}"><td>${nameCell(esc(nameOf(x)), x.instrument === "fonds" ? "Renten- oder Geldmarkt-ETF" : esc(ART[x.instrument] || x.instrument))}</td>
          <td class="opt ${vz(x.pnl)}">${signEur(x.pnl)}</td><td>${x.tax < -0.005 ? `${eur(-x.tax)}<small class="ns">Erstattung</small>` : eur(Math.max(0, x.tax))}</td>
          <td class="${vz(x.net)}">${signEur(x.net)}</td></tr>`).join("")}
        </tbody></table>
      <div class="rows">
        <div class="row"><span class="k">Alles verkaufen: Steuer<br><small class="mut">Gewinne und Verluste miteinander verrechnet</small></span><span class="v">${t.tax_all < -0.005 ? `${eur(-t.tax_all)} zurück` : eur(t.tax_all)}</span></div>
        <div class="row"><span class="k">Alles verkaufen: netto</span><span class="v" style="color:${colorOf(t.net_all)}">${signEur(t.net_all)}</span></div>
      </div>` : '<div class="empty">Keine offenen Positionen.</div>'}
      ${(t.hints || []).map((h) => `<p class="reason">${esc(h)}</p>`).join("")}
      <p class="foot-note">Die echte Abrechnung macht der Broker. Die genaue Vorschau mit Stückzahl und Kurs steht unter Depot › Übersicht bei „Verkaufen“.</p></article>${extra.jahr}`,
    `${taxSettingsCard(t)}${extra.sonst}`, true);
    $("#tx-edit").addEventListener("click", () => openTaxEdit(t));
    bindTaxSettings(t);
  } catch (e) { ($("#tax") || {}).innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

// Steuer-Einstellungen je Kunde: Kirchensteuer gilt für alle Depots, Veranlagung bestimmt den Sparer-Pauschbetrag
function taxSettingsCard(t) {
  const se = t.settings; if (!se) return "";
  const pr = se.parts, ct = se.church_tax;
  const seg = (id, opts, cur) => `<div class="segmented" id="${id}">${opts.map(([v, l]) => `<button data-v="${v}" class="${String(v) === String(cur) ? "on" : ""}">${l}</button>`).join("")}</div>`;
  return `<article class="card tx-set"><div class="card-head"><div><h3 class="card-title">Steuer-Einstellungen</h3><div class="card-sub">gelten für alle Depots in der App</div></div></div>
    <div class="rows">
      <div class="row"><span class="k">Kirchensteuer<br><small class="mut">8 % in Bayern und Baden-Württemberg, sonst 9 %</small></span><span class="v">${seg("tx-church", [[0, "keine"], [0.08, "8 %"], [0.09, "9 %"]], ct)}</span></div>
      ${se.church_mixed ? '<div class="warn-line">Die Depots hatten bisher unterschiedliche Sätze. Eine Auswahl setzt alle gleich.</div>' : ""}
      <div class="row"><span class="k">Kapitalertragsteuer<br><small class="mut">${ct ? `25 % gemindert um die Kirchensteuer: Ertrag / (4 + ${num(ct, 2)})` : "25 % auf den Ertrag"}</small></span><span class="v">${num(pr.kest * 100, 2)} %</span></div>
      <div class="row"><span class="k">Solidaritätszuschlag<br><small class="mut">5,5 % der Kapitalertragsteuer</small></span><span class="v">${num(pr.soli * 100, 2)} %</span></div>
      ${ct ? `<div class="row"><span class="k">Kirchensteuer<br><small class="mut">${num(ct * 100, 0)} % der Kapitalertragsteuer</small></span><span class="v">${num(pr.church * 100, 2)} %</span></div>` : ""}
      <div class="row"><span class="k"><b>Zusammen</b><br><small class="mut">gilt für Verkäufe, Dividenden, Vorschau, Vorabpauschale und Kosten-Check</small></span><span class="v"><b>${num(pr.total * 100, 3)} %</b></span></div>
      <div class="row"><span class="k">Veranlagung<br><small class="mut">Sparer-Pauschbetrag ${eur(se.pauschbetrag)} im Jahr</small></span><span class="v">${seg("tx-joint", [[0, "allein"], [1, "zusammen"]], se.joint ? 1 : 0)}</span></div>
    </div>
    <h4 class="sub-title" style="margin-top:14px">Freistellungsaufträge</h4>
    <div class="rows">
      ${se.depots.map((d) => `<div class="row"><span class="k">${esc(d.name)}</span><span class="v"><input class="tx-fsa" data-n="${esc(d.name)}" inputmode="decimal" value="${deIn(d.allowance, 0)}"> €</span></div>`).join("")}
      <div class="row"><span class="k">Summe in der App<br><small class="mut">höchstens ${eur(se.pauschbetrag)} über alle Banken zusammen</small></span><span class="v" style="color:${se.allowance_over > 0 ? "var(--orange)" : "inherit"}">${eur(se.allowance_total)}</span></div>
    </div>
    ${se.allowance_over > 0 ? `<div class="warn-line">Die Depots in der App summieren ${eur(se.allowance_over)} mehr als der Pauschbetrag. Bei echten Banken prüft das Bundeszentralamt für Steuern die Summe. Übungsdepots ohne echte Bank zählen dort nicht.</div>` : ""}
    <div class="btn-row"><button class="btn ghost" id="tx-fsa-go">Freistellungsaufträge speichern</button></div>
    <p class="foot-note" style="margin:12px 0 0">Der Broker zieht Kirchensteuer nur ab, wenn ihm das Bundeszentralamt die Religionszugehörigkeit meldet. Bei Sperrvermerk wird sie über die Steuererklärung (Anlage KAP) erhoben.</p></article>`;
}

function taxExtraCards(t) {
  const w = t.withholding || {}, v = t.vorabpauschale || {}, se = t.settings || {};
  const qst = (w.countries || []).length ? `<article class="card"><div class="card-head"><div><h3 class="card-title">Quellensteuer ${t.year}</h3><div class="card-sub">auf gebuchte Dividenden dieses Depots</div></div></div>
    <div class="scroll-x" style="margin-top:10px"><table class="bt"><thead><tr><th>Land</th><th>einbehalten</th><th>anrechenbar</th><th>nicht anrechenbar</th></tr></thead><tbody>
      ${w.countries.map((c) => `<tr><td>${esc(c.country)}<br><small class="mut">${num(c.rate * 100, c.rate * 100 % 1 ? 3 : 0)} %, DBA ${num(c.creditable * 100, 0)} %</small></td><td>${eur(c.withheld)}</td><td>${eur(c.credited)}</td><td>${eur(c.reclaimable)}</td></tr>`).join("")}
    </tbody></table></div>
    <div class="rows"><div class="row"><span class="k">Zusammen<br><small class="mut">auf ${eur(w.gross)} Bruttodividenden</small></span><span class="v">${eur(w.withheld)}</span></div></div>
    <p class="reason" style="padding:0">Anrechenbar ist höchstens der Satz aus dem Doppelbesteuerungsabkommen und nur, soweit deutsche Steuer anfällt. Liegt die Dividende im Freibetrag, führt die Bank die Quellensteuer in einem Quellensteuertopf und rechnet sie im selben Jahr auf spätere steuerpflichtige Erträge an; was am Jahresende übrig bleibt, geht in der Regel verloren. Die App rechnet diesen Topf nicht nach. ${w.reclaimable > 0 ? `Die ${eur(w.reclaimable)} über dem Abkommenssatz erstattet nur das Finanzamt des Herkunftslands auf Antrag (mit Wohnsitzbescheinigung des deutschen Finanzamts).` : ""}</p></article>` : "";
  const vb = v.booked || {};
  const vapBooked = (vb.n || (vb.missing || []).length) ? `<article class="card"><div class="card-head"><div><h3 class="card-title">Vorabpauschale ${vb.year}, ${vb.date ? "gebucht am " + deDate(vb.date) : "nicht gebucht"}</h3><div class="card-sub">von der App gebucht wie beim Broker, Steuer im Jahr ${vb.booked_in}</div></div></div>
    <div class="rows">
      ${(vb.rows || []).map((r) => `<div class="row"><span class="k">${esc(r.ticker)}</span><span class="v">${eur(r.vap)}</span></div>`).join("")}
      <div class="row"><span class="k"><b>Zusammen</b><br><small class="mut">davon steuerpflichtig ${eur(vb.taxable)} nach 30 % Teilfreistellung</small></span><span class="v"><b>${eur(vb.vap)}</b></span></div>
      <div class="row"><span class="k">Steuer vom Cash abgezogen<br><small class="mut">gegen Freibetrag und allgemeinen Topf ${vb.booked_in}</small></span><span class="v">${eur(vb.tax)}</span></div>
    </div>
    <p class="reason" style="padding:0">Beim Verkauf mindert die gebuchte Vorabpauschale den Gewinn der verkauften Anteile; Vorschau und Buchung rechnen das. ${(vb.missing || []).length ? `Nicht gebucht, weil der Kurs vom Jahresende fehlt: ${esc(vb.missing.join(", "))}.` : ""} Weicht die Abrechnung des Brokers ab, lässt sich der Steuerstand oben von Hand anpassen.</p></article>` : "";
  const vap = v.vap > 0.005 ? `<article class="card"><div class="card-head"><div><h3 class="card-title">Vorabpauschale Anfang ${(v.year || t.year) + 1}</h3><div class="card-sub">thesaurierende ETFs dieses Depots, Basiszins ${num(v.basiszins_pct, 2)} %</div></div></div>
    <div class="rows">
      <div class="row"><span class="k">Vorabpauschale ${v.year}<br><small class="mut">Wert 1.1. × Basiszins × 0,7, höchstens der Wertzuwachs</small></span><span class="v">${eur(v.vap)}</span></div>
      <div class="row"><span class="k">Davon steuerpflichtig<br><small class="mut">nach 30 % Teilfreistellung</small></span><span class="v">${eur(v.taxable)}</span></div>
      <div class="row"><span class="k">Steuer, wenn der Freibetrag ${(v.year || t.year) + 1} nicht reicht<br><small class="mut">gegen den vollen Freistellungsauftrag dieses Depots, ${num(t.state.rate * 100, 2)} %</small></span><span class="v">${eur(v.tax)}</span></div>
    </div>
    <p class="reason" style="padding:0">Der Broker bucht sie am ersten Werktag des neuen Jahres vom Verrechnungskonto, die App bucht sie am selben Tag. Beim Verkauf zieht der Broker sie vom Gewinn ab; die App rechnet das in der Vorschau und beim Buchen ebenso. Kurs zum Jahresende geschätzt mit dem letzten Kurs.</p></article>` : "";
  const ft = (se.fund_types || []).map(([l, p]) => `<div class="row"><span class="k">${esc(l)}</span><span class="v">${num(p * 100, 0)} % steuerfrei</span></div>`).join("");
  const more = `<details class="card fold"><summary>${foldHead("Was sonst noch dazukommen kann", "Regeln, die die App nicht einzeln rechnet")}</summary><div class="in">
    <div class="rows" style="margin-top:0">
      <div class="row"><span class="k">Teilfreistellung je Fondsart<br><small class="mut">§ 20 InvStG; die App rechnet ETFs als Aktienfonds</small></span></div>${ft}
      <div class="row"><span class="k">NV-Bescheinigung<br><small class="mut">Liegt das gesamte zu versteuernde Einkommen unter dem Grundfreibetrag (2026: 12.348 €), stellt das Finanzamt sie auf Antrag aus. Der Broker behält dann keine Abgeltungsteuer ein, auch über den Pauschbetrag hinaus. Die Rechnungen der App gehen von Steuerabzug aus.</small></span></div>
      <div class="row"><span class="k">Günstigerprüfung<br><small class="mut">Ist der persönliche Steuersatz unter 25 %, rechnet das Finanzamt Kapitalerträge auf Antrag (Anlage KAP) mit diesem Satz und erstattet die Differenz. Braucht das ganze Einkommen, deshalb nicht in der App.</small></span></div>
      <div class="row"><span class="k">Verlustbescheinigung<br><small class="mut">Bis 15.12. beim Broker beantragt, lassen sich Verluste aus diesem Depot in der Steuererklärung mit Gewinnen bei einer anderen Bank verrechnen. Der Topf startet dort im neuen Jahr dann leer.</small></span></div>
      <div class="row"><span class="k">Ehegatten<br><small class="mut">Bei gemeinsamem Freistellungsauftrag verrechnet die Bank zum Jahresende Verluste des einen mit Gewinnen des anderen, nur für Depots bei derselben Bank. Die App rechnet je Depot.</small></span></div>
    </div></div></details>`;
  return { jahr: qst + vapBooked + vap, sonst: more };
}

function bindTaxSettings(t) {
  const save = async (body, msg) => {
    try { await api("/api/tax/settings", { body }); toast(msg); S.positions = null; loadTax(); }
    catch (e) { toast(e.message); }
  };
  $$("#tx-church button").forEach((b) => b.addEventListener("click", () => save({ church_tax: +b.dataset.v }, "Kirchensteuer für alle Depots gespeichert")));
  $$("#tx-joint button").forEach((b) => b.addEventListener("click", () => save({ joint: b.dataset.v === "1" }, "Veranlagung gespeichert")));
  const go = $("#tx-fsa-go");
  if (go) go.addEventListener("click", () => {
    const al = {}; $$(".tx-fsa").forEach((i) => { al[i.dataset.n] = parseEur(i.value); });
    save({ allowances: al }, "Freistellungsaufträge gespeichert");
  });
}

function openTaxEdit(t) {
  const st = t.state;
  openSheet(`
    <div class="sheet-head"><div><h2>Steuerstand ${t.year}</h2><p>Werte aus der Abrechnung deines Brokers übernehmen</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="sub"><div class="form">
      <div class="field"><label>Freistellungsauftrag bei diesem Broker (€)</label><input id="tx-al" inputmode="decimal" value="${deIn(t.allowance, 0)}"></div>
      <div class="field"><label>Davon schon genutzt (€)</label><input id="tx-used" inputmode="decimal" value="${deIn(st.allowance_used)}"></div>
      <div class="field"><label>Aktien-Verlusttopf (€)</label><input id="tx-sp" inputmode="decimal" value="${deIn(st.stock_loss_pot)}"></div>
      <div class="field"><label>Allgemeiner Verlusttopf (€)</label><input id="tx-gp" inputmode="decimal" value="${deIn(st.general_loss_pot)}"></div>
    </div>
    <p class="reason" style="padding:0">Den Freistellungsauftrag (bis 1.000 €, verheiratet 2.000 €) kannst du auf mehrere Broker aufteilen. Verlusttöpfe stehen in der Jahresabrechnung oder im Steuerreport des Brokers.</p>
    <div class="btn-row"><button class="btn" id="tx-go">Speichern</button></div></div>`);
  $("#tx-go").addEventListener("click", async () => {
    try {
      await api("/api/tax/state", { body: { profil: S.profile, allowance: parseEur($("#tx-al").value), allowance_used: parseEur($("#tx-used").value),
        stock_loss_pot: parseEur($("#tx-sp").value), general_loss_pot: parseEur($("#tx-gp").value) } });
      closeSheet(); toast("Steuerstand gespeichert"); S.positions = null; await refreshOverview(); renderDepot();
    } catch (e) { toast(e.message); }
  });
}

async function loadRisk() {
  const box = $("#risk"); if (!box) return;
  try {
    const r = await api(`/api/risk?${q()}`);
    if (!box.isConnected) return;
    const KLASSE = { ETFs: C_CORE, Aktien: C_SCR };
    const cash = { label: "Cash", pct: r.cash_pct, c: "var(--text-3)" };
    const groups = {
      pos: r.positions.map((p) => ({ label: nameOf(p), pct: p.weight_pct, c: KLASSE[p.asset_class] })),
      klasse: (r.asset_classes || []).map((x) => ({ ...x, c: KLASSE[x.label] })),
      sektor: r.sectors.map((x) => ({ label: x.sector, pct: x.pct })),
      land: r.countries || [],
    };
    const bars = (k) => [...groups[k]].sort((a, b) => b.pct - a.pct).concat(cash)
      .map((x) => `<div><div class="row"><span class="k">${esc(x.label)}</span><span class="v">${num(x.pct, 0)} %</span></div>
        <div class="wbar"><i style="width:${Math.max(1, x.pct).toFixed(1)}%;background:${x.c || "var(--text-2)"}"></i></div></div>`).join("");
    const SEG = [["pos", "Positionen"], ["klasse", "Anlageklasse"], ["sektor", "Branche"], ["land", "Land"]];
    const cur0 = SEG.some(([k]) => k === S.allocBy) ? S.allocBy : "pos";
    const fremd = [r.usd_pct ? `${num(r.usd_pct, 0)} % in Dollar` : "", r.fx_pct > (r.usd_pct || 0) + 0.5 ? `${num(r.fx_pct, 0)} % in Fremdwährung` : ""].filter(Boolean).join(", ");
    box.innerHTML = cols(`<article class="card">${kopf("Wie dein Depot verteilt ist", `${eur(r.equity)} mit Cash, ohne Sparpläne${fremd ? `, davon ${fremd}` : ""}`)}
      ${r.positions.length ? `<div class="btn-row chips-row" id="alloc-seg">${SEG.map(([k, l]) => `<button class="fchip${k === cur0 ? " on" : ""}" data-a="${k}" type="button">${l}</button>`).join("")}</div>` : ""}
      <div class="rows" id="alloc-rows">${bars(cur0)}</div>
      <p class="foot-note" id="alloc-note" ${cur0 === "land" ? "" : "hidden"}>Land des Firmensitzes. ETFs streuen über viele Länder und stehen deshalb gesammelt.</p>
    </article>
    <article class="card">${kopf("Wenn der Markt fällt", "Geschätzt über das Beta: wie stark jede Position Marktbewegungen mitmacht")}
      <div class="rows">${r.stress.map((x) => `<div class="row"><span class="k">${esc(x.label)}</span><span class="v ${vz(x.eur)}">${signEur(x.eur)} <span class="mut">${num(Math.abs(x.pct), 1)} %</span></span></div>`).join("")}</div>
      ${r.positions.length ? "" : '<p class="reason">Ohne Positionen ist alles Cash, also kein Marktrisiko.</p>'}
    </article>`,
    `<article class="card">${kopf("Klumpen im Depot", "Stand heute gegen deine Limits")}
      <div class="rows">${r.lights.map((l) => `<div class="row"><span class="k">${esc(l.label)}${l.hint ? `<br><small class="mut">${esc(l.hint)}</small>` : ""}</span><span class="v">${l.color === "green" ? esc(l.value).replace(/(\d) von (\d)/, "$1&nbsp;von&nbsp;$2") : status(l.value, l.color)}</span></div>`).join("")}</div>
      ${r.plan?.tradeoff ? `<div class="warn-line">${esc(r.plan.tradeoff)}</div>` : ""}
    </article>${limitsCard(r.limits_detail)}`, true);
    $("#alloc-seg")?.addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-a]"); if (!b) return;
      S.allocBy = b.dataset.a;
      $("#alloc-seg").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
      $("#alloc-rows").innerHTML = bars(S.allocBy);
      $("#alloc-note").hidden = S.allocBy !== "land";
    });
  } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

/* ---------- Watchlist ---------- */

async function renderWatch() {
  view.innerHTML = `${head("watch")}<div id="wl"><div class="skeleton"></div></div>
    <p id="view-price-status" class="foot-note" role="status"></p>
    <article class="card">${kopf("Aktie hinzufügen", "Der Tageslauf meldet Kursalarme, neue Signale und Quartalszahlen. Termine stehen unter Depot › Termine.")}
      <div class="inline-form">
        <div class="field"><label>Kürzel, z. B. RHM.DE oder NVDA</label><input id="w-t" autocapitalize="characters" placeholder="Kürzel"></div>
        <div class="field"><label>Alarm über</label><input id="w-a" inputmode="decimal" placeholder="optional"></div>
        <div class="field"><label>Alarm unter</label><input id="w-b" inputmode="decimal" placeholder="optional"></div>
        <button class="btn" id="w-go">Hinzufügen</button>
      </div></article>`;
  $("#w-go").addEventListener("click", async () => {
    const t = $("#w-t").value.trim().toUpperCase(); if (!t) return;
    $("#w-go").disabled = true;
    try { await api("/api/watch/add", { body: { profil: S.profile, ticker: t, above: $("#w-a").value, below: $("#w-b").value } }); toast(`${t} beobachtet`); renderWatch(); }
    catch (e) { toast(e.message); $("#w-go").disabled = false; }
  });
  $("#w-t").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#w-go").click(); });
  loadWatchRows();
}

async function loadWatchRows(fresh = false) {
  const box = $("#wl"), profile = S.profile;
  if (!box) return;
  const request = Symbol();
  box.priceRequest = request;
  try {
    const ws = await api(`/api/watchlist?${q("&leicht=1")}`);
    if (!box.isConnected || S.profile !== profile || box.priceRequest !== request) return;
    S.watchRows = ws;
    drawWatchRows();
  } catch (e) {
    if (box.isConnected && box.priceRequest === request && !fresh) box.innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }
}

// Spalten der Watchlist: Schlüssel, Kopf, Wert zum Sortieren, Standardrichtung beim ersten Tipp
const WATCH_COLS = [
  ["name", "Aktie", (w) => (w.name || w.ticker).toLowerCase(), 1],
  ["price", "Kurs", null, 0],
  ["change_pct", "Heute", (w) => w.change_pct, -1],
  ["since_pct", "Seit Aufnahme", (w) => w.since_pct, -1],
  ["comp_rank", "Rang", (w) => w.comp_rank, -1],
  ["rsi14", "RSI", (w) => w.rsi14, -1],
  ["signal", "Signal", (w) => (w.signal ? 1 : 0), -1],
  ["alarm", "Alarm", null, 0],
  ["added", "Aufgenommen", (w) => w.added, -1],
];
const shortDate = (d) => (d ? new Date(d).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "2-digit" }) : "–");

function drawWatchRows() {
  const box = $("#wl"), all = S.watchRows || [];
  if (!box) return;
  if (!all.length) { box.innerHTML = '<div class="empty">Noch nichts auf der Watchlist. Füge unten eine Aktie hinzu oder tippe bei einem Signal auf „Zur Watchlist“.</div>'; return; }
  const f = sortPref("watch", { k: "added", dir: -1 });
  const col = WATCH_COLS.find((c) => c[0] === f.k && c[2]) || WATCH_COLS.at(-1);
  const ws = sortBy(all, col[2], f.dir);
  const head = WATCH_COLS.map(([k, l, get]) => get
    ? `<th data-sort="${k}" class="${col[0] === k ? "on" : ""}" ${k === "comp_rank" ? 'title="Rang aus der letzten Berechnung"' : k === "since_pct" ? 'title="Kursänderung seit dem Tag, an dem die Aktie auf die Watchlist kam"' : ""}>${l}${col[0] === k ? (f.dir < 0 ? " ↓" : " ↑") : ""}</th>`
    : `<th>${l}</th>`).join("") + "<th></th>";
  box.innerHTML = `<article class="card">${kopf("Deine Watchlist", `${all.length} ${all.length === 1 ? "Aktie" : "Aktien"}, antippen für Chart, Kennzahlen und Kursalarm`)}
      <div class="tscroll"><table class="t watch-t"><thead><tr>${head}</tr></thead><tbody>
      ${ws.map((w) => `<tr class="tap" data-w="${all.indexOf(w)}"><td>${nameCell(esc(nameOf(w)), tk(w))}</td>
        <td data-live-price="${esc(w.ticker)}">${w.price == null ? "–" : num(w.price) + " " + cur(w.currency)}${kursAlt(w)}</td>
        <td class="${w.change_pct == null ? "" : w.change_pct >= 0 ? "up" : "dn"}">${pct(w.change_pct)}</td>
        <td class="${(w.since_pct ?? 0) >= 0 ? "up" : "dn"}" data-live-since="${esc(w.ticker)}" ${w.added_price ? `data-p0="${w.added_price}"` : ""}
          title="${w.added_price ? `Aufnahme ${shortDate(w.added)} zu ${num(w.added_price)} ${cur(w.currency)}` : ""}">${pct(w.since_pct)}</td>
        <td>${w.comp_rank == null ? "–" : num(w.comp_rank * 100, 0) + " %"}</td>
        <td>${w.rsi14 == null ? "–" : num(w.rsi14, 0)}</td>
        <td>${w.signal ? status("Signal", "grey") : '<span class="mut">–</span>'}</td>
        <td>${w.triggered ? status("erreicht", "orange") : [w.above ? "über " + num(w.above) : "", w.below ? "unter " + num(w.below) : ""].filter(Boolean).join(" · ") || (w.earnings ? "Zahlen " + new Date(w.earnings).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" }) : "–")}</td>
        <td class="mut">${shortDate(w.added)}</td>
        <td><button class="pill-btn" data-del="${esc(w.ticker)}" title="Entfernen">✕</button></td></tr>`).join("")}
      </tbody></table></div></article>`;
  box.querySelectorAll("th[data-sort]").forEach((th) => th.addEventListener("click", () => {
    const c = WATCH_COLS.find((x) => x[0] === th.dataset.sort);
    if (f.k === c[0]) f.dir = -f.dir; else { f.k = c[0]; f.dir = c[3]; }
    sortSave(); drawWatchRows();
  }));
  box.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async (e) => {
    e.stopPropagation(); await api("/api/watch/remove", { body: { profil: S.profile, ticker: b.dataset.del } }); renderWatch(); }));
  box.querySelectorAll("[data-w]").forEach((tr) => tr.addEventListener("click", () => openWatch(all[+tr.dataset.w])));
}

function openWatch(w) {
  const c = (S.scan?.cands || []).find((x) => x.ticker === w.ticker);
  if (c) return openSignal(c);
  openSheet(`<div class="sheet-head"><div><h2>${esc(w.name)}</h2><p>${esc(w.ticker)} · Watchlist</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="sub">${tvBlock(w.ticker, { above: w.above, below: w.below })}</div>
    ${stockBlock(w.ticker)}
    ${compareBlock(w.ticker)}
    <div class="sub"><div class="sub-title">Alarm ändern</div><div class="form">
      <div class="field"><label>Alarm über</label><input id="wa" inputmode="decimal" value="${w.above ?? ""}"></div>
      <div class="field"><label>Alarm unter</label><input id="wb" inputmode="decimal" value="${w.below ?? ""}"></div></div>
      <div class="btn-row"><button class="btn" id="wsave">Speichern</button></div></div>`);
  $("#wsave").addEventListener("click", async () => {
    try {
      await api("/api/watch/add", { body: { profil: S.profile, ticker: w.ticker, above: $("#wa").value, below: $("#wb").value } });
      closeSheet(); toast("Alarm gespeichert"); renderWatch();
    } catch (e) { toast(e.message); }
  });
}

const dayFmt = (d, wd = true) => new Date(d).toLocaleDateString("de-DE", wd ? { weekday: "short", day: "2-digit", month: "2-digit" } : { day: "2-digit", month: "2-digit" });

async function loadCalendar(box) {
  if (!box) return;
  try {
    const ev = await api(`/api/calendar?${q()}`);
    const wo = { depot: "im Depot", watch: "auf der Watchlist", signal: "aktuelles Signal" };
    const line = (e) => e.kind === "Dividende"
      ? `<span>${nameCell(`${esc(e.name)}: Dividende`, `Ex-Tag, Zahlung am ${tagDe(e.pay_date)}${e.status === "geschätzt" ? " · geschätzt" : ""}`)}</span><span>${e.net == null ? `${num(e.per_share)} ${esc(cur(e.currency))} je Stück` : `${eur(e.net)} netto`}</span>`
      : `<span>${nameCell(`${esc(e.name)}${e.ticker ? `: ${esc(e.kind || "Quartalszahlen")}` : ""}`, wo[e.group] || "")}</span><span></span>`;
    box.innerHTML = `<article class="card"><div class="card-head"><div><h3 class="card-title">Nächste Termine</h3>
      <div class="card-sub">Quartalszahlen, Ex-Tage und Zinsentscheide der nächsten 45 Tage, für Depot, Watchlist und aktuelle Signale</div></div>
      <button class="pill-btn" id="cal-r" type="button">Neu laden</button></div>
      <div class="cal-list">${ev.length ? ev.map((e) => `<div class="ev"><span class="d">${dayFmt(e.date)}</span>${line(e)}</div>`).join("")
        : '<div class="empty">Keine Termine gespeichert. Der Tageslauf lädt sie, oder tippe auf „Neu laden“.</div>'}</div></article>`;
    $("#cal-r").addEventListener("click", async () => {
      $("#cal-r").disabled = true; toast("Termine und Dividenden werden geladen …");
      try { await api("/api/earnings/refresh", { body: { profil: S.profile } }); } catch (e) { toast(e.message); }
      loadCalendar(box);
    });
  } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

function receivedCard(d) {
  const SHOW = 8;
  const years = d.years.map((y) => `<tr><td><b>${y.year}</b>${y.months < 12 ? ` <span class="mut">bis jetzt</span>` : ""}</td>
    <td class="opt">${eur(y.gross)}</td><td class="opt">${y.tax ? "−" + eur(y.tax) : "–"}</td><td><b>${eur(y.net)}</b></td>
    <td>${eur(y.per_month)}</td><td class="opt">${y.count}${y.estimated ? ` <span class="mut">(${y.estimated} von der App)</span>` : ""}</td></tr>`).join("");
  const items = d.items.map((r, i) => `<tr${i >= SHOW ? " data-more hidden" : ""}><td>${nameCell(esc(nameOf(r)), esc(r.ticker))}</td>
    <td>${tagDe(r.date)}</td>
    <td class="opt">${eur(r.gross)}</td><td class="opt">${r.tax ? "−" + eur(r.tax) : "–"}</td><td><b>${eur(r.net)}</b></td>
    <td class="opt">${r.source === "Abrechnung" ? "Abrechnung" : "von der App"}</td></tr>`).join("");
  const more = d.items.length > SHOW ? `<div class="btn-row"><button class="pill-btn" data-show-all>alle ${d.items.length} Zahlungen zeigen</button></div>` : "";
  return `<article class="card">${kopf("Erhaltene Dividenden", "Gebuchte Zahlungen, netto nach Quellensteuer und Steuer", "termine", "Erwartete")}
    ${d.count ? `<div class="tscroll"><table class="t div-t"><thead><tr><th>Jahr</th><th class="opt">Brutto</th><th class="opt">Steuer</th><th>Netto</th><th>Ø Monat</th><th class="opt">Zahlungen</th></tr></thead>
      <tbody>${years}</tbody></table></div>
      <h4 class="sub-title" style="margin-top:14px">Letzte Zahlungen</h4>
      <div class="tscroll"><table class="t div-t"><thead><tr><th>Aktie</th><th>Datum</th><th class="opt">Brutto</th><th class="opt">Steuer</th><th>Netto</th><th class="opt">Quelle</th></tr></thead>
      <tbody>${items}</tbody></table></div>${more}
      <p class="mut small">„Abrechnung“: aus der eingelesenen Trade-Republic-Abrechnung. „von der App“: am Ex-Tag mit dem Yahoo-Betrag gebucht, bis die Abrechnung sie ersetzt. Ø Monat im laufenden Jahr: bisherige Summe durch die vergangenen Monate.</p>`
      : '<div class="empty">Noch keine Dividenden gebucht. Sie kommen mit dem Tageslauf oder beim Einlesen der Abrechnungen.</div>'}</article>`;
}

function dividendCard(d) {
  const t = d.total, seen = new Set(), SHOW = 8;
  const rows = d.items.map((r, i) => {
    const first = !seen.has(r.ticker); seen.add(r.ticker);
    const note = first ? (r.note || "").replace(/^Betrag wie letzte Zahlung;? ?/, "") : "";
    const hide = i >= SHOW ? ' data-more hidden' : "";
    return `<tr${hide}><td>${nameCell(esc(nameOf(r)), `${esc(r.ticker)}${r.source === "sparplan" ? " · Sparplan" : ""}`)}</td>
    <td>${dayFmt(r.ex_date, false)}</td><td>${dayFmt(r.pay_date, false)}</td>
    <td class="opt">${num(r.per_share, 4).replace(/0{1,2}$/, "")} ${cur(r.currency)}${r.amount_known ? "" : '<span class="mut">*</span>'}</td>
    <td class="opt">${r.gross == null ? "–" : eur(r.gross)}</td><td class="opt">${r.withholding ? "−" + eur(r.withholding) : "–"}</td>
    <td class="opt">${r.tax ? "−" + eur(r.tax) : "–"}</td><td><b>${r.net == null ? "–" : eur(r.net)}</b></td>
    <td class="opt"><span class="mut">${r.status === "geschätzt" ? "geschätzt" : "angekündigt"}</span></td></tr>
    ${note ? `<tr class="note"${hide}><td colspan="9" class="mut">${esc(note)}</td></tr>` : ""}`;
  }).join("");
  const more = d.items.length > SHOW ? `<div class="btn-row"><button class="pill-btn" data-show-all>alle ${d.items.length} Zahlungen zeigen</button></div>` : "";
  return `<article class="card">${kopf("Erwartete Dividenden", `Nächste 12 Monate nach Steuern, für offene Positionen${d.plans_included ? " und Sparpläne" : ""}. Schätzung, keine Steuerberatung.`, "aktivitaet", "Erhaltene")}
    <div class="facts">${fact("Nächste 30 Tage", eur(d.next_30.net))}${fact("Nächste 12 Monate", `${eur(t.net)}<small>brutto ${eur(t.gross)}</small>`)}${fact("Davon Steuern", eur(t.withholding + t.tax))}${fact(`Freibetrag ${new Date().getFullYear()} übrig`, eur(d.allowance_left))}</div>
    ${divMonths(d.months)}
    ${d.yield_on_cost != null ? `<p class="mut small" style="margin:4px 0 0">Im Schnitt ${eur(d.net_per_month)} netto im Monat · Rendite auf den Einstand ${num(d.yield_on_cost, 2)} % brutto${d.yield_on_cost_payers != null && Math.abs(d.yield_on_cost_payers - d.yield_on_cost) > 0.05 ? ` (nur Dividendenzahler ${num(d.yield_on_cost_payers, 2)} %)` : ""}</p>` : ""}
    ${d.items.length ? `<div class="tscroll"><table class="t div-t"><thead><tr><th>Aktie</th><th>Ex-Tag</th><th>Zahltag</th><th class="opt">je Stück</th><th class="opt">Brutto</th><th class="opt">Quellenst.</th><th class="opt">Steuer</th><th>Netto</th><th class="opt"></th></tr></thead>
      <tbody>${rows}</tbody></table></div>${more}
      <p class="mut small">Ex-Tag: Wer die Aktie am Vortag hält, bekommt die Dividende. * Betrag noch nicht angekündigt, gerechnet mit der letzten Zahlung. „geschätzt“: Termin aus dem üblichen Rhythmus fortgeschrieben. Steuer in Reihenfolge der Zahltage gegen Freibetrag und allgemeinen Verlusttopf.${d.items.some((r) => r.source === "sparplan") ? " Sparplan: mit den bis zum Ex-Tag noch fälligen Raten zum letzten Kurs." : ""}</p>`
      : '<div class="empty">Keine Dividenden in den nächsten 12 Monaten erwartet.</div>'}
    ${(d.hints || []).map((h) => `<p class="mut small">${esc(h)}</p>`).join("")}
    ${d.items.length ? `<div class="btn-row"><button class="pill-btn" data-ical>Im Kalender abonnieren</button></div><div data-ical-out></div>` : ""}</article>`;
}

// Zwölf Monate netto als Balken: angekündigt voll, geschätzt heller
function divMonths(months) {
  if (!months || !months.length || !months.some((m) => m.net > 0)) return "";
  const mx = Math.max(...months.map((m) => m.net), 1);
  return `<div class="div-months" role="img" aria-label="Dividenden netto je Monat">${months.map((m) => {
    const lbl = new Date(m.month + "-01").toLocaleDateString("de-DE", { month: "short" }).replace(".", "");
    const hc = (m.confirmed / mx) * 100, he = (m.estimated / mx) * 100;
    return `<div class="dm" title="${esc(lbl)}: ${eur(m.net)} netto"><span class="dm-v">${m.net >= 1 ? nf(0).format(m.net) : ""}</span>
      <div class="dm-bar"><i style="height:${hc.toFixed(1)}%"></i><i class="est" style="height:${he.toFixed(1)}%"></i></div><span class="dm-l">${esc(lbl)}</span></div>`;
  }).join("")}</div><p class="mut small" style="margin:2px 0 0">Netto je Monat in €, kräftig = angekündigt, blass = geschätzt.</p>`;
}

function bindIcal(box) {
  box.querySelectorAll("[data-ical]").forEach((b) => b.addEventListener("click", async () => {
    const out = b.closest("article").querySelector("[data-ical-out]");
    try {
      const r = await api("/api/dividends/kalender", { body: { profil: S.profile } });
      const url = location.origin + r.path;
      out.innerHTML = `<div class="field" style="margin-top:8px"><label>Abo-Adresse (privat, nicht weitergeben)</label><input readonly value="${esc(url)}"></div>
        <div class="btn-row"><a class="pill-btn" href="${esc(url.replace(/^https?:/, "webcal:"))}">In Kalender-App öffnen</a>
        <button class="pill-btn" data-ical-copy>Kopieren</button><button class="pill-btn" data-ical-new>Neue Adresse</button></div>
        <p class="mut small">Der Kalender holt Ex-Tage und Zahltage selbst, etwa alle 12 Stunden. Erreichbar überall dort, wo die App erreichbar ist (zu Hause oder über Tailscale). „Neue Adresse“ macht die alte ungültig.</p>`;
      out.querySelector("[data-ical-copy]").addEventListener("click", () => { navigator.clipboard?.writeText(url); toast("Adresse kopiert"); });
      out.querySelector("[data-ical-new]").addEventListener("click", async () => {
        await api("/api/dividends/kalender", { body: { profil: S.profile, neu: true } }); toast("Neue Adresse erzeugt"); b.click();
      });
    } catch (e) { toast(e.message); }
  }));
}

/* ---------- Vergleich gegen Index und Sektor ---------- */

function compareBlock(ticker) {
  return `<div class="sub" data-cmp="${esc(ticker)}"><div class="sub-title">Vergleich 1 Jahr</div>
    <div class="cmp-chart"></div><div class="cmp-legend"></div></div>`;
}
async function renderCompare(wrap) {
  const LW = window.LightweightCharts; if (!LW) return;
  let d;
  try { d = await api(`/api/compare?ticker=${encodeURIComponent(wrap.dataset.cmp)}`); } catch (e) { return; }
  if (!d.dates?.length) return;
  const box = wrap.querySelector(".cmp-chart");
  const chart = LW.createChart(box, { autoSize: true,
    layout: { background: { type: "solid", color: "transparent" }, textColor: "rgba(255,255,255,.55)", fontFamily: "Outfit, system-ui" },
    grid: { vertLines: { visible: false }, horzLines: { color: "rgba(255,255,255,.05)" } },
    rightPriceScale: { borderVisible: false }, timeScale: { borderVisible: false }, handleScroll: false, handleScale: false,
    localization: { locale: "de-DE", priceFormatter: (p) => nf(0).format(p) } });
  wrap._chart = chart;
  const series = [[d.stock, "#86d3a6", d.name], [d.index, "#7fb8ff", d.index_name], [d.sector, "#e4c26b", `Sektor ${d.sector_name}`]];   // esc() beim Bau der Legende
  const leg = [];
  for (const [arr, color, name] of series) {
    if (!arr) continue;
    const s = chart.addSeries(LW.LineSeries, { color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
    s.setData(d.dates.map((t, i) => (arr[i] == null ? { time: t } : { time: t, value: arr[i] })));
    const last = arr.filter((v) => v != null).pop();
    leg.push(`<span><i style="background:${color}"></i>${esc(name)} ${pct(last - 100, 0)}</span>`);
  }
  chart.timeScale().fitContent();
  wrap.querySelector(".cmp-legend").innerHTML = leg.join("");
}

// Stand der eigenen Regeln je Position. Die App nennt nur, welche Regel ausgelöst ist, kein eigenes Urteil.
const RULE_STATE = { verkaufen: "Regel ausgelöst", teilverkauf: "Teilziel erreicht", stop: "Neuer Stop laut Regel", halten: "Keine Regel ausgelöst" };
function actionStatus(p) {
  if (RULE_STATE[p.action] && p.action !== "halten") return status(RULE_STATE[p.action], "orange");
  if (p.data_issue) return status("Nicht geprüft", "orange");   // ohne aktuellen Kurs sagt „keine Regel“ nichts
  return status(RULE_STATE.halten, "grey");
}

// Übersicht oben im Depot: links woraus das Geld besteht (mit Sparplänen), rechts die Eckdaten des Depots
function depotSummary(ps) {
  const o = S.overview; if (!o || !o.profile) return "";
  const p = o.profile;
  const rows = (ps || []).map((x) => {
    const cost = x.shares * x.entry * (x.fx_entry || 1), val = x.value_eur ?? cost, fx = x.fx || x.fx_entry || 1;
    const sign = x.side === "long" ? 1 : -1;
    // Ohne Stop (langfristig gehalten) gibt es keinen Stop-Verlust, der mitgezählt wird
    return { val, cost, core: isCore(x), noPrice: x.value_eur == null, noStop: x.stop == null, stopLoss: x.stop == null || x.price == null ? 0 : Math.max(0, sign * (x.price - x.stop)) * x.shares * fx };
  });
  const sum = (f) => rows.filter(f).reduce((a, r) => a + r.val, 0);
  const coreEur = ps ? sum((r) => r.core) : o.depot?.core_eur || 0, aktEur = ps ? sum((r) => !r.core) : (o.invested || 0) - coreEur;
  const open = rows.reduce((a, r) => a + r.val - r.cost, 0), stopLoss = rows.reduce((a, r) => a + r.stopLoss, 0);
  const noStop = rows.filter((r) => r.noStop).length, noPrice = rows.filter((r) => r.noPrice).length;
  const depot = ps ? p.cash + coreEur + aktEur : o.equity, since = depot - p.capital, sincePct = p.capital ? since / p.capital * 100 : null;
  const plan = S.planSum?.profile === S.profile ? S.planSum : null, planEur = plan?.value || 0, total = depot + planEur;
  const nAkt = ps ? rows.filter((r) => !r.core).length : o.depot?.trading_positions;
  const anteil = (v) => (total > 0 ? `${num(v / total * 100, 0)} %` : "–");
  const zeile = (farbe, name, sub, v, attr = "") => `<tr${attr}><td>${nameCell(`<span class="dot" style="background:${farbe}"></span>${name}`, sub)}</td><td>${eur(v)}</td><td>${anteil(v)}</td></tr>`;
  const einzel = (k, sub, v, cls = "") => `<div class="row"><span class="k">${k}${sub ? `<br><small class="mut">${sub}</small>` : ""}</span><span class="v ${cls}">${v}</span></div>`;
  return cols(`<article class="card">${kopf("Gesamt", `${planEur ? "Depot und Sparpläne" : "Depot"}${o.last_price_date ? `, Kurse vom ${dmy(o.last_price_date)}` : ""}`, "planen", "Aufteilung planen")}
      <div class="hero">${bigNumber(total, "€", 2)}<span class="side ${vz(since)}">${pct(sincePct)} im Depot seit Start</span></div>
      <table class="t lead"><thead><tr><th>Woraus es besteht</th><th>Wert</th><th>Anteil</th></tr></thead><tbody>
        ${zeile(C_CORE, "ETF-Basis im Depot", "", coreEur)}
        ${planEur ? zeile(C_CORE, "ETF-Basis in Sparplänen", `${plan.n} ${plan.n === 1 ? "Plan" : "Pläne"}, ${eur(plan.monthly)} im Monat`, planEur, ' class="tap" data-go="sparplaene"') : ""}
        ${zeile(C_SCR, "Einzelaktien", nAkt ? `${nAkt} ${nAkt === 1 ? "Position" : "Positionen"}` : "", aktEur)}
        ${zeile("var(--text-3)", "Cash", cashInterestText(o.cash_interest), p.cash, o.cash_interest ? ' class="tap" id="ci-row"' : "")}
        <tr class="sum"><td>Zusammen</td><td>${eur(total)}</td><td>${total > 0 ? "100 %" : "–"}</td></tr></tbody></table>
      ${o.depot?.core_hint ? `<p class="foot-note">${esc(o.depot.core_hint)}</p>` : ""}</article>`,
    `<article class="card">${kopf("Dein Depot", esc(o.tariff))}
      <div class="rows fest">
        ${einzel("Startkapital", "", eur(p.capital))}
        ${einzel("Heute im Depot", planEur ? "ohne Sparpläne" : "", eur(depot))}
        ${einzel("Gewinn seit Start", "", signEur(since), vz(since))}
        ${ps && ps.length ? einzel("Davon noch offen", noPrice ? `${noPrice} Position${noPrice === 1 ? "" : "en"} ohne Kurs, mit dem Einstand gerechnet` : "nicht verkaufte Positionen", signEur(open), vz(open))
          + einzel("Wenn alle Stops greifen", noStop ? `${noStop} Position${noStop === 1 ? "" : "en"} ohne Stop nicht gezählt` : "", signEur(-stopLoss), stopLoss > 0 ? "dn" : "") : ""}
        ${o.depot ? einzel("Kapital für Einzelaktien", "Cash und Einzelaktien, daraus rechnen Stückzahl und Limits", eur(o.depot.trading_equity)) : ""}
        ${o.depot?.dust_eur > 0 ? einzel("Restposten", "Verkauf kostet mehr als 10 %, liegen lassen", eur(o.depot.dust_eur)) : ""}
        ${o.tax ? einzel("Freibetrag übrig", `von ${eur(p.allowance)} in ${o.tax.year}`, eur(o.tax.allowance_left)) : ""}
      </div>
      <div class="btn-row"><button class="btn small" data-import type="button">Abrechnung einlesen</button>
        <button class="btn small ghost" data-kurse type="button" ${o.job?.running ? "disabled" : ""}>Kurse aktualisieren</button></div></article>`, true);
}

// Zinsen auf Cash je Profil: Satz und Obergrenze selbst eintragen (Broker-Konditionen), Gutschrift monatlich
function cashInterestText(z) {
  if (!z) return "";
  if (!z.on) return z.rate_pa > 0 ? `Zinsen ausgeschaltet, ${num(z.rate_pa, 2)} % eingetragen` : "ohne Zinsen, Satz deines Brokers eintragen";
  return `${num(z.rate_pa, 2)} % Zinsen im Jahr${z.cap ? ` bis ${eur(z.cap)}` : ""}${z.accrued > 0 ? `, diesen Monat ${eur(z.accrued)}` : ""}${z.year?.n ? `, ${z.year.n}× gutgeschrieben, netto ${eur(z.year.net)}` : ""}`;
}

document.addEventListener("click", (e) => { if (e.target.closest("#ci-row")) openCashInterest(S.overview?.cash_interest || {}); });

function openCashInterest(z) {
  openSheet(`
    <div class="sheet-head"><div><h2>Zinsen auf Cash</h2><p>Konditionen deines Brokers für dieses Depot</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="sub"><div class="form">
      <div class="field"><label>Zinsen</label><select id="ci-on"><option value="0">aus</option><option value="1">an</option></select></div>
      <div class="field"><label>Zinssatz im Jahr (%)</label><input id="ci-rate" inputmode="decimal" value="${deIn(z.rate_pa || 0, 2)}"></div>
      <div class="field"><label>Verzinst bis (€, leer = ohne Grenze)</label><input id="ci-cap" inputmode="decimal" value="${z.cap ? deIn(z.cap, 0) : ""}"></div>
    </div>
    <p class="reason" style="padding:0">Gerechnet wird je Tag mit dem Cash beim Tageslauf, gutgeschrieben am Ersten des Folgemonats. Die Zinsen sind Kapitalerträge: Freibetrag, allgemeiner Verlusttopf, Soli und Kirchensteuer wie bei Dividenden. Wer Zinsbuchungen aus der Broker-Abrechnung einliest, lässt das aus, sonst zählen sie doppelt.</p>
    <div class="btn-row"><button class="btn" id="ci-go">Speichern</button></div></div>`);
  $("#ci-on").value = z.on ? "1" : "0";
  // Wer einen Satz einträgt, will Zinsen: „an“ mitstellen, außer der Schalter wurde selbst bedient
  let chosen = false;
  $("#ci-on").addEventListener("change", () => { chosen = true; });
  $("#ci-rate").addEventListener("input", () => { if (!chosen && !z.on) $("#ci-on").value = parseDe($("#ci-rate").value) > 0 ? "1" : "0"; });
  $("#ci-go").addEventListener("click", async () => {
    try {
      const on = $("#ci-on").value === "1", rate = parseDe($("#ci-rate").value), capText = $("#ci-cap").value.replace(/[\s€]/g, "");
      // „50.000“ heißt hier fünfzigtausend: Bei einer Obergrenze ist ein Punkt vor drei Ziffern nie ein Komma
      const cap = !capText ? null : parseDe(/^\d{1,3}(\.\d{3})+$/.test(capText) ? capText.replace(/\./g, "") : capText);
      if (on && !(rate > 0)) return toast("Bitte einen Zinssatz über 0 % eintragen");
      if (Number.isNaN(cap)) return toast("Obergrenze bitte als Zahl eintragen");
      const r = await api("/api/cashzinsen", { body: { profil: S.profile, on, rate_pa: rate, cap } });
      closeSheet(); toast(r.on ? `Zinsen auf Cash an: ${num(r.rate_pa, 2)} % im Jahr` : "Zinsen auf Cash sind aus"); await refreshOverview(); renderDepot();
    } catch (e) { toast(e.message); }
  });
}

// Eine Zeile der Depot-Tabellen; ein Tipp öffnet alle Einzelheiten, „Verkaufen“ springt gleich zum Verkauf
function positionRow(p, i, mitStop, tag = null) {
  const g = gainEur(p), regel = p.action !== "halten" ? RULE_STATE[p.action] : p.data_issue ? "Nicht geprüft" : "";
  const sub = [tk(p), p.side === "short" ? "Short" : "", isCore(p) ? `${stueck(p.shares)} Stück` : `seit ${tagDe(p.entry_date)}`].filter(Boolean).join(" · ");
  const h = tag?.rows[p.ticker], alt = h?.date && h.date !== tag.bis ? `<small class="ns">vom ${tagMonat(h.date)}</small>` : "";
  const einheit = cur(p.currency), trail = p.stop !== p.initial_stop && trailNow(p)?.name;
  return `<tr class="tap" data-p="${i}"><td>${nameCell(esc(nameOf(p)), sub)}${regel ? `<small class="ns warn">${regel}</small>` : ""}${mitStop && p.stop != null ? `<small class="ns nur-schmal">Stop: <span data-live-stop>${stopLage(p)}</span></small>` : ""}</td>
    <td data-live-value>${p.value_eur != null ? eur(p.value_eur) : "kein Kurs"}</td>
    ${tag ? `<td class="opt ${Math.abs(h?.change_pct ?? 0) < 0.05 ? "" : vz(h.change_pct)}">${h?.change_pct == null ? '<span class="mut">–</span>' : pct(h.change_pct)}${alt}</td>` : ""}
    <td class="${vz(p.pnl_pct)}"><span data-live-pnl>${pct(p.pnl_pct)}</span>${g != null ? `<small class="ns ${vz(g)}" data-live-gain>${signEur(g)}</small>` : ""}</td>
    ${mitStop ? `<td class="opt">${p.stop == null ? '<span class="mut">–</span>' : `${num(p.stop)} ${esc(einheit)}`}${trail ? `<small class="ns">${esc(trail)}</small>` : ""}</td><td class="opt" data-live-stop>${stopLage(p)}</td>` : ""}
    <td class="opt"><button class="pill-btn" data-verkauf type="button">Verkaufen</button></td></tr>`;
}
// Hinweise unter einer Gruppe: gleiche Texte nur einmal, sonst mit Namen davor
function positionHints(list) {
  const texte = new Map();
  const dazu = (t, p) => texte.set(t, [...(texte.get(t) || []), nameOf(p)]);
  list.forEach((p) => { if (p.role === "restposten") dazu(p.reason, p); (p.warnings || []).forEach((w) => dazu(w, p)); });
  const teile = S.overview?.profile?.broker === "tr" ? list.filter((p) => p.stop != null && p.role !== "hebel" && Math.abs(p.shares - Math.round(p.shares)) > 1e-6) : [];
  return [...texte].map(([t, n]) => `<div class="warn-line">${n.length > 1 ? "" : `${esc(n[0])}: `}${esc(deText(t))}</div>`).join("")
    + (teile.length ? `<p class="foot-note">Bruchstücke bei ${esc(teile.map(nameOf).join(", "))}: Trade Republic nimmt dafür keine Stop-Order. Fällt der Kurs unter den Stop, selbst verkaufen, die App meldet es.</p>` : "");
}

function openPosition(p, verkaufen = false) {
  const sell = p.action === "verkaufen" || p.action === "teilverkauf";
  openSheet(`
    <div class="sheet-head"><div><h2>${esc(p.name || p.ticker)}</h2><p>${p.side === "short" ? "Short · " : ""}${esc(p.horizon_label)}</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="sub copy-row"><span>${esc(p.ticker)} · ${stueck(p.shares)} Stück · Einstieg ${px2(p.entry, p.currency, p.fx_entry)} am ${tagDe(p.entry_date)}</span><button data-copy="${esc(p.ticker)}">${ICON.copy}</button></div>
    <div class="sub"><div class="sub-title">Position</div>
      <div class="split" style="margin-top:10px">
        <div>${rangeBar(p.stop, p.price, p.tp1 || p.tp2, p.side, ["Stop " + num(p.stop), (p.tp1 || p.tp2) ? "Ziel " + num(p.tp1 || p.tp2) : exitName(p.horizon)],
          [rrText(rr(p.price, p.stop, p.tp1 || p.tp2)) ? `R:R ab jetzt <b>${rrText(rr(p.price, p.stop, p.tp1 || p.tp2))}</b>` : "",
           rrText(rr(p.entry, p.initial_stop ?? p.stop, p.tp1 || p.tp2)) ? `beim Einstieg ${rrText(rr(p.entry, p.initial_stop ?? p.stop, p.tp1 || p.tp2))}` : ""].filter(Boolean).join(" · "))}</div>
        <div style="text-align:right" class="${vz(p.pnl_pct)}">${bigNumber(p.pnl_pct, "%", 1)}<div class="big-label">seit dem Kauf</div></div>
      </div>
      ${tvBlock(p.ticker, { entry: p.entry, stop: p.stop, target: p.tp1 || p.tp2, avgwin: p.avg_win_pct, volscale: p.vol_scale, cur: cur(p.currency),
        ...(p.stop != null ? { hz: p.horizon, k: p.k, side: p.side, entrydate: p.entry_date, stop0: p.initial_stop ?? p.stop } : {}) })}
    </div>
    ${stockBlock(p.ticker)}
    ${compareBlock(p.ticker)}
    <div class="sub"><div class="sub-title">Beim Broker</div><div class="rows">
      ${p.currency !== "EUR" ? `<div class="row"><span class="k">Kurs</span><span class="v">${px2(p.price, p.currency, p.fx)}</span></div>` : ""}
      <div class="row"><span class="k">${p.trailing?.length ? "Stop-Loss jetzt" : "Stop-Loss (fest)"}</span><span class="v">${px2(p.stop, p.currency, p.fx)}</span></div>
      ${p.trailing?.length && p.new_stop != null ? `<div class="row"><span class="k">Neuer Stop nach deiner Regel</span><span class="v"><b>${px2(p.new_stop, p.currency, p.fx)}</b></span></div>` : ""}
      ${trailRows(p)}</div>
      <p class="reason" style="padding:0">${esc(p.trailing?.length ? brokerTrailNote(p) : brokerStopNote(p.horizon))}</p></div>
    <div class="sub"><div class="sub-title">Deine Regeln ${actionStatus(p)}</div>
      <p class="reason" style="padding:0">${esc(p.reason)}</p>
      ${p.warnings.map((w) => `<div class="warn-line">${esc(w)}</div>`).join("")}
      ${p.preview ? `<div class="rows"><div class="row"><span class="k">Netto nach Gebühren und Steuer</span><span class="v">${eur(p.preview.net)}</span></div>
        <div class="row"><span class="k">Steuer</span><span class="v">${eur(p.preview.tax)}</span></div></div>` : ""}
      ${p.action === "stop" ? `<div class="btn-row"><button class="btn" id="s-go">Stop auf ${num(p.new_stop)} ${cur(p.currency)}${p.currency !== "EUR" ? ` (${num(p.new_stop * p.fx)} €)` : ""} übernehmen</button></div>
        <p class="reason" style="padding:0">Danach den Stop auch beim Broker ändern.</p>` : ""}
    </div>
    ${p.journal && p.journal.has_note ? `<div class="sub"><div class="sub-title">Deine Notiz beim Kauf</div>
      <div class="rows">${journalRows(p.journal)}</div></div>` : ""}
    <div class="sub" id="v-box"><div class="sub-title">Verkauf eintragen</div>
      <div class="form">
        <div class="field"><label>Verkaufskurs (${p.currency !== "EUR" ? "€, wie beim Broker" : cur(p.currency)})</label><input id="v-price" inputmode="decimal" value="${deIn((p.price || p.entry) * (p.currency !== "EUR" ? p.fx : 1))}"></div>
        <div class="field"><label>Stück (leer = alle)</label><input id="v-shares" inputmode="decimal" value="${p.action === "teilverkauf" ? deIn(p.shares / 2, 3) : ""}"></div>
      </div>
      ${journalFields("v", "verkauf", { grund: sell ? "Eigene Regel ausgelöst" : "" })}
      <div id="v-prev" class="rows"></div>
      <div class="btn-row"><button class="btn ${sell ? "danger" : "ghost"}" id="v-go">Verkauf eintragen</button></div>
    </div>`);
  if (verkaufen) requestAnimationFrame(() => $("#v-box")?.scrollIntoView({ block: "start" }));
  let prevT = 0, prevN = 0;
  const preview = async () => {
    const n = ++prevN, box = $("#v-prev"); if (!box) return;
    const price = parseDe($("#v-price").value), sh = $("#v-shares").value.trim();
    if (!(price > 0)) { box.innerHTML = ""; return; }
    try {
      const r = await api(`/api/sellpreview?${q()}&ticker=${encodeURIComponent(p.ticker)}&id=${p.id}&price=${price}${sh ? `&shares=${parseDe(sh)}` : ""}${p.currency !== "EUR" ? "&eur=1" : ""}`);
      if (n !== prevN || !$("#v-prev")) return;
      box.innerHTML = `<div class="row"><span class="k">Verkaufswert (${num(r.shares, 3)} Stk)</span><span class="v">${eur(r.value)}</span></div>
        <div class="row"><span class="k">Einstand inkl. Kaufgebühr</span><span class="v">${eur(r.cost)}</span></div>
        <div class="row"><span class="k">Verkaufsgebühr</span><span class="v">${eur(r.fee)}</span></div>
        <div class="row"><span class="k">Gewinn vor Steuer</span><span class="v" style="color:${colorOf(r.net_before_tax)}">${signEur(r.net_before_tax)}</span></div>
        <div class="row"><span class="k">${r.tax < -0.005 ? "Steuererstattung" : "Steuer"}<br><small class="mut">${esc(r.tax_note)}</small></span><span class="v">${eur(Math.abs(r.tax))}</span></div>
        <div class="row"><span class="k"><b>Ergebnis netto</b></span><span class="v" style="color:${colorOf(r.net)}"><b>${signEur(r.net)}</b></span></div>
        <div class="row"><span class="k">Gutschrift aufs Konto</span><span class="v">${eur(r.cash_back - r.tax)}</span></div>`;
    } catch (e) { if (n === prevN && $("#v-prev")) box.innerHTML = `<div class="warn-line">${esc(e.message)}</div>`; }
  };
  const later = () => { clearTimeout(prevT); prevT = setTimeout(preview, 250); };
  $("#v-price").addEventListener("input", later);
  $("#v-shares").addEventListener("input", later);
  preview();
  $("#s-go")?.addEventListener("click", async () => { await api("/api/stop", { body: { id: p.id, stop: p.new_stop } }); closeSheet(); toast("Stop übernommen. Beim Broker anpassen!"); S.positions = null; renderDepot(); });
  $("#v-go").addEventListener("click", async () => {
    try {
      const sh = $("#v-shares").value.trim();
      const r = await api("/api/sell", { body: { profil: S.profile, ticker: p.ticker, id: p.id, price: parseDe($("#v-price").value), shares: sh ? parseDe(sh) : null,
        price_currency: p.currency !== "EUR" ? "EUR" : p.currency, journal: journalRead("v"), empfehlung: p.action } });
      closeSheet(); toast(`Verkauft: netto ${eur(r.net)}`); S.positions = null; await refreshOverview(); renderDepot();
    } catch (e) { toast(e.message); }
  });
}

/* ---------- Markt ---------- */

/* ---------- Markt: Heatmap und Zinsen; Screener: Lernen ---------- */
function renderTermine() {
  view.innerHTML = `${head("termine")}<div id="cal"><div class="skeleton"></div></div><div id="divs"></div>`;
  loadCalendar($("#cal"));
  loadDividends($("#divs"), "erwartet");
}

async function renderZinsen() {
  const o = S.overview || {};
  view.innerHTML = `${head("zinsen")}${cols(trendCard(o), makroCard(o) + ratesCard(o), true)}`;
}
// Sektoren je Markt: Übersicht mit den stärksten und schwächsten Sektoren aller Märkte, per Auswahl ein Markt im Detail
function sectorsCard(sec) {
  const keys = MARKETS.map((x) => x[0]).filter((m) => sec.some((s) => s.market === m));
  const pick = keys.includes(S.secMarket) ? S.secMarket : "alle";
  const of = (m) => sec.filter((s) => s.market === m).sort((a, b) => (b.mom_12_1 ?? -9) - (a.mom_12_1 ?? -9));
  const wert = (s) => `<span class="${vz(s.mom_12_1)}">${s.mom_12_1 == null ? "–" : pct(s.mom_12_1 * 100, 0)}</span>`;
  const paar = (l) => l.map((s) => `<div>${esc(s.sector)} ${wert(s)}</div>`).join("");
  const overview = () => `<table class="t lead sig-t"><thead><tr><th>Markt</th><th class="l">Stärkste Sektoren</th><th class="l">Schwächste Sektoren</th><th class="opt">Über 200-Tage-Linie</th></tr></thead><tbody>
    ${keys.map((m) => { const r = of(m), n = Math.min(2, Math.floor(r.length / 2));
      return `<tr class="tap" data-sm="${m}"><td><span class="nm">${esc(marketName(m))}</span></td><td class="l txt" data-l="Stärkste">${paar(r.slice(0, n || 1))}</td><td class="l txt" data-l="Schwächste">${n ? paar(r.slice(-n).reverse()) : "–"}</td><td class="opt breit">${r.filter((s) => s.above_ma200).length} von ${r.length}</td></tr>`; }).join("")}</tbody></table>`;
  const detail = () => `<table class="t lead"><thead><tr><th>Sektor</th><th>12 Monate</th><th>200-Tage-Linie</th></tr></thead><tbody>${of(pick).map((s) => `<tr><td>${nameCell(esc(s.sector), `${s.members} Aktien`)}</td><td>${wert(s)}</td><td>${s.above_ma200 == null ? "–" : s.above_ma200 ? "darüber" : "darunter"}</td></tr>`).join("")}</tbody></table>`;
  return `<article class="card" id="sec-card">${kopf("Sektoren je Markt", "Kursentwicklung über 12 Monate ohne den letzten Monat, Aktien gleich gewichtet")}
      ${keys.length ? `<div class="bar" style="margin:14px 0 0"><label>Markt <select class="pill-btn" id="sec-m">${[["alle", "Alle Märkte"], ...keys.map((m) => [m, marketName(m)])].map(([v, l]) => `<option value="${v}" ${pick === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label></div>` : ""}
      ${!keys.length ? '<div class="empty">Noch keine Sektordaten. Sie kommen mit dem nächsten Tageslauf.</div>' : pick === "alle" ? overview() : detail()}
    </article>`;
}
function bindSectors(sec) {
  const show = (m) => { S.secMarket = m; $("#sec-card").outerHTML = sectorsCard(sec); bindSectors(sec); };
  $("#sec-m")?.addEventListener("change", (e) => show(e.target.value));
  $("#sec-card")?.querySelectorAll("tr[data-sm]").forEach((b) => b.addEventListener("click", () => show(b.dataset.sm)));
}
// Limits für neue Käufe von Einzelaktien (Depot › Verteilung)
function limitsCard(lim) {
  if (!lim) return "";
  const row = (k, sub, v) => `<div class="row"><span class="k">${k}${sub ? `<br><small class="mut">${sub}</small>` : ""}</span><span class="v">${v}</span></div>`;
  const mk = Object.entries(lim.market_share || {}), se = Object.entries(lim.sector_limits || {});
  return `<article class="card">${kopf("Limits für neue Käufe", "Passen sich Depotgröße und Marktlage an, gelten für Einzelaktien")}
    <div class="rows">
      ${row("Höchstens gleichzeitig", lim.plan?.binding ? `begrenzt durch ${esc(lim.plan.binding)}` : "", `${lim.max_positions} Positionen`)}
      ${lim.plan?.equity ? row("Mindestens je Position", "damit Gebühren höchstens 1 % kosten", eur(lim.plan.min_position))
        + row("Risiko je Kauf", `bei typischem Stop ${num(lim.plan.typ_stop_pct, 0)} %`, `${num(lim.plan.eff_risk_pct, 1)} %`) : ""}
      ${row("Risiko aller Positionen", "Verlust, wenn alle Stops greifen", `<span style="white-space:nowrap">${num(lim.open_risk_cap_pct, 1)} % · ${eur(lim.open_risk_cap_eur)}</span>`)}
      ${row("Gleichlauf (Korrelation)", "höchstens zwischen zwei Aktien", num(lim.max_corr))}
    </div>
    ${mk.length || se.length ? `<details class="more-alerts"><summary>Grenzen je Markt und Branche</summary><div class="rows">
      ${mk.map(([m, v]) => row(esc(marketName(m)), "", `${num(v * 100, 0)} %`)).join("")}${se.map(([s, n]) => row(esc(s), "", `${n} ${n === 1 ? "Position" : "Positionen"}`)).join("")}</div></details>` : ""}
    ${(lim.notes || []).map((n) => `<div class="warn-line">${esc(n)}</div>`).join("")}</article>`;
}
// Backtest neu rechnen: Stand des Laufs (läuft, Fortschritt, Ergebnis oder Fehler des letzten Laufs)
function backtestRunHtml(bt) {
  const job = S.overview?.job || {};
  const mine = job.mode === "backtest";
  const last = (bt || []).map((r) => r.computed).filter(Boolean).sort().pop();
  const p = mine && job.running && job.progress && job.progress.total ? Math.round(100 * job.progress.done / job.progress.total) : null;
  const line = mine && job.running ? esc(job.step || "Backtest läuft")
    : mine && job.error ? `<span class="neg">${esc(job.error)}</span>`
    : mine && job.finished && (job.step || job.warning) ? esc([job.step, job.warning].filter(Boolean).join(" · "))
    : last ? `zuletzt gerechnet am ${esc(deDate(last))}` : "noch nie gerechnet";
  return `<div class="bt-run"><button class="btn ghost" id="bt-run" ${job.running ? "disabled" : ""}>${ICON.refresh} Backtest neu rechnen</button>
      <span class="card-sub" id="bt-sub" style="margin:0">${mine && job.running ? '<span class="spin"></span>' : ""}${line}</span></div>
    ${p != null ? `<div class="bt-prog" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${p}"><i style="width:${p}%"></i></div>` : ""}
    <p class="foot-note" style="margin:8px 0 0">Rechnet alle Märkte des Signal-Scans mit den Kosten dieses Profils neu, danach auch die Depot-Simulation nach Steuern. Dauert je nach Rechner einige Minuten, in der Zeit ruht der Tageslauf. Die neuen Trefferquoten gelten sofort für die Signale.</p>`;
}
function bindBacktestRun() {
  $("#bt-run")?.addEventListener("click", async (e) => {
    e.currentTarget.disabled = true;
    try {
      await api("/api/run/backtest", { body: { profil: S.profile } });
      S.overview = S.overview || {};
      S.overview.job = { running: true, mode: "backtest", step: "Backtest vorbereiten" };
      if ($("#bt-box")) $("#bt-box").innerHTML = backtestRunHtml(S.btRows);
      toast("Backtest gestartet");
      pollJob();
    } catch (err) { toast(err.message); e.currentTarget.disabled = false; }
  });
}
// Kürzel der Regeln in lesbaren Worten (signals.SETUPS)
const SETUP_NAME = { momentum_trend: "Momentum-Rang", pullback: "Rücksetzer im Aufwärtstrend", breakout: "Ausbruch aufs 52-Wochen-Hoch", insider_cluster: "Mehrere Insider-Käufe",
  momentum_down: "Schwächste im Abwärtstrend", dtc_short: "Viele Leerverkäufe", rebound_fail: "Gescheiterte Erholung", breakdown: "Bruch des 20-Tage-Tiefs" };
const regelZelle = (r) => nameCell(esc(SETUP_NAME[r.setup] || r.setup), `${r.side === "short" ? "Short" : "Long"} · ${esc(HZ_KURZ[r.horizon] || r.horizon)}`);
function backtestCard(bt) {
  S.btRows = bt;
  return `<article class="card">${kopf("Backtest der Signal-Regeln", "Was jede Regel in der Vergangenheit je Kauf brachte, nach Gebühren und Spread")}
      ${bt.length ? `<div class="scroll-x"><table class="t lead bt-t"><thead><tr><th>Regel</th><th>Käufe</th><th>Ø netto</th><th>t</th><th>DSR</th><th>Nach Kosten</th><th>Alpha</th><th>Mehr als der Index</th></tr></thead><tbody>
        ${bt.map((r) => `<tr><td>${regelZelle(r)}</td><td>${r.trades}</td><td class="${vz(r.avg_net_pct)}">${pct(r.avg_net_pct)}</td><td>${num(r.t_stat)}</td><td>${num(r.dsr)}</td>
          <td>${r.robust ? status("robust", robustFarbe(r)) : r.avg_net_pct > 0 ? status("unsicher", "orange") : status("verliert", "red")}</td>
          <td>${alphaText(r)}</td><td>${status(gegenIndex(r).kurz, gegenIndex(r).col)}</td></tr>`).join("")}
      </tbody></table></div>` : '<div class="empty">Noch kein Backtest. Unten auf „Backtest neu rechnen“ tippen.</div>'}
      <details class="more-alerts"><summary>Was die Spalten heißen</summary>
        <p class="reason">„Robust“ heißt: nach Kosten verlässlich im Plus (t ab 3 mit Monats-Clustern, DSR über 0,95, Jahre und letzte 30 % positiv). In einem steigenden Markt gelingt das auch Zufallskäufen. Ob die Regel mehr bringt als der Index, steht getrennt daneben: Alpha ist der Schnitt nach Kosten minus Index-ETF des Markts mit Dividenden, belegt ab t 2 (nach Newey-West, weil sich die Käufe überlappen).</p>
        <p class="reason">Die Zahlen sind ${SURV}. Die Regeln wurden auf Daten bis 2026 gewählt, die letzten 30 % des Zeitraums sind daher keine unabhängige Kontrolle.</p></details>
      <div id="bt-box">${backtestRunHtml(bt)}</div>
    </article>`;
}
function forwardCard(jr, vg) {
  const lauf = jr?.running?.n ? jr.running : null, j = vg?.journal?.n ? vg.journal : null;
  return `<article class="card">${kopf("Vorwärtstest", "Echte Signale seit dem Start, nach Kosten, gleiche Regeln wie im Backtest")}
      ${jr ? `<div class="facts">${fact("Gespeichert", `${jr.saved} Signale`)}${fact("Ausgewertet", String(jr.evaluated))}${fact("Nicht ausgeführt", `${jr.unfilled}<small>Kurslücke</small>`)}${fact("Überlappend", `${jr.overlaps}<small>zählen nicht</small>`)}</div>` : ""}
      ${jr && jr.rows.length ? `<div class="scroll-x"><table class="t lead"><thead><tr><th>Regel</th><th>Signale</th><th>Treffer</th><th>Ø netto</th><th class="opt">Ø vor Kosten</th><th class="opt">Backtest Ø netto</th></tr></thead><tbody>
        ${jr.rows.map((r) => `<tr><td>${regelZelle(r)}</td><td>${r.n}</td><td>${num(r.win_rate, 0)} %</td><td class="${vz(r.avg_net_pct)}">${pct(r.avg_net_pct)}</td><td class="opt">${pct(r.avg_gross_pct)}</td><td class="opt">${r.bt_avg_net_pct == null ? "–" : pct(r.bt_avg_net_pct)}</td></tr>`).join("")}
      </tbody></table></div>` : '<div class="empty">Noch keine ausgewerteten Signale. Sie erscheinen, sobald der Horizont der ersten Signale abgelaufen ist.</div>'}
      ${lauf ? `<p class="reason">Laufend: ${lauf.n} Signale, im Schnitt ${num(lauf.avg_days, 0)} Handelstage alt, Ø ${pct(lauf.avg_pct)} seit Einstieg${lauf.avg_bench_pct == null ? "" : ` gegen ${pct(lauf.avg_bench_pct)} beim Index; ${num(lauf.beat_rate, 0)} % liegen vor dem Index`} (vor Kosten, Zwischenstand, über wenige Wochen vor allem Zufall).</p>` : ""}
      ${j ? `<p class="reason">Gegen ${esc(vg.depot.etf_name)} im selben Zeitraum: Signale Ø ${pct(j.avg_net_pct)} nach Kosten, ETF Ø ${pct(j.avg_etf_pct)}; ${num(j.beat_rate, 0)} % der Signale lagen vor dem ETF.</p>` : ""}
      <p class="foot-note">Unter etwa 30 Signalen je Zeile ist das Ergebnis vor allem Zufall. Zuerst enden die Käufe, die am Stop scheitern, die Gewinner laufen noch und fehlen hier. Trefferquote und Schnitt sind deshalb in den ersten Monaten zu schlecht und nicht mit dem Backtest vergleichbar.</p></article>`;
}

async function renderHeatmapPage() {
  view.innerHTML = `${head("heatmap")}<div id="heat"><div class="skeleton" style="height:420px"></div></div><div id="mk"><div class="skeleton"></div></div>`;
  loadHeatmap();
  try {
    S.scan = S.scan || await api(`/api/scan?${q()}`);
    if (!$("#mk")) return;
    const sec = (S.scan.info || {}).sectors || [];
    $("#mk").innerHTML = sectorsCard(sec);
    bindSectors(sec);
  } catch (e) { ($("#mk") || {}).innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

// Regeltests: erst was die Signal-Regeln wirklich brachten, dann Regeln, die nur beobachtet werden.
// Deine eigenen Käufe gegen den ETF stehen unter Depot › Rendite.
async function renderLernen() {
  view.innerHTML = `${head("lernen")}<div id="mk">${'<div class="skeleton"></div>'.repeat(3)}</div>`;
  try {
    const still = (url) => api(url).catch(() => null);
    const [bt, jr, vg, er, gw, tf, ad, fr, ht] = await Promise.all([api(`/api/backtest?${q()}`), still(`/api/journal?${q()}`), still(`/api/vergleich?${q()}`),
      still("/api/etfrotation"), still("/api/gewinnwachstum"), still("/api/trendfolge"), still("/api/analystendepot"), still("/api/faktorrotation"), still("/api/hebeltrend")]);
    if (!$("#mk")) return;
    const beob = [gw && gewinnwachstumCard(gw), tf && trendfolgeCard(tf), ad && analystenDepotCard(ad), fr && faktorRotationCard(fr), ht && hebelTrendCard(ht), er && etfRotationCard(er)].filter(Boolean);
    $("#mk").innerHTML = `${forwardCard(jr, vg)}${backtestCard(bt)}${vg ? vergleichSim(vg) : ""}
      ${beob.length ? `<h2 class="section">Regeln in Beobachtung</h2><p class="page-sub">Kandidaten auf dem Papier. Sie lösen keine Kaufsignale aus. Antippen zeigt Stand und Regel.</p>${beob.join("")}` : ""}
      <p class="foot-note">Wie deine eigenen Käufe gegen den Welt-ETF liefen, steht unter <button class="link-btn" data-go="rendite" type="button">Depot › Rendite</button>.</p>`;
    bindBacktestRun();
    if (S.overview?.job?.running && S.overview.job.mode === "backtest") pollJob();
  } catch (e) { ($("#mk") || {}).innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

/* ---------- US-Sektor-Rotation (Kandidat aus Runde 5, nur Vorwärtstest) ---------- */

function etfRotationCard(er) {
  const bt = er.backtest || {}, dd = bt.dd || {};
  const head = foldHead("Sektor-Rotation USA", "Die 3 stärksten US-Sektoren nach 12-Monats-Momentum, einmal im Monat geprüft");
  const btTable = `<div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>Backtest nach Steuern</th><th>Rotation</th><th>Welt-ETF</th><th>S&amp;P 500</th></tr></thead><tbody>
    ${(bt.zeilen || []).map((z) => `<tr><td>${esc(z.zeitraum)}</td><td class="${z.rotation >= z.sp500 ? "pos" : "neg"}">${pct(z.rotation)}</td><td>${pct(z.welt)}</td><td>${pct(z.sp500)}</td></tr>`).join("")}
    <tr><td>größter Rückgang</td><td>${pct(dd.rotation, 0)}</td><td>${pct(dd.welt, 0)}</td><td>${pct(dd.sp500, 0)}</td></tr></tbody></table></div>
    <p class="foot-note">Pro Jahr, Median von 20 Läufen, 1.600 € und 3 Plätze, TR 1 € je Order, Spread, Abgeltungsteuer mit 30 % Teilfreistellung. Gegen den Welt-ETF vorn, gegen den S&amp;P 500 nur bis 2016 (2008 rechtzeitig raus), seit 2017 gleichauf. Von 12 getesteten Varianten hat nur diese bestanden, Länder- und Europa-Sektoren lagen klar hinter dem ETF. Deshalb nur Beobachtung, keine Regel. Rund ${num(bt.orders_pa, 0)} Orders im Jahr.</p>`;
  if (!er.available) return `<details class="card fold"><summary>${head}</summary><div class="in"><div class="empty">Noch keine Kurse für ${esc((er.missing || []).join(", "))}. Der nächste Tageslauf lädt sie.</div>${btTable}</div></details>`;
  const rows = er.ranking.map((r) => `<tr><td>${r.platz}</td><td>${esc(r.name)} <small style="color:var(--text-3)">${esc(r.ticker)}</small>${r.ucits ? `<br><small class="mut">${esc(r.ucits.xetra)} · ${esc(r.ucits.isin)}</small>` : '<br><small class="mut">kein UCITS-Gegenstück</small>'}</td>
    <td class="${r.mom12 >= 0 ? "pos" : "neg"}">${pct(r.mom12, 0)}</td><td>${r.mom6 == null ? "–" : pct(r.mom6, 0)}</td><td>${r.ueber_ma200 ? "ja" : "nein"}</td>
    <td>${r.im_modell ? status("im Modell", "green") : ""}</td></tr>`).join("");
  const ch = (er.changes || []).slice().reverse().map((c) => `${tagDe(c.date)}: ${c.rein.length ? "rein " + esc(c.rein.join(", ")) : ""}${c.rein.length && c.raus.length ? ", " : ""}${c.raus.length ? "raus " + esc(c.raus.join(", ")) : ""}`).join(" · ");
  return `<details class="card fold"><summary>${head}</summary><div class="in">
    <p class="reason">Modell heute (${tagDe(er.date)}): ${er.held.length ? er.held.map((t) => `<b>${esc((er.ranking.find((r) => r.ticker === t) || {}).name || t)}</b>`).join(", ") : "kein Sektor mit positivem Momentum, alles Bargeld"}. Nächste Prüfung: erster Handelstag ab ${tagDe(er.next_decision)}.</p>
    <div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>#</th><th>Sektor · bei TR kaufbar als</th><th>12-1 Mon.</th><th>6 Mon.</th><th>über 200-Tage-Linie</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
    ${ch ? `<p class="foot-note">Letzte Wechsel: ${ch}</p>` : ""}
    <p class="foot-note">Regel: ${esc(er.regel)}. Kurse der US-ETFs in Euro; kaufen würde man den UCITS-ETF mit demselben Index (Kürzel und ISIN unter dem Namen).</p>
    ${btTable}</div></details>`;
}

/* ---------- Gewinnwachstum (Kandidat aus Runde 6, nur Beobachtung) ---------- */

const deDate = (iso) => (iso ? String(iso).slice(0, 10).split("-").reverse().join(".") : "–");

function gewinnwachstumCard(gw) {
  const head = foldHead("Gewinnwachstum", `Momentum plus Gewinnwachstum aus SEC-Zahlen, nur US-Aktien · Läuft mit seit ${esc(deDate(gw.start))}, Version ${esc(gw.version)}`);
  if (gw.leer) return `<details class="card fold"><summary>${head}</summary><div class="in"><div class="empty">Startet mit dem ersten Tageslauf ab ${esc(deDate(gw.start))}. Erste Auswertung am ${esc(deDate(gw.pruefung))}.</div></div></details>`;
  const v = gw.varianten || {}, f = v.F3 || {}, b = v.basis || {};
  const tf = f.je_trade || {}, tb = b.je_trade || {}, df = f.depot || {}, db = b.depot || {};
  const u = gw.urteil || {};
  const col = { "hält": "green", "hält nicht": "red" };
  const row = (k, a, c) => `<tr><td>${k}</td><td>${a}</td><td>${c}</td></tr>`;
  const cls = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
  const p = (x) => (x == null ? "–" : pct(x));
  const hits = (gw.treffer || {}).liste || [];
  const hitRows = hits.slice(0, 12).map((h) => `<tr><td>${esc(h.ticker)}</td><td>${h.art === "nur Gewinnwachstum" ? status("nur Gewinnwachstum", "green") : h.art === "nur Basis" ? status("nur Basis", "grey") : "beide"}</td>
    <td>${h.wachstum == null ? "–" : pct(h.wachstum * 100, 1)}</td><td>${h.gemeldet ? esc(deDate(h.gemeldet)) : "–"}</td></tr>`).join("");
  return `<details class="card fold"><summary>${head}</summary><div class="in">
    <p class="reason">${status(u.stufe || "zu früh", col[u.stufe] || "grey")} ${esc(u.text || "")}</p>
    <div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>seit Start</th><th>Gewinnwachstum</th><th>Basis</th></tr></thead><tbody>
      ${row("Trades (beendet)", `${tf.trades || 0} (${tf.beendet || 0})`, `${tb.trades || 0} (${tb.beendet || 0})`)}
      ${row("Ø je Trade in Euro", `<span class="${cls(tf.avg_netto_pct)}">${p(tf.avg_netto_pct)}</span>`, `<span class="${cls(tb.avg_netto_pct)}">${p(tb.avg_netto_pct)}</span>`)}
      ${row("Ø Welt-ETF im selben Zeitraum", p(tf.avg_etf_pct), p(tb.avg_etf_pct))}
      ${row("Ø Vorsprung vor dem ETF", `<span class="${cls(tf.avg_vorsprung_pct)}">${p(tf.avg_vorsprung_pct)}</span>`, `<span class="${cls(tb.avg_vorsprung_pct)}">${p(tb.avg_vorsprung_pct)}</span>`)}
      ${row("Depot 1.600 € nach Steuern", `<span class="${cls(df.rendite_pct)}">${p(df.rendite_pct)}</span>`, `<span class="${cls(db.rendite_pct)}">${p(db.rendite_pct)}</span>`)}
      ${row("Welt-ETF nach Steuern", p(df.etf_rendite_pct), p(db.etf_rendite_pct))}
    </tbody></table></div>
    ${hits.length ? `<p class="reason" style="padding:0;margin-top:10px">Neue Treffer am ${esc(deDate(gw.treffer.datum))} (würden am nächsten Handelstag gekauft, wenn die Regel gälte):</p>
      <div class="scroll-x"><table class="bt"><thead><tr><th>Aktie</th><th>Regel</th><th>Gewinnwachstum je Bilanzsumme</th><th>Zahlen vom</th></tr></thead><tbody>${hitRows}</tbody></table></div>` : `<p class="reason" style="padding:0;margin-top:10px">Heute keine neuen Treffer. Offene Trades der Regel: ${(gw.im_modell || []).length}.</p>`}
    <p class="foot-note">Regel: ${esc(gw.regel || "")}. Im Backtest 2012–2026 (Runde 6, ${SURV}) nach Steuern 14,1 % pro Jahr gegen 12,0 % beim Welt-ETF, in beiden Zeithälften vorn, je Trade aber nur t ≈ 1. Deshalb nur beobachten. Erste Auswertung am ${esc(deDate(gw.pruefung))}, zweite am ${esc(deDate(gw.pruefung_2))}.${gw.sec_hinweis ? " " + esc(gw.sec_hinweis) + "." : ""}</p>
  </div></details>`;
}

/* ---------- Faktor-Rotation (Kandidat aus Runde 25, nur Beobachtung) ---------- */

const MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
const monatName = (ym) => (ym ? `${MONATE[Number(String(ym).slice(5, 7)) - 1] || ""} ${String(ym).slice(0, 4)}` : "");

function faktorRotationCard(fr) {
  const head = foldHead("Faktor-Rotation", `20 % im Faktor-ETF mit der besten 12-Monats-Rendite, einmal im Monat geprüft · Läuft mit ab ${esc(monatName(fr.start))}, Version ${esc(fr.version)}`);
  const foot = `<p class="foot-note">Im Backtest 1991–2026 (Runde 25) Sparplan nach Steuern 8,7 % statt 8,1 % beim Welt-ETF, mit den echten ETFs seit 2016 11,5 % statt 10,7 %. Aber nicht robust: Mit einem Monat älterem Signal bleibt seit 2008 nichts, seit 2017 t 1,0. Deshalb nur Beobachtung, keine Regel. Erste Auswertung am ${esc(deDate(fr.pruefung))}, entschieden wird am ${esc(deDate(fr.pruefung_2))}.</p>`;
  if (fr.leer) return `<details class="card fold"><summary>${head}</summary><div class="in"><div class="empty">Startet mit dem nächsten Tageslauf.</div>${foot}</div></details>`;
  if (fr.fehlt && fr.fehlt.length) return `<details class="card fold"><summary>${head}</summary><div class="in"><div class="empty">Noch keine Kurse für ${esc(fr.fehlt.join(", "))}. Der nächste Tageslauf lädt sie.</div>${foot}</div></details>`;
  const fk = fr.faktoren || {}, a = fr.aktuell || {}, z = a.zwoelf_monate || {};
  const u = fr.urteil || {}, ss = fr.seit_start || {};
  const col = { "hält": "green", "hält nicht": "red", "Zwischenstand": "grey" };
  const cls = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
  const p = (x) => (x == null ? "–" : pct(x));
  const rows = Object.keys(fk).map((k) => `<tr><td>${esc(fk[k].name)} <small style="color:var(--text-3)">${esc(fk[k].etf)}</small><br><small class="mut">${esc(fk[k].beschreibung)}</small></td>
    <td class="${cls(z[k])}">${p(z[k])}</td><td>${a.wahl === k ? status("gewählt", "green") : ""}</td></tr>`).join("");
  const welt = z.w == null ? "" : `<tr><td>Welt-ETF zum Vergleich</td><td class="${cls(z.w)}">${p(z.w)}</td><td></td></tr>`;
  const n = fr.n_monate || 0;
  return `<details class="card fold"><summary>${head}</summary><div class="in">
    <p class="reason">${status(u.stufe || "zu früh", col[u.stufe] || "grey")} ${esc(u.text || "")}</p>
    ${a.wahl ? `<p class="reason" style="padding:0;margin-top:8px">Wahl der Regel für ${esc(monatName(a.monat))}: <b>${esc((fk[a.wahl] || {}).name || a.wahl)}</b> (${esc((fk[a.wahl] || {}).etf || "")}).</p>` : ""}
    <div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>Faktor · ETF bei TR</th><th>12 Monate</th><th></th></tr></thead><tbody>${rows}${welt}</tbody></table></div>
    ${n ? `<div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>seit Start (${n} Monate, ${fr.wechsel || 0} Wechsel)</th><th>Rendite</th></tr></thead><tbody>
      <tr><td>Rotationsteil (nach Spread)</td><td class="${cls(ss.rotation)}">${p(ss.rotation)}</td></tr>
      <tr><td>Welt-ETF</td><td class="${cls(ss.welt)}">${p(ss.welt)}</td></tr>
      <tr><td>feste Mischung der vier Faktoren</td><td class="${cls(ss.fest)}">${p(ss.fest)}</td></tr></tbody></table></div>` : ""}
    <p class="foot-note">Regel: ${esc(fr.regel || "")}.</p>${foot}</div></details>`;
}

/* ---------- Hebel-Trend-Mix (Kandidat aus Runde 32c, nur Beobachtung) ---------- */

function hebelTrendCard(ht) {
  const head = foldHead("Hebel-Trend-Mix", `Papierdepot: Anteil im 2x-Welt-ETF nach vier Trendlinien, Rest Staatsanleihen · Läuft mit ab ${esc(monatName(ht.start))}, Version ${esc(ht.version)}`);
  const foot = `<p class="foot-note">Im Nachbau (USA ab 1926, SPY seit 1993, Developed World ab 1990) nach Steuern deutlich vor dem Welt-ETF, aber mit Rückgängen von rund −46 % im Median und −63 % im schlimmsten Fall. Nachgebildet, nicht handelbar so wie hier. 2x-ETF aus Tagesrenditen gerechnet, Anleihen in Dollar, vor Steuern. Erste Auswertung am ${esc(deDate(ht.pruefung))}, entschieden wird am ${esc(deDate(ht.pruefung_2))}.</p>`;
  if (ht.leer) return `<details class="card fold"><summary>${head}</summary><div class="in"><div class="empty">Startet mit dem nächsten Tageslauf.</div>${foot}</div></details>`;
  if (ht.fehlt && ht.fehlt.length) return `<details class="card fold"><summary>${head}</summary><div class="in"><div class="empty">Noch keine Kurse für ${esc(ht.fehlt.join(", "))}. Der nächste Tageslauf lädt sie.</div>${foot}</div></details>`;
  const a = ht.aktuell || {}, u = ht.urteil || {}, ss = ht.seit_start || {};
  const col = { "hält": "green", "hält nicht": "red", "Zwischenstand": "grey" };
  const cls = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
  const p = (x) => (x == null ? "–" : pct(x));
  const n = ht.n_monate || 0;
  return `<details class="card fold"><summary>${head}</summary><div class="in">
    <p class="reason">${status(u.stufe || "zu früh", col[u.stufe] || "grey")} ${esc(u.text || "")}</p>
    ${a.anteil != null ? `<p class="reason" style="padding:0;margin-top:8px">Wahl der Regel für ${esc(monatName(a.monat))}: <b>${Math.round(a.anteil * 100)} % im 2x-ETF</b>, ${Math.round((1 - a.anteil) * 100)} % in Anleihen.</p>` : ""}
    ${n ? `<div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>seit Start (${n} Monate)</th><th>Rendite</th></tr></thead><tbody>
      <tr><td>Hebel-Trend-Mix</td><td class="${cls(ss.mix)}">${p(ss.mix)}</td></tr>
      <tr><td>Welt-ETF</td><td class="${cls(ss.welt)}">${p(ss.welt)}</td></tr>
      <tr><td>2x-ETF ohne Filter</td><td class="${cls(ss.x2)}">${p(ss.x2)}</td></tr></tbody></table></div>` : ""}
    <p class="foot-note">Regel: ${esc(ht.regel || "")}.</p>${foot}</div></details>`;
}

/* ---------- Trendfolge am 52-Wochen-Hoch (Kandidat aus Runde 9, nur Beobachtung) ---------- */

function trendfolgeCard(tf) {
  const head = foldHead("Trendfolge am 52-Wochen-Hoch", `Kauf am neuen 52-Wochen-Hoch, Verkauf rund 20 % unter dem Hoch, alle Märkte · Läuft mit seit ${esc(deDate(tf.start))}, Version ${esc(tf.version)}`);
  if (tf.leer) return `<details class="card fold"><summary>${head}</summary><div class="in"><div class="empty">Startet mit dem nächsten Tageslauf. Erste Auswertung am ${esc(deDate(tf.pruefung))}.</div></div></details>`;
  const t = tf.je_trade || {}, d = tf.depot || {}, u = tf.urteil || {};
  const col = { "hält": "green", "hält nicht": "red" };
  const cls = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
  const p = (x) => (x == null ? "–" : pct(x));
  const hits = (tf.treffer || {}).liste || [];
  const mk = Object.entries(tf.je_markt || {}).map(([m, v]) => `${esc(m.toUpperCase())} ${v.trades}${v.avg_vorsprung_pct == null ? "" : ` (${pct(v.avg_vorsprung_pct)})`}`).join(" · ");
  return `<details class="card fold"><summary>${head}</summary><div class="in">
    <p class="reason">${status(u.stufe || "zu früh", col[u.stufe] || "grey")} ${esc(u.text || "")}</p>
    <div class="rows">
      <div class="row"><span class="k">Trades (beendet / offen)</span><span class="v">${t.trades || 0} (${t.beendet || 0} / ${t.offen || 0})</span></div>
      <div class="row"><span class="k">Ø je Trade in Euro</span><span class="v ${cls(t.avg_netto_pct)}">${p(t.avg_netto_pct)}</span></div>
      <div class="row"><span class="k">Ø Welt-ETF im selben Zeitraum</span><span class="v">${p(t.avg_etf_pct)}</span></div>
      <div class="row"><span class="k">Ø Vorsprung vor dem ETF${t.t_vorsprung == null ? "" : `<br><small class="mut">t ${num(t.t_vorsprung, 1)} · ${num(t.vor_etf_pct, 0)} % der Trades vorn</small>`}</span><span class="v ${cls(t.avg_vorsprung_pct)}">${p(t.avg_vorsprung_pct)}</span></div>
      <div class="row"><span class="k">Depot 1.600 €, 3 Plätze, nach Steuern</span><span class="v ${cls(d.rendite_pct)}">${p(d.rendite_pct)}</span></div>
      <div class="row"><span class="k">Welt-ETF nach Steuern</span><span class="v">${p(d.etf_rendite_pct)}</span></div>
    </div>
    ${mk ? `<p class="foot-note">Je Markt (Trades, Ø Vorsprung): ${mk}</p>` : ""}
    <p class="reason" style="padding:0;margin-top:10px">${hits.length ? `Neue Hochs am ${esc(deDate(tf.treffer.datum))} (würden morgen gekauft, wenn die Regel gälte): ${hits.map((h) => esc(h.ticker)).join(", ")}` : "Heute keine neuen Hochs."} Offene Trades der Regel: ${(tf.offen || []).length}.</p>
    <p class="foot-note">Regel: ${esc(tf.regel || "")}. Im Backtest 2012–2026 (Runde 9, ${SURV}) je Trade in allen 11 Märkten vor dem eigenen Index, im Depot mit 3 Plätzen aber nicht vor dem Welt-ETF (11,0 % gegen 11,5 % pro Jahr): Wenige große Gewinner tragen den Schnitt, der typische Trade verdient wenig. Deshalb nur beobachten. Erste Auswertung am ${esc(deDate(tf.pruefung))}, zweite am ${esc(deDate(tf.pruefung_2))}.</p>
  </div></details>`;
}

/* ---------- Analysten-Score-Depot S&P 400 (Kandidat aus Runde 17, nur Beobachtung) ---------- */

function analystenDepotCard(ad) {
  const head = foldHead("Analysten-Score Mittelwerte", `S&amp;P 400, oberstes Zehntel des Scores, Wechsel am Monatsende · Läuft mit seit ${esc(deDate(ad.start))}, Version ${esc(ad.version)}`);
  if (ad.leer) return `<details class="card fold"><summary>${head}</summary><div class="in"><div class="empty">Startet mit dem nächsten Tageslauf. Erste Auswertung am ${esc(deDate(ad.pruefung))}.</div></div></details>`;
  const t = ad.je_trade || {}, d = ad.depot || {}, u = ad.urteil || {}, a = ad.alpha_markt || {};
  const col = { "hält": "green", "hält nicht": "red" };
  const cls = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
  const p = (x) => (x == null ? "–" : pct(x));
  const rl = (ad.rangliste || {}).monatsende;
  return `<details class="card fold"><summary>${head}</summary><div class="in">
    <p class="reason">${status(u.stufe || "zu früh", col[u.stufe] || "grey")} ${esc(u.text || "")}</p>
    <div class="rows">
      <div class="row"><span class="k">Trades (beendet / offen)</span><span class="v">${t.trades || 0} (${t.beendet || 0} / ${t.offen || 0})</span></div>
      <div class="row"><span class="k">Ø je Trade in Euro</span><span class="v ${cls(t.avg_netto_pct)}">${p(t.avg_netto_pct)}</span></div>
      <div class="row"><span class="k">Ø Vorsprung vor dem Welt-ETF${t.t_vorsprung == null ? "" : `<br><small class="mut">t ${num(t.t_vorsprung, 1)} · ${num(t.vor_etf_pct, 0)} % der Trades vorn</small>`}</span><span class="v ${cls(t.avg_vorsprung_pct)}">${p(t.avg_vorsprung_pct)}</span></div>
      <div class="row"><span class="k">Ø Vorsprung vor dem S&amp;P 400${a.t == null ? "" : `<br><small class="mut">t ${num(a.t, 1)}</small>`}</span><span class="v ${cls(a.avg_pct)}">${p(a.avg_pct)}</span></div>
      <div class="row"><span class="k">Depot 1.600 €, 3 Plätze, nach Steuern</span><span class="v ${cls(d.rendite_pct)}">${p(d.rendite_pct)}</span></div>
      <div class="row"><span class="k">Welt-ETF nach Steuern</span><span class="v">${p(d.etf_rendite_pct)}</span></div>
      <div class="row"><span class="k">Größter Rückgang (ETF)</span><span class="v">${d.rueckgang_pct == null ? "–" : pct(d.rueckgang_pct, 0)} (${d.etf_rueckgang_pct == null ? "–" : pct(d.etf_rueckgang_pct, 0)})</span></div>
    </div>
    ${rl ? `<p class="reason" style="padding:0;margin-top:10px">Oberstes Zehntel am ${esc(deDate(rl.datum))} (${rl.anzahl_oberstes_zehntel} von ${rl.aktien}, würden gehalten, wenn die Regel gälte): ${rl.oberstes_zehntel.map((h) => esc(h.ticker)).join(", ")}</p>` : ""}
    <p class="foot-note">Regel: ${esc(ad.regel || "")}. Im Backtest (Runde 17, S&amp;P 400 zeitpunktgenau 2012–2026) je Trade rund 3 Prozentpunkte vor der Basisregel, im Depot nach Steuern aber nicht verlässlich vor dem Welt-ETF. Deshalb nur beobachten, unverändert. Erste Auswertung am ${esc(deDate(ad.pruefung))}, zweite am ${esc(deDate(ad.pruefung_2))}.</p>
  </div></details>`;
}

/* ---------- Screener gegen Welt-ETF (Vorwärtstest und Depot-Backtest) ---------- */

// Deine eigenen Käufe gegen denselben Betrag im Welt-ETF (Depot › Rendite)
function vergleichLive(vg) {
  const d = vg.depot || {}, t = d.total, w = d.whole;
  const vorn = t ? Math.round(t.beat_rate * t.trades / 100) : 0;
  return `<article class="card">${kopf("Einzelaktien gegen Welt-ETF", t ? `${t.trades} ${t.trades === 1 ? "Kauf" : "Käufe"} seit ${tagDe(t.first_date)}, davon ${t.closed} verkauft` : "Jeder echte Kauf gegen denselben Betrag im ETF")}
    ${t ? `<div class="facts">${fact("Einzelaktien", `${signEur(t.pnl)}<small>${pct(t.pnl_pct)}</small>`, vz(t.pnl))}${fact("Dasselbe Geld im ETF", `${signEur(t.etf_pnl)}<small>${pct(t.etf_pct)}</small>`, vz(t.etf_pnl))}</div>
      <p class="reason">${esc(d.verdict.text)}</p>
      <p class="reason">${vorn} von ${t.trades} Käufen ${vorn === 1 ? "lag" : "lagen"} vor dem ETF.</p>
      <details class="more-alerts"><summary>Jeder Kauf einzeln</summary><table class="t lead"><thead><tr><th>Aktie</th><th>Ergebnis</th><th>ETF</th><th>Unterschied</th></tr></thead><tbody>
        ${d.trades.map((r) => `<tr><td>${nameCell(esc(nameOf(r)), `${tagDe(r.entry_date)} bis ${r.exit_date ? tagDe(r.exit_date) : "heute"}`)}</td><td class="${vz(r.pnl_pct)}">${pct(r.pnl_pct)}</td><td class="${vz(r.etf_pct)}">${pct(r.etf_pct)}</td><td class="${vz(r.diff)}">${signEur(r.diff)}</td></tr>`).join("")}</tbody></table></details>
      <p class="foot-note">Vor Steuer${t.tax > 0.005 ? `, bisher gezahlt ${eur(t.tax)}` : ""}. Vergleich mit ${esc(d.etf_name || "dem Welt-ETF")} am selben Tag. ETF-Käufe und importierte Sparpläne zählen hier nicht.</p>`
    : '<div class="empty">Noch keine Einzelaktien gekauft. ETF-Käufe und importierte Sparpläne zählen hier nicht.</div>'}
    ${w ? `<p class="reason">Ganzes Profil mit Cash seit ${tagDe(w.start)}: ${eur(w.equity)} (${pct(w.pct)}) gegen ${eur(w.etf_value)} (${pct(w.etf_pct)}), wenn Startkapital und spätere Einzahlungen jeweils am selben Tag in den ETF gegangen wären.</p>` : ""}
    ${d.etf_available === false ? `<div class="warn-line">Keine Kurse für ${esc(d.etf)}. Der nächste Tageslauf lädt sie.</div>` : ""}
  </article>`;
}

// Simulation eines kleinen Depots mit den Signal-Regeln (Aktien-Ideen › Regeltests)
function vergleichSim(vg) {
  const bts = vg.backtest || {}, keys = Object.keys(bts).sort();
  if (!keys.length) return "";
  const std = bts.standard || bts[keys[0]];
  return `<article class="card">${kopf("Depot-Backtest nach Steuern", `Ein kleines Depot nach den Signal-Regeln: ganze Stücke, 1 € je Order, Spread, Abgeltungsteuer mit Freibetrag, gegen ${esc(bts[keys[0]].etf_name || "Welt-ETF")}`)}
    <div class="scroll-x"><table class="t lead"><thead><tr><th>Variante</th><th>Einzelaktien pro Jahr</th><th>Welt-ETF pro Jahr</th><th class="opt">Besser als ETF</th><th class="opt">Größter Rückgang</th><th class="opt">Sharpe Ratio</th><th class="opt">Steuer</th></tr></thead><tbody>
    ${keys.map((k) => { const b = bts[k], sp = b.streuung || {}, med = sp.cagr_median ?? b.cagr_after_tax, dd = pct(sp.dd_median ?? b.max_drawdown_pct, 0), ddEtf = pct(b.etf_max_drawdown_pct, 0), sh = num(sp.sharpe_median ?? b.sharpe), shEtf = num(b.etf_sharpe); return `<tr><td>${nameCell(esc(variante(k)), `${esc(b.start.slice(0, 4))} bis ${esc(b.end.slice(0, 4))}, Start ${eur(b.capital)}`)}<small class="ns nur-schmal">Rückgang&nbsp;${dd} (ETF&nbsp;${ddEtf})<br>Sharpe&nbsp;Ratio&nbsp;${sh} (ETF&nbsp;${shEtf})</small></td>
      <td class="${vz(med)}">${pct(med)}${sp.runs ? `<small class="ns">${pct(sp.cagr_p10, 0)} bis ${pct(sp.cagr_p90, 0)}</small>` : ""}</td><td class="${vz(b.etf_cagr_after_tax)}">${pct(b.etf_cagr_after_tax)}</td>
      <td class="opt">${sp.runs ? num(sp.beat_etf_pct, 0) + " % der Läufe" : "–"}</td>
      <td class="opt">${dd}<small class="ns">ETF ${ddEtf}</small></td><td class="opt">${sh}<small class="ns">ETF ${shEtf}</small></td><td class="opt">${eur(b.tax_total)}</td></tr>`; }).join("")}
    </tbody></table></div>
    <p class="foot-note">Sharpe Ratio: Rendite im Verhältnis zur Schwankung, höher ist besser. Gerechnet aus Monatswerten nach Kosten und Steuern, ohne Abzug eines sicheren Zinses. Sie taugt deshalb nur für den Vergleich mit dem ETF daneben, nicht mit Werten aus anderen Quellen.</p>
    <p class="foot-note">Mitte der Läufe, darunter die Spanne von 8 aus 10. Mit nur 3 Plätzen entscheiden wenige Trades über ein Jahr, deshalb ${esc(String(std.streuung?.runs || ""))} Läufe mit zufälliger Auswahl unter den Signalen eines Tages. Ohne Steuern hätten die Einzelaktien (Standard) ${eur(std.ohne_steuer_final)} erreicht, ohne Steuern, Gebühren und Spread ${eur(std.ideal_final)}. Der ETF zahlt bis zum Verkauf kaum Steuer und nur auf 70 % des Gewinns. Indexlisten enthalten nur heutige Mitglieder (Variante „zeitpunktgenau“ korrigiert das teilweise). Neu rechnen mit „Backtest neu rechnen“ weiter oben.</p></article>`;
}
const variante = (k) => { const t = String(k).replace(/_/g, ", ").replace("marktampel", "Index-Ampel"); return t.charAt(0).toUpperCase() + t.slice(1); };

async function toggleMarketLight(on) {
  await api("/api/marktampel", { body: { profil: S.profile, on } });
  S.scan = null; S.hscan = null;
  S.overview = await api(`/api/overview?${q()}`);
  renderProfil();
}

/* ---------- Einstellungen: Profil, Kauf- und Verkaufsregeln, Benachrichtigungen, App ---------- */

// Schalter mit Erklärung: links was er tut, rechts an oder aus
const schalter = (id, title, text, an, zusatz = "", attr = "") => `<div class="opt-row"><div><b>${title}</b><small>${text}</small>${zusatz}</div>
  <button class="sw${an ? " on" : ""}" id="${id}" type="button" role="switch" aria-checked="${an ? "true" : "false"}" aria-label="${esc(title)}" ${attr}>${an ? "an" : "aus"}</button></div>`;

function profileForm() {
  return `<article class="card">${kopf("Neues Profil anlegen", "Ein eigenes Depot mit eigenem Startkapital und eigenen Regeln")}
    <div class="form">
      <div class="field"><label for="p-name">Name</label><input id="p-name" placeholder="Haupt"></div>
      <div class="field"><label for="p-cap">Startkapital (€)</label><input id="p-cap" inputmode="decimal" placeholder="1000"></div>
      <div class="field full"><label for="p-tar">Broker und Tarif</label><select id="p-tar"></select></div>
      <div class="field full"><label for="p-risk">Risiko je Kauf</label><select id="p-risk"><option value="" disabled selected>selbst wählen</option><option value="0.5">0,5 %</option><option value="1">1 %</option><option value="2">2 %</option></select></div>
    </div>
    <div class="btn-row"><button class="btn" id="p-go">Profil anlegen</button></div>
    <p class="foot-note">Risiko je Kauf: So viel vom Depot kostet es höchstens, wenn der Stop erreicht wird.</p></article>`;
}
async function bindProfileForm() {
  const sel = $("#p-tar"); if (!sel) return;
  const tars = await api("/api/tariffs");
  sel.innerHTML = tars.map((t) => `<option value="${esc(t.broker)}|${esc(t.tariff)}">${esc(t.name)}</option>`).join("");
  $("#p-go").addEventListener("click", async () => {
    const [broker, tariff] = sel.value.split("|");
    if (!$("#p-risk").value) return toast("Bitte Risiko je Kauf selbst wählen");
    try {
      const p = await api("/api/profile", { body: { name: $("#p-name").value.trim(), capital: parseEur($("#p-cap").value), broker, tariff, risk: $("#p-risk").value } });
      S.profile = p.name; save(); toast("Profil angelegt"); await refreshOverview(); go("heute");
    } catch (e) { toast(e.message); }
  });
}

// Profilwerte bearbeiten, die früher nur „find-stocks profil aendern“ setzen konnte
const RISK_STEPS = ["auto", "0.5", "1", "1.5", "2", "3"];
const HORIZON_OPTS = [["auto", "automatisch"], ["kurz", "kurz (Tage)"], ["swing", "Swing (Wochen)"], ["mittel", "mittel (Monate)"]];
const RISK_CLASSES = ["niedrig", "mittel", "hoch", "sehr hoch"];
const psOpt = (v, l, cur) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`;
function profileCard(p) {
  return `<article class="card">${kopf(`Profil ${esc(p.name)}`, "Startkapital und Broker")}
    <div class="form">
      <div class="field full"><label for="ps-cap">Startkapital (€)</label><input id="ps-cap" inputmode="decimal" value="${deIn(p.capital, 2)}"></div>
      <div class="field full"><label for="ps-tar">Broker und Tarif</label><select id="ps-tar"><option value="${esc(p.broker)}|${esc(p.tariff)}">wird geladen …</option></select></div>
    </div>
    <div class="btn-row"><button class="btn" id="ps-go">Speichern</button></div>
    <p class="foot-note">Das Startkapital zu ändern korrigiert nur den Startwert: Cash steigt oder sinkt um denselben Betrag. Spätere Ein- und Auszahlungen buchst du unter Depot › Buchungen.</p></article>`;
}
function riskCard(p) {
  const risk = p.risk === "auto" ? "auto" : String(+p.risk);
  const risks = RISK_STEPS.includes(risk) ? RISK_STEPS : [...RISK_STEPS, risk];
  return `<article class="card">${kopf("Wie viel du riskierst", "Gilt ab dem nächsten Scan")}
    <div class="form">
      <div class="field full"><label for="ps-risk">Risiko je Kauf</label><select id="ps-risk">${risks.map((r) => psOpt(r, r === "auto" ? "automatisch (nach Risikoklasse)" : num(+r, 1) + " %", risk)).join("")}</select><span class="ns">Anteil am Depot, den ein erreichter Stop kosten darf</span></div>
      <div class="field full"><label for="ps-max">Höchste Risikoklasse</label><select id="ps-max">${RISK_CLASSES.map((c) => psOpt(c, c, p.max_risk_class)).join("")}</select></div>
      <div class="field full"><label for="ps-hz">Horizont</label><select id="ps-hz">${HORIZON_OPTS.map(([v, l]) => psOpt(v, l, p.horizon || "auto")).join("")}</select></div>
      <div class="field full"><label for="ps-short">Short-Signale</label><select id="ps-short">${psOpt("0", "aus", p.allow_short ? "1" : "0")}${psOpt("1", "erlaubt, nur über Knock-outs", p.allow_short ? "1" : "0")}</select><span class="ns">Knock-outs können wertlos verfallen</span></div>
    </div>
    <div class="btn-row"><button class="btn" id="ps-risk-go">Speichern</button></div></article>`;
}
function bindProfileSettings(p) {
  if (!p) return;
  const speichern = async (body) => {
    try {
      await api("/api/profile/settings", { body: { profil: p.name, ...body } });
      S.scan = null; S.hscan = null; S.positions = null;
      S.overview = await api(`/api/overview?${q()}`);
      toast("Gespeichert"); renderProfil();
    } catch (e) { toast(e.message); }
  };
  const sel = $("#ps-tar");
  if (sel) api("/api/tariffs").then((tars) => {
    const cur = `${p.broker}|${p.tariff}`;
    sel.innerHTML = tars.map((t) => psOpt(`${t.broker}|${t.tariff}`, t.name, cur)).join("");
  }).catch(() => {});
  $("#ps-go")?.addEventListener("click", () => {
    const cap = parseEur($("#ps-cap").value);
    if (!Number.isFinite(cap) || cap <= 0) return toast("Startkapital: bitte eine Zahl größer als 0");
    const [broker, tariff] = sel.value.split("|"), body = { capital: cap, broker, tariff };
    if (Math.abs(cap - p.capital) < 0.005) delete body.capital;
    speichern(body);
  });
  $("#ps-risk-go")?.addEventListener("click", () => speichern({ risk: $("#ps-risk").value, max_risk_class: $("#ps-max").value,
    horizon: $("#ps-hz").value, allow_short: $("#ps-short").value === "1" }));
}

/* ---------- Benachrichtigungen (Web-Push und ntfy) ---------- */

function pushCards(ps) {
  if (!ps) return `<article class="card"><div class="empty">Gerade nicht verfügbar.</div></article>`;
  const ziel = ps.topic || ps.devices;
  const webOk = !!(ps.vapid_public && "serviceWorker" in navigator && "PushManager" in window && window.isSecureContext);
  const was = `<article class="card">${kopf("Was gemeldet wird", ziel ? "Eine Art antippen schaltet sie an oder aus" : "Gilt, sobald ein Gerät eingerichtet ist")}
    ${ziel ? schalter("push-on", "Benachrichtigungen", "Schaltet alles auf einmal an oder aus", ps.on) : ""}
    <div class="btn-row chips-row">${Object.entries(ps.labels || {}).map(([k, l]) => `<button class="fchip${ps.kinds.includes(k) ? " on" : ""}" data-push-kind="${esc(k)}" aria-pressed="${ps.kinds.includes(k)}" type="button">${esc(l)}</button>`).join("")}</div>
    <p class="foot-note">Aufs Handy kommt nur, was etwas zu tun verlangt. Sofort gemeldet werden Stop erreicht, Kurs nahe am Stop und Ziel erreicht: alle 10 Minuten geprüft, Xetra 9 bis 17:45 Uhr, USA 15:30 bis 22:15 Uhr, solange die App läuft. Das ersetzt keine Stop-Order beim Broker.</p>
    <p class="foot-note">Alles aus dem Tageslauf kommt als eine Nachricht „Heute zu tun“${ps.morning ? `, nach 21 Uhr erst um ${esc(ps.morning)} Uhr am Morgen` : ""}. Kaufsignale nur, solange die Einzelaktien unter deiner Obergrenze liegen. Nicht gewählte Arten stehen nur in der App und werden freitags in der Wochenzusammenfassung gezählt.</p></article>`;
  const geraet = `<article class="card">${kopf("Auf diesem Gerät", ps.devices ? `${ps.devices} ${ps.devices === 1 ? "Gerät" : "Geräte"} angemeldet` : "Ohne Zusatz-App")}
    ${webOk ? schalter("push-web", "Mitteilungen dieser App", "Am iPhone die App zuerst zum Home-Bildschirm hinzufügen", false)
      : `<p class="reason">Geht nur über eine sichere Adresse (HTTPS) und am iPhone als App auf dem Home-Bildschirm.</p>`}</article>`;
  const ntfy = `<article class="card">${kopf("Über die App ntfy", ps.topic ? "Eingerichtet" : "Kostenlose App für iPhone und Android")}
    ${ps.topic ? `<div class="rows"><div class="row"><span class="k">Thema, in ntfy abonnieren</span><span class="v kennung">${esc(ps.topic)}</span></div>
      ${ps.token ? `<div class="row"><span class="k">Zugangsschlüssel</span><span class="v">hinterlegt</span></div>` : ""}</div>`
      : `<ol class="reason schritte"><li>App „ntfy“ aus dem App Store laden</li><li>Hier ein Thema erzeugen</li><li>In ntfy auf + tippen und das Thema abonnieren, Server ntfy.sh</li></ol>`}
    <div class="btn-row"><button class="btn${ps.topic ? " ghost" : ""}" id="push-gen">${ps.topic ? "Neues Thema" : "Thema erzeugen"}</button></div>
    <p class="foot-note">Das Thema ist geheim wie ein Passwort: Wer es kennt, liest mit.</p></article>`;
  const test = ziel ? `<article class="card">${kopf("Test und Adresse", ps.last_sent ? `Zuletzt gesendet ${esc(dateDe(ps.last_sent))}` : "")}
    ${ps.last_error ? `<div class="warn-line">Letzter Fehler: ${esc(ps.last_error)}</div>` : ""}
    <div class="form"><div class="field full"><label for="push-url">Adresse der App, die beim Antippen aufgeht (freiwillig)</label><input id="push-url" placeholder="http://192.168.178.20:8765" value="${esc(ps.app_url || "")}"></div></div>
    <div class="btn-row"><button class="btn" id="push-test">Test senden</button><button class="btn ghost" id="push-url-save">Adresse speichern</button></div></article>` : "";
  return cols(was, geraet + ntfy + test);
}

// Web-Push (webpush.py): Service Worker anmelden, Gerät beim Server eintragen oder austragen
async function webPushState() {
  if (!("serviceWorker" in navigator)) return false;
  const reg = await navigator.serviceWorker.getRegistration("/");
  return !!(reg && await reg.pushManager.getSubscription());
}
async function webPushToggle(ps, btn) {
  const reg = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
  await navigator.serviceWorker.ready;
  const old = await reg.pushManager.getSubscription();
  if (btn.dataset.on && old) {
    await api("/api/push/unsubscribe", { body: { endpoint: old.endpoint } });
    await old.unsubscribe();
    toast("Push auf diesem Gerät aus"); renderProfil(); return;
  }
  if (await Notification.requestPermission() !== "granted") throw new Error("Mitteilungen nicht erlaubt.");
  const key = Uint8Array.from(atob(ps.vapid_public.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(ps.vapid_public.length / 4) * 4, "=")), (c) => c.charCodeAt(0));
  const sub = old || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
  await api("/api/push/subscribe", { body: { subscription: sub.toJSON() } });
  toast("Push auf diesem Gerät an. Mit „Test senden“ prüfen."); renderProfil();
}

function bindPushCard(ps) {
  const save = async (body, msg) => {
    try { await api("/api/push", { body }); if (msg) toast(msg); renderProfil(); } catch (e) { toast(e.message); }
  };
  $("#push-gen")?.addEventListener("click", (ev) => {
    const b = ev.currentTarget;   // zweiter Klick bestätigt: das alte Abo in ntfy bekommt danach nichts mehr
    if (ps.topic && !b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Wirklich? Altes Abo endet"; return; }
    save({ generate: true }, "Thema erzeugt, jetzt in ntfy abonnieren");
  });
  $("#push-on")?.addEventListener("click", () => save({ on: !ps.on }));
  $("#push-url-save")?.addEventListener("click", () => save({ app_url: $("#push-url").value.trim() }, "Gespeichert"));
  document.querySelectorAll("[data-push-kind]").forEach((b) => b.addEventListener("click", () => {
    const k = b.dataset.pushKind, set = new Set(ps.kinds);
    set.has(k) ? set.delete(k) : set.add(k);
    save({ kinds: [...set] });
  }));
  $("#push-web")?.addEventListener("click", async (ev) => {
    const b = ev.currentTarget;
    try { await webPushToggle(ps, b); } catch (e) { toast(e.name === "NotAllowedError" ? "Mitteilungen sind für diese App nicht erlaubt (Einstellungen › Mitteilungen)." : e.message); }
  });
  webPushState().then((on) => { const b = $("#push-web"); if (b && on) { b.textContent = "an"; b.classList.add("on"); b.setAttribute("aria-checked", "true"); b.dataset.on = "1"; } });
  $("#push-test")?.addEventListener("click", async () => {
    try { await api("/api/push/test", { body: {} }); toast("Test gesendet, kommt er auf dem iPhone an?"); } catch (e) { toast(e.message); }
  });
}

/* ---------- Konto (nur auf dem Server mit Login; auf dem Mac gibt es keins) ---------- */

async function loadAccount() {
  try {
    const r = await fetch("/auth/me", { credentials: "same-origin" });
    const me = r.ok && (r.headers.get("content-type") || "").includes("json") ? await r.json() : null;
    if (!me || me.mode === "single") return null;
    const s = await fetch("/auth/sessions", { credentials: "same-origin" }).then((x) => x.json());
    return { me, sessions: s.sessions || [], passkeys: s.passkeys || [] };
  } catch { return null; }
}

const dateDe = (iso) => (iso ? new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" }) : "–");
const deviceName = (ua) => {
  const u = ua || "";
  const os = /iPhone/.test(u) ? "iPhone" : /iPad/.test(u) ? "iPad" : /Android/.test(u) ? "Android" : /Mac OS X/.test(u) ? "Mac" : /Windows/.test(u) ? "Windows" : /Linux/.test(u) ? "Linux" : "Gerät";
  const br = /Edg\//.test(u) ? "Edge" : /Firefox\//.test(u) ? "Firefox" : /Chrome\//.test(u) ? "Chrome" : /Safari\//.test(u) ? "Safari" : "";
  return br ? `${os} · ${br}` : os;
};

function accountCard(acc) {
  if (!acc) return "";
  const { me, sessions, passkeys } = acc;
  return `<article class="card">${kopf("Konto", `${esc(me.email)} · ${esc(me.plan)}`)}
    <div class="rows">
      ${sessions.map((x) => `<div class="row"><span class="k">${esc(deviceName(x.user_agent))}${x.current ? " (dieses Gerät)" : ""}<br><small class="mut">zuletzt ${esc(dateDe(x.last_seen))}</small></span><span class="v">${x.current ? "" : `<button class="btn ghost" data-end-session="${esc(x.id)}" style="height:36px;padding:0 14px">abmelden</button>`}</span></div>`).join("")}
      ${passkeys.map((k) => `<div class="row"><span class="k">Passkey: ${esc(k.name || "Passkey")}<br><small class="mut">zuletzt ${esc(dateDe(k.last_used || k.created))}</small></span><span class="v"><button class="btn ghost" data-del-passkey="${esc(k.id)}" style="height:36px;padding:0 14px">entfernen</button></span></div>`).join("")}
    </div>
    <div class="grid" style="margin-top:12px;gap:10px">
      <button class="btn ghost" id="pk-add">Passkey auf diesem Gerät anlegen</button>
      <button class="btn ghost" id="acc-logout">Abmelden</button>
      <button class="btn danger" id="acc-logout-all">Überall abmelden</button>
    </div>
    <div class="rows" style="margin-top:14px">
      <div class="row"><span class="k">Meine Daten<br><small class="mut">alles, was zu deinem Konto gespeichert ist, als JSON und CSV</small></span><span class="v"><a class="btn ghost" href="/auth/export" download style="height:36px;padding:0 14px;display:inline-flex;align-items:center;text-decoration:none">herunterladen</a></span></div>
    </div>
    <form id="acc-delete" style="display:grid;gap:10px;margin-top:14px">
      <label class="mut" for="acc-del-mail">Konto löschen: sofort gesperrt, nach 30 Tagen mit allen Daten gelöscht. Zur Bestätigung deine E-Mail-Adresse eintippen.</label>
      <input id="acc-del-mail" type="email" autocomplete="off" class="pill-btn" style="height:44px;padding:0 16px">
      <button class="btn danger" type="submit">Konto löschen</button>
    </form></article>`;
}

const b64uToBuf = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(s.length / 4) * 4, "=")), (c) => c.charCodeAt(0)).buffer;
const bufToB64u = (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

async function addPasskey() {
  if (!window.PublicKeyCredential) throw new Error("Dieser Browser kann keine Passkeys.");
  const { flow, options } = await api("/auth/passkey/register/options", { body: {} });
  options.challenge = b64uToBuf(options.challenge);
  options.user.id = b64uToBuf(options.user.id);
  (options.excludeCredentials || []).forEach((c) => { c.id = b64uToBuf(c.id); });
  const cred = await navigator.credentials.create({ publicKey: options });
  await api("/auth/passkey/register/verify", { body: { flow, name: deviceName(navigator.userAgent), credential: {
    id: cred.id, rawId: bufToB64u(cred.rawId), type: cred.type,
    response: { clientDataJSON: bufToB64u(cred.response.clientDataJSON), attestationObject: bufToB64u(cred.response.attestationObject) } } } });
}

function bindAccount(acc) {
  if (!acc) return;
  const again = () => renderProfil();
  $("#pk-add")?.addEventListener("click", () => addPasskey().then(() => { toast("Passkey angelegt"); again(); })
    .catch((e) => toast(e.name === "NotAllowedError" ? "Abgebrochen" : e.message)));
  $("#acc-logout")?.addEventListener("click", () => api("/auth/logout", { body: {} }).then(() => { location.href = "/anmelden.html"; }).catch((e) => toast(e.message)));
  $("#acc-logout-all")?.addEventListener("click", (e) => {
    const b = e.currentTarget;   // zweimal tippen statt Dialog: erst nachfragen, dann abmelden
    if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Wirklich überall? Nochmal tippen"; return; }
    api("/auth/logout-all", { body: {} }).then(() => { location.href = "/anmelden.html"; }).catch((e) => toast(e.message));
  });
  $("#acc-delete")?.addEventListener("submit", (e) => {
    e.preventDefault();
    api("/auth/delete", { body: { confirm: $("#acc-del-mail").value } })
      .then(() => { location.href = "/anmelden.html"; }).catch((err) => toast(err.message));
  });
  view.querySelectorAll("[data-end-session]").forEach((b) => b.addEventListener("click", () =>
    api("/auth/sessions/end", { body: { id: b.dataset.endSession } }).then(again).catch((e) => toast(e.message))));
  view.querySelectorAll("[data-del-passkey]").forEach((b) => b.addEventListener("click", () =>
    api("/auth/passkey/delete", { body: { id: b.dataset.delPasskey } }).then(again).catch((e) => toast(e.message))));
}

/* Trailing-Stop und Trailing-Take-Profit in ATR (Runde 8d) */
const TRAIL_AB = [["0", "aus"], ["kauf", "ab Kauf"], ["1", "ab +1 R"], ["2", "ab +2 R"], ["3", "ab +3 R"], ["4", "ab +4 R"]];
const TRAIL_K = ["1.5", "2", "2.5", "3", "4", "5"];
function trailingCard(p) {
  const opts = (list, now) => (list.some(([v]) => v === now) ? list : [...list, [now, num(+now, 1)]])
    .map(([v, l]) => `<option value="${esc(v)}" ${v === now ? "selected" : ""}>${esc(l)}</option>`).join("");
  const ab = (r) => (r == null ? "0" : r === 0 ? "kauf" : String(r));
  const ks = TRAIL_K.map((k) => [k, `${num(+k, +k % 1 ? 1 : 0)} × ATR`]);
  const f = (id, label, list, now) => `<div class="field"><label for="${id}">${label}</label><select id="${id}">${opts(list, now)}</select></div>`;
  return `<article class="card" id="trailing">${kopf("Trailing-Stop und Take-Profit", "Abstand in ATR, der typischen Tagesschwankung der Aktie")}
    <p class="reason">Der Stop folgt dem Hoch der letzten Wochen und sinkt nie. Ab dem Start des Take-Profit folgt er enger, der Gewinn läuft dabei weiter. 1 R ist der Abstand vom Einstieg zum ersten Stop. Abstand „je Aktie“ nimmt den Faktor, mit dem auch der erste Stop gesetzt wurde.</p>
    <div class="form">
      ${f("tr-ab", "Trailing-Stop", TRAIL_AB, ab(p.trail_from_r))}
      ${f("tr-k", "Abstand", [["auto", "je Aktie"], ...ks], p.trail_k ? String(p.trail_k) : "auto")}
      ${f("tt-ab", "Trailing-Take-Profit", TRAIL_AB.filter(([v]) => v !== "kauf"), ab(p.tp_trail_r))}
      ${f("tt-k", "Abstand", ks, String(p.tp_trail_k || 2))}
    </div>
    <p class="foot-note" style="margin:10px 0 0">Im Test 2012–2026 nach Kosten und Steuern (Runde 8d) brachte die Vorlage im Depot 12,3 % pro Jahr, ohne Trailing waren es 16,8 %. Der größte Rückgang war fast gleich (−26 statt −28 %). Je Trade kostete die Vorlage 2,1 Punkte, ein Trailing-Stop ab Kauf rund 4 Punkte. Hat eine Position ein festes Ziel, gilt das zuerst.</p>
    <div class="btn-row"><button class="btn" id="tr-go">Trailing speichern</button><button class="btn ghost" id="tr-vorlage">Vorlage eintragen</button></div></article>`;
}
function bindTrailing(ausstieg) {
  if (!$("#tr-go")) return;
  $("#tr-vorlage").addEventListener("click", () => {
    $("#tr-ab").value = "2"; $("#tr-k").value = "auto"; $("#tt-ab").value = "3"; $("#tt-k").value = "2";
    toast("Eingetragen, noch nicht gespeichert");
  });
  $("#tr-go").addEventListener("click", () => ausstieg({ trail_from_r: $("#tr-ab").value, trail_k: $("#tr-k").value,
    tp_trail_r: $("#tt-ab").value, tp_trail_k: $("#tt-k").value }, "Trailing gespeichert")());
}

const EINST = [["profil", "Profil"], ["regeln", "Kauf- und Verkaufsregeln"], ["push", "Benachrichtigungen"], ["app", "App"]];
async function renderProfil() {
  const o = S.overview, p = o?.profile;
  const teil = p ? (S.einst || "profil") : "profil";
  const auto = !!p?.autopilot, holen = (pfad) => api(pfad).catch(() => null);
  const [ps, ap, rg, acc] = await Promise.all([teil === "push" ? holen("/api/push") : null, teil === "profil" && auto ? holen(`/api/autopilot?${q()}`) : null,
    teil === "regeln" && !auto ? holen(`/api/regeln?${q()}`) : null, teil === "app" ? loadAccount() : null]);
  if (S.tab !== "profil") return;   // inzwischen woanders
  const inhalt = !p ? profileForm()
    : teil === "profil" ? cols(profileCard(p) + `<article class="card">${kopf("Papier-Profil")}${schalter("ap-go", "Von der App verwaltet",
        "Der Tageslauf kauft und verkauft hier selbst, streng nach den Regeln der App: Großteil im Welt-ETF, Einzelaktien nur bis zur eigenen Grenze. Kein echtes Geld, keine Benachrichtigungen", auto)}</article>`
        + (auto ? autopilotCard(ap) : ""), profileForm() + deleteProfileCard(p))
    : teil === "regeln" ? regelnSeite(p, rg, o)
    : teil === "push" ? pushCards(ps)
    : cols(tageslaufCard(o) + infoCard(o), `<article class="card keys-card">${kopf("Tastenkürzel", "Mit Tastatur am Mac und am PC")}
        <div class="rows">${SHORTCUTS.slice(0, 4).map(([k, t]) => `<div class="row"><span class="k">${esc(t)}</span><span class="v"><kbd>${esc(k)}</kbd></span></div>`).join("")}</div>
        <div class="btn-row"><button class="btn ghost" id="keys-go">Alle Kürzel zeigen</button></div></article>` + accountCard(acc));
  view.innerHTML = `<h1 class="page">Einstellungen</h1><p class="page-sub">${p ? `Für das Profil ${esc(p.name)}. Freibetrag und Kirchensteuer stehen unter <button class="link-btn" data-go="steuer" type="button">Depot › Steuer</button>.` : "Lege zuerst ein Profil an."}</p>
    ${p ? `<div class="toolbar subnav-bar"><div class="segmented subnav" id="einst">${EINST.map(([k, l]) => `<button data-einst="${k}" class="${k === teil ? "on" : ""}" type="button">${l}</button>`).join("")}</div></div>` : ""}
    ${inhalt}
    <p class="foot-note">${esc(o?.disclaimer || "")}</p>`;
  $("#einst")?.addEventListener("click", (e) => { const b = e.target.closest("[data-einst]"); if (b) { S.einst = b.dataset.einst; renderProfil(); } });
  $("#einst .on")?.scrollIntoView({ block: "nearest", inline: "center" });
  bindAccount(acc);
  $("#keys-go")?.addEventListener("click", showShortcuts);
  bindTageslauf();
  if (p) bindRegeln(p, rg);
  $("#ap-go")?.addEventListener("click", async () => {
    try {
      await api("/api/autopilot", { body: { profil: S.profile, on: !p.autopilot } });
      S.positions = null; S.overview = await api(`/api/overview?${q()}`); renderProfil();
    } catch (e) { toast(e.message); }
  });
  bindProfileSettings(p);
  if (ps) bindPushCard(ps);
  bindProfileForm();
  bindDeleteProfile(p);
}
const infoCard = (o) => `<article class="card">${kopf("Über diese App")}<div class="rows"><div class="row"><span class="k">Kurse vom</span><span class="v">${o.last_price_date ? dmy(o.last_price_date) : "–"}</span></div>
  <div class="row"><span class="k">Gebühren und Steuern gerechnet für</span><span class="v">${esc(o.tariff || "–")}</span></div></div></article>`;

// Eigene Regeln je Profil: die App prüft nur, was hier selbst eingeschaltet ist (rechtlicher Umbau).
// Bewusst kein Knopf „alle übernehmen“: jede Regel wird einzeln gewählt.
function regelnSeite(p, rg, o) {
  const r = rg?.rules || {}, kat = Object.fromEntries((rg?.catalog || []).map((x) => [x.key, x]));
  const regel = (key, zusatz = "") => (kat[key] ? schalter(`rg-${key}`, esc(kat[key].title), esc(kat[key].text), !!r[key], zusatz, `data-rule="${key}"`) : "");
  const rot = Object.keys(o.markets || {}).filter((m) => marketKnown(o.markets[m]) && !o.markets[m].bull).map((m) => esc(marketName(m)));
  const kaufen = `<article class="card">${kopf("Wann die App Käufe sperrt")}
    ${schalter("ml-go", "Index-Ampel", `Keine neuen Käufe, solange der Index des Landes unter seiner 200-Tage-Linie liegt.${Object.keys(o.markets || {}).length ? ` Gerade darunter: ${rot.join(", ") || "kein Markt"}.` : ""}`, p.market_light)}
    ${regel("depotlimits")}</article>`;
  const band = r.halteband ? `<div class="grenze"><label for="rg-band">Grenze in %, leer für den Wert der Vorlage</label><input class="mini" id="rg-band" inputmode="decimal" value="${r.halteband_grenze != null ? deIn(r.halteband_grenze, 0) : ""}"></div>` : "";
  const verkauf = `<article class="card">${kopf("Wann die App einen Verkauf meldet", p.autopilot ? "Dieses Papier-Profil handelt nach der Vorlage der App" : "Deinen Stop prüft sie immer, alles andere nur, wenn du es hier einschaltest")}
    ${schalter("vz-go", "Verkaufsziel +3 R", "Meldung, sobald der Kurs dreimal so weit gestiegen ist, wie der erste Stop entfernt war. Gilt für Positionen ohne eigenes Ziel und schaltet den Trailing-Take-Profit aus. Im Test 1,8 % je Trade schlechter als Halten über das Halteband (Runde 8).", p.sell_target_r)}
    ${schalter("tp1-go", "Teilverkauf +3 R", "Am selben Punkt die Hälfte verkaufen, der Rest läuft weiter. Nicht als Standard getestet, ein festes Ziel kostete je Trade (Runde 8).", p.tp1_r)}
    ${regel("ziel")}${regel("nachziehen")}${regel("halteband", band)}${regel("trendbruch")}${regel("zeitstop")}
    <p class="foot-note">Bei jeder Regel steht, was sie im Test gebracht hat, oder dass sie nicht getestet ist.</p></article>`;
  return cols(riskCard(p) + kaufen + (p.autopilot ? "" : trailingCard(p)), verkauf);
}
function bindRegeln(p, rg) {
  $("#ml-go")?.addEventListener("click", () => toggleMarketLight(!p.market_light).catch((e) => toast(e.message)));
  $("#vz-go")?.addEventListener("click", async () => {
    try {
      await api("/api/verkaufsziel", { body: { profil: S.profile, on: !p.sell_target_r } });
      S.positions = null; S.overview = await api(`/api/overview?${q()}`); renderProfil();
    } catch (e) { toast(e.message); }
  });
  const ausstieg = (body, ok) => async () => {
    try {
      await api("/api/ausstieg", { body: { profil: S.profile, ...body } });
      S.positions = null; S.overview = await api(`/api/overview?${q()}`); renderProfil();
      if (ok) toast(ok);
    } catch (e) { toast(e.message); }
  };
  $("#tp1-go")?.addEventListener("click", ausstieg({ tp1_r: p.tp1_r ? 0 : 3 }));
  bindTrailing(ausstieg);
  // Der Server speichert immer den ganzen Satz: die übrigen Regeln unverändert mitschicken
  const regeln = async (neu) => {
    try {
      await api("/api/regeln", { body: { profil: S.profile, rules: { ...rg.rules, ...neu } } });
      S.positions = null; toast("Gespeichert"); renderProfil();
    } catch (e) { toast(e.message); }
  };
  document.querySelectorAll("[data-rule]").forEach((b) => b.addEventListener("click", () => regeln({ [b.dataset.rule]: !rg.rules[b.dataset.rule] })));
  $("#rg-band")?.addEventListener("change", (e) => regeln({ halteband_grenze: e.target.value.trim() }));
}

/* Verwaltetes Papier-Profil: letzte Aufträge des Tageslaufs */
const AP_STATUS = { offen: "offen", ausgefuehrt: "ausgeführt", nicht_ausgefuehrt: "nicht ausgeführt", verfallen: "verfallen" };
function autopilotCard(ap) {
  const rows = (ap?.orders || []).slice(0, 12);
  return `<article class="card">${kopf("Aufträge der Verwaltung", "Kauf und Verkauf zur nächsten Eröffnung, Stops sofort")}
    ${rows.length ? rows.map((r) => `<div class="li"><span>${nameCell(`${esc(r.ticker)}, ${r.action === "kauf" ? "Kauf" : r.action === "kern" ? "ETF-Basis" : "Verkauf"}`, [esc(r.reason || ""), esc(r.result || "")].filter(Boolean).join(" · "))}</span><span class="r">${esc(AP_STATUS[r.status] || r.status)}</span></div>`).join("")
      : `<p class="reason">Noch keine Aufträge. Der Tageslauf legt sie nach dem Scan an.</p>`}
    <p class="foot-note">Die Gründe stehen auch im Trade-Journal unter Depot › Buchungen. Musterdepot nach festen Regeln mit Spielgeld, für alle gleich: kein Vorschlag für dein Depot, seine Trades werden in kein anderes Depot übernommen.</p></article>`;
}

/* Profil löschen: erst zeigen, was wegfällt, dann den Namen eintippen lassen */
function deleteProfileCard(p) {
  return `<article class="card">${kopf("Profil löschen", `${esc(p.name)} mit Depot, Trades, Watchlist und Sparplänen`)}
    <div id="pd-box"><div class="btn-row"><button class="btn ghost" id="pd-open">Profil löschen …</button></div></div></article>`;
}
function bindDeleteProfile(p) {
  const open = $("#pd-open"); if (!open || !p) return;
  open.addEventListener("click", async () => {
    let u;
    try { u = await api(`/api/profile/usage?profil=${encodeURIComponent(p.name)}`); } catch (e) { return toast(e.message); }
    const others = (S.overview?.profiles || []).filter((n) => n !== p.name);
    $("#pd-box").innerHTML = `<div class="rows">
        <div class="row"><span class="k">Offene Positionen</span><span class="v">${u.open_positions}</span></div>
        <div class="row"><span class="k">Trades</span><span class="v">${u.trades}</span></div>
        <div class="row"><span class="k">Watchlist</span><span class="v">${u.watchlist}</span></div>
        <div class="row"><span class="k">Sparpläne</span><span class="v">${u.savings_plans}</span></div>
      </div>
      ${u.open_positions ? `<div class="warn-line">Das Profil hat noch offene Positionen. Beim Broker bleiben sie bestehen, nur die App vergisst sie.</div>` : ""}
      <p class="foot-note" style="margin:12px 0">Das lässt sich in der App nicht rückgängig machen. Eine Sicherungskopie landet im Datenordner unter geloeschte_profile.${others.length ? ` Danach zeigt die App ${esc(others[0])}.` : " Danach gibt es kein Profil mehr, du legst dann ein neues an."}</p>
      <div class="form"><div class="field"><label>Zum Bestätigen „${esc(p.name)}“ eintippen</label><input id="pd-name" autocomplete="off" autocapitalize="off" spellcheck="false"></div></div>
      <div class="btn-row"><button class="btn ghost" id="pd-cancel">Abbrechen</button><button class="btn danger" id="pd-go" disabled>Endgültig löschen</button></div>`;
    const inp = $("#pd-name"), go_ = $("#pd-go");
    inp.addEventListener("input", () => { go_.disabled = inp.value.trim() !== p.name; });
    inp.focus();
    $("#pd-cancel").addEventListener("click", () => renderProfil());
    go_.addEventListener("click", async () => {
      go_.disabled = true;
      try {
        await api("/api/profile/delete", { body: { profil: p.name, confirm: inp.value.trim() } });
        S.profile = others[0] || null; S.scan = null; S.hscan = null; S.positions = null; S.scrData = null; S.search = null; save();
        toast(`Profil ${p.name} gelöscht`);
        await refreshOverview(); renderProfil();
      } catch (e) { toast(e.message); go_.disabled = false; }
    });
  });
}


/* ---------- Steckbrief: Statistiken, Kennungen, Finanzen, News je Aktie ---------- */

const big = (v, c = "") => {
  if (v == null) return "–";
  const a = Math.abs(v);
  const [d, u] = a >= 1e12 ? [1e12, " Bio."] : a >= 1e9 ? [1e9, " Mrd."] : a >= 1e6 ? [1e6, " Mio."] : [1, ""];
  return nf(d === 1 ? 0 : 2).format(v / d) + u + (c ? " " + c : "");
};
// Aufteilung der Analysten-Urteile (Yahoo, laufender Monat) und Spanne der Kursziele. Meinung Dritter: die App
// hat Analysten-Urteile nicht getestet und macht daraus kein Signal.
function ratingsRow(p, c) {
  const r = p.ratings;
  if (!r) return "";
  const n = r.buy + r.hold + r.sell;
  if (!n) return "";
  const seg = (v, cls, l) => (v ? `<i class="${cls}" style="flex:${v}" title="${l}: ${v}"></i>` : "");
  const span = p.target_low && p.target_high ? `<div class="row"><span class="k">Kursziele Spanne</span><span class="v">${num(p.target_low)} bis ${num(p.target_high)} ${c}</span></div>` : "";
  return `<div class="row rating-row"><span class="k">Urteile (${n} Analysten)</span><span class="v">
      <span class="rating-bar">${seg(r.buy, "rb-buy", "Kaufen")}${seg(r.hold, "rb-hold", "Halten")}${seg(r.sell, "rb-sell", "Verkaufen")}</span>
      <span class="mut">${r.buy} Kaufen · ${r.hold} Halten · ${r.sell} Verkaufen</span></span></div>${span}
    <p class="foot-note" style="margin:6px 0 0">Meinungen von Banken und Analysehäusern laut Yahoo Finance, laufender Monat. Die App hat Analysten-Urteile nicht getestet und leitet daraus kein Signal ab.</p>`;
}
const REC = { strong_buy: "Starker Kauf", buy: "Kaufen", hold: "Halten", underperform: "Untergewichten", sell: "Verkaufen" };

function stockBlock(ticker) {
  return `<div class="sub" data-einstieg="${esc(ticker)}"></div><div class="sub" data-ampel="${esc(ticker)}"></div><div class="sub" data-einordnung="${esc(ticker)}"></div><div class="sub" data-buffett="${esc(ticker)}"></div><div data-stock="${esc(ticker)}"><div class="sub"><div class="sub-title">Statistiken</div><div class="skeleton" style="height:120px"></div></div></div>`;
}

/* Einstiegs-Check: Kurs jetzt gegen Signal (Limit, Grenze, Stop) oder, ohne Signal, gegen die Bedingungen der Regel */
async function renderEinstieg(box) {
  let d;
  try { d = await api(`/api/einstieg?${q()}&ticker=${encodeURIComponent(box.dataset.einstieg)}`); } catch (e) { box.remove(); return; }
  if (!box.isConnected) return;
  const cu = cur(d.currency);
  const when = d.live && d.price_time ? `live ${new Date(d.price_time).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })} Uhr`
    : d.price_date ? `Schluss ${d.price_date.split("-").reverse().join(".")}` : "letzter Schluss";
  const rows = [];
  if (d.price != null) rows.push(`<div class="row"><span class="k">Kurs (${when})</span><span class="v">${num(d.price)} ${cu}</span></div>`);
  if (d.limit != null) rows.push(Math.abs(d.limit - d.max) < 1e-6
    ? `<div class="row"><span class="k">Limit (Schluss + 0,5 ATR) · Stop</span><span class="v">${num(d.limit)} · ${num(d.stop)} ${cu}</span></div>`
    : `<div class="row"><span class="k">Limit · Grenze · Stop</span><span class="v">${num(d.limit)} · ${num(d.max)} · ${num(d.stop)} ${cu}</span></div>`);
  (d.checks || []).forEach((c) => rows.push(`<div class="row"><span class="k"><i class="amp ${c.ok ? "green" : "red"}"></i>${esc(c.label)}</span><span class="v">${esc(c.value)}</span></div>`));
  box.innerHTML = `<div class="sub-title">Einstiegs-Check</div>
    <div class="ampel-sum">${status(d.title, d.color)}</div>
    <p class="reason" style="padding:0">${esc(d.text)}</p>
    ${rows.length ? `<div class="rows ampel-rows">${rows.join("")}</div>` : ""}
    <p class="foot-note" style="margin:8px 0 0">Geprüft wird nur, was im Backtest steckt: Signal der Standardregel und Kauf höchstens 0,5 ATR über dem Signal-Schluss. Die Regel schlägt den Welt-ETF bisher nicht verlässlich.</p>`;
}

/* Technik-Ampel: Kurszustand in sieben Lampen, aus echten Tageskursen (kein Kaufsignal) */
async function renderAmpel(box) {
  let d;
  try { d = await api(`/api/ampel?ticker=${encodeURIComponent(box.dataset.ampel)}`); } catch (e) { box.remove(); return; }
  if (!box.isConnected) return;
  if (!d.lights || !d.lights.length) { box.remove(); return; }
  const word = { green: "grün", orange: "gelb", red: "rot" };
  const n = d.count || {};
  box.innerHTML = `<div class="sub-title">Technik-Ampel</div>
    <div class="ampel-sum">${status(`${n.green || 0} grün · ${n.orange || 0} gelb · ${n.red || 0} rot`, d.overall)}</div>
    <div class="rows ampel-rows">${d.lights.map((l) => `<div class="row"><span class="k"><i class="amp ${l.color}" aria-label="${word[l.color]}"></i>${esc(l.label)}<br><small class="mut">${esc(l.text)}</small></span><span class="v">${esc(l.value)}</span></div>`).join("")}</div>
    <p class="foot-note" style="margin:8px 0 0">Beschreibt nur den Kurszustand am ${esc((d.date || "").split("-").reverse().join("."))}, keine Kaufempfehlung. Gesamtmarkt und Stärke gegen ${esc(d.benchmark === "^GDAXI" ? "DAX" : d.benchmark === "SPY" ? "S&P 500" : d.benchmark || "Index")}.</p>`;
}

/* Analysten-Einordnung: Rang im eigenen Sektor je Thema (Runde 15: nicht belegt, nur Erklärung, kein Kaufsignal) */
async function renderEinordnung(box) {
  let d;
  try { d = await api(`/api/einordnung?ticker=${encodeURIComponent(box.dataset.einordnung)}`); } catch (e) { box.remove(); return; }
  if (!box.isConnected) return;
  if (d.leer || !d.themen || !d.themen.length) { box.remove(); return; }
  const col = { "dafür": "green", "neutral": "grey", "dagegen": "red" };
  const lage = { "dafür": "Rang hoch", "neutral": "Rang mittel", "dagegen": "Rang niedrig" };
  const list = (a) => (a && a.length ? a.map(esc).join(", ") : "–");
  const rows = d.themen.map((t) => `<details class="row einordnung-row"><summary><span class="k"><i class="amp ${col[t.urteil]}" aria-label="${esc(t.urteil)}"></i>${esc(t.name)}<br><small class="mut">${esc(t.was)}</small></span><span class="v">${esc(lage[t.urteil] || t.urteil)}<br><small class="mut">Rang ${t.rang} von 100</small></span></summary>
      <div class="einordnung-detail">${t.kennzahlen.map((k) => `<div><span>${esc(k.label)}</span><span>${esc(k.wert)} <small class="mut">· ${esc(d.vergleich)} ${esc(k.sektor)} · Rang ${k.rang}</small></span></div>`).join("")}</div></details>`).join("");
  box.innerHTML = `<div class="sub-title">Analysten-Einordnung</div>
    <div class="ampel-sum">${status("nicht belegt · kein Kaufsignal", "grey")}</div>
    <div class="rows"><div class="row"><span class="k">Rang ab 70</span><span class="v">${list(d.dafuer)}</span></div><div class="row"><span class="k">Rang bis 30</span><span class="v">${list(d.dagegen)}</span></div></div>
    <div class="rows ampel-rows">${rows}</div>
    <p class="foot-note" style="margin:8px 0 0">Rang 100 = beste Aktie im ${d.vergleich === "Sektor" ? "Sektor " + esc(d.sektor) : "Markt"} (${esc(d.markt.toUpperCase())}), ab 70 gilt als hoher Rang, bis 30 als niedriger. Das ist nur der Rang im Vergleich: In Runde 15 trug im Test kein Baustein, auch der Analysten-Score nicht. ${esc(d.hinweis)} Stand ${esc((d.date || "").split("-").reverse().join("."))}.</p>`;
}

/* Buffett-Check: 13 Faustregeln aus den SEC-Zahlen (Runde 23), nur US-Aktien */
async function renderBuffett(box) {
  let d;
  try { d = await api(`/api/buffett?ticker=${encodeURIComponent(box.dataset.buffett)}`); } catch (e) { box.remove(); return; }
  if (!box.isConnected) return;
  if (d.status === "keine_daten") { box.remove(); return; }
  const title = `<div class="sub-title">Buffett-Check</div>`;
  const foot = `<p class="foot-note" style="margin:8px 0 0">Faustregeln aus ${esc(d.quelle)}. ${esc(d.hinweis)}</p>`;
  if (d.status === "nicht_geprueft") {
    box.innerHTML = `${title}<div class="ampel-sum">${status("nicht geprüft", "grey")}</div><p class="foot-note" style="margin:6px 0 0">${esc(d.grund)}</p>${foot}`;
    return;
  }
  const amp = (e) => (e === 1 ? "green" : e === 0 ? "red" : "grey");
  const word = (e) => (e === 1 ? "erfüllt" : e === 0 ? "nicht erfüllt" : "nicht messbar");
  const rows = d.zeilen.map((z) => `<div class="row"><span class="k"><i class="amp ${amp(z.erfuellt)}" aria-label="${word(z.erfuellt)}"></i>${esc(z.name)}${z.kern ? " <small class=\"mut\">· Kern</small>" : ""}<br><small class="mut">Regel: ${esc(z.regel)} · ${esc(z.hinweis)}</small></span><span class="v">${esc(z.wert)}</span></div>`).join("");
  const de = (s) => (s || "").split("-").reverse().join(".");
  box.innerHTML = `${title}
    <div class="ampel-sum">${status(`${d.punkte} von ${d.messbar} Regeln erfüllt · Kern ${d.kern_punkte} von ${d.kern_messbar}`, "grey")}</div>
    <div class="rows ampel-rows">${rows}</div>
    <p class="foot-note" style="margin:8px 0 0">Zahlen der letzten 12 Monate bis ${esc(de(d.end))}, gemeldet bei der SEC am ${esc(de(d.known))}.</p>${foot}`;
}

// Kursentwicklung im Steckbrief: nur Vergangenheit aus den eigenen Tageskursen, keine Aussage über die Zukunft.
function verlaufBlock(v) {
  if (!v || !Object.values(v).some((x) => x != null)) return "";
  const cls = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
  const cell = (k, x, txt) => `<div class="stat"><span class="k">${k}</span><span class="v ${cls(x)}">${txt ?? pct(x)}</span></div>`;
  return `<div class="sub"><div class="sub-title">Kursentwicklung</div>
      <div class="stats">
        ${cell("1 Monat", v.m1)}${cell("Seit 1.1.", v.ytd)}${cell("1 Jahr", v.y1)}
        ${cell("3 Jahre", v.y3)}${cell("5 Jahre", v.y5)}
        ${cell("Größter Rückgang (1 J)", v.max_dd_1y)}
        <div class="stat"><span class="k">Volumen vs. Ø 30 Tage</span><span class="v">${v.vol_rel == null ? "–" : nf(2).format(v.vol_rel) + "×"}</span></div>
      </div>
      <p class="foot-note" style="margin:10px 0 0">Schlusskurse dividendenbereinigt (Yahoo). Größter Rückgang: tiefster Stand unter dem bis dahin höchsten Schlusskurs im letzten Jahr. Vergangene Kurse sagen nichts über künftige.</p>
    </div>`;
}

// Szenario aus der Kursgeschichte: deine Stückzahl über alle bisherigen Zeiträume gleicher Länge.
// Keine Prognose; Eingaben bleiben nur auf diesem Gerät (localStorage fs.szen).
function szenarioBlock(t) {
  let m = {}; try { m = JSON.parse(localStorage.getItem("fs.szen") || "{}"); } catch (e) { /* privat */ }
  const mon = [1, 3, 6, 12].includes(+m.monate) ? +m.monate : 3;
  return `<div class="sub" data-szenario="${esc(t)}"><div class="sub-title">Was wäre gewesen?</div>
    <p class="reason" style="padding:0">Deine Stückzahl in jedem bisherigen Zeitraum gleicher Länge, mit deinem Stop, Gebühren und Steuer. Vergangenheit, keine Vorhersage.</p>
    <div class="toolbar" style="margin:10px 0 0"><div class="segmented sz-mon">${[1, 3, 6, 12].map((x) => `<button data-m="${x}" class="${x === mon ? "on" : ""}">${x === 12 ? "1 J" : x + " M"}</button>`).join("")}</div></div>
    <div class="form"><div class="field"><label>Betrag (€)</label><input class="sz-amt" inputmode="decimal" placeholder="z. B. 1000" value="${esc(m.betrag || "")}"></div>
      <div class="field"><label>oder Stück</label><input class="sz-sh" inputmode="decimal" placeholder="z. B. 10" value="${esc(m.stueck || "")}"></div>
      <div class="field"><label>Stop unter Kauf (%)</label><input class="sz-stop" inputmode="decimal" placeholder="leer = ohne" value="${esc(m.stop || "")}"></div></div>
    <div class="sz-out"></div></div>`;
}
function hydrateSzenario(box) {
  if (!box) return;
  const t = box.dataset.szenario, out = box.querySelector(".sz-out");
  const val = (c) => box.querySelector(c).value.trim().replace(",", ".");
  let timer = null, seq = 0;
  const run = async () => {
    const mon = +(box.querySelector(".sz-mon .on")?.dataset.m || 3);
    const eu = parseEur(box.querySelector(".sz-amt").value), betrag = eu > 0 ? String(eu) : "", stueck = val(".sz-sh"), stop = val(".sz-stop");
    try { localStorage.setItem("fs.szen", JSON.stringify({ monate: mon, betrag, stueck, stop })); } catch (e) { /* privat */ }
    if (!betrag && !stueck) { out.innerHTML = ""; return; }
    const my = ++seq;
    out.innerHTML = '<div class="skeleton" style="height:120px;margin-top:10px"></div>';
    let r;
    try {
      r = await api(`/api/szenario?${q()}&ticker=${encodeURIComponent(t)}&monate=${mon}` + (betrag ? `&betrag=${encodeURIComponent(betrag)}` : `&stueck=${encodeURIComponent(stueck)}`) + (stop ? `&stop=${encodeURIComponent(stop)}` : ""));
    } catch (e) { if (my === seq) out.innerHTML = `<p class="reason" style="padding:0">${esc(e.message)}</p>`; return; }
    if (my !== seq) return;
    out.innerHTML = szenarioOut(r);
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(run, 450); };
  box.querySelector(".sz-mon").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-m]"); if (!b) return;
    box.querySelectorAll(".sz-mon button").forEach((x) => x.classList.toggle("on", x === b)); run();
  });
  box.querySelector(".sz-amt").addEventListener("input", () => { if (val(".sz-amt")) box.querySelector(".sz-sh").value = ""; later(); });
  box.querySelector(".sz-sh").addEventListener("input", () => { if (val(".sz-sh")) box.querySelector(".sz-amt").value = ""; later(); });
  box.querySelector(".sz-stop").addEventListener("input", later);
  run();
}
function szenarioOut(r) {
  if (r.leer) return `<p class="reason" style="padding:0;margin-top:10px">${esc(r.hinweis || "Keine Daten.")}</p>`;
  const cls = (x) => (x >= 0 ? "pos" : "neg");
  const sgn = (x) => (x > 0 ? "+" : "") + eur(x);
  const col = (k, c) => `<div class="sz-case"><span class="k">${k}</span>
      <span class="v ${cls(c.net)}">${sgn(c.net)}</span>
      <span class="mut small">Kurs ${pct(c.pct)} · ${sgn(c.gross)} brutto</span>
      <span class="mut small">− ${eur(c.costs)} Kosten · ${Math.abs(c.tax) < 0.005 ? "keine Steuer" : c.tax > 0 ? "− " + eur(c.tax) + " Steuer" : "+ " + eur(-c.tax) + " Steuer zurück"}</span></div>`;
  const per = r.months === 12 ? "1 Jahr" : r.months === 1 ? "1 Monat" : r.months + " Monaten";
  const e = r.etf;
  return `<p class="reason" style="padding:0;margin-top:10px">${num(r.shares, r.fractional ? 3 : 0)} Stück zu ${eur(r.price)} = <b>${eur(r.value)}</b>${r.stop_pct ? ` · Stop ${num(r.stop_pct, 1)} % darunter bei ${eur(r.price * (1 - r.stop_pct / 100))}` : ""}. Ergebnis nach ${per}, nach Kosten und Steuer:</p>
    <div class="sz-cases">${col("Schlecht (10 %)", r.bad)}${col("Mitte", r.mid)}${col("Gut (90 %)", r.good)}</div>
    <div class="rows" style="margin-top:8px">
      <div class="row"><span class="k">Im Plus geendet</span><span class="v">${num(r.pos_share, 0)} % der Zeiträume</span></div>
      <div class="row"><span class="k">Schlechtester / bester Zeitraum</span><span class="v"><span class="neg">${pct(r.worst_pct)}</span> / <span class="${cls(r.best_pct)}">${pct(r.best_pct)}</span></span></div>
      ${r.stop_pct ? `<div class="row"><span class="k">Stop gegriffen</span><span class="v">${num(r.stop_share, 0)} % der Zeiträume · Mitte ohne Stop ${pct(r.median_ohne_stop_pct)}</span></div>` : ""}
      ${e ? `<div class="row"><span class="k">${esc(e.name)} gleiche Zeiträume</span><span class="v">Mitte ${pct(e.median_pct)} · ${pct(e.p10_pct)} bis ${pct(e.p90_pct)}</span></div>
      <div class="row"><span class="k">Aktie besser als ETF</span><span class="v">${num(e.beat_share, 0)} % der Zeiträume</span></div>` : ""}
    </div>
    <p class="foot-note" style="margin:8px 0 0">${nf(0).format(r.windows)} Zeiträume von ${esc(r.from)} bis ${esc(r.to)} (${num(r.years, 1)} Jahre), davon nur etwa ${r.independent} ohne Überschneidung. Kurse in Euro und dividendenbereinigt. Kosten: ${esc(r.broker)} je Kauf und Verkauf plus geschätzter Spread ${num(r.spread_pct, 2)} %. Steuer mit deinem heutigen Stand (Freibetrag, Verlusttöpfe) dieses Jahres. Bei Kurslücken wird zum Eröffnungskurs unter dem Stop verkauft. Was früher war, muss nicht wieder so kommen.</p>`;
}

async function renderStock(wrap) {
  const t = wrap.dataset.stock;
  let p;
  try { p = await api(`/api/stock?ticker=${encodeURIComponent(t)}`); } catch (e) { wrap.innerHTML = ""; return; }
  const c = cur(p.currency);
  const cell = (k, v) => `<div class="stat"><span class="k">${k}</span><span class="v">${v}</span></div>`;
  const id = (k, v) => (v ? `<div class="row"><span class="k">${k}</span><span class="v">${esc(v)} <button class="ic" data-copy="${esc(v)}" aria-label="${k} kopieren">${ICON.copy}</button></span></div>` : "");
  wrap.innerHTML = `
    <div class="sub"><div class="sub-title">Statistiken</div>
      <div class="stats">
        ${cell("Eröffnung", num(p.open))}${cell("Vortag", num(p.previousClose))}
        ${cell("Tageshoch", num(p.dayHigh))}${cell("Tagestief", num(p.dayLow))}
        ${cell("52W-Hoch", num(p.fiftyTwoWeekHigh))}${cell("52W-Tief", num(p.fiftyTwoWeekLow))}
        ${cell("Marktwert", big(p.marketCap, c))}${cell("Unternehmenswert", big(p.enterpriseValue, c))}
        ${cell("KGV", num(p.trailingPE, 1))}${cell("KGV erwartet", num(p.forwardPE, 1))}
        ${cell("Gewinn je Aktie", p.trailingEps != null ? num(p.trailingEps) + " " + c : "–")}${cell("Dividendenrendite", p.dividendYield != null ? num(p.dividendYield * 100, 2) + " %" : "–")}
        ${cell("Beta", num(p.beta))}${cell("Spread Geld/Brief", p.spread_pct != null ? num(p.spread_pct, 2) + " %" : "–")}
      </div>
      <p class="foot-note" style="margin:10px 0 0">Kurse: Tagesdaten vom ${esc(p.date || "–")}, Schlusskurs. Kennzahlen von Yahoo Finance.</p>
    </div>
    ${verlaufBlock(p.verlauf)}
    ${szenarioBlock(t)}
    <div class="sub"><div class="sub-title">Info</div>
      <div class="rows">${id("ISIN", p.isin)}${id("WKN", p.wkn)}${id("Ticker", p.symbol)}
        ${p.sector ? `<div class="row"><span class="k">Sektor</span><span class="v">${esc(p.sector)}${p.industry ? " · " + esc(p.industry) : ""}</span></div>` : ""}
        ${p.country ? `<div class="row"><span class="k">Land</span><span class="v">${esc(p.country)}</span></div>` : ""}
        ${p.employees ? `<div class="row"><span class="k">Mitarbeiter</span><span class="v">${nf(0).format(p.employees)}</span></div>` : ""}
        ${p.target ? `<div class="row"><span class="k">Kursziel Analysten (Ø)</span><span class="v">${num(p.target)} ${c} ${p.close ? `<span class="mut">(${pct((p.target / p.close - 1) * 100, 0)})</span>` : ""}</span></div>` : ""}
        ${p.recommendation && REC[p.recommendation] ? `<div class="row"><span class="k">Analysten-Urteil</span><span class="v">${REC[p.recommendation]} <span class="mut">(Konsens${p.analysts ? ` von ${p.analysts} Analysten` : ""}, Quelle Yahoo Finance)</span></span></div>` : ""}
        ${ratingsRow(p, c)}
        ${p.earnings ? `<div class="row"><span class="k">Nächste Zahlen</span><span class="v">${esc(p.earnings)}</span></div>` : ""}
      </div>
      ${p.summary ? `<p class="reason" style="padding:0">${esc(p.summary)}${p.summary.length >= 600 ? " …" : ""}</p>` : ""}
      ${p.isin ? "" : '<p class="foot-note" style="margin:6px 0 0">ISIN/WKN liefert Yahoo für diesen Wert nicht.</p>'}
    </div>
    <div class="sub" data-peers="${esc(t)}"></div>
    <div class="sub" data-fin="${esc(t)}"><div class="sub-title">Finanzen</div>
      <div class="toolbar" style="margin:10px 0 0"><div class="segmented fin-seg"><button data-per="year" class="on">Jährlich</button><button data-per="quarter">Quartal</button></div></div>
      <div class="fin-body"><div class="skeleton" style="height:140px"></div></div></div>
    <div class="sub" data-tnews="${esc(t)}"><div class="sub-title">News</div><div class="tn-body"><div class="skeleton" style="height:80px"></div></div></div>`;
  wrap.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", () => { navigator.clipboard?.writeText(b.dataset.copy); toast("kopiert"); }));
  hydrateSzenario(wrap.querySelector("[data-szenario]"));
  const fin = wrap.querySelector("[data-fin]");
  fin.querySelector(".fin-seg").addEventListener("click", (e) => {
    const per = e.target.dataset.per; if (!per) return;
    fin.querySelectorAll(".fin-seg button").forEach((b) => b.classList.toggle("on", b.dataset.per === per));
    renderFin(fin, per);
  });
  renderFin(fin, "year");
  renderPeers(wrap.querySelector("[data-peers]"));
  renderTickerNews(wrap.querySelector("[data-tnews]"));
}

async function renderFin(box, per) {
  const body = box.querySelector(".fin-body");
  body.innerHTML = '<div class="skeleton" style="height:140px"></div>';
  let f;
  try { f = await api(`/api/financials?ticker=${encodeURIComponent(box.dataset.fin)}&period=${per}`); }
  catch (e) { body.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (!f.dates?.length) { body.innerHTML = `<div class="empty">${esc(f.unavailable || "Keine Finanzdaten verfügbar (bei Yahoo oft für kleinere deutsche Werte).")}</div>`; return; }
  const c = cur(f.currency);
  const rev = f.rows.find((r) => r.key === "revenue")?.values || [], net = f.rows.find((r) => r.key === "net")?.values || [];
  const max = Math.max(1, ...rev.map((v) => Math.abs(v || 0)), ...net.map((v) => Math.abs(v || 0)));
  const lab = (d) => (per === "year" ? d.slice(0, 4) : `Q${Math.floor((+d.slice(5, 7) - 1) / 3) + 1} ${d.slice(2, 4)}`);
  const bars = f.dates.map((d, i) => `<div class="fb"><div class="fb-bars">
      <i class="r" style="height:${(Math.abs(rev[i] || 0) / max * 100).toFixed(1)}%" title="Umsatz ${big(rev[i], c)}"></i>
      <i class="n ${net[i] < 0 ? "neg" : ""}" style="height:${(Math.abs(net[i] || 0) / max * 100).toFixed(1)}%" title="Nettogewinn ${big(net[i], c)}"></i>
    </div><span>${lab(d)}</span></div>`).join("");
  const fmt = (r, v) => (v == null ? "–" : r.pct ? pct(v, 1) : r.key === "eps" ? num(v) : big(v));
  body.innerHTML = `<div class="fin-chart">${bars}</div>
    <div class="cmp-legend"><span><i style="background:#7fb8ff"></i>Umsatz</span><span><i style="background:var(--green)"></i>Nettogewinn</span></div>
    <div class="scroll-x"><table class="t fin-t"><thead><tr><th></th>${f.dates.map((d) => `<th>${lab(d)}</th>`).join("")}</tr></thead><tbody>
      ${f.rows.map((r) => `<tr><td>${esc(r.label)}</td>${r.values.map((v) => `<td class="${r.pct && v != null ? (v >= 0 ? "pos" : "neg") : ""}">${fmt(r, v)}</td>`).join("")}</tr>`).join("")}
    </tbody></table></div>
    ${f.surprises?.length ? `<p class="reason" style="padding:0">Letzte Zahlen gegen Erwartung: ${f.surprises.slice(0, 4).map((s) =>
      `${esc(s.date)} ${s.surprise_pct != null ? pct(s.surprise_pct, 0) : "–"}`).join(" · ")}</p>` : ""}
    <p class="foot-note" style="margin:6px 0 0">Beträge in ${esc(CUR_NAME[f.currency] || f.currency || "Euro")}, Quelle Yahoo Finance.</p>`;
}

function newsRow(n, showTicker = true) {
  const tag = { depot: status("Depot", "grey"), watch: status("Watchlist", "grey"), signal: status("Signal", "grey") }[n.group] || "";
  const tone = n.strength >= 2 ? (n.direction > 0 ? "var(--green)" : n.direction < 0 ? "var(--red)" : "rgba(255,255,255,.35)") : "rgba(255,255,255,.2)";
  return `<a class="news${n.fresh ? " fresh" : ""}" href="${/^https?:\/\//i.test(n.link || "") ? esc(n.link) : "#"}" target="_blank" rel="noopener noreferrer">
    <span class="dot" style="background:${tone}"></span>
    <div><div class="t">${n.fresh ? '<b class="new-tag">neu</b>' : ""}${esc(n.title)}</div>
      <div class="d">${esc(n.source || "")} · ${when(n.published)}${showTicker && n.ticker ? ` · ${esc(n.name || n.ticker)}` : ""}${n.topic ? ` · ${esc(n.topic)}` : ""}</div></div>
    ${showTicker ? tag : ""}</a>`;
}

async function renderTickerNews(box) {
  const body = box.querySelector(".tn-body");
  try {
    const r = await api(`/api/news?${q(`&ticker=${encodeURIComponent(box.dataset.tnews)}`)}`);
    body.innerHTML = r.items.length ? `<div class="news-list">${r.items.slice(0, 8).map((n) => newsRow(n, false)).join("")}</div>
      ${r.items.length > 8 ? `<button class="pill-btn" style="margin-top:8px" data-more>Alle ${r.items.length} im News-Tab</button>` : ""}`
      : '<div class="empty">Keine Schlagzeilen der letzten Wochen.</div>';
    body.querySelector("[data-more]")?.addEventListener("click", () => { S.news = { ...(S.news || {}), ticker: box.dataset.tnews }; closeSheet(); go("news"); });
  } catch (e) { body.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

/* ---------- News-Tab ---------- */

const NEWS_F = [["alle", "Alle"], ["depot", "Depot"], ["watch", "Watchlist"], ["signal", "Signale"], ["markt", "Markt"]];

async function renderNews() {
  S.news = S.news || { f: "alle", source: "", topic: "", ticker: "" };
  const n = S.news;
  view.innerHTML = `${head("news")}
    <div class="toolbar"><div class="segmented" id="nseg">${NEWS_F.map(([k, l]) => `<button data-f="${k}" class="${n.f === k && !n.ticker ? "on" : ""}">${l}</button>`).join("")}</div>
      <span class="live" id="nlive"></span><button class="pill-btn" id="nref" type="button">Neu laden</button></div>
    <div class="nfilter" id="nfil"></div>
    <div id="nl">${'<div class="skeleton"></div>'.repeat(3)}</div>`;
  $("#nseg").addEventListener("click", (e) => { const f = e.target.dataset.f; if (f) { n.f = f; n.ticker = ""; n.source = ""; n.topic = ""; renderNews(); } });
  $("#nref").addEventListener("click", () => loadNews(true));
  loadNews(false);
}

async function loadNews(force, live = false) {
  const n = S.news, box = $("#nl");
  if (force) box.innerHTML = '<div class="empty"><span class="spin"></span><br><br>Feeds werden geladen …</div>';
  try {
    const extra = `&f=${n.f}${n.ticker ? "&ticker=" + encodeURIComponent(n.ticker) : ""}${n.source ? "&source=" + encodeURIComponent(n.source) : ""}${n.topic ? "&topic=" + encodeURIComponent(n.topic) : ""}`;
    const key = extra;
    const r = await api(`/api/news?${q(extra + (live ? "&refresh=0" : ""))}`);
    if (S.tab !== "news" || !$("#nl")) return;
    // neu = seit dem letzten Anzeigen dieses Filters hinzugekommen
    const prev = S.newsSeen?.key === key ? S.newsSeen.ids : null;
    if (live && prev && r.items.every((x) => prev.has(x.id))) { liveStamp(); return; }
    r.items.forEach((x) => { x.fresh = prev ? !prev.has(x.id) : false; });
    S.newsSeen = { key, ids: new Set([...(prev || []), ...r.items.map((x) => x.id)]) };
    const chip = (kind, val, label, on) => `<button class="fchip ${on ? "on" : ""}" data-${kind}="${esc(val)}">${esc(label)}</button>`;
    ($("#nfil") || {}).innerHTML = (n.ticker ? chip("ticker", "", `${n.ticker} ✕`, true) : "") +
      (n.source ? chip("source", "", `${n.source} ✕`, true) : r.sources.map((s) => chip("source", s, s, false)).join("")) +   // chip() escapt
      (n.topic ? chip("topic", "", `${n.topic} ✕`, true) : r.topics.map((t) => chip("topic", t, t, false)).join(""));   // chip() escapt
    $("#nfil").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
      for (const k of ["ticker", "source", "topic"]) if (k in b.dataset) n[k] = b.dataset[k];
      renderNews();
    }));
    const y = window.scrollY, h0 = box.offsetHeight;
    box.innerHTML = r.items.length ? `<article class="card">${kopf("Schlagzeilen", "Zu deinen Werten und zum Markt, antippen öffnet den Artikel beim Verlag")}<div class="news-list">${r.items.map((x) => newsRow(x, !n.ticker)).join("")}</div></article>`
      : `<article class="card"><div class="empty">Keine Schlagzeilen für diesen Filter.${{ depot: "<br>Hier erscheinen Meldungen zu deinen Positionen.", watch: "<br>Hier erscheinen Meldungen zu deiner Watchlist.", signal: "<br>Hier erscheinen Meldungen zu aktuellen Signalen." }[n.f] || ""}</div></article>`;
    if (r.errors?.length) box.insertAdjacentHTML("beforeend", `<p class="foot-note">${r.errors.length} ${r.errors.length === 1 ? "Quelle ist" : "Quellen sind"} gerade nicht erreichbar.</p>`);
    if (live && y > 120) window.scrollTo(0, y + box.offsetHeight - h0);   // beim Lesen nicht springen
    liveStamp();
    box.insertAdjacentHTML("beforeend", '<p class="foot-note">Quellen: Google News (u. a. Reuters, Bloomberg, CNN, Handelsblatt), Yahoo Finance, CNBC, MarketWatch, Tagesschau. Nur Überschriften. Der Punkt davor (grün, rot) ist eine grobe Stichwort-Auswertung.</p>');
  } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

function liveStamp() {
  const el = $("#nlive"); if (!el) return;
  el.innerHTML = `<i class="live-dot"></i>Live · Stand ${new Date().toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}`;
}

/* ---------- Sparpläne ---------- */

const RHY = [["monatlich", "monatlich"], ["zweiwoechentlich", "alle 2 Wochen"], ["woechentlich", "wöchentlich"], ["vierteljaehrlich", "vierteljährlich"]];

async function loadPlans() {
  const box = $("#plans"); if (!box) return;
  let r, etfs;
  try { [r, etfs] = await Promise.all([api(`/api/plans?${q()}`), api("/api/etfs")]); }
  catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const pr = r.projection;
  const tag = (p) => (p.rhythm === "monatlich" || p.rhythm === "vierteljaehrlich" ? ` am ${p.day}.` : "");
  const weg = (p) => `<button class="link-btn" data-pdel="${p.id}" type="button">Löschen</button>`;
  const liste = r.plans.length ? `<article class="card">${kopf("Deine Sparpläne", `${eur(r.monthly)} im Monat`)}
      <div class="facts">${fact("Wert", eur(r.value))}${fact("Eingezahlt", eur(r.paid))}${fact("Gewinn", r.gain_pct != null ? pct(r.gain_pct) : "–", vz(r.gain_pct))}</div>
      ${r.plans.map((p) => `<div class="li oben"><span>${nameCell(esc(p.name), `${eur(p.amount)} ${esc(p.rhythm_label)}${tag(p)}${p.next ? `, nächste Ausführung ${tagDe(p.next)}` : ""}<br>${p.executions} ${p.executions === 1 ? "Ausführung" : "Ausführungen"}, ${eur(p.paid)} eingezahlt · ${weg(p)}`)}</span>
        <span class="r">${eur(p.value)}<small class="ns ${vz(p.gain_pct)}">${p.gain_pct != null ? pct(p.gain_pct) : ""}</small></span></div>`).join("")}
      <p class="foot-note">${esc(r.note)}</p></article>`
    : `<article class="card">${kopf("Deine Sparpläne")}<div class="empty">Noch kein Sparplan eingetragen.</div></article>`;
  const form = `<article class="card">${kopf("Sparplan anlegen", "Erst beim Broker einrichten, dann hier zum Mitverfolgen eintragen")}
      <div class="form">
        <div class="field full"><label for="sp-etf">ETF</label><select id="sp-etf">${etfs.map((e) => `<option value="${esc(e.ticker)}">${esc(e.name)}, Kosten ${num(e.ter, 2)} % im Jahr</option>`).join("")}<option value="">anderer ETF …</option></select></div>
        <div class="field full" id="sp-own" hidden><label for="sp-tk">Kürzel bei Yahoo Finance, z. B. EUNL.DE</label><input id="sp-tk" autocapitalize="characters"></div>
        <div class="field"><label for="sp-amt">Betrag (€)</label><input id="sp-amt" inputmode="decimal" placeholder="50"></div>
        <div class="field"><label for="sp-rh">Rhythmus</label><select id="sp-rh">${RHY.map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}</select></div>
        <div class="field"><label for="sp-start">Erste Ausführung</label><input id="sp-start" type="date" value="${new Date().toISOString().slice(0, 10)}"></div>
        <div class="field"><label for="sp-day">Tag im Monat</label><select id="sp-day">${Array.from({ length: 28 }, (_, i) => `<option ${i === 1 ? "selected" : ""}>${i + 1}</option>`).join("")}</select></div>
      </div>
      <div class="btn-row"><button class="btn" id="sp-go">Sparplan speichern</button></div>
      <p class="foot-note">Wähle denselben Tag wie beim Broker. Fällt er auf ein Wochenende oder einen Feiertag, rechnet die App mit dem nächsten Handelstag. Bei wöchentlich und alle 2 Wochen zählt der Wochentag der ersten Ausführung.</p>
    </article>`;
  box.innerHTML = `${cols(liste, form, true)}
    ${pr ? `<article class="card">${kopf("Hochrechnung über 10 Jahre", `${eur(r.monthly)} im Monat bei angenommenen 6,5 % im Jahr nach Steuern`)}
      <div class="proj" id="proj"></div>
      <div class="cmp-legend dots"><span><i style="background:${C_CORE}"></i>In der Mitte ${eur(pr.p50.at(-1))}</span><span><i style="background:rgba(255,255,255,.4)"></i>Eingezahlt, gestrichelt ${eur(pr.paid.at(-1))}</span></div>
      <p class="foot-note">8 von 10 simulierten Verläufen landen zwischen ${eur(pr.p10.at(-1))} und ${eur(pr.p90.at(-1))} (graue Fläche). Die Schwankung ist die eines Welt-Aktien-ETF. Keine Garantie, echte Märkte können auch außerhalb liegen.</p>
      <p class="foot-note">Steuer: Für thesaurierende ETFs fällt jedes Jahr im Januar die Vorabpauschale an (Basiszins ${num(r.basiszins_pct, 2)} %). Bei deinem heutigen Wert sind das grob ${eur(r.vorabpauschale_taxable)} steuerpflichtig, meist durch den Freibetrag gedeckt. Grobe Schätzung, keine Steuerberatung.</p>
    </article>` : ""}`;
  const etf = $("#sp-etf"), rh = $("#sp-rh");
  etf.addEventListener("change", () => { $("#sp-own").hidden = !!etf.value; });
  const dayVis = () => { $("#sp-day").parentElement.hidden = !["monatlich", "vierteljaehrlich"].includes(rh.value); };
  rh.addEventListener("change", dayVis); dayVis();
  $("#sp-go").addEventListener("click", async () => {
    const b = $("#sp-go"); b.disabled = true;
    try {
      const tk = etf.value || $("#sp-tk").value.trim().toUpperCase();
      await api("/api/plan/add", { body: { profil: S.profile, ticker: tk, amount: parseEur($("#sp-amt").value), rhythm: rh.value,
        start: $("#sp-start").value, day: rh.value === "monatlich" || rh.value === "vierteljaehrlich" ? +$("#sp-day").value : null } });
      toast("Sparplan gespeichert"); loadPlans();
    } catch (e) { toast(e.message); b.disabled = false; }
  });
  box.querySelectorAll("[data-pdel]").forEach((b) => b.addEventListener("click", async () => {
    if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Wirklich löschen?"; return; }   // zweiter Klick bestätigt
    try { await api("/api/plan/remove", { body: { profil: S.profile, id: b.dataset.pdel } }); toast("Sparplan gelöscht"); loadPlans(); }
    catch (e) { toast(e.message); }
  }));
  if (pr) drawLines($("#proj"), jahreLbl(pr.years), [{ v: pr.paid, c: "rgba(255,255,255,.4)", dash: true }, { v: pr.p50, c: C_CORE }], { band: [pr.p10, pr.p90] });
}
const jahreLbl = (years) => years.map((v) => (v ? `${v} ${v === 1 ? "Jahr" : "Jahre"}` : "heute"));

/* ---------- Kern und Screener ---------- */
/* ---------- Rechner: Immobilie gegen ETF-Sparplan (Finanz-Kern, nur Rechnung, keine Empfehlung) ----------
   Alle Werte gibst du selbst ein und sie bleiben im Browser (localStorage fs.rechner). Der Server rechnet
   (/api/rechner/*). Prozentfelder in Prozent, Beträge in Euro. */
const LAENDER = [["BW", "Baden-Württemberg"], ["BY", "Bayern"], ["BE", "Berlin"], ["BB", "Brandenburg"], ["HB", "Bremen"], ["HH", "Hamburg"], ["HE", "Hessen"], ["MV", "Mecklenburg-Vorpommern"], ["NI", "Niedersachsen"], ["NW", "Nordrhein-Westfalen"], ["RP", "Rheinland-Pfalz"], ["SL", "Saarland"], ["SN", "Sachsen"], ["ST", "Sachsen-Anhalt"], ["SH", "Schleswig-Holstein"], ["TH", "Thüringen"]];
const IMMO_MODI = [["kaufmiete", "Kaufen oder mieten"], ["vermietung", "Vermieten"]];
const RECHNER = {
  immobilie_kaufmiete: {
    modus: "kaufmiete",
    pfad: "/api/rechner/kaufen-mieten", a: "Kaufen", b: "Mieten", ak: "kaufen", bk: "mieten",
    felder: [
      ["kaufpreis", "Kaufpreis (€)", 400000], ["eigenkapital", "Eigenkapital (€)", 100000],
      ["zins", "Sollzins (% p. a.)", 3.6], ["tilgung", "Anfängliche Tilgung (% p. a.)", 2],
      ["miete", "Kaltmiete der Vergleichswohnung (€/Monat)", 1300], ["land", "Bundesland", "NW"],
      ["makler", "Makler, Käuferanteil (%)", 3.57], ["notar_grundbuch", "Notar und Grundbuch (%)", 2],
      ["wertsteigerung", "Wertsteigerung der Wohnung (% p. a.)", 2], ["mietsteigerung", "Mietsteigerung (% p. a.)", 2],
      ["instandhaltung", "Instandhaltung (% vom Wert p. a.)", 1], ["hausgeld_nicht_umlegbar", "Nicht umlegbares Hausgeld (€/Monat)", 0],
      ["etf_rendite", "ETF-Rendite (% p. a.)", 6], ["jahre", "Zeitraum (Jahre)", 20],
      ["bindung_jahre", "Zinsbindung (Jahre, leer = keine)", 10], ["anschlusszins", "Zins danach (%, leer = wie Sollzins)", ""],
    ],
  },
  immobilie_vermietung: {
    modus: "vermietung",
    pfad: "/api/rechner/vermietung", a: "Vermietung", b: "ETF-Sparplan", ak: "immobilie", bk: "etf",
    felder: [
      ["kaufpreis", "Kaufpreis (€)", 300000], ["eigenkapital", "Eigenkapital (€)", 80000],
      ["zins", "Sollzins (% p. a.)", 3.6], ["tilgung", "Anfängliche Tilgung (% p. a.)", 2],
      ["kaltmiete", "Kaltmiete (€/Monat)", 1100], ["land", "Bundesland", "NW"],
      ["makler", "Makler, Käuferanteil (%)", 3.57], ["notar_grundbuch", "Notar und Grundbuch (%)", 2],
      ["wertsteigerung", "Wertsteigerung (% p. a.)", 2], ["mietsteigerung", "Mietsteigerung (% p. a.)", 2],
      ["leerstand", "Leerstand (% der Miete)", 3], ["instandhaltung", "Instandhaltung (% vom Wert p. a.)", 1],
      ["nicht_umlegbar", "Nicht umlegbare Kosten (€/Monat)", 0], ["afa_satz", "AfA (% p. a., Standard 2)", 2],
      ["gebaeudeanteil", "Gebäudeanteil am Kaufpreis (%)", 80], ["grenzsteuersatz", "Dein Grenzsteuersatz (%)", 35],
      ["etf_rendite", "ETF-Rendite (% p. a.)", 6], ["jahre", "Zeitraum (Jahre)", 20],
      ["bindung_jahre", "Zinsbindung (Jahre, leer = keine)", 10], ["anschlusszins", "Zins danach (%, leer = wie Sollzins)", ""],
    ],
  },
};
const ZIEL_MODI = [["rate", "Sparrate gesucht"], ["dauer", "Dauer gesucht"]];
const KREDIT_MODI = [["sondertilgung", "Sondertilgung"], ["umschuldung", "Umschuldung"], ["ratenkredit", "Ratenkredit"]];
RECHNER.kredit_sondertilgung = { modus: "sondertilgung", pfad: "/api/rechner/kredit?modus=sondertilgung", felder: [
  ["darlehen", "Darlehen (€)", 300000], ["zins", "Sollzins (% p. a.)", 3.6], ["tilgung", "Anfängliche Tilgung (% p. a.)", 2],
  ["sonder_pa", "Sondertilgung pro Jahr (€)", 5000]] };
RECHNER.kredit_umschuldung = { modus: "umschuldung", pfad: "/api/rechner/kredit?modus=umschuldung", felder: [
  ["restschuld", "Restschuld (€)", 200000], ["zins_alt", "Alter Zins (% p. a.)", 5], ["rate", "Monatsrate (€)", 1500],
  ["zins_neu", "Neuer Zins (% p. a.)", 3.5], ["kosten", "Vorfälligkeitsentschädigung und Gebühren (€)", 4000]] };
RECHNER.kredit_ratenkredit = { modus: "ratenkredit", pfad: "/api/rechner/kredit?modus=ratenkredit", felder: [
  ["betrag", "Anschaffung (€)", 10000], ["kredit_zins", "Kreditzins effektiv (% p. a.)", 6], ["jahre", "Laufzeit (Jahre)", 3],
  ["etf_wert", "Dein ETF-Wert jetzt (€)", 30000], ["etf_kosten", "Davon eingezahlt (€)", 20000], ["etf_rendite", "ETF-Rendite (% p. a.)", 6]] };
RECHNER.ziel_rate = { modus: "rate", pfad: "/api/rechner/ziel?modus=rate", felder: [
  ["ziel", "Zielvermögen (€, in heutiger Kaufkraft)", 100000], ["start", "Startkapital (€)", 0], ["jahre", "In wie vielen Jahren", 15],
  ["rendite", "ETF-Rendite (% p. a.)", 6], ["inflation", "Inflation (% p. a.)", 2], ["dynamik", "Sparrate steigt pro Jahr um (%)", 0]] };
RECHNER.ziel_dauer = { modus: "dauer", pfad: "/api/rechner/ziel?modus=dauer", felder: [
  ["ziel", "Zielvermögen (€, in heutiger Kaufkraft)", 100000], ["start", "Startkapital (€)", 0], ["rate", "Sparrate (€/Monat)", 300],
  ["rendite", "ETF-Rendite (% p. a.)", 6], ["inflation", "Inflation (% p. a.)", 2], ["dynamik", "Sparrate steigt pro Jahr um (%)", 0]] };
RECHNER.budget = { pfad: "/api/rechner/budget", felder: [
  ["netto", "Nettoeinkommen (€/Monat)", 2800], ["sonstige_einnahmen", "Sonstige Einnahmen (€/Monat)", 0],
  ["wohnen", "Wohnen inkl. Nebenkosten (€)", 900], ["lebensmittel", "Lebensmittel (€)", 350], ["mobilitaet", "Mobilität (€)", 150],
  ["versicherungen", "Versicherungen (€)", 100], ["schuldenraten", "Raten für Kredite (€)", 0], ["freizeit", "Freizeit und Ausgehen (€)", 250],
  ["abos", "Abos und Mitgliedschaften (€)", 50], ["sonstiges", "Sonstiges (€)", 100], ["sparrate", "Das sparst du schon (€/Monat)", 300],
  ["rendite", "ETF-Rendite (% p. a.)", 6], ["darlehen", "Offener Kredit für den Vergleich (€, leer = keiner)", ""],
  ["zins", "Kreditzins (% p. a.)", 4], ["tilgung", "Anfängliche Tilgung (% p. a.)", 2]] };
const VORSORGE_MODI = [["luecke", "Rentenlücke"], ["vergleich", "Produkte vergleichen"]];
RECHNER.vorsorge_luecke = { modus: "luecke", pfad: "/api/rechner/vorsorge?modus=luecke", felder: [
  ["alter", "Dein Alter", 30], ["rentenalter", "Rentenalter", 67], ["wunsch_netto", "Gewünschtes Netto im Alter (€/Monat, heutige Kaufkraft)", 2500],
  ["gesetzliche_rente", "Gesetzliche Rente brutto laut Renteninformation (€/Monat, heutige Kaufkraft)", 1500],
  ["abzug", "Abzüge auf die gesetzliche Rente (Steuer, Kranken- und Pflegeversicherung, %)", 15],
  ["inflation", "Inflation (% p. a.)", 2], ["rendite", "ETF-Rendite bis zur Rente (% p. a.)", 6],
  ["rendite_auszahlung", "Rendite in der Auszahlung (% p. a.)", 3], ["auszahlung_jahre", "Auszahlung über (Jahre)", 25],
  ["start", "Schon vorhandenes Kapital (€)", 0], ["dynamik", "Sparrate steigt pro Jahr um (%)", 0]] };
RECHNER.vorsorge_vergleich = { modus: "vergleich", pfad: "/api/rechner/vorsorge?modus=vergleich", felder: [
  ["aufwand", "Dein Netto-Aufwand (€/Monat, nach Steuer- und Sozialvorteil)", 300], ["jahre", "Jahre bis zur Rente", 30],
  ["rendite", "Rendite vor Kosten (% p. a.)", 6], ["t_jetzt", "Grenzsteuersatz jetzt (%)", 35], ["t_alter", "Steuersatz auf Rente im Alter (%)", 25],
  ["sv_satz", "Sozialabgaben auf Gehalt (%)", 20], ["kv_pv", "Kranken- und Pflegeabgabe auf bAV-Rente (%)", 18],
  ["kosten_etf", "Kosten ETF (% p. a.)", 0.2], ["kosten_av", "Kosten Altersvorsorgedepot (% p. a.)", 1], ["kosten_bav", "Kosten bAV (% p. a.)", 1],
  ["kosten_rurup", "Kosten Basisrente (% p. a.)", 1.2], ["rendite_auszahlung", "Rendite in der Auszahlung (% p. a.)", 3],
  ["auszahlung_jahre", "Auszahlung über (Jahre)", 20], ["inflation", "Inflation (% p. a.)", 2], ["kirchensteuer", "Kirchensteuer (0, 8 oder 9 %)", 0]] };
const ABSICHERUNG_MODI = [["notgroschen", "Notgroschen"], ["ausfall", "Einkommensausfall"], ["todesfall", "Todesfall"]];
RECHNER.absicherung_notgroschen = { modus: "notgroschen", pfad: "/api/rechner/absicherung?modus=notgroschen", felder: [
  ["fixkosten", "Fixkosten (€/Monat: Wohnen, Essen, Versicherungen, Raten)", 1800], ["monate", "Gewünschte Monate Rücklage", 3],
  ["vorhanden", "Schon vorhandene Rücklage (€)", 1000], ["sparrate", "Du legst dafür zurück (€/Monat)", 200], ["zins", "Zins auf das Tagesgeld (% p. a.)", 2]] };
RECHNER.absicherung_ausfall = { modus: "ausfall", pfad: "/api/rechner/absicherung?modus=ausfall", felder: [
  ["netto", "Nettoeinkommen (€/Monat)", 2800], ["bedarf_pct", "Davon willst du mindestens halten (%)", 100], ["fixkosten", "Deine Fixkosten (€/Monat)", 1800],
  ["leistung", "Schon abgesicherte Leistung (€/Monat, z. B. aus Verträgen)", 0], ["rente_sonst", "Staatliche Erwerbsminderungsrente (€/Monat, aus Renteninformation)", 0],
  ["ruecklage", "Vorhandene Rücklage (€)", 3000]] };
RECHNER.absicherung_todesfall = { modus: "todesfall", pfad: "/api/rechner/absicherung?modus=todesfall", felder: [
  ["bedarf", "Monatlicher Bedarf der Hinterbliebenen (€)", 2500], ["jahre", "Für wie viele Jahre", 10], ["einkommen_hinterbliebene", "Eigenes Einkommen der Hinterbliebenen (€/Monat)", 1500],
  ["schulden", "Offene Schulden (€)", 0], ["vermoegen", "Vorhandenes Vermögen (€)", 0], ["leistungen", "Schon abgesicherte Leistungen (€)", 0], ["rendite", "Rendite beim Aufzehren (% p. a.)", 3]] };
const dauer = (m) => `${Math.floor(m / 12)} ${Math.floor(m / 12) === 1 ? "Jahr" : "Jahre"}${m % 12 ? ` ${m % 12} ${m % 12 === 1 ? "Monat" : "Monate"}` : ""}`;
function rechnerWerte(page) {
  let saved = {};
  try { saved = (JSON.parse(localStorage.getItem("fs.rechner") || "{}") || {})[page] || {}; } catch (e) {}
  return saved;
}
function rechnerSpeichern(page, vals) {
  try {
    const all = JSON.parse(localStorage.getItem("fs.rechner") || "{}") || {};
    all[page] = vals;
    localStorage.setItem("fs.rechner", JSON.stringify(all));
  } catch (e) {}
}
async function renderRechner() {
  const page = S.tab;
  const modiListe = page === "kredit" ? KREDIT_MODI : page === "ziel" ? ZIEL_MODI : page === "immobilie" ? IMMO_MODI : page === "vorsorge" ? VORSORGE_MODI : page === "absicherung" ? ABSICHERUNG_MODI : null;
  const modus = modiListe ? (rechnerWerte(page).modus || modiListe[0][0]) : null;
  const key = modus ? `${page}_${modus}` : page, cfg = RECHNER[key], saved = rechnerWerte(key);
  const feld = ([k, label, def]) => {
    const v = saved[k] ?? def;
    return k === "land"
      ? `<div class="field"><label for="r-${k}">${esc(label)}</label><select id="r-${k}" data-k="${k}">${LAENDER.map(([c, n]) => `<option value="${c}" ${c === v ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></div>`
      : `<div class="field"><label for="r-${k}">${esc(label)}</label><input id="r-${k}" data-k="${k}" inputmode="decimal" value="${esc(typeof v === "number" ? deIn(v, Number.isInteger(v) ? 0 : 2).replace(/,00$/, "") : v)}"></div>`;
  };
  const modi = modus ? `<div class="toolbar"><div class="segmented" id="r-modus">${modiListe.map(([k, l]) => `<button data-modus="${k}" class="${k === modus ? "on" : ""}">${l}</button>`).join("")}</div></div>` : "";
  view.innerHTML = `${head(page)}${modi}
    <div class="cols rechner"><div class="col"><article class="card">${kopf("Deine Annahmen", "Alles ist frei gewählt. Die Werte bleiben nur in diesem Browser.")}
      <div class="form" id="r-form">${cfg.felder.map(feld).join("")}</div>
      <div class="btn-row r-jump"><button class="btn ghost" type="button" id="r-jump">Zum Ergebnis</button></div></article></div>
    <div class="col" id="r-out"></div></div>`;
  $("#r-jump").addEventListener("click", () => $("#r-out").scrollIntoView({ behavior: "smooth", block: "start" }));
  let timer = null, seq = 0;
  const euro = new Set(cfg.felder.filter(([, label]) => label.includes("€")).map(([k]) => k));
  const lies = () => {
    const vals = {}, query = [];
    $$("#r-form [data-k]").forEach((el) => {
      const k = el.dataset.k, raw = el.value.trim();
      vals[k] = raw;
      if (raw === "") return;
      const n = k === "land" ? raw : euro.has(k) ? parseEur(raw) : parseDe(raw);
      if (k !== "land" && Number.isNaN(n)) return;
      query.push(`${k}=${encodeURIComponent(n)}`);
    });
    return { vals, query: query.join("&") };
  };
  const rechne = async () => {
    const mine = ++seq, { vals, query } = lies();
    rechnerSpeichern(key, vals);
    const out = $("#r-out");
    try {
      const r = await api(`${cfg.pfad}${cfg.pfad.includes("?") ? "&" : "?"}${query}`);
      if (mine !== seq || !out) return;
      out.innerHTML = rechnerErgebnis(page, cfg, r);
    } catch (e) {
      if (mine === seq && out) out.innerHTML = `<article class="card"><div class="warn-line">${esc(e.message)}</div></article>`;
    }
  };
  $$(".subnav button.on, #r-modus button.on").forEach((b) => b.scrollIntoView({ inline: "center", block: "nearest" }));
  if (modus) $("#r-modus").addEventListener("click", (e) => {
    const b = e.target.closest("[data-modus]");
    if (b) { rechnerSpeichern(page, { modus: b.dataset.modus }); renderRechner(); }
  });
  $("#r-form").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(rechne, 350); });
  rechne();
}
// Bausteine der Ergebnisse: Karte mit Titel, Zeilen Name/Wert, Tabelle
const rZeilen = (items) => `<div class="rows fest">${items.map(([k, v]) => `<div class="row"><span class="k">${esc(k)}</span><span class="v">${v}</span></div>`).join("")}</div>`;
const rKarte = (titel, sub, body) => `<article class="card">${kopf(esc(titel), esc(sub || ""))}${body}</article>`;
const rTabelle = (kopfzeile, zeilen) => `<div class="weit"><table class="t lead rechner-t"><thead><tr>${kopfzeile.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${
  zeilen.map((z) => `<tr>${z.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const rFuss = (r) => `<p class="foot-note">${esc(r.haftung)}</p>`;
const nachJahren = (n) => `${n} ${n === 1 ? "Jahr" : "Jahren"}`;
const schwelle = (v) => (v == null ? "nicht zwischen 0 und 30 %" : `${num(v)} % im Jahr`);
function zielErgebnis(page, cfg, r) {
  const niedriger = "Wenn die Rendite niedriger ausfällt";
  if (cfg.modus === "rate") return rKarte(`${eur(r.rate)} im Monat`, `Anfangsrate, um in ${nachJahren(r.jahre)} ${eur(r.ziel)} in heutiger Kaufkraft zu haben`,
      rZeilen([["Ziel in dann nötigem Geldwert", eur(r.ziel_nominal)], ["Davon eingezahlt", eur(r.eingezahlt)], ["Davon Ertrag nach Steuern", eur(r.ertrag)]]))
    + rKarte(niedriger, "", rTabelle(["Rendite", "Sparrate", "Eingezahlt"], r.szenarien.map((x) => [`${num(x.rendite_pct)} %`, eur(x.rate), eur(x.eingezahlt)]))) + rFuss(r);
  return rKarte(r.monate == null ? "In 60 Jahren nicht erreicht" : dauer(r.monate), `Bis ${eur(r.ziel)} in heutiger Kaufkraft bei ${eur(r.rate)} im Monat`,
      r.monate == null ? `<p class="reason">Mit dieser Rate und Rendite wächst das Vermögen langsamer als das Ziel durch die Inflation.</p>` : rZeilen([["Davon eingezahlt", eur(r.eingezahlt)]]))
    + rKarte(niedriger, "", rTabelle(["Rendite", "Dauer", "Eingezahlt"], r.szenarien.map((x) => [`${num(x.rendite_pct)} %`, x.monate == null ? "nie" : dauer(x.monate), x.eingezahlt == null ? "–" : eur(x.eingezahlt)]))) + rFuss(r);
}
function budgetErgebnis(page, cfg, r) {
  const a = r.anteile_pct, f = r.faustregel_pct, anteil = (v) => `${num(v, 1)} %`;
  let out = rKarte(r.frei >= 0 ? `${eur(r.frei)} bleiben frei` : `${eur(-r.frei)} fehlen im Monat`, "Einnahmen minus Ausgaben minus dein Sparen",
    rZeilen([["Einnahmen", eur(r.einnahmen)], ["Ausgaben", eur(r.ausgaben)], ["Du sparst jetzt", eur(r.sparrate)],
      ["Sparquote jetzt", anteil(r.sparquote_pct)], ["Sparquote mit dem freien Betrag", anteil(r.moegliche_sparquote_pct)]]));
  out += rKarte("Verteilung deiner Einnahmen", "Die Faustregel 50/30/20 zum Vergleichen, kein Maßstab für dich",
    rTabelle(["Bereich", "Bei dir", "Faustregel"], [["Notwendiges", anteil(a.notwendig), `${f.notwendig} %`], ["Wünsche", anteil(a.wuensche), `${f.wuensche} %`],
      ["Sparen", anteil(a.sparen), `${f.sparen} %`], ["Frei", anteil(a.frei), "–"]]));
  if (r.freier_betrag_etf.length) out += rKarte("Wenn der freie Betrag in den ETF geht", "Jeden Monat gespart, Wert nach Steuern bei der angenommenen Rendite",
    rTabelle(["Nach", "Eingezahlt", "Wert nach Steuern"], r.freier_betrag_etf.map((x) => [nachJahren(x.jahre), eur(x.eingezahlt), eur(x.wert)])));
  if (r.tilgung_oder_etf) {
    const t = r.tilgung_oder_etf, vorn = t.unterschied >= 0;
    out += rKarte(vorn ? "Freier Betrag: Sondertilgung liegt vorn" : "Freier Betrag: ETF liegt vorn", `${eur(Math.abs(t.unterschied))} mehr Vermögen nach Steuern, gerechnet über ${dauer(t.horizont_monate)}, die Laufzeit ohne Sondertilgung`,
      rZeilen([["Freier Betrag in den ETF", eur(t.etf)], ["Freier Betrag als Sondertilgung", eur(t.tilgung)],
        ["Schuldenfrei mit Tilgung nach", dauer(t.monate_schuldenfrei_mit)], ["Gleichstand bei ETF-Rendite", schwelle(t.etf_rendite_schwelle)]]));
  }
  return out + rFuss(r);
}
function vorsorgeErgebnis(page, cfg, r) {
  if (cfg.modus === "luecke") return rKarte(r.luecke_heute > 0 ? `${eur(r.luecke_heute)} im Monat fehlen` : "Keine Lücke", `In ${nachJahren(r.jahre_bis_rente)}, gerechnet in heutiger Kaufkraft`,
      rZeilen([["Gesetzliche Rente netto", eur(r.gesetzlich_netto_heute)], ["Deckung des Wunsches", `${num(r.deckung_pct, 0)} %`],
        ["Lücke in dann nötigem Geldwert", eur(r.luecke_nominal)], ["Nötiges Kapital in heutiger Kaufkraft", eur(r.kapital_heute)],
        ["Nötiges Kapital in dann nötigem Geldwert", eur(r.kapital_nominal)], ["Dafür anfängliche Sparrate", `${eur(r.sparrate)} im Monat`]])) + rFuss(r);
  const namen = ["ETF", "Altersvorsorgedepot", "Betriebsrente (bAV)", "Basisrente"], keys = ["etf", "altersvorsorgedepot", "bav", "basisrente"];
  return rKarte("Netto-Rente je Produkt", `Gleicher Netto-Aufwand, Rente im Monat nach Abzügen, Rentenbeginn ${r.rentenbeginn_jahr}`,
      rTabelle(["Produkt", "Heutige Kaufkraft", "Dann ausgezahlt"], r.produkte.map((x, i) => [nameCell(namen[i], `${eur(x.beitrag)} Beitrag im Monat<br>${eur(x.kapital)} Kapital`), eur(x.rente_netto_heute), eur(x.rente_netto)])))
    + rKarte("Wenn der Steuersatz im Alter anders ausfällt", "Netto-Rente im Monat in heutiger Kaufkraft",
      rTabelle(["Steuersatz", ...r.szenarien.map((s) => `${num(s.t_alter_pct, 0)} %`)], keys.map((k, i) => [namen[i], ...r.szenarien.map((s) => eur(s.netto_heute[k]))])))
    + `<p class="foot-note">Annahmen: Regeln Stand 12/2026. Altersvorsorgedepot mit Zulage (50 Cent je Euro bis 360 Euro, 25 Cent bis 1.800 Euro) und Sonderausgabenabzug bis 2.100 Euro; bAV steuerfrei bis 8 %, sozialabgabenfrei bis 4 % der Beitragsbemessungsgrenze, volle Kranken- und Pflegeabgabe auf die Rente; Basisrente mit Besteuerungsanteil des Rentenbeginns. Nicht gerechnet: Kinderzulage, Lebenserwartung, Freibeträge im Alter, Garantien, Vertragsabschlusskosten.</p>` + rFuss(r);
}
function absicherungErgebnis(page, cfg, r) {
  if (cfg.modus === "notgroschen") return rKarte(r.fehlt > 0 ? `${eur(r.fehlt)} fehlen noch` : "Rücklage erreicht", `Ziel ${eur(r.soll)}, vorhanden ${eur(r.vorhanden)}`,
      rZeilen([["Reichweite jetzt", `${num(r.reichweite_monate, 1)} Monate`],
        ["Zeit bis zum Ziel", r.monate_bis_ziel == null ? "mit diesen Angaben nie" : r.monate_bis_ziel === 0 ? "schon erreicht" : dauer(r.monate_bis_ziel)]])) + rFuss(r);
  if (cfg.modus === "ausfall") return rKarte(r.luecke > 0 ? `${eur(r.luecke)} im Monat fehlen` : "Bedarf gedeckt", "Bei dauerhaftem Wegfall des Einkommens",
      rZeilen([["Monatlicher Bedarf", eur(r.bedarf)], ["Abgesichert", eur(r.abgesichert)], ["Deckung", `${num(r.deckung_pct, 0)} %`],
        ["Rücklage reicht für", r.monate_aus_ruecklage == null ? "–" : `${num(r.monate_aus_ruecklage, 1)} Monate`]])) + rFuss(r);
  return rKarte(r.fehlt > 0 ? `${eur(r.fehlt)} fehlen` : "Bedarf gedeckt", "Kapital für die Hinterbliebenen, über den gewählten Zeitraum aufgezehrt",
      rZeilen([["Fehlbetrag im Monat", eur(r.luecke_monat)], ["Kapital dafür", eur(r.kapital_bedarf)], ["Schulden", eur(r.schulden)],
        ["Gesamtbedarf", eur(r.gesamt)], ["Schon vorhanden", eur(r.vorhanden)]])) + rFuss(r);
}
function kreditErgebnis(page, cfg, r) {
  if (cfg.modus === "sondertilgung") return rKarte(`${eur(r.zinsersparnis)} weniger Zinsen`, `Mit Sondertilgung ${dauer(r.monate_kuerzer)} früher schuldenfrei, bei gleicher Rate von ${eur(r.rate)}`,
      rTabelle(["Vergleich", "Ohne", "Mit Sondertilgung"], [["Laufzeit", dauer(r.ohne.monate), dauer(r.mit.monate)], ["Zinsen", eur(r.ohne.zinsen), eur(r.mit.zinsen)], ["Zusätzlich gezahlt", "–", eur(r.eingesetzt)]]))
    + rKarte("Restschuld", "", rTabelle(["Nach", "Ohne", "Mit Sondertilgung"],
      r.restschuld_ohne.map((p) => [nachJahren(p.jahr), eur(p.wert), eur((r.restschuld_mit.find((x) => x.jahr === p.jahr) || { wert: 0 }).wert)]))) + rFuss(r);
  if (cfg.modus === "umschuldung") return rKarte(r.ersparnis >= 0 ? `Wechsel spart ${eur(r.ersparnis)}` : `Wechsel kostet ${eur(-r.ersparnis)} mehr, als er spart`, "Gleiche Monatsrate, Kosten eingerechnet",
      rZeilen([["Zinsen weiter so", eur(r.alt.zinsen)], ["Zinsen nach dem Wechsel", eur(r.neu.zinsen)], ["Einmalige Kosten", eur(r.kosten)],
        ["Schuldenfrei früher", dauer(Math.max(r.monate_kuerzer, 0))], ["Kosten wieder eingespielt", r.gewinnschwelle_monate ? `nach ${dauer(r.gewinnschwelle_monate)}` : "nie"]])) + rFuss(r);
  return rKarte(r.unterschied >= 0 ? "Kredit liegt vorn" : "Bar aus dem ETF liegt vorn", `${eur(Math.abs(r.unterschied))} mehr Vermögen nach Steuern am Ende der Laufzeit`,
      rZeilen([["Mit Ratenkredit, ETF bleibt", eur(r.kredit)], ["Bar aus dem ETF, Rate wird gespart", eur(r.bar)],
        ["Monatsrate", eur(r.rate)], ["Kreditkosten gesamt", eur(r.kreditkosten)], ["Gleichstand bei ETF-Rendite", schwelle(r.etf_rendite_schwelle)]])) + rFuss(r);
}
function rechnerErgebnis(page, cfg, r) {
  if (page === "ziel") return zielErgebnis(page, cfg, r);
  if (page === "kredit") return kreditErgebnis(page, cfg, r);
  if (page === "budget") return budgetErgebnis(page, cfg, r);
  if (page === "vorsorge") return vorsorgeErgebnis(page, cfg, r);
  if (page === "absicherung") return absicherungErgebnis(page, cfg, r);
  const a = r[cfg.ak], b = r[cfg.bk], ende = r.ende, diff = ende[cfg.ak] - ende[cfg.bk];
  const kenn = cfg.modus === "vermietung"
    ? [["Kaufpreisfaktor", `${num(r.kaufpreisfaktor, 1)}-fache Jahresmiete`], ["Mietrendite brutto", `${num(r.mietrendite_brutto)} %`],
        ["Mietrendite netto vor Zins und Steuer", `${num(r.mietrendite_netto)} %`], ["Überschuss nach Steuer im 1. Monat", eur(r.cashflow_monat1)],
        ["Zuschüsse aus eigener Tasche gesamt", eur(r.nachschuss_gesamt)]]
    : [["Zinsen über den Zeitraum", eur(r.zinsen_gesamt)]];
  return rKarte(`${diff >= 0 ? cfg.a : cfg.b} liegt nach ${nachJahren(r.jahre)} vorn`, `${eur(Math.abs(diff))} mehr Vermögen nach Steuern, bei gleichem Eigenkapital und Monatsbudget`,
      `<div class="facts">${fact(esc(cfg.a), eur(ende[cfg.ak]))}${fact(esc(cfg.b), eur(ende[cfg.bk]))}</div>${r.hinweise.map((h) => `<div class="warn-line">${esc(h)}</div>`).join("")}`)
    + rKarte("Verlauf", "Vermögen nach Steuern", rTabelle(["Nach", cfg.a, cfg.b], a.map((p, i) => [nachJahren(p.jahr), eur(p.wert), eur(b[i].wert)])))
    + rKarte("Kredit und Kennzahlen", "", rZeilen([["Kaufnebenkosten", eur(r.kaufnebenkosten)], ["Darlehen", eur(r.darlehen)], ["Monatsrate", eur(r.rate)], ...kenn]))
    + rKarte("Wenn der Zins steigt", "Vermögen am Ende bei höherem Anschlusszins", r.zinsszenarien.length
      ? rTabelle(["Zins nach der Bindung", cfg.a, cfg.b], r.zinsszenarien.map((z) => [`${num(z.anschlusszins_pct)} %${z.plus_punkte ? `<small class="ns">${num(z.plus_punkte, 0)} Punkte mehr</small>` : ""}`, eur(z.a), eur(z.b)]))
      : `<p class="reason">Mit einer Zinsbindung in den Annahmen siehst du hier, was ein höherer Zins danach ausmacht.</p>`)
    + rFuss(r);
}

// Planen › Aufteilung (Stand, Plan, Hochrechnung), Einzahlung, Kosten-Check. Sparpläne stehen unter Depot.
function renderKernPage() {
  const page = S.tab;
  if (page === "sparplaene") { view.innerHTML = `${head(page)}<div id="plans"><div class="skeleton"></div></div>`; return loadPlans(); }
  view.innerHTML = `${head(page)}<div id="kern"><div class="skeleton"></div></div>`;
  loadKern();
}
// ETF-Kern (Großteil) und Screener-Teil (klein, Lernprojekt): Aufteilung planen, Ist-Stand und Entwicklung beider.

const C_CORE = "var(--etf)", C_SCR = "var(--akt)", C_ALL = "rgba(255,255,255,.55)";

function depositPlanner(positions) {
  const total = positions.every((p) => p.value != null) ? positions.reduce((sum, p) => sum + p.value, 0) : 0;
  const tage = new Set(positions.map((p) => p.date)), gleich = tage.size === 1;
  if (!positions.length) return `<article class="card">${kopf("Einzahlung aufteilen")}<div class="empty">Sobald Aktien oder ETFs eingebucht sind, kannst du hier eine Einzahlung aufteilen.</div></article>`;
  return `<article class="card">${kopf("Einzahlung aufteilen", "Gib an, wie viel neues Geld kommt und welchen Anteil jede Position danach haben soll")}
    <form id="k-deposit">
      <div class="form"><div class="field"><label for="k-budget">Neues Geld (€)</label><input id="k-budget" name="amount" inputmode="decimal" placeholder="500" required></div></div>
      <table class="t lead"><thead><tr><th>Position</th><th class="opt">Wert</th><th>Anteil heute</th><th>Ziel in %</th></tr></thead><tbody>
      ${positions.map((p, i) => `<tr><td>${nameCell(esc(nameOf(p)), [tk(p), p.value == null ? `<span class="warn">${esc(p.issue || "Bestand oder Kurs fehlt")}</span>` : gleich ? "" : `Kurs vom ${tagDe(p.date)}`].filter(Boolean).join(" · "))}</td>
        <td class="opt">${p.value == null ? "–" : eur(p.value)}</td><td>${p.value != null && total > 0 ? num(p.value / total * 100, 1) + " %" : "–"}</td>
        <td><input class="mini" data-ticker="${esc(p.ticker)}" name="target-${i}" inputmode="decimal" aria-label="Ziel für ${esc(nameOf(p))} in Prozent" placeholder="0" value="${positions.length === 1 ? "100" : ""}"></td></tr>`).join("")}</tbody>
      <tfoot><tr><td>Summe der Ziele</td><td class="opt"></td><td></td><td id="k-sum"></td></tr></tfoot></table>
      <div class="btn-row"><button class="btn" type="submit">Vorschau berechnen</button></div>
      <p class="foot-note">Die Vorschau plant Käufe in ganzen Stücken mit Ordergebühr zu den gespeicherten Kursen${gleich ? ` vom ${tagDe(positions[0].date)}` : ""}. Cash, Shorts und Sparpläne sind nicht enthalten.</p>
      <div id="k-deposit-result" role="status" aria-live="polite"></div></form></article>`;
}

function bindDepositPlanner(profile, positions) {
  const form = $("#k-deposit");
  if (!form) return;
  const result = $("#k-deposit-result"), button = form.querySelector("button");
  const namen = Object.fromEntries(positions.map((p) => [p.ticker, p]));
  let version = 0;
  const summe = () => {
    const s = [...form.querySelectorAll("[data-ticker]")].reduce((a, f) => a + (parseDe(f.value.trim() || "0") || 0), 0);
    $("#k-sum").innerHTML = Math.abs(s - 100) < 0.005 ? "100 %" : `<span class="warn">${num(s, s % 1 ? 1 : 0)} von 100 %</span>`;
  };
  summe();
  form.addEventListener("input", () => { version += 1; result.textContent = ""; summe(); });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const request = ++version;
    button.disabled = true;
    result.textContent = "";
    const targets = Object.fromEntries([...form.querySelectorAll("[data-ticker]")]
      .map((field) => [field.dataset.ticker, field.value.trim()]));
    try {
      const plan = await api("/api/kernplan/einzahlung", { body: { profil: profile, amount: parseEur(form.elements.amount.value), targets } });
      if (request !== version) return;
      result.innerHTML = `<div class="sub"><h4 class="sub-title">Vorschau</h4>
        <div class="facts">${fact("Für Wertpapiere", eur(plan.invested))}${fact("Gebühren", eur(plan.fees))}${fact("Bleibt übrig", eur(plan.remaining))}</div>
        <table class="t lead"><thead><tr><th>Position</th><th>Kauf</th><th class="opt">Anteil heute</th><th>Anteil danach</th><th class="opt">Ziel</th></tr></thead><tbody>
        ${plan.rows.map((row) => `<tr><td>${nameCell(esc(nameOf(namen[row.ticker] || row)), tk(namen[row.ticker] || row))}</td>
          <td>${row.buy_shares ? `${num(row.buy_shares, 0)} Stück<small class="ns">${eur(row.cost)} mit Gebühr</small>` : "kein Kauf"}</td>
          <td class="opt">${num(row.actual_pct, 1)} %</td><td>${num(row.after_pct, 1)} %</td><td class="opt">${num(row.target, row.target % 1 ? 2 : 0)} %</td></tr>`).join("")}</tbody></table></div>`;
    } catch (e) {
      if (request === version) result.innerHTML = `<div class="warn-line">${esc(e.message)}</div>`;
    } finally { button.disabled = false; }
  });
}

// Kosten-Check: belegte Stellschrauben (Kosten, Rhythmus, Freibetrag, Vorabpauschale), keine Kaufempfehlung.
function kernCheck(items) {
  if (!items || !items.length) return `<article class="card">${kopf("Kosten-Check")}
    <div class="empty">Noch nichts zu prüfen. Der Check braucht ETF-Käufe oder einen Sparplan und geladene Kurse.<br>Beides trägst du unter Depot › Sparpläne oder Depot › Buchungen ein.</div></article>`;
  const col = { ok: "", tipp: "orange", achtung: "orange" }, lbl = { ok: "im Rahmen", tipp: "Hinweis", achtung: "kostet Geld" };
  const n = items.filter((x) => x.status !== "ok").length;
  return `<article class="card">${kopf("Kosten-Check", `${n ? `${n} von ${items.length} Punkten mit Hinweis` : "Alles im Rahmen"}: Gebühren, Rhythmus und Steuern deiner ETFs`)}
    ${items.map((x) => `<div class="li oben"><span><span class="nm">${esc(x.title)}</span><span class="ns">${esc(x.text)}</span></span><span class="r">${status(lbl[x.status] || x.status, col[x.status] ?? "orange")}</span></div>`).join("")}
    <p class="foot-note">Gerechnet mit deinen Buchungen und Backtests mit dem Welt-ETF in Euro von 2004 bis 2026. Schätzung, keine Steuerberatung.</p>
  </article>`;
}

// Jede Seite zeigt nur ihre eigenen Karten
async function loadKern() {
  const box = $("#kern"); if (!box) return;
  const profile = S.profile, page = S.tab;
  let r;
  try { r = await api(`/api/kernplan?${q()}`); } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if ($("#kern") !== box || S.profile !== profile) return;
  if (page === "einzahlung") { box.innerHTML = depositPlanner(r.deposit_positions); bindDepositPlanner(profile, r.deposit_positions); }
  else if (page === "check") box.innerHTML = kernCheck(r.check);
  else drawKernPlan(box, r);
}

function drawKernPlan(box, r) {
  const n = r.now, a = r.assumptions, m = r.monthly, st = r.settings, pr = r.projection;
  const own = st.mu_core != null || st.mu_screener != null, bt = a.source === "backtest";
  const jahre = (String(a.period || "").match(/\d{4}/g) || []).map(Number), spanne = jahre.length === 2 ? jahre[1] - jahre[0] : null;
  const regel = String(a.variant || "").replaceAll("_", ", ").replace("standard", "Standard").replace("marktampel", "Index-Ampel");
  // Woher die Renditen kommen: kurz im Text, Einzelheiten zum Aufklappen
  const quelle = own ? "Die Renditen hast du selbst eingetragen. Leere Felder nehmen den Wert aus dem Backtest."
    : bt ? `Leere Felder nehmen die Renditen nach Steuern aus deinem Depot-Backtest ${esc(a.period)}.${spanne != null && spanne < 10 ? " Das sind nur wenige Jahre, die Hochrechnung fällt damit eher zu hoch aus." : ""}`
      : "Leere Felder nehmen Standardwerte, weil noch kein Depot-Backtest gespeichert ist.";
  const genau = `${bt ? `Backtest mit der Regel „${esc(regel)}“${a.screener_p10 != null ? `, Einzelaktien je nach Lauf ${pct(a.screener_p10)} bis ${pct(a.screener_p90)} im Jahr` : ""}. ` : ""}${bt && !String(a.variant || "").includes("zeitpunktgenau")
    ? `Achtung: ${SURV}. Im Depot-Backtest 2007 bis 2026 kam der Standard auf 9,4 % im Jahr, nur mit dem S&amp;P 500 in der damaligen Zusammensetzung auf 6,9 %, der Welt-ETF auf 8,8 % (nach Steuern).` : ""}`;
  const feld = (id, label, val, ph = "", cls = "") => `<div class="field ${cls}"><label for="${id}">${label}</label><input id="${id}" inputmode="decimal"${ph ? ` placeholder="${ph}"` : ""} value="${val}"></div>`;
  box.innerHTML = `${cols(`<article class="card">${kopf("Aufteilung heute", `${eur(n.total)} in Depot und Sparplänen`)}
      ${splitBar(n.screener_pct, n.total, st.max_pct, st.max_pct_own)}
      <div class="facts">${fact("ETF-Basis", eur(n.core))}${fact("Einzelaktien mit Cash", eur(n.screener))}</div>
      ${r.hints.map((x) => `<p class="${x.level === "gelb" ? "warn-line" : "reason"}" style="padding:0">${esc(x.text)}</p>`).join("")}
      <p class="foot-note">ETF-Basis: deine Sparpläne, ETF-Käufe und Gold in diesem Profil. Einzelaktien: Aktien, Knock-outs und das Cash des Profils.</p></article>
    <article class="card"><button class="li tap" data-go="rendite" type="button"><span>${nameCell("Bisherige Entwicklung", "ETF-Basis und Einzelaktien im Verlauf")}</span><span class="go">Depot › Rendite${CHEV}</span></button></article>`,
    `<article class="card">${kopf("Dein Plan", `${eur(m.total)} im Monat, davon ${eur(m.screener)} für Einzelaktien`)}
      <div class="form">
        ${feld("k-tot", "Monatlich gesamt (€)", deIn(m.total))}${feld("k-scr", "Davon Einzelaktien (€)", deIn(m.screener))}
        ${feld("k-max", `Einzelaktien höchstens (% vom Ganzen)${st.max_pct_own ? "" : ", noch der Startwert"}`, deIn(st.max_pct, 0), "", "full")}
        ${feld("k-mc", "Rendite ETF-Basis (% im Jahr)", st.mu_core != null ? deIn(st.mu_core, 1) : "", deIn(a.core, 1))}${feld("k-ms", "Rendite Einzelaktien (% im Jahr)", st.mu_screener != null ? deIn(st.mu_screener, 1) : "", deIn(a.screener, 1))}
      </div>
      <div class="btn-row"><button class="btn" id="k-go">Plan speichern</button></div>
      <p class="foot-note">${quelle}</p>
      <details class="more-alerts"><summary>Wie die Grenze wirkt und woher die Renditen kommen</summary>
        <p class="foot-note">Wachsen die Einzelaktien über die Grenze, geht neues Geld in die ETF-Basis. Im Dezember wird der Überschuss umgeschichtet, soweit der Freibetrag reicht, ab 5 Punkten darüber auch mit Steuer. Einzelaktien brauchen kein Monatsgeld, 0 € heißt: nur das Startkapital.</p>
        ${genau.trim() ? `<p class="foot-note">${genau}</p>` : ""}</details></article>`)}
    <article class="card">${kopf("Hochrechnung über 10 Jahre", `ETF-Basis ${num(a.mu_core, 1)} % und Einzelaktien ${num(a.mu_screener, 1)} % im Jahr nach Steuern, Schwankung ${num(a.sigma_core, 0)} % und ${num(a.sigma_screener, 0)} %`)}
      <div class="proj" id="kproj"></div>
      <div class="cmp-legend dots"><span><i style="background:rgba(255,255,255,.8)"></i>Gesamt, in der Mitte ${eur(pr.total_p50.at(-1))}</span><span><i style="background:${C_CORE}"></i>ETF-Basis ${eur(pr.core_p50.at(-1))}</span><span><i style="background:${C_SCR}"></i>Einzelaktien ${eur(pr.screener_p50.at(-1))}</span>
        <span><i style="background:${C_ALL}"></i>Alles im Welt-ETF, gestrichelt ${eur(pr.all_etf_p50.at(-1))}</span><span><i style="background:rgba(255,255,255,.25)"></i>Eingezahlt ${eur(pr.paid.at(-1))}</span></div>
      <p class="foot-note">8 von 10 Verläufen landen zwischen ${eur(pr.total_p10.at(-1))} und ${eur(pr.total_p90.at(-1))} (graue Fläche). ${pr.cost_p50 >= 1 ? `Gegenüber „alles im Welt-ETF“ sind es in der Mitte ${eur(pr.cost_p50)} weniger: das Lehrgeld für die Einzelaktien.` : `Gegenüber „alles im Welt-ETF“ sind es in der Mitte ${eur(-pr.cost_p50)} mehr.`}
        Die Mischung liegt in ${num(pr.beat_pct, 0)} % der Verläufe vorn.${pr.moved.at(-1) >= 1 ? ` Durch die Grenze wandern in der Mitte ${eur(pr.moved.at(-1))} von den Einzelaktien in die ETF-Basis.` : ""} Grobe Simulation, keine Garantie. Steuern beim Umschichten sind nicht eingerechnet.</p>
    </article>`;
  $("#k-go").addEventListener("click", async () => {
    const b = $("#k-go"); b.disabled = true;
    const opt = (id, parse = parseDe) => { const v = $(id).value.trim(); return v === "" ? "" : parse(v); };
    try {
      await api("/api/kernplan/save", { body: { profil: S.profile, monthly_total: opt("#k-tot", parseEur), screener_monthly: parseEur($("#k-scr").value || "0"),
        max_pct: opt("#k-max") || 1, mu_core: opt("#k-mc"), mu_screener: opt("#k-ms") } });
      toast("Plan gespeichert"); loadKern();
    } catch (e) { toast(e.message); b.disabled = false; }
  });
  drawLines($("#kproj"), jahreLbl(pr.years), [
    { v: pr.paid, c: "rgba(255,255,255,.25)", dash: true },
    { v: pr.all_etf_p50, c: C_ALL, dash: true },
    { v: pr.core_p50, c: C_CORE }, { v: pr.screener_p50, c: C_SCR }], { band: [pr.total_p10, pr.total_p90], total: pr.total_p50 });
}

// Zwei bis fünf runde Werte für die Achse (1, 2, 2,5 oder 5 mal eine Zehnerpotenz)
function rundeTeilung(lo, hi) {
  const roh = (hi - lo || Math.abs(hi) || 1) / 3, zehner = 10 ** Math.floor(Math.log10(roh)), schritt = [1, 2, 2.5, 5, 10].find((f) => f * zehner >= roh * 0.8) * zehner;
  const out = [];
  for (let v = Math.ceil(lo / schritt - 1e-9) * schritt + 0; v <= hi * (1 + 1e-9); v += schritt) out.push(v);
  return out.length > 1 ? out : [lo, hi];
}
// Mehrere Linien auf einer Achse; band = Spanne (10./90. Perzentil) der Summe, total = Summe als dünne Linie.
function drawLines(el, labels, series, o = {}) {
  if (!el) return;
  const W = Math.max(320, Math.min(900, el.clientWidth || 600)), H = 210, n = Math.max(1, labels.length - 1);
  const all = series.flatMap((s) => s.v).concat(o.band ? o.band[1] : []).filter((v) => v != null);
  // fit: Achse vom kleinsten bis zum größten Wert statt ab null, damit kleine Abstände sichtbar werden
  const hi = Math.max(1, ...all), lo = o.fit ? Math.min(...all) : 0, pad = o.fit ? (hi - lo || hi * 0.02) * 0.08 : 0;
  const mx = o.fit ? hi + pad : hi * 1.05, mn = o.fit ? Math.max(0, lo - pad) : 0;
  const x = (i) => (i / n) * (W - 50) + 4, y = (v) => H - 22 - ((v - mn) / (mx - mn)) * (H - 34);
  const line = (a) => a.map((v, i) => (v == null ? "" : `${i && a[i - 1] != null ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`)).join("");
  const band = o.band ? line(o.band[1]) + o.band[0].map((v, i) => [i, v]).reverse().map(([i, v]) => `L${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("") + "Z" : "";
  const ticks = rundeTeilung(o.fit ? lo : 0, hi);
  const every = Math.max(1, Math.ceil(labels.length / (W < 500 ? 4 : 6)));
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block">
    ${ticks.map((t) => `<line x1="0" x2="${W - 46}" y1="${y(t)}" y2="${y(t)}" stroke="rgba(255,255,255,.06)"/><text x="${W - 42}" y="${y(t) + 4}" fill="rgba(255,255,255,.45)" font-size="11">${big(t)}</text>`).join("")}
    ${band ? `<path d="${band}" fill="rgba(255,255,255,.06)"/>` : ""}
    ${o.total ? `<path d="${line(o.total)}" fill="none" stroke="rgba(255,255,255,.8)" stroke-width="1.2"/>` : ""}
    ${series.map((s) => `<path d="${line(s.v)}" fill="none" stroke="${s.c}" stroke-width="${s.dash ? 1.5 : 2.2}"${s.dash ? ' stroke-dasharray="4 4"' : ""}/>`).join("")}
    ${labels.map((l, i) => ((i % every === 0 && n - i >= every * 0.8) || i === n ? `<text x="${x(i)}" y="${H - 4}" fill="rgba(255,255,255,.45)" font-size="11" text-anchor="${i ? (i === n ? "end" : "middle") : "start"}">${esc(l)}</text>` : "")).join("")}
  </svg>`;
}

/* ---------- Heatmap ---------- */

const HEAT_SCALE = { "1T": 3, "1W": 6, "1M": 10, "3M": 18, "YTD": 35, "1J": 40, "12-1": 40 };

function heatColor(r, period) {
  if (r == null) return "rgba(255,255,255,.06)";
  const t = Math.max(-1, Math.min(1, r / (HEAT_SCALE[period] || 10)));
  const a = 0.18 + Math.abs(t) * 0.72;
  return t >= 0 ? `rgba(48,164,108,${a.toFixed(2)})` : `rgba(214,72,82,${a.toFixed(2)})`;
}

function squarify(vals, x, y, w, h) {
  const out = [], total = vals.reduce((a, b) => a + b.w, 0);
  if (!total || w <= 0 || h <= 0) return out;
  const items = vals.map((v) => ({ ...v, a: (v.w * w * h) / total }));
  const worst = (row, side) => {
    const s = row.reduce((a, b) => a + b.a, 0), mx = Math.max(...row.map((r) => r.a)), mn = Math.min(...row.map((r) => r.a));
    return Math.max((side * side * mx) / (s * s), (s * s) / (side * side * mn));
  };
  const lay = (row) => {
    const s = row.reduce((a, b) => a + b.a, 0);
    if (w >= h) { const cw = s / h; let cy = y; for (const r of row) { const rh = r.a / cw; out.push({ ...r, x, y: cy, w: cw, h: rh }); cy += rh; } x += cw; w -= cw; }
    else { const ch = s / w; let cx = x; for (const r of row) { const rw = r.a / ch; out.push({ ...r, x: cx, y, w: rw, h: ch }); cx += rw; } y += ch; h -= ch; }
  };
  let row = [];
  for (const it of items) {
    const side = Math.min(w, h);
    if (!row.length || worst([...row, it], side) <= worst(row, side)) row.push(it);
    else { lay(row); row = [it]; }
  }
  if (row.length) lay(row);
  return out;
}

async function loadHeatmap() {
  const box = $("#heat"); if (!box) return;
  S.heat = S.heat || { period: "1T", group: "sektor", market: "alle", size: "cap" };
  const h = S.heat;
  let d;
  try { d = await api(`/api/heatmap?${q(`&period=${encodeURIComponent(h.period)}&group=${encodeURIComponent(h.group)}&market=${encodeURIComponent(h.market)}&size=${encodeURIComponent(h.size)}`)}`); }
  catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const wahl = (key, label, opts) => `<label>${label} <select class="pill-btn hm-sel" data-k="${key}">${opts.map(([v, l]) => `<option value="${v}" ${h[key] === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>`;
  const zeit = (l) => l.charAt(0).toUpperCase() + l.slice(1);
  box.innerHTML = `<article class="card">${kopf(`Kursentwicklung ${h.period === "YTD" || h.period === "12-1" ? esc(d.period_label) : `über ${esc(d.period_label)}`}`, `${d.n} Aktien, ${d.up} im Plus, ${d.down} im Minus, in der Mitte ${pct(d.median)}`)}
    <div class="btn-row chips-row hm-seg" data-k="period">${Object.entries(d.periods).map(([v, l]) => `<button class="fchip${h.period === v ? " on" : ""}" data-v="${v}" aria-pressed="${h.period === v}" type="button">${esc(zeit(l))}</button>`).join("")}</div>
    <div class="bar" style="margin:14px 0">${wahl("group", "Gruppiert nach", Object.entries(d.group_names))}${wahl("market", "Markt", [["alle", "Alle Märkte"], ...MARKETS])}${wahl("size", "Größe der Felder", [["cap", "Marktwert"], ["gleich", "Alle gleich"]])}</div>
    <div class="hm" id="hm"></div>
    <div class="hm-legend"><span>${pct(-HEAT_SCALE[h.period], 0)}</span><i></i><span>${pct(HEAT_SCALE[h.period], 0)}</span>
      <span class="mut" style="margin-left:auto">umrandet: in deinem Depot</span></div>
    ${!d.has_industry && h.group === "branche" ? '<p class="foot-note">Branchen fehlen noch. Sie kommen mit dem nächsten Tageslauf.</p>' : ""}
    <div class="hm-list">${d.groups.slice(0, 40).map((g) => {
      const w = Math.min(50, (Math.abs(g.ret || 0) / HEAT_SCALE[h.period]) * 50);
      return `<div class="bar-row" data-g="${esc(g.name)}"><span class="name">${esc(g.name)}<small>${g.n} Aktien</small></span>
        <div class="mini-bar"><i style="left:${g.ret >= 0 ? 50 : 50 - w}%;width:${w}%;background:${g.ret >= 0 ? "var(--green)" : "var(--red)"}"></i></div>
        <span class="num">${pct(g.ret)}</span></div>`; }).join("")}</div>
  </article>`;
  box.querySelectorAll(".hm-seg").forEach((sg) => sg.addEventListener("click", (e) => {
    const v = e.target.dataset.v; if (!v) return; h[sg.dataset.k] = v; loadHeatmap();
  }));
  box.querySelectorAll(".hm-sel").forEach((el) => el.addEventListener("change", () => { h[el.dataset.k] = el.value; loadHeatmap(); }));
  drawHeat($("#hm"), d, h.period);
  let rt; window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => $("#hm") && drawHeat($("#hm"), d, h.period), 200); }, { once: true });
}

function drawHeat(el, d, period) {
  const W = el.clientWidth, H = W < 600 ? Math.round(W * 1.25) : Math.min(620, Math.round(W * 0.55));
  el.style.height = H + "px";
  const groups = squarify(d.groups.filter((g) => g.w > 0), 0, 0, W, H);
  let html = "";
  for (const g of groups) {
    const head = g.w > 70 && g.h > 46 ? 17 : 0;
    html += `<div class="hm-g" style="left:${g.x}px;top:${g.y}px;width:${g.w}px;height:${g.h}px" title="${esc(g.name)} ${pct(g.ret)}">
      ${head ? `<div class="hm-gh">${esc(g.name)} <b>${pct(g.ret)}</b></div>` : ""}</div>`;
    for (const t of squarify(g.items, g.x + 1, g.y + 1 + head, g.w - 2, g.h - 2 - head)) {
      const big_ = t.w > 46 && t.h > 30, fs = Math.max(10, Math.min(20, Math.sqrt(t.w * t.h) / 5.5));
      html += `<button class="hm-t ${t.own ? "own" : ""}" data-t="${esc(t.ticker)}" style="left:${t.x}px;top:${t.y}px;width:${t.w}px;height:${t.h}px;background:${heatColor(t.ret, period)};font-size:${fs.toFixed(0)}px"
        title="${esc(t.name)} (${esc(t.ticker)}) ${pct(t.ret)}">${big_ ? `<span>${esc(t.ticker.replace(/\.DE$/, ""))}</span><small>${pct(t.ret)}</small>` : ""}</button>`;
    }
  }
  el.innerHTML = html;
  el.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => openStock(b.dataset.t)));
}

/* Steckbrief für eine beliebige Aktie (Heatmap, Konkurrenten) */
async function openStock(ticker, name = null) {
  const c = (S.scan?.cands || []).find((x) => x.ticker === ticker);
  if (c) return openSignal(c);
  const p = (S.positions || []).find((x) => x.ticker === ticker);
  if (p) return openPosition(p);
  openSheet(`<div class="sheet-head"><div><h2 id="os-name">${esc(name ? shortName(name) : ticker)}</h2><p>${name ? esc(ticker) + " · " : ""}${S.scan ? "Kein aktuelles Signal" : "Signale noch nicht geladen"}</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="sub copy-row"><span>${esc(ticker)}</span><span><button class="pill-btn" data-watch="${esc(ticker)}">☆ Zur Watchlist</button></span></div>
    <div class="sub">${tvBlock(ticker, {})}</div>
    ${stockBlock(ticker)}
    ${compareBlock(ticker)}`);
}

/* Konkurrenten im Steckbrief */
async function renderPeers(box) {
  let d;
  try { d = await api(`/api/peers?ticker=${encodeURIComponent(box.dataset.peers)}`); } catch (e) { box.remove(); return; }
  if (!d.rows || d.rows.length < 2) { box.remove(); return; }
  const fr = (v) => (v == null ? "–" : pct((Math.abs(v) <= 1.5 ? v * 100 : v), 0).replace("+", ""));
  const cl = (v) => (v == null ? "" : v >= 0 ? "pos" : "neg");
  box.innerHTML = `<div class="sub-title">Konkurrenten · ${esc(d.basis)} ${esc(d.group || "")}</div>
    <div class="scroll-x"><table class="t peer-t"><thead><tr><th>Firma</th><th>Marktwert</th><th>KGV erw.</th><th>Bruttomarge</th><th>EK-Rendite</th><th>1 M</th><th>seit 1.1.</th><th>1 J</th></tr></thead><tbody>
    ${d.rows.map((r) => `<tr class="${r.self ? "me" : "tap"}" data-peer="${esc(r.ticker)}"><td>${esc(String(r.name).slice(0, 26))}<small>${esc(r.ticker)}</small></td>
      <td>${big(r.cap, cur(r.currency))}</td><td>${num(r.pe, 1)}</td><td>${fr(r.margin)}</td><td>${fr(r.roe)}</td>
      <td class="${cl(r.m1)}">${pct(r.m1, 0)}</td><td class="${cl(r.ytd)}">${pct(r.ytd, 0)}</td><td class="${cl(r.y1)}">${pct(r.y1, 0)}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="foot-note" style="margin:8px 0 0">Nur Firmen aus S&amp;P 500, Nasdaq 100 und den DAX-Indizes. Kennzahlen von Yahoo Finance.</p>`;
  box.querySelectorAll("tr.tap").forEach((tr) => tr.addEventListener("click", () => { closeSheet(); setTimeout(() => openStock(tr.dataset.peer), 250); }));
}

/* ---------- Filter-Screener ---------- */

const SCR_DEFAULT = { market: "alle", sector: "", country: "", cap: 0, pe_max: "", rev_min: "", margin_min: "", roe_min: "",
  div_min: "", r1y_min: "", near_high: "", risk_max: "", signal: false, sort: "cap_eur", dir: -1 };
const RISK = ["niedrig", "mittel", "hoch", "sehr hoch"];
// Höchste erlaubte Risikoklasse: fest gewählt oder die aus dem Profil
const riskLimit = (v) => (v === "profil" ? S.overview?.profile?.max_risk_class || "sehr hoch" : v);
const riskOk = (r, v) => !v || (r.risk_idx != null && r.risk_idx <= RISK.indexOf(riskLimit(v)));
const SCR_PRESETS = [
  ["Alle", {}],
  ["Wachstum", { rev_min: 20, cap: 1e9 }],
  ["Qualität günstig", { roe_min: 15, pe_max: 20, margin_min: 10 }],
  ["Dividende", { div_min: 3, cap: 1e9 }],
  ["Momentum", { r1y_min: 20, near_high: 90, sort: "mom" }],
  ["Nahe am Hoch", { near_high: 95, sort: "near_high" }],
  ["Große Firmen", { cap: 1e10 }],
  ["Wenig Risiko", { risk_max: "mittel", cap: 1e10, sort: "atr_pct", dir: 1 }],
  ["Passt zu meinem Profil", { risk_max: "profil" }],
];
const SCR_COLS = [
  ["name", "Firma"], ["price_eur", "Kurs €"], ["cap_eur", "Marktwert €"], ["trailing_pe", "KGV"], ["forward_pe", "KGV erw."],
  ["revenue_growth", "Umsatzwachstum"], ["profit_margin", "Nettomarge"], ["roe", "EK-Rendite"], ["dividend_yield", "Div.-Rendite"],
  ["r1m", "1 Monat"], ["ytd", "seit 1.1."], ["r1y", "1 Jahr"], ["near_high", "% vom 52W-Hoch"],
  ["risk_idx", "Risiko"], ["atr_pct", "Schwankung/Tag"],
];

function scrLoad() {
  if (!S.scr) { try { S.scr = { ...SCR_DEFAULT, ...JSON.parse(localStorage.getItem("fs.scr") || "{}") }; } catch (e) { S.scr = { ...SCR_DEFAULT }; } }
  if (S.scr.sort === "market_cap") S.scr.sort = "cap_eur";
  return S.scr;
}
function scrSave() { try { localStorage.setItem("fs.scr", JSON.stringify(S.scr)); } catch (e) {} }

async function renderScreener(box) {
  const f = scrLoad();
  box.innerHTML = '<div class="skeleton" style="height:300px"></div>';
  try { S.scrData = S.scrData || await api(`/api/screener?${q()}`); } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const d = S.scrData;
  const opt = (v, l, cur_) => `<option value="${esc(v)}" ${String(cur_) === String(v) ? "selected" : ""}>${esc(l)}</option>`;
  const inp = (k, label, ph) => `<div class="field"><label>${label}</label><input data-f="${k}" inputmode="decimal" placeholder="${ph}" value="${f[k] === "" || f[k] == null ? "" : String(f[k]).replace(".", ",")}"></div>`;
  if (S.kiStatus == null) { try { S.kiStatus = await api("/api/ki/status"); } catch (e) { S.kiStatus = { available: false }; } }
  box.innerHTML = `
    ${S.kiStatus.available ? `<article class="card ki-card">${kopf("Frag den Screener", "Claude übersetzt deine Frage in Filter, gefiltert wird mit den echten Kennzahlen")}
      <div class="ki-row"><input id="ki-q" placeholder="z. B. Günstige US-Techwerte mit über 20 % Umsatzwachstum nahe am Hoch" value="${esc(S.ki?.question || "")}" enterkeyhint="search"><button class="btn" id="ki-go">Suchen</button></div>
      <div id="ki-info"></div></article>` : ""}
    <article class="card">${kopf("Filter", "Vorlage wählen oder eigene Grenzen eintragen")}
      <div class="btn-row chips-row">${SCR_PRESETS.map(([l], i) => `<button class="fchip" data-preset="${i}" type="button">${l}</button>`).join("")}</div>
      <div class="form scr-form">
      <div class="field"><label>Markt</label><select data-f="market">${opt("alle", "Alle", f.market)}${MARKETS.map(([v, l]) => opt(v, l, f.market)).join("")}</select></div>
      <div class="field"><label>Sektor</label><select data-f="sector">${opt("", "Alle", f.sector)}${d.sectors.map((x) => opt(x, x, f.sector)).join("")}</select></div>
      <div class="field"><label>Land (Firmensitz)</label><select data-f="country">${opt("", "Alle", f.country)}${d.countries.map((x) => opt(x, x, f.country)).join("")}</select></div>
      <div class="field"><label>Marktwert ab</label><select data-f="cap">${[[0, "egal"], [1e9, "1 Mrd. €"], [1e10, "10 Mrd. €"], [1e11, "100 Mrd. €"]].map(([v, l]) => opt(v, l, f.cap)).join("")}</select></div>
      ${inp("pe_max", "KGV höchstens", "z. B. 20")}${inp("rev_min", "Umsatzwachstum ab %", "z. B. 20")}
      ${inp("margin_min", "Nettomarge ab %", "z. B. 10")}${inp("roe_min", "Eigenkapitalrendite ab %", "z. B. 15")}
      ${inp("div_min", "Dividendenrendite ab %", "z. B. 3")}${inp("r1y_min", "Kurs 1 Jahr ab %", "z. B. 0")}
      ${inp("near_high", "% vom 52-Wochen-Hoch ab", "z. B. 90")}
      <div class="field"><label>Risikoklasse höchstens</label><select data-f="risk_max">${opt("", "egal", f.risk_max)}${opt("profil", `wie mein Profil (${riskLimit("profil")})`, f.risk_max)}${RISK.slice(0, 3).map((x) => opt(x, x, f.risk_max)).join("")}</select></div>
      <div class="field"><label>Nur mit Signal</label><select data-f="signal">${opt("false", "nein", f.signal)}${opt("true", "ja", f.signal)}</select></div>
    </div><div class="btn-row"><button class="btn ghost" id="scr-reset">Filter zurücksetzen</button></div></article>
    ${S.kiStatus.available ? "" : `<details class="card fold"><summary>${foldHead("Frag den Screener", "Filtern in eigenen Worten, braucht einen Claude-API-Schlüssel")}</summary><div class="in">
      <p class="reason">Schlüssel bei console.anthropic.com anlegen und als eine Zeile in die Datei <b class="pfad">${esc(S.kiStatus.key_file || "anthropic_api_key")}</b> legen, dann die App neu laden. Jede Frage kostet ein paar Cent.</p></div></details>`}
    <div id="scr-res"></div>`;
  box.querySelectorAll("[data-f]").forEach((el) => el.addEventListener(el.tagName === "SELECT" ? "change" : "input", () => {
    const k = el.dataset.f; let v = el.value;
    if (k === "cap") v = +v; else if (k === "signal") v = v === "true"; else if (el.tagName === "INPUT") v = v.trim() === "" ? "" : parseDe(v);
    f[k] = v; scrSave(); drawScreener();
  }));
  box.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
    S.scr = { ...SCR_DEFAULT, market: f.market, ...SCR_PRESETS[+b.dataset.preset][1] }; scrSave(); renderScreener(box);
  }));
  $("#scr-reset").addEventListener("click", () => { S.scr = { ...SCR_DEFAULT }; S.ki = null; scrSave(); renderScreener(box); });
  const go = async () => {
    const frage = ($("#ki-q")?.value || "").trim(); if (!frage) return;
    const b = $("#ki-go"); b.disabled = true; b.textContent = "Denkt …";
    $("#ki-info").innerHTML = '<div class="skeleton" style="height:40px;margin-top:10px"></div>';
    try { S.ki = await api("/api/ki/screener", { body: { profil: S.profile, frage } }); }
    catch (e) { S.ki = null; if ($("#ki-info")) $("#ki-info").innerHTML = `<div class="warn-line">${esc(e.message)}</div>`; }
    finally { if ($("#ki-go")) { $("#ki-go").disabled = false; $("#ki-go").textContent = "Suchen"; } }
    if (S.ki) { kiInfo(); drawScreener(); }
  };
  $("#ki-go")?.addEventListener("click", go);
  $("#ki-q")?.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  kiInfo();
  drawScreener();
}

function scrFilter(rows, f) {
  const num_ = (v) => v !== "" && v != null && Number.isFinite(+v);
  return rows.filter((r) =>
    (f.market === "alle" || r.market === f.market) && (!f.sector || r.sector === f.sector) && (!f.country || r.country === f.country) &&
    (!f.cap || (r.cap_eur != null && r.cap_eur >= f.cap)) &&
    (!num_(f.pe_max) || (r.trailing_pe != null && r.trailing_pe > 0 && r.trailing_pe <= f.pe_max)) &&
    (!num_(f.rev_min) || (r.revenue_growth != null && r.revenue_growth * 100 >= f.rev_min)) &&
    (!num_(f.margin_min) || (r.profit_margin != null && r.profit_margin * 100 >= f.margin_min)) &&
    (!num_(f.roe_min) || (r.roe != null && r.roe * 100 >= f.roe_min)) &&
    (!num_(f.div_min) || (r.dividend_yield != null && r.dividend_yield * 100 >= f.div_min)) &&
    (!num_(f.r1y_min) || (r.r1y != null && r.r1y >= f.r1y_min)) &&
    (!num_(f.near_high) || (r.near_high != null && r.near_high >= f.near_high)) &&
    riskOk(r, f.risk_max) && (!f.signal || r.signal));
}

function kiInfo() {
  const box = $("#ki-info"); if (!box) return;
  const k = S.ki;
  box.innerHTML = !k ? "" : `<p class="reason" style="padding:10px 0 0">${esc(k.explanation || "")}</p>
    ${k.not_possible ? `<div class="warn-line">${esc(k.not_possible)}</div>` : ""}
    <div class="nfilter" style="margin-top:8px">${(k.filters || []).map((x) => `<span class="fchip on">${esc(x)}</span>`).join("")}${k.sort ? `<span class="fchip">sortiert: ${esc(k.sort)} ${k.sort_desc ? "↓" : "↑"}</span>` : ""}</div>
    <div class="btn-row"><button class="btn ghost" id="ki-clear">Filter aus der Frage aufheben</button></div>`;
  $("#ki-clear")?.addEventListener("click", () => { S.ki = null; kiInfo(); drawScreener(); });
}

function drawScreener() {
  const box = $("#scr-res"); if (!box || !S.scrData) return;
  const f = S.scr, d = S.scrData;
  if (S.ki) return drawKi(box);
  const rows = scrFilter(d.rows, f).sort((a, b) => {
    const x = a[f.sort], y = b[f.sort];
    if (x == null && y == null) return 0; if (x == null) return 1; if (y == null) return -1;
    return (typeof x === "string" ? x.localeCompare(y) : x - y) * f.dir;
  });
  const p0 = (v) => (v == null ? "–" : num(v * 100, 1) + " %");
  const cl = (v) => (v == null ? "" : v >= 0 ? "pos" : "neg");
  const cell = {
    name: (r) => `${esc(String(r.name).slice(0, 28))}<small>${esc(r.ticker)} · ${esc(r.country || "")}${r.signal ? ` · <b>Signal ${r.signal === "long" ? "Long" : "Short"}</b>` : ""}${r.own ? " · im Depot" : ""}${r.watch ? " · ★" : ""}</small>`,
    price_eur: (r) => num(r.price_eur), cap_eur: (r) => big(r.cap_eur, "€"),
    trailing_pe: (r) => (r.trailing_pe > 0 ? num(r.trailing_pe, 1) : "–"), forward_pe: (r) => (r.forward_pe > 0 ? num(r.forward_pe, 1) : "–"),
    revenue_growth: (r) => p0(r.revenue_growth),
    profit_margin: (r) => p0(r.profit_margin), roe: (r) => p0(r.roe), dividend_yield: (r) => (r.dividend_yield == null ? "–" : nf(2).format(r.dividend_yield * 100) + " %"),
    r1m: (r) => `<span class="${cl(r.r1m)}">${pct(r.r1m, 0)}</span>`, ytd: (r) => `<span class="${cl(r.ytd)}">${pct(r.ytd, 0)}</span>`,
    risk_idx: (r) => riskBadge(r.risk), atr_pct: (r) => (r.atr_pct == null ? "–" : num(r.atr_pct, 1) + " %"),
    r1y: (r) => `<span class="${cl(r.r1y)}">${pct(r.r1y, 0)}</span>`, near_high: (r) => (r.near_high == null ? "–" : num(r.near_high, 0) + " %"),
  };
  // Spalten, nach denen gefiltert oder sortiert wird, direkt hinter "Firma" (auf dem iPhone ohne Wischen sichtbar)
  const FKEY = { pe_max: "trailing_pe", rev_min: "revenue_growth", margin_min: "profit_margin", roe_min: "roe", div_min: "dividend_yield", r1y_min: "r1y", near_high: "near_high", risk_max: "risk_idx" };
  const act = Object.entries(FKEY).filter(([k]) => f[k] !== "" && f[k] != null).map(([, c]) => c);
  if (f.sort !== "name" && !act.includes(f.sort)) act.push(f.sort);
  const cols = [SCR_COLS[0], ...SCR_COLS.filter(([k]) => act.includes(k)), ...SCR_COLS.slice(1).filter(([k]) => !act.includes(k))];
  const missing = d.fund_n && d.fund_v2 < d.fund_n * 0.8;
  box.innerHTML = `<p class="page-sub" style="margin-top:14px">${rows.length} von ${d.rows.length} Aktien${d.eurusd ? ` · Euro-Kurse zum letzten Schlusskurs umgerechnet (z. B. 1 € = ${num(d.eurusd, 4)} $)` : ""}</p>
    ${missing ? `<div class="warn-line">Umsatzwachstum, Marge und Dividende werden gerade erst geladen (${d.fund_v2} von ${d.fund_n} Aktien). Der nächste Tageslauf holt den Rest.</div>` : ""}
    <article class="card"><div class="scroll-x"><table class="t scr-t"><thead><tr>${cols.map(([k, l]) => `<th data-sort="${k}" class="${f.sort === k ? "on" : act.includes(k) ? "act" : ""}">${l}${f.sort === k ? (f.dir < 0 ? " ↓" : " ↑") : ""}</th>`).join("")}</tr></thead>
    <tbody>${rows.slice(0, 200).map((r) => `<tr class="tap" data-t="${esc(r.ticker)}">${cols.map(([k]) => `<td>${cell[k](r)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
    ${rows.length > 200 ? `<p class="foot-note">Die ersten 200 angezeigt. Filter enger stellen für mehr Übersicht.</p>` : ""}</article>
    <p class="foot-note">Kennzahlen von Yahoo Finance, Stand ${esc(d.fund_date || "–")}, wöchentlich aktualisiert. Umsatzwachstum = letztes Quartal gegen Vorjahresquartal. Risikoklasse wie im Scanner: Tagesschwankung (ATR 14), Kurslücken und Börsenumsatz; ein naher Zahlen-Termin kommt erst im Signal dazu. Kurse vom letzten Schlusskurs. Ein Filter blendet Aktien ohne diesen Wert aus.</p>`;
  box.querySelectorAll("th[data-sort]").forEach((th) => th.addEventListener("click", () => {
    const k = th.dataset.sort; if (f.sort === k) f.dir = -f.dir; else { f.sort = k; f.dir = k === "name" ? 1 : -1; } scrSave(); drawScreener();
  }));
  box.querySelectorAll("tr[data-t]").forEach((tr) => tr.addEventListener("click", () => openStock(tr.dataset.t)));
}

// Ergebnis des KI-Screeners: dieselbe Tabelle, Spalten der gewählten Filter zuerst
function drawKi(box) {
  const k = S.ki, d = S.scrData;
  const p0 = (v) => (v == null ? "–" : num(v * 100, 1) + " %");
  const cl = (v) => (v == null ? "" : v >= 0 ? "pos" : "neg");
  const pc = (v) => `<span class="${cl(v)}">${pct(v, 0)}</span>`;
  const COLS = {
    name: ["Firma", (r) => `${esc(String(r.name).slice(0, 28))}<small>${esc(r.ticker)} · ${esc(r.country || "")}${r.signal ? ` · <b>Signal ${r.signal === "long" ? "Long" : "Short"}</b>` : ""}${r.own ? " · im Depot" : ""}${r.watch ? " · ★" : ""}</small>`],
    price_eur: ["Kurs €", (r) => num(r.price_eur)], cap_eur: ["Marktwert €", (r) => big(r.cap_eur, "€")],
    trailing_pe: ["KGV", (r) => (r.trailing_pe > 0 ? num(r.trailing_pe, 1) : "–")], forward_pe: ["KGV erw.", (r) => (r.forward_pe > 0 ? num(r.forward_pe, 1) : "–")],
    revenue_growth: ["Umsatzwachstum", (r) => p0(r.revenue_growth)],
    earnings_growth: ["Gewinnwachstum", (r) => p0(r.earnings_growth)],
    gross_margin: ["Bruttomarge", (r) => p0(r.gross_margin)], profit_margin: ["Nettomarge", (r) => p0(r.profit_margin)],
    operating_margin: ["Op. Marge", (r) => p0(r.operating_margin)], roe: ["EK-Rendite", (r) => p0(r.roe)],
    dividend_yield: ["Div.-Rendite", (r) => (r.dividend_yield == null ? "–" : nf(2).format(r.dividend_yield * 100) + " %")],
    payout_ratio: ["Ausschüttung", (r) => p0(r.payout_ratio)], debt_to_equity: ["Schulden/EK", (r) => num(r.debt_to_equity, 0)],
    ev_to_ebitda: ["EV/EBITDA", (r) => num(r.ev_to_ebitda, 1)], price_to_book: ["KBV", (r) => num(r.price_to_book, 1)], beta: ["Beta", (r) => num(r.beta, 2)],
    r1d: ["1 Tag", (r) => pc(r.r1d)], r1w: ["1 Woche", (r) => pc(r.r1w)], r1m: ["1 Monat", (r) => pc(r.r1m)], r3m: ["3 Monate", (r) => pc(r.r3m)],
    ytd: ["seit 1.1.", (r) => pc(r.ytd)], r1y: ["1 Jahr", (r) => pc(r.r1y)], mom: ["Mom. 12-1", (r) => pc(r.mom)],
    near_high: ["% vom 52W-Hoch", (r) => (r.near_high == null ? "–" : num(r.near_high, 0) + " %")],
    atr_pct: ["Schwankung/Tag", (r) => (r.atr_pct == null ? "–" : num(r.atr_pct, 1) + " %")], risk_idx: ["Risiko", (r) => riskBadge(r.risk)],
    sector: ["Sektor", (r) => esc(r.sector || "–")], industry: ["Branche", (r) => esc(r.industry || "–")],
  };
  const used = [...new Set([...(k.filters_raw || []).map((x) => x.field), k.sort_key].filter((x) => COLS[x] && x !== "name"))];
  const cols = ["name", ...used, ...["price_eur", "cap_eur", "trailing_pe", "r1y", "risk_idx"].filter((x) => !used.includes(x))];
  box.innerHTML = `<p class="page-sub" style="margin-top:14px">${k.rows.length} gezeigt von ${k.total} Treffern unter ${d.rows.length} Aktien</p>
    <article class="card"><div class="scroll-x"><table class="t scr-t"><thead><tr>${cols.map((c) => `<th class="${used.includes(c) ? "act" : ""}">${COLS[c][0]}</th>`).join("")}</tr></thead>
    <tbody>${k.rows.map((r) => `<tr class="tap" data-t="${esc(r.ticker)}">${cols.map((c) => `<td>${COLS[c][1](r)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
    ${!k.rows.length ? '<p class="empty">Keine Aktie passt zu allen Filtern. Frage lockerer stellen.</p>' : ""}</article>
    <p class="foot-note">Die Filter kommen von Claude, alle Zahlen aus deiner Datenbank (Kennzahlen von Yahoo Finance, Stand ${esc(k.fund_date || "–")}). Aktien ohne Wert für einen Filter fallen heraus. Keine Anlageberatung.</p>`;
  box.querySelectorAll("tr[data-t]").forEach((tr) => tr.addEventListener("click", () => openStock(tr.dataset.t)));
}

/* ---------- Suche ---------- */

const SEARCH_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5"/></svg>';
const FILTER_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M4 7h16M7 12h10M10 17h4"/></svg>';
const CHEV = '<svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m9.5 6 6 6-6 6"/></svg>';

// Eigenes Kürzel-Symbol statt Firmenlogo: Initialen auf neutralem Grund (Grün und Rot stehen nur für Gewinn und Verlust)
function mono(ticker, name) {
  const words = String(shortName(name) || ticker).replace(/[^\p{L}\p{N}& ]/gu, " ").split(/\s+/).filter((w) => w && !/^(inc|corp|ag|se|the|co|plc|n\.?v|class)$/i.test(w));
  const ini = (words.length > 1 && words[1].length > 1 && /^\p{Lu}/u.test(words[1]) ? words[0][0] + words[1][0] : (words[0] || ticker).slice(0, 2)).toUpperCase();
  return `<span class="mono" aria-hidden="true">${esc(ini)}</span>`;
}
const shortName = (n) => String(n || "").replace(/,?\s+(Inc\.?|Corporation|Corp\.?|Incorporated|AG|SE|plc|N\.V\.|Co\.|Holdings?|Ltd\.?|& Co\.? KGaA|KGaA)(\s|$).*$/i, "").replace(/\s*\(Class [A-Z]\)$/i, "").trim() || n;
const tickShort = (t) => String(t).replace(/\.DE$/, "");
const chg = (v, d = 2) => (v == null ? '<span class="chg mut">–</span>' : `<span class="chg ${v >= 0 ? "pos" : "neg"}"><i>${v >= 0 ? "▲" : "▼"}</i>${nf(d).format(Math.abs(v))} %</span>`);
const riskBadge = (c) => (c ? `<span class="rk rk${RISK.indexOf(c)}">${esc(c)}</span>` : '<span class="mut">–</span>');
const fold = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/ß/g, "ss");

function recentGet() { try { return JSON.parse(localStorage.getItem("fs.recent") || "[]"); } catch (e) { return []; } }
function recentAdd(t) { try { localStorage.setItem("fs.recent", JSON.stringify([t, ...recentGet().filter((x) => x !== t)].slice(0, 10))); } catch (e) {} }

async function renderSuche() {
  S.sq = S.sq || "";
  if (S.srisk == null) { try { S.srisk = localStorage.getItem("fs.srisk") || ""; } catch (e) { S.srisk = ""; } }
  view.innerHTML = `<div class="suche">
    <h1 class="page">Suche</h1><p class="page-sub" id="sq-sub">Aktien aus S&amp;P 500, Nasdaq 100 und den DAX-Indizes, dazu deine Sparplan-ETFs</p>
    <div class="sbar">
      <label class="sfield">${SEARCH_ICON}<input id="sq" type="search" enterkeyhint="search" autocomplete="off" autocorrect="off" spellcheck="false"
        placeholder="Name, Ticker, ISIN oder Sektor" value="${esc(S.sq)}"><button class="sclear" id="sq-x" aria-label="Suche leeren" ${S.sq ? "" : "hidden"}>${ICON.close}</button></label>
      <button class="sfilter" id="sq-f" aria-label="Aktien nach Kennzahlen filtern" title="Aktien nach Kennzahlen filtern">${FILTER_ICON}</button>
    </div>
    <div class="nfilter s-risk" id="sq-risk"></div>
    <div id="sq-body">${'<div class="skeleton" style="height:150px"></div>'.repeat(3)}</div></div>`;
  const inp = $("#sq");
  let t;
  inp.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { S.sq = inp.value; $("#sq-x").hidden = !S.sq; drawSuche(); }, 90); });
  inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { const first = $("#sq-body [data-t]"); if (first) first.click(); }
    if (e.key === "Escape" && inp.value) { e.stopPropagation(); inp.value = ""; S.sq = ""; $("#sq-x").hidden = true; drawSuche(); }
  });
  $("#sq-x").addEventListener("click", () => { inp.value = ""; S.sq = ""; $("#sq-x").hidden = true; drawSuche(); inp.focus(); });
  $("#sq-f").addEventListener("click", () => go("filter"));
  try {
    S.search = S.search || await api(`/api/search?${q()}`);
  } catch (e) { ($("#sq-body") || {}).innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (!$("#sq-body")) return;
  const d = S.search;
  if (d.date) $("#sq-sub").textContent = `${nf(0).format(d.rows.length)} Aktien und ${d.etfs.length} ETFs · Kurse vom ${new Date(d.date).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" })}, Schlusskurs`;
  drawRiskChips();
  drawSuche();
  if (S.sqFocus) { S.sqFocus = false; inp.focus(); }
}

function drawRiskChips() {
  const box = $("#sq-risk"); if (!box) return;
  const opts = [["", "alle"], ["niedrig", "niedrig"], ["mittel", "bis mittel"], ["hoch", "bis hoch"], ["profil", `wie mein Profil (bis ${riskLimit("profil")})`]];
  box.innerHTML = '<span class="s-lab">Risiko</span>' + opts.map(([v, l]) => `<button class="fchip ${(S.srisk || "") === v ? "on" : ""}" data-r="${v}">${esc(l)}</button>`).join("");
  box.querySelectorAll("[data-r]").forEach((b) => b.addEventListener("click", () => {
    S.srisk = b.dataset.r; try { localStorage.setItem("fs.srisk", S.srisk); } catch (e) {}
    drawRiskChips(); drawSuche();
  }));
}

function sucheIndex() {
  const d = S.search;
  if (!d._by) {
    d._by = new Map(d.rows.map((r) => [r.ticker, r]));
    for (const e of d.etfs) if (!d._by.has(e.ticker)) d._by.set(e.ticker, { ...e, etf: true });
    for (const r of d._by.values()) r._k = fold(`${r.name} ${shortName(r.name)}`);
  }
  return d._by;
}

function drawSuche() {
  const box = $("#sq-body"); if (!box || !S.search) return;
  const qs = (S.sq || "").trim();
  box.innerHTML = qs ? sucheResults(qs) : sucheHome();
  box.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => {
    recentAdd(b.dataset.t);
    const r = sucheIndex().get(b.dataset.t);
    openStock(b.dataset.t, r ? r.name : null);
  }));
  box.querySelectorAll("[data-cat]").forEach((b) => b.addEventListener("click", () => {
    S.sq = b.dataset.cat; $("#sq").value = S.sq; $("#sq-x").hidden = false; drawSuche(); window.scrollTo({ top: 0, behavior: "smooth" });
  }));
  box.querySelector("[data-open-raw]")?.addEventListener("click", (e) => { const tk = e.currentTarget.dataset.openRaw; recentAdd(tk); openStock(tk); });
  box.querySelector("[data-clear-recent]")?.addEventListener("click", () => { try { localStorage.removeItem("fs.recent"); } catch (e) {} drawSuche(); });
}

function sHead(title, goTo, extra = "") {
  return `<h2 class="s-head">${goTo ? `<button data-go="${goTo}">${title}${CHEV}</button>` : `<span>${title}</span>`}${extra}</h2>`;
}
function sTag(r) {
  return r.signal ? `<b class="s-tag sig">${r.signal === "long" ? "Long" : "Short"}</b>` : r.own ? '<b class="s-tag own">Depot</b>' : r.watch ? '<b class="s-tag">★</b>' : "";
}
function sRow(r, sub) {
  return `<button class="s-row" data-t="${esc(r.ticker)}">${mono(r.ticker, r.name)}
    <span class="s-name"><span>${esc(shortName(r.name))}${sTag(r)}</span><small>${sub ?? esc(tickShort(r.ticker) + (r.sector ? " · " + r.sector : "")) + (r.risk ? ` · Risiko ${esc(r.risk)}` : "")}</small></span>
    <span class="s-right">${r.price_eur != null || r.price != null ? `<span class="s-px">${num(r.price_eur ?? r.price)} €</span>` : ""}${chg(r.r1d)}</span></button>`;
}
function sChip(r, withChg = false) {
  return `<button class="s-chip" data-t="${esc(r.ticker)}">${mono(r.ticker, r.name)}<span>${esc(shortName(r.name))}</span>${withChg ? chg(r.r1d) : ""}</button>`;
}

function sucheHome() {
  const d = S.search, by = sucheIndex();
  const get = (ts) => ts.map((t) => by.get(t)).filter(Boolean);
  const recent = get(recentGet());
  // Bereiche hier aus allen Aktien gerechnet, damit der Risikofilter überall greift
  const rows = d.rows.filter((r) => riskOk(r, S.srisk));
  const top = (key, n, dir = -1, pred = () => true) => rows.filter((r) => r[key] != null && pred(r)).sort((a, b) => (a[key] - b[key]) * dir).slice(0, n).map((r) => r.ticker);
  d.gainers = top("r1d", 8).filter((t) => by.get(t).r1d > 0); d.losers = top("r1d", 8, 1).filter((t) => by.get(t).r1d < 0);
  d.popular = top("turnover_eur", 12);
  d.largest_us = top("cap_eur", 5, -1, (r) => r.market === "us"); d.largest_de = top("cap_eur", 5, -1, (r) => r.market === "de");
  const mine = rows.filter((r) => r.own || r.watch);
  const sig = rows.filter((r) => r.signal).sort((a, b) => (b.cap_eur || 0) - (a.cap_eur || 0));
  const chipRows = (list, withChg) => {
    const half = Math.ceil(list.length / 2);
    return `<div class="s-chips"><div>${list.slice(0, half).map((r) => sChip(r, withChg)).join("")}</div><div>${list.slice(half).map((r) => sChip(r, withChg)).join("")}</div></div>`;
  };
  let h = "";
  if (recent.length) h += sHead("Zuletzt angesehen", null, '<button class="s-mini" data-clear-recent>Leeren</button>') + `<div class="s-chips"><div>${recent.map((r) => sChip(r)).join("")}</div></div>`;
  if (!rows.length) h += `<div class="empty">${S.srisk ? "Keine Aktie in dieser Risikoklasse." : "Noch keine Kurse. Sie kommen mit dem ersten Tageslauf."}</div>`;
  if (mine.length) h += sHead("Depot und Watchlist", "watch") + chipRows(mine, true);
  if (sig.length) h += sHead("Aktuelle Signale", "signale") + chipRows(sig.slice(0, 12), true);
  const gl = (title, list) => `<div class="s-col"><div class="s-sub">${title}</div>${get(list).slice(0, 5).map((r) => sRow(r)).join("")}</div>`;
  if (d.gainers.length || d.losers.length) h += sHead("Gewinner und Verlierer", "heatmap", '<small class="s-note">heute</small>') + `<div class="s-cols">${gl("Gewinner", d.gainers)}${gl("Verlierer", d.losers)}</div>`;
  if (d.popular.length) h += sHead("Meistgehandelt", null, '<small class="s-note">nach Börsenumsatz der letzten 30 Tage</small>') + chipRows(get(d.popular), false);
  if (S.srisk) h = `<p class="foot-note" style="margin:0 4px 4px">Gefiltert auf Risikoklasse bis ${esc(riskLimit(S.srisk))}. ETFs und „Zuletzt angesehen“ sind ausgenommen.</p>` + h;
  if (d.largest_us.length || d.largest_de.length) h += sHead("Größte Aktien", "filter") + `<div class="s-cols"><div class="s-col"><div class="s-sub">USA</div>${get(d.largest_us).map((r) => sRow(r)).join("")}</div>
    <div class="s-col"><div class="s-sub">Deutschland</div>${get(d.largest_de).map((r) => sRow(r)).join("")}</div></div>`;
  if (d.etfs.length) h += sHead("ETFs für Sparpläne", "sparplaene") + `<div class="s-list">${d.etfs.map((e) =>
      sRow({ ...e, price_eur: e.price }, `${esc(tickShort(e.ticker))}${e.ter != null ? ` · Kosten ${num(e.ter, 2)} % im Jahr` : ""}`)).join("")}</div>`;
  h += sHead("Sektoren", "zinsen") + `<div class="s-cats">${d.sectors.filter((s) => s && s !== "Unbekannt").map((s) => `<button class="fchip" data-cat="${esc(s)}">${esc(s)}</button>`).join("")}</div>`;
  return h;
}

function sucheResults(qs) {
  const d = S.search, by = sucheIndex();
  const f = fold(qs), up = qs.toUpperCase();
  const scored = [];
  for (const r of by.values()) {
    if (!r.etf && !riskOk(r, S.srisk)) continue;
    const tk = r.ticker.toUpperCase(), ts = tickShort(tk);
    let s = 0;
    if (tk === up || ts === up) s = 100;
    else if (r.isin && r.isin === up) s = 95;
    else if (r.isin && up.length === 6 && r.isin.startsWith("DE") && r.isin.slice(5, 11) === up) s = 95;  // WKN
    else if (ts.startsWith(up) && up.length >= 2) s = 70;
    else if (r._k.startsWith(f) || fold(shortName(r.name)).startsWith(f)) s = 80;
    else if (r._k.includes(" " + f)) s = 60;
    else if (r._k.includes(f) && f.length >= 3) s = 40;
    else if (f.length >= 3 && (fold(r.sector) === f || fold(r.industry) === f)) s = 30;
    else if (f.length >= 4 && (fold(r.sector).includes(f) || fold(r.industry).includes(f))) s = 20;
    if (s) scored.push([s + Math.log10((r.cap_eur || 1e8) / 1e8), r]);
  }
  scored.sort((a, b) => b[0] - a[0]);
  const cats = new Map();
  if (f.length >= 2) for (const r of d.rows) for (const c of [r.sector, r.industry]) if (c && c !== "Unbekannt" && fold(c).includes(f)) cats.set(c, (cats.get(c) || 0) + 1);
  let h = "";
  if (cats.size) h += `<div class="s-cats" style="margin-top:4px">${[...cats].sort((a, b) => b[1] - a[1]).slice(0, 8).map(([c, n]) => `<button class="fchip" data-cat="${esc(c)}">${esc(c)} <span class="mut">${n}</span></button>`).join("")}</div>`;
  if (!scored.length) {
    const raw = /^[A-Z0-9.\-^=]{1,12}$/.test(up) ? up : null;
    return h + `<div class="empty">Nichts gefunden für „${esc(qs)}“${S.srisk ? " mit diesem Risikofilter" : ""}.<br>Gesucht wird in Namen, Tickern, ISIN/WKN, Sektoren und Branchen.
      ${raw ? `<br><br><button class="btn ghost" data-open-raw="${esc(raw)}">${esc(raw)} als Yahoo-Ticker öffnen</button>` : ""}</div>`;
  }
  const n = scored.length;
  return h + `<p class="page-sub" style="margin:10px 4px 6px">${n === 1 ? "1 Treffer" : `${n} Treffer`}${n > 60 ? " · die ersten 60" : ""}</p>
    <div class="s-list">${scored.slice(0, 60).map(([, r]) => sRow(r, r.etf ? `${esc(tickShort(r.ticker))} · ETF` : undefined)).join("")}</div>`;
}

/* ---------- Gerüst ---------- */

function openSheet(html) {
  $("#sheet-body").innerHTML = html; $("#sheet").classList.add("open");
  $("#sheet-body").querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", () => { navigator.clipboard?.writeText(b.dataset.copy); toast("kopiert"); }));
  $("#sheet-body").querySelector("[data-close]")?.addEventListener("click", closeSheet);
  hydrateCharts($("#sheet-body"));
  hydrateTV($("#sheet-body"));
  $("#sheet-body").querySelectorAll("[data-cmp]").forEach(renderCompare);
  $("#sheet-body").querySelectorAll("[data-stock]").forEach(renderStock);
  $("#sheet-body").querySelectorAll("[data-einstieg]").forEach(renderEinstieg);
  $("#sheet-body").querySelectorAll("[data-ampel]").forEach(renderAmpel);
  $("#sheet-body").querySelectorAll("[data-einordnung]").forEach(renderEinordnung);
  $("#sheet-body").querySelectorAll("[data-buffett]").forEach(renderBuffett);
  $("#sheet-body").querySelectorAll("[data-watch]").forEach((b) => b.addEventListener("click", async () => {
    try { await api("/api/watch/add", { body: { profil: S.profile, ticker: b.dataset.watch } }); toast("Zur Watchlist hinzugefügt"); b.disabled = true; S.search = null; }
    catch (e) { toast(e.message); }
  }));
}
function closeSheet() {
  $("#sheet").classList.remove("open");
  $("#sheet-body").querySelectorAll("[data-tv],[data-cmp],[data-fin]").forEach((w) => { w._chart?.remove(); w._chart = null; });
}
$("#sheet").addEventListener("click", (e) => { if (e.target.id === "sheet") closeSheet(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeSheet(); });
// „alle … zeigen“ in Tabellen: als Listener statt onclick im HTML (die Content-Security-Policy erlaubt kein Inline-Skript)
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-show-all]"); if (!b) return;
  b.closest("article")?.querySelectorAll("[data-more]").forEach((x) => { x.hidden = false; });
  b.remove();
});

function save() { try { localStorage.setItem("fs.profile", S.profile || ""); localStorage.setItem("fs.tab", S.tab); localStorage.setItem("fs.last", JSON.stringify(S.last)); } catch (e) {} }

/* ---------- Sortieren (Watchlist, Depot, Signale): Wahl bleibt je Liste im Browser gespeichert ---------- */
function sortPref(list, def) {
  S.sorts = S.sorts || (() => { try { return JSON.parse(localStorage.getItem("fs.sort") || "{}"); } catch (e) { return {}; } })();
  if (!S.sorts[list]) S.sorts[list] = { ...def };
  return S.sorts[list];
}
function sortSave() { try { localStorage.setItem("fs.sort", JSON.stringify(S.sorts || {})); } catch (e) {} }
// Sortiert eine Kopie; get liefert den Wert, fehlende Werte stehen immer unten
function sortBy(arr, get, dir) {
  return arr.map((x, i) => [x, get(x), i]).sort((a, b) => {
    const x = a[1], y = b[1];
    if (x == null || Number.isNaN(x)) return y == null || Number.isNaN(y) ? a[2] - b[2] : 1;
    if (y == null || Number.isNaN(y)) return -1;
    const c = typeof x === "string" ? x.localeCompare(y, "de") : x - y;
    return (c || a[2] - b[2]) * (c ? dir : 1);
  }).map((t) => t[0]);
}
// Auswahl + Richtungsknopf für Kartenlisten (auf dem iPhone öffnet die Auswahl das native Menü)
function sortBar(id, opts, pref, vor = "", nach = "") {
  const auf = pref.dir >= 0;
  return `<div class="bar" id="${id}">${vor}<div class="lab"><label for="${id}-k">Sortieren</label><span class="sort2"><select class="pill-btn" id="${id}-k">${opts.map(([k, l]) => `<option value="${k}" ${pref.k === k ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
    <button class="pill-btn" id="${id}-d" type="button" aria-label="Richtung umkehren, jetzt ${auf ? "aufsteigend" : "absteigend"}" title="${auf ? "aufsteigend" : "absteigend"}, umkehren">${auf ? "↑" : "↓"}</button></span></div>${nach}</div>`;
}
function bindSortBar(id, pref, defDir, redraw) {
  $(`#${id}-k`)?.addEventListener("change", (e) => { pref.k = e.target.value; pref.dir = defDir(pref.k); sortSave(); redraw(); });
  $(`#${id}-d`)?.addEventListener("click", () => { pref.dir = -pref.dir; sortSave(); redraw(); });
}

async function refreshOverview() {
  S.overview = await api(`/api/overview?${S.profile ? q() : ""}`);
  if (S.build && S.overview.build && S.overview.build !== S.build) return location.reload();
  S.build = S.build || S.overview.build;
  if (S.overview.profile) S.profile = S.overview.profile.name;
  const sel = $("#profile");
  sel.innerHTML = (S.overview.profiles || []).map((n) => `<option ${n === S.profile ? "selected" : ""}>${esc(n)}</option>`).join("") || "<option>kein Profil</option>";
  // Roter Punkt nur, wenn wirklich etwas zu tun ist (Verkaufen oder Stop nachziehen)
  $("#heute-dot").hidden = !(S.overview.alerts || []).some((a) => !a.seen && (a.level === "sell" || a.kind === "stop"));
  if (S.overview.job?.running) pollJob();
  if (S.tab === "heute") renderHeute();
}

let visiblePriceRefresh = Promise.resolve();
function refreshVisiblePrices(tab) {
  const label = $("#view-price-status"), profile = S.profile;
  if (!label || !profile || !["depot", "watch"].includes(tab)) return;
  visiblePriceRefresh = visiblePriceRefresh.then(async () => {
    if (!label.isConnected || S.profile !== profile) return;
    label.textContent = "Kurse werden im Hintergrund geprüft …";
    try {
      const { changed, warning } = await api("/api/run/view-prices", { body: { profil: profile, scope: tab } });
      if (!label.isConnected || S.profile !== profile) return;
      label.textContent = warning || "";
      if (changed && tab === "depot") {
        await Promise.all([loadDepotDay(), loadDepotPositions(true)]);
      } else if (changed && tab === "watch") {
        await loadWatchRows(true);
      }
    } catch {
      if (label.isConnected) label.textContent = "Gespeicherte Kurse · Aktualisierung gerade nicht verfügbar";
    }
  });
}

// Depot und Watchlist: letzter Kurs alle 5 Sekunden bis 25 Werte, darüber jede Minute (Takt kommt vom Server),
// solange die Ansicht offen und sichtbar ist.
let livePoll = null;
function startLivePrices(tab) {
  clearTimeout(livePoll); livePoll = null;
  if (!["depot", "watch"].includes(tab)) return;
  const profile = S.profile;
  const tick = async () => {
    livePoll = null;
    if (S.tab !== tab || S.profile !== profile) return;
    let wait = 5;
    if (!document.hidden) {
      try {
        const r = await api("/api/run/live-prices", { body: { profil: profile, scope: tab } });
        if (!r.enabled) wait = 60;   // zu viele oder keine Werte: später erneut prüfen
        else {
          wait = r.interval || 5; S.liveInterval = wait;
          if (S.tab === tab && S.profile === profile) applyLiveQuotes(tab, r.quotes || {});
        }
      } catch { wait = 30; }
    }
    if (S.tab === tab && S.profile === profile) livePoll = setTimeout(tick, wait * 1000);
  };
  livePoll = setTimeout(tick, 1500);
}

// Live-Werte ohne Neuzeichnen: nur Text setzen, der sich wirklich geändert hat
function setText(el, text) { if (el && el.textContent !== text) el.textContent = text; return el; }
function patchHtml(box, html) {
  if (!box) return;
  const tpl = document.createElement("template"); tpl.innerHTML = html.trim();
  const walk = (a, b) => {
    if (a.nodeType !== b.nodeType || a.nodeName !== b.nodeName || a.childNodes.length !== b.childNodes.length) return false;
    if (a.nodeType === Node.TEXT_NODE) { if (a.data !== b.data) a.data = b.data; return true; }
    if (a.nodeType === Node.ELEMENT_NODE) {
      for (const k of ["style", "class"]) {
        const v = b.getAttribute(k);
        if (v !== a.getAttribute(k)) { if (v == null) a.removeAttribute(k); else a.setAttribute(k, v); }
      }
    }
    return [...a.childNodes].every((c, i) => walk(c, b.childNodes[i]));
  };
  const fresh = tpl.content;
  if (box.childNodes.length !== fresh.childNodes.length || ![...box.childNodes].every((c, i) => walk(c, fresh.childNodes[i]))) {
    box.innerHTML = html;   // Aufbau hat sich geändert (selten): dann doch komplett
  }
}

function applyLiveQuotes(tab, quotes) {
  const times = Object.values(quotes).map((q) => q.time).filter(Boolean).sort();
  if (!times.length) return;
  if (tab === "watch") {
    document.querySelectorAll("[data-live-price]").forEach((td) => {
      const q = quotes[td.dataset.livePrice];
      if (q && q.price != null) setText(td, `${num(q.price)} ${cur(q.currency)}`);
    });
    (S.watchRows || []).forEach((w) => {   // damit erneutes Sortieren die Live-Werte nimmt
      const q = quotes[w.ticker];
      if (q && q.price != null) { w.price = q.price; if (w.added_price) w.since_pct = (q.price / w.added_price - 1) * 100; }
    });
    document.querySelectorAll("[data-live-since][data-p0]").forEach((td) => {
      const q = quotes[td.dataset.liveSince];
      if (!q || q.price == null) return;
      const v = (q.price / +td.dataset.p0 - 1) * 100;
      setText(td, pct(v)); td.classList.toggle("up", v >= 0); td.classList.toggle("dn", v < 0);
    });
  } else {
    (S.positions || []).forEach((p, i) => {
      const q = quotes[p.ticker], card = document.querySelector(`#plist [data-p="${i}"]`);
      // Nur direkt gehaltene Long-Aktien/ETFs: bei Hebelprodukten ist der Basiswertkurs nicht der Positionskurs
      if (!q || q.price == null || !card || p.side !== "long" || p.role === "hebel" || q.currency !== p.currency || !p.entry) return;
      const fx = p.price ? p.price_eur / p.price : (p.fx || 1);
      p.price = q.price; p.price_eur = q.price * fx;
      p.pnl_pct = (p.price_eur / (p.entry * (p.fx_entry || 1)) - 1) * 100;
      p.value_eur = p.shares * p.price_eur;
      const set = (sel, text, wert) => {
        const el = setText(card.querySelector(sel), text);
        if (el && wert != null) for (const x of [el, el.parentElement]) if (x.matches("td, .ns")) { x.classList.toggle("up", wert >= 0); x.classList.toggle("dn", wert < 0); }
      };
      set("[data-live-pnl]", pct(p.pnl_pct), p.pnl_pct);
      set("[data-live-value]", eur(p.value_eur));
      set("[data-live-gain]", signEur(gainEur(p)), gainEur(p));
      card.querySelectorAll("[data-live-stop]").forEach((stop) => patchHtml(stop, stopLage(p)));
    });
    patchHtml($("#psum"), depotSummary(S.positions));
    document.querySelectorAll("[data-live-gruppe]").forEach((el) =>
      setText(el, gruppenWert((S.positions || []).filter((p) => isCore(p) === (el.dataset.liveGruppe === "basis")))));
  }
  const label = $("#view-price-status");
  const last = new Date(times[times.length - 1]);
  if (label && !isNaN(last)) setText(label, `Live-Kurse alle ${S.liveInterval || 5} s · letzter Kurs ${last.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })} Uhr (Yahoo, je nach Börse bis 15 Min. verzögert)`);
}

const PAGES = {
  heute: renderHeute,
  sparplaene: renderKernPage, planen: renderKernPage, einzahlung: renderKernPage, check: renderKernPage,
  depot: renderDepot, rendite: renderDepot, aktivitaet: renderDepot, verteilung: renderDepot, steuer: renderDepot, vermoegen: renderDepot,
  signale: () => renderSignale(), pruefung: renderPruefung, watch: renderWatch, lernen: renderLernen,
  heatmap: renderHeatmapPage, news: renderNews, termine: renderTermine, zinsen: renderZinsen,
  immobilie: renderRechner, kredit: renderRechner, ziel: renderRechner, budget: renderRechner, vorsorge: renderRechner, absicherung: renderRechner,
  suche: renderSuche, filter: renderFilter, profil: renderProfil,
};
// Mac-App (FindStocks.swift) rückt den Inhalt wegen der Fensterknöpfe 44 px nach unten; die Seitenleiste folgt
function markMacApp() {
  const app = $(".app");
  if (app) document.body.classList.toggle("macapp", parseFloat(getComputedStyle(app).paddingTop) >= 40);
}
window.addEventListener("load", markMacApp);
function go(tab) {
  markMacApp();
  if (!PAGES[tab]) tab = TOP[tab] ? (S.last[tab] || TOP[tab].pages[0][0]) : "heute";
  const top = topOf(tab);
  if (top) S.last[top] = tab;
  if (RECHNER_SEITEN.includes(tab)) S.last.rechner = tab;
  S.tab = tab; save();
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === top));
  $("#searchbtn").classList.toggle("active", tab === "suche" || tab === "filter");
  document.body.classList.toggle("on-suche", tab === "suche");
  window.scrollTo({ top: 0, behavior: "smooth" });
  PAGES[tab]();
  // Aktiven Unterteil sichtbar machen (am Handy ist die Leiste breiter als der Bildschirm)
  requestAnimationFrame(() => { const on = document.querySelector(".subnav button.on"); if (on) on.scrollIntoView({ inline: "center", block: "nearest" }); });
  refreshVisiblePrices(tab);
  startLivePrices(tab);
}

// Ein Tab öffnet die zuletzt benutzte Seite seines Bereichs; erneutes Tippen auf den offenen Tab springt zur ersten.
function goArea(k) {
  const first = TOP[k].pages[0][0], last = TOP[k].pages.some(([p]) => p === S.last[k]) ? S.last[k] : first;   // gemerkte Seite kann aus der alten Aufteilung stammen
  go(topOf(S.tab) === k ? first : last);
}
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
  const k = t.dataset.tab;
  goArea(k);
}));
for (const id of ["#searchbtn", "#topsearch"]) $(id).addEventListener("click", () => { S.sqFocus = true; go("suche"); });
// Unterteile (subnav) und Kacheln mit data-go wechseln die Seite
view.addEventListener("click", (e) => {
  const b = e.target.closest("[data-page], [data-go]");
  if (e.target.closest("[data-glossar]")) { showGlossar(); return; }
  if (!b || !view.contains(b) || e.target.closest("button:not([data-page]):not([data-go]), a, input, select")) return;
  go(b.dataset.page || b.dataset.go);
});
$("#profile").addEventListener("change", async (e) => { S.profile = e.target.value; S.scan = null; S.positions = null; S.scrData = null; S.search = null; save(); await refreshOverview(); go(S.tab); });
$("#gear").addEventListener("click", () => go("profil"));
// Neue Version auf dem Server (nach Update/Neustart): Seite neu laden, damit nie altes app.js rechnet
// Live: jede Minute Glocke aktualisieren und im News-Tab neue Schlagzeilen oben einblenden
// (der Server holt die Feeds alle 5 Minuten im Hintergrund)
setInterval(async () => {
  if (document.hidden) return;
  try {
    const v = await api(`/api/version?${q()}`);
    if (S.build && v.build !== S.build) return location.reload();
    if (v.unseen != null && S.overview && v.unseen !== S.overview.unseen) {
      S.overview.unseen = v.unseen;
      refreshOverview();
    }
  } catch (e) {}
  if (S.tab === "news" && $("#nl")) loadNews(false, true);
}, 60000);
document.addEventListener("visibilitychange", async () => {
  if (document.visibilityState !== "visible") return;
  try { const v = await api("/api/version"); if (S.build && v.build !== S.build) location.reload(); } catch (e) {}
});
/* ---------- Tastenkürzel (Mac-App und Browser; ⌘ am Mac, Strg sonst) ----------
   Die Mac-App zeigt dieselben Kürzel im Menü „Gehe zu“ und ruft dafür fsKey() auf. */
const AREAS = ["heute", "depot", "screener", "markt", "planen"];
const SHORTCUTS = [
  ["⌘ 1 bis 5", "Heute, Depot, Aktien-Ideen, Markt, Planen"],
  ["⌥ ⌘ → / ←", "nächste oder vorige Seite im Bereich"],
  ["⌘ K  oder  /", "Suche"],
  ["⌘ ,", "Einstellungen"],
  ["↑ / ↓", "durch die Zeilen einer Liste gehen"],
  ["Enter", "markierte Zeile öffnen"],
  ["Esc", "Fenster schließen"],
  ["?", "diese Übersicht"],
];
function showShortcuts() {
  openSheet(`<div class="sheet-head"><div><h2>Tastenkürzel</h2><p>Am Windows-PC Strg statt ⌘, Alt statt ⌥</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="keys">${SHORTCUTS.map(([k, t]) => `<div class="key-row"><kbd>${esc(k)}</kbd><span>${esc(t)}</span></div>`).join("")}</div>`);
}
// Nächster/voriger Unterteil im offenen Bereich, am Ende wieder von vorn
function stepPage(dir) {
  const top = topOf(S.tab);
  if (!top) return;
  const pages = TOP[top].pages.map(([p]) => p);
  go(pages[(pages.indexOf(S.tab) + dir + pages.length) % pages.length]);
}
function focusSearch() {
  closeSheet();
  if (S.tab === "suche" && $("#sq")) { $("#sq").focus(); $("#sq").select(); } else { S.sqFocus = true; go("suche"); }
}
// Pfeiltasten: sichtbare antippbare Zeilen der Seite (oder des offenen Fensters) der Reihe nach markieren
function stepRow(dir) {
  const root = $("#sheet").classList.contains("open") ? $("#sheet-body") : view;
  const rows = [...root.querySelectorAll("[data-t], .tap, .j-row")].filter((el) => el.offsetParent && !el.classList.contains("hm-t"));
  if (!rows.length) return false;
  const cur = rows.indexOf(document.activeElement);
  const next = rows[cur < 0 ? (dir > 0 ? 0 : rows.length - 1) : Math.min(rows.length - 1, Math.max(0, cur + dir))];
  if (!next.hasAttribute("tabindex") && !/^(BUTTON|A)$/.test(next.tagName)) next.tabIndex = -1;
  next.classList.add("kbd-focus");
  next.focus({ preventScroll: true });
  next.scrollIntoView({ block: "nearest", behavior: "smooth" });
  next.addEventListener("blur", () => next.classList.remove("kbd-focus"), { once: true });
  return true;
}
// Gemeinsamer Einstieg für Tastatur und Mac-Menü
window.fsKey = (cmd) => {
  if (/^area[1-5]$/.test(cmd)) { closeSheet(); goArea(AREAS[+cmd.slice(4) - 1]); }
  else if (cmd === "next") { closeSheet(); stepPage(1); }
  else if (cmd === "prev") { closeSheet(); stepPage(-1); }
  else if (cmd === "search") focusSearch();
  else if (cmd === "settings") { closeSheet(); go("profil"); }
  else if (cmd === "help") showShortcuts();
};
document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "") || document.activeElement?.isContentEditable;
  const mod = e.metaKey || e.ctrlKey;
  const k = e.key.toLowerCase();
  let cmd = null;
  if (mod && !e.altKey && !e.shiftKey && /^[1-5]$/.test(e.key)) cmd = "area" + e.key;
  else if (mod && e.altKey && e.key === "ArrowRight") cmd = "next";
  else if (mod && e.altKey && e.key === "ArrowLeft") cmd = "prev";
  else if ((mod && k === "k") || (e.key === "/" && !typing && !mod)) cmd = "search";
  else if (mod && e.key === ",") cmd = "settings";
  else if (e.key === "?" && !typing && !mod) cmd = "help";
  if (cmd) { e.preventDefault(); window.fsKey(cmd); return; }
  if (typing || mod || e.altKey) return;
  if ((e.key === "ArrowDown" || e.key === "ArrowUp") && stepRow(e.key === "ArrowDown" ? 1 : -1)) e.preventDefault();
  else if (e.key === "Enter" && document.activeElement?.classList.contains("kbd-focus") && !/^(BUTTON|A)$/.test(document.activeElement.tagName)) {
    e.preventDefault(); document.activeElement.click();
  }
});

/* ---------- Aktualisierungs-Anzeige ---------- */
// Oben in der Leiste: läuft gerade ein Neuladen (Tageslauf, stündlicher Kursabruf, Backtest), mit Schritt und Spinner;
// danach "abgeschlossen um …" (grün, verschwindet nach 20 s) oder der Fehler (rot, bleibt bis zum Antippen).
// Fragt /api/job selbst ab, also auch bei Läufen, die der Server von allein startet.
const SYNC_NAME = { daily: "Tageslauf", prices: "Kursabruf", backtest: "Backtest", pruefung: "Kennzahlen" };
const sync = { seen: null, timer: null, hide: null };
const hhmm = (iso) => new Date(iso).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });

function syncDraw(j) {
  const el = $("#sync");
  if (!el) return;
  const name = SYNC_NAME[j.mode] || "Aktualisierung";
  clearTimeout(sync.hide);
  el.hidden = false;
  if (j.running) {
    el.className = "sync run";
    el.innerHTML = `<span class="spin"></span><span class="sync-t">${esc(name)} läuft</span><span class="sync-s">Lädt …</span>${j.step ? `<small>${esc(j.step)}</small>` : ""}`;
    el.title = `${name} läuft seit ${hhmm(j.started)} Uhr${j.step ? ": " + j.step : ""}`;
    return;
  }
  const mins = j.started && j.finished ? Math.round((new Date(j.finished) - new Date(j.started)) / 60000) : null;
  const dur = mins == null ? "" : mins < 1 ? " · unter 1 Min." : ` · ${mins} Min.`;
  if (j.error) {
    el.className = "sync err";
    el.innerHTML = `<span class="sync-ic">!</span><span class="sync-t">${esc(name)} fehlgeschlagen</span><span class="sync-s">Fehler</span><small>${esc(j.error)}</small>`;
    el.title = `${name} um ${hhmm(j.finished || j.started)} Uhr fehlgeschlagen: ` + j.error + " (antippen zum Ausblenden)";   // title ist Text, kein HTML
    return;
  }
  el.className = "sync ok";
  el.innerHTML = `<span class="sync-ic">✓</span><span class="sync-t">${esc(name)} abgeschlossen ${hhmm(j.finished)} Uhr</span><span class="sync-s">Fertig ${hhmm(j.finished)}</span><small>${esc([j.warning, dur.slice(3)].filter(Boolean).join(" · "))}</small>`;
  el.title = `${name} erfolgreich abgeschlossen um ${hhmm(j.finished)} Uhr${dur}${j.warning ? ". Hinweis: " + j.warning : ""}`;
  sync.hide = setTimeout(() => { el.hidden = true; }, 20000);
}

async function syncCheck() {
  clearTimeout(sync.timer);
  let wait = 30000;
  try {
    if (!document.hidden) {
      const j = await api("/api/job");
      if (j && j.mode !== "view-prices" && j.started) {
        const key = j.started;
        if (j.running) {
          if (sync.seen !== key) { sync.seen = key; if (!S.overview?.job?.running) pollJob(); }   // Daten danach neu laden
          syncDraw(j);
          wait = 3000;
        } else if (j.finished && (sync.seen === key || Date.now() - new Date(j.finished) < 5 * 60000)) {
          if (sync.seen !== key + "|done") { sync.seen = key + "|done"; syncDraw(j); }   // Ende einmal melden
        }
      }
    }
  } catch { /* Server kurz weg: beim nächsten Mal erneut */ }
  sync.timer = setTimeout(syncCheck, wait);
}
$("#sync")?.addEventListener("click", (e) => { if (!e.currentTarget.classList.contains("run")) e.currentTarget.hidden = true; });
document.addEventListener("visibilitychange", () => { if (!document.hidden) syncCheck(); });

(async () => {
  try { await refreshOverview(); } catch (e) { view.innerHTML = `<div class="empty">Server nicht erreichbar: ${esc(e.message)}</div>`; return; }
  go(S.overview?.profile ? S.tab : "heute");
  syncCheck();
})();
