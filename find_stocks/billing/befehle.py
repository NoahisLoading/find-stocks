"""Befehlszeile: find-stocks bezahlung … (Stripe im Testmodus)."""
from __future__ import annotations

from datetime import datetime, timezone

from rich.console import Console
from rich.table import Table

from . import katalog as k
from .angebot import berechne, normalisiere_code
from .speicher import ensure_schema

console = Console()


def parser(sub) -> None:
    bz = sub.add_parser("bezahlung", help="Bezahlung mit Stripe vorbereiten (Testmodus, kein echtes Konto)")
    bs = bz.add_subparsers(dest="aktion", required=True)
    bs.add_parser("preise", help="Preise und Rabatte aus dem Katalog mit Endpreisen und Untergrenze anzeigen")
    e = bs.add_parser("einrichten", help="Produkte, Preise, Gutscheine in Stripe anlegen (ohne --ausfuehren: Vorschau)")
    e.add_argument("--ausfuehren", action="store_true")
    c = bs.add_parser("creator", help="Creator-Code anlegen (zwei Stripe-Aktionscodes, Eintrag in der App)")
    c.add_argument("name")
    c.add_argument("code")
    c.add_argument("--satz", type=float, default=k.PROVISION_STANDARDSATZ)
    c.add_argument("--vertrag", help="Datum des Vertrags")
    v = bs.add_parser("vorverkauf-link", help="Zahlungslink für den Gründer-Vorverkauf anlegen")
    v.add_argument("--erfolg-url", required=True)
    v.add_argument("--stueck", type=int, default=100)
    g = bs.add_parser("gratis-abo", help="Kooperations-Abo für einen Creator (Probezeit, endet von selbst)")
    g.add_argument("email")
    g.add_argument("creator")
    g.add_argument("--monate", type=int, default=12)
    p = bs.add_parser("provision", help="Creator-Provisionen und Empfehlungs-Guthaben ausrechnen")
    p.add_argument("--speichern", action="store_true", help="als ausgezahlt merken und Empfehlungs-Guthaben buchen")
    p.add_argument("--csv", help="Auszahlungsliste als CSV schreiben")


def _stripe():
    from .stripe_api import Stripe
    s = Stripe()
    console.print(f"[dim]Stripe {'LIVE' if s.live else 'Testmodus'}[/dim]")
    return s


def ausfuehren(args, conn) -> None:
    ensure_schema(conn)
    if args.aktion == "preise":
        t = Table(title="Preise (brutto, inkl. USt)")
        for col in ("Preis", "Betrag", "Studenten", "Aktion", "Creator"):
            t.add_column(col)
        for p in k.PREISE:
            if p.intervall is None or p.nur_einladung:
                t.add_row(p.lookup_key, k.euro(p.betrag), "–", "–", "–")
                continue
            zellen = []
            for r in ("studenten", "aktion", "creator"):
                g = k.gutschein(k.RABATTE[r].gutschein[p.intervall])
                zellen.append(k.euro(k.rabattiert(p.betrag, g.prozent)) if g.passt(p) else "–")
            t.add_row(p.lookup_key, k.euro(p.betrag), *zellen)
        console.print(t)
        fehler = k.pruefe_untergrenzen()
        console.print("[green]Untergrenze eingehalten[/green]" if not fehler else "[red]" + "\n".join(fehler) + "[/red]")
        return
    if args.aktion == "einrichten":
        from .einrichtung import ausfuehren as tun, plan
        pl = plan(_stripe())
        for s in pl.schritte:
            farbe = "red" if s.fehler else ("yellow" if s.tun else "dim")
            console.print(f"[{farbe}]{s.text}[/{farbe}]")
        if args.ausfuehren:
            erledigt = tun(pl)
            console.print(f"[green]{len(erledigt)} Änderungen ausgeführt.[/green]")
        elif pl.aenderungen:
            console.print("Vorschau. Mit --ausfuehren anlegen.")
        return
    if args.aktion == "creator":
        from .checkout import creator_anlegen
        code = normalisiere_code(args.code)
        ids = creator_anlegen(_stripe(), code, args.name, args.satz)
        conn.execute("INSERT OR REPLACE INTO billing_creator VALUES (?,?,?,?,?,?,1,?)",
                     (code, args.name, args.satz, ids[k.JAHR], ids[k.MONAT], args.vertrag,
                      datetime.now(timezone.utc).date().isoformat()))
        conn.commit()
        a = berechne(conn, "plus", k.JAHR, code=code)
        console.print(f"Code {code} für {args.name} angelegt: Plus im Jahr {a.endbetrag_text}, Provision "
                      f"{args.satz:.0%}.")
        return
    if args.aktion == "vorverkauf-link":
        from .checkout import vorverkauf_link
        link = vorverkauf_link(_stripe(), args.erfolg_url, args.stueck)
        console.print(f"Vorverkaufs-Link: {link.get('url')}")
        return
    if args.aktion == "gratis-abo":
        from .checkout import kooperations_abo
        abo = kooperations_abo(_stripe(), args.email, args.creator, args.monate)
        console.print(f"Kooperations-Abo {abo.get('id')} angelegt, Status {abo.get('status')}.")
        return
    if args.aktion == "provision":
        from .provision import csv_text, lauf
        r = lauf(conn, _stripe(), speichern=args.speichern)
        for creator, s in r["summen"].items():
            console.print(f"{creator}: {k.euro(s)} auszahlen")
        for creator, s in r["vortrag"].items():
            console.print(f"[dim]{creator}: {k.euro(s)} unter {k.euro(k.PROVISION_MINDESTAUSZAHLUNG)}, wird vorgetragen[/dim]")
        for rid, w, g, cent in r["empfehlungen"]:
            console.print(f"Empfehlung: {w} bekommt {k.euro(cent)} Guthaben (geworben {g})")
        if args.csv:
            with open(args.csv, "w", encoding="utf-8") as fh:
                fh.write(csv_text(r["posten"]))
            console.print(f"CSV: {args.csv}")
        if not args.speichern:
            console.print("Vorschau. Mit --speichern als ausgezahlt merken und Guthaben buchen.")
