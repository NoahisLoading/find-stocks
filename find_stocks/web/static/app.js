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
  depot: { title: "Depot", sub: "Alles, was dir gehört: ETF-Basis, Sparpläne und Einzelaktien", pages: [["depot", "Übersicht"], ["sparplaene", "Sparpläne"], ["aktivitaet", "Buchungen"], ["verteilung", "Verteilung"], ["steuer", "Steuer"], ["termine", "Termine"], ["vermoegen", "Gesamtvermögen"]] },
  screener: { title: "Aktien-Ideen", sub: "Kaufsignale für Einzelaktien, der kleine Teil neben deiner ETF-Basis", pages: [["signale", "Signale"], ["pruefung", "Prüfung"], ["watch", "Watchlist"], ["lernen", "Auswertung"]] },
  markt: { title: "Markt", sub: "Was draußen passiert", pages: [["heatmap", "Heatmap"], ["news", "News"], ["zinsen", "Zinsen & Konjunktur"]] },
  planen: { title: "Planen", sub: "Aufteilung, Einzahlungen und Rechner, alles mit deinen Annahmen", pages: [["planen", "Aufteilung"], ["einzahlung", "Einzahlung"], ["check", "Kosten-Check"],
    ["immobilie", "Immobilie"], ["kredit", "Kredit"], ["ziel", "Ziel"], ["budget", "Budget"], ["vorsorge", "Vorsorge"], ["absicherung", "Absicherung"]] },
};
const OLD_PAGES = { start: "heute", markt: "heatmap", kaufmiete: "immobilie", vermietung: "immobilie", kern: "planen" };   // gespeicherte Seiten aus der Zeit vor dem Umbau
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
const GLOSSAR_AREAS = ["depot", "screener", "planen"];
const GLOSSAR = [
  ["ETF-Basis", "Der große, ruhige Teil deines Geldes: Welt-ETF über Sparpläne und ETF-Käufe. Er läuft einfach weiter."],
  ["Einzelaktien", "Der kleine Teil für die Kaufsignale der App: Cash des Profils plus Aktien und Knock-outs. Er darf eine selbst gesetzte Grenze nicht überschreiten."],
  ["Grenze", "Höchstanteil der Einzelaktien am Ganzen. Liegen sie darüber, geht neues Geld in die ETF-Basis und im Dezember wird umgeschichtet."],
  ["200-Tage-Linie (MA200)", "Durchschnittskurs der letzten 200 Handelstage. Liegt der Index darüber, gilt der Trend als intakt."],
  ["Index-Ampel", "Eine Einstellung im Profil: keine neuen Käufe, solange der Index unter seiner 200-Tage-Linie liegt."],
  ["Konjunktur-Ampel", "Monatlicher Hinweis aus Arbeitslosigkeit und S&P-500-Trend. „Risiko aus“ erst, wenn beides schlecht ist. Nur Information für die ETF-Basis."],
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
const num = (v, d = 2) => (v == null || Number.isNaN(v) ? "–" : nf(d).format(v));
const eur = (v) => (v == null ? "–" : nf(2).format(v) + " €");
const pct = (v, d = 1) => (v == null ? "–" : (v > 0 ? "+" : "") + nf(d).format(v) + " %");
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
    <path d="${area}" fill="url(#${id})"/>${line(stop, "#e5544f", "3 4")}${line(target, "#86d3a6", "2 5")}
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
  return `<div class="sub"><div class="sub-title">Technik ${ICON.arrow}</div><div class="rows">
    ${row("RSI 14", rsiTxt(t.rsi14))}${row("MACD (12/26/9)", macdTxt)}
    ${row("Abstand MA50", pc(t.dist_ma50))}${row("Abstand MA200", pc(t.dist_ma200))}
    ${row("Unter 52-Wochen-Hoch", t.below_high_pct == null ? null : nf(1).format(t.below_high_pct) + " %")}
    ${row("Momentum 12-1", t.mom_12_1 == null ? null : pct(t.mom_12_1 * 100))}
    ${row("Volumen vs. 20 Tage", t.vol_ratio == null ? null : nf(1).format(t.vol_ratio) + "×")}
    ${row("ATR (Tagesschwankung)", t.atr_pct == null ? null : nf(1).format(t.atr_pct) + " %")}
  </div>
  <p class="reason" style="padding:0">RSI und MACD zählen nicht im Ranking. Einzige Regel aus dem Backtest: Ausbrüche mit RSI über 80 werden nicht gekauft.</p></div>
  ${["gross_margin","roe","price_to_book","forward_pe","market_cap"].some((k) => t[k] != null) ? `<div class="sub"><div class="sub-title">Fundamental ${ICON.arrow}</div><div class="rows">
    ${row("Bruttomarge", ratio(t.gross_margin))}${row("Eigenkapitalrendite", ratio(t.roe))}${row("Gesamtkapitalrendite", ratio(t.roa))}
    ${row("KGV erwartet", t.forward_pe == null ? null : nf(1).format(t.forward_pe))}${row("Kurs/Buchwert", t.price_to_book == null ? null : nf(1).format(t.price_to_book))}
    ${row("Leerverkauft (Float)", ratio(t.short_pct_float))}${row("Beta", t.beta == null ? null : nf(2).format(t.beta))}
    ${row("Börsenwert", big(t.market_cap) ? big(t.market_cap) + " " + cur_ : null)}</div></div>` : ""}`;
}

function marketStatus(st) {
  if (!st) return status("unbekannt", "grey");
  if (!st.bull) return status("Bär", "red");
  if (st.nervous || st.rebound) return status("Bulle, nervös", "orange");
  return status("Bulle, ruhig", "green");
}

/* ---------- Start ---------- */

function marketCards(o) {
  const mk = o.markets || {};
  return `${["us", "de"].filter((m) => mk[m]).map((m) => `
  <article class="card">
    <div class="card-head"><div><h3 class="card-title">Marktlage ${m === "us" ? "USA" : "Deutschland"}</h3><div class="card-sub">${m === "us" ? "S&P 500 (SPY)" : "DAX"}</div></div>${marketStatus(mk[m])}</div>
    <div class="chips">
      <span class="chip ${mk[m].bull ? "green" : "red"}">${ICON.layers}${mk[m].bull ? "über" : "unter"} MA200</span>
      <span class="chip ${mk[m].nervous ? "orange" : "green"}">${ICON.signal}Vola ${num((mk[m].vol20 || 0) * 100, 0)} %</span>
      ${mk[m].rebound ? `<span class="chip orange">${ICON.shield}Crash-Gefahr Momentum</span>` : ""}
    </div>
  </article>`).join("")}${otherMarketsCard(mk)}`;
}
// Alle übrigen Märkte des Signal-Scans: je eine Zeile, gleiche Regel wie bei USA und Deutschland (Index gegen MA200)
const marketName = (m) => (MARKETS.find((x) => x[0] === m) || [m, String(m).toUpperCase()])[1];
const marketKnown = (st) => !!st && st.vol20 != null;
function otherMarketsCard(mk) {
  const keys = MARKETS.map((x) => x[0]).filter((m) => mk[m] && m !== "us" && m !== "de");
  if (!keys.length) return "";
  const known = keys.filter((m) => marketKnown(mk[m]));
  return `<article class="card">
    <div class="card-head"><div><h3 class="card-title">Marktlage übrige Märkte</h3><div class="card-sub">${known.filter((m) => mk[m].bull).length} von ${known.length} Vergleichsindizes über der 200-Tage-Linie</div></div></div>
    <div class="rows">${keys.map((m) => `<div class="row"><span class="k">${esc(marketName(m))}${marketKnown(mk[m]) ? ` <small class="mut">Vola ${num(mk[m].vol20 * 100, 0)} %</small>` : ""}</span><span class="v">${marketKnown(mk[m]) ? marketStatus(mk[m]) : status("keine Daten", "grey")}</span></div>`).join("")}</div>
  </article>`;
}
function ratesCard(o) {
  const rt = o.rates || {}, mac = o.macro || {};
  return `<article class="card">
    <div class="card-head"><div><h3 class="card-title">Zinsen, Kredit, Inflation</h3><div class="card-sub">Euroraum und USA · Quellen: EZB, FRED, Yahoo</div></div>${mac.caution || rt.eu_stress ? status("Vorsicht", "orange") : mac.available || rt.available ? status("ruhig", "green") : status("keine Daten", "grey")}</div>
    <div class="scroll-x"><table class="t rates-t"><thead><tr><th></th><th>Euroraum</th><th>USA</th></tr></thead><tbody>
      <tr><td>Leitzins</td><td>${rt.ecb != null ? num(rt.ecb) + " %" : "–"}${rt.ecb_change_6m ? ` <small class="mut">${rt.ecb_change_6m > 0 ? "+" : ""}${num(rt.ecb_change_6m)} in 6 M</small>` : ""}</td><td>${rt.fed != null ? num(rt.fed) + " %" : "–"}</td></tr>
      <tr><td>Anleihe 10 Jahre</td><td>${rt.eu10 != null ? num(rt.eu10) + " %" : rt.bund10 != null ? num(rt.bund10) + " % <small class=mut>(Bund, Monat)</small>" : "–"}</td><td>${mac.us10y != null ? num(mac.us10y) + " %" : "–"}${mac.rates_rising ? ' <small class="neg">steigend</small>' : ""}</td></tr>
      <tr><td>Zinskurve 10J − 3M</td><td class="${rt.eu_curve < 0 ? "neg" : ""}">${rt.eu_curve != null ? (rt.eu_curve > 0 ? "+" : "") + num(rt.eu_curve) + " PP" : "–"}</td><td class="${mac.curve_inverted ? "neg" : ""}">${mac.curve != null ? (mac.curve > 0 ? "+" : "") + num(mac.curve) + " PP" : "–"}</td></tr>
      <tr><td>Hochzins-Spread</td><td class="${rt.eu_stress ? "neg" : ""}">${rt.hy_eu != null ? num(rt.hy_eu) + " PP" : "–"}${rt.hy_eu_change_3m != null ? ` <small class="mut">${rt.hy_eu_change_3m > 0 ? "+" : ""}${num(rt.hy_eu_change_3m)} in 3 M</small>` : ""}</td><td class="${mac.credit_stress ? "neg" : ""}">${rt.hy_us != null ? num(rt.hy_us) + " PP" : mac.credit_stress ? "Stress" : "–"}${rt.hy_us_change_3m != null ? ` <small class="mut">${rt.hy_us_change_3m > 0 ? "+" : ""}${num(rt.hy_us_change_3m)} in 3 M</small>` : ""}</td></tr>
      <tr><td>Inflation (Vorjahr)</td><td>${rt.infl_eu != null ? num(rt.infl_eu, 1) + " %" : "–"}</td><td>${rt.infl_us != null ? num(rt.infl_us, 1) + " %" : "–"}</td></tr>
      <tr><td>Angst-Index VIX</td><td>–</td><td class="${mac.vix_high ? "neg" : ""}">${num(mac.vix, 1)}</td></tr>
    </tbody></table></div>
    <p class="foot-note" style="margin:8px 0 0">Nur Information: „Vorsicht“ macht die Positionslimits eine Stufe enger. Das ist nicht getestet; als Ampel allein schützten Zinskurve und Kreditaufschlag im Test (Runde 11) nicht. Getestet ist nur die Konjunktur-Ampel.</p>
    ${rt.available ? "" : '<p class="foot-note" style="margin:8px 0 0">Euro-Zinsen kommen mit dem nächsten Tageslauf (FRED und EZB).</p>'}
  </article>`;
}
// Konjunktur-Ampel (im Code makro_ampel): Hinweis für die ETF-Basis, steht unter Markt › Zinsen & Konjunktur
const dmy = (iso) => (iso ? String(iso).slice(0, 10).split("-").reverse().join(".") : "–");
function makroCard(o) {
  const amp = o.makro_ampel || {};
  if (!amp.available) return "";
  return `<article class="card">
    <div class="card-head"><div><h3 class="card-title">Konjunktur-Ampel</h3><div class="card-sub">Arbeitslosigkeit + Trend · für die ETF-Basis · nur Hinweis</div></div>${amp.risk_off ? status("Risiko aus", "red") : status("Risiko an", "green")}</div>
    <div class="chips">
      <span class="chip ${amp.unrate_rising ? "orange" : "green"}">${ICON.layers}Arbeitslosigkeit ${num(amp.unrate, 1)} % ${amp.unrate_rising ? "steigt" : "stabil"} <small class="mut">(Ø 12 M ${num(amp.unrate_mean12, 1)} %)</small></span>
      <span class="chip ${amp.index_below ? "orange" : "green"}">${ICON.signal}S&amp;P 500 ${amp.index_below ? "unter" : "über"} 200-Tage-Linie</span>
    </div>
    <p class="card-sub" style="margin-top:10px;line-height:1.5">${esc(amp.text)}. Risiko aus erst, wenn beides zutrifft. ${esc(amp.evidence)}</p>
    ${amp.decided_on ? `<p class="foot-note" style="margin:6px 0 0">Monatsentscheid vom ${dmy(amp.decided_on)} (Schluss des letzten Handelstags im Monat), gilt bis zur nächsten Prüfung am ${dmy(amp.next_check)}.${amp.today ? ` Tageswert ${dmy(amp.today.date)} nur zur Info: ${esc(amp.today.text)}.` : ""}</p>` : ""}
    ${amp.info ? `<p class="foot-note" style="margin:6px 0 0">Nur zur Info, allein im Test ohne Schutz: Sahm-Regel ${amp.info.sahm != null ? num(amp.info.sahm, 2) : "–"} (Warnung ab 0,5) · Baa-Aufschlag ${amp.info.baa != null ? num(amp.info.baa) + " PP" : "–"} · Zinskurve 10J − 3M ${amp.info.curve != null ? num(amp.info.curve) + " PP" : "–"}</p>` : ""}
  </article>`;
}
function tageslaufCard(o) {
  const job = o.job || {};
  return `<article class="card">
    <div class="card-head"><div><h3 class="card-title">Tageslauf</h3><div class="card-sub" id="job-sub">${job.running ? esc(job.step) : o.last_auto ? "zuletzt " + new Date(o.last_auto).toLocaleString("de-DE") + (o.last_auto_seconds ? ` · Dauer ${Math.max(1, Math.round(o.last_auto_seconds / 60))} Min.` : "") : "noch nicht gelaufen"}</div></div>${job.running ? '<span class="spin"></span>' : ""}</div>
    <p class="card-sub" style="margin-top:12px;line-height:1.5">Der Tageslauf lädt alle Märkte, prüft Positionen und sucht neue Signale. ${job.error ? '<span class="neg">' + esc(job.error) + "</span>" : ""}</p>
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

/* ---------- Heute: Cockpit mit Depot, Hinweisen, Positionen, Signalen, Watchlist und Terminen ---------- */
async function renderHeute() {
  const o = S.overview;
  if (!o || !o.profile) {
    view.innerHTML = `<h1 class="page">Willkommen</h1><p class="page-sub">Lege zuerst ein Profil mit Startkapital an.</p>${profileForm()}`;
    bindProfileForm(); return;
  }
  const job = o.job || {}, mk = o.markets || {}, amp = o.makro_ampel || {};
  const isTodo = (a) => a.level === "sell" || a.kind === "stop" || a.kind === "verkauf";
  const todo = (o.alerts || []).filter((a) => isTodo(a) && !a.seen).slice(0, 6);
  const other = (o.alerts || []).filter((a) => !todo.includes(a)).slice(0, 8);
  const hour = new Date().getHours();
  const lastRun = job.running ? esc(job.step) : o.last_auto ? "zuletzt " + new Date(o.last_auto).toLocaleString("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) + " Uhr" : "noch nicht gelaufen";
  const others = MARKETS.map((x) => x[0]).filter((m) => m !== "us" && m !== "de" && marketKnown(mk[m]));
  const marketLine = ["us", "de"].filter((m) => mk[m]).map((m) => `<span class="chip ${mk[m].bull ? (mk[m].nervous ? "orange" : "green") : "red"}" title="${esc(mk[m].text || "")}">${ICON.layers}${m === "us" ? "USA" : "DAX"} ${mk[m].bull ? "über" : "unter"} 200-Tage-Linie${mk[m].nervous ? ", nervös" : ""}</span>`).join("")
    + (others.length ? `<span class="chip" title="Übrige Märkte: ${esc(others.map((m) => `${marketName(m)} ${mk[m].bull ? "über" : "unter"}`).join(", "))}">${ICON.layers}Übrige Märkte: ${others.filter((m) => mk[m].bull).length} von ${others.length} über 200-Tage-Linie</span>` : "")
    + (amp.available ? `<span class="chip ${amp.risk_off ? "red" : "green"}">${ICON.signal}Konjunktur-Ampel ${amp.risk_off ? "Risiko aus" : "Risiko an"}</span>` : "");
  const p = o.profile, tax = o.tax || {};
  const kpi = (k, v) => `<div><span class="mut">${k}</span><b>${v}</b></div>`;
  const cardHead = (title, sub, go, label) => `<div class="card-head"><div><h3 class="card-title">${title}</h3><div class="card-sub">${sub}</div></div>
    ${go ? `<button class="pill-btn cp-more" data-go="${go}" type="button">${label}${ICON.arrow}</button>` : ""}</div>`;
  view.innerHTML = `
  <h1 class="page">Guten ${hour < 11 ? "Morgen" : hour < 18 ? "Tag" : "Abend"}</h1>
  <p class="page-sub">${o.last_price_date ? `Kurse bis ${esc(o.last_price_date)}` : "Noch keine Kurse geladen"} · Tageslauf <span id="job-sub">${lastRun}</span></p>
  <div class="quick">
    <button class="pill-btn" id="quick-prices" ${job.running ? "disabled" : ""}>${ICON.refresh} Kurse aktualisieren</button>
    <button class="pill-btn" data-go="sparplaene">Sparpläne</button>
    <button class="pill-btn" id="h-import">Abrechnung einlesen</button>
    <button class="pill-btn" data-go="watch" title="Kursalarme setzt du in der Watchlist">Kursalarm</button>
  </div>
  <div class="cockpit-top">
  <article class="card tap" data-go="depot" id="h-total">
    <div class="card-head"><div><h3 class="card-title">Depot ${esc(p.name)}</h3><div class="card-sub">${esc(o.tariff || "")}</div></div>${ICON.arrow}</div>
    <div class="split" style="margin-top:12px"><div><span id="h-big">${bigNumber(o.equity, "€", 2)}</span><div class="big-label" id="h-total-sub">Depot</div></div>
      <div style="text-align:right">${status(pct(o.pnl_pct), o.pnl_pct >= 0 ? "green" : "red")}<div class="big-label">Depot seit Start</div></div></div>
    <div class="kpis cp-kpis">${kpi("Cash", eur(p.cash))}${kpi("Investiert", eur(o.invested))}${kpi("Startkapital", eur(p.capital))}${kpi("Freibetrag übrig", eur(tax.allowance_left))}</div>
    <div id="h-kern"></div>
    <div class="chips cp-markets" data-go="zinsen" title="Mehr unter Markt › Zinsen &amp; Konjunktur">${marketLine || '<span class="mut">Noch keine Marktdaten</span>'}</div>
  </article>
  <article class="card" id="h-alerts">
    <div class="card-head"><div><h3 class="card-title">Zu tun</h3><div class="card-sub">${todo.length ? todo.length + " offen" : "nichts offen"}</div></div></div>
    <div style="margin-top:8px">${todo.length ? todo.map(alertRow).join("") : '<p class="reason" style="padding:0">Keine Regel ausgelöst. Ausgelöste Regeln und neue Stops erscheinen hier.</p>'}</div>
    ${other.length ? `<details class="more-alerts" ${todo.length || innerWidth < 980 ? "" : "open"}><summary>Weitere Hinweise (${other.length}${o.unseen ? `, ${o.unseen} neu` : ""}): Signale, Markt, Infos</summary>${other.map(alertRow).join("")}</details>` : ""}
  </article>
  </div>
  <article class="card" id="h-verlauf">${cardHead("Depot gegen Welt-ETF", "gleiche Einzahlungen im ETF angelegt", "depot", "Rendite")}
    <div id="h-verlauf-body"><div class="skeleton" style="height:150px"></div></div></article>
  <div class="cockpit">
    <div class="cp-col">
      <article class="card" id="h-pos">${cardHead("Offene Positionen", `${o.positions ?? 0} im Depot`, "depot", "Depot")}
        <div id="h-pos-rows"><div class="skeleton" style="height:90px"></div></div></article>
      <article class="card" id="h-sig">${cardHead("Signale", "aus dem letzten Scan", "signale", "Alle")}
        <div id="h-sig-rows"><div class="skeleton" style="height:90px"></div></div></article>
    </div>
    <div class="cp-col">
      <article class="card" id="h-watch">${cardHead("Watchlist", "Kurs heute und seit Aufnahme", "watch", "Watchlist")}
        <div id="h-watch-rows"><div class="skeleton" style="height:60px"></div></div></article>
      <article class="card" id="h-dates">${cardHead("Nächste Termine", "Sparplan, Zahlen, Dividenden", "termine", "Alle")}
        <div class="rows" id="h-dates-rows"><div class="skeleton" style="height:60px"></div></div></article>
    </div>
  </div>
  <p class="foot-note">${esc(o.disclaimer)}</p>`;
  bindTageslauf();
  $("#h-import").addEventListener("click", openTrImport);
  $("#h-alerts").addEventListener("click", markSeen);
  const profile = S.profile;
  const here = () => S.tab === "heute" && S.profile === profile && $("#h-total");
  // Jede Karte lädt für sich: eine langsame Quelle (Scan) hält die anderen nicht auf
  api(`/api/positions?${q()}`).then((ps) => { if (here()) { S.positions = ps; drawHeutePositions(ps); } })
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
      $("#h-total-sub").textContent = `Gesamt · Depot ${eur(o.equity)} plus Sparpläne ${eur(plans.value)}`;
    }
    $("#h-kern").innerHTML = `<div class="kbar" role="img" aria-label="Aufteilung"><i style="width:${n.total > 0 ? 100 - (sp || 0) : 100}%;background:${C_CORE}"></i><i style="width:${sp || 0}%;background:${C_SCR}"></i>
        <b class="kmark" style="left:${100 - st.max_pct}%"></b></div>
      <div class="cmp-legend"><span><i style="background:${C_CORE}"></i>ETF-Basis ${sp != null ? num(100 - sp, 0) + " %" : "–"}</span><span><i style="background:${C_SCR}"></i>Einzelaktien ${sp != null ? num(sp, 0) + " %" : "–"}</span><span>Grenze Einzelaktien ${num(st.max_pct, 0)} %</span></div>
      ${st.max_pct_own && sp != null && sp > st.max_pct + 0.05 ? `<p class="warn-line" style="margin-top:8px">Einzelaktien über deiner Grenze. Die Rechnung dazu steht unter Planen › Aufteilung.</p>` : ""}`;
  }
  const dated = [];
  (plans?.plans || []).forEach((pl) => pl.next && dated.push({ date: pl.next, text: `Sparplan ${esc(pl.name)} · ${eur(pl.amount)}`, tag: "Sparplan" }));
  (Array.isArray(cal) ? cal : cal.events || []).forEach((e) => e.date && dated.push({ date: e.date, text: `${esc(e.kind || "Termin")} · ${esc(e.name || e.ticker || "")}`,
    tag: { depot: "Depot", watch: "Watchlist", signal: "Signal", makro: "Markt" }[e.group] || "" }));
  dated.sort((x, y) => String(x.date).localeCompare(String(y.date)));
  $("#h-dates-rows").innerHTML = dated.length ? dated.slice(0, 8).map((d) => `<div class="row"><span class="k">${d.text}${d.tag ? ` <small class="mut">${esc(d.tag)}</small>` : ""}</span><span class="v">${dayFmt(d.date, false)}</span></div>`).join("")
    : '<div class="empty" style="padding:10px 0">Keine Termine in den nächsten Wochen.</div>';
}

// Depotverlauf gegen den Welt-ETF mit denselben Einzahlungen (Daten wie Depot › Rendite)
function drawHeuteVerlauf(r, key) {
  const box = $("#h-verlauf-body");
  if (!box) return;
  const s = r.series;
  if (!s || !s.etf || !r.periods.length) {
    box.innerHTML = `<div class="empty" style="padding:10px 0">${esc(s && !s.etf ? "Für den Welt-ETF sind noch keine Kurse geladen." : r.note)}</div>`;
    return;
  }
  const sel = r.periods.find((p) => p.key === key) || r.periods.find((p) => p.key === "start") || r.periods.at(-1);
  const idx = s.dates.map((d, i) => i).filter((i) => s.dates[i] >= sel.start && s.dates[i] <= sel.end);
  const e = sel.etf, diff = e ? sel.value_end - e.value_end : null, cls = (v) => (v == null ? "" : v >= 0 ? "up" : "dn");
  box.innerHTML = `<div class="btn-row" style="margin-top:8px;flex-wrap:wrap">${r.periods.map((p) => `<button class="pill-btn${p.key === sel.key ? " on" : ""}" data-hk="${p.key}" aria-pressed="${p.key === sel.key}" type="button">${esc(p.label)}</button>`).join("")}</div>
    <div class="kpis cp-kpis">
      <div><span class="mut">Depot</span><b class="${cls(sel.ttwror)}">${pct(sel.ttwror * 100)}</b></div>
      <div><span class="mut">${esc(r.etf_name)}</span><b class="${cls(e?.ttwror)}">${e?.ttwror == null ? "–" : pct(e.ttwror * 100)}</b></div>
      <div><span class="mut">Abstand zum ETF heute</span><b class="${cls(diff)}">${diff == null ? "–" : (diff > 0 ? "+" : "") + eur(diff)}</b></div></div>
    <div class="proj" id="h-vchart"></div>
    <div class="cmp-legend"><span><i style="background:rgba(255,255,255,.85)"></i>Depot ${eur(sel.value_end)}</span><span><i style="background:rgba(255,255,255,.45)"></i>Welt-ETF ${e ? eur(e.value_end) : "–"}</span></div>`;
  box.querySelectorAll("[data-hk]").forEach((b) => b.addEventListener("click", () => drawHeuteVerlauf(r, b.dataset.hk)));
  const lbl = idx.map((i) => new Date(s.dates[i]).toLocaleDateString("de-DE", idx.length > 70 ? { month: "short", year: "2-digit" } : { day: "2-digit", month: "2-digit" }));
  drawLines($("#h-vchart"), lbl, [{ v: idx.map((i) => s.etf[i]), c: "rgba(255,255,255,.45)", dash: true }, { v: idx.map((i) => s.value[i]), c: "rgba(255,255,255,.85)" }], { fit: true });
}

// Positionen kompakt: Kursverlauf, Ergebnis und die Lage zwischen Stop und Ziel
function drawHeutePositions(ps) {
  const box = $("#h-pos-rows");
  if (!box) return;
  if (!ps.length) {
    box.innerHTML = `<div class="empty" style="padding:10px 0">Noch keine offenen Positionen.
      <div class="btn-row" style="justify-content:center;margin-top:12px"><button class="btn ghost" data-page="signale" type="button">Zu den Signalen</button></div></div>`;
    return;
  }
  const offen = ps.filter((x) => x.data_issue).length;   // „nichts offen“ wäre sonst falsch beruhigend
  if (offen && !$("#h-ungeprueft")) $("#h-alerts .card-sub")?.insertAdjacentHTML("afterend", `<div class="warn-line" id="h-ungeprueft">${offen} Position${offen === 1 ? "" : "en"} nicht geprüft: Kursdaten fehlen oder sind nicht verlässlich. Kurs und Stop beim Broker prüfen.</div>`);
  box.innerHTML = ps.map((x, i) => {
    const target = x.tp1 ?? x.tp2, long = x.side !== "short";
    const dist = x.stop != null && x.price ? (long ? x.price - x.stop : x.stop - x.price) / x.price * 100 : null;
    return `<div class="cp-row tap" data-hp="${i}">
      <div class="cp-name"><b>${esc(x.ticker)}</b> ${actionStatus(x)}<div class="mut">${esc(String(x.name ?? "").slice(0, 34))} · ${num(x.shares, x.shares % 1 ? 3 : 0)} Stk · seit ${shortDate(x.entry_date)}</div></div>
      <div class="cp-spark" data-chart="${esc(x.ticker)}" ${x.stop != null ? `data-stop="${x.stop}"` : ""} ${target ? `data-target="${target}"` : ""}><svg class="spark"></svg></div>
      <div class="cp-res"><b class="${x.pnl_pct == null ? "" : x.pnl_pct >= 0 ? "up" : "dn"}">${pct(x.pnl_pct)}</b><span class="mut">${x.value_eur != null ? eur(x.value_eur) : "kein Kurs"}</span></div>
      ${x.data_issue ? `<div class="warn-line cp-range">${esc(x.data_issue)}</div>` : ""}
      ${x.stop != null ? `<div class="cp-range">${rangeBar(x.stop, x.price, target, x.side, ["Stop " + num(x.stop) + (dist != null ? ` · ${num(dist, 1)} % entfernt` : ""), target ? "Ziel " + num(target) : exitName(x.horizon)])}</div>` : ""}
    </div>`;
  }).join("");
  box.querySelectorAll("[data-hp]").forEach((el) => el.addEventListener("click", () => openPosition(ps[+el.dataset.hp])));
  hydrateCharts(box);
}

// Signale kompakt: was die Regel heute zeigt, ohne Stückzahl (die rechnet jeder im Signal-Blatt selbst)
function drawHeuteSignals(sc) {
  const box = $("#h-sig-rows");
  if (!box) return;
  const all = sc?.cands || [], ok = all.filter((c) => c.rule_ok !== false), off = all.filter((c) => c.rule_ok === false);
  const why = {};
  off.forEach((c) => { const k = c.rule_note || "Regel greift heute nicht"; why[k] = (why[k] || 0) + 1; });
  const sub = $("#h-sig .card-sub");
  if (sub && sc?.time) sub.textContent = "Scan vom " + new Date(sc.time).toLocaleString("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) + " Uhr" + (sc.stand?.alt ? " · Kurse veraltet" : "");
  box.innerHTML = (ok.length ? ok.slice(0, 6).map((c) => {
    const st = c.stats, target = c.tp1 ?? c.tp2, long = c.side === "long";
    return `<div class="cp-sig tap" data-hs="${all.indexOf(c)}">
      <div class="cp-name"><b>${esc(c.ticker)}</b> ${status(long ? "Long" : "Short", long ? "green" : "red")}<div class="mut">${esc(String(c.name ?? "").slice(0, 34))} · ${esc(c.horizon_label || "")}</div></div>
      <div class="cp-nums"><span><small class="mut">Kurs</small>${num(c.price)} ${esc(cur(c.currency))}</span><span><small class="mut">Stop</small>${num(c.stop)}</span>
        <span><small class="mut">Ziel</small>${target ? num(target) : "–"}</span><span><small class="mut">Backtest Ø netto</small><b class="${(st?.avg_net_pct ?? 0) >= 0 ? "up" : "dn"}">${st ? pct(st.avg_net_pct) : "–"}</b></span></div>
    </div>`;
  }).join("") : '<div class="empty" style="padding:10px 0">Heute keine Signale, bei denen die Regel greift.</div>')
    + (ok.length > 6 ? `<p class="foot-note" style="margin:8px 0 0">${ok.length - 6} weitere unter Signale.</p>` : "")
    + (off.length ? `<p class="foot-note" style="margin:8px 0 0">${off.length} weitere, bei denen die Regel heute nicht greift: ${Object.entries(why).map(([k, n]) => `${esc(k)} (${n})`).join(", ")}</p>` : "");
  box.querySelectorAll("[data-hs]").forEach((el) => el.addEventListener("click", () => openSignal(all[+el.dataset.hs])));
}

// Kursdatum nur nennen, wenn der Kurs alt ist; „Heute“ bleibt dann leer
const kursAlt = (w) => (w.price_stale ? `<small class="cp-sub" style="color:var(--orange)">vom ${tagDe(w.price_date)}</small>` : "");

function drawHeuteWatch(ws) {
  const box = $("#h-watch-rows");
  if (!box) return;
  if (!ws.length) { box.innerHTML = '<div class="empty" style="padding:10px 0">Noch nichts auf der Watchlist.</div>'; return; }
  box.innerHTML = `<div class="tscroll"><table class="t"><thead><tr><th>Aktie</th><th>Kurs</th><th>Heute</th><th>Seit Aufn.</th></tr></thead><tbody>
    ${ws.slice(0, 10).map((w, i) => `<tr class="tap" data-hw="${i}"><td>${esc(w.ticker)}${w.signal ? ` ${status("Signal", "green")}` : ""}${w.triggered ? ` ${status("Alarm", "orange")}` : ""}<small class="mut cp-sub">${esc(String(w.name ?? "").slice(0, 30))}</small></td>
      <td>${w.price == null ? "–" : num(w.price) + " " + esc(cur(w.currency))}${kursAlt(w)}</td>
      <td class="${w.change_pct == null ? "" : w.change_pct >= 0 ? "up" : "dn"}">${pct(w.change_pct)}</td>
      <td class="${(w.since_pct ?? 0) >= 0 ? "up" : "dn"}">${pct(w.since_pct)}</td></tr>`).join("")}</tbody></table></div>
    ${ws.length > 10 ? `<p class="foot-note" style="margin:8px 0 0">${ws.length - 10} weitere unter Watchlist.</p>` : ""}`;
  box.querySelectorAll("[data-hw]").forEach((el) => el.addEventListener("click", () => openWatch(ws[+el.dataset.hw])));
}

function alertRow(a) {
  return `<div class="alert ${esc(a.level)} ${a.seen ? "" : "unseen"}"><span class="dot"></span>
    <div><div class="t">${esc(a.title)}</div>${a.detail ? `<div class="d">${esc(a.detail)}</div>` : ""}</div>
    <span class="time">${when(a.created)}</span></div>`;
}
async function markSeen() { if (S.overview?.unseen) { await api("/api/alerts/seen", { body: { profil: S.profile } }); await refreshOverview(); } }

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
      if (j.mode === "prices" && S.tab === "depot") renderDepot();
      const message = j.mode === "prices" ? (j.error || [j.step, j.warning].filter(Boolean).join(" · "))
        : (j.error ? "Tageslauf mit Fehler beendet" : "Tageslauf fertig");
      toast(message);
    }
    else if ($("#job-sub")) { $("#job-sub").textContent = j.step; }
  }, 2500);
}

/* ---------- Signale ---------- */

// Filter-Screener (Kennzahlen, Frag den Screener): erreichbar über den Filter-Knopf in der Suche
function renderFilter() {
  view.innerHTML = `<button class="pill-btn back-btn" data-go="suche"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.5 5.5 8 12l6.5 6.5"/></svg>Zur Suche</button>
    <h1 class="page">Filter</h1><p class="page-sub">Alle Aktien aus S&amp;P 500, Nasdaq 100 und den DAX-Indizes nach Kennzahlen filtern</p><div id="scr"></div>`;
  return renderScreener($("#scr"));
}

async function renderSignale(force = false) {
  // Ein Werkzeugzeile statt drei Umschalter übereinander: Horizont und Auswahl als kleine Auswahllisten
  view.innerHTML = `${head("signale")}
    <div class="toolbar sig-tools">
      <label class="mini-sel">Horizont <select id="hzsel" class="pill-btn">${[["", "Auto"], ["kurz", "Kurz"], ["swing", "Swing"], ["mittel", "Mittel"]].map(([h, l]) => `<option value="${h}" ${(S.hz || "") === h ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="mini-sel">Zeigen <select id="fsel" class="pill-btn">${[["alle", "Alle"], ["belegt", "Ohne „nicht belegt“"], ["regel", "Regel erfüllt"], ["long", "Long"], ["short", "Short"]].map(([f, l]) => `<option value="${f}" ${S.filter === f ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <button class="pill-btn icon-btn" id="rescan" aria-label="Neu scannen" title="Neu scannen">${ICON.refresh}</button></div>
    <div class="nfilter bull-f" id="bullf" role="group" aria-label="Bullenfilter"></div>
    <div id="list">${'<div class="skeleton"></div>'.repeat(3)}</div>`;
  $("#fsel").addEventListener("change", (e) => { S.filter = e.target.value; drawSignals(); });
  drawBullChips();
  $("#rescan").addEventListener("click", () => renderSignale(true));
  $("#hzsel").addEventListener("change", (e) => { S.hz = e.target.value; S.hscan = null; renderSignale(); });
  try {
    if (S.hz) {   // gewählter Horizont: eigener Scan, Standard-Scan (S.scan) bleibt unberührt
      if (!S.hscan || S.hscan.horizon !== S.hz || force) {
        ($("#list") || {}).innerHTML = `<div class="empty"><span class="spin"></span><br><br>Scan für ${esc(S.hz)} läuft, etwa eine halbe Minute …</div>`;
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

// Signal-Karten sortieren. "Score" ist die Reihenfolge des Scanners (Composite-Score).
const SIGNAL_SORT = [
  ["score", "Score", null, 1],
  ["comp_rank", "Rang", (c) => c.comp_rank, -1],
  ["crv", "Chance-Risiko", (c) => c.crv_net ?? rr(c.entry_limit ?? c.price, c.stop, c.tp1 ?? c.tp2), -1],
  ["bt", "Backtest Ø netto", (c) => c.stats?.avg_net_pct, -1],
  ["name", "Name", (c) => (c.name || c.ticker).toLowerCase(), 1],
];

// Stand der Signale ganz oben: Kursdatum und Scanzeit, veraltet als Warnung (Urteil kommt vom Server)
function signalStand(scan) {
  const s = scan.stand || {};
  const text = `${s.bis ? `Schlusskurse vom ${s.von === s.bis ? "" : `${tagDe(s.von)} bis `}${tagDe(s.bis)}` : "Kein Kursdatum"} · Scan vom ${scan.time ? zeitDe(scan.time) : "–"}`;
  return s.alt ? `<div class="warn-line">Veraltet: ${text}. Kurse und Stops können überholt sein. Neue Kurse lädt der Tageslauf (Einstellungen).</div>`
    : `<p class="page-sub" style="margin-bottom:8px">${text}</p>`;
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
  list.innerHTML = signalStand(scan) + (dw ? `<div class="warn-line">${esc(dw)}</div>` : "") + bullLine(bf, bullHidden) +
    (evHidden ? `<p class="page-sub">${evHidden} Signal${evHidden === 1 ? "" : "e"} mit Status „nicht belegt“ ausgeblendet.</p>` : "") +
    (neg ? `<div class="warn-line" style="color:var(--red)">${neg} dieser Signale kommen aus Setups, die im Backtest für diesen Horizont nach Kosten Geld verloren haben.</div>` : "") +
    (dd ? `<div class="warn-line">${dd} Aktien ausgelassen: Kursdaten veraltet, lückenhaft oder eingefroren.</div>` : "") +
    (db ? `<p class="page-sub">Nur Aktien, die es bei Trade Republic gibt (${db} aus dem Universum ausgeblendet).</p>` : "") +
    (buy.length > 1 ? `<p class="page-sub">Die Reihenfolge ist keine Qualitätsrangliste: Im Depot-Backtest sagte der Score unter den Signalen eines Tages nichts voraus. Was die Regel im Test brachte, zeigte sich nur im Schnitt über viele Signale. Mehr als der Index-ETF ist in den meisten Märkten nicht belegt.</p>` : "") +
    (buy.length > 1 ? sortBar("ssort", SIGNAL_SORT, sf) : "") +
    (buy.length ? `<div class="cards">${buy.map(signalCard).join("")}</div>`
      : `<div class="empty"><b>Heute keine Signale.</b><br>${cs.length ? "Bei allen Signalen greift die Regel heute nicht (siehe unten)." : evHidden ? "Alle heutigen Signale hatten den Status „nicht belegt“ (Filter „Alle“ zeigt sie)." : scan.info?.scanned ? "Keine Aktie erfüllt heute die Regeln." : "Es wurde keine Aktie geprüft, weil keine brauchbaren Kurse gespeichert sind. Das ist kein Urteil über den Markt."}</div>`) +
    (S.filter === "short" && !cs.length ? shortEmptyNote(scan) : "") +
    (blocked.length ? `<h3 class="sub-title" style="margin:26px 0 8px">Gesperrt (${blocked.length}) · Regel nicht erfüllt</h3>
      <article class="card"><div class="rows">${blocked.map((c) => `<div class="row tap" data-b="${cs.indexOf(c)}"><span class="k"><b>${esc(c.ticker)}</b> ${esc((c.name || "").slice(0, 26))}</span>
        <span class="v" style="color:var(--orange);text-align:right;white-space:normal">${esc(c.rule_note || "Regel greift nicht")}</span></div>`).join("")}</div></article>` : "") +
    `<div id="near"></div>` + offenlegungCard(scan.offenlegung) +
    `<p class="foot-note">Stand ${when(scan.time)} · ${scan.info?.scanned ?? 0} Aktien geprüft${S.hz ? ` · Horizont ${esc(S.hz)}` : ""}</p>`;
  drawNearSignals();
  bindSortBar("ssort", sf, (k) => (SIGNAL_SORT.find((c) => c[0] === k) || SIGNAL_SORT[0])[3], drawSignals);
  list.querySelectorAll("[data-i]").forEach((el) => el.addEventListener("click", () => openSignal(buy[+el.dataset.i])));
  list.querySelectorAll("[data-b]").forEach((el) => el.addEventListener("click", () => openSignal(cs[+el.dataset.b])));
  hydrateCharts(list);
}

// Kurz vor Signal: Aktien, denen für die Standardregel genau eine Bedingung fehlt. Nur Beobachtung, kein Kauf.
// Wird die Bedingung erfüllt, meldet der Tageslauf das normale Kaufsignal samt Push.
async function drawNearSignals() {
  const box = $("#near"); if (!box) return;
  let d;
  try { d = await api(`/api/kurz-vor-signal?${q()}`); } catch (e) { box.remove(); return; }
  if (!$("#near")) return;
  const items = d.items || [];
  if (d.pending) { box.innerHTML = `<p class="foot-note">Kurz vor Signal erscheint, sobald der Scan fertig ist.</p>`; return; }
  if (!items.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<h3 class="sub-title" style="margin:26px 0 8px">Kurz vor Signal (${items.length}) · eine Bedingung fehlt noch</h3>
    <p class="page-sub">Diesen Aktien fehlt für die Regel genau eine Bedingung. Die App beobachtet sie selbst: Ist die Bedingung zum Tagesschluss erfüllt, kommt das normale Kaufsignal mit Push. Vorher kaufen ist nicht belegt.</p>
    <article class="card"><div class="rows">${items.map((x, i) => `<div class="row tap" data-near="${i}"><span class="k"><b>${esc(x.ticker)}</b> ${esc((x.name || "").slice(0, 26))}<br><span style="font-size:12px;color:var(--text-2)">Fehlt: ${esc(x.label)}</span></span>
      <span class="v" style="text-align:right;white-space:normal">${esc(x.gap_text)}</span></div>`).join("")}</div></article>`;
  box.querySelectorAll("[data-near]").forEach((el) => el.addEventListener("click", () => { const x = items[+el.dataset.near]; openStock(x.ticker, x.name); }));
}

/* ---------- Prüfung: drei Ebenen, Datenlücken und Klumpen der Long-Signale (Lesehilfe, kein Kaufsignal) ---------- */
// Status bewusst ohne Grün/Rot (das heißt in der App Gewinn/Verlust): voller, halber, leerer, gestrichelter Kreis
const EBENE_ZEICHEN = { "erfüllt": "voll", "teilweise": "halb", "nicht erfüllt": "leer", "keine Daten": "ohne" };
const PRUEF_FILTER = [["alle", "Alle"], ["voll", "Ertragsdaten vollständig"], ["luecke", "Ertragsdaten mit Lücken"], ["fehler", "Abruf gescheitert"]];
const tagDe = (iso) => (iso ? String(iso).slice(0, 10).split("-").reverse().join(".") : "–");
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
  const voll = d.items.filter((x) => x.ertrag_vollstaendig).length;
  $("#prf").innerHTML = `
    <div class="toolbar sig-tools"><label class="mini-sel">Datenlage <select id="prf-f" class="pill-btn">${PRUEF_FILTER.map(([k, l]) => `<option value="${k}" ${f === k ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      ${d.laden_erlaubt ? `<button class="pill-btn" id="prf-load">Kennzahlen laden</button>` : ""}</div>
    <article class="card"><h3 class="card-title">So liest du das</h3>
      <p class="reason" style="padding:0"><b>${esc(d.hinweis)}</b> ${esc(d.trend_hinweis)} ${esc(d.qualitaet_hinweis)}</p>
      <div class="ebenen-legende">${Object.entries(EBENE_ZEICHEN).map(([t, z]) => `<span class="ebene"><i class="eb ${z}"></i>${t}</span>`).join("")}</div>
      <p class="foot-note" style="margin:12px 0 0">Stand: Scan ${d.scan_time ? zeitDe(d.scan_time) : "–"} · Ertragsdaten vollständig bei ${voll} von ${d.items.length} Aktien (Quelle: Yahoo)</p></article>
    ${d.items.length ? klumpenCard(d) : ""}
    ${items.length ? `<div class="cards">${items.map(pruefCard).join("")}</div>` : `<div class="empty">${d.items.length ? "Keine Aktie passt zu diesem Filter." : d.pending ? "Der Scan läuft noch. Gleich noch einmal öffnen." : "Heute keine Kaufsignale zum Prüfen."}</div>`}
    ${d.ausgelassen.length ? `<h3 class="sub-title" style="margin:26px 0 8px">Nicht geprüft (${d.ausgelassen.length})</h3><article class="card"><div class="rows">${d.ausgelassen.map((x) => `<div class="row"><span class="k"><b>${esc(x.ticker)}</b> ${esc(String(x.name).slice(0, 26))}</span><span class="v" style="white-space:normal">${esc(x.grund)}</span></div>`).join("")}</div></article>` : ""}
    ${d.shorts ? `<p class="foot-note">${d.shorts} Short-Signal${d.shorts === 1 ? "" : "e"} nicht geprüft: Die Ebenen gelten nur für Long.</p>` : ""}
    <article class="card" style="margin-top:14px"><h3 class="card-title">Schattenprotokoll</h3>
      <p class="reason" style="padding:0">Der Tageslauf speichert jeden Tag alle geprüften Signale mit Rohwerten, Ebenen, Stop und Lücken. Dazu kommen täglich ${d.querschnitt_je_tag} Aktien des S&P 500 reihum, unabhängig vom Scan. Einträge werden nie geändert. Erst daraus lässt sich später sagen, ob die Ebenen etwas taugen.</p>
      <div class="rows"><div class="row"><span class="k">Bisher</span><span class="v">${d.protokoll.n} Einträge an ${d.protokoll.tage} Tag${d.protokoll.tage === 1 ? "" : "en"}${d.protokoll.von ? `, seit ${tagDe(d.protokoll.von)}` : ""}</span></div></div>
      <div class="btn-row"><button class="btn ghost" id="prf-export" ${d.protokoll.n ? "" : "disabled"}>Protokoll als JSON speichern</button></div></article>`;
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
  $("#prf").querySelectorAll("[data-pt]").forEach((el) => el.addEventListener("click", () => openStock(el.dataset.pt, el.dataset.pn)));
}

function klumpenCard(d) {
  const n = new Set(d.items.map((x) => x.ticker)).size;
  const zeile = (k, titel) => `<div class="row"><span class="k">${titel}</span><span class="v" style="white-space:normal">${Object.entries(d.concentration[k])
    .map(([w, a]) => `${w === "?" ? "unbekannt" : esc(k === "currency" ? (CUR_NAME[w] || w) : w)} ${a}`).join(" · ")}</span></div>`;
  return `<article class="card" style="margin-top:14px"><h3 class="card-title">Klumpenrisiko in dieser Liste</h3>
    <p class="${d.concentration_warning.startsWith("Klumpen") ? "warn-line" : "reason"}" style="padding:0">${esc(d.concentration_warning)}</p>
    <div class="rows">${zeile("sector", "Sektor")}${zeile("country", "Land")}${zeile("currency", "Währung")}</div>
    <p class="foot-note" style="margin:12px 0 0">Gezählt über ${n} Aktien, ohne dein Depot. Dessen Aufteilung steht unter Depot › Verteilung.</p></article>`;
}

function pruefCard(x) {
  const e = x.eingabe, ue = x.ertrag.eps_surprise_pct, rv = x.ertrag.eps_revision_90d_pct, cf = x.ertrag.free_cashflow;
  // Wert nur ohne Zusatz zeigen, wenn er gilt; veraltete Werte stehen da, aber als veraltet; sonst der Grund
  const wert = (k, text) => (k.status === "ok" ? text(k) : k.status === "veraltet" && k.wert != null ? `<span class="mut">${text(k)}</span><br><span class="mut">veraltet: ${esc(k.grund)}</span>` : `<span class="mut">keine Daten: ${esc(k.grund)}</span>`);
  const zeile = (l, v) => `<div class="row"><span class="k">${l}</span><span class="v" style="white-space:normal">${v}</span></div>`;
  const ls = x.lade_status;
  return `<article class="card"><div class="card-head tap" data-pt="${esc(x.ticker)}" data-pn="${esc(x.name)}"><div><h3 class="card-title">${esc(x.ticker)}</h3><div class="card-sub">${esc(String(x.name).slice(0, 34))}</div></div>${ICON.arrow}</div>
    <div class="ebenen">${[["earnings", "Ertrag"], ["quality_valuation", "Qualität und Bewertung"], ["trend", "Trend"]].map(([k, l]) => `<div class="ebene"><i class="eb ${EBENE_ZEICHEN[x.checks[k].status]}"></i><span>${l}<b>${esc(x.checks[k].status)}</b></span></div>`).join("")}</div>
    <div class="rows">
      ${zeile("Gewinnüberraschung", wert(ue, (k) => `${pct(k.wert)} · gemeldet ${tagDe(k.gemeldet_am)}`))}
      ${zeile("Gewinnschätzung, 90 Tage", wert(rv, (k) => `${pct(k.wert)}${k.roh.hoch_30 != null && k.roh.runter_30 != null ? ` · 30 Tage: ${k.roh.hoch_30} hoch, ${k.roh.runter_30} runter` : ""}`))}
      ${zeile("Free Cashflow, 12 Monate", wert(cf, (k) => `${grossGeld(k.wert, k.waehrung)} · bis ${tagDe(k.stichtag)}`))}
      ${zeile("Kurs · Stop", `${num(e.price)} · ${num(e.stop_price)} ${cur(e.currency)}`)}
    </div>
    ${x.data_gaps.length ? `<details class="luecken"><summary>Keine Daten bei ${x.data_gaps.length} Feld${x.data_gaps.length === 1 ? "" : "ern"}: ${x.data_gaps.map((g) => esc(g.name)).join(", ")}</summary>
      <div class="rows">${x.data_gaps.map((g) => zeile(esc(g.name), esc(g.grund))).join("")}</div></details>` : ""}
    <p class="foot-note" style="margin:12px 0 0">Stand: Kurs ${tagDe(e.data_as_of)} · Kennzahlen ${x.ertrag.abgerufen ? zeitDe(x.ertrag.abgerufen) : "nicht geladen"}${ls.status === "fehler" ? ` · <span style="color:var(--orange)">${esc(ls.text)}</span>` : ""}
      <br>${esc([e.sector || "Sektor unbekannt", e.country || "Land unbekannt", CUR_NAME[e.currency] || e.currency].join(" · "))}</p></article>`;
}

/* Bullenfilter (wie im Stock-Screener v2): Kaufsignale nur, wenn Land und/oder Sektor im Aufwärtstrend sind.
   Reiner Anzeige-Filter, Standard aus, Wahl bleibt im Browser. Ändert keine Regel, keinen Tageslauf, kein Papier-Profil.
   Gleiche Bedingungen wie in Runde 11 getestet (B1 Sektor, B2 Land, B4 beide): keine Variante bestand. */
const BULL_F = [["land", "Land im Aufwärtstrend"], ["sektor", "Sektor im Aufwärtstrend"]];
const BULL_TEST = { land: "10,3 %", sektor: "10,2 %", beide: "7,4 %", basis: "11,2 %" };
function bullPref() { try { return { land: false, sektor: false, ...JSON.parse(localStorage.getItem("fs.bull") || "{}") }; } catch (e) { return { land: false, sektor: false }; } }
// Short-Signale lässt der Filter in Ruhe; nicht beurteilbar (keine Index- oder Sektordaten) bleibt sichtbar, wie im Test
function bullOk(c, bf) {
  if (c.side !== "long") return true;
  if (bf.land && c.land_trend === false) return false;
  if (bf.sektor && c.sektor_trend === false) return false;
  return true;
}
function drawBullChips() {
  const box = $("#bullf"); if (!box) return;
  const bf = bullPref();
  box.innerHTML = BULL_F.map(([k, l]) => `<button class="fchip ${bf[k] ? "on" : ""}" data-bull="${k}" aria-pressed="${bf[k]}">${esc(l)}</button>`).join("") +
    `<button class="fchip ghost" id="bull-info" aria-expanded="false">Was ist das?</button>`;
  box.querySelectorAll("[data-bull]").forEach((b) => b.addEventListener("click", () => {
    const p = bullPref(); p[b.dataset.bull] = !p[b.dataset.bull];
    try { localStorage.setItem("fs.bull", JSON.stringify(p)); } catch (e) {}
    drawBullChips(); drawSignals();
  }));
  $("#bull-info").addEventListener("click", () => { S.bullInfo = !S.bullInfo; drawSignals(); });
}
function bullLine(bf, hidden) {
  const on = BULL_F.filter(([k]) => bf[k]);
  const test = bf.land && bf.sektor ? BULL_TEST.beide : bf.land ? BULL_TEST.land : BULL_TEST.sektor;
  const info = S.bullInfo ? `<article class="card bull-card"><h3 class="card-title">Bullenfilter</h3><div class="rows">
    <div class="row"><span class="k" style="white-space:normal"><b>Land im Aufwärtstrend:</b> Kaufsignale nur, wenn der Index des Markts der Aktie über seiner 200-Tage-Linie liegt.</span></div>
    <div class="row"><span class="k" style="white-space:normal"><b>Sektor im Aufwärtstrend:</b> Kaufsignale nur, wenn die Aktien derselben Branche im selben Markt zusammen über ihrer 200-Tage-Linie liegen (mindestens 5 Aktien, sonst kein Urteil).</span></div>
    <div class="row"><span class="k" style="white-space:normal">Beide an: beides muss stimmen. Ohne Index- oder Branchendaten bleibt ein Signal sichtbar. Shorts, Tageslauf, Push und das Claude-Profil bleiben unberührt.</span></div>
    <div class="row"><span class="k" style="white-space:normal"><b class="neg">Nicht belegt.</b> Im Test mit allen Märkten seit 2012 (nach Kosten und Steuern) war jeder Filter schlechter als ohne: Land ${BULL_TEST.land}, Sektor ${BULL_TEST.sektor}, beide ${BULL_TEST.beide} pro Jahr statt ${BULL_TEST.basis}. Der größte Rückgang wurde nur wenig kleiner, und in der ersten Hälfte gar nicht.</span></div>
    </div></article>` : "";
  if (!on.length) return info;
  return `<div class="warn-line">Bullenfilter an (${on.map(([, l]) => l).join(" und ")}): ${hidden ? `${hidden} Kaufsignal${hidden === 1 ? "" : "e"} ausgeblendet` : "nichts ausgeblendet"}. Nicht belegt: im Test ${test} statt ${BULL_TEST.basis} pro Jahr.</div>` + info;
}

// Warum der Short-Filter leer ist: Profil-Schalter, Marktlage (nur US/DE unter MA200) und negativer Backtest
function shortEmptyNote(scan) {
  const p = S.overview?.profile || {}, mk = scan.info?.markets || S.overview?.markets || {};
  const nb = scan.info?.dropped?.dropped_backtest_short || 0;
  const bear = ["us", "de"].filter((m) => mk[m] && !mk[m].bull).map((m) => m.toUpperCase());
  const why = [];
  if (!p.allow_short) why.push(`Shorts sind im Profil „${esc(p.name || S.profile || "")}“ ausgeschaltet (einschalten nur im Terminal: find-stocks profil aendern ${esc(p.name || "NAME")} --short).`);
  why.push(bear.length ? `Shorts sucht die App nur bei US- und deutschen Aktien, wenn der Index unter seiner 200-Tage-Linie liegt. Das ist jetzt bei ${bear.join(" und ")} der Fall.`
    : "Shorts sucht die App nur bei US- und deutschen Aktien, wenn der Index unter seiner 200-Tage-Linie liegt. Im Moment liegen beide darüber.");
  why.push(`Alle Short-Setups haben im Backtest nach Kosten (inkl. Knock-out-Finanzierung) in jedem Horizont Geld verloren und werden deshalb ausgeblendet${nb ? ` (heute ${nb} Short-Signale)` : ""}. Die Short-Regeln gelten als nicht belegt.`);
  return `<article class="card" style="margin-top:14px"><h3 class="card-title">Warum hier keine Shorts stehen</h3><div class="rows">${why.map((w) => `<div class="row"><span class="k" style="white-space:normal">${w}</span></div>`).join("")}</div></article>`;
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

function signalCard(c, i) {
  const long = c.side === "long";
  const target = c.tp1 ?? c.tp2;
  const st = c.stats;
  const bt = st ? (c.robust ? "robust" : st.avg_net_pct > 0 ? "unsicher" : "negativ") : "kein Backtest";
  const btCol = st ? (c.robust ? robustFarbe(c) : st.avg_net_pct > 0 ? "orange" : "red") : "grey";
  const btTip = st ? `Backtest: ${c.robust ? "nach Kosten verlässlich im Plus" : st.avg_net_pct > 0 ? "nach Kosten im Plus, aber nicht verlässlich" : "nach Kosten im Minus"}. ${gegenIndex(c).text}` : "";
  const sev = SETUP_EV[c.evidence] || { col: "grey", tip: "" };
  const ev = sev.col;
  const mev = MARKET_EV[c.market_evidence] || MARKET_EV.ungetestet;
  return `<article class="card tap ${c.rule_ok !== false ? "" : "muted-card"}" data-i="${i}" style="animation-delay:${Math.min(i, 8) * 40}ms">
    <div class="card-head"><div><h3 class="card-title">${esc(c.ticker)}</h3><div class="card-sub">${esc(String(c.name ?? "").slice(0, 28))}</div></div>${ICON.arrow}</div>
    <div class="sig-body">
      <div data-chart="${esc(c.ticker)}" data-stop="${c.stop}" ${target ? `data-target="${target}"` : ""}><svg class="spark"></svg></div>
      <div class="sig-side">
        ${status(long ? "Long" : "Short", long ? "green" : "red")}
        <div class="chips" style="margin:0;justify-content:flex-end">
          <span class="chip ${ev}" title="${esc(sev.tip)}">${ICON.shield}${esc(c.evidence)}</span>
          <span class="chip ${btCol}" title="${esc(btTip)}">${ICON.layers}${bt}</span>
          <span class="chip ${mev.col}" title="${esc(mev.tip)}">${ICON.shield}Markt: ${esc(c.market_evidence || "ungetestet")}</span>
          ${c.eigenbestand ? `<span class="chip orange" title="Der Ersteller der Signale hält diese Aktie selbst">Eigenbestand Ersteller</span>` : ""}
        </div>
      </div>
    </div>
    <div class="sig-foot">
      <div><div class="k">${esc(c.sector || "Sektor ?")} · ${esc(c.country)}</div><div class="v">${esc(c.horizon_label)}</div></div>
      <div style="text-align:right"><div class="k">Kurs ${num(c.price)} · Stop ${num(c.stop)}${target ? ` · Ziel ${num(target)}` : ""} ${cur(c.currency)}${sigRR(c, true) ? ` · ${sigRR(c, true)}` : ""}</div>
        <div class="v">${c.rule_ok !== false ? esc(c.risk_class || "") : `<span style="color:var(--orange)">${esc(c.rule_note)}</span>`}</div></div>
    </div>
  </article>`;
}

// Offenlegung zu den Signalen (Art. 20 MAR): Ersteller, Methode, Stand, eigene Bestände
function offenlegungCard(o) {
  if (!o) return "";
  return `<details class="card offen" style="margin-top:18px"><summary><span class="card-title">Über diese Signale</span>
    <span class="card-sub">Erstellt von ${esc(o.ersteller)}${o.stand ? ` · Stand ${when(o.stand)}` : ""} · Methode und Grenzen anzeigen</span></summary>
    <p class="reason" style="padding:8px 0 0">${esc(o.methode)}</p>
    <p class="foot-note" style="margin:8px 0 0">${esc(o.konflikte_text)}</p></details>`;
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
      <div class="sub-title">Einstieg, Stop und Ziel ${ICON.arrow}</div>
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
      <div class="sub-title">Regel des Signals ${ICON.arrow}</div>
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
    ${fz.length ? `<div class="sub"><div class="sub-title">Faktoren (z-Wert, sektorneutral) ${ICON.arrow}</div>
      ${fz.map(([k, v]) => `<div class="bar-row"><span class="name">${FACTOR[k] || esc(k)}</span>
        <div class="mini-bar"><i style="left:${v >= 0 ? 50 : 50 + (v / 3) * 50}%;width:${Math.min(50, Math.abs(v / 3) * 50)}%;background:${v >= 0 ? "var(--green)" : "var(--red)"}"></i></div>
        <span class="num">${v > 0 ? "+" : ""}${num(v, 1)}</span></div>`).join("")}</div>` : ""}
    <div class="sub"><div class="sub-title">Begründung ${ICON.arrow}</div>
      <ul class="reason">${(c.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      ${c.sector_note ? `<p class="reason" style="padding:0">Sektor: ${esc(c.sector_note)}</p>` : ""}
      ${c.expected_note ? `<p class="reason" style="padding:0">${esc(c.expected_note)}</p>` : ""}
      <p class="reason" style="padding:0">Belastbarkeit in diesem Markt: <b>${esc(c.market_evidence || "ungetestet")}</b>. ${esc((MARKET_EV[c.market_evidence] || MARKET_EV.ungetestet).tip)}.</p>
      ${st ? `<p class="reason" style="padding:0">Backtest (${SURV}): ${num(st.win_rate, 0)} % Treffer, Ø netto ${pct(st.avg_net_pct)}, t ${num(st.t_stat)}, n=${st.trades}. ${esc(gegenIndex(c).text)}${c.gegen_index && c.gegen_index !== "keine Daten" ? `: ${pct(st.alpha_div_pct)} je Trade, t ${num(st.t_alpha)}` : ""}.</p>` : ""}
      ${c.news ? `<p class="reason" style="padding:0">News: ${esc(c.news)}</p>` : ""}
      ${c.earnings ? `<div class="warn-line">Quartalszahlen am ${esc(c.earnings)}</div>` : ""}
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
    $("#b-sum").innerHTML = Number.isFinite(v) ? `Ordervolumen ≈ <b>${eur(v)}</b>${cash != null ? ` · frei ${eur(cash)}` : ""}${cash != null && v > cash ? ' <span class="neg">· zu wenig Cash</span>' : ""}` : "";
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

// Depot: was dir gehört. Übersicht (ETF-Basis und Einzelaktien getrennt), Sparpläne, Buchungen, Verteilung, Steuer, Termine, Vermögen.
async function renderDepot() {
  const page = S.tab;
  if (page === "aktivitaet") {
    view.innerHTML = `${head(page)}
      <div class="btn-row" style="margin-top:0"><button class="btn ghost" id="tr-imp">Abrechnungen oder CSV einlesen</button></div>
      <div id="tj"><div class="skeleton"></div></div><div id="pruns"></div><div id="divs"></div>`;
    $("#tr-imp").addEventListener("click", openTrImport);
    loadJournal();
    loadPlanRuns($("#pruns"));
    loadDividends($("#divs"));
    return;
  }
  if (page === "verteilung") { view.innerHTML = `${head(page)}<div id="risk"><div class="skeleton"></div></div>`; return loadRisk(); }
  if (page === "steuer") { view.innerHTML = `${head(page)}<div id="tax"><div class="skeleton"></div></div>`; return loadTax(); }
  if (page === "vermoegen") { view.innerHTML = `${head(page)}<div id="vm"><div class="skeleton"></div></div>`; return loadVermoegen(); }
  view.innerHTML = `${head("depot")}
    <div class="btn-row" style="margin-top:0"><button class="btn ghost" id="quick-prices" ${S.overview?.job?.running ? "disabled" : ""}>${ICON.refresh} Depotkurse aktualisieren</button></div>
    <p id="view-price-status" class="foot-note" role="status"></p>
    <div id="psum">${depotSummary(S.positions)}</div><div id="ksplit"></div><div id="plansum"></div><div id="depot-day"></div><div id="rendite"></div><div id="plist">${'<div class="skeleton"></div>'.repeat(2)}</div>`;
  $("#quick-prices")?.addEventListener("click", refreshDepotPrices);
  api(`/api/plans?${q()}`).then((r) => {
    if (!r.plans.length || !$("#plansum")) return;
    $("#plansum").innerHTML = `<article class="card tap" data-go="sparplaene"><div class="card-head"><div><h3 class="card-title">Dazu Sparpläne ${eur(r.value)}</h3>
      <div class="card-sub">werden getrennt geführt · zusammen mit dem Depot ${eur((S.overview?.equity || 0) + r.value)} · ${r.plans.length} ${r.plans.length === 1 ? "Plan" : "Pläne"}, ${eur(r.monthly)} im Monat</div></div>${ICON.arrow}</div></article>`;
  }).catch(() => {});
  api(`/api/kernplan?${q()}`).then((kp) => {
    if (!$("#ksplit") || !kp?.now?.total) return;
    const n = kp.now, st = kp.settings, sp = n.screener_pct || 0;
    $("#ksplit").innerHTML = `<article class="card tap" data-go="planen"><div class="card-head"><div><h3 class="card-title">Aufteilung ${eur(n.total)}</h3>
      <div class="card-sub">ETF-Basis ${eur(n.core)} · Einzelaktien ${eur(n.screener)} · Grenze ${num(st.max_pct, 0)} %</div></div>${ICON.arrow}</div>
      <div class="kbar" role="img" aria-label="Aufteilung"><i style="width:${100 - sp}%;background:${C_CORE}"></i><i style="width:${sp}%;background:${C_SCR}"></i><b class="kmark" style="left:${100 - st.max_pct}%"></b></div></article>`;
  }).catch(() => {});
  loadDepotDay();
  loadRendite();
  loadDepotPositions();
}

// Vermögensübersicht: Depot aus der App plus eigene Posten (Cash, Immobilie, Sonstiges, Schulden) zum Nettovermögen
async function loadVermoegen() {
  const box = $("#vm");
  let r;
  try { r = await api(`/api/vermoegen?${q()}`); } catch (e) { if (box) box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (!box || !box.isConnected) return;
  const rows = (items) => items.map(([k, v]) => `<div class="row"><span class="k">${esc(k)}</span><span class="v">${v}</span></div>`).join("");
  const verlauf = r.verlauf.map((p) => p.netto);
  box.innerHTML = `<article class="card" data-part="vermoegen"><div class="card-head"><div><h3 class="card-title">${eur(r.netto)}</h3>
      <div class="card-sub">Nettovermögen: ${eur(r.vermoegen)} Vermögen minus ${eur(r.schulden)} Schulden</div></div></div>
      ${verlauf.length > 1 ? `<div style="margin-top:10px">${sparkSVG(verlauf)}</div><div class="card-sub">Monatsenden ab ${esc(r.verlauf[0].datum)}</div>` : ""}</article>
    <article class="card" data-part="vermoegen"><div class="card-head"><div><h3 class="card-title">Aufteilung</h3></div></div>
      <div class="rows">${r.anteile.length ? rows(r.anteile.map((a) => [a.name, `${eur(a.betrag)} · ${num(a.anteil_pct, 1)} %`])) : '<div class="empty">Noch nichts erfasst.</div>'}</div></article>
    <article class="card" data-part="vermoegen"><div class="card-head"><div><h3 class="card-title">Deine Posten</h3>
      <div class="card-sub">Das Depot kommt automatisch aus der App. Alles andere trägst du selbst ein und passt den Stand an, wenn er sich ändert.</div></div></div>
      ${r.posten.length ? r.posten.map((p) => `<div class="vm-row" data-pid="${p.id}"><div class="vm-t"><div class="t">${esc(p.name)}</div>
        <div class="d">${esc(p.art_label)} · Stand ${esc(p.datum || "–")} · ${eur(p.betrag)}</div></div>
        <input class="vm-in" inputmode="decimal" aria-label="Neuer Stand" placeholder="Neuer Stand">
        <button class="btn ghost vm-save" type="button">Speichern</button><button class="btn ghost vm-del" type="button">Löschen</button></div>`).join("") : '<div class="empty">Noch keine eigenen Posten.</div>'}</article>
    <article class="card" data-part="vermoegen"><div class="card-head"><div><h3 class="card-title">Neuer Posten</h3></div></div>
      <form id="vm-form" class="form"><div class="field"><label for="vm-n">Name</label><input id="vm-n" name="name" required maxlength="60" placeholder="z. B. Tagesgeld"></div>
      <div class="field"><label for="vm-a">Art</label><select id="vm-a" name="art">${r.arten_liste.map((a) => `<option value="${a.art}">${esc(a.label)}</option>`).join("")}</select></div>
      <div class="field"><label for="vm-b">Betrag in €</label><input id="vm-b" name="betrag" inputmode="decimal" required placeholder="1000"></div>
      <div class="field"><label for="vm-d">Stand vom (leer = heute)</label><input id="vm-d" name="datum" type="date"></div>
      <div class="field full"><button class="btn" type="submit">Hinzufügen</button></div></form></article>
    <p class="card-sub">${esc(r.hinweis)}</p>`;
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
  if (!box.isConnected || S.profile !== profile || !r) return;
  box.data = r; box.dataset.profile = profile;
  if (!r.periods.length) {
    box.innerHTML = `<article class="card" style="margin-top:14px"><div class="card-head"><div><h3 class="card-title">Rendite</h3>
      <div class="card-sub">${esc(r.note)}</div></div></div>${cashFlowForm()}</article>`;
    bindCashFlow(box);
    return;
  }
  const sel = r.periods.find((p) => p.key === (key || box.dataset.key)) || r.periods.find((p) => p.key === "1j") || r.periods.at(-1);
  box.dataset.key = sel.key;
  const irr = (w) => (w.irr_pa != null ? w.irr_pa : w.irr_period);
  const irrLbl = sel.irr_pa != null ? "Zinsfuß (IZF) im Jahr" : "Zinsfuß (IZF) im Zeitraum";
  const e = sel.etf, diff = e ? sel.value_end - e.value_end : null;   // beide Reihen mit denselben Einzahlungen
  const s = r.series;
  box.innerHTML = `<article class="card" style="margin-top:14px"><div class="card-head"><div><h3 class="card-title">Rendite</h3>
      <div class="card-sub">${new Date(sel.start).toLocaleDateString("de-DE")} bis ${new Date(sel.end).toLocaleDateString("de-DE")} · Depot mit Sparplänen · gegen ${esc(r.etf_name)} mit denselben Einzahlungen</div></div></div>
    <div class="btn-row" style="margin-top:8px;flex-wrap:wrap">${r.periods.map((p) => `<button class="pill-btn${p.key === sel.key ? " on" : ""}" data-rk="${p.key}" aria-pressed="${p.key === sel.key}">${esc(p.label)}</button>`).join("")}</div>
    <div class="kpis div-kpis">
      <div><span class="mut">Zeitgewichtet (TTWROR)</span><b class="${sel.ttwror >= 0 ? "up" : "dn"}">${pct(sel.ttwror * 100)}</b>${e && e.ttwror != null ? `<span class="mut">ETF ${pct(e.ttwror * 100)}</span>` : ""}</div>
      <div><span class="mut">${irrLbl}</span><b class="${irr(sel) >= 0 ? "up" : "dn"}">${irr(sel) == null ? "–" : pct(irr(sel) * 100)}</b>${e && irr(e) != null ? `<span class="mut">ETF ${pct(irr(e) * 100)}</span>` : ""}</div>
      <div><span class="mut">Gewinn im Zeitraum</span><b>${eur(sel.gain)}</b>${e ? `<span class="mut">ETF ${eur(e.gain)}</span>` : ""}</div>
      <div><span class="mut">Abstand zum ETF heute</span><b class="${diff == null ? "" : diff >= 0 ? "up" : "dn"}">${diff == null ? "–" : (diff > 0 ? "+" : "") + eur(diff)}</b><span class="mut">Ein-/Auszahlungen im Zeitraum ${eur(sel.flows)}</span></div></div>
    <div class="proj" id="rchart"></div>
    <div class="cmp-legend"><span><i style="background:rgba(255,255,255,.85)"></i>Depot ${eur(s.value.at(-1))}</span>${s.etf ? `<span><i style="background:${"rgba(255,255,255,.45)"}"></i>Gleiche Einzahlungen im ETF ${eur(s.etf.at(-1))}</span>` : ""}<span><i style="background:rgba(255,255,255,.2)"></i>Eingezahlt ${eur(s.paid.at(-1))}</span></div>
    ${r.years.length ? `<div class="tscroll"><table class="t"><thead><tr><th>Jahr</th><th>TTWROR</th><th>IZF</th><th class="opt">Gewinn</th><th>ETF TTWROR</th><th class="opt">Abstand Jahresende</th></tr></thead><tbody>
      ${r.years.map((y) => `<tr><td>${y.year}${y.partial ? ' <span class="mut">(Teiljahr)</span>' : ""}</td><td class="${y.ttwror >= 0 ? "up" : "dn"}">${pct(y.ttwror * 100)}</td>
        <td>${irr(y) == null ? "–" : pct(irr(y) * 100)}</td><td class="opt">${eur(y.gain)}</td><td>${y.etf && y.etf.ttwror != null ? pct(y.etf.ttwror * 100) : "–"}</td>
        <td class="opt">${y.etf ? eur(y.value_end - y.etf.value_end) : "–"}</td></tr>`).join("")}</tbody></table></div>` : ""}
    <p class="foot-note" style="margin:10px 0 0">TTWROR zeigt, wie gut deine Anlagen liefen, egal wann wie viel Geld kam. Der IZF zeigt, was dein eingezahltes Geld tatsächlich verdient hat, also auch, ob du zu guten Zeitpunkten nachgelegt hast. Im Jahr gerechnet erst ab einem Jahr Zeitraum. ${esc(r.note)}</p>
    ${cashFlowForm(r.flows)}</article>`;
  box.querySelectorAll("[data-rk]").forEach((b) => b.addEventListener("click", () => loadRendite(b.dataset.rk)));
  bindCashFlow(box);
  const lbl = s.dates.map((d) => new Date(d).toLocaleDateString("de-DE", { month: "short", year: "2-digit" }));
  drawLines($("#rchart"), lbl, [{ v: s.paid, c: "rgba(255,255,255,.2)", dash: true },
    ...(s.etf ? [{ v: s.etf, c: "rgba(255,255,255,.45)", dash: true }] : []), { v: s.value, c: "rgba(255,255,255,.85)" }]);
}

function cashFlowForm(flows = []) {
  return `<details class="cf" style="margin-top:12px"><summary class="mut">Ein- oder Auszahlung eintragen</summary>
    <form id="cf-form" class="cf-form">
      <div class="field"><label for="cf-amt">Betrag in € (minus = Auszahlung)</label><input id="cf-amt" name="amount" inputmode="decimal" placeholder="500 oder -200" required></div>
      <div class="field"><label for="cf-date">Tag</label><input id="cf-date" name="date" type="date" value="${new Date().toISOString().slice(0, 10)}"></div>
      <button class="btn" type="submit">Buchen</button></form>
    <p class="foot-note" style="margin:8px 0 0">Geld, das du aufs Verrechnungskonto überweist oder abhebst. Zählt nicht als Gewinn oder Verlust.</p>
    ${flows.length ? `<div style="margin-top:6px">${flows.slice(0, 6).map((f) => `<div class="alert"><span class="dot" style="background:${f.amount >= 0 ? "var(--green)" : "var(--orange)"}"></span>
      <div><div class="t">${f.amount >= 0 ? "Einzahlung" : "Auszahlung"} ${eur(Math.abs(f.amount))}</div><div class="d">${esc(f.source || "")}</div></div><span class="time">${esc(f.date)}</span></div>`).join("")}</div>` : ""}</details>`;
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
      box.data = null;
      await refreshOverview();   // Cash und Startkapital neu; ohne Übersicht zeigte Heute „Willkommen“ wie ohne Profil
      if (S.tab === "depot") renderDepot();
    } catch (e) { toast(e.message); btn.disabled = false; }
  });
}

async function loadPlanRuns(box) {
  const r = await api(`/api/plans?${q()}`).catch(() => null);
  if (!box.isConnected || !r || !r.plans.length) return;
  const runs = r.plans.flatMap((p) => (p.runs || []).map((x) => ({ ...x, name: p.name, ticker: p.ticker })))
    .sort((a, b) => b.date.localeCompare(a.date)).slice(0, 12);
  box.innerHTML = `<article class="card" style="margin-top:14px"><div class="card-head"><div><h3 class="card-title">Sparplan-Ausführungen</h3>
    <div class="card-sub">geschätzt zum Schlusskurs am Ausführungstag · Pläne verwalten unter Depot › Sparpläne</div></div></div>
    <div style="margin-top:8px">${runs.length ? runs.map((x) => `<div class="alert"><span class="dot" style="background:var(--green)"></span>
      <div><div class="t">${esc(x.ticker)} · Sparplan ${eur(x.amount)}</div><div class="d">${esc(x.name)} · ${num(x.shares, 4)} Stück</div></div>
      <span class="time">${esc(x.date)}</span></div>`).join("") : '<div class="empty">Noch keine Ausführung.</div>'}</div></article>`;
}

async function loadDividends(box) {
  if (!box) return;
  const dv = await api(`/api/dividends?${q()}`).catch(() => null);
  if (!box.isConnected || !dv) return;
  box.innerHTML = `<div class="grid">${dv.received ? receivedCard(dv.received) : ""}${dividendCard(dv)}</div>`;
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

// Depot-Karten sortieren. "Regelstand" ist die Reihenfolge des Servers (ausgelöste Regeln zuerst).
const gainEur = (p) => (p.value_eur == null ? null : p.value_eur - p.shares * p.entry * (p.fx_entry || 1));
const DEPOT_SORT = [
  ["empfehlung", "Regelstand", null, 1],
  ["pnl_pct", "Gewinn in %", (p) => p.pnl_pct, -1],
  ["gain_eur", "Gewinn in €", gainEur, -1],
  ["value_eur", "Wert", (p) => p.value_eur, -1],
  ["entry_date", "Kaufdatum", (p) => p.entry_date, -1],
  ["name", "Name", (p) => (p.name || p.ticker).toLowerCase(), 1],
];
function drawDepotCards() {
  const box = $("#plist"), ps = S.positions || [];
  if (!box) return;
  const f = sortPref("depot", { k: "empfehlung", dir: 1 });
  const col = DEPOT_SORT.find((c) => c[0] === f.k) || DEPOT_SORT[0];
  const order = col[2] ? sortBy(ps, col[2], f.dir) : (f.dir < 0 ? [...ps].reverse() : ps);
  // Zwei Gruppen wie unter Planen › Aufteilung: ETFs (und ETCs) zählen zur ETF-Basis, Aktien und Knock-outs zu den Einzelaktien
  const isCore = (p) => p.instrument === "etf" || p.instrument === "fonds" || p.instrument === "etc";
  const core = order.filter(isCore), rest = order.filter((p) => !isCore(p));
  const group = (title, sub, list) => list.length ? `<h2 class="section">${title} <small class="mut">${sub}</small></h2>
    <div class="cards">${list.map((p, j) => positionCard(p, ps.indexOf(p), j)).join("")}</div>` : "";
  box.innerHTML = (ps.length > 1 ? sortBar("dsort", DEPOT_SORT, f) : "")
    + (ps.length ? group("ETF-Basis", "ETFs", core) + group("Einzelaktien", "Aktien und Knock-outs", rest)
      : `<div class="empty">Noch keine offenen Positionen.<br>Lies deine Abrechnungen ein oder trage einen Kauf bei einem Signal ein.
        <div class="btn-row" style="justify-content:center;margin-top:14px"><button class="btn" data-page="aktivitaet" type="button">Abrechnung einlesen</button><button class="btn ghost" data-page="signale" type="button">Zu den Signalen</button></div></div>`);
  bindSortBar("dsort", f, (k) => (DEPOT_SORT.find((c) => c[0] === k) || DEPOT_SORT[0])[3], drawDepotCards);
  box.querySelectorAll("[data-p]").forEach((el) => el.addEventListener("click", () => openPosition(ps[+el.dataset.p])));
  hydrateCharts(box);
}

async function loadDepotDay() {
  const box = $("#depot-day");
  if (!box) return;
  const profile = S.profile;
  const request = Symbol();
  box.priceRequest = request;
  try {
    const { rows } = await api(`/api/depot-tag?${q()}`);
    if (!box.isConnected || S.profile !== profile || box.priceRequest !== request || !rows.length) return;
    box.innerHTML = `<details class="card" open><summary>Depot auf einen Blick</summary>
      <p class="foot-note">Letzter Handelstag in Handelswährung · Meldungen der letzten drei Tage · Dividendentermine der nächsten 90 Tage</p>
      <ul>${rows.map((r) => {
        const news = r.news && /^https?:\/\//i.test(r.news.link)
          ? `<a href="${esc(r.news.link)}" target="_blank" rel="noopener noreferrer">${esc(r.news.title)}</a> · ${esc(r.news.source || "")}` : "";
        return `<li><b>${esc(r.ticker)}</b> · ${r.change_pct == null ? "Tagesbewegung fehlt" : pct(r.change_pct)}
          ${r.date ? ` · ${esc(r.date)}` : ""}${r.dividend ? ` · Dividende ${esc(r.dividend.pay_date)} (${esc(r.dividend.status)})` : ""}
          ${news ? `<div class="foot-note">${news}</div>` : ""}</li>`;
      }).join("")}</ul></details>`;
  } catch {
    if (box.isConnected && box.priceRequest === request && !box.children.length) box.textContent = "Depot-Tagesübersicht vorübergehend nicht verfügbar.";
  }
}

/* ---------- TR-Abrechnungen (PDF) einlesen: Vorschau, Doppelte, Grund/Gefühl, dann buchen ---------- */
const TRI_STATUS = { neu: ["neu", "green"], pruefen: ["prüfen", "orange"], doppelt: ["schon da", "grey"], "übersprungen": ["übersprungen", "grey"], fehler: ["nicht lesbar", "red"] };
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
    <div class="rows"><div class="row"><span class="k">${esc(it.date || "")}${it.ex_date ? ` <small class="mut">Ex-Tag ${esc(it.ex_date)}</small>` : ""}<br><small class="mut">${detail}</small></span><span class="v">${amount}</span></div></div>
    ${(it.skip ? [it.skip] : []).concat(it.errors || []).map((x) => `<div class="warn-line" style="color:${it.status === "fehler" ? "var(--red)" : "var(--text-2)"}">${esc(x)}</div>`).join("")}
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

async function loadJournal(group) {
  const box = $("#tj"); if (!box) return;
  try {
    const j = S.tj && group ? S.tj : await api(`/api/tradejournal?${q()}`);
    S.tj = j; if (!$("#tj")) return;
    const s = j.summary, g = j.groups.find((x) => x.key === (group || S.tjGroup || "kauf_grund")) || j.groups[0];
    S.tjGroup = g.key;
    const few = s.n && s.n < 10 ? `<p class="foot-note" style="margin:10px 0 0">Erst ${s.n} abgeschlossene Trade${s.n === 1 ? "" : "s"}: Unterschiede sind noch weitgehend Zufall. Aussagekräftig wird es ab etwa 20.</p>` : "";
    box.innerHTML = `<div class="grid">
    <article class="card" data-part="lernen"><div class="card-head"><div><h3 class="card-title">Auswertung</h3><div class="card-sub">abgeschlossene Positionen · nach Gebühren, vor Steuer</div></div>${ICON.arrow}</div>
      ${s.n ? `<div class="inset split">
        <div>${bigNumber(s.win_rate, "%", 0)}<div class="big-label">Trefferquote (${s.wins} von ${s.n})</div></div>
        <div style="text-align:right">${bigNumber(s.avg_pct, "%", 1)}<div class="big-label">Ø je Trade</div></div></div>
      <div class="rows">
        <div class="row"><span class="k">Summe</span><span class="v" style="color:${colorOf(s.sum_eur)}">${signEur(s.sum_eur)}</span></div>
        <div class="row"><span class="k">Ø Gewinner · Ø Verlierer</span><span class="v">${pct(s.avg_win_pct)} · ${pct(s.avg_loss_pct)}</span></div>
        <div class="row"><span class="k">Gewinnfaktor<br><small class="mut">Summe Gewinne ÷ Summe Verluste, über 1 = profitabel</small></span><span class="v">${num(s.profit_factor)}</span></div>
        <div class="row"><span class="k">Haltedauer Gewinner · Verlierer</span><span class="v">${num(s.avg_days_win, 0)} · ${num(s.avg_days_loss, 0)} Tage</span></div>
      </div>${few}` : '<div class="empty">Noch keine abgeschlossenen Trades.<br>Die Auswertung startet mit dem ersten Verkauf.</div>'}
    </article>
    <article class="card" data-part="lernen"><div class="card-head"><div><h3 class="card-title">Was auffällt</h3><div class="card-sub">ab ${j.min_n} Trades je Gruppe</div></div>${ICON.arrow}</div>
      ${j.insights.length ? `<ul class="reason">${j.insights.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="reason" style="padding:0">Noch nichts Belastbares. Trag bei jedem Kauf und Verkauf Grund und Gefühl ein, dann zeigt sich hier, was bei dir funktioniert.</p>`}
      ${j.flagged ? `<div class="warn-line">${j.flagged} Trade${j.flagged === 1 ? "" : "s"} mit Regel-Abweichung</div>` : ""}
      ${j.missing ? `<div class="warn-line" style="color:var(--text-2)">${j.missing} Trade${j.missing === 1 ? "" : "s"} ohne Notiz. Unter Depot › Buchungen antippen und nachtragen.</div>` : ""}
    </article>
    ${s.n ? `<article class="card" data-part="lernen"><div class="card-head"><div><h3 class="card-title">Ergebnis nach …</h3><div class="card-sub">${esc(g.label)}</div></div>${ICON.arrow}</div>
      <div class="toolbar" style="margin-top:12px"><div class="segmented" id="tj-seg">${j.groups.map((x) => `<button data-g="${x.key}" class="${x.key === g.key ? "on" : ""}">${esc(x.label)}</button>`).join("")}</div></div>
      <div class="scroll-x"><table class="bt tj-t"><thead><tr><th>${esc(g.label)}</th><th>Trades</th><th>Treffer</th><th>Ø</th><th>Summe</th></tr></thead><tbody>
      ${g.rows.map((r) => `<tr${r.n < j.min_n ? ' class="mut"' : ""}><td>${esc(r.name)}</td><td>${r.n}</td><td>${num(r.win_rate, 0)} %</td>
        <td style="color:${colorOf(r.avg_pct)}">${pct(r.avg_pct)}</td><td style="color:${colorOf(r.sum_eur)}">${signEur(r.sum_eur)}</td></tr>`).join("")}
      </tbody></table></div></article>` : ""}
    <article class="card" data-part="aktivitaet"><div class="card-head"><div><h3 class="card-title">Käufe und Verkäufe</h3><div class="card-sub">antippen, um Grund und Gefühl zu ergänzen</div></div>${ICON.arrow}</div>
      <div style="margin-top:8px">${j.entries.length ? j.entries.slice(0, 60).map((e, i) => `<div class="alert tap j-row" data-j="${i}"><span class="dot" style="background:${e.flags.length ? "var(--orange)" : e.action === "kauf" ? "var(--green)" : "var(--red)"}"></span>
        <div><div class="t">${esc(e.ticker)} · ${e.action === "kauf" ? "Kauf" : "Verkauf"}${e.net_pnl != null ? ` <span style="color:${colorOf(e.net_pnl)}">${signEur(e.net_pnl)}</span>` : ""}</div>
        <div class="d">${e.has_note ? esc([e.grund, e.gefuehl, e.plan === 0 ? "nicht nach Plan" : ""].filter(Boolean).join(" · ")) || "Notiz" : '<span class="mut">ohne Notiz, antippen</span>'}${e.notiz ? `<br>${esc(e.notiz.length > 90 ? e.notiz.slice(0, 90) + "…" : e.notiz)}` : ""}
        ${e.flags.map((f) => `<br><span style="color:var(--orange)">${esc(f)}</span>`).join("")}</div></div>
        <span class="time">${esc(e.date)}</span></div>`).join("") : '<div class="empty">Noch keine Trades.</div>'}</div></article>
    </div>`;
    showParts(box);
    box.querySelectorAll("#tj-seg button").forEach((b) => b.addEventListener("click", () => loadJournal(b.dataset.g)));
    box.querySelectorAll("[data-j]").forEach((el) => el.addEventListener("click", () => openJournalEdit(j.entries[+el.dataset.j])));
  } catch (e) { ($("#tj") || {}).innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

function openJournalEdit(e) {
  openSheet(`
    <div class="sheet-head"><div><h2>${esc(e.ticker)} · ${e.action === "kauf" ? "Kauf" : "Verkauf"}</h2><p>${esc(e.date)} · ${num(e.shares, 3)} × ${num(e.price)}${e.net_pnl != null ? ` · netto ${signEur(e.net_pnl)}` : ""}</p></div><button class="close" data-close>${ICON.close}</button></div>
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
    box.innerHTML = `<div class="grid">
    <article class="card"><div class="card-head"><div><h3 class="card-title">Steuer ${t.year}</h3><div class="card-sub">${num(st.rate * 100, 3)} % inkl. Soli${t.church_tax ? ` und ${num(t.church_tax * 100, 0)} % Kirchensteuer` : ""} · Schätzung</div></div>${ICON.arrow}</div>
      <div class="inset split">
        <div>${bigNumber(st.allowance_left, "€", 0)}<div class="big-label">Freibetrag übrig</div></div>
        <div style="text-align:right">${bigNumber(st.tax_paid, "€", 2)}<div class="big-label">Steuer gezahlt ${t.year}</div></div>
      </div>
      <div class="wbar" title="Freibetrag genutzt"><i style="width:${usedPct.toFixed(1)}%;background:${usedPct >= 100 ? "var(--orange)" : "var(--green)"}"></i></div>
      <div class="rows">
        <div class="row"><span class="k">Freistellungsauftrag<br><small class="mut">genutzt ${eur(used)} von ${eur(al)}, verfällt am 31.12.</small></span><span class="v">${num(al, 0)} €</span></div>
        <div class="row"><span class="k">Aktien-Verlusttopf<br><small class="mut">nur gegen Gewinne aus Einzelaktien</small></span><span class="v">${eur(st.stock_loss_pot)}</span></div>
        <div class="row"><span class="k">Allgemeiner Verlusttopf<br><small class="mut">ETFs, Hebelpapiere, Dividenden: gegen alles</small></span><span class="v">${eur(st.general_loss_pot)}</span></div>
        <div class="row"><span class="k">Verkäufe ${t.year} (${sold.n || 0})<br><small class="mut">nach Gebühren und Steuer</small></span><span class="v" style="color:${colorOf(sold.net)}">${signEur(sold.net || 0)}</span></div>
        ${(rl.zinsen || {}).n ? `<div class="row"><span class="k">Zinsen auf Cash ${t.year} (${rl.zinsen.n})<br><small class="mut">netto nach Abgeltungsteuer</small></span><span class="v">${eur(rl.zinsen.net)}</span></div>` : ""}
        ${div.n ? `<div class="row"><span class="k">Dividenden ${t.year} (${div.n})<br><small class="mut">netto nach Quellen- und Abgeltungsteuer</small></span><span class="v">${eur(div.net)}</span></div>` : ""}
        <div class="row"><span class="k">Steuerfrei realisierbar<br><small class="mut">Gewinn mit Aktien · mit ETFs (30 % Teilfreistellung)</small></span><span class="v">${eur(t.room.aktie)} · ${eur(t.room.etf)}</span></div>
      </div>
      <div class="btn-row"><button class="btn ghost" id="tx-edit">Steuerstand anpassen</button></div></article>
    <article class="card"><div class="card-head"><div><h3 class="card-title">Wenn du heute verkaufst</h3><div class="card-sub">je Position einzeln, nach Kauf- und Verkaufsgebühr</div></div>${ICON.arrow}</div>
      ${ps.length ? `<div class="scroll-x" style="margin-top:10px"><table class="bt"><thead><tr><th>Position</th><th>vor Steuer</th><th>Steuer</th><th>netto</th></tr></thead><tbody>
        ${ps.map((x) => `<tr title="${esc(x.note)}"><td>${esc(x.ticker)}<br><small class="mut">${esc(x.instrument === "etf" ? "ETF" : x.instrument === "fonds" ? "Renten-/Geldmarkt-ETF" : x.instrument === "etc" ? "ETC" : x.instrument === "aktie" ? "Aktie" : x.instrument)}</small></td>
          <td style="color:${colorOf(x.pnl)}">${signEur(x.pnl)}</td><td>${x.tax < -0.005 ? `<span style="color:var(--green)">${signEur(-x.tax)}</span><br><small class="mut">Erstattung</small>` : eur(Math.max(0, x.tax))}</td>
          <td style="color:${colorOf(x.net)}">${signEur(x.net)}</td></tr>`).join("")}
        </tbody></table></div>
      <div class="rows">
        <div class="row"><span class="k">Alles verkaufen: Steuer<br><small class="mut">Gewinne und Verluste miteinander verrechnet</small></span><span class="v">${t.tax_all < -0.005 ? `${eur(-t.tax_all)} zurück` : eur(t.tax_all)}</span></div>
        <div class="row"><span class="k">Alles verkaufen: netto</span><span class="v" style="color:${colorOf(t.net_all)}">${signEur(t.net_all)}</span></div>
      </div>` : '<div class="empty">Keine offenen Positionen.</div>'}
      ${(t.hints || []).map((h) => `<div class="warn-line" style="color:var(--text-2)">${esc(h)}</div>`).join("")}
      <p class="foot-note" style="margin:12px 0 0">Schätzung, keine Steuerberatung. Die echte Abrechnung macht der Broker. Tippe auf eine Position für die genaue Vorschau.</p></article>
    ${taxSettingsCard(t)}${taxExtraCards(t)}
    </div>`;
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
  const more = `<article class="card"><div class="card-head"><div><h3 class="card-title">Was sonst noch dazukommen kann</h3><div class="card-sub">Regeln, die die App nicht einzeln rechnet</div></div></div>
    <div class="rows">
      <div class="row"><span class="k">Teilfreistellung je Fondsart<br><small class="mut">§ 20 InvStG; die App rechnet ETFs als Aktienfonds</small></span></div>${ft}
      <div class="row"><span class="k">NV-Bescheinigung<br><small class="mut">Liegt das gesamte zu versteuernde Einkommen unter dem Grundfreibetrag (2026: 12.348 €), stellt das Finanzamt sie auf Antrag aus. Der Broker behält dann keine Abgeltungsteuer ein, auch über den Pauschbetrag hinaus. Die Rechnungen der App gehen von Steuerabzug aus.</small></span></div>
      <div class="row"><span class="k">Günstigerprüfung<br><small class="mut">Ist der persönliche Steuersatz unter 25 %, rechnet das Finanzamt Kapitalerträge auf Antrag (Anlage KAP) mit diesem Satz und erstattet die Differenz. Braucht das ganze Einkommen, deshalb nicht in der App.</small></span></div>
      <div class="row"><span class="k">Verlustbescheinigung<br><small class="mut">Bis 15.12. beim Broker beantragt, lassen sich Verluste aus diesem Depot in der Steuererklärung mit Gewinnen bei einer anderen Bank verrechnen. Der Topf startet dort im neuen Jahr dann leer.</small></span></div>
      <div class="row"><span class="k">Ehegatten<br><small class="mut">Bei gemeinsamem Freistellungsauftrag verrechnet die Bank zum Jahresende Verluste des einen mit Gewinnen des anderen, nur für Depots bei derselben Bank. Die App rechnet je Depot.</small></span></div>
    </div></article>`;
  return qst + vapBooked + vap + more;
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
    const col = (i) => ["var(--green)", "#7fb8ff", "#e4c26b", "#c9a7ff", "var(--orange)", "#9ad0c8"][i % 6];
    const cash = { label: "Cash", pct: r.cash_pct, c: "rgba(255,255,255,.35)" };
    const groups = {
      pos: r.positions.map((p) => ({ label: `${p.name} · ${p.market.toUpperCase()}, ${p.sector}`, pct: p.weight_pct })),
      klasse: r.asset_classes || [],
      sektor: r.sectors.map((x) => ({ label: x.sector, pct: x.pct })),
      land: r.countries || [],
    };
    const bars = (k) => groups[k].map((x, i) => ({ ...x, c: col(i) })).concat(r.positions.length || k === "pos" ? [cash] : [])
      .map((x) => `<div><div class="row"><span class="k">${esc(x.label)}</span><span class="v">${num(x.pct, 0)} %</span></div>
        <div class="wbar"><i style="width:${Math.max(1, x.pct).toFixed(1)}%;background:${x.c}"></i></div></div>`).join("");
    const SEG = [["pos", "Positionen"], ["klasse", "Anlageklasse"], ["sektor", "Branche"], ["land", "Land"]];
    const cur0 = SEG.some(([k]) => k === S.allocBy) ? S.allocBy : "pos";
    box.innerHTML = `<div class="grid">
    <article class="card"><div class="card-head"><div><h3 class="card-title">Verteilung</h3><div class="card-sub">${eur(r.equity)} Depotwert${r.usd_pct ? ` · ${num(r.usd_pct, 0)} % in Dollar` : ""}${r.fx_pct > (r.usd_pct || 0) + 0.5 ? ` · ${num(r.fx_pct, 0)} % in Fremdwährung` : ""}</div></div>${ICON.arrow}</div>
      ${r.positions.length ? `<div class="toolbar" style="margin:0 0 10px"><div class="segmented" id="alloc-seg">${SEG.map(([k, l]) => `<button data-a="${k}" class="${k === cur0 ? "on" : ""}">${l}</button>`).join("")}</div></div>` : ""}
      <div class="rows" id="alloc-rows">${bars(cur0)}</div>
      <p class="reason" id="alloc-note" style="padding:0" ${cur0 === "land" ? "" : "hidden"}>Land des Firmensitzes. ETFs streuen über viele Länder und stehen deshalb gesammelt.</p>
    </article>
    <article class="card"><div class="card-head"><div><h3 class="card-title">Was wäre wenn</h3><div class="card-sub">Stresstest über das Beta jeder Position</div></div>${ICON.arrow}</div>
      <div class="rows">${r.stress.map((x) => `<div class="row"><span class="k">${esc(x.label)}</span><span class="v ${x.eur < 0 ? "dn" : ""}">${x.eur < 0 ? "−" : ""}${eur(Math.abs(x.eur))} <span class="mut">(${num(Math.abs(x.pct), 1)} %)</span></span></div>`).join("")}</div>
      ${r.positions.length ? "" : '<p class="reason" style="padding:0">Ohne Positionen ist alles Cash, also kein Marktrisiko.</p>'}
    </article>
    <article class="card"><div class="card-head"><div><h3 class="card-title">Klumpen-Ampel</h3><div class="card-sub">gegen die Limits der aktuellen Marktlage</div></div>${ICON.arrow}</div>
      <div class="rows">${r.lights.map((l) => `<div class="row"><span class="k">${esc(l.label)}${l.hint ? `<br><small class="mut">${esc(l.hint)}</small>` : ""}</span><span class="v">${status(l.value, l.color)}</span></div>`).join("")}</div>
      ${r.plan?.tradeoff ? `<div class="warn-line">${esc(r.plan.tradeoff)}</div>` : ""}
    </article></div>`;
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
  view.innerHTML = `${head("watch")}<p class="page-sub">Werte beobachten. Der Tageslauf meldet Kursalarme, neue Signale und Quartalszahlen. Termine stehen unter Markt.</p>
    <p id="view-price-status" class="foot-note" role="status"></p>
    <article class="card"><h3 class="card-title">Hinzufügen</h3>
      <div class="inline-form">
        <div class="field"><label>Ticker (z. B. RHM.DE, NVDA)</label><input id="w-t" autocapitalize="characters" placeholder="Ticker"></div>
        <div class="field"><label>Alarm über</label><input id="w-a" inputmode="decimal" placeholder="optional"></div>
        <div class="field"><label>Alarm unter</label><input id="w-b" inputmode="decimal" placeholder="optional"></div>
        <button class="btn" id="w-go">Hinzufügen</button>
      </div></article>
    <div id="wl"><div class="skeleton"></div></div>`;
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
  ["since_pct", "Seit Aufn.", (w) => w.since_pct, -1],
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
  if (!all.length) { box.innerHTML = '<div class="empty">Noch nichts auf der Watchlist. Füge oben einen Ticker hinzu oder tippe bei einem Signal auf „Zur Watchlist“.</div>'; return; }
  const f = sortPref("watch", { k: "added", dir: -1 });
  const col = WATCH_COLS.find((c) => c[0] === f.k && c[2]) || WATCH_COLS.at(-1);
  const ws = sortBy(all, col[2], f.dir);
  const head = WATCH_COLS.map(([k, l, get]) => get
    ? `<th data-sort="${k}" class="${col[0] === k ? "on" : ""}" ${k === "comp_rank" ? 'title="Rang aus der letzten Berechnung"' : k === "since_pct" ? 'title="Kursänderung seit dem Tag, an dem die Aktie auf die Watchlist kam"' : ""}>${l}${col[0] === k ? (f.dir < 0 ? " ↓" : " ↑") : ""}</th>`
    : `<th>${l}</th>`).join("") + "<th></th>";
  box.innerHTML = `<article class="card"><div class="tscroll"><table class="t watch-t"><thead><tr>${head}</tr></thead><tbody>
      ${ws.map((w) => `<tr class="tap" data-w="${all.indexOf(w)}"><td>${esc(String(w.name ?? "").slice(0, 26))} <span class="mut">${esc(w.ticker)}</span></td>
        <td data-live-price="${esc(w.ticker)}">${w.price == null ? "–" : num(w.price) + " " + cur(w.currency)}${kursAlt(w)}</td>
        <td class="${w.change_pct == null ? "" : w.change_pct >= 0 ? "up" : "dn"}">${pct(w.change_pct)}</td>
        <td class="${(w.since_pct ?? 0) >= 0 ? "up" : "dn"}" data-live-since="${esc(w.ticker)}" ${w.added_price ? `data-p0="${w.added_price}"` : ""}
          title="${w.added_price ? `Aufnahme ${shortDate(w.added)} zu ${num(w.added_price)} ${cur(w.currency)}` : ""}">${pct(w.since_pct)}</td>
        <td>${w.comp_rank == null ? "–" : num(w.comp_rank * 100, 0) + " %"}</td>
        <td>${w.rsi14 == null ? "–" : num(w.rsi14, 0)}</td>
        <td>${w.signal ? status("Signal", "green") : status("kein", "grey")}</td>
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
    const tag = { depot: status("Depot", "orange"), watch: status("Watchlist", "green"), signal: status("Signal", "grey"), makro: status("Termin", "grey") };
    const line = (e) => e.kind === "Dividende"
      ? `<span>${esc(e.name)} <span class="mut">${esc(e.ticker)}</span><br><span class="mut">Ex-Tag · Zahlung ${dayFmt(e.pay_date, false)} · ${e.net == null ? num(e.per_share) + " " + esc(e.currency) + " je Stück" : "netto " + eur(e.net)}${e.status === "geschätzt" ? " · geschätzt" : ""}</span></span>${status("Dividende", "green")}`
      : `<span>${esc(e.name)} <span class="mut">${esc(e.ticker)}</span></span>${tag[e.group] || ""}`;
    box.innerHTML = `<article class="card"><div class="card-head"><div><h3 class="card-title">Quartalszahlen, Dividenden und Termine</h3>
      <div class="card-sub">nächste 45 Tage · Depot, Watchlist und aktuelle Signale</div></div>
      <button class="pill-btn" id="cal-r" title="Termine neu laden">${ICON.refresh}</button></div>
      <div class="cal-list">${ev.length ? ev.map((e) => `<div class="ev"><span class="d">${dayFmt(e.date)}</span>${line(e)}</div>`).join("")
        : '<div class="empty">Keine Termine gespeichert. Der Tageslauf lädt sie, oder tippe oben auf Aktualisieren.</div>'}</div></article>
`;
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
    <td class="opt">${eur(y.gross)}</td><td class="opt dn">${y.tax ? "−" + eur(y.tax) : "–"}</td><td><b>${eur(y.net)}</b></td>
    <td>${eur(y.per_month)}</td><td class="opt">${y.count}${y.estimated ? ` <span class="mut">(${y.estimated} von der App)</span>` : ""}</td></tr>`).join("");
  const items = d.items.map((r, i) => `<tr${i >= SHOW ? " data-more hidden" : ""}><td>${esc(String(r.name ?? "").slice(0, 26))} <span class="mut">${esc(r.ticker)}</span></td>
    <td>${dayFmt(r.date, false)}.${r.date.slice(2, 4)}</td>
    <td class="opt">${eur(r.gross)}</td><td class="opt dn">${r.tax ? "−" + eur(r.tax) : "–"}</td><td><b>${eur(r.net)}</b></td>
    <td class="opt">${r.source === "Abrechnung" ? status("Abrechnung", "green") : status("von der App", "grey")}</td></tr>`).join("");
  const more = d.items.length > SHOW ? `<div class="btn-row"><button class="pill-btn" data-show-all>alle ${d.items.length} Zahlungen zeigen</button></div>` : "";
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Erhaltene Dividenden</h3>
    <div class="card-sub">gebuchte Zahlungen je Jahr · netto nach Quellensteuer und Steuer</div></div></div>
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
    return `<tr${hide}><td>${esc(String(r.name ?? "").slice(0, 26))} <span class="mut">${esc(r.ticker)}${r.source === "sparplan" ? " · Sparplan" : ""}</span></td>
    <td>${dayFmt(r.ex_date, false)}</td><td>${dayFmt(r.pay_date, false)}</td>
    <td class="opt">${num(r.per_share, 4).replace(/0{1,2}$/, "")} ${cur(r.currency)}${r.amount_known ? "" : '<span class="mut">*</span>'}</td>
    <td class="opt">${r.gross == null ? "–" : eur(r.gross)}</td><td class="opt dn">${r.withholding ? "−" + eur(r.withholding) : "–"}</td>
    <td class="opt dn">${r.tax ? "−" + eur(r.tax) : "–"}</td><td><b>${r.net == null ? "–" : eur(r.net)}</b></td>
    <td class="opt">${r.status === "geschätzt" ? status("geschätzt", "grey") : status("angekündigt", "green")}</td></tr>
    ${note ? `<tr class="note"${hide}><td colspan="9" class="mut">${esc(note)}</td></tr>` : ""}`;
  }).join("");
  const more = d.items.length > SHOW ? `<div class="btn-row"><button class="pill-btn" data-show-all>alle ${d.items.length} Zahlungen zeigen</button></div>` : "";
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Dividenden nach Steuern</h3>
    <div class="card-sub">nächste 12 Monate · offene Depotpositionen${d.plans_included ? " und Sparpläne" : ""} · Schätzung, keine Steuerberatung</div></div></div>
    <div class="kpis div-kpis">
      <div><span class="mut">nächste 30 Tage netto</span><b>${eur(d.next_30.net)}</b></div>
      <div><span class="mut">12 Monate netto</span><b>${eur(t.net)}</b><span class="mut">brutto ${eur(t.gross)}</span></div>
      <div><span class="mut">Quellensteuer + Steuer</span><b>${eur(t.withholding + t.tax)}</b></div>
      <div><span class="mut">Freibetrag ${new Date().getFullYear()} übrig</span><b>${eur(d.allowance_left)}</b></div></div>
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
  return `<div class="sub" data-cmp="${esc(ticker)}"><div class="sub-title">Vergleich 1 Jahr ${ICON.arrow}</div>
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
  if (p.action === "verkaufen") return status(RULE_STATE.verkaufen, "red");
  if (p.action === "teilverkauf") return status(RULE_STATE.teilverkauf, "orange");
  if (p.action === "stop") return status(RULE_STATE.stop, "orange");
  if (p.data_issue) return status("Nicht geprüft", "orange");   // ohne aktuellen Kurs sagt „keine Regel“ nichts
  return status(RULE_STATE.halten, "green");
}

// Übersicht oben im Depot: Gesamtwert, Cash, investiert, Gewinn/Verlust und Verlust bis zu den Stops
function depotSummary(ps) {
  const o = S.overview; if (!o || !o.profile) return "";
  const p = o.profile;
  const rows = (ps || []).map((x) => {
    const cost = x.shares * x.entry * (x.fx_entry || 1), val = x.value_eur ?? cost, fx = x.fx || x.fx_entry || 1;
    const sign = x.side === "long" ? 1 : -1;
    // Ohne Stop (langfristig gehalten) gibt es keinen Stop-Verlust, der mitgezählt wird
    return { val, cost, noPrice: x.value_eur == null, noStop: x.stop == null, stopLoss: x.stop == null || x.price == null ? 0 : Math.max(0, sign * (x.price - x.stop)) * x.shares * fx };
  });
  const invested = ps ? rows.reduce((a, r) => a + r.val, 0) : o.invested;
  const open = rows.reduce((a, r) => a + r.val - r.cost, 0), stopLoss = rows.reduce((a, r) => a + r.stopLoss, 0);
  const noStop = rows.filter((r) => r.noStop).length, noPrice = rows.filter((r) => r.noPrice).length;
  const total = o.equity, since = total - p.capital;
  const cashPct = total ? p.cash / total * 100 : 100;
  return `<article class="card" style="margin-bottom:16px">
    <div class="card-head"><div><h3 class="card-title">Gesamt im Depot</h3><div class="card-sub">${esc(o.tariff)} · Start ${eur(p.capital)}</div></div>${ICON.arrow}</div>
    <div class="inset split">
      <div>${bigNumber(total, "€", 2)}<div class="big-label">Depotwert (Aktien + Cash)</div></div>
      <div style="text-align:right">${status(`${since >= 0 ? "+" : "−"}${eur(Math.abs(since))}`, since >= 0 ? "green" : "red")}<div class="big-label">${pct(o.pnl_pct)} seit Start</div></div>
    </div>
    <div class="wbar" title="Anteil investiert"><i style="width:${Math.max(0, Math.min(100, 100 - cashPct)).toFixed(1)}%;background:var(--green)"></i></div>
    <div class="rows">
      <div class="row"><span class="k">In Aktien (${o.positions} Position${o.positions === 1 ? "" : "en"})</span><span class="v">${eur(invested)} <span class="mut">(${num(100 - cashPct, 0)} %)</span></span></div>
      <div class="row"><span class="k">Cash (frei zum Kaufen)</span><span class="v">${eur(p.cash)} <span class="mut">(${num(cashPct, 0)} %)</span></span></div>
      ${cashInterestRow(o.cash_interest)}
      ${o.depot ? `<div class="row"><span class="k">ETF-Basis (breite ETFs, ohne Stop)</span><span class="v">${eur(o.depot.core_eur)} <span class="mut">(${num(total ? o.depot.core_eur / total * 100 : 0, 0)} %)</span></span></div>
      <div class="row"><span class="k">Trading-Kapital<br><small class="mut">Cash + Einzelwerte, daraus rechnen Positionsgröße und Limits</small></span><span class="v">${eur(o.depot.trading_equity)}</span></div>
      ${o.depot.dust_eur > 0 ? `<div class="row"><span class="k">Restposten<br><small class="mut">Verkauf kostet mehr als 10 %, liegen lassen</small></span><span class="v">${eur(o.depot.dust_eur)}</span></div>` : ""}` : ""}
      ${ps && ps.length ? `<div class="row"><span class="k">Offener Gewinn/Verlust${noPrice ? `<br><small class="mut">${noPrice} Position${noPrice === 1 ? "" : "en"} ohne Kurs, mit dem Einstand gerechnet</small>` : ""}</span><span class="v" style="color:var(${open < 0 ? "--red" : "--green"})">${open >= 0 ? "+" : "−"}${eur(Math.abs(open))}</span></div>
      <div class="row"><span class="k">Wenn alle Stops greifen${noStop ? `<br><small class="mut">${noStop} Position${noStop === 1 ? "" : "en"} ohne Stop nicht gezählt</small>` : ""}</span><span class="v" style="${stopLoss > 0 ? "color:var(--red)" : ""}">${stopLoss > 0 ? "−" : ""}${eur(stopLoss)} <span class="mut">(${num(total ? stopLoss / total * 100 : 0, 1)} %)</span></span></div>` : ""}
    </div>
    ${o.depot?.core_hint ? `<div class="warn-line" style="color:var(--text-2)">${esc(o.depot.core_hint)}</div>` : ""}
    ${o.cash_interest ? `<div class="btn-row"><button class="btn ghost" id="ci-btn">Zinsen auf Cash einstellen</button></div>` : ""}
  </article>`;
}

// Zinsen auf Cash je Profil: Satz und Obergrenze selbst eintragen (Broker-Konditionen), Gutschrift monatlich
function cashInterestRow(z) {
  if (!z) return "";
  const sub = z.on
    ? `${num(z.rate_pa, 2)} % im Jahr${z.cap ? ` bis ${eur(z.cap)}` : ""} · ${z.accrued > 0 ? `diesen Monat aufgelaufen ${eur(z.accrued)}` : "zählt ab dem Tag nach dem Einschalten, beim Tageslauf"}${z.year?.n ? ` · ${z.year.n}× gutgeschrieben, netto ${eur(z.year.net)}` : ""}`
    : z.rate_pa > 0 ? `${num(z.rate_pa, 2)} % eingetragen, aber ausgeschaltet` : "Zinssatz deines Brokers eintragen";
  return `<div class="row tap" id="ci-row"><span class="k">Zinsen auf Cash<br><small class="mut">${sub}</small></span><span class="v">${z.on ? `${num(z.rate_pa, 2)} %` : "aus"}</span></div>`;
}

document.addEventListener("click", (e) => { if (e.target.closest("#ci-row, #ci-btn")) openCashInterest(S.overview?.cash_interest || {}); });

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

function positionCard(p, i, pos = i) {
  return `<article class="card tap" data-p="${i}" style="animation-delay:${Math.min(pos, 8) * 40}ms">
    <div class="card-head"><div><h3 class="card-title">${esc(p.ticker)}</h3><div class="card-sub">${esc(String(p.name ?? "").slice(0, 28))} · ${p.side === "long" ? "Long" : "Short"}</div></div>${ICON.arrow}</div>
    <div class="sig-body">
      <div data-chart="${esc(p.ticker)}" ${p.stop != null ? `data-stop="${p.stop}"` : ""} ${p.tp2 || p.tp1 ? `data-target="${p.tp1 || p.tp2}"` : ""}><svg class="spark"></svg></div>
      <div class="sig-side">${actionStatus(p)}<div class="big" style="font-size:30px" data-live-pnl>${pct(p.pnl_pct)}</div></div>
    </div>
    <div class="sig-foot"><div><div class="k">${esc((p.stop !== p.initial_stop && trailNow(p)?.name) || "Stop")}</div><div class="v">${num(p.stop)} ${cur(p.currency)}</div></div>
      <div style="text-align:right"><div class="k">${esc(p.horizon_label)}</div><div class="v">${num(p.shares, 3)} Stk · seit ${esc(p.entry_date)}</div></div></div>
    ${p.value_eur != null ? `<div class="sig-foot"><div><div class="k">Wert jetzt</div><div class="v" data-live-value>${eur(p.value_eur)}</div></div>
      <div style="text-align:right"><div class="k">Gewinn/Verlust</div><div class="v" data-live-gain style="color:var(${p.pnl_pct < 0 ? "--red" : "--green"})">${(() => { const g = p.value_eur - p.shares * p.entry * (p.fx_entry || 1); return `${g >= 0 ? "+" : "−"}${eur(Math.abs(g))}`; })()}</div></div></div>` : ""}
    ${p.role === "restposten" ? `<div class="warn-line" style="color:var(--text-2)">${esc(p.reason)}</div>` : ""}
    ${p.warnings.map((w) => `<div class="warn-line">${esc(w)}</div>`).join("")}
    ${p.stop != null && p.role !== "hebel" && Math.abs(p.shares - Math.round(p.shares)) > 1e-6 && S.overview?.profile?.broker === "tr" ? `<div class="warn-line">Bruchstücke: Trade Republic nimmt dafür keine Stop-Order. Fällt der Kurs unter ${num(p.stop)}, selbst verkaufen (die App meldet es).</div>` : ""}
  </article>`;
}

function openPosition(p) {
  const sell = p.action === "verkaufen" || p.action === "teilverkauf";
  openSheet(`
    <div class="sheet-head"><div><h2>${esc(p.name || p.ticker)}</h2><p>${p.side === "long" ? "Long" : "Short"} · ${esc(p.horizon_label)}</p></div><button class="close" data-close>${ICON.close}</button></div>
    <div class="sub copy-row"><span>${esc(p.ticker)} · Einstieg ${px2(p.entry, p.currency, p.fx_entry)} am ${esc(p.entry_date)}</span><button data-copy="${esc(p.ticker)}">${ICON.copy}</button></div>
    <div class="sub"><div class="sub-title">Position ${ICON.arrow}</div>
      <div class="split" style="margin-top:10px">
        <div>${rangeBar(p.stop, p.price, p.tp1 || p.tp2, p.side, ["Stop " + num(p.stop), (p.tp1 || p.tp2) ? "Ziel " + num(p.tp1 || p.tp2) : exitName(p.horizon)],
          [rrText(rr(p.price, p.stop, p.tp1 || p.tp2)) ? `R:R ab jetzt <b>${rrText(rr(p.price, p.stop, p.tp1 || p.tp2))}</b>` : "",
           rrText(rr(p.entry, p.initial_stop ?? p.stop, p.tp1 || p.tp2)) ? `beim Einstieg ${rrText(rr(p.entry, p.initial_stop ?? p.stop, p.tp1 || p.tp2))}` : ""].filter(Boolean).join(" · "))}</div>
        <div style="text-align:right">${bigNumber(p.pnl_pct, "%", 1)}<div class="big-label">Gewinn/Verlust</div></div>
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
    <div class="sub"><div class="sub-title">Verkauf eintragen</div>
      <div class="form">
        <div class="field"><label>Verkaufskurs (${p.currency !== "EUR" ? "€, wie beim Broker" : cur(p.currency)})</label><input id="v-price" inputmode="decimal" value="${deIn((p.price || p.entry) * (p.currency !== "EUR" ? p.fx : 1))}"></div>
        <div class="field"><label>Stück (leer = alle)</label><input id="v-shares" inputmode="decimal" value="${p.action === "teilverkauf" ? deIn(p.shares / 2, 3) : ""}"></div>
      </div>
      ${journalFields("v", "verkauf", { grund: sell ? "Eigene Regel ausgelöst" : "" })}
      <div id="v-prev" class="rows"></div>
      <div class="btn-row"><button class="btn ${sell ? "danger" : "ghost"}" id="v-go">Verkauf eintragen</button></div>
    </div>`);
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
  view.innerHTML = `${head("termine")}<div id="cal"><div class="skeleton"></div></div>`;
  loadCalendar($("#cal"));
}

async function renderZinsen() {
  const o = S.overview || {};
  view.innerHTML = `${head("zinsen")}<div class="grid">${marketCards(o)}${makroCard(o)}${ratesCard(o)}<div id="lim"></div></div>`;
  try {
    S.scan = S.scan || await api(`/api/scan?${q()}`);
    if ($("#lim")) $("#lim").outerHTML = limitsCard((S.scan.info || {}).limits);
  } catch (e) { ($("#lim") || {}).innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}
// Sektoren je Markt: Übersicht mit den stärksten und schwächsten Sektoren aller Märkte, per Auswahl ein Markt im Detail
function sectorsCard(sec) {
  const keys = MARKETS.map((x) => x[0]).filter((m) => sec.some((s) => s.market === m));
  const pick = keys.includes(S.secMarket) ? S.secMarket : "alle";
  const of = (m) => sec.filter((s) => s.market === m).sort((a, b) => (b.mom_12_1 ?? -9) - (a.mom_12_1 ?? -9));
  const tag = (s) => `${esc(s.sector)} <small class="${(s.mom_12_1 ?? 0) >= 0 ? "pos" : "neg"}">${pct((s.mom_12_1 ?? 0) * 100, 0)}</small>`;
  const overview = () => `<div class="scroll-x"><table class="bt sec-t"><thead><tr><th>Markt</th><th>stärkste</th><th>schwächste</th><th>über MA200</th></tr></thead><tbody>
    ${keys.map((m) => { const r = of(m), n = Math.min(2, Math.floor(r.length / 2));
      return `<tr><td><button data-sm="${m}">${esc(marketName(m))}</button></td><td>${r.slice(0, n || 1).map(tag).join("<br>")}</td><td>${n ? r.slice(-n).reverse().map(tag).join("<br>") : "–"}</td><td>${r.filter((s) => s.above_ma200).length} von ${r.length}</td></tr>`; }).join("")}</tbody></table></div>`;
  const detail = () => of(pick).map((s) => {
    const m = s.mom_12_1 ?? 0, w = Math.min(50, Math.abs(m) * 100);
    return `<div class="bar-row"><span class="name">${esc(s.sector)}<small>${s.members} Aktien${s.above_ma200 === false ? " · unter MA200" : ""}</small></span>
      <div class="mini-bar"><i style="left:${m >= 0 ? 50 : 50 - w}%;width:${w}%;background:${m >= 0 ? "var(--green)" : "var(--red)"}"></i></div>
      <span class="num">${pct(m * 100, 0)}</span></div>`; }).join("");
  return `<article class="card" id="sec-card" style="grid-column:1/-1"><div class="card-head"><div><h3 class="card-title">Sektoren</h3><div class="card-sub">12-1-Momentum, gleichgewichtet je Markt${keys.length ? ` · ${keys.length} Märkte` : ""}</div></div>
      ${keys.length ? `<select class="hm-sel" id="sec-m" aria-label="Markt">${[["alle", "Alle Märkte"], ...keys.map((m) => [m, marketName(m)])].map(([v, l]) => `<option value="${v}" ${pick === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>` : ""}</div>
      <div style="margin-top:10px">${!keys.length ? '<div class="empty">Keine Sektordaten. Tipp: find-stocks daten info</div>' : pick === "alle" ? overview() : detail()}</div>
    </article>`;
}
function bindSectors(sec) {
  const show = (m) => { S.secMarket = m; $("#sec-card").outerHTML = sectorsCard(sec); bindSectors(sec); };
  $("#sec-m")?.addEventListener("change", (e) => show(e.target.value));
  $("#sec-card")?.querySelectorAll("button[data-sm]").forEach((b) => b.addEventListener("click", () => show(b.dataset.sm)));
}
function limitsCard(lim) {
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Limits</h3><div class="card-sub">passen sich Depotgröße und Marktlage an</div></div>${ICON.arrow}</div>
      ${lim ? `<div class="rows">
        ${lim.plan?.equity ? `<div class="row"><span class="k">Depot</span><span class="v">${eur(lim.plan.equity)}</span></div>
        <div class="row"><span class="k">Mindestposition<br><small class="mut">Gebühren höchstens 1 %</small></span><span class="v">${eur(lim.plan.min_position)}</span></div>
        <div class="row"><span class="k">Risiko je Trade<br><small class="mut">bei typischem Stop ${num(lim.plan.typ_stop_pct, 0)} %</small></span><span class="v">${num(lim.plan.eff_risk_pct, 1)} %</span></div>` : ""}
        <div class="row"><span class="k">Max. Positionen${lim.plan?.binding ? `<br><small class="mut">begrenzt durch ${esc(lim.plan.binding)}</small>` : ""}</span><span class="v">${lim.max_positions}</span></div>
        <div class="row"><span class="k">Gesamtrisiko offen</span><span class="v">${num(lim.open_risk_cap_pct, 1)} % · ${eur(lim.open_risk_cap_eur)}</span></div>
        <div class="row"><span class="k">Max. Korrelation</span><span class="v">${num(lim.max_corr)}</span></div>
        ${Object.entries(lim.market_share || {}).map(([m, v]) => `<div class="row"><span class="k">Anteil ${m.toUpperCase()}</span><span class="v">${num(v * 100, 0)} %</span></div>`).join("")}
        ${Object.entries(lim.sector_limits || {}).map(([s, n]) => `<div class="row"><span class="k">${esc(s)}</span><span class="v">${n}</span></div>`).join("")}
      </div>${(lim.notes || []).map((n) => `<div class="warn-line">${esc(n)}</div>`).join("")}` : '<div class="empty">Noch kein Scan.</div>'}
    </article>`;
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
function backtestCard(bt) {
  S.btRows = bt;
  return `<article class="card" style="grid-column:1/-1"><div class="card-head"><div><h3 class="card-title">Backtest</h3><div class="card-sub">nach Gebühren und Spread · robust = t ≥ 3 (t mit Monats-Clustern), DSR > 0,95, Jahre und letzte 30 % positiv · ${SURV}</div></div>${ICON.arrow}</div>
      <div id="bt-box">${backtestRunHtml(bt)}</div>
      <p class="foot-note" style="margin:8px 0 0">Die Regeln wurden auf Daten bis 2026 gewählt, die letzten 30 % des Zeitraums sind daher keine unabhängige Kontrolle. „Robust“ heißt nur: nach Kosten verlässlich im Plus. In einem steigenden Markt gelingt das auch Zufallskäufen. Ob die Regel mehr bringt als der Index, steht getrennt daneben: Alpha = Ø nach Kosten minus Index-ETF des Markts mit Dividenden, belegt ab t ≥ 2 (t nach Newey-West, weil sich die Trades überlappen).</p>
      ${bt.length ? `<div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>Setup</th><th>Horizont</th><th>Trades</th><th>Ø netto</th><th>t</th><th>DSR</th><th>Nach Kosten</th><th>Alpha</th><th>Mehr als der Index</th></tr></thead><tbody>
        ${bt.map((r) => `<tr><td>${esc(r.setup)} <small style="color:var(--text-3)">${esc(r.side)}</small></td><td>${esc(r.horizon)}</td><td>${r.trades}</td>
          <td class="${r.avg_net_pct > 0 ? "pos" : "neg"}">${pct(r.avg_net_pct)}</td><td>${num(r.t_stat)}</td><td>${num(r.dsr)}</td>
          <td>${r.robust ? status("robust", robustFarbe(r)) : r.avg_net_pct > 0 ? status("unsicher", "orange") : status("verliert", "red")}</td>
          <td>${alphaText(r)}</td><td>${status(gegenIndex(r).kurz, gegenIndex(r).col)}</td></tr>`).join("")}
      </tbody></table></div>` : '<div class="empty">Noch kein Backtest. Oben auf „Backtest neu rechnen“ tippen.</div>'}
    </article>`;
}
function forwardCard(jr, vg) {
  return `<article class="card" style="grid-column:1/-1"><div class="card-head"><div><h3 class="card-title">Vorwärtstest</h3><div class="card-sub">echte Signale seit dem Start, nach Kosten, gleiche Regeln wie der Backtest · unter ~30 Signalen je Zeile vor allem Zufall</div></div>${ICON.arrow}</div>
      ${jr ? `<p class="reason" style="padding:0">${jr.saved} Signale gespeichert, ${jr.evaluated} ausgewertet, ${jr.unfilled} nicht ausgeführt (Kurslücke), ${jr.overlaps} überlappend (zählen nicht)</p>
      <p class="reason" style="padding:0">Achtung: Zuerst enden die Trades, die am Stop scheitern, die Gewinner laufen noch und fehlen hier. Trefferquote und Ø netto sind deshalb in den ersten Monaten zu schlecht und nicht mit dem Backtest daneben vergleichbar.</p>` : ""}
      ${jr && jr.running && jr.running.n ? `<p class="reason" style="padding:0">Laufend: ${jr.running.n} Signale, im Schnitt ${num(jr.running.avg_days, 0)} Handelstage alt, Ø ${pct(jr.running.avg_pct)} seit Einstieg${jr.running.avg_bench_pct == null ? "" : ` gegen ${pct(jr.running.avg_bench_pct)} beim Index; ${num(jr.running.beat_rate, 0)} % liegen vor dem Index`} (vor Kosten, Zwischenstand, über wenige Wochen vor allem Zufall).</p>` : ""}
      ${jr && jr.rows.length ? `<div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>Setup</th><th>Horizont</th><th>Signale</th><th>Treffer</th><th>Ø netto</th><th>Ø brutto</th><th>Backtest Ø netto</th></tr></thead><tbody>
        ${jr.rows.map((r) => `<tr><td>${esc(r.setup)} <small style="color:var(--text-3)">${esc(r.side)}</small></td><td>${esc(r.horizon)}</td><td>${r.n}</td>
          <td>${num(r.win_rate, 0)} %</td><td class="${r.avg_net_pct > 0 ? "pos" : "neg"}">${pct(r.avg_net_pct)}</td><td>${pct(r.avg_gross_pct)}</td><td>${r.bt_avg_net_pct == null ? "–" : pct(r.bt_avg_net_pct)}</td></tr>`).join("")}
      </tbody></table></div>` : '<div class="empty">Noch keine ausgewerteten Signale. Sie erscheinen, sobald der Horizont der ersten Signale abgelaufen ist.</div>'}
      ${vg && vg.journal && vg.journal.n ? `<p class="reason" style="padding:0;margin-top:10px">Gegen ${esc(vg.depot.etf_name)} im selben Zeitraum: Signale Ø ${pct(vg.journal.avg_net_pct)} nach Kosten, ETF Ø ${pct(vg.journal.avg_etf_pct)}; ${num(vg.journal.beat_rate, 0)} % der Signale lagen vor dem ETF.</p>` : ""}
    </article>`;
}

async function renderHeatmapPage() {
  view.innerHTML = `${head("heatmap")}<div id="heat"><div class="skeleton" style="height:420px"></div></div><div id="mk"><div class="skeleton"></div></div>`;
  loadHeatmap();
  try {
    S.scan = S.scan || await api(`/api/scan?${q()}`);
    if (!$("#mk")) return;
    const sec = (S.scan.info || {}).sectors || [];
    $("#mk").innerHTML = `<div class="grid">${sectorsCard(sec)}</div>`;
    bindSectors(sec);
  } catch (e) { ($("#mk") || {}).innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

// Lernen: die Frage "lohnt sich der Screener gegen den ETF?" zuerst, dann eigenes Verhalten, dann die Tests
async function renderLernen() {
  view.innerHTML = `${head("lernen")}<div id="vg">${'<div class="skeleton"></div>'}</div>
    <h2 class="section">Dein Verhalten</h2><div id="tj"><div class="skeleton"></div></div>
    <h2 class="section">Tests</h2><div id="mk">${'<div class="skeleton"></div>'.repeat(2)}</div>`;
  loadJournal();
  try {
    const [bt, jr, vg, er, gw, tf, ad, fr, ht] = await Promise.all([api(`/api/backtest?${q()}`), api(`/api/journal?${q()}`).catch(() => null),
      api(`/api/vergleich?${q()}`).catch(() => null), api("/api/etfrotation").catch(() => null), api("/api/gewinnwachstum").catch(() => null),
      api("/api/trendfolge").catch(() => null), api("/api/analystendepot").catch(() => null), api("/api/faktorrotation").catch(() => null), api("/api/hebeltrend").catch(() => null)]);
    if (!$("#mk")) return;
    $("#vg").innerHTML = vg ? `<div class="grid">${vergleichCards(vg)}</div>` : '<div class="empty">Vergleich mit dem ETF gerade nicht verfügbar.</div>';
    $("#mk").innerHTML = `<div class="grid">${forwardCard(jr, vg)}${backtestCard(bt)}
      ${gw ? gewinnwachstumCard(gw) : ""}${tf ? trendfolgeCard(tf) : ""}${ad ? analystenDepotCard(ad) : ""}${fr ? faktorRotationCard(fr) : ""}${ht ? hebelTrendCard(ht) : ""}${er ? etfRotationCard(er) : ""}</div>`;
    bindBacktestRun();
    if (S.overview?.job?.running && S.overview.job.mode === "backtest") pollJob();
  } catch (e) { ($("#mk") || {}).innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

/* ---------- US-Sektor-Rotation (Kandidat aus Runde 5, nur Vorwärtstest) ---------- */

function etfRotationCard(er) {
  const bt = er.backtest || {}, dd = bt.dd || {};
  const head = `<div class="card-head"><div><h3 class="card-title">Sektor-Rotation USA</h3><div class="card-sub">die 3 stärksten US-Sektoren nach 12-Monats-Momentum, einmal im Monat prüfen · Kandidat, noch kein Kaufsignal</div></div>${ICON.arrow}</div>`;
  const btTable = `<div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>Backtest nach Steuern</th><th>Rotation</th><th>Welt-ETF</th><th>S&amp;P 500</th></tr></thead><tbody>
    ${(bt.zeilen || []).map((z) => `<tr><td>${esc(z.zeitraum)}</td><td class="${z.rotation >= z.sp500 ? "pos" : "neg"}">${pct(z.rotation)}</td><td>${pct(z.welt)}</td><td>${pct(z.sp500)}</td></tr>`).join("")}
    <tr><td>größter Rückgang</td><td>${pct(dd.rotation, 0)}</td><td>${pct(dd.welt, 0)}</td><td>${pct(dd.sp500, 0)}</td></tr></tbody></table></div>
    <p class="foot-note" style="margin:10px 0 0">Pro Jahr, Median von 20 Läufen, 1.600 € und 3 Plätze, TR 1 € je Order, Spread, Abgeltungsteuer mit 30 % Teilfreistellung. Gegen den Welt-ETF vorn, gegen den S&amp;P 500 nur bis 2016 (2008 rechtzeitig raus), seit 2017 gleichauf. Von 12 getesteten Varianten hat nur diese bestanden, Länder- und Europa-Sektoren lagen klar hinter dem ETF. Deshalb nur Beobachtung, keine Regel. Rund ${num(bt.orders_pa, 0)} Orders im Jahr.</p>`;
  if (!er.available) return `<article class="card" style="grid-column:1/-1">${head}<div class="empty">Noch keine Kurse für ${esc((er.missing || []).join(", "))}. Der nächste Tageslauf lädt sie.</div>${btTable}</article>`;
  const rows = er.ranking.map((r) => `<tr><td>${r.platz}</td><td>${esc(r.name)} <small style="color:var(--text-3)">${esc(r.ticker)}</small>${r.ucits ? `<br><small class="mut">${esc(r.ucits.xetra)} · ${esc(r.ucits.isin)}</small>` : '<br><small class="mut">kein UCITS-Gegenstück</small>'}</td>
    <td class="${r.mom12 >= 0 ? "pos" : "neg"}">${pct(r.mom12, 0)}</td><td>${r.mom6 == null ? "–" : pct(r.mom6, 0)}</td><td>${r.ueber_ma200 ? "ja" : "nein"}</td>
    <td>${r.im_modell ? status("im Modell", "green") : ""}</td></tr>`).join("");
  const ch = (er.changes || []).slice().reverse().map((c) => `${esc(c.date)}: ${c.rein.length ? "rein " + esc(c.rein.join(", ")) : ""}${c.rein.length && c.raus.length ? ", " : ""}${c.raus.length ? "raus " + esc(c.raus.join(", ")) : ""}`).join(" · ");
  return `<article class="card" style="grid-column:1/-1">${head}
    <p class="reason" style="padding:0">Modell heute (${esc(er.date)}): ${er.held.length ? er.held.map((t) => `<b>${esc((er.ranking.find((r) => r.ticker === t) || {}).name || t)}</b>`).join(", ") : "kein Sektor mit positivem Momentum, alles Bargeld"}. Nächste Prüfung: erster Handelstag ab ${esc(er.next_decision || "")}.</p>
    <div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>#</th><th>Sektor · bei TR kaufbar als</th><th>12-1 Mon.</th><th>6 Mon.</th><th>über MA200</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
    ${ch ? `<p class="foot-note" style="margin:10px 0 0">Letzte Wechsel: ${ch}</p>` : ""}
    <p class="foot-note" style="margin:6px 0 0">Regel: ${esc(er.regel)}. Kurse der US-ETFs in Euro; kaufen würde man den UCITS-ETF mit demselben Index (Kürzel und ISIN unter dem Namen).</p>
    ${btTable}</article>`;
}

/* ---------- Gewinnwachstum (Kandidat aus Runde 6, nur Beobachtung) ---------- */

const deDate = (iso) => (iso ? String(iso).slice(0, 10).split("-").reverse().join(".") : "–");

function gewinnwachstumCard(gw) {
  const head = `<div class="card-head"><div><h3 class="card-title">Beobachtung Gewinnwachstum</h3><div class="card-sub">${esc(gw.version)} · Momentum plus Gewinnwachstum aus SEC-Zahlen, nur US-Aktien · läuft seit ${esc(deDate(gw.start))} mit · kein Kaufsignal</div></div>${ICON.arrow}</div>`;
  if (gw.leer) return `<article class="card" style="grid-column:1/-1">${head}<div class="empty">Startet mit dem ersten Tageslauf ab ${esc(deDate(gw.start))}. Erste Auswertung am ${esc(deDate(gw.pruefung))}.</div></article>`;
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
  return `<article class="card" style="grid-column:1/-1">${head}
    <p class="reason" style="padding:0">${status(u.stufe || "zu früh", col[u.stufe] || "grey")} ${esc(u.text || "")}</p>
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
    <p class="foot-note" style="margin:10px 0 0">Regel: ${esc(gw.regel || "")}. Im Backtest 2012–2026 (Runde 6, ${SURV}) nach Steuern 14,1 % pro Jahr gegen 12,0 % beim Welt-ETF, in beiden Zeithälften vorn, je Trade aber nur t ≈ 1. Deshalb nur beobachten. Erste Auswertung am ${esc(deDate(gw.pruefung))}, zweite am ${esc(deDate(gw.pruefung_2))}.${gw.sec_hinweis ? " " + esc(gw.sec_hinweis) + "." : ""}</p>
  </article>`;
}

/* ---------- Faktor-Rotation (Kandidat aus Runde 25, nur Beobachtung) ---------- */

const MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
const monatName = (ym) => (ym ? `${MONATE[Number(String(ym).slice(5, 7)) - 1] || ""} ${String(ym).slice(0, 4)}` : "");

function faktorRotationCard(fr) {
  const head = `<div class="card-head"><div><h3 class="card-title">Beobachtung Faktor-Rotation</h3><div class="card-sub">${esc(fr.version)} · 20 % im Faktor-ETF mit der besten 12-Monats-Rendite, monatlich prüfen · ab ${esc(monatName(fr.start))} · kein Kaufsignal</div></div>${ICON.arrow}</div>`;
  const foot = `<p class="foot-note" style="margin:10px 0 0">Im Backtest 1991–2026 (Runde 25) Sparplan nach Steuern 8,7 % statt 8,1 % beim Welt-ETF, mit den echten ETFs seit 2016 11,5 % statt 10,7 %. Aber nicht robust: Mit einem Monat älterem Signal bleibt seit 2008 nichts, seit 2017 t 1,0. Deshalb nur Beobachtung, keine Regel. Erste Auswertung am ${esc(deDate(fr.pruefung))}, entschieden wird am ${esc(deDate(fr.pruefung_2))}.</p>`;
  if (fr.leer) return `<article class="card" style="grid-column:1/-1">${head}<div class="empty">Startet mit dem nächsten Tageslauf.</div>${foot}</article>`;
  if (fr.fehlt && fr.fehlt.length) return `<article class="card" style="grid-column:1/-1">${head}<div class="empty">Noch keine Kurse für ${esc(fr.fehlt.join(", "))}. Der nächste Tageslauf lädt sie.</div>${foot}</article>`;
  const fk = fr.faktoren || {}, a = fr.aktuell || {}, z = a.zwoelf_monate || {};
  const u = fr.urteil || {}, ss = fr.seit_start || {};
  const col = { "hält": "green", "hält nicht": "red", "Zwischenstand": "grey" };
  const cls = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
  const p = (x) => (x == null ? "–" : pct(x));
  const rows = Object.keys(fk).map((k) => `<tr><td>${esc(fk[k].name)} <small style="color:var(--text-3)">${esc(fk[k].etf)}</small><br><small class="mut">${esc(fk[k].beschreibung)}</small></td>
    <td class="${cls(z[k])}">${p(z[k])}</td><td>${a.wahl === k ? status("gewählt", "green") : ""}</td></tr>`).join("");
  const welt = z.w == null ? "" : `<tr><td>Welt-ETF zum Vergleich</td><td class="${cls(z.w)}">${p(z.w)}</td><td></td></tr>`;
  const n = fr.n_monate || 0;
  return `<article class="card" style="grid-column:1/-1">${head}
    <p class="reason" style="padding:0">${status(u.stufe || "zu früh", col[u.stufe] || "grey")} ${esc(u.text || "")}</p>
    ${a.wahl ? `<p class="reason" style="padding:0;margin-top:8px">Wahl der Regel für ${esc(monatName(a.monat))}: <b>${esc((fk[a.wahl] || {}).name || a.wahl)}</b> (${esc((fk[a.wahl] || {}).etf || "")}).</p>` : ""}
    <div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>Faktor · ETF bei TR</th><th>12 Monate</th><th></th></tr></thead><tbody>${rows}${welt}</tbody></table></div>
    ${n ? `<div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>seit Start (${n} Monate, ${fr.wechsel || 0} Wechsel)</th><th>Rendite</th></tr></thead><tbody>
      <tr><td>Rotationsteil (nach Spread)</td><td class="${cls(ss.rotation)}">${p(ss.rotation)}</td></tr>
      <tr><td>Welt-ETF</td><td class="${cls(ss.welt)}">${p(ss.welt)}</td></tr>
      <tr><td>feste Mischung der vier Faktoren</td><td class="${cls(ss.fest)}">${p(ss.fest)}</td></tr></tbody></table></div>` : ""}
    <p class="foot-note" style="margin:10px 0 0">Regel: ${esc(fr.regel || "")}.</p>${foot}</article>`;
}

/* ---------- Hebel-Trend-Mix (Kandidat aus Runde 32c, nur Beobachtung) ---------- */

function hebelTrendCard(ht) {
  const head = `<div class="card-head"><div><h3 class="card-title">Beobachtung Hebel-Trend-Mix</h3><div class="card-sub">${esc(ht.version)} · Papierdepot: Anteil im 2x-Welt-ETF nach vier Trendlinien, Rest Staatsanleihen · ab ${esc(monatName(ht.start))} · keine Order, kein Kaufsignal</div></div>${ICON.arrow}</div>`;
  const foot = `<p class="foot-note" style="margin:10px 0 0">Im Nachbau (USA ab 1926, SPY seit 1993, Developed World ab 1990) nach Steuern deutlich vor dem Welt-ETF, aber mit Rückgängen von rund −46 % im Median und −63 % im schlimmsten Fall. Nachgebildet, nicht handelbar so wie hier. 2x-ETF aus Tagesrenditen gerechnet, Anleihen in Dollar, vor Steuern. Erste Auswertung am ${esc(deDate(ht.pruefung))}, entschieden wird am ${esc(deDate(ht.pruefung_2))}.</p>`;
  if (ht.leer) return `<article class="card" style="grid-column:1/-1">${head}<div class="empty">Startet mit dem nächsten Tageslauf.</div>${foot}</article>`;
  if (ht.fehlt && ht.fehlt.length) return `<article class="card" style="grid-column:1/-1">${head}<div class="empty">Noch keine Kurse für ${esc(ht.fehlt.join(", "))}. Der nächste Tageslauf lädt sie.</div>${foot}</article>`;
  const a = ht.aktuell || {}, u = ht.urteil || {}, ss = ht.seit_start || {};
  const col = { "hält": "green", "hält nicht": "red", "Zwischenstand": "grey" };
  const cls = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
  const p = (x) => (x == null ? "–" : pct(x));
  const n = ht.n_monate || 0;
  return `<article class="card" style="grid-column:1/-1">${head}
    <p class="reason" style="padding:0">${status(u.stufe || "zu früh", col[u.stufe] || "grey")} ${esc(u.text || "")}</p>
    ${a.anteil != null ? `<p class="reason" style="padding:0;margin-top:8px">Wahl der Regel für ${esc(monatName(a.monat))}: <b>${Math.round(a.anteil * 100)} % im 2x-ETF</b>, ${Math.round((1 - a.anteil) * 100)} % in Anleihen.</p>` : ""}
    ${n ? `<div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>seit Start (${n} Monate)</th><th>Rendite</th></tr></thead><tbody>
      <tr><td>Hebel-Trend-Mix</td><td class="${cls(ss.mix)}">${p(ss.mix)}</td></tr>
      <tr><td>Welt-ETF</td><td class="${cls(ss.welt)}">${p(ss.welt)}</td></tr>
      <tr><td>2x-ETF ohne Filter</td><td class="${cls(ss.x2)}">${p(ss.x2)}</td></tr></tbody></table></div>` : ""}
    <p class="foot-note" style="margin:10px 0 0">Regel: ${esc(ht.regel || "")}.</p>${foot}</article>`;
}

/* ---------- Trendfolge am 52-Wochen-Hoch (Kandidat aus Runde 9, nur Beobachtung) ---------- */

function trendfolgeCard(tf) {
  const head = `<div class="card-head"><div><h3 class="card-title">Beobachtung Trendfolge</h3><div class="card-sub">${esc(tf.version)} · Kauf am neuen 52-Wochen-Hoch, Verkauf rund 20 % unter dem Hoch, alle Märkte · läuft seit ${esc(deDate(tf.start))} mit · kein Kaufsignal</div></div>${ICON.arrow}</div>`;
  if (tf.leer) return `<article class="card" style="grid-column:1/-1">${head}<div class="empty">Startet mit dem nächsten Tageslauf. Erste Auswertung am ${esc(deDate(tf.pruefung))}.</div></article>`;
  const t = tf.je_trade || {}, d = tf.depot || {}, u = tf.urteil || {};
  const col = { "hält": "green", "hält nicht": "red" };
  const cls = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
  const p = (x) => (x == null ? "–" : pct(x));
  const hits = (tf.treffer || {}).liste || [];
  const mk = Object.entries(tf.je_markt || {}).map(([m, v]) => `${esc(m.toUpperCase())} ${v.trades}${v.avg_vorsprung_pct == null ? "" : ` (${pct(v.avg_vorsprung_pct)})`}`).join(" · ");
  return `<article class="card" style="grid-column:1/-1">${head}
    <p class="reason" style="padding:0">${status(u.stufe || "zu früh", col[u.stufe] || "grey")} ${esc(u.text || "")}</p>
    <div class="rows">
      <div class="row"><span class="k">Trades (beendet / offen)</span><span class="v">${t.trades || 0} (${t.beendet || 0} / ${t.offen || 0})</span></div>
      <div class="row"><span class="k">Ø je Trade in Euro</span><span class="v ${cls(t.avg_netto_pct)}">${p(t.avg_netto_pct)}</span></div>
      <div class="row"><span class="k">Ø Welt-ETF im selben Zeitraum</span><span class="v">${p(t.avg_etf_pct)}</span></div>
      <div class="row"><span class="k">Ø Vorsprung vor dem ETF${t.t_vorsprung == null ? "" : `<br><small class="mut">t ${num(t.t_vorsprung, 1)} · ${num(t.vor_etf_pct, 0)} % der Trades vorn</small>`}</span><span class="v ${cls(t.avg_vorsprung_pct)}">${p(t.avg_vorsprung_pct)}</span></div>
      <div class="row"><span class="k">Depot 1.600 €, 3 Plätze, nach Steuern</span><span class="v ${cls(d.rendite_pct)}">${p(d.rendite_pct)}</span></div>
      <div class="row"><span class="k">Welt-ETF nach Steuern</span><span class="v">${p(d.etf_rendite_pct)}</span></div>
    </div>
    ${mk ? `<p class="foot-note" style="margin:10px 0 0">Je Markt (Trades, Ø Vorsprung): ${mk}</p>` : ""}
    <p class="reason" style="padding:0;margin-top:10px">${hits.length ? `Neue Hochs am ${esc(deDate(tf.treffer.datum))} (würden morgen gekauft, wenn die Regel gälte): ${hits.map((h) => esc(h.ticker)).join(", ")}` : "Heute keine neuen Hochs."} Offene Trades der Regel: ${(tf.offen || []).length}.</p>
    <p class="foot-note" style="margin:10px 0 0">Regel: ${esc(tf.regel || "")}. Im Backtest 2012–2026 (Runde 9, ${SURV}) je Trade in allen 11 Märkten vor dem eigenen Index, im Depot mit 3 Plätzen aber nicht vor dem Welt-ETF (11,0 % gegen 11,5 % pro Jahr): Wenige große Gewinner tragen den Schnitt, der typische Trade verdient wenig. Deshalb nur beobachten. Erste Auswertung am ${esc(deDate(tf.pruefung))}, zweite am ${esc(deDate(tf.pruefung_2))}.</p>
  </article>`;
}

/* ---------- Analysten-Score-Depot S&P 400 (Kandidat aus Runde 17, nur Beobachtung) ---------- */

function analystenDepotCard(ad) {
  const head = `<div class="card-head"><div><h3 class="card-title">Beobachtung Analysten-Score Mittelwerte</h3><div class="card-sub">${esc(ad.version)} · S&amp;P 400, oberstes Zehntel des Scores, Wechsel am Monatsende · läuft seit ${esc(deDate(ad.start))} mit · kein Kaufsignal</div></div>${ICON.arrow}</div>`;
  if (ad.leer) return `<article class="card" style="grid-column:1/-1">${head}<div class="empty">Startet mit dem nächsten Tageslauf. Erste Auswertung am ${esc(deDate(ad.pruefung))}.</div></article>`;
  const t = ad.je_trade || {}, d = ad.depot || {}, u = ad.urteil || {}, a = ad.alpha_markt || {};
  const col = { "hält": "green", "hält nicht": "red" };
  const cls = (x) => (x == null ? "" : x >= 0 ? "pos" : "neg");
  const p = (x) => (x == null ? "–" : pct(x));
  const rl = (ad.rangliste || {}).monatsende;
  return `<article class="card" style="grid-column:1/-1">${head}
    <p class="reason" style="padding:0">${status(u.stufe || "zu früh", col[u.stufe] || "grey")} ${esc(u.text || "")}</p>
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
    <p class="foot-note" style="margin:10px 0 0">Regel: ${esc(ad.regel || "")}. Im Backtest (Runde 17, S&amp;P 400 zeitpunktgenau 2012–2026) je Trade rund 3 Prozentpunkte vor der Basisregel, im Depot nach Steuern aber nicht verlässlich vor dem Welt-ETF. Deshalb nur beobachten, unverändert. Erste Auswertung am ${esc(deDate(ad.pruefung))}, zweite am ${esc(deDate(ad.pruefung_2))}.</p>
  </article>`;
}

/* ---------- Screener gegen Welt-ETF (Vorwärtstest und Depot-Backtest) ---------- */

function vergleichCards(vg) {
  const d = vg.depot || {}, t = d.total, v = d.verdict, w = d.whole;
  const col = { "grün": "green", rot: "red", orange: "orange", grau: "grey" };
  const live = `<article class="card" style="grid-column:1/-1"><div class="card-head"><div><h3 class="card-title">Einzelaktien gegen ETF</h3><div class="card-sub">jeder echte Trade gegen denselben Betrag in ${esc(d.etf_name || "ETF")} am selben Tag · vor Steuer · Entscheidung nach 12–18 Monaten</div></div>${ICON.arrow}</div>
    ${t ? `<p class="reason" style="padding:0">${status(v.level === "grün" ? "Einzelaktien vorne" : v.level === "rot" ? "ETF vorne" : "abwarten", col[v.level] || "grey")} ${esc(v.text)}</p>
      <div class="rows"><div class="row"><span class="k">Einzelaktien (${t.trades} Trades, ${t.closed} beendet)</span><span class="v ${t.pnl >= 0 ? "pos" : "neg"}">${eur(t.pnl)} · ${pct(t.pnl_pct)}</span></div>
      <div class="row"><span class="k">Gleicher Betrag im ETF</span><span class="v">${eur(t.etf_pnl)} · ${pct(t.etf_pct)}</span></div>
      <div class="row"><span class="k">Differenz<br><small class="mut">${num(t.beat_rate, 0)} % der Trades vor dem ETF · seit ${esc(t.first_date)}, ${num(t.months, 0)} Monate</small></span><span class="v ${t.diff >= 0 ? "pos" : "neg"}">${eur(t.diff)}</span></div>
      <div class="row"><span class="k">Steuer bisher (Einzelaktien)</span><span class="v">${eur(t.tax)}</span></div></div>
      <div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>Aktie</th><th>Kauf</th><th>Verkauf</th><th>Einsatz</th><th>Ergebnis</th><th>ETF</th><th>Differenz</th></tr></thead><tbody>
      ${d.trades.map((r) => `<tr><td>${esc(r.ticker)}</td><td>${esc(r.entry_date)}</td><td>${r.exit_date ? esc(r.exit_date) : "offen"}</td><td>${eur(r.invested)}</td>
        <td class="${r.pnl >= 0 ? "pos" : "neg"}">${pct(r.pnl_pct)}</td><td>${pct(r.etf_pct)}</td><td class="${(r.diff || 0) >= 0 ? "pos" : "neg"}">${eur(r.diff)}</td></tr>`).join("")}
      </tbody></table></div>` : `<div class="empty">Noch keine Einzelaktien-Trades in diesem Profil. ETF-Käufe und importierte Sparpläne zählen hier nicht.</div>`}
    ${w ? `<p class="reason" style="padding:0;margin-top:10px">Ganzes Profil mit Cash seit ${esc(w.start)}: ${eur(w.equity)} (${pct(w.pct)}) gegen ${eur(w.etf_value)} (${pct(w.etf_pct)}), wenn Startkapital und spätere Einzahlungen jeweils am Tag der Einzahlung in den ETF gegangen wären.</p>` : ""}
    ${d.etf_available === false ? `<div class="warn-line">Keine Kurse für ${esc(d.etf)}. Der nächste Tageslauf lädt sie.</div>` : ""}
  </article>`;
  const bts = vg.backtest || {};
  const keys = Object.keys(bts).sort();
  const sim = keys.length ? `<article class="card" style="grid-column:1/-1"><div class="card-head"><div><h3 class="card-title">Depot-Backtest nach Steuern</h3><div class="card-sub">echtes kleines Depot: ganze Stücke, 1 € je Order, Spread, Euro-Kurs, Abgeltungsteuer mit Soli und Freibetrag, gegen ${esc((bts[keys[0]] || {}).etf_name || "ETF")}</div></div>${ICON.arrow}</div>
    <div class="scroll-x" style="margin-top:12px"><table class="bt"><thead><tr><th>Variante</th><th>Zeitraum</th><th>Start</th><th>Einzelaktien pro Jahr<br><small>Median (10–90 %)</small></th><th>ETF pro Jahr</th><th>besser als ETF</th><th>größter Rückgang</th><th>Steuer</th></tr></thead><tbody>
    ${keys.map((k) => { const b = bts[k], sp = b.streuung || {}; const med = sp.cagr_median ?? b.cagr_after_tax; return `<tr><td>${esc(k.replace("_", " "))}</td><td>${esc(b.start.slice(0, 4))}–${esc(b.end.slice(0, 4))}</td><td>${eur(b.capital)}</td>
      <td class="${med >= b.etf_cagr_after_tax ? "pos" : "neg"}">${pct(med)}${sp.runs ? ` <small class="mut">(${pct(sp.cagr_p10, 0)} bis ${pct(sp.cagr_p90, 0)})</small>` : ""}</td><td>${pct(b.etf_cagr_after_tax)}</td>
      <td>${sp.runs ? num(sp.beat_etf_pct, 0) + " % der Läufe" : "–"}</td>
      <td>${pct(sp.dd_median ?? b.max_drawdown_pct, 0)} / ETF ${pct(b.etf_max_drawdown_pct, 0)}</td><td>${eur(b.tax_total)}</td></tr>`; }).join("")}
    </tbody></table></div>
    <p class="foot-note" style="margin:10px 0 0">Mit nur 3 Plätzen entscheiden wenige Trades über ein Jahr, deshalb ${esc(String((bts.standard || bts[keys[0]]).streuung?.runs || ""))} Läufe mit zufälliger Auswahl unter den Signalen eines Tages. Ohne Steuern hätten die Einzelaktien (Standard) ${eur((bts.standard || bts[keys[0]]).ohne_steuer_final)} erreicht, ohne Steuern, Gebühren und Spread ${eur((bts.standard || bts[keys[0]]).ideal_final)}. Der ETF zahlt bis zum Verkauf kaum Steuer und nur auf 70 % des Gewinns. Indexlisten enthalten nur heutige Mitglieder (Variante „zeitpunktgenau“ korrigiert das teilweise). Neu rechnen: Knopf „Backtest neu rechnen“ unten unter Tests.</p></article>` : "";
  return live + sim;
}

async function toggleMarketLight(on) {
  await api("/api/marktampel", { body: { profil: S.profile, on } });
  S.scan = null; S.hscan = null;
  S.overview = await api(`/api/overview?${q()}`);
  renderProfil();
}

/* ---------- Profil ---------- */

function profileForm() {
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Neues Profil</h3><div class="card-sub">Startkapital, Broker und Tarif</div></div></div>
    <div class="form">
      <div class="field"><label>Name</label><input id="p-name" placeholder="Haupt"></div>
      <div class="field"><label>Startkapital (€)</label><input id="p-cap" inputmode="decimal" placeholder="1000"></div>
      <div class="field"><label>Broker / Tarif</label><select id="p-tar"></select></div>
      <div class="field"><label>Risiko je Trade</label><select id="p-risk"><option value="" disabled selected>selbst wählen</option><option value="0.5">0,5 %</option><option value="1">1 %</option><option value="2">2 %</option></select></div>
    </div>
    <div class="btn-row"><button class="btn" id="p-go">Profil anlegen</button></div></article>`;
}
async function bindProfileForm() {
  const sel = $("#p-tar"); if (!sel) return;
  const tars = await api("/api/tariffs");
  sel.innerHTML = tars.map((t) => `<option value="${esc(t.broker)}|${esc(t.tariff)}">${esc(t.name)}</option>`).join("");
  $("#p-go").addEventListener("click", async () => {
    const [broker, tariff] = sel.value.split("|");
    if (!$("#p-risk").value) return toast("Bitte Risiko je Trade selbst wählen");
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
function profileSettingsForm(p) {
  const risk = p.risk === "auto" ? "auto" : String(+p.risk);
  const risks = RISK_STEPS.includes(risk) ? RISK_STEPS : [...RISK_STEPS, risk];
  const opt = (v, l, cur) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`;
  const ct = String(Math.round((p.church_tax || 0) * 100));
  return `<div class="form" id="ps-form">
      <div class="field"><label for="ps-cap">Startkapital (€)</label><input id="ps-cap" inputmode="decimal" value="${deIn(p.capital, 2)}"></div>
      <div class="field"><label for="ps-tar">Broker / Tarif</label><select id="ps-tar"><option value="${esc(p.broker)}|${esc(p.tariff)}">wird geladen …</option></select></div>
      <div class="field"><label for="ps-risk">Risiko je Trade</label><select id="ps-risk">${risks.map((r) => opt(r, r === "auto" ? "automatisch (nach Risikoklasse)" : num(+r, 1) + " %", risk)).join("")}</select></div>
      <div class="field"><label for="ps-max">Max. Risikoklasse</label><select id="ps-max">${RISK_CLASSES.map((c) => opt(c, c, p.max_risk_class)).join("")}</select></div>
      <div class="field"><label for="ps-hz">Horizont</label><select id="ps-hz">${HORIZON_OPTS.map(([v, l]) => opt(v, l, p.horizon || "auto")).join("")}</select></div>
      <div class="field"><label for="ps-short">Short-Signale</label><select id="ps-short">${opt("1", "erlaubt (nur über Knock-outs)", p.allow_short ? "1" : "0")}${opt("0", "aus", p.allow_short ? "1" : "0")}</select></div>
      <div class="field"><label for="ps-ct">Kirchensteuer (alle Depots)</label><select id="ps-ct">${[["0", "keine"], ["8", "8 %"], ["9", "9 %"]].map(([v, l]) => opt(v, l, ct)).join("")}</select></div>
    </div>
    <p class="foot-note" style="margin:10px 0 0">Startkapital ändern korrigiert nur den Startwert: Cash steigt oder sinkt um denselben Betrag. Spätere Einzahlungen unter Depot bei der Rendite als Ein- oder Auszahlung buchen. Neue Werte gelten ab dem nächsten Scan.</p>
    <div class="btn-row"><button class="btn" id="ps-go">Einstellungen speichern</button></div>`;
}
async function bindProfileSettings(p) {
  const go = $("#ps-go"); if (!p || !go) return;
  const sel = $("#ps-tar");
  api("/api/tariffs").then((tars) => {
    const cur = `${p.broker}|${p.tariff}`;
    sel.innerHTML = tars.map((t) => { const v = `${t.broker}|${t.tariff}`; return `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(t.name)}</option>`; }).join("");
  }).catch(() => {});
  go.addEventListener("click", async () => {
    const cap = parseEur($("#ps-cap").value);
    if (!Number.isFinite(cap) || cap <= 0) return toast("Startkapital: bitte eine Zahl größer als 0");
    const [broker, tariff] = sel.value.split("|");
    const body = { profil: p.name, capital: cap, broker, tariff, risk: $("#ps-risk").value, max_risk_class: $("#ps-max").value,
      horizon: $("#ps-hz").value, allow_short: $("#ps-short").value === "1", church_tax: +$("#ps-ct").value / 100 };
    if (Math.abs(cap - p.capital) < 0.005) delete body.capital;
    try {
      await api("/api/profile/settings", { body });
      S.scan = null; S.hscan = null; S.positions = null;
      S.overview = await api(`/api/overview?${q()}`);
      toast("Einstellungen gespeichert"); renderProfil();
    } catch (e) { toast(e.message); }
  });
}

/* ---------- Push-Alarme (ntfy) ---------- */

function pushCard(ps) {
  if (!ps) return "";
  const kinds = Object.entries(ps.labels || {});
  const status = !ps.topic && !ps.devices ? "nicht eingerichtet" : ps.on ? "an" : "aus";
  const webOk = !!(ps.vapid_public && "serviceWorker" in navigator && "PushManager" in window && window.isSecureContext);
  const webRow = `<div class="rows" style="margin-top:12px"><div class="row"><span class="k">Auf diesem Gerät, ohne Zusatz-App<br><small class="mut">${webOk
      ? `Benachrichtigung direkt von der App${ps.devices ? ` · ${ps.devices} ${ps.devices === 1 ? "Gerät" : "Geräte"} angemeldet` : ""}. Am iPhone zuerst zum Home-Bildschirm hinzufügen.`
      : "geht nur über HTTPS (z. B. Tailscale-Adresse) und am iPhone als Home-Bildschirm-App"}</small></span>
      <span class="v">${webOk ? `<button class="btn ghost" id="push-web" style="height:36px;padding:0 14px">einschalten</button>` : ""}</span></div></div>`;
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Push-Alarme</h3><div class="card-sub">direkt aufs Gerät oder über die App ntfy · ${status}</div></div>${ICON.arrow}</div>
    ${webRow}
    ${!ps.topic && !ps.devices ? `<p class="foot-note" style="margin:12px 0">1. App „ntfy“ aus dem App Store laden. 2. Hier ein Thema erzeugen. 3. In ntfy auf + tippen und das Thema abonnieren (Server ntfy.sh). Das Thema ist geheim wie ein Passwort: wer es kennt, liest mit.</p>
      <div class="btn-row"><button class="btn" id="push-gen">Thema erzeugen</button></div>` : `
    <div class="rows">
      ${ps.topic ? `<div class="row"><span class="k">Thema<br><small class="mut">in der ntfy-App abonnieren</small></span><span class="v" style="font-family:ui-monospace,monospace;font-size:13px;user-select:all;word-break:break-all">${esc(ps.topic)}</span></div>` : ""}
      <div class="row"><span class="k">Push</span><span class="v"><button class="btn ghost" id="push-on" style="height:36px;padding:0 14px">${ps.on ? "an" : "aus"}</button></span></div>
      <div class="row"><span class="k">Zugangsschlüssel<br><small class="mut">schützt das Thema zusätzlich</small></span><span class="v">${ps.token ? "hinterlegt" : "keiner (Datei ntfy_token)"}</span></div>
      ${ps.last_sent ? `<div class="row"><span class="k">Zuletzt gesendet</span><span class="v">${esc(ps.last_sent.replace("T", " ").slice(0, 16))}</span></div>` : ""}
    </div>
    ${ps.last_error ? `<div class="warn-line">Letzter Fehler: ${esc(ps.last_error)}</div>` : ""}
    <div style="margin-top:12px"><div class="card-sub" style="margin-bottom:8px">Was soll kommen?</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">${kinds.map(([k, l]) => `<button class="fchip${ps.kinds.includes(k) ? " on" : ""}" data-push-kind="${esc(k)}">${esc(l)}</button>`).join("")}</div></div>
    <div class="form" style="margin-top:12px"><div class="field"><label>App-Adresse zum Antippen (optional)</label><input id="push-url" placeholder="http://192.168.178.20:8765" value="${esc(ps.app_url || "")}"></div></div>
    <div class="btn-row"><button class="btn" id="push-test">Test senden</button><button class="btn ghost" id="push-url-save">Adresse speichern</button><button class="btn ghost" id="push-gen">Neues Thema</button></div>
    <p class="foot-note" style="margin:10px 0 0">Ruhe-Modus: Aufs Handy kommt nur, was etwas zu tun verlangt. Sofort im Handel: Stop erreicht, Kurs nahe am Stop, Ziel erreicht (Prüfung alle 10 Minuten, Xetra 9–17:45, USA 15:30–22:15 Uhr, solange der Server läuft; ersetzt keine Stop-Order beim Broker). Alles aus dem Tageslauf kommt als eine Nachricht „Heute zu tun“${ps.morning ? `, nach 21 Uhr erst um ${esc(ps.morning)} Uhr am Morgen` : ""}. Kaufsignale nur, solange der Screener unter deiner Obergrenze liegt. Nicht gewählte Arten stehen nur in der App und werden freitags in der Wochenzusammenfassung gezählt.</p>`}
  </article>`;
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
  webPushState().then((on) => { const b = $("#push-web"); if (b && on) { b.textContent = "ausschalten"; b.dataset.on = "1"; } });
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
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Konto</h3><div class="card-sub">${esc(me.email)} · ${esc(me.plan)}</div></div>${ICON.arrow}</div>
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
  return `<article class="card" id="trailing"><div class="card-head"><div><h3 class="card-title">Trailing-Stop und Take-Profit</h3><div class="card-sub">Abstand in ATR, der typischen Tagesschwankung der Aktie</div></div></div>
    <p class="reason" style="padding:0">Der Stop folgt dem Hoch der letzten Wochen und sinkt nie. Ab dem Start des Take-Profit folgt er enger, der Gewinn läuft dabei weiter. 1 R ist der Abstand vom Einstieg zum ersten Stop. Abstand „je Aktie“ nimmt den Faktor, mit dem auch der erste Stop gesetzt wurde.</p>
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

async function renderProfil() {
  const o = S.overview, p = o?.profile;
  const ps = await api("/api/push").catch(() => null);
  const ap = p?.autopilot ? await api(`/api/autopilot?${q()}`).catch(() => null) : null;
  const rg = p ? await api(`/api/regeln?${q()}`).catch(() => null) : null;
  const acc = await loadAccount();
  view.innerHTML = `<h1 class="page">Einstellungen</h1><p class="page-sub">Profil, Push-Alarme und Tageslauf. Steuer steht unter Depot, alle Trades unter Depot › Aktivität.</p><div class="grid">
    ${p ? `<article class="card"><div class="card-head"><div><h3 class="card-title">${esc(p.name)}</h3><div class="card-sub">${esc(o.tariff)}</div></div>${ICON.arrow}</div>
      <div class="rows">
        <div class="row"><span class="k">Index-Ampel<br><small class="mut">keine neuen Käufe, solange der Index unter seiner 200-Tage-Linie liegt${Object.keys(o.markets || {}).length ? " · jetzt rot: " + (Object.keys(o.markets).filter((m) => marketKnown(o.markets[m]) && !o.markets[m].bull).map((m) => esc(marketName(m))).join(", ") || "kein Markt") : ""}</small></span><span class="v"><button class="btn ghost" id="ml-go" style="height:36px;padding:0 14px">${p.market_light ? "an" : "aus"}</button></span></div>
        <div class="row"><span class="k">Verkaufsziel +3 R<br><small class="mut">Positionen ohne eigenes Ziel: „Regel ausgelöst“, sobald der Kurs Einstieg + 3 × Abstand zum Anfangs-Stop erreicht. Schaltet den Trailing-Take-Profit aus. Im Test (Runde 8) je Trade −1,8 % gegenüber Halten über das Halteband</small></span><span class="v"><button class="btn ghost" id="vz-go" style="height:36px;padding:0 14px">${p.sell_target_r ? "an" : "aus"}</button></span></div>
        <div class="row"><span class="k">Teilverkauf +3 R<br><small class="mut">Hälfte verkaufen, sobald der Kurs Einstieg + 3 × Abstand zum Anfangs-Stop erreicht, der Rest läuft weiter. Nicht als Standard getestet: ein festes Ziel kostete je Trade (Runde 8)</small></span><span class="v"><button class="btn ghost" id="tp1-go" style="height:36px;padding:0 14px">${p.tp1_r ? "an" : "aus"}</button></span></div>
        <div class="row"><span class="k">Von der App verwaltet<br><small class="mut">Papier-Profil: Der Tageslauf kauft und verkauft hier selbst, streng nach den Regeln: Großteil im Welt-ETF (ETF-Basis), Einzelaktien nur bis zur eigenen Grenze, Signale und Regeln wie in der App. Kein echtes Geld, keine Push-Nachrichten</small></span><span class="v"><button class="btn ghost" id="ap-go" style="height:36px;padding:0 14px">${p.autopilot ? "an" : "aus"}</button></span></div>
      </div>${profileSettingsForm(p)}</article>
    ${p.autopilot ? "" : trailingCard(p)}
    ${p.autopilot ? autopilotCard(ap) : rulesCard(rg)}
    ${pushCard(ps)}
    ${tageslaufCard(o)}` : ""}
    ${profileForm()}
    <article class="card keys-card"><div class="card-head"><div><h3 class="card-title">Tastenkürzel</h3><div class="card-sub">am Mac und am PC mit Tastatur</div></div>${ICON.arrow}</div>
      <div class="rows">${SHORTCUTS.slice(0, 4).map(([k, t]) => `<div class="row"><span class="k">${esc(t)}</span><span class="v"><kbd>${esc(k)}</kbd></span></div>`).join("")}</div>
      <button class="btn ghost" id="keys-go" style="margin-top:12px">Alle Kürzel zeigen</button></article>
    ${p ? deleteProfileCard(p) : ""}</div>
    ${accountCard(acc)}
    <p class="foot-note">${esc(o?.disclaimer || "")}</p>`;
  bindAccount(acc);
  $("#keys-go")?.addEventListener("click", showShortcuts);
  bindTageslauf();
  bindRules(rg);
  const ml = $("#ml-go");
  if (ml) ml.addEventListener("click", () => toggleMarketLight(!p.market_light).catch((e) => toast(e.message)));
  const vz = $("#vz-go");
  if (vz) vz.addEventListener("click", async () => {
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
  $("#ap-go")?.addEventListener("click", async () => {
    try {
      await api("/api/autopilot", { body: { profil: S.profile, on: !p.autopilot } });
      S.positions = null; S.overview = await api(`/api/overview?${q()}`); renderProfil();
    } catch (e) { toast(e.message); }
  });
  bindProfileSettings(p);
  bindPushCard(ps);
  bindProfileForm();
  bindDeleteProfile(p);
}

/* Verwaltetes Papier-Profil: letzte Aufträge des Tageslaufs */
const AP_STATUS = { offen: "offen", ausgefuehrt: "ausgeführt", nicht_ausgefuehrt: "nicht ausgeführt", verfallen: "verfallen" };
// Eigene Regeln je Profil: die App prüft nur, was hier selbst eingeschaltet ist (rechtlicher Umbau).
// Bewusst kein Knopf „alle übernehmen“: jede Regel wird einzeln gewählt.
function rulesCard(rg) {
  if (!rg) return "";
  const r = rg.rules;
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Deine Regeln</h3><div class="card-sub">Was die App bei deinen Positionen prüft und meldet</div></div></div>
    <p class="reason" style="padding:0">Deinen Stop prüft die App immer. Alles andere nur, wenn du es hier einschaltest. Die Texte nennen, was die Regel im Test gebracht hat, oder dass sie nicht getestet ist.</p>
    <div class="rows">${rg.catalog.map((x) => `<label class="row" style="align-items:flex-start;gap:12px"><span class="k">${esc(x.title)}<br><small class="mut">${esc(x.text)}</small></span>
      <span class="v"><input type="checkbox" data-rule="${esc(x.key)}" ${r[x.key] ? "checked" : ""}></span></label>`).join("")}</div>
    <div class="form"><div class="field"><label>Halteband-Grenze (%, leer = Wert der Vorlage)</label><input id="rg-band" inputmode="decimal" value="${r.halteband_grenze != null ? deIn(r.halteband_grenze, 0) : ""}"></div></div>
    <div class="btn-row"><button class="btn" id="rg-go">Regeln speichern</button></div></article>`;
}
function bindRules(rg) {
  $("#rg-go")?.addEventListener("click", async () => {
    const rules = { halteband_grenze: $("#rg-band").value.trim() };
    document.querySelectorAll("[data-rule]").forEach((el) => { rules[el.dataset.rule] = el.checked; });
    try {
      await api("/api/regeln", { body: { profil: S.profile, rules } });
      S.positions = null; toast("Regeln gespeichert");
    } catch (e) { toast(e.message); }
  });
}

function autopilotCard(ap) {
  const rows = (ap?.orders || []).slice(0, 12);
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Aufträge der Verwaltung</h3><div class="card-sub">Großteil im Welt-ETF, Einzelaktien bis zur eigenen Grenze. Kauf und Verkauf zur nächsten Eröffnung, Stops sofort</div></div></div>
    <div class="rows">${rows.length ? rows.map((r) => `<div class="row"><span class="k">${esc(r.ticker)} · ${r.action === "kauf" ? "Kauf" : r.action === "kern" ? "ETF-Basis" : "Verkauf"}<br><small class="mut">${esc(r.reason || "")}${r.result ? " · " + esc(r.result) : ""}</small></span><span class="v">${esc(AP_STATUS[r.status] || r.status)}</span></div>`).join("")
      : `<p class="mut">Noch keine Aufträge. Der Tageslauf legt sie nach dem Scan an.</p>`}</div>
    <p class="foot-note" style="margin:14px 0 0">Gründe stehen auch im Trade-Journal unter Depot › Aktivität. Musterdepot nach festen Regeln mit Spielgeld, für alle gleich: kein Vorschlag für dein Depot, seine Trades werden in kein anderes Depot übernommen.</p></article>`;
}

/* Profil löschen: erst zeigen, was wegfällt, dann den Namen eintippen lassen */
function deleteProfileCard(p) {
  return `<article class="card"><div class="card-head"><div><h3 class="card-title">Profil löschen</h3><div class="card-sub">${esc(p.name)} mit Depot, Trades, Watchlist und Sparplänen</div></div></div>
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
      <p class="foot-note" style="margin:12px 0">Das lässt sich in der App nicht rückgängig machen. Eine Sicherungskopie landet im Datenordner unter geloeschte_profile.${others.length ? ` Danach zeigt die App ${esc(others[0])}.` : " Danach gibt es kein Profil mehr, du legst oben ein neues an."}</p>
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
  return `<div class="sub" data-einstieg="${esc(ticker)}"></div><div class="sub" data-ampel="${esc(ticker)}"></div><div class="sub" data-einordnung="${esc(ticker)}"></div><div class="sub" data-buffett="${esc(ticker)}"></div><div data-stock="${esc(ticker)}"><div class="sub"><div class="sub-title">Statistiken ${ICON.arrow}</div><div class="skeleton" style="height:120px"></div></div></div>`;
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
  box.innerHTML = `<div class="sub-title">Einstiegs-Check ${ICON.arrow}</div>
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
  box.innerHTML = `<div class="sub-title">Technik-Ampel ${ICON.arrow}</div>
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
  box.innerHTML = `<div class="sub-title">Analysten-Einordnung ${ICON.arrow}</div>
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
  const title = `<div class="sub-title">Buffett-Check ${ICON.arrow}</div>`;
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
  return `<div class="sub"><div class="sub-title">Kursentwicklung ${ICON.arrow}</div>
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
  return `<div class="sub" data-szenario="${esc(t)}"><div class="sub-title">Was wäre gewesen? ${ICON.arrow}</div>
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
    <div class="sub"><div class="sub-title">Statistiken ${ICON.arrow}</div>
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
    <div class="sub"><div class="sub-title">Info ${ICON.arrow}</div>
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
    <div class="sub" data-fin="${esc(t)}"><div class="sub-title">Finanzen ${ICON.arrow}</div>
      <div class="toolbar" style="margin:10px 0 0"><div class="segmented fin-seg"><button data-per="year" class="on">Jährlich</button><button data-per="quarter">Quartal</button></div></div>
      <div class="fin-body"><div class="skeleton" style="height:140px"></div></div></div>
    <div class="sub" data-tnews="${esc(t)}"><div class="sub-title">News ${ICON.arrow}</div><div class="tn-body"><div class="skeleton" style="height:80px"></div></div></div>`;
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
  const tag = { depot: status("Depot", "orange"), watch: status("Watchlist", "green"), signal: status("Signal", "grey") }[n.group] || "";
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
  view.innerHTML = `${head("news")}<p class="page-sub">Schlagzeilen zu deinen Werten und zum Markt. Tippen öffnet den Artikel beim Verlag. <span class="live" id="nlive"></span></p>
    <div class="toolbar"><div class="segmented" id="nseg">${NEWS_F.map(([k, l]) => `<button data-f="${k}" class="${n.f === k && !n.ticker ? "on" : ""}">${l}</button>`).join("")}</div>
      <button class="pill-btn icon-btn" id="nref" aria-label="Neu laden" title="Neu laden">${ICON.refresh}</button></div>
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
    box.innerHTML = r.items.length ? `<article class="card"><div class="news-list">${r.items.map((x) => newsRow(x, !n.ticker)).join("")}</div></article>`
      : `<div class="empty">Keine Schlagzeilen für diesen Filter.${n.f !== "alle" && n.f !== "markt" ? "<br>Ist die Liste leer (kein Depot, keine Watchlist)?" : ""}</div>`;
    if (r.errors?.length) box.insertAdjacentHTML("beforeend", `<p class="foot-note">${r.errors.length} Quelle(n) gerade nicht erreichbar.</p>`);
    if (live && y > 120) window.scrollTo(0, y + box.offsetHeight - h0);   // beim Lesen nicht springen
    liveStamp();
    box.insertAdjacentHTML("beforeend", '<p class="foot-note">Quellen: Google News (u. a. Reuters, Bloomberg, CNN, Handelsblatt), Yahoo Finance, CNBC, MarketWatch, Tagesschau. Nur Überschriften, die Einordnung grün/rot ist eine grobe Stichwort-Auswertung.</p>');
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
  const day = (d) => new Date(d).toLocaleDateString("de-DE", { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric" });
  const pr = r.projection;
  box.innerHTML = `<div class="grid">
    ${r.plans.length ? `<article class="card"><div class="card-head"><div><h3 class="card-title">${eur(r.value)}</h3>
      <div class="card-sub">${eur(r.paid)} eingezahlt · ${r.gain_pct != null ? pct(r.gain_pct) : "–"} · ${eur(r.monthly)} im Monat</div></div>${ICON.arrow}</div>
      <div class="rows">${r.plans.map((p) => `<div class="plan"><div><div class="t">${esc(p.name)}</div>
          <div class="d">${eur(p.amount)} ${esc(p.rhythm_label)}${p.rhythm === "monatlich" || p.rhythm === "vierteljaehrlich" ? ` am ${p.day}.` : ""} · ${p.executions} Ausführungen · ${eur(p.paid)} → ${eur(p.value)}</div>
          <div class="d">Nächste Ausführung: <b>${p.next ? day(p.next) : "–"}</b></div></div>
        <button class="pill-btn" data-pdel="${p.id}" aria-label="Sparplan löschen">✕</button></div>`).join("")}</div>
      <p class="foot-note" style="margin:10px 0 0">${esc(r.note)}</p></article>` : ""}
    <article class="card"><div class="card-head"><div><h3 class="card-title">Sparplan anlegen</h3><div class="card-sub">Den Plan beim Broker einrichten, hier zum Mitverfolgen eintragen</div></div></div>
      <div class="form">
        <div class="field full"><label>ETF</label><select id="sp-etf">${etfs.map((e) => `<option value="${esc(e.ticker)}">${esc(e.name)} · TER ${num(e.ter, 2)} %</option>`).join("")}<option value="">anderer (Yahoo-Kürzel) …</option></select></div>
        <div class="field full" id="sp-own" hidden><label>Yahoo-Kürzel, z. B. EUNL.DE</label><input id="sp-tk" autocapitalize="characters"></div>
        <div class="field"><label>Betrag (€)</label><input id="sp-amt" inputmode="decimal" placeholder="50"></div>
        <div class="field"><label>Rhythmus</label><select id="sp-rh">${RHY.map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}</select></div>
        <div class="field"><label>Erste Ausführung</label><input id="sp-start" type="date" value="${new Date().toISOString().slice(0, 10)}"></div>
        <div class="field"><label>Tag im Monat</label><select id="sp-day">${Array.from({ length: 28 }, (_, i) => `<option ${i === 1 ? "selected" : ""}>${i + 1}</option>`).join("")}</select></div>
      </div>
      <div class="btn-row"><button class="btn" id="sp-go">Sparplan speichern</button></div>
      <p class="foot-note" style="margin:10px 0 0">Wähle denselben Tag wie beim Broker. Fällt er auf ein Wochenende oder einen Feiertag, rechnet die App mit dem nächsten Handelstag. Bei wöchentlich und alle 2 Wochen zählt der Wochentag der ersten Ausführung.</p>
    </article>
    ${pr ? `<article class="card" style="grid-column:1/-1"><div class="card-head"><div><h3 class="card-title">Hochrechnung 10 Jahre</h3>
      <div class="card-sub">${eur(r.monthly)} im Monat · Annahme 6,5 % Rendite p. a. nach Steuern (wie unter Planen › Aufteilung), Schwankung wie ein Welt-Aktien-ETF</div></div>${ICON.arrow}</div>
      <div class="proj" id="proj"></div>
      <div class="cmp-legend"><span><i style="background:rgba(255,255,255,.5)"></i>Eingezahlt ${eur(pr.paid.at(-1))}</span><span><i style="background:var(--green)"></i>Mittel ${eur(pr.p50.at(-1))}</span>
        <span><i style="background:rgba(134,211,166,.35)"></i>Spanne ${eur(pr.p10.at(-1))} bis ${eur(pr.p90.at(-1))}</span></div>
      <p class="reason" style="padding:0">In 8 von 10 simulierten Verläufen landet der Wert in der Spanne. Keine Garantie: echte Märkte können auch außerhalb liegen.</p>
      <p class="reason" style="padding:0">Steuer: Für thesaurierende ETFs fällt jedes Jahr im Januar die Vorabpauschale an (Basiszins ${num(r.basiszins_pct, 2)} %). Bei deinem heutigen Wert grob ${eur(r.vorabpauschale_taxable)} steuerpflichtig, meist durch den Freibetrag gedeckt. Grobe Schätzung, keine Steuerberatung.</p>
    </article>` : ""}</div>`;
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
    await api("/api/plan/remove", { body: { profil: S.profile, id: b.dataset.pdel } }); toast("Sparplan gelöscht"); loadPlans();
  }));
  if (pr) drawProjection($("#proj"), pr);
}

function drawProjection(el, pr) {
  const W = Math.max(320, Math.min(900, el.clientWidth || 600)), H = 200, n = pr.years.length - 1, mx = Math.max(...pr.p90) * 1.05;
  const x = (i) => (i / n) * (W - 50) + 4, y = (v) => H - 22 - (v / mx) * (H - 34);
  const line = (a) => a.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const band = line(pr.p90) + pr.p10.map((v, i) => [i, v]).reverse().map(([i, v]) => `L${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("") + "Z";
  const ticks = [0, 0.5, 1].map((f) => mx * f / 1.05);
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block">
    ${ticks.map((t) => `<line x1="0" x2="${W - 46}" y1="${y(t)}" y2="${y(t)}" stroke="rgba(255,255,255,.06)"/><text x="${W - 42}" y="${y(t) + 4}" fill="rgba(255,255,255,.45)" font-size="11">${big(t)}</text>`).join("")}
    <path d="${band}" fill="rgba(134,211,166,.16)"/>
    <path d="${line(pr.paid)}" fill="none" stroke="rgba(255,255,255,.5)" stroke-width="1.5" stroke-dasharray="4 4"/>
    <path d="${line(pr.p50)}" fill="none" stroke="var(--green)" stroke-width="2.2"/>
    ${pr.years.filter((v) => v % 2 === 0).map((v) => `<text x="${x(v)}" y="${H - 4}" fill="rgba(255,255,255,.45)" font-size="11" text-anchor="${v ? "middle" : "start"}">${v ? v + " J" : "heute"}</text>`).join("")}
  </svg>`;
}

/* ---------- Kern und Screener ---------- */
// Seite eines Bereichs zeigt nur Karten, deren data-part zur offenen Seite passt (Karten ohne data-part immer)
function showParts(box) {
  box.querySelectorAll("[data-part]").forEach((el) => { el.hidden = !el.dataset.part.split(" ").includes(S.tab); });
}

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
    <article class="card" data-part="${page}"><div class="card-head"><div><h3 class="card-title">Deine Annahmen</h3>
      <div class="card-sub">Alles ist frei gewählt. Die Werte bleiben nur in diesem Browser.</div></div></div>
      <div class="form" id="r-form">${cfg.felder.map(feld).join("")}</div>
      <div class="btn-row r-jump"><button class="btn ghost" type="button" id="r-jump">Zum Ergebnis</button></div></article>
    <div id="r-out"></div>`;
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
  if (modus) $("#r-modus").addEventListener("click", (e) => {
    const b = e.target.closest("[data-modus]");
    if (b) { rechnerSpeichern(page, { modus: b.dataset.modus }); renderRechner(); }
  });
  $("#r-form").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(rechne, 350); });
  rechne();
}
function zielErgebnis(page, cfg, r) {
  const rows = (items) => items.map(([k, v]) => `<div class="row"><span class="k">${esc(k)}</span><span class="v">${v}</span></div>`).join("");
  const karte = (titel, sub, body) => `<article class="card" data-part="${page}"><div class="card-head"><div><h3 class="card-title">${esc(titel)}</h3>${sub ? `<div class="card-sub">${esc(sub)}</div>` : ""}</div></div>${body}</article>`;
  let out;
  if (cfg.modus === "rate") {
    out = karte(`${eur(r.rate)} im Monat`, `Anfangsrate, um in ${r.jahre} Jahren ${eur(r.ziel)} (heutige Kaufkraft) zu haben`,
      `<div class="rows">${rows([["Ziel in dann nötigem Geldwert", eur(r.ziel_nominal)], ["Davon eingezahlt", eur(r.eingezahlt)], ["Davon Ertrag nach Steuern", eur(r.ertrag)]])}</div>`)
      + karte("Wenn die Rendite niedriger ausfällt", "", `<table class="div-t rechner-t"><thead><tr><th>Rendite</th><th>Sparrate</th><th>Eingezahlt</th></tr></thead><tbody>${
        r.szenarien.map((x) => `<tr><td>${num(x.rendite_pct)} %</td><td>${eur(x.rate)}</td><td>${eur(x.eingezahlt)}</td></tr>`).join("")}</tbody></table>`);
  } else {
    out = karte(r.monate == null ? "In 60 Jahren nicht erreicht" : dauer(r.monate), `Bis ${eur(r.ziel)} (heutige Kaufkraft) bei ${eur(r.rate)} im Monat`,
      r.monate == null ? `<div class="card-sub">Mit dieser Rate und Rendite wächst das Vermögen langsamer als das Ziel durch die Inflation.</div>` : `<div class="rows">${rows([["Davon eingezahlt", eur(r.eingezahlt)]])}</div>`)
      + karte("Wenn die Rendite niedriger ausfällt", "", `<table class="div-t rechner-t"><thead><tr><th>Rendite</th><th>Dauer</th><th>Eingezahlt</th></tr></thead><tbody>${
        r.szenarien.map((x) => `<tr><td>${num(x.rendite_pct)} %</td><td>${x.monate == null ? "nie" : dauer(x.monate)}</td><td>${x.eingezahlt == null ? "–" : eur(x.eingezahlt)}</td></tr>`).join("")}</tbody></table>`);
  }
  return `${out}<p class="card-sub">${esc(r.haftung)}</p>`;
}
function budgetErgebnis(page, cfg, r) {
  const rows = (items) => items.map(([k, v]) => `<div class="row"><span class="k">${esc(k)}</span><span class="v">${v}</span></div>`).join("");
  const karte = (titel, sub, body) => `<article class="card" data-part="${page}"><div class="card-head"><div><h3 class="card-title">${esc(titel)}</h3>${sub ? `<div class="card-sub">${esc(sub)}</div>` : ""}</div></div>${body}</article>`;
  const a = r.anteile_pct, f = r.faustregel_pct;
  const verlauf = (liste) => `<table class="div-t rechner-t"><thead><tr><th>Nach</th><th>Eingezahlt</th><th>Wert nach Steuern</th></tr></thead><tbody>${
    liste.map((x) => `<tr><td>${x.jahre} Jahren</td><td>${eur(x.eingezahlt)}</td><td>${eur(x.wert)}</td></tr>`).join("")}</tbody></table>`;
  let out = karte(r.frei >= 0 ? `${eur(r.frei)} bleiben frei` : `${eur(-r.frei)} fehlen im Monat`, "Einnahmen minus Ausgaben minus dein Sparen",
    `<div class="rows">${rows([["Einnahmen", eur(r.einnahmen)], ["Ausgaben", eur(r.ausgaben)], ["Du sparst jetzt", eur(r.sparrate)],
      ["Sparquote jetzt", `${num(r.sparquote_pct, 1)} %`], ["Sparquote mit dem freien Betrag", `${num(r.moegliche_sparquote_pct, 1)} %`]])}</div>`);
  out += karte("Verteilung deiner Einnahmen", "Die Faustregel 50/30/20 zum Vergleichen, kein Maßstab für dich",
    `<table class="div-t rechner-t"><thead><tr><th></th><th>Bei dir</th><th>Faustregel</th></tr></thead><tbody>
      <tr><td>Notwendiges</td><td>${num(a.notwendig, 1)} %</td><td>${f.notwendig} %</td></tr>
      <tr><td>Wünsche</td><td>${num(a.wuensche, 1)} %</td><td>${f.wuensche} %</td></tr>
      <tr><td>Sparen</td><td>${num(a.sparen, 1)} %</td><td>${f.sparen} %</td></tr>
      <tr><td>Frei</td><td>${num(a.frei, 1)} %</td><td>–</td></tr></tbody></table>`);
  if (r.freier_betrag_etf.length) out += karte("Wenn der freie Betrag in den ETF geht", "Jeden Monat gespart, Wert nach Steuern bei der angenommenen Rendite", verlauf(r.freier_betrag_etf));
  if (r.tilgung_oder_etf) {
    const t = r.tilgung_oder_etf;
    out += karte(t.unterschied >= 0 ? "Als Sondertilgung liegt vorn" : "Im ETF liegt vorn", `Vermögen nach Steuern nach ${dauer(t.horizont_monate)}, der Laufzeit ohne Sondertilgung`,
      `<div class="rows">${rows([["Freier Betrag in den ETF", eur(t.etf)], ["Freier Betrag als Sondertilgung", eur(t.tilgung)],
        ["Unterschied", `${t.unterschied >= 0 ? "+" : ""}${eur(t.unterschied)} für die Tilgung`], ["Schuldenfrei mit Tilgung nach", dauer(t.monate_schuldenfrei_mit)],
        ["Gleichstand bei ETF-Rendite", t.etf_rendite_schwelle == null ? "nicht im Bereich 0 bis 30 %" : `${num(t.etf_rendite_schwelle)} % p. a.`]])}</div>`);
  }
  return `${out}<p class="card-sub">${esc(r.haftung)}</p>`;
}
function vorsorgeErgebnis(page, cfg, r) {
  const rows = (items) => items.map(([k, v]) => `<div class="row"><span class="k">${esc(k)}</span><span class="v">${v}</span></div>`).join("");
  const karte = (titel, sub, body) => `<article class="card" data-part="${page}"><div class="card-head"><div><h3 class="card-title">${esc(titel)}</h3>${sub ? `<div class="card-sub">${esc(sub)}</div>` : ""}</div></div>${body}</article>`;
  let out;
  if (cfg.modus === "luecke") {
    out = karte(r.luecke_heute > 0 ? `${eur(r.luecke_heute)} im Monat fehlen` : "Keine Lücke", `In ${r.jahre_bis_rente} Jahren, gerechnet in heutiger Kaufkraft`,
      `<div class="rows">${rows([["Gesetzliche Rente netto", eur(r.gesetzlich_netto_heute)], ["Deckung des Wunsches", `${num(r.deckung_pct, 0)} %`],
        ["Lücke in dann nötigem Geldwert", eur(r.luecke_nominal)], ["Nötiges Kapital (heutige Kaufkraft)", eur(r.kapital_heute)],
        ["Nötiges Kapital (nominal)", eur(r.kapital_nominal)], ["Dafür anfängliche Sparrate", `${eur(r.sparrate)} im Monat`]])}</div>`);
  } else {
    const p = r.produkte, kurz = ["ETF", "Altersvorsorgedepot", "bAV", "Basisrente"];
    out = karte("Netto-Rente je Produkt", `Gleicher Netto-Aufwand, Rente nach Abzügen in heutiger Kaufkraft, Rentenbeginn ${r.rentenbeginn_jahr}`,
      `<div style="overflow-x:auto"><table class="div-t rechner-t"><thead><tr><th></th><th>Beitrag</th><th>Kapital</th><th>Rente netto</th><th>heute</th></tr></thead><tbody>${
        p.map((x, i) => `<tr><td>${kurz[i]}</td><td>${eur(x.beitrag)}</td><td>${eur(x.kapital)}</td><td>${eur(x.rente_netto)}</td><td>${eur(x.rente_netto_heute)}</td></tr>`).join("")}</tbody></table></div>`);
    const namen = ["ETF", "Altersvorsorgedepot", "bAV", "Basisrente"];
    out += karte("Wenn der Steuersatz im Alter anders ausfällt", "Netto-Rente in heutiger Kaufkraft",
      `<div style="overflow-x:auto"><table class="div-t rechner-t"><thead><tr><th>Steuersatz</th>${namen.map((n) => `<th>${n}</th>`).join("")}</tr></thead><tbody>${
        r.szenarien.map((s) => `<tr><td>${num(s.t_alter_pct, 0)} %</td><td>${eur(s.netto_heute.etf)}</td><td>${eur(s.netto_heute.altersvorsorgedepot)}</td><td>${eur(s.netto_heute.bav)}</td><td>${eur(s.netto_heute.basisrente)}</td></tr>`).join("")}</tbody></table></div>`);
    out += `<p class="card-sub">Annahmen: Regeln Stand 12/2026. Altersvorsorgedepot mit Zulage (50 Cent je Euro bis 360 Euro, 25 Cent bis 1.800 Euro) und Sonderausgabenabzug bis 2.100 Euro; bAV steuerfrei bis 8 %, sozialabgabenfrei bis 4 % der Beitragsbemessungsgrenze, volle Kranken- und Pflegeabgabe auf die Rente; Basisrente mit Besteuerungsanteil des Rentenbeginns. Nicht gerechnet: Kinderzulage, Lebenserwartung, Freibeträge im Alter, Garantien, Vertragsabschlusskosten.</p>`;
  }
  return `${out}<p class="card-sub">${esc(r.haftung)}</p>`;
}
function absicherungErgebnis(page, cfg, r) {
  const rows = (items) => items.map(([k, v]) => `<div class="row"><span class="k">${esc(k)}</span><span class="v">${v}</span></div>`).join("");
  const karte = (titel, sub, body) => `<article class="card" data-part="${page}"><div class="card-head"><div><h3 class="card-title">${esc(titel)}</h3>${sub ? `<div class="card-sub">${esc(sub)}</div>` : ""}</div></div>${body}</article>`;
  let out;
  if (cfg.modus === "notgroschen") {
    out = karte(r.fehlt > 0 ? `${eur(r.fehlt)} fehlen noch` : "Rücklage erreicht", `Ziel ${eur(r.soll)}, vorhanden ${eur(r.vorhanden)}`,
      `<div class="rows">${rows([["Reichweite jetzt", `${num(r.reichweite_monate, 1)} Monate`],
        ["Zeit bis zum Ziel", r.monate_bis_ziel == null ? "mit diesen Angaben nie" : r.monate_bis_ziel === 0 ? "schon erreicht" : dauer(r.monate_bis_ziel)]])}</div>`);
  } else if (cfg.modus === "ausfall") {
    out = karte(r.luecke > 0 ? `${eur(r.luecke)} im Monat fehlen` : "Bedarf gedeckt", "Bei dauerhaftem Wegfall des Einkommens",
      `<div class="rows">${rows([["Monatlicher Bedarf", eur(r.bedarf)], ["Abgesichert", eur(r.abgesichert)], ["Deckung", `${num(r.deckung_pct, 0)} %`],
        ["Rücklage reicht für", r.monate_aus_ruecklage == null ? "–" : `${num(r.monate_aus_ruecklage, 1)} Monate`]])}</div>`);
  } else {
    out = karte(r.fehlt > 0 ? `${eur(r.fehlt)} fehlen` : "Bedarf gedeckt", "Kapital für die Hinterbliebenen, über den gewählten Zeitraum aufgezehrt",
      `<div class="rows">${rows([["Fehlbetrag im Monat", eur(r.luecke_monat)], ["Kapital dafür", eur(r.kapital_bedarf)], ["Schulden", eur(r.schulden)],
        ["Gesamtbedarf", eur(r.gesamt)], ["Schon vorhanden", eur(r.vorhanden)]])}</div>`);
  }
  return `${out}<p class="card-sub">${esc(r.haftung)}</p>`;
}
function kreditErgebnis(page, cfg, r) {
  const rows = (items) => items.map(([k, v]) => `<div class="row"><span class="k">${esc(k)}</span><span class="v">${v}</span></div>`).join("");
  const karte = (titel, sub, body) => `<article class="card" data-part="${page}"><div class="card-head"><div><h3 class="card-title">${esc(titel)}</h3>${sub ? `<div class="card-sub">${esc(sub)}</div>` : ""}</div></div>${body}</article>`;
  let out = "";
  if (cfg.modus === "sondertilgung") {
    out = karte("Mit Sondertilgung", "Gleiche Rate, einmal pro Jahr zusätzlich getilgt",
      `<div class="rows">${rows([["Zinsersparnis", eur(r.zinsersparnis)], ["Schuldenfrei früher", dauer(r.monate_kuerzer)],
        ["Laufzeit ohne", dauer(r.ohne.monate)], ["Laufzeit mit", dauer(r.mit.monate)], ["Zinsen ohne", eur(r.ohne.zinsen)], ["Zinsen mit", eur(r.mit.zinsen)],
        ["Zusätzlich gezahlt", eur(r.eingesetzt)], ["Monatsrate", eur(r.rate)]])}</div>`)
      + karte("Restschuld", "", `<table class="div-t rechner-t"><thead><tr><th>Nach</th><th>Ohne</th><th>Mit</th></tr></thead><tbody>${
        r.restschuld_ohne.map((p) => `<tr><td>${p.jahr} Jahren</td><td>${eur(p.wert)}</td><td>${eur((r.restschuld_mit.find((x) => x.jahr === p.jahr) || { wert: 0 }).wert)}</td></tr>`).join("")}</tbody></table>`);
  } else if (cfg.modus === "umschuldung") {
    out = karte(r.ersparnis >= 0 ? "Wechsel spart Geld" : "Wechsel kostet mehr, als er spart", "Gleiche Monatsrate, Kosten eingerechnet",
      `<div class="rows">${rows([["Ersparnis nach Kosten", eur(r.ersparnis)], ["Schuldenfrei früher", dauer(Math.max(r.monate_kuerzer, 0))],
        ["Zinsen weiter so", eur(r.alt.zinsen)], ["Zinsen nach Wechsel", eur(r.neu.zinsen)], ["Einmalige Kosten", eur(r.kosten)],
        ["Gewinnschwelle", r.gewinnschwelle_monate ? `nach ${dauer(r.gewinnschwelle_monate)}` : "nie"]])}</div>`);
  } else {
    out = karte(r.unterschied >= 0 ? "Kredit liegt vorn" : "Bar aus dem ETF liegt vorn", "Vermögen nach Steuern am Ende der Laufzeit",
      `<div class="rows">${rows([["Mit Ratenkredit, ETF bleibt", eur(r.kredit)], ["Bar aus dem ETF, Rate wird gespart", eur(r.bar)],
        ["Unterschied", `${r.unterschied >= 0 ? "+" : ""}${eur(r.unterschied)} für den Kredit`], ["Monatsrate", eur(r.rate)], ["Kreditkosten gesamt", eur(r.kreditkosten)],
        ["Gleichstand bei ETF-Rendite", r.etf_rendite_schwelle == null ? "nicht im Bereich 0 bis 30 %" : `${num(r.etf_rendite_schwelle)} % p. a.`]])}</div>`);
  }
  return `${out}<p class="card-sub">${esc(r.haftung)}</p>`;
}
function rechnerErgebnis(page, cfg, r) {
  if (page === "ziel") return zielErgebnis(page, cfg, r);
  if (page === "kredit") return kreditErgebnis(page, cfg, r);
  if (page === "budget") return budgetErgebnis(page, cfg, r);
  if (page === "vorsorge") return vorsorgeErgebnis(page, cfg, r);
  if (page === "absicherung") return absicherungErgebnis(page, cfg, r);
  const rows = (items) => items.map(([k, v]) => `<div class="row"><span class="k">${esc(k)}</span><span class="v">${v}</span></div>`).join("");
  const a = r[cfg.ak], b = r[cfg.bk], ende = r.ende;
  const diff = ende[cfg.ak] - ende[cfg.bk];
  const verlauf = `<table class="div-t rechner-t"><thead><tr><th>Nach</th><th>${esc(cfg.a)}</th><th>${esc(cfg.b)}</th></tr></thead><tbody>${
    a.map((p, i) => `<tr><td>${p.jahr} Jahren</td><td>${eur(p.wert)}</td><td>${eur(b[i].wert)}</td></tr>`).join("")}</tbody></table>`;
  const kenn = cfg.modus === "vermietung"
    ? rows([["Kaufpreisfaktor", `${num(r.kaufpreisfaktor, 1)}-fache Jahresmiete`], ["Mietrendite brutto", `${num(r.mietrendite_brutto)} %`],
        ["Mietrendite netto vor Zins und Steuer", `${num(r.mietrendite_netto)} %`], ["Cashflow nach Steuer, 1. Monat", eur(r.cashflow_monat1)],
        ["Nachschüsse aus eigener Tasche gesamt", eur(r.nachschuss_gesamt)]])
    : rows([["Zinsen über den Zeitraum", eur(r.zinsen_gesamt)]]);
  const stufen = r.zinsszenarien.length
    ? `<table class="div-t rechner-t"><thead><tr><th>Zins nach der Bindung</th><th>${esc(cfg.a)}</th><th>${esc(cfg.b)}</th></tr></thead><tbody>${
        r.zinsszenarien.map((z) => `<tr><td>${num(z.anschlusszins_pct)} %${z.plus_punkte ? ` (+${num(z.plus_punkte, 0)} Punkte)` : ""}</td><td>${eur(z.a)}</td><td>${eur(z.b)}</td></tr>`).join("")}</tbody></table>`
    : `<div class="card-sub">Gib oben eine Zinsbindung an, dann siehst du hier, was ein höherer Zins danach ausmacht.</div>`;
  return `<article class="card" data-part="${page}"><div class="card-head"><div><h3 class="card-title">Nach ${r.jahre} Jahren</h3>
      <div class="card-sub">Vermögen nach Steuern, gleiches Eigenkapital und gleiches Monatsbudget</div></div></div>
    <div class="rows">${rows([[cfg.a, eur(ende[cfg.ak])], [cfg.b, eur(ende[cfg.bk])], ["Unterschied", `${diff >= 0 ? "+" : ""}${eur(diff)} für ${esc(cfg.a)}`]])}</div>
    ${r.hinweise.map((h) => `<div class="warn-line">${esc(h)}</div>`).join("")}</article>
    <article class="card" data-part="${page}"><div class="card-head"><div><h3 class="card-title">Verlauf</h3></div></div>${verlauf}</article>
    <article class="card" data-part="${page}"><div class="card-head"><div><h3 class="card-title">Kredit und Kennzahlen</h3></div></div>
      <div class="rows">${rows([["Kaufnebenkosten", eur(r.kaufnebenkosten)], ["Darlehen", eur(r.darlehen)], ["Monatsrate", eur(r.rate)]])}${kenn}</div></article>
    <article class="card" data-part="${page}"><div class="card-head"><div><h3 class="card-title">Wenn der Zins steigt</h3>
      <div class="card-sub">Vermögen am Ende bei höherem Anschlusszins</div></div></div>${stufen}</article>
    <p class="card-sub">${esc(r.haftung)}</p>`;
}

// Planen › Aufteilung (Stand, Plan, Hochrechnung, Entwicklung), Einzahlung, Kosten-Check. Sparpläne stehen unter Depot.
function renderKernPage() {
  const page = S.tab;
  if (page === "sparplaene") { view.innerHTML = `${head(page)}<div id="plans"><div class="skeleton"></div></div>`; return loadPlans(); }
  view.innerHTML = `${head(page)}<div id="kern"><div class="skeleton"></div></div>`;
  loadKern();
}
// ETF-Kern (Großteil) und Screener-Teil (klein, Lernprojekt): Aufteilung planen, Ist-Stand und Entwicklung beider.

const C_CORE = "var(--green)", C_SCR = "var(--orange)", C_ALL = "rgba(255,255,255,.55)";

function depositPlanner(positions) {
  const total = positions.every((p) => p.value != null) ? positions.reduce((sum, p) => sum + p.value, 0) : 0;
  return `<article class="card" data-part="einzahlung" style="grid-column:1/-1">
    <div class="card-head"><div><h3 class="card-title">Einmalige Einzahlung planen</h3>
      <div class="card-sub">Zielgewichte für gebuchte Aktien und ETFs im Profil</div></div></div>
    ${positions.length ? `<form id="k-deposit">
      <div class="form"><div class="field full"><label for="k-budget">Neues Geld (€)</label>
      <input id="k-budget" name="amount" inputmode="decimal" required></div>
      ${positions.map((p, i) => `<div class="field"><label for="k-target-${i}">${esc(p.ticker)} · Zielgewicht (%)</label>
        <input id="k-target-${i}" data-ticker="${esc(p.ticker)}" name="target-${i}" inputmode="decimal"
          placeholder="0" value="${positions.length === 1 ? "100" : ""}">
        <span class="foot-note">${p.value == null ? esc(p.issue || "Bestand oder Kurs fehlt") :
          `${eur(p.value)} Bestand${total > 0 ? ` · ${num(p.value / total * 100, 1)} % Ist` : ""} · Kurs vom ${esc(p.date)}`}</span></div>`).join("")}</div>
      <p class="foot-note">Die Ziele müssen zusammen 100 % ergeben. Die Vorschau plant Käufe in ganzen Stücken mit Ordergebühr auf Basis der gespeicherten Kurse.
        Cash, Shorts und separat modellierte Sparpläne fließen hier nicht ein.</p>
      <div class="btn-row"><button class="btn" type="submit">Vorschau berechnen</button></div>
      <div id="k-deposit-result" role="status" aria-live="polite"></div></form>`
      : '<p class="reason">Sobald Aktien oder ETFs eingebucht sind, kannst du hier eine Einzahlung aufteilen.</p>'}
  </article>`;
}

function bindDepositPlanner(profile) {
  const form = $("#k-deposit");
  if (!form) return;
  const result = $("#k-deposit-result");
  const button = form.querySelector("button");
  let version = 0;
  form.addEventListener("input", () => { version += 1; result.textContent = ""; });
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
      result.innerHTML = `<p><b>${eur(plan.invested)}</b> für Wertpapiere · ${eur(plan.fees)} Gebühren · <b>${eur(plan.remaining)}</b> übrig</p>
        <ul>${plan.rows.map((row) => `<li><b>${esc(row.ticker)}</b> · ${row.buy_shares ? `${num(row.buy_shares, 0)} Stück für ${eur(row.cost)} inkl. Gebühr` : "Kein Kauf"}
          · ${num(row.actual_pct, 1)} % Ist → ${num(row.after_pct, 1)} % nach Vorschau · Ziel ${num(row.target, 2)} %</li>`).join("")}</ul>`;
    } catch (e) {
      if (request === version) result.textContent = e.message;
    } finally { button.disabled = false; }
  });
}

// Kosten-Check: belegte Stellschrauben (Kosten, Rhythmus, Freibetrag, Vorabpauschale), keine Kaufempfehlung.
function kernCheck(items) {
  if (!items || !items.length) return `<article class="card" data-part="check" style="grid-column:1/-1"><div class="card-head"><div><h3 class="card-title">Kosten-Check</h3>
      <div class="card-sub">Kosten, Rhythmus, Steuern</div></div></div>
    <div class="empty">Noch nichts zu prüfen.<br>Der Check braucht ETF-Käufe oder einen Sparplan und geladene ETF-Kurse. Lege unter Depot › Sparpläne einen Plan an oder lies Abrechnungen unter Depot › Buchungen ein.</div></article>`;
  const col = { ok: "green", tipp: "orange", achtung: "red" }, lbl = { ok: "im Rahmen", tipp: "Hinweis", achtung: "kostet Geld" };
  const n = items.filter((x) => x.status !== "ok").length;
  return `<article class="card" data-part="check" style="grid-column:1/-1"><div class="card-head"><div><h3 class="card-title">Kosten-Check</h3>
      <div class="card-sub">${n ? `${n} ${n === 1 ? "Stellschraube" : "Stellschrauben"} mit sicherem Effekt` : "Alles eingestellt"} · Kosten, Rhythmus, Steuern</div></div></div>
    ${items.map((x) => `<div class="row" style="align-items:flex-start;gap:12px;padding:12px 0"><span class="k" style="min-width:0;color:inherit"><b>${esc(x.title)}</b>
      <span class="reason" style="display:block;padding:4px 0 0">${esc(x.text)}</span></span><span class="v">${status(lbl[x.status] || x.status, col[x.status] || "orange")}</span></div>`).join("")}
    <p class="foot-note" style="margin:10px 0 0">Rechnungen mit deinen Buchungen, Backtests mit dem Welt-ETF in Euro 2004 bis 2026 (Details: docs/kern-optimierung.md). Schätzung, keine Steuerberatung.</p>
  </article>`;
}

async function loadKern() {
  const box = $("#kern"); if (!box) return;
  const profile = S.profile;
  let r;
  try { r = await api(`/api/kernplan?${q()}`); } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if ($("#kern") !== box || S.profile !== profile) return;
  const n = r.now, a = r.assumptions, m = r.monthly, st = r.settings, pr = r.projection, h = r.history;
  const sp = n.screener_pct, over = st.max_pct_own && sp != null && sp > st.max_pct + 0.05;
  const src = a.source === "backtest"
    ? `aus deinem Depot-Backtest nach Steuern (${esc(a.variant.replace("_", ", ").replace("standard", "Standard").replace("marktampel", "Index-Ampel"))}, ${esc(a.period)}${a.screener_p10 != null ? `, Einzelaktien ${pct(a.screener_p10)} bis ${pct(a.screener_p90)} je nach Lauf` : ""})`
    : "Standardwerte, weil noch kein Depot-Backtest gespeichert ist (find-stocks backtest --depot)";
  const srcSurv = a.source === "backtest" && !String(a.variant || "").includes("zeitpunktgenau")
    ? `. Achtung: ${SURV} (Depot-Backtest 2007–2026: Standard 9,4 %, nur S&P 500 zeitpunktgenau 6,9 %, Welt-ETF 8,8 % pro Jahr nach Steuern)` : "";
  const own = st.mu_core != null || st.mu_screener != null;
  box.innerHTML = `<div class="grid">
    <article class="card" data-part="planen"><div class="card-head"><div><h3 class="card-title">${eur(n.total)}</h3>
      <div class="card-sub">ETF-Basis ${eur(n.core)} · Einzelaktien ${eur(n.screener)}</div></div>${ICON.arrow}</div>
      <div class="kbar" role="img" aria-label="Aufteilung"><i style="width:${n.total > 0 ? 100 - (sp || 0) : 100}%;background:${C_CORE}"></i><i style="width:${sp || 0}%;background:${C_SCR}"></i>
        <b class="kmark" style="left:${100 - st.max_pct}%" title="Grenze ${num(st.max_pct, 0)} %"></b></div>
      <div class="cmp-legend"><span><i style="background:${C_CORE}"></i>ETF-Basis ${sp != null ? num(100 - sp, 1) + " %" : "–"}</span>
        <span><i style="background:${C_SCR}"></i>Einzelaktien ${sp != null ? num(sp, 1) + " %" : "–"}</span><span>Grenze Einzelaktien ${num(st.max_pct, 0)} %</span></div>
      ${r.hints.map((x) => `<p class="${x.level === "gelb" ? "warn-line" : "reason"}" style="padding:0;margin-top:10px">${esc(x.text)}</p>`).join("")}
      <p class="foot-note" style="margin:10px 0 0">ETF-Basis: deine Sparpläne plus ETF-Käufe in diesem Profil. Einzelaktien: Cash des Profils plus Aktien und Knock-outs.</p>
    </article>
    <article class="card" data-part="planen"><div class="card-head"><div><h3 class="card-title">Aufteilung planen</h3>
      <div class="card-sub">${eur(m.total)} im Monat · ${eur(m.core)} ETF-Basis · ${eur(m.screener)} Einzelaktien</div></div></div>
      <div class="form">
        <div class="field"><label>Monatlich gesamt (€)</label><input id="k-tot" inputmode="decimal" value="${deIn(m.total)}"></div>
        <div class="field"><label>davon Einzelaktien (€)</label><input id="k-scr" inputmode="decimal" value="${deIn(m.screener)}"></div>
        <div class="field full"><label>Einzelaktien höchstens <b id="k-maxv">${num(st.max_pct, 0)} %</b> vom Ganzen${st.max_pct_own ? "" : " (Startwert, selbst festlegen)"}</label>
          <input id="k-max" type="range" min="0" max="30" step="1" value="${st.max_pct}"></div>
        <div class="field"><label>Rendite ETF-Basis p. a. (%)</label><input id="k-mc" inputmode="decimal" placeholder="${deIn(a.core, 1)}" value="${st.mu_core != null ? deIn(st.mu_core, 1) : ""}"></div>
        <div class="field"><label>Rendite Einzelaktien p. a. (%)</label><input id="k-ms" inputmode="decimal" placeholder="${deIn(a.screener, 1)}" value="${st.mu_screener != null ? deIn(st.mu_screener, 1) : ""}"></div>
      </div>
      <div class="btn-row"><button class="btn" id="k-go">Plan speichern</button></div>
      <p class="foot-note" style="margin:10px 0 0">Renditen nach Steuern ${own ? "von dir gesetzt (leer lassen für die Werte aus dem Backtest)" : src + srcSurv}. Die Grenze ist ein Schutz: Wachsen die Einzelaktien darüber, geht neues Geld in die ETF-Basis und im Dezember wird der Überschuss umgeschichtet, soweit der Freibetrag reicht (ab 5 Punkten drüber auch mit Steuer). Die Einzelaktien brauchen kein Monatsgeld, 0 € heißt: nur das Startkapital.</p>
    </article>
    ${kernCheck(r.check)}
    ${depositPlanner(r.deposit_positions)}
    <article class="card" data-part="planen" style="grid-column:1/-1"><div class="card-head"><div><h3 class="card-title">Hochrechnung 10 Jahre</h3>
      <div class="card-sub">ETF-Basis ${num(a.mu_core, 1)} %, Einzelaktien ${num(a.mu_screener, 1)} % im Jahr nach Steuern · Schwankung ${num(a.sigma_core, 0)} % und ${num(a.sigma_screener, 0)} %</div></div>${ICON.arrow}</div>
      <div class="proj" id="kproj"></div>
      <div class="cmp-legend"><span><i style="background:rgba(255,255,255,.8)"></i>Gesamt (Spanne schattiert)</span><span><i style="background:${C_CORE}"></i>ETF-Basis ${eur(pr.core_p50.at(-1))}</span><span><i style="background:${C_SCR}"></i>Einzelaktien ${eur(pr.screener_p50.at(-1))}</span>
        <span><i style="background:${C_ALL}"></i>Alles in den ETF ${eur(pr.all_etf_p50.at(-1))}</span><span><i style="background:rgba(255,255,255,.25)"></i>Eingezahlt ${eur(pr.paid.at(-1))}</span></div>
      <p class="reason" style="padding:0">Gesamt im Mittel <b>${eur(pr.total_p50.at(-1))}</b>, in 8 von 10 Verläufen zwischen ${eur(pr.total_p10.at(-1))} und ${eur(pr.total_p90.at(-1))}.
        ${pr.cost_p50 >= 1 ? `Gegenüber „alles in den ETF“ im Mittel ${eur(pr.cost_p50)} weniger: das Lehrgeld für die Einzelaktien.` : `Gegenüber „alles in den ETF“ im Mittel ${eur(-pr.cost_p50)} mehr.`}
        Die Mischung liegt in ${num(pr.beat_pct, 0)} % der Verläufe vorn.${pr.moved.at(-1) >= 1 ? ` Durch die Grenze wandern im Mittel ${eur(pr.moved.at(-1))} von den Einzelaktien in die ETF-Basis.` : ""}</p>
      <p class="reason" style="padding:0">Grobe Simulation, keine Garantie. Steuern beim Umschichten sind nicht eingerechnet.</p>
    </article>
    ${h && h.dates.length > 1 ? `<article class="card" data-part="planen" style="grid-column:1/-1"><div class="card-head"><div><h3 class="card-title">Entwicklung bisher</h3>
      <div class="card-sub">Monatsende seit ${new Date(h.dates[0]).toLocaleDateString("de-DE", { month: "long", year: "numeric" })} · ${eur(h.paid.at(-1))} eingesetzt</div></div>${ICON.arrow}</div>
      <div class="proj" id="khist"></div>
      <div class="cmp-legend"><span><i style="background:rgba(255,255,255,.8)"></i>Gesamt ${eur(h.core.at(-1) + h.screener.at(-1))}</span><span><i style="background:${C_CORE}"></i>ETF-Basis ${eur(h.core.at(-1))}</span><span><i style="background:${C_SCR}"></i>Einzelaktien ${eur(h.screener.at(-1))}</span>
        ${h.all_etf ? `<span><i style="background:${C_ALL}"></i>Alles im ETF ${eur(h.all_etf.at(-1))}</span>` : ""}<span><i style="background:rgba(255,255,255,.25)"></i>Eingesetzt</span></div>
      <p class="reason" style="padding:0">„Alles im ETF“ legt Startkapital, gebuchte Einzahlungen und Sparraten frühestens am jeweiligen Tag zum ersten verfügbaren Schlusskurs im Welt-ETF an. Der Teil der Einzelaktien ist aus deinen Buchungen nachgerechnet (Short vereinfacht zum Einstand).</p>
    </article>` : ""}</div>`;
  showParts(box);
  $("#k-max").addEventListener("input", (e) => { $("#k-maxv").textContent = num(+e.target.value, 0) + " %"; });
  bindDepositPlanner(profile);
  $("#k-go").addEventListener("click", async () => {
    const b = $("#k-go"); b.disabled = true;
    const opt = (id, parse = parseDe) => { const v = $(id).value.trim(); return v === "" ? "" : parse(v); };
    try {
      await api("/api/kernplan/save", { body: { profil: S.profile, monthly_total: opt("#k-tot", parseEur), screener_monthly: parseEur($("#k-scr").value || "0"),
        max_pct: +$("#k-max").value || 1, mu_core: opt("#k-mc"), mu_screener: opt("#k-ms") } });
      toast("Plan gespeichert"); loadKern();
    } catch (e) { toast(e.message); b.disabled = false; }
  });
  const yearsLbl = pr.years.map((v) => (v ? v + " J" : "heute"));
  drawLines($("#kproj"), yearsLbl, [
    { v: pr.paid, c: "rgba(255,255,255,.25)", dash: true },
    { v: pr.all_etf_p50, c: C_ALL, dash: true },
    { v: pr.core_p50, c: C_CORE }, { v: pr.screener_p50, c: C_SCR }], { band: [pr.total_p10, pr.total_p90], total: pr.total_p50 });
  if (h && h.dates.length > 1) {
    const lbl = h.dates.map((d) => new Date(d).toLocaleDateString("de-DE", { month: "short", year: "2-digit" }));
    drawLines($("#khist"), lbl, [
      { v: h.paid, c: "rgba(255,255,255,.25)", dash: true },
      ...(h.all_etf ? [{ v: h.all_etf, c: C_ALL, dash: true }] : []),
      { v: h.core, c: C_CORE }, { v: h.screener, c: C_SCR }], { total: h.core.map((v, i) => v + h.screener[i]) });
  }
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
  const ticks = o.fit ? [0, 0.5, 1].map((f) => lo + (hi - lo) * f) : [0, 0.5, 1].map((f) => mx * f / 1.05);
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
  const seg = (key, opts) => `<div class="segmented hm-seg" data-k="${key}">${opts.map(([v, l]) => `<button data-v="${v}" class="${h[key] === v ? "on" : ""}">${l}</button>`).join("")}</div>`;
  box.innerHTML = `<article class="card"><div class="card-head"><div><h3 class="card-title">Heatmap · ${esc(d.period_label)}</h3>
      <div class="card-sub">${d.n} Aktien · ${d.up} im Plus, ${d.down} im Minus · Median ${pct(d.median)}${d.has_cap && h.size === "cap" ? " · Größe nach Marktwert" : ""}</div></div></div>
    <div class="hm-tools">
      ${seg("period", Object.keys(d.periods).map((k) => [k, k]))}
      ${seg("group", Object.entries(d.group_names))}
      <select class="hm-sel" data-k="market">${[["alle", "Alle Märkte"], ...MARKETS].map(([v, l]) => `<option value="${v}" ${h.market === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
      ${seg("size", [["cap", "Marktwert"], ["gleich", "Gleich"]])}
    </div>
    <div class="hm" id="hm"></div>
    <div class="hm-legend"><span>${pct(-HEAT_SCALE[h.period], 0)}</span><i></i><span>${pct(HEAT_SCALE[h.period], 0)}</span>
      <span class="mut" style="margin-left:auto">umrandet = in deinem Depot</span></div>
    ${!d.has_industry && h.group === "branche" ? '<p class="foot-note" style="margin:8px 0 0">Branchen fehlen noch. Sie kommen mit „find-stocks daten fundamentals“ bzw. dem nächsten Tageslauf.</p>' : ""}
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
  box.innerHTML = `<div class="sub-title">Konkurrenten · ${esc(d.basis)} ${esc(d.group || "")} ${ICON.arrow}</div>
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
  ["Nahe 52W-Hoch", { near_high: 95, sort: "near_high" }],
  ["Large Caps", { cap: 1e10 }],
  ["Wenig Risiko", { risk_max: "mittel", cap: 1e10, sort: "atr_pct", dir: 1 }],
  ["Passt zu meinem Profil", { risk_max: "profil" }],
];
const SCR_COLS = [
  ["name", "Firma"], ["price_eur", "Kurs €"], ["cap_eur", "Marktwert €"], ["trailing_pe", "KGV"], ["forward_pe", "KGV erw."],
  ["revenue_growth", "Umsatz +"], ["profit_margin", "Nettomarge"], ["roe", "EK-Rendite"], ["dividend_yield", "Div.-Rendite"],
  ["r1m", "1 M"], ["ytd", "seit 1.1."], ["r1y", "1 J"], ["near_high", "vom 52W-Hoch"],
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
    <article class="card ki-card"><div class="card-head"><div><h3 class="card-title">Frag den Screener</h3>
      <div class="card-sub">${S.kiStatus.available ? "Claude übersetzt deine Frage in Filter, gefiltert wird mit den echten Kennzahlen" : "braucht einen eigenen Claude-API-Schlüssel"}</div></div></div>
      ${S.kiStatus.available ? `<div class="ki-row"><input id="ki-q" placeholder="z. B. Günstige US-Techwerte mit über 20 % Umsatzwachstum nahe am Hoch" value="${esc(S.ki?.question || "")}" enterkeyhint="search"><button class="btn" id="ki-go">Suchen</button></div>
      <div id="ki-info"></div>`
      : `<p class="foot-note" style="margin:10px 0 0">Schlüssel bei console.anthropic.com anlegen und als eine Zeile in die Datei <b>${esc(S.kiStatus.key_file || "anthropic_api_key")}</b> legen (auf dem Mac: ~/.find_stocks/anthropic_api_key). Danach die App neu laden. Jede Frage kostet ein paar Cent.</p>`}
    </article>
    <div class="nfilter">${SCR_PRESETS.map(([l], i) => `<button class="fchip" data-preset="${i}">${l}</button>`).join("")}</div>
    <article class="card"><div class="form scr-form">
      <div class="field"><label>Markt</label><select data-f="market">${opt("alle", "Alle", f.market)}${MARKETS.map(([v, l]) => opt(v, l, f.market)).join("")}</select></div>
      <div class="field"><label>Sektor</label><select data-f="sector">${opt("", "Alle", f.sector)}${d.sectors.map((x) => opt(x, x, f.sector)).join("")}</select></div>
      <div class="field"><label>Land (Firmensitz)</label><select data-f="country">${opt("", "Alle", f.country)}${d.countries.map((x) => opt(x, x, f.country)).join("")}</select></div>
      <div class="field"><label>Marktwert ab</label><select data-f="cap">${[[0, "egal"], [1e9, "1 Mrd."], [1e10, "10 Mrd."], [1e11, "100 Mrd."]].map(([v, l]) => opt(v, l, f.cap)).join("")}</select></div>
      ${inp("pe_max", "KGV höchstens", "z. B. 20")}${inp("rev_min", "Umsatzwachstum ab %", "z. B. 20")}
      ${inp("margin_min", "Nettomarge ab %", "z. B. 10")}${inp("roe_min", "EK-Rendite ab %", "z. B. 15")}
      ${inp("div_min", "Dividendenrendite ab %", "z. B. 3")}${inp("r1y_min", "Kurs 1 Jahr ab %", "z. B. 0")}
      ${inp("near_high", "Abstand 52W-Hoch: ab % vom Hoch", "z. B. 90")}
      <div class="field"><label>Risikoklasse höchstens</label><select data-f="risk_max">${opt("", "egal", f.risk_max)}${opt("profil", `wie mein Profil (${riskLimit("profil")})`, f.risk_max)}${RISK.slice(0, 3).map((x) => opt(x, x, f.risk_max)).join("")}</select></div>
      <div class="field"><label>Nur mit Signal</label><select data-f="signal">${opt("false", "nein", f.signal)}${opt("true", "ja", f.signal)}</select></div>
    </div><div class="btn-row"><button class="btn ghost" id="scr-reset">Filter zurücksetzen</button></div></article>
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
    <div class="btn-row"><button class="btn ghost" id="ki-clear">KI-Filter aufheben</button></div>`;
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
  const p0 = (v) => (v == null ? "–" : nf(1).format(v * 100) + " %");
  const cl = (v) => (v == null ? "" : v >= 0 ? "pos" : "neg");
  const cell = {
    name: (r) => `${esc(String(r.name).slice(0, 28))}<small>${esc(r.ticker)} · ${esc(r.country || "")}${r.signal ? ` · <b class="pos">Signal ${r.signal === "long" ? "Long" : "Short"}</b>` : ""}${r.own ? " · im Depot" : ""}${r.watch ? " · ★" : ""}</small>`,
    price_eur: (r) => num(r.price_eur), cap_eur: (r) => big(r.cap_eur, "€"),
    trailing_pe: (r) => (r.trailing_pe > 0 ? num(r.trailing_pe, 1) : "–"), forward_pe: (r) => (r.forward_pe > 0 ? num(r.forward_pe, 1) : "–"),
    revenue_growth: (r) => `<span class="${cl(r.revenue_growth)}">${p0(r.revenue_growth)}</span>`,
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
  const p0 = (v) => (v == null ? "–" : nf(1).format(v * 100) + " %");
  const cl = (v) => (v == null ? "" : v >= 0 ? "pos" : "neg");
  const pc = (v) => `<span class="${cl(v)}">${pct(v, 0)}</span>`;
  const COLS = {
    name: ["Firma", (r) => `${esc(String(r.name).slice(0, 28))}<small>${esc(r.ticker)} · ${esc(r.country || "")}${r.signal ? ` · <b class="pos">Signal ${r.signal === "long" ? "Long" : "Short"}</b>` : ""}${r.own ? " · im Depot" : ""}${r.watch ? " · ★" : ""}</small>`],
    price_eur: ["Kurs €", (r) => num(r.price_eur)], cap_eur: ["Marktwert €", (r) => big(r.cap_eur, "€")],
    trailing_pe: ["KGV", (r) => (r.trailing_pe > 0 ? num(r.trailing_pe, 1) : "–")], forward_pe: ["KGV erw.", (r) => (r.forward_pe > 0 ? num(r.forward_pe, 1) : "–")],
    revenue_growth: ["Umsatz +", (r) => `<span class="${cl(r.revenue_growth)}">${p0(r.revenue_growth)}</span>`],
    earnings_growth: ["Gewinn +", (r) => `<span class="${cl(r.earnings_growth)}">${p0(r.earnings_growth)}</span>`],
    gross_margin: ["Bruttomarge", (r) => p0(r.gross_margin)], profit_margin: ["Nettomarge", (r) => p0(r.profit_margin)],
    operating_margin: ["Op. Marge", (r) => p0(r.operating_margin)], roe: ["EK-Rendite", (r) => p0(r.roe)],
    dividend_yield: ["Div.-Rendite", (r) => (r.dividend_yield == null ? "–" : nf(2).format(r.dividend_yield * 100) + " %")],
    payout_ratio: ["Ausschüttung", (r) => p0(r.payout_ratio)], debt_to_equity: ["Schulden/EK", (r) => num(r.debt_to_equity, 0)],
    ev_to_ebitda: ["EV/EBITDA", (r) => num(r.ev_to_ebitda, 1)], price_to_book: ["KBV", (r) => num(r.price_to_book, 1)], beta: ["Beta", (r) => num(r.beta, 2)],
    r1d: ["1 T", (r) => pc(r.r1d)], r1w: ["1 W", (r) => pc(r.r1w)], r1m: ["1 M", (r) => pc(r.r1m)], r3m: ["3 M", (r) => pc(r.r3m)],
    ytd: ["seit 1.1.", (r) => pc(r.ytd)], r1y: ["1 J", (r) => pc(r.r1y)], mom: ["Mom. 12-1", (r) => pc(r.mom)],
    near_high: ["vom 52W-Hoch", (r) => (r.near_high == null ? "–" : num(r.near_high, 0) + " %")],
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

// Eigenes Kürzel-Symbol statt Firmenlogo: Initialen auf einer Farbe, die fest am Ticker hängt
function mono(ticker, name) {
  let h = 0; for (const ch of String(ticker)) h = (h * 31 + ch.charCodeAt(0)) % 360;
  const words = String(shortName(name) || ticker).replace(/[^\p{L}\p{N}& ]/gu, " ").split(/\s+/).filter((w) => w && !/^(inc|corp|ag|se|the|co|plc|n\.?v|class)$/i.test(w));
  const ini = (words.length > 1 && words[1].length > 1 && /^\p{Lu}/u.test(words[1]) ? words[0][0] + words[1][0] : (words[0] || ticker).slice(0, 2)).toUpperCase();
  return `<span class="mono" style="--h:${h}" aria-hidden="true">${esc(ini)}</span>`;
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
    <div class="nfilter s-risk" id="sq-risk"></div>
    <div id="sq-body">${'<div class="skeleton" style="height:150px"></div>'.repeat(3)}</div>
    <div class="sbar">
      <label class="sfield">${SEARCH_ICON}<input id="sq" type="search" enterkeyhint="search" autocomplete="off" autocorrect="off" spellcheck="false"
        placeholder="Name, Ticker, ISIN oder Sektor" value="${esc(S.sq)}"><button class="sclear" id="sq-x" aria-label="Suche leeren" ${S.sq ? "" : "hidden"}>${ICON.close}</button></label>
      <button class="sfilter" id="sq-f" aria-label="Filter-Screener öffnen" title="Filter-Screener">${FILTER_ICON}</button>
    </div></div>`;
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
  const opts = [["", "Jedes Risiko"], ["niedrig", "Risiko niedrig"], ["mittel", "bis mittel"], ["hoch", "bis hoch"], ["profil", `Mein Profil · bis ${riskLimit("profil")}`]];
  box.innerHTML = opts.map(([v, l]) => `<button class="fchip ${(S.srisk || "") === v ? "on" : ""}" data-r="${v}">${esc(l)}</button>`).join("");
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
  d.movers = rows.filter((r) => r.r1d != null).sort((a, b) => Math.abs(b.r1d) - Math.abs(a.r1d)).slice(0, 12).map((r) => r.ticker);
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
  h += sHead("Top-Bewegungen heute", "markt") + `<div class="s-movers">${get(d.movers).map((r) => `<button class="s-mover" data-t="${esc(r.ticker)}">
      ${mono(r.ticker, r.name)}<span class="s-mname">${esc(shortName(r.name))}</span>${chg(r.r1d)}</button>`).join("") || `<div class="empty">${S.srisk ? "Keine Aktie in dieser Risikoklasse." : "Noch keine Kurse. Tipp: Tageslauf starten."}</div>`}</div>`;
  if (mine.length) h += sHead("Depot &amp; Watchlist", "watch") + chipRows(mine, true);
  if (sig.length) h += sHead("Aktuelle Signale", "signale") + chipRows(sig.slice(0, 12), true);
  if (d.popular.length) h += sHead("Meistgehandelt", "screener", '<small class="s-note">Ø Börsenumsatz 30 Tage</small>') + chipRows(get(d.popular), false);
  const gl = (title, list) => `<div class="s-col"><div class="s-sub">${title}</div>${get(list).slice(0, 5).map((r) => sRow(r)).join("")}</div>`;
  if (d.gainers.length || d.losers.length) h += sHead("Gewinner und Verlierer", "markt") + `<div class="s-cols">${gl("Gewinner", d.gainers)}${gl("Verlierer", d.losers)}</div>`;
  if (S.srisk) h = `<p class="foot-note" style="margin:0 4px 4px">Gefiltert auf Risikoklasse bis ${esc(riskLimit(S.srisk))}. ETFs und „Zuletzt angesehen“ sind ausgenommen.</p>` + h;
  if (d.largest_us.length || d.largest_de.length) h += sHead("Aktien", "screener") + `<div class="s-cols"><div class="s-col"><div class="s-sub">Größte in den USA</div>${get(d.largest_us).map((r) => sRow(r)).join("")}</div>
    <div class="s-col"><div class="s-sub">Größte in Deutschland</div>${get(d.largest_de).map((r) => sRow(r)).join("")}</div></div>`;
  if (d.etfs.length) h += sHead("ETFs", "depot", '<small class="s-note">aus deiner Sparplan-Liste</small>') + `<div class="s-list">${d.etfs.map((e) =>
      sRow({ ...e, price_eur: e.price }, `${esc(tickShort(e.ticker))}${e.ter != null ? ` · TER ${num(e.ter, 2)} %` : ""}`)).join("")}</div>`;
  h += sHead("Sektoren", "markt") + `<div class="s-cats">${d.sectors.filter((s) => s && s !== "Unbekannt").map((s) => `<button class="fchip" data-cat="${esc(s)}">${esc(s)}</button>`).join("")}</div>`;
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
function sortBar(id, opts, pref) {
  return `<div class="sortbar" id="${id}"><label class="mut" for="${id}-k">Sortieren</label>
    <select class="pill-btn" id="${id}-k">${opts.map(([k, l]) => `<option value="${k}" ${pref.k === k ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
    <button class="pill-btn" id="${id}-d" aria-label="Richtung umkehren" title="Richtung umkehren">${pref.dir < 0 ? "↓ absteigend" : "↑ aufsteigend"}</button></div>`;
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
      const st = b.getAttribute("style");
      if (st !== a.getAttribute("style")) { if (st == null) a.removeAttribute("style"); else a.setAttribute("style", st); }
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
      const g = p.value_eur - p.shares * p.entry * (p.fx_entry || 1), color = `var(${p.pnl_pct < 0 ? "--red" : "--green"})`;
      const set = (sel, text) => setText(card.querySelector(sel), text);
      set("[data-live-pnl]", pct(p.pnl_pct));
      set("[data-live-value]", eur(p.value_eur));
      const gain = set("[data-live-gain]", `${g >= 0 ? "+" : "−"}${eur(Math.abs(g))}`);
      if (gain && gain.style.color !== color) gain.style.color = color;
    });
    patchHtml($("#psum"), depotSummary(S.positions));
  }
  const label = $("#view-price-status");
  const last = new Date(times[times.length - 1]);
  if (label && !isNaN(last)) setText(label, `Live-Kurse alle ${S.liveInterval || 5} s · letzter Kurs ${last.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })} Uhr (Yahoo, je nach Börse bis 15 Min. verzögert)`);
}

const PAGES = {
  heute: renderHeute,
  sparplaene: renderKernPage, planen: renderKernPage, einzahlung: renderKernPage, check: renderKernPage,
  depot: renderDepot, aktivitaet: renderDepot, verteilung: renderDepot, steuer: renderDepot, vermoegen: renderDepot,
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
$("#searchbtn").addEventListener("click", () => { S.sqFocus = true; go("suche"); });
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
  ["⌥ ⌘ → / ←", "nächster / voriger Unterteil, z. B. Übersicht → Sparpläne"],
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
