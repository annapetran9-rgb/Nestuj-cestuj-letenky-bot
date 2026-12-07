"""Fotky destinací (Unsplash) a číselník míst — bez sítě.

Fixture unsplash_search.json je ručně sestavená podle dokumentace API;
až bude klíč, nahraď ji reálnou odpovědí.
"""
from __future__ import annotations

from datetime import date

from analysis.baseline import compute_baseline
from analysis.scoring import score_fare
from collectors.base import FareObservation
from collectors.photos import Photo, parse_search
from collectors.places import parse_places
from notify.format import format_email, format_telegram
from notify.links import offer_page_link

PHOTO = Photo(url="https://images.unsplash.com/photo-2?ixid=BBB&w=1200",
              author="Tom Lee", author_url="https://unsplash.com/@tomlee?utm_source=nestuj_cestuj&utm_medium=referral")


def test_vybere_relevantni_fotku_s_nejvic_lajky(load_fixture):
    photo, download = parse_search(load_fixture("unsplash_search.json"))
    assert photo.author == "Tom Lee"                     # 980 lajků, záznam bez obrázku přeskočen
    assert photo.url.startswith("https://images.unsplash.com/photo-2?ixid=BBB&w=1200")
    assert "fm=jpg" in photo.url                          # JPEG kvůli e-mailovým programům
    assert "utm_source=nestuj_cestuj" in photo.author_url  # podmínka Unsplash API
    assert download.endswith("/photos/def456/download?ixid=BBB")


def test_zadny_vysledek():
    assert parse_search({"results": []}) is None
    assert parse_search({}) is None


def test_ciselnik_mist():
    places = parse_places(
        cities=[{"code": "EAP", "name": "Basel", "country_code": "CH"},
                {"code": "BKK", "name_translations": {"en": "Bangkok"}, "country_code": "TH"}],
        airports=[{"code": "BSL", "city_code": "EAP"}, {"code": "DMK", "city_code": "BKK"}],
        countries=[{"code": "CH", "name": "Switzerland"}, {"code": "TH", "name": "Thailand"}],
    )
    assert places["EAP"] == ["Basel", "Switzerland"]
    assert places["BSL"] == ["Basel", "Switzerland"]       # letiště → město
    assert places["DMK"] == ["Bangkok", "Thailand"]


def _deal():
    obs = FareObservation(source="travelpayouts", origin="PRG", destination="BKK",
                          depart_date=date(2027, 2, 10), return_date=date(2027, 2, 24),
                          price=9900, currency="CZK").with_czk(9900)
    return obs, score_fare(obs, compute_baseline([15500, 16200, 14800] * 14))


def test_fotka_v_emailu_s_autorem():
    obs, verdict = _deal()
    _, html, _ = format_email([(obs, verdict, "https://a", "https://w")], photos={"BKK": PHOTO})
    assert 'src="https://images.unsplash.com/photo-2?ixid=BBB&amp;w=1200"' in html
    assert "Tom Lee" in html and "Unsplash" in html
    # bez fotky se e-mail vyrenderuje i tak
    _, html2, _ = format_email([(obs, verdict, "https://a", "https://w")])
    assert "<img src=\"https://images.unsplash" not in html2


def test_fotka_na_telegramu_a_v_odkazu():
    obs, verdict = _deal()
    assert "Tom Lee" in format_telegram(obs, verdict, "https://a", "https://w", PHOTO)
    link = offer_page_link(obs, "https://nestuj-cestuj.cz", photo=PHOTO)
    assert "foto=https%3A%2F%2Fimages.unsplash.com" in link
    assert "foto_autor=Tom+Lee" in link
