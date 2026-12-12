"""Bezahlung mit Stripe: alles ohne echtes Konto und ohne Netz (Stripe wird durch eine Attrappe ersetzt)."""
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qsl

import pytest

from find_stocks import db
from find_stocks.billing import angebot, checkout, einrichtung, katalog as k, provision, webhook
from find_stocks.billing.speicher import ensure_schema
from find_stocks.billing.stripe_api import Stripe, StripeFehler, form


# ------------------------------------------------------------------ Attrappe für die Stripe-Schnittstelle

class Antwort:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class FakeStripe:
    """Merkt sich Produkte, Preise, Gutscheine wie Stripe und protokolliert jede Anfrage."""

    def __init__(self):
        self.produkte, self.preise, self.coupons, self.promos = {}, {}, {}, {}
        self.anfragen = []
        self.n = 0

    def _id(self, p):
        self.n += 1
        return f"{p}_{self.n}"

    def request(self, methode, url, data=None, params=None, headers=None, timeout=None):
        pfad = url.split("/v1", 1)[1]
        felder = dict(data or params or [])
        self.anfragen.append((methode, pfad, felder, headers))
        assert headers["Authorization"].startswith("Bearer sk_test_")
        if methode == "POST":
            assert headers.get("Idempotency-Key")
        teile = pfad.strip("/").split("/")
        if teile[0] == "products":
            if methode == "GET":
                p = self.produkte.get(teile[1])
                return Antwort(200, p) if p else Antwort(404, {"error": {"message": "No such product"}})
            pid = teile[1] if len(teile) > 1 else felder["id"]
            self.produkte[pid] = {**self.produkte.get(pid, {}), "id": pid, "active": True,
                                  "name": felder.get("name"), "description": felder.get("description")}
            return Antwort(200, self.produkte[pid])
        if teile[0] == "prices":
            if methode == "GET" and len(teile) == 1:
                lk = felder["lookup_keys[0]"]
                return Antwort(200, {"data": [p for p in self.preise.values() if p["lookup_key"] == lk and p["active"]]})
            if len(teile) == 2:   # archivieren
                self.preise[teile[1]]["active"] = felder.get("active") != "false"
                return Antwort(200, self.preise[teile[1]])
            pid = self._id("price")
            if felder.get("transfer_lookup_key") == "true":
                for p in self.preise.values():
                    if p["lookup_key"] == felder["lookup_key"]:
                        p["lookup_key"] = None
            self.preise[pid] = {"id": pid, "active": True, "lookup_key": felder["lookup_key"], "product": felder["product"],
                                "unit_amount": int(felder["unit_amount"]), "currency": felder["currency"],
                                "tax_behavior": felder["tax_behavior"],
                                "recurring": {"interval": felder["recurring[interval]"]} if "recurring[interval]" in felder else None}
            return Antwort(200, self.preise[pid])
        if teile[0] == "coupons":
            if methode == "GET":
                c = self.coupons.get(teile[1])
                return Antwort(200, c) if c else Antwort(404, {"error": {"message": "No such coupon"}})
            c = {"id": felder["id"], "percent_off": float(felder["percent_off"]), "duration": felder["duration"],
                 "duration_in_months": int(felder["duration_in_months"]) if "duration_in_months" in felder else None}
            self.coupons[c["id"]] = c
            return Antwort(200, c)
        if teile[0] == "promotion_codes":
            pid = self._id("promo")
            self.promos[pid] = felder
            return Antwort(200, {"id": pid, "code": felder["code"]})
        if teile[0] == "checkout":
            return Antwort(200, {"id": "cs_test_1", "url": "https://checkout.stripe.com/c/pay/cs_test_1", **felder})
        if teile[0] == "payment_links":
            return Antwort(200, {"id": "plink_1", "url": "https://buy.stripe.com/test_1"})
        return Antwort(404, {"error": {"message": f"unbekannt {pfad}"}})


@pytest.fixture
def fake():
    return FakeStripe()


@pytest.fixture
def stripe(fake):
    return Stripe("sk_test_abc", session=fake)


# ------------------------------------------------------------------ Katalog und Angebot

def test_katalog_preise_und_untergrenze():
    assert k.preis("plus_monat").betrag == 499 and k.preis("plus_jahr").betrag == 4900
    assert k.preis("gruender_vorverkauf").betrag == 2900 and k.preis("plus_gruender_jahr").betrag == 3900
    assert k.pruefe_untergrenzen() == []
    assert k.rabattiert(4900, 20) == 3920 and k.rabattiert(499, 20) == 399 and k.rabattiert(4900, 15) == 4165


def test_untergrenze_schlaegt_an(monkeypatch):
    zu_viel = tuple(k.Gutschein(g.id, g.name, 40, g.dauer, g.monate, g.intervall) for g in k.GUTSCHEINE)
    monkeypatch.setattr(k, "GUTSCHEINE", zu_viel)
    assert any("studi20" in f for f in k.pruefe_untergrenzen())


def test_angebot_rabatte(conn):
    assert angebot.berechne(conn, "plus", "jahr").endbetrag == 4900
    s = angebot.berechne(conn, "plus", "monat", student=True)
    assert s.endbetrag == 399 and s.gutschein == "studi20"
    a = angebot.berechne(conn, "plus", "jahr", aktion=True)
    assert a.gutschein == "aktion20_j" and a.endbetrag == 3920 and "ersten Jahr" in a.hinweis
    assert angebot.berechne(conn, "plus", "monat", aktion=True).gutschein == "aktion20_m"
    e = angebot.berechne(conn, "plus", "jahr", geworben=True)
    assert e.probetage == 30 and e.endbetrag == 4900


def test_angebot_nur_ein_rabatt_und_gruender(conn):
    with pytest.raises(angebot.AngebotFehler, match="Nur ein Rabatt"):
        angebot.berechne(conn, "plus", "jahr", student=True, aktion=True)
    g = angebot.berechne(conn, "plus", "jahr", gruender=True)
    assert g.preis == "plus_gruender_jahr" and g.probetage == 365 and g.gutschein is None
    with pytest.raises(angebot.AngebotFehler, match="nur für Plus im Jahresabo"):
        angebot.berechne(conn, "plus", "monat", gruender=True)
    with pytest.raises(angebot.AngebotFehler):
        angebot.berechne(conn, "plus", "jahr", code="x y")


def test_creator_code(conn):
    ensure_schema(conn)
    with pytest.raises(angebot.AngebotFehler, match="gibt es nicht"):
        angebot.berechne(conn, "plus", "jahr", code="LENA15")
    conn.execute("INSERT INTO billing_creator VALUES ('LENA15','lena',0.25,'promo_j','promo_m',NULL,1,'2026-12-12')")
    j = angebot.berechne(conn, "plus", "jahr", code="lena15")
    assert (j.promo, j.creator, j.endbetrag, j.gutschein) == ("promo_j", "lena", 4165, None)
    assert angebot.berechne(conn, "plus", "monat", code="LENA15").promo == "promo_m"
    with pytest.raises(angebot.AngebotFehler, match="ersten Abo"):
        angebot.berechne(conn, "plus", "jahr", code="LENA15", erstkunde=False)


# ------------------------------------------------------------------ Stripe-Client

def test_client_lehnt_live_und_fehlenden_schluessel_ab(home, monkeypatch):
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    with pytest.raises(StripeFehler, match="Kein Stripe-Schlüssel"):
        Stripe()
    with pytest.raises(StripeFehler, match="Live-Schlüssel abgelehnt"):
        Stripe("sk_live_xyz")
    with pytest.raises(StripeFehler, match="kein geheimer"):
        Stripe("pk_test_xyz")
    (home / "stripe_secret_key").write_text("sk_test_datei\n")
    assert Stripe().key == "sk_test_datei"


def test_formular_verschachtelt():
    f = form({"a": {"b": [{"c": 1}], "d": True}, "e": ["x"], "n": None})
    assert f == [("a[b][0][c]", "1"), ("a[d]", "true"), ("e[0]", "x")]


def test_fehler_von_stripe(stripe):
    with pytest.raises(StripeFehler) as exc:
        stripe.get("/unbekannt")
    assert exc.value.status == 404


# ------------------------------------------------------------------ Einrichtung

def test_einrichtung_legt_an_und_ist_wiederholbar(stripe, fake):
    pl = einrichtung.plan(stripe)
    assert not pl.fehler
    assert len(pl.aenderungen) == len(k.PRODUKTE) + len(k.PREISE) + len(k.GUTSCHEINE)
    einrichtung.ausfuehren(pl)
    assert {p["lookup_key"] for p in fake.preise.values()} == {p.lookup_key for p in k.PREISE}
    assert all(p["tax_behavior"] == "inclusive" for p in fake.preise.values())
    assert fake.coupons["creator15_m"]["duration_in_months"] == 12 and fake.coupons["creator15_j"]["duration"] == "once"
    assert einrichtung.plan(stripe).aenderungen == []   # zweiter Lauf ändert nichts


def test_einrichtung_preisaenderung_ersetzt_preis(stripe, fake, monkeypatch):
    einrichtung.ausfuehren(einrichtung.plan(stripe))
    neu = tuple(k.Preis(p.lookup_key, p.produkt, 599 if p.lookup_key == "plus_monat" else p.betrag, p.intervall,
                        p.nur_einladung) for p in k.PREISE)
    monkeypatch.setattr(k, "PREISE", neu)
    pl = einrichtung.plan(stripe)
    assert [s.text for s in pl.aenderungen] == ["Preis plus_monat ersetzen: 4,99 € → 5,99 € (laufende Abos behalten den alten Preis)"]
    einrichtung.ausfuehren(pl)
    aktiv = [p for p in fake.preise.values() if p["active"] and p["lookup_key"] == "plus_monat"]
    assert len(aktiv) == 1 and aktiv[0]["unit_amount"] == 599


def test_einrichtung_geaenderter_gutschein_ist_fehler(stripe, fake):
    einrichtung.ausfuehren(einrichtung.plan(stripe))
    fake.coupons["studi20"]["percent_off"] = 30.0
    pl = einrichtung.plan(stripe)
    assert any("studi20" in f for f in pl.fehler)
    with pytest.raises(StripeFehler, match="Nicht ausgeführt"):
        einrichtung.ausfuehren(pl)


# ------------------------------------------------------------------ Bezahlseite

def test_checkout_parameter(conn, stripe, fake):
    einrichtung.ausfuehren(einrichtung.plan(stripe))
    ensure_schema(conn)
    conn.execute("INSERT INTO billing_creator VALUES ('LENA15','lena',0.25,'promo_j','promo_m',NULL,1,'2026-12-12')")
    a = angebot.berechne(conn, "plus", "jahr", code="LENA15")
    s = checkout.sitzung(stripe, a, erfolg_url="https://app/ok", abbruch_url="https://app/x", kunden_ref="u1",
                         email="kunde@example.org")
    assert s["url"].startswith("https://checkout.stripe.com/")
    _, pfad, felder, _ = fake.anfragen[-1]
    assert pfad == "/checkout/sessions"
    assert felder["mode"] == "subscription" and felder["locale"] == "de"
    assert felder["discounts[0][promotion_code]"] == "promo_j"
    assert felder["subscription_data[metadata][creator]"] == "lena"
    assert felder["consent_collection[terms_of_service]"] == "required"
    assert fake.preise[felder["line_items[0][price]"]]["lookup_key"] == "plus_jahr"

    g = checkout.sitzung_params(angebot.berechne(conn, "plus", "jahr", gruender=True), "price_x",
                                erfolg_url="o", abbruch_url="a", kunden_ref="u2")
    assert g["subscription_data"]["trial_period_days"] == 365
    assert g["subscription_data"]["trial_settings"]["end_behavior"]["missing_payment_method"] == "cancel"
    assert "discounts" not in g


def test_preis_fehlt_in_stripe(stripe):
    checkout._PREIS_IDS.clear()
    with pytest.raises(StripeFehler, match="einrichten"):
        checkout.preis_id(stripe, "plus_jahr")


def test_creator_anlegen_nutzt_neue_promotion_form(stripe, fake):
    ids = checkout.creator_anlegen(stripe, "LENA15", "lena")
    assert set(ids) == {"jahr", "monat"}
    felder = list(fake.promos.values())
    assert {f["code"] for f in felder} == {"LENA15-J", "LENA15-M"}
    assert all(f["promotion[type]"] == "coupon" and f["restrictions[first_time_transaction]"] == "true" for f in felder)
    assert {f["promotion[coupon]"] for f in felder} == {"creator15_j", "creator15_m"}


# ------------------------------------------------------------------ Webhooks

def _signiert(ereignis, secret="whsec_test", zeit=None):
    body = json.dumps(ereignis).encode()
    t = int(zeit or time.time())
    return body, f"t={t},v1={webhook.signatur(body, secret, t)}"


def _abo_ereignis(eid="evt_1", typ="customer.subscription.created", status="active"):
    return {"id": eid, "type": typ, "data": {"object": {
        "id": "sub_1", "customer": "cus_1", "status": status, "cancel_at_period_end": False,
        "metadata": {"creator": "lena"},
        "items": {"data": [{"price": {"lookup_key": "plus_jahr"}, "current_period_end": 1800000000}]}}}}


def test_webhook_signatur():
    body, kopf = _signiert({"id": "evt"})
    assert webhook.pruefe(body, kopf, "whsec_test")["id"] == "evt"
    with pytest.raises(webhook.SignaturFehler, match="stimmt nicht"):
        webhook.pruefe(body, kopf, "whsec_anders")
    with pytest.raises(webhook.SignaturFehler, match="stimmt nicht"):
        webhook.pruefe(body + b" ", kopf, "whsec_test")
    alt_body, alt_kopf = _signiert({"id": "evt"}, zeit=time.time() - 600)
    with pytest.raises(webhook.SignaturFehler, match="zu alt"):
        webhook.pruefe(alt_body, alt_kopf, "whsec_test")
    with pytest.raises(webhook.SignaturFehler):
        webhook.pruefe(body, None, "whsec_test")


def test_webhook_abo_und_doppelt(conn):
    r = webhook.verarbeite(conn, _abo_ereignis())
    assert r["status"] == "active" and webhook.abo_aktiv(conn, "cus_1")
    assert webhook.verarbeite(conn, _abo_ereignis())["doppelt"] is True
    webhook.verarbeite(conn, _abo_ereignis("evt_2", "customer.subscription.deleted"))
    assert not webhook.abo_aktiv(conn, "cus_1")
    assert conn.execute("SELECT creator FROM billing_abos").fetchone()[0] == "lena"


def test_webhook_vorverkauf(conn):
    ev = {"id": "evt_v", "type": "checkout.session.completed", "data": {"object": {
        "id": "cs_1", "mode": "payment", "payment_status": "paid", "payment_link": "plink_1", "metadata": {},
        "customer": "cus_9", "customer_details": {"email": "g@example.org"}, "amount_total": 2900}}}
    assert webhook.verarbeite(conn, ev)["gruender"] == 1


def test_webhook_endpunkt(home, monkeypatch):
    from find_stocks.web import server
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def post(body, kopf):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/billing/webhook", data=body, method="POST",
                                     headers={"Content-Type": "application/json; charset=utf-8", "Stripe-Signature": kopf})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        body, kopf = _signiert(_abo_ereignis())
        assert post(body, kopf) == (200, {"ok": True, "typ": "customer.subscription.created", "abo": "sub_1",
                                          "status": "active"})
        assert post(body, kopf.replace("v1=", "v1=0"))[0] == 400
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/billing/angebot?intervall=monat&student=1") as r:
            a = json.loads(r.read())
        assert a["endbetrag"] == 399 and a["endbetrag_text"] == "3,99 €"
        monkeypatch.delenv("STRIPE_WEBHOOK_SECRET")
        assert post(body, kopf)[0] == 404   # ohne Geheimnis gibt es den Endpunkt nicht
    finally:
        httpd.shutdown()


# ------------------------------------------------------------------ Provision und Empfehlung

JETZT = datetime(2027, 6, 3, tzinfo=timezone.utc)


def _r(rid, creator="lena", tage=30, netto=4165, start_tage=40, **kw):
    return provision.Rechnung(rid, kw.pop("kunde", "cus_" + rid), creator, kw.pop("geworben_von", None),
                              JETZT - timedelta(days=tage), JETZT - timedelta(days=start_tage), netto, **kw)


def test_provision_regeln():
    rechnungen = [
        _r("a"), _r("b", netto=4900),
        _r("frisch", tage=5),                       # Widerrufsfrist läuft noch
        _r("erstattet", erstattet=4165),
        _r("streit", angefochten=True),
        _r("zweites_jahr", start_tage=400),         # nach 12 Monaten keine Provision mehr
        _r("anderer", creator="max"),               # kein Satz hinterlegt
        _r("schon", ),
    ]
    posten, summen, vortrag = provision.provisionen(rechnungen, {"lena": 0.3}, {"schon"}, JETZT)
    assert [p.rechnung for p in posten] == ["a", "b"]
    assert summen == {"lena": 1250 + 1470} and vortrag == {}   # 41,65 € × 30 % = 12,495 € → 12,50 €
    assert "lena;a;41,65;12,50" in provision.csv_text(posten)


def test_provision_unter_mindestbetrag_wird_vorgetragen():
    posten, summen, vortrag = provision.provisionen([_r("a")], {"lena": 0.25}, set(), JETZT)
    # 10,41 € < 25 €: nichts auszahlen, kommt im nächsten Lauf wieder (nicht gespeichert)
    assert posten == [] and summen == {} and vortrag == {"lena": 1041}


def test_empfehlung_einmal_je_geworbenem_und_deckel():
    rs = [_r(f"r{i}", creator=None, geworben_von="cus_werber", kunde=f"cus_g{i}", tage=20 + i) for i in range(14)]
    rs.append(_r("r0b", creator=None, geworben_von="cus_werber", kunde="cus_g0", tage=15))   # zweite Rechnung
    out = provision.empfehlungen(rs, set(), {}, {"cus_werber": 408}, JETZT)
    assert len(out) == k.EMPFEHLUNG_GUTHABEN_MAX_JE_JAHR
    assert len({g for _, _, g, _ in out}) == len(out) and all(c == 408 for *_, c in out)
    assert provision.empfehlungen(rs, set(), {"cus_werber": 12}, {"cus_werber": 408}, JETZT) == []


def test_monate_spaeter_monatsende():
    d = datetime(2027, 1, 31, tzinfo=timezone.utc)
    assert provision._monate_spaeter(d, 1).day == 28 and provision._monate_spaeter(d, 12).year == 2028


class StripeLeser:
    """Antwortet wie Stripe auf die Abfragen des Provisions-Laufs (API 2026: parent.subscription_details)."""

    def __init__(self):
        self.gebucht = []
        bezahlt = int((JETZT - timedelta(days=20)).timestamp())
        start = int((JETZT - timedelta(days=60)).timestamp())
        self.rechnungen = [
            {"id": "in_1", "customer": "cus_a", "amount_paid": 4165, "total_taxes": [],
             "status_transitions": {"paid_at": bezahlt},
             "parent": {"subscription_details": {"subscription": "sub_a", "metadata": {"creator": "lena"}}}},
            {"id": "in_2", "customer": "cus_b", "amount_paid": 4900, "total_taxes": [{"amount": 782}],
             "status_transitions": {"paid_at": bezahlt},
             "parent": {"subscription_details": {"subscription": "sub_b", "metadata": {"geworben_von": "cus_w"}}}},
            {"id": "in_0", "customer": "cus_c", "amount_paid": 0, "status_transitions": {"paid_at": bezahlt},
             "parent": {"subscription_details": {"subscription": "sub_c"}}},
        ]
        self.start = start

    def alle(self, pfad, params=None):
        if pfad == "/invoices":
            return iter(self.rechnungen)
        if pfad == "/invoice_payments":
            return iter([{"payment": {"payment_intent": "pi_" + params["invoice"]}}])
        if pfad == "/subscriptions":
            return iter([{"items": {"data": [{"price": {"unit_amount": 4900, "recurring": {"interval": "year"}}}]}}])
        raise AssertionError(pfad)

    def get(self, pfad, params=None):
        if pfad.startswith("/subscriptions/"):
            return {"start_date": self.start, "metadata": {}}
        if pfad.startswith("/payment_intents/"):
            return {"latest_charge": {"amount_refunded": 0, "disputed": False}}
        raise AssertionError(pfad)

    def post(self, pfad, params=None, idem=None):
        self.gebucht.append((pfad, params, idem))
        return {}


def test_provision_lauf_mit_stripe(conn):
    ensure_schema(conn)
    conn.execute("INSERT INTO billing_creator VALUES ('LENA15','lena',0.6,'p1','p2',NULL,1,'2026-12-12')")
    s = StripeLeser()
    r = provision.lauf(conn, s, stichtag=JETZT, speichern=True)
    assert r["summen"] == {} and r["vortrag"] == {"lena": 2499}   # 41,65 € × 60 % = 24,99 € < 25 €
    assert r["empfehlungen"] == [("in_2", "cus_w", "cus_b", 408)]
    assert s.gebucht[0][0] == "/customers/cus_w/balance_transactions" and s.gebucht[0][1]["amount"] == -408
    # zweiter Lauf: Empfehlung nicht doppelt
    s.gebucht.clear()
    assert provision.lauf(conn, s, stichtag=JETZT, speichern=True)["empfehlungen"] == [] and s.gebucht == []


def test_befehl_creator_und_preise(conn, stripe, monkeypatch, capsys):
    import argparse
    from find_stocks.billing import befehle
    monkeypatch.setattr(befehle, "_stripe", lambda: stripe)
    befehle.ausfuehren(argparse.Namespace(aktion="creator", name="lena", code="lena15", satz=0.25, vertrag="2027-01-05"),
                       conn)
    befehle.ausfuehren(argparse.Namespace(aktion="creator", name="lena", code="LENA15", satz=0.3, vertrag=None), conn)
    assert [tuple(r) for r in conn.execute("SELECT creator, satz FROM billing_creator")] == [("lena", 0.3)]
    assert angebot.berechne(conn, "plus", "jahr", code="LENA15").endbetrag == 4165
    befehle.ausfuehren(argparse.Namespace(aktion="preise"), conn)
