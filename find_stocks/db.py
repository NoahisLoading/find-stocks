"""SQLite-Datenbank für Kurs-Cache, Universum, Profile, Positionen, Steuer und News."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from . import sql
from .config import home_dir
from .sectors import SCHEMA as FUNDAMENTALS_SCHEMA

SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
    ticker TEXT NOT NULL, date TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL, volume REAL,
    PRIMARY KEY (ticker, date)
);
CREATE TABLE IF NOT EXISTS securities (
    ticker TEXT PRIMARY KEY, name TEXT, market TEXT, currency TEXT,
    sector TEXT, indices TEXT, updated TEXT
);
CREATE TABLE IF NOT EXISTS profiles (
    name TEXT PRIMARY KEY, capital REAL NOT NULL, cash REAL NOT NULL,
    broker TEXT NOT NULL, tariff TEXT NOT NULL, risk TEXT NOT NULL,
    allow_short INTEGER NOT NULL DEFAULT 1, horizon TEXT NOT NULL DEFAULT 'auto',
    max_risk_class TEXT NOT NULL DEFAULT 'sehr hoch',
    church_tax REAL NOT NULL DEFAULT 0, allowance REAL NOT NULL DEFAULT 1000,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL, ticker TEXT NOT NULL,
    side TEXT NOT NULL, instrument TEXT NOT NULL DEFAULT 'aktie',
    shares REAL NOT NULL, entry_price REAL NOT NULL, entry_fee REAL NOT NULL,
    entry_date TEXT NOT NULL, horizon TEXT NOT NULL, setup TEXT,
    stop REAL, initial_stop REAL, tp1 REAL, tp2 REAL, k REAL,
    highest REAL, lowest REAL, tp1_done INTEGER NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'EUR', fx_entry REAL NOT NULL DEFAULT 1.0,
    open INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL, position_id INTEGER,
    ticker TEXT NOT NULL, side TEXT NOT NULL, instrument TEXT NOT NULL,
    action TEXT NOT NULL, shares REAL NOT NULL, price REAL NOT NULL, fee REAL NOT NULL,
    date TEXT NOT NULL, gross_pnl REAL, tax REAL, net_pnl REAL, reason TEXT
);
CREATE TABLE IF NOT EXISTS tax_state (
    profile TEXT NOT NULL, year INTEGER NOT NULL,
    allowance_used REAL NOT NULL DEFAULT 0,
    stock_loss_pot REAL NOT NULL DEFAULT 0,
    general_loss_pot REAL NOT NULL DEFAULT 0,
    tax_paid REAL NOT NULL DEFAULT 0,
    taxed_stock_base REAL NOT NULL DEFAULT 0,
    taxed_other_base REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (profile, year)
);
CREATE TABLE IF NOT EXISTS news (
    ticker TEXT NOT NULL, uid TEXT NOT NULL, published TEXT, seen TEXT NOT NULL,
    source TEXT, title TEXT, url TEXT, event TEXT, direction INTEGER, strength INTEGER,
    PRIMARY KEY (ticker, uid)
);
CREATE TABLE IF NOT EXISTS events (
    ticker TEXT NOT NULL, kind TEXT NOT NULL, date TEXT NOT NULL, detail TEXT,
    PRIMARY KEY (ticker, kind, date)
);
CREATE TABLE IF NOT EXISTS backtest_stats (
    setup TEXT NOT NULL, side TEXT NOT NULL, horizon TEXT NOT NULL, broker TEXT NOT NULL,
    trades INTEGER, win_rate REAL, avg_net_pct REAL, median_net_pct REAL,
    t_stat REAL, avg_days REAL, oos_trades INTEGER, oos_avg_net_pct REAL,
    first_date TEXT, last_date TEXT, computed TEXT, avg_gross_pct REAL,
    PRIMARY KEY (setup, side, horizon, broker)
);
CREATE TABLE IF NOT EXISTS backtest_depot (
    broker TEXT NOT NULL, variant TEXT NOT NULL, computed TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY (broker, variant)
);
CREATE TABLE IF NOT EXISTS index_changes (
    idx TEXT NOT NULL, date TEXT NOT NULL, added TEXT, removed TEXT, reason TEXT,
    UNIQUE (idx, date, added, removed)
);
CREATE TABLE IF NOT EXISTS deposits (
    profile TEXT NOT NULL, date TEXT NOT NULL, amount REAL NOT NULL, source TEXT
);
CREATE TABLE IF NOT EXISTS signal_journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, ticker TEXT NOT NULL,
    side TEXT NOT NULL, setup TEXT NOT NULL, horizon TEXT NOT NULL, entry REAL, stop REAL,
    tp1 REAL, score REAL, resolved INTEGER NOT NULL DEFAULT 0, result_pct REAL,
    UNIQUE (date, ticker, side, setup)
);
"""


_PG_READY: set[str] = set()

# Kunde der laufenden Anfrage (Server, find_stocks/api). None = kein Kunde gesetzt: auf dem Mac gilt dann 'local',
# auf Postgres bleibt die Einstellung der Verbindung (Tests: options -capp.user_id=local).
import contextvars  # noqa: E402

CURRENT_USER: contextvars.ContextVar[str | None] = contextvars.ContextVar("find_stocks_user", default=None)


def current_user() -> str:
    return CURRENT_USER.get() or "local"


def database_url() -> str | None:
    """Postgres statt SQLite, wenn FIND_STOCKS_DATABASE_URL gesetzt ist (Server; Tests mit --pg)."""
    import os
    url = os.environ.get("FIND_STOCKS_DATABASE_URL", "").strip()
    return url or None


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Verbindung zur Datenbank. Mit FIND_STOCKS_DATABASE_URL Postgres (path wird dann nicht gebraucht),
    sonst die SQLite-Datei im Datenverzeichnis."""
    if (url := database_url()):
        from . import pg
        conn = pg.connect(url)
        if url not in _PG_READY:          # Schema und Kunden-Trennung einmal je Prozess und Datenbank prüfen
            # (je Verbindung kostete das rund 60 ms Katalog-Abfragen, Lasttest Phase I)
            import os
            if os.environ.get("FIND_STOCKS_DB_MIGRATE", "1") != "0":   # Server: web/worker als App-Rolle ohne DDL
                conn.executescript(SCHEMA)
                conn.executescript(FUNDAMENTALS_SCHEMA)
                conn.execute(sql.VERSIONS_SCHEMA)
                _migrate(conn)
                from . import mandanten
                mandanten.apply(conn)
            _PG_READY.add(url)
        if CURRENT_USER.get() is not None:
            conn.set_user(CURRENT_USER.get())
        return conn
    path = path or home_dir() / "find_stocks.db"
    # 30 s statt 5 s warten, wenn gerade geschrieben wird (Tageslauf, News, Stop-Wächter und App greifen parallel zu).
    # Bewusst kein WAL: Mac-Terminal und Docker-Container teilen die Datei über den Bind-Mount.
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.executescript(FUNDAMENTALS_SCHEMA)
    conn.execute(sql.VERSIONS_SCHEMA)
    _migrate(conn)
    return conn


# Spalten, die nach der ersten Version dazugekommen sind: (Tabelle, Spalte, Typ)
_ADDED_COLUMNS = [("backtest_stats", "avg_gross_pct", "REAL"),
                  ("tax_state", "allowance_stock", "REAL NOT NULL DEFAULT 0"),
                  # Quellensteuertopf (nicht angerechnete ausländische Quellensteuer, verfällt am Jahresende)
                  ("tax_state", "qst_pot", "REAL NOT NULL DEFAULT 0")] + [
    ("backtest_stats", c, "REAL") for c in ("alpha_pct", "dsr", "n_min", "avg_win_pct", "avg_loss_pct",
                                            "net_2x_pct", "sharpe", "alpha_div_pct", "t_alpha", "alpha_trades")
] + [
    # "positive Jahre/alle Jahre" als Text (z. B. "7/9"); SQLite nahm das auch in einer REAL-Spalte, Postgres nicht
    ("backtest_stats", "pos_years", "TEXT"),
] + [
    # Vorwärtstest der Signale: Balkendatum, Regeln wie im Backtest, Kosten, überlappende Signale
    ("signal_journal", c, t) for c, t in (
        ("bar_date", "TEXT"), ("k", "REAL"), ("market", "TEXT"), ("position_eur", "REAL"), ("broker", "TEXT"),
        ("net_pct", "REAL"), ("cost_pct", "REAL"), ("exit_reason", "TEXT"), ("exit_date", "TEXT"),
        ("days", "INTEGER"), ("overlap", "INTEGER"))
] + [
    # Marktampel je Profil: 1 = keine neuen Käufe, solange der Index unter seiner 200-Tage-Linie liegt
    ("profiles", "market_light", "INTEGER NOT NULL DEFAULT 0"),
    # Verkaufsziel je Profil (Noahs Wunsch 9. 12. 2026): Vielfaches von R über Einstieg, 0/NULL = aus.
    # Runde 8 (T1, +3 R): je Trade −1,8 Punkte (t −4,6), im Depot nur 2012–2018 besser.
    ("profiles", "sell_target_r", "REAL"),
    # Verwaltetes Papier-Profil (Claude): Tageslauf kauft/verkauft streng nach den Regeln (autopilot.py)
    ("profiles", "autopilot", "INTEGER NOT NULL DEFAULT 0"),
    # Ausstieg je Profil (Noahs Wunsch 21. 12. 2026, Testkunden): beides aus = NULL, Standard bleibt ohne.
    # trail_from_r: Stop ab +x R Buchgewinn nachziehen (Chandelier, Faktor k der Position), auch im Mittel-Horizont.
    #   Runde 8b/8c (T8/A1, ab +2 R): je Trade −1,8 bis −2,0 Punkte (t −4,2 bis −4,5), größter Rückgang kleiner.
    # tp1_r: Teilverkauf der Hälfte bei +x R (Ziel 1), der Rest läuft weiter (Halteband, Stop).
    ("profiles", "trail_from_r", "REAL"),
    ("profiles", "tp1_r", "REAL"),
    # Trailing in ATR (Noahs Wunsch 24. 12. 2026, Runde 8d). NULL = aus. trail_from_r = 0 heißt seitdem: ab Kauf.
    #   trail_k: Abstand des Trailing-Stops, NULL = Faktor der Position (je Aktie kalibriert).
    #   tp_trail_r / tp_trail_k: Trailing-Take-Profit ab +x R mit engerem Abstand (NULL = exits.TP_TRAIL_K).
    ("profiles", "trail_k", "REAL"),
    ("profiles", "tp_trail_r", "REAL"),
    ("profiles", "tp_trail_k", "REAL"),
    # Tag, seit dem der heutige Stop gilt (exits.verpasster_stop); NULL = vor Einführung der Spalte gekauft
    ("positions", "stop_since", "TEXT"),
] + [
    # Trade-Journal: Grund, Gefühl, Notiz, eigene Angabe "nach Plan", Empfehlung der App, erkannte Abweichungen
    ("trades", c, t) for c, t in (
        ("j_grund", "TEXT"), ("j_gefuehl", "TEXT"), ("j_notiz", "TEXT"), ("j_plan", "INTEGER"),
        ("j_empfehlung", "TEXT"), ("j_abweichung", "TEXT"))
]


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, typ in _ADDED_COLUMNS:
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {typ}")
    conn.commit()
    from . import pg, rules
    if not pg.is_pg(conn):
        # Einmalig: Altbestand ETC/Renten-ETF umstellen. Postgres macht das mandanten.apply über alle Kunden
        # (hier sähe die Sitzung ohne Kunden-Nummer keine Zeilen und würde den Lauf zu früh als erledigt merken).
        rules.migrate_instruments(conn)


# ------------------------------------------------------------------ Transaktionen
import contextlib  # noqa: E402
import itertools  # noqa: E402

_SAVEPOINTS = itertools.count(1)
_DEPTH: dict[int, int] = {}   # id(Verbindung) -> offene Klammern (SQLite): innere schreiben nicht fest


@contextlib.contextmanager
def transaction(conn, commit: bool = True):
    """Mehrere Anweisungen als eine Buchung: alles oder nichts, auf SQLite und Postgres.

    Postgres (pg.PgConnection): ohne Klammer gilt jede Anweisung sofort (autocommit), commit()/rollback() sind
    ohne Wirkung. Hier läuft der Block in einer echten Transaktion; in einer äußeren Klammer als Sicherungspunkt.

    SQLite: Der Block läuft hinter einem SAVEPOINT. Schlägt er fehl, wird nur er zurückgerollt, ältere offene
    Änderungen des Aufrufers bleiben. `commit=True`: bei Erfolg festschreiben (wie bisher `conn.commit()` am Ende).
    `commit=False`: offen lassen, der Aufrufer schreibt fest (z. B. sell mit mehreren Kauflosen).
    Innerhalb des Blocks kein conn.commit() aufrufen."""
    if hasattr(conn, "set_user") and hasattr(conn, "_raw"):   # Postgres (auch hinter einer Hülle mit __getattr__)
        conn.__enter__()
        try:
            yield conn
        except BaseException as exc:
            conn.__exit__(type(exc), exc, exc.__traceback__)
            raise
        conn.__exit__(None, None, None)
        return
    name, key = f"fs_tx_{next(_SAVEPOINTS)}", id(conn)
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute(f"SAVEPOINT {name}")
    _DEPTH[key] = _DEPTH.get(key, 0) + 1
    try:
        try:
            yield conn
        except BaseException:
            if conn.in_transaction:
                conn.execute(f"ROLLBACK TO SAVEPOINT {name}")
                conn.execute(f"RELEASE SAVEPOINT {name}")
            raise
        if conn.in_transaction:
            conn.execute(f"RELEASE SAVEPOINT {name}")
            if commit and _DEPTH[key] == 1:
                conn.commit()
    finally:
        _DEPTH[key] -= 1
        if not _DEPTH[key]:
            del _DEPTH[key]
