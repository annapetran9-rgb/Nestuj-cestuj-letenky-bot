"""Dává ta cesta smysl? Kdo by si ji opravdu koupil?

Scoring hodnotí jen cenu. Levná letenka do Káhiry se dvěma přestupy na dvě
noci je pořád levná, ale nikdo na ni nepojede (připomínka majitelky
25. 12. 2026). Tenhle modul takové cesty vyřadí ještě před hodnocením ceny.

Čím delší let, tím víc nocí musí cesta mít a tím spíš se snese přestup.

Čisté funkce bez I/O (invariant 3 z CLAUDE.md).
"""
from __future__ import annotations

from dataclasses import dataclass

from analysis.airports import CZECH_ORIGINS
from analysis.distance import route_distance_km
from collectors.base import FareObservation


@dataclass(frozen=True, slots=True)
class TripRule:
    """Pravidla pro lety do dané vzdálenosti."""

    max_km: float
    #: Nejkratší pobyt podle počtu přestupů (index 0 = přímý let). Víc přestupů,
    #: než kolik má položek, znamená cestu, kterou nikdo nechce.
    min_nights: tuple[int, ...]
    max_nights: int


TRIP_RULES: tuple[TripRule, ...] = (
    TripRule(2000, (2, 4), 21),                  # Řím, Istanbul: víkend jen přímo
    TripRule(4000, (3, 5), 21),                  # Káhira, Tel Aviv, Marrákeš
    TripRule(5500, (4, 6), 28),                  # Dubaj, Maskat
    TripRule(8500, (6, 8), 35),                  # New York, Dillí
    TripRule(float("inf"), (9, 10, 14), 45),     # Bangkok, Bali, Sydney
)

#: Od této vzdálenosti může být zajímavá i jednosměrka z okolí ČR.
FAR_ONE_WAY_KM = 5500
#: Jednosměrka projde jen s tímto skóre (běžné akci stačí 2.5).
ONE_WAY_MIN_SCORE = 4.0

#: Rusko, Bělorusko, Ukrajina: válka, zavřené nebe, cesty se nedoporučují.
EXCLUDED_DESTINATIONS = frozenset({
    "MOW", "SVO", "DME", "VKO", "ZIA", "LED", "KZN", "SVX", "OVB", "KUF", "UFA",
    "AER", "KGD", "KRR", "ROV", "MSQ", "IEV", "KBP", "LWO", "ODS", "HRK",
})

#: Letní plážová letoviska, kde je od listopadu do března zavřeno.
SUMMER_ONLY = frozenset({
    "VAR", "BOJ", "SPU", "DBV", "ZAD", "PUY", "RJK", "CFU", "RHO", "KGS", "ZTH",
    "JTR", "JMK", "JSI", "PVK", "EFL", "SMI", "OLB", "AHO", "IBZ", "MAH", "BJV",
    "DLM", "TIV",
})
WINTER_MONTHS = frozenset({11, 12, 1, 2, 3})


def _rule_for(distance_km: float | None) -> TripRule:
    # Neznámé cíle jsou v datech skoro vždy evropská města (kódy jako PAR, MIL)
    distance = distance_km or 0.0
    return next(rule for rule in TRIP_RULES if distance <= rule.max_km)


def rejection_reason(observation: FareObservation) -> str | None:
    """Proč cesta nedává smysl, nebo None když je v pořádku."""
    if observation.destination in EXCLUDED_DESTINATIONS:
        return "cíl, kam se teď necestuje"
    if (observation.destination in SUMMER_ONLY
            and observation.depart_date.month in WINTER_MONTHS):
        return "letní letovisko mimo sezonu"

    distance = route_distance_km(observation.origin, observation.destination)
    rule = _rule_for(distance)
    if observation.transfers >= len(rule.min_nights):
        return "moc přestupů"

    nights = observation.nights
    if nights is None:
        far = (distance or 0.0) >= FAR_ONE_WAY_KM
        if observation.transfers > (1 if far else 0):
            return "jednosměrka s přestupem"
        if not far and observation.origin not in CZECH_ORIGINS:
            return "krátká jednosměrka ze zahraničí"
        return None
    if nights < rule.min_nights[observation.transfers]:
        return "krátký pobyt na tak dlouhou cestu"
    if nights > rule.max_nights:
        return "moc dlouhý pobyt"
    return None


def makes_sense(observation: FareObservation) -> bool:
    return rejection_reason(observation) is None
