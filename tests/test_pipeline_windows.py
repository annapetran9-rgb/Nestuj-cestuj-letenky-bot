"""Rozdělení období na měsíce pro dotazy na Ryanair."""
from __future__ import annotations

from datetime import date, datetime, timezone

from pipeline import month_windows


def test_obdobi_se_rozdeli_po_mesicich():
    windows = month_windows(date(2026, 12, 3), date(2027, 2, 10))
    assert windows == [
        (date(2026, 12, 3), date(2026, 12, 31)),
        (date(2027, 1, 1), date(2027, 1, 31)),
        (date(2027, 2, 1), date(2027, 2, 10)),
    ]


def test_kratke_obdobi_v_jednom_mesici():
    assert month_windows(date(2027, 3, 5), date(2027, 3, 20)) == [
        (date(2027, 3, 5), date(2027, 3, 20)),
    ]


def test_obdobi_pres_pul_roku_ma_sest_oken():
    windows = month_windows(date(2026, 12, 3), date(2027, 5, 25))
    assert len(windows) == 6
    assert windows[0][0] == date(2026, 12, 3)
    assert windows[-1][1] == date(2027, 5, 25)


def test_kazdy_dalkovy_cil_ma_region_a_stropy():
    """Cíl mimo AIRPORTS by neměl regionální strop ani Kč/km — pojistky by neplatily."""
    from analysis.airports import AIRPORTS, LONG_HAUL_ORIGINS, LONG_HAUL_TARGETS, region_for

    for iata in LONG_HAUL_TARGETS:
        assert iata in AIRPORTS, iata
        assert region_for(iata) is not None, iata
    for iata in LONG_HAUL_ORIGINS:
        assert iata in AIRPORTS, iata


def test_dalkova_letiste_se_stridaji_po_hodinach():
    """Za 7 po sobě jdoucích hodin musí přijít na řadu každé velké letiště."""
    from datetime import datetime, timedelta, timezone

    from analysis.airports import LONG_HAUL_ORIGINS
    from pipeline import long_haul_origin_now

    start = datetime(2026, 11, 26, 10, 17, tzinfo=timezone.utc)
    hours = [long_haul_origin_now(start + timedelta(hours=h))
             for h in range(len(LONG_HAUL_ORIGINS))]
    assert sorted(hours) == sorted(LONG_HAUL_ORIGINS)
    # v rámci jedné hodiny je výsledek stabilní
    assert long_haul_origin_now(start) == long_haul_origin_now(start + timedelta(minutes=30))


def test_vsechna_odletova_letiste_maji_cenu_dopravy():
    from analysis.airports import AIRPORTS, DEFAULT_ORIGINS, ORIGIN_ACCESS_COST_CZK

    for iata in DEFAULT_ORIGINS:
        assert iata in ORIGIN_ACCESS_COST_CZK and iata in AIRPORTS, iata


def test_useky_z_prestupnich_uzlu_se_neposilaji_jako_nabidky():
    from collectors.base import FareObservation
    from pipeline import departs_near_home

    def leg(origin: str, destination: str) -> FareObservation:
        return FareObservation(source="travelpayouts", origin=origin,
                               destination=destination, depart_date=date(2027, 3, 1),
                               price=1500, currency="CZK")

    assert departs_near_home(leg("PRG", "SIN")) is True
    assert departs_near_home(leg("VIE", "BKK")) is True
    assert departs_near_home(leg("SIN", "MNL")) is False   # úsek z uzlu
    assert departs_near_home(leg("BKK", "PRG")) is False   # let zpět


def test_prestupni_uzly_maji_souradnice():
    from analysis.airports import AIRPORTS, CONNECTION_HUBS

    for iata in CONNECTION_HUBS:
        assert iata in AIRPORTS, iata


def test_zacatek_dne_v_praze():
    from pipeline import start_of_local_day
    # 23:30 UTC 7. 12. je v Praze už 8. 12. 0:30
    zacatek = start_of_local_day(datetime(2026, 12, 7, 23, 30, tzinfo=timezone.utc))
    assert zacatek.astimezone(timezone.utc) == datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc)
