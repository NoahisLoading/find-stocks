// Prueft alle Rechner-Seiten und Modi im Browser: Ergebnis vorhanden, keine Konsolenfehler,
// kein seitliches Ueberlaufen der Seite. Aufruf: node werkzeuge/rechner_ui_pruefung.js [http://127.0.0.1:8799/]
// Voraussetzung: laufender Server und Playwright (NODE_PATH auf die globalen Module setzen).
const { chromium } = require('playwright');
const url = process.argv[2] || 'http://127.0.0.1:8799/';
const SEITEN = { immobilie: ['kaufmiete', 'vermietung'], kredit: ['sondertilgung', 'umschuldung', 'ratenkredit'],
  ziel: ['rate', 'dauer'], budget: [null], vorsorge: ['luecke', 'vergleich'], absicherung: ['notgroschen', 'ausfall', 'todesfall'] };
(async () => {
  const b = await chromium.launch(); let fehler = 0;
  for (const breite of [420, 1280]) {
    const p = await b.newPage({ viewport: { width: breite, height: 900 } });
    const errs = []; p.on('pageerror', (e) => errs.push(e.message)); p.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()); });
    await p.goto(url);
    for (const [seite, modi] of Object.entries(SEITEN)) {
      await p.evaluate((s) => { localStorage.setItem('fs.tab', s); localStorage.removeItem('fs.rechner'); }, seite);
      await p.reload(); await p.waitForSelector('#r-form', { timeout: 8000 });
      for (const m of modi) {
        if (m) { await p.click(`[data-modus="${m}"]`); }
        await p.waitForTimeout(1200);
        const titel = await p.locator('#r-out .card-title').allTextContents();
        const ueber = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2);
        const ok = titel.length > 0 && !/NaN|undefined|Infinity/.test(await p.locator('#r-out').innerText()) && !ueber;
        if (!ok) fehler++;
        console.log(`${ok ? 'ok  ' : 'FEHLER'} ${breite}px ${seite}/${m || '-'}: ${titel[0] || '(kein Ergebnis)'}${ueber ? ' [Seite zu breit]' : ''}`);
      }
    }
    if (errs.length) { fehler++; console.log('Konsolenfehler:', errs.join(' | ')); }
    await p.close();
  }
  await b.close(); process.exit(fehler ? 1 : 0);
})();
