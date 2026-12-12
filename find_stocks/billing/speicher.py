"""SQLite-Tabellen der Bezahlung. Später (Mehrbenutzer, Postgres) mit Kunden-Nummer; heute lokal."""
from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS billing_creator (
    code TEXT PRIMARY KEY,              -- was der Kunde tippt, groß geschrieben (z. B. LENA15)
    creator TEXT NOT NULL,              -- Kurzname, steht auch in Stripe-Metadaten
    satz REAL NOT NULL,                 -- Provisionssatz, z. B. 0.25
    promo_jahr TEXT, promo_monat TEXT,  -- Stripe-IDs der Aktionscodes (promo_...)
    vertrag TEXT,                       -- Datum des Vertrags
    aktiv INTEGER NOT NULL DEFAULT 1,
    angelegt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS billing_events (
    id TEXT PRIMARY KEY,                -- Stripe-Ereignis-ID; doppelt zugestellte Ereignisse werden übersprungen
    typ TEXT NOT NULL, erhalten TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS billing_abos (
    abo TEXT PRIMARY KEY, kunde TEXT NOT NULL, status TEXT NOT NULL,
    preis TEXT, laufzeit_ende TEXT, kuendigung_zum_ende INTEGER NOT NULL DEFAULT 0,
    creator TEXT, geaendert TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS billing_provisionen (
    rechnung TEXT PRIMARY KEY,          -- Stripe-Rechnungsnummer: nie doppelt auszahlen
    creator TEXT NOT NULL, monat TEXT NOT NULL, netto INTEGER NOT NULL, provision INTEGER NOT NULL,
    erstellt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS billing_gruender (
    sitzung TEXT PRIMARY KEY,           -- Stripe-Checkout-Sitzung des Vorverkaufs
    kunde TEXT, email TEXT, betrag INTEGER NOT NULL, bezahlt TEXT NOT NULL,
    eingeladen TEXT, erstattet TEXT
);
CREATE TABLE IF NOT EXISTS billing_empfehlungen (
    rechnung TEXT PRIMARY KEY, werber TEXT NOT NULL, geworbener TEXT NOT NULL,
    guthaben INTEGER NOT NULL, jahr INTEGER NOT NULL, erstellt TEXT NOT NULL
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
