"""E-Mails verschicken (Anmelde-Link, „neues Gerät angemeldet“).

Ohne Einstellung landet jede Mail nur in `<FIND_STOCKS_HOME>/outbox.log` (Mac, Tests): Es geht nichts raus.
Auf dem Server per SMTP mit STARTTLS über Umgebungsvariablen:
  FIND_STOCKS_SMTP_HOST, FIND_STOCKS_SMTP_PORT (587), FIND_STOCKS_SMTP_USER, FIND_STOCKS_SMTP_PASSWORD,
  FIND_STOCKS_MAIL_FROM (Absender, z. B. "find-stocks <login@…>").
Welcher Mail-Dienst das wird, ist noch offen (nichts gebucht).
"""
from __future__ import annotations

import os
import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage

from .config import home_dir

SENT: list[EmailMessage] = []   # für Tests: zuletzt verschickte Mails (nur im Log-Modus)


def _message(to: str, subject: str, text: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = os.environ.get("FIND_STOCKS_MAIL_FROM", "find-stocks <noreply@localhost>")
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    return msg


def send(to: str, subject: str, text: str) -> None:
    msg = _message(to, subject, text)
    host = os.environ.get("FIND_STOCKS_SMTP_HOST")
    if not host:
        SENT.append(msg)
        del SENT[:-50]
        with open(home_dir() / "outbox.log", "a", encoding="utf-8") as f:
            # Klartext statt MIME (quoted-printable würde Links mit =3D zerlegen)
            f.write(f"--- {datetime.now(timezone.utc).isoformat()}\nTo: {to}\nSubject: {subject}\n\n{text}\n")
        return
    port = int(os.environ.get("FIND_STOCKS_SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=20) as s:
        s.starttls(context=ssl.create_default_context())
        if os.environ.get("FIND_STOCKS_SMTP_USER"):
            s.login(os.environ["FIND_STOCKS_SMTP_USER"], os.environ.get("FIND_STOCKS_SMTP_PASSWORD", ""))
        s.send_message(msg)
