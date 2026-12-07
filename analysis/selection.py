"""Které z nalezených akcí opravdu poslat.

Scoring říká „tohle je levné". Tenhle modul říká „tohle stojí za to poslat
lidem". Bez něj by za den přišlo přes sto upozornění — tatáž destinace
z pěti letišť, Tel Aviv devětkrát v různých termínech. Čtenář chce pár
nejlepších nabídek, ne výpis databáze.

Pravidla:
1. Každá destinace nejvýš jednou — ta nejlepší nabídka (chyba v ceně
   napřed, pak vyšší skóre, víc ušetřených Kč, nižší cena i s cestou).
2. Destinace, která už odešla, se zopakuje nejdřív po `cooldown_days`
   dnech — leda by mezitím zlevnila aspoň o `cooldown_drop`.
3. Za den nejvýš `max_per_day` nabídek, seřazených od nejlepší,
   z jednoho regionu nejvýš `max_per_region` — ať je vidět i zbytek světa.
   Chyby v ceně do limitu nepočítají: platí třeba jen pár hodin a nesmí
   je zablokovat ranní přehled.
4. Cíle v okolí ČR (Krakov, Vídeň…) nejsou nabídka, jen odletová letiště.

Čisté funkce bez I/O (invariant 3 z CLAUDE.md).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Sequence

from analysis.airports import ORIGIN_ACCESS_COST_CZK, region_for
from analysis.scoring import Verdict
from collectors.base import FareObservation


@dataclass(frozen=True, slots=True)
class SentAlert:
    """Dříve odeslaná nabídka (z tabulky alerts_sent)."""

    destination: str
    price_czk: float | None
    sent_at: datetime


def rank_key(item: tuple[FareObservation, Verdict]) -> tuple[bool, float, float, float]:
    """Řazení od nejlepší: chyba v ceně, vyšší skóre, víc ušetřených Kč, nižší cena."""
    _, verdict = item
    return (not verdict.is_error_fare, -verdict.score, -verdict.saving_czk,
            verdict.total_cost_czk)


def _region_key(destination: str) -> str:
    region = region_for(destination)
    # Neznámé cíle jsou v datech skoro vždy evropská města (kódy jako PAR, MIL)
    return region.key if region else "evropa"


def select_deals(
    deals: Sequence[tuple[FareObservation, Verdict]],
    sent: Sequence[SentAlert],
    max_per_day: int = 6,
    max_per_region: int = 2,
    cooldown_days: int = 7,
    cooldown_drop: float = 0.15,
    now: datetime | None = None,
) -> list[tuple[FareObservation, Verdict]]:
    """Vybere nabídky k odeslání. `sent` = odeslané za posledních `cooldown_days` dní."""
    now = now or datetime.now(timezone.utc)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    quota = max_per_day - sum(1 for s in sent if s.sent_at >= day_start)

    # Poslední odeslaná cena pro každou destinaci v okně pauzy
    window_start = now - timedelta(days=cooldown_days)
    last_price: dict[str, float] = {}
    for s in sorted(sent, key=lambda s: s.sent_at):
        if s.sent_at >= window_start and s.price_czk:
            last_price[s.destination] = s.price_czk

    best: dict[str, tuple[FareObservation, Verdict]] = {}
    for item in deals:
        destination = item[0].destination
        if destination in ORIGIN_ACCESS_COST_CZK:
            continue
        if destination not in best or rank_key(item) < rank_key(best[destination]):
            best[destination] = item

    chosen = []
    per_region: dict[str, int] = {}
    for item in sorted(best.values(), key=rank_key):
        obs = item[0]
        previous = last_price.get(obs.destination)
        if previous and (obs.price_czk or 0) > previous * (1 - cooldown_drop):
            continue  # stejná destinace nedávno odešla a výrazně nezlevnila
        if item[1].is_error_fare:
            chosen.append(item)  # chyba v ceně projde vždy
            continue
        region = _region_key(obs.destination)
        if per_region.get(region, 0) >= max_per_region:
            continue  # z tohohle regionu už je dost, dej šanci zbytku světa
        if quota <= 0:
            continue  # denní limit vyčerpaný (chyby v ceně ale pořád projdou)
        per_region[region] = per_region.get(region, 0) + 1
        quota -= 1
        chosen.append(item)
    return chosen
