"""E-mailová upozornění — formát a kampaň v Ecomailu. Bez sítě."""
from __future__ import annotations

from datetime import date

from analysis.baseline import compute_baseline
from analysis.scoring import score_fare
from collectors.base import FareObservation
from notify.format import email_subject, format_email
from notify.mailer import build_campaign, send_campaign

HISTORY = [15500, 16200, 14800, 17000, 15900, 16500, 14900, 15200] * 5


def deal(price: float, destination: str = "BKK", origin: str = "PRG"):
    obs = FareObservation(
        source="travelpayouts", origin=origin, destination=destination,
        depart_date=date(2027, 2, 10), return_date=date(2027, 2, 24),
        price=price, currency="CZK", transfers=1,
    ).with_czk(price)
    verdict = score_fare(obs, compute_baseline(HISTORY))
    return (obs, verdict, "https://www.aviasales.com/search/X?marker=812118",
            "https://nestuj-cestuj.cz/nabidka?iata=" + destination)


def test_predmet_ukazuje_nejlevnejsi_nabidku():
    subject = email_subject([deal(11000), deal(9900, "SIN"), deal(10500, "KUL")])
    assert "Singapur" in subject
    assert "9 900 Kč" in subject
    assert "+ 2 další akce" in subject
    assert subject.startswith("😍")
    assert "zpáteční" in subject


def test_email_obsahuje_odkazy_a_varovani():
    subject, html, text = format_email([deal(9900)])
    assert "Bangkok" in subject
    assert "Zjistit víc" in html and "/nabidka?" in html
    assert "marker=" not in html  # letenky jsou až na stránce /nabidka
    assert "ověř" in html and "ověř" in text
    assert "9 900 Kč" in text


def test_v_emailu_nejsou_odkazy_na_ubytovani():
    """Pravidlo z CLAUDE.md: affiliate na ubytování do e-mailu nepatří."""
    _, html, text = format_email([deal(9900), deal(9500, "SIN")])
    for forbidden in ("booking.com", "stay22", "agoda", "hotels.com"):
        assert forbidden not in html.lower()
        assert forbidden not in text.lower()


def test_html_je_escapovany():
    obs, verdict, flight, _ = deal(9900)
    _, html, _ = format_email([(obs, verdict, flight, 'https://x.cz/?a=1&b="2"')])
    assert '&amp;b=&quot;2&quot;' in html


def test_kampan_jde_na_segment_letenky():
    payload = build_campaign("Akční letenky", "Předmět", "<p>x</p>",
                             "letenky@novinky.nestuj-cestuj.cz", 3, "5c36008811e45",
                             reply_to="info@nestuj-cestuj.cz")
    assert payload["recepient_lists"] == {
        "segments": [{"id": "5c36008811e45", "list": 3}]
    }
    assert payload["from_email"] == "letenky@novinky.nestuj-cestuj.cz"
    assert payload["reply_to"] == "info@nestuj-cestuj.cz"
    assert payload["html_text"] == "<p>x</p>"
    # chytré doručování nesmí akční letenku přeskočit
    assert payload["smart_delivery"] == {"sending_policy_id": "unlimited"}


def test_email_obsahuje_odhlaseni():
    _, html, _ = format_email([deal(9900)])
    assert "*|UNSUB|*" in html


def test_bez_nastaveni_se_nic_neposle():
    assert send_campaign("", "a@b.cz", 3, "seg", "t", "s", "h") is False
    assert send_campaign("key", "", 3, "seg", "t", "s", "h") is False
    assert send_campaign("key", "a@b.cz", "", "seg", "t", "s", "h") is False
    assert send_campaign("key", "a@b.cz", 3, "", "t", "s", "h") is False
    assert send_campaign("key", "a@b.cz", "neni-cislo", "seg", "t", "s", "h") is False


def test_lidem_se_nepise_o_robotovi():
    """Přání majitelky: v e-mailech ani na Telegramu žádné zmínky o robotovi."""
    from notify.format import format_telegram

    obs, verdict, flight, page = deal(9900)
    subject, html, text = format_email([deal(9900), deal(8800, "SIN")])
    telegram = format_telegram(obs, verdict, flight, page)
    for content in (subject, html, text, telegram, *verdict.reasons):
        assert "robot" not in content.lower()
        assert "jsem" not in content.lower()


def test_predmet_vzdy_zacina_emoji():
    import unicodedata
    for deals in ([deal(9900)], [deal(9900), deal(8800, "SIN")], [deal(4500)]):
        subject = email_subject(deals)
        assert unicodedata.category(subject[0]) == "So", subject


def test_u_kazde_nabidky_je_typ_letenky():
    from notify.format import format_telegram

    obs, verdict, flight, page = deal(9900)
    one_way = FareObservation(
        source="ryanair", origin="PRG", destination="BGY",
        depart_date=date(2027, 2, 10), price=17, currency="EUR",
    ).with_czk(420)
    ow = (one_way, score_fare(one_way, None), flight, page)
    _, html, text = format_email([(obs, verdict, flight, page), ow])
    assert "Zpáteční letenka" in html and "Jednosměrná letenka" in html
    assert "Zpáteční letenka" in text and "Jednosměrná letenka" in text
    assert "Zpáteční letenka" in format_telegram(obs, verdict, flight, page)
    assert "Jednosměrná letenka" in format_telegram(*ow)
    assert "jednosměrně" in email_subject([ow])


def test_prestupy_se_sklonuji():
    from notify.format import transfers_text
    assert transfers_text(1) == "1 přestup"
    assert transfers_text(2) == "2 přestupy"
    assert transfers_text(5) == "5 přestupů"


def test_email_a_telegram_maji_stejny_obsah_a_jediny_odkaz():
    """Přání majitelky: obě upozornění sjednocená, jen „Zjistit víc" na /nabidka."""
    from notify.format import format_telegram

    obs = FareObservation(
        source="travelpayouts", origin="BUD", destination="BGY",
        depart_date=date(2027, 2, 10), price=900, currency="CZK", airline="W6",
    ).with_czk(900)
    verdict = score_fare(obs, None)
    page = "https://nestuj-cestuj.cz/nabidka?iata=BGY"
    _, html, _ = format_email([(obs, verdict, "https://www.aviasales.com/x?marker=1", page)])
    telegram = format_telegram(obs, verdict, "https://www.aviasales.com/x?marker=1", page)
    for content in (html, telegram):
        assert "Zjistit víc" in content
        assert "Jednosměrná letenka" in content
        assert "Budapešť (BUD) → Milán Bergamo (BGY)" in content
        assert "Koupit u dopravce" not in content and "aviasales" not in content
        assert "dopravou na letiště" not in content
        assert "po hodinách" not in content
        assert "Možná chyba v ceně" not in content
        assert "Ceny letenek se mění" in content


def test_chyba_v_cene_jen_v_poznamce():
    from notify.format import format_telegram, price_note

    obs = FareObservation(
        source="travelpayouts", origin="PRG", destination="MNL",
        depart_date=date(2027, 3, 14), return_date=date(2027, 3, 28),
        price=4500, currency="CZK",
    ).with_czk(4500)
    verdict = score_fare(obs, compute_baseline([14000, 15000, 16000] * 14))
    assert verdict.is_error_fare
    assert "nekupuj nic nevratného" in price_note(obs, verdict)
    assert "nekupuj nic nevratného" in format_telegram(obs, verdict, "a", "https://w")
    assert email_subject([(obs, verdict, "a", "w")]).startswith("😍")
