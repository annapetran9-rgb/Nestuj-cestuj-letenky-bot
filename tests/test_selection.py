"""Výběr nabídek k odeslání — max za den, každá destinace jednou, pauza 7 dní."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from analysis.scoring import Verdict
from analysis.selection import SentAlert, select_deals
from collectors.base import FareObservation

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


def deal(dest: str, price: float, score: float = 3.0, error: bool = False, origin: str = "PRG",
         saving: float = 0.0):
    obs = FareObservation(source="travelpayouts", origin=origin, destination=dest,
                          depart_date=date(2027, 2, 1), return_date=date(2027, 2, 8),
                          price=price, currency="CZK").with_czk(price)
    return obs, Verdict(is_deal=True, is_error_fare=error, score=score, total_cost_czk=price,
                        saving_czk=saving)


def test_kazda_destinace_jen_jednou_ta_nejlepsi():
    chosen = select_deals([deal("IST", 2600, origin="MUC"), deal("IST", 2400, origin="VIE"),
                           deal("IST", 2500, origin="BUD")], [], now=NOW)
    assert len(chosen) == 1
    assert chosen[0][0].origin == "VIE"


def test_denni_limit_a_poradi():
    deals = [deal(d, 1000, score=3.0, saving=s) for d, s in
             [("BKK", 500), ("JFK", 4000), ("SYD", 2000), ("CPT", 100)]]
    deals.append(deal("MLE", 5000, score=2.5, error=True))
    chosen = select_deals(deals, [], max_per_day=3, now=NOW)
    assert [c[0].destination for c in chosen] == ["MLE", "JFK", "SYD", "BKK"]  # chyba mimo limit


def test_limit_pocita_dnes_uz_odeslane():
    sent = [SentAlert("XXX", 900, NOW - timedelta(hours=2))] * 5
    assert len(select_deals([deal("AAA", 1000), deal("BBB", 1000)], sent, max_per_day=6, now=NOW)) == 1


def test_pauza_u_stejne_destinace():
    sent = [SentAlert("IST", 2500, NOW - timedelta(days=3))]
    assert select_deals([deal("IST", 2400)], sent, now=NOW) == []          # jen o 4 % levnější
    assert len(select_deals([deal("IST", 2000)], sent, now=NOW)) == 1      # o 20 % levnější
    stare = [SentAlert("IST", 2500, NOW - timedelta(days=9))]
    assert len(select_deals([deal("IST", 2400)], stare, now=NOW)) == 1     # pauza už vypršela


def test_cil_v_okoli_cr_neni_nabidka():
    assert select_deals([deal("KRK", 1000), deal("VIE", 900)], [], now=NOW) == []


def test_nejvys_tri_nabidky_z_evropy():
    deals = [deal(d, 900, score=4.0, saving=s) for d, s in
             [("BCN", 3000), ("LIS", 2900), ("ATH", 2800), ("MAD", 2700)]]
    deals.append(deal("BKK", 9000, score=3.0, saving=100))
    chosen = [c[0].destination for c in select_deals(deals, [], now=NOW)]
    assert chosen == ["BCN", "LIS", "ATH", "BKK"]


def test_chyba_v_cene_projde_i_po_vycerpani_limitu():
    sent = [SentAlert("XXX", 900, NOW - timedelta(hours=2))] * 6
    chosen = select_deals([deal("AAA", 1000), deal("MLE", 4000, error=True)], sent, now=NOW)
    assert [c[0].destination for c in chosen] == ["MLE"]


def test_odlet_z_ceska_ma_prednost():
    chosen = select_deals([deal("IST", 2400, origin="VIE"), deal("IST", 2500)], [], now=NOW)
    assert chosen[0][0].origin == "PRG"


def test_polovina_mist_pro_odlety_z_ceska():
    """I slabší české nabídky dostanou místo, zahraniční doplní zbytek."""
    deals = [deal(d, 3000, score=6.0, origin="VIE") for d in ("BKK", "JFK", "CPT", "DXB", "GIG", "SYD")]
    deals += [deal(d, 2000, score=2.5) for d in ("BCN", "DOH", "RAK", "LIS")]
    chosen = select_deals(deals, [], now=NOW)
    assert len(chosen) == 6
    assert sum(c[0].origin == "PRG" for c in chosen) == 3


def one_way(dest: str, score: float):
    obs, verdict = deal(dest, 1500, score=score)
    return replace(obs, return_date=None), verdict


def test_jednosmerka_jen_vyjimecna_a_jedna_denne():
    assert select_deals([one_way("BKK", 3.0)], [], now=NOW) == []
    assert len(select_deals([one_way("BKK", 4.0), one_way("DXB", 5.0)], [], now=NOW)) == 1
