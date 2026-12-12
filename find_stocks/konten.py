"""Konten, Anmelde-Links, Sitzungen und Passkeys (Mehrbenutzer-Umbau, Phase D; docs/mehrbenutzer-umbau.md).

Kein Passwort. Anmeldung per Link aus der E-Mail (15 Minuten, einmal benutzbar) oder per Passkey.
Gespeichert wird nie ein Geheimnis selbst, nur sein SHA-256: Wer die Datenbank liest, kann sich damit nicht
anmelden. Die Tabellen hier haben keine Spalte `profile` und sind deshalb nicht kundengetrennt: Sie werden
gelesen, bevor klar ist, wer anfragt. Jede Abfrage filtert selbst nach Hash oder Kunden-Nummer. Die Spalte heißt `account_id`, nicht `user_id`:
`user_id` ist auf dem Server für die Kunden-Trennung (mandanten.py, pg.py) reserviert.

Zeitstempel sind ISO-Text in UTC (gleiche Länge, also als Text vergleichbar), auf SQLite und Postgres gleich.
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from . import sql

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, created TEXT NOT NULL,
    plan TEXT NOT NULL DEFAULT 'free', plan_until TEXT, stripe_customer TEXT, deleted TEXT
);
CREATE TABLE IF NOT EXISTS login_links (
    token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, ip TEXT, created TEXT NOT NULL,
    expires TEXT NOT NULL, used TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    id_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL, csrf TEXT NOT NULL, created TEXT NOT NULL,
    last_seen TEXT NOT NULL, user_agent TEXT
);
CREATE TABLE IF NOT EXISTS passkeys (
    id TEXT PRIMARY KEY, account_id TEXT NOT NULL, public_key TEXT NOT NULL, sign_count INTEGER NOT NULL,
    name TEXT, created TEXT NOT NULL, last_used TEXT
);
CREATE TABLE IF NOT EXISTS auth_challenges (
    id_hash TEXT PRIMARY KEY, challenge TEXT NOT NULL, account_id TEXT, expires TEXT NOT NULL
);
"""

LINK_MINUTES = 15
LINKS_PER_EMAIL_HOUR = 5
LINKS_PER_IP_HOUR = 20
SESSION_DAYS = 30            # gleitend: jede Nutzung verlängert
SEEN_REFRESH_MINUTES = 5     # last_seen höchstens so oft schreiben
CHALLENGE_MINUTES = 5

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s]{2,63}$")


class Zuviel(Exception):
    """Zu viele Anmelde-Links in der letzten Stunde."""


_READY: set = set()   # Postgres-Adressen, auf denen die Tabellen schon geprüft sind (Lasttest Phase I: 3 ms je Anfrage)


def ensure(conn) -> None:
    url = getattr(conn, "dsn", None)
    if url in _READY:
        return
    if not {"users", "sessions", "auth_challenges"} <= set(sql.tables(conn)):
        conn.executescript(SCHEMA)
    if url:
        _READY.add(url)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def normalize_email(email: str) -> str | None:
    e = (email or "").strip().lower()
    return e if len(e) <= 254 and _EMAIL.match(e) else None


# ---------- Konten ----------

def user_by_email(conn, email: str):
    return conn.execute("SELECT * FROM users WHERE email=? AND deleted IS NULL", (email,)).fetchone()


def user_by_id(conn, account_id: str):
    return conn.execute("SELECT * FROM users WHERE id=? AND deleted IS NULL", (account_id,)).fetchone()


def get_or_create_user(conn, email: str) -> tuple[str, bool]:
    """(Kunden-Nummer, neu angelegt?)."""
    row = user_by_email(conn, email)
    if row:
        return row["id"], False
    gone = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    if gone:   # Löschantrag läuft noch (30 Tage): neue Anmeldung hebt ihn auf (datenschutz.py)
        with conn:
            conn.execute("UPDATE users SET deleted=NULL WHERE id=?", (gone["id"],))
        return gone["id"], False
    uid = uuid.uuid4().hex
    with conn:
        conn.execute("INSERT INTO users (id, email, created) VALUES (?, ?, ?)", (uid, email, _iso(_now())))
    return uid, True


# ---------- Anmelde-Link ----------

def create_login_link(conn, email: str, ip: str | None = None) -> str:
    """Neuer Einmal-Code für die Adresse. Wirft Zuviel bei mehr als 5 je Adresse oder 20 je IP und Stunde."""
    now = _now()
    hour_ago = _iso(now - timedelta(hours=1))
    n_mail = conn.execute("SELECT COUNT(*) FROM login_links WHERE email=? AND created>?", (email, hour_ago)).fetchone()[0]
    n_ip = conn.execute("SELECT COUNT(*) FROM login_links WHERE ip=? AND created>?", (ip, hour_ago)).fetchone()[0] if ip else 0
    if n_mail >= LINKS_PER_EMAIL_HOUR or n_ip >= LINKS_PER_IP_HOUR:
        raise Zuviel()
    token = secrets.token_urlsafe(32)
    with conn:
        conn.execute("DELETE FROM login_links WHERE created<?", (_iso(now - timedelta(days=1)),))
        conn.execute("INSERT INTO login_links (token_hash, email, ip, created, expires) VALUES (?, ?, ?, ?, ?)",
                     (_hash(token), email, ip, _iso(now), _iso(now + timedelta(minutes=LINK_MINUTES))))
    return token


def use_login_link(conn, token: str) -> str | None:
    """Löst den Code ein (nur einmal, nur 15 Minuten) und gibt die E-Mail-Adresse zurück, sonst None."""
    now = _iso(_now())
    with conn:
        # Die Bedingung `used IS NULL` im UPDATE macht das Einlösen atomar: zwei gleichzeitige Klicks,
        # nur einer bekommt die Zeile.
        cur = conn.execute("UPDATE login_links SET used=? WHERE token_hash=? AND used IS NULL AND expires>?",
                           (now, _hash(token or ""), now))
        if cur.rowcount != 1:
            return None
        row = conn.execute("SELECT email FROM login_links WHERE token_hash=?", (_hash(token),)).fetchone()
    return row["email"] if row else None


# ---------- Sitzungen ----------

def create_session(conn, account_id: str, user_agent: str | None = None) -> tuple[str, str]:
    """Neue Sitzung. Gibt (Sitzungs-Geheimnis fürs Cookie, CSRF-Token) zurück."""
    sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    now = _iso(_now())
    with conn:
        conn.execute("INSERT INTO sessions (id_hash, account_id, csrf, created, last_seen, user_agent) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (_hash(sid), account_id, csrf, now, now, (user_agent or "")[:200]))
    return sid, csrf


def session_user(conn, sid: str | None):
    """Sitzung zum Cookie, wenn gültig: Zeile mit account_id und csrf. Verlängert die Sitzung (gleitend)."""
    if not sid:
        return None
    now = _now()
    row = conn.execute("SELECT s.id_hash, s.account_id, s.csrf, s.last_seen FROM sessions s JOIN users u ON u.id=s.account_id "
                       "WHERE s.id_hash=? AND u.deleted IS NULL", (_hash(sid),)).fetchone()
    if not row:
        return None
    if row["last_seen"] < _iso(now - timedelta(days=SESSION_DAYS)):
        with conn:
            conn.execute("DELETE FROM sessions WHERE id_hash=?", (row["id_hash"],))
        return None
    if row["last_seen"] < _iso(now - timedelta(minutes=SEEN_REFRESH_MINUTES)):
        with conn:
            conn.execute("UPDATE sessions SET last_seen=? WHERE id_hash=?", (_iso(now), row["id_hash"]))
    return row


def end_session(conn, sid: str | None) -> None:
    if sid:
        with conn:
            conn.execute("DELETE FROM sessions WHERE id_hash=?", (_hash(sid),))


def end_all_sessions(conn, account_id: str) -> int:
    with conn:
        return conn.execute("DELETE FROM sessions WHERE account_id=?", (account_id,)).rowcount


def list_sessions(conn, account_id: str, current_sid: str | None = None) -> list[dict]:
    cur = _hash(current_sid) if current_sid else None
    rows = conn.execute("SELECT id_hash, created, last_seen, user_agent FROM sessions WHERE account_id=? "
                        "ORDER BY last_seen DESC", (account_id,)).fetchall()
    # Nach außen nur ein Kürzel des Hashes: reicht zum Abmelden einzelner Geräte, öffnet keine Sitzung.
    return [{"id": r["id_hash"][:16], "created": r["created"], "last_seen": r["last_seen"],
             "user_agent": r["user_agent"], "current": r["id_hash"] == cur} for r in rows]


def end_session_by_short_id(conn, account_id: str, short_id: str) -> bool:
    if not re.fullmatch(r"[0-9a-f]{16}", short_id or ""):
        return False
    with conn:
        return conn.execute("DELETE FROM sessions WHERE account_id=? AND substr(id_hash, 1, 16)=?",
                            (account_id, short_id)).rowcount > 0


def has_other_logins(conn, account_id: str) -> bool:
    """Gibt es schon eine Sitzung oder einen Passkey? Dann ist eine neue Anmeldung ein „neues Gerät“."""
    return bool(conn.execute("SELECT 1 FROM sessions WHERE account_id=? UNION ALL SELECT 1 FROM passkeys WHERE account_id=?",
                             (account_id, account_id)).fetchone())


# ---------- Passkey-Hilfen (Challenge-Speicher, Schlüssel) ----------

def store_challenge(conn, challenge: bytes, account_id: str | None = None) -> str:
    flow = secrets.token_urlsafe(24)
    now = _now()
    with conn:
        conn.execute("DELETE FROM auth_challenges WHERE expires<?", (_iso(now),))
        conn.execute("INSERT INTO auth_challenges (id_hash, challenge, account_id, expires) VALUES (?, ?, ?, ?)",
                     (_hash(flow), b64(challenge), account_id, _iso(now + timedelta(minutes=CHALLENGE_MINUTES))))
    return flow


def take_challenge(conn, flow: str, account_id: str | None = None) -> bytes | None:
    """Holt die Challenge genau einmal (danach gelöscht). Bei Registrierung muss der Kunde passen."""
    now = _iso(_now())
    with conn:
        row = conn.execute("SELECT challenge, account_id FROM auth_challenges WHERE id_hash=? AND expires>?",
                           (_hash(flow or ""), now)).fetchone()
        conn.execute("DELETE FROM auth_challenges WHERE id_hash=?", (_hash(flow or ""),))
    if not row or row["account_id"] != account_id:
        return None
    return unb64(row["challenge"])


def add_passkey(conn, account_id: str, cred_id: bytes, public_key: bytes, sign_count: int, name: str | None) -> None:
    with conn:
        conn.execute("INSERT INTO passkeys (id, account_id, public_key, sign_count, name, created) VALUES (?, ?, ?, ?, ?, ?)",
                     (b64(cred_id), account_id, b64(public_key), sign_count, (name or "Passkey")[:60], _iso(_now())))


def passkey(conn, cred_id: str):
    return conn.execute("SELECT * FROM passkeys WHERE id=?", (cred_id,)).fetchone()


def passkeys_of(conn, account_id: str) -> list:
    return conn.execute("SELECT id, name, created, last_used FROM passkeys WHERE account_id=? ORDER BY created",
                        (account_id,)).fetchall()


def touch_passkey(conn, cred_id: str, sign_count: int) -> None:
    with conn:
        conn.execute("UPDATE passkeys SET sign_count=?, last_used=? WHERE id=?", (sign_count, _iso(_now()), cred_id))


def delete_passkey(conn, account_id: str, cred_id: str) -> bool:
    with conn:
        return conn.execute("DELETE FROM passkeys WHERE account_id=? AND id=?", (account_id, cred_id)).rowcount > 0
