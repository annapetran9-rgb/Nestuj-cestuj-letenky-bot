"""Cesta musí dávat smysl, nejen být levná."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from analysis.usefulness import makes_sense
from collectors.base import FareObservation
from pipeline import cheapest_and_sensible


def trip(origin: str, dest: str, nights: int | None, transfers: int = 0,
         depart: date = date(2027, 5, 10)) -> FareObservation:
    return FareObservation(
        source="travelpayouts", origin=origin, destination=dest, depart_date=depart,
        return_date=depart + timedelta(days=nights) if nights is not None else None,
        price=1000, currency="CZK", transfers=transfers,
    )


@pytest.mark.parametrize(("obs", "expected"), [
    (trip("VIE", "CAI", 2, 2), False),   # skutečný tip, který majitelka vytkla
    (trip("VIE", "CAI", 7, 2), False),   # dva přestupy do Egypta nikdo nechce
    (trip("VIE", "CAI", 2), False),
    (trip("VIE", "CAI", 7), True),
    (trip("PRG", "ROM", 2), True),       # víkend přímým letem
    (trip("PRG", "ROM", 2, 1), False),
    (trip("PRG", "ROM", 0), False),
    (trip("BER", "MCT", 3), False),
    (trip("PRG", "JFK", 10, 1), True),
    (trip("PRG", "BKK", 14, 1), True),
    (trip("PRG", "BKK", 5, 1), False),
    (trip("PRG", "SYD", 21, 2), True),
    (trip("PRG", "SYD", 21, 3), False),
    (trip("PRG", "ROM", 60), False),
    (trip("PRG", "DXB", None), True),    # jednosměrka z Prahy přímo
    (trip("PRG", "DXB", None, 1), False),
    (trip("LNZ", "GRO", None), False),   # krátká jednosměrka ze zahraničí
    (trip("VIE", "BKK", None, 1), True),
    (trip("LEJ", "MOW", 7), False),
    (trip("BTS", "VAR", 5, depart=date(2027, 1, 17)), False),
    (trip("BTS", "VAR", 5, depart=date(2027, 7, 17)), True),
])
def test_dava_cesta_smysl(obs, expected):
    assert makes_sense(obs) is expected


def test_k_nejlevnejsim_se_pridaji_rozumne():
    nonsense, fine = trip("PRG", "BKK", 2, 3), trip("PRG", "BKK", 14, 1)
    assert cheapest_and_sensible([nonsense] * 5 + [fine] * 4, count=2) == [nonsense] * 2 + [fine] * 2
