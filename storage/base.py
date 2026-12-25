"""Rozhraní pro ukládání dat.

Pipeline mluví jen s `Store`. Díky tomu je přechod SQLite → Postgres
jen otázkou `DATABASE_URL`, bez zásahu do logiky.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Protocol, Sequence, runtime_checkable

from analysis.baseline import Baseline
from analysis.selection import SentAlert
from collectors.base import FareObservation
from collectors.photos import Photo


#: Stejná nabídka (stejný fingerprint = stejná trasa, termín i cena) se uloží
#: nejvýš jednou za tolik hodin. Sběr běží každou hodinu a bez tohohle by se
#: nezměněná cena uložila 24× denně: databáze by rostla 24× rychleji, než je
#: potřeba, a limit `MIN_HISTORY_OBSERVATIONS` by se „splnil" za den jedinou
#: opakovanou letenkou. Změna ceny se uloží vždy (jiný fingerprint).
REPEAT_INTERVAL_HOURS = 24

#: Pozorování starší než tohle se mažou. Baseline bere posledních 90 dní, ale
#: bezplatný Neon má 512 MB — 75 dní je kompromis, který se do limitu vejde.
RETENTION_DAYS = 75


class QuotaExceededError(RuntimeError):
    """Databáze je zastavená, protože je vyčerpaný měsíční limit tarifu.

    Není to chyba robota a opakování nepomůže: databáze se sama rozběhne
    v dalším zúčtovacím období (nebo po přechodu na placený tarif).
    """


@runtime_checkable
class Store(Protocol):
    """Co musí umět každý backend."""

    def init_schema(self) -> None: ...

    def add_observations(self, observations: Sequence[FareObservation]) -> int:
        """Uloží pozorování. Vrací počet skutečně vložených řádků.

        Přeskočí nabídky, jejichž fingerprint už je uložený z posledních
        `REPEAT_INTERVAL_HOURS` hodin.
        """
        ...

    def route_prices(
        self,
        origin: str,
        destination: str,
        depart_month: str,
        days_back: int = 90,
        exclude_recent_hours: int = 0,
    ) -> list[float]:
        """Ceny v CZK na trase a měsíci odletu za posledních N dní.

        Tohle je vstup pro výpočet baseline — jediný dotaz, na kterém
        stojí celá detekce akcí.

        `exclude_recent_hours` vynechá nejnovější pozorování. Je to důležité:
        kdyby se hodnocená nabídka počítala do své vlastní historie, sama by si
        snižovala laťku a výjimečná cena by vypadala jako běžná. Volající sem
        posílá stejné okno, z jakého bere kandidáty.
        """
        ...

    def route_baselines_bulk(
        self,
        origins: Sequence[str],
        days_back: int = 90,
        exclude_recent_hours: int = 0,
    ) -> dict[tuple[str, str, str, bool], Baseline]:
        """Statistika celé historie: (odlet, cíl, měsíc, jednosměrná?) → Baseline.

        Backend v cloudu musí statistiku spočítat přímo v databázi a poslat jen
        výsledek. Stahovat při každém běhu všechny ceny vyčerpalo v prosinci 2026
        měsíční limit bezplatného Neonu (5 GB přenosu) a robot se zastavil.
        Výsledek musí odpovídat `analysis.baseline.compute_baseline`.

        Zpáteční a jednosměrné letenky se NIKDY nemíchají: jednosměrka by vedle
        zpátečních cen vypadala jako chyba v ceně.
        Pro `exclude_recent_hours` platí totéž co u `route_prices`.
        """
        ...

    def recent_observations(
        self, hours: int = 24, origins: Sequence[str] | None = None,
    ) -> list[FareObservation]:
        """Pozorování z posledních N hodin — kandidáti na vyhodnocení.

        `origins` omezí výběr na daná odletová letiště (None = všechna), ať se
        z databáze zbytečně nestahují úseky, které se stejně nevyhodnocují.
        """
        ...

    def observation_count(self) -> int: ...

    def prune(self, days: int = RETENTION_DAYS) -> int:
        """Smaže pozorování starší než N dní. Vrací počet smazaných řádků."""
        ...

    def route_summary(self, limit: int = 20) -> list[tuple[str, str, int, float]]:
        """(origin, destination, počet pozorování, nejnižší cena) pro `stats`."""
        ...

    def was_alerted(self, fingerprint: str) -> bool: ...

    def recent_alerts(self, days: int = 7) -> list["SentAlert"]:
        """Nabídky odeslané za posledních N dní — pro pauzu u destinace a denní limit."""
        ...

    def regular_alert_since(self, since: datetime) -> bool:
        """Odešla od `since` aspoň jedna běžná akce (ne chyba v ceně)?

        Podle toho se pozná, že ranní souhrn už dnes proběhl.
        """
        ...

    def mark_alerted(
        self,
        fingerprint: str,
        origin: str,
        destination: str,
        price_czk: float | None,
        score: float,
        is_error_fare: bool,
        channel: str,
    ) -> None: ...

    def get_photo(self, destination: str) -> "Photo | None":
        """Uložená fotka destinace, nebo None."""
        ...

    def save_photo(self, destination: str, photo: "Photo", query: str) -> None: ...

    def destination_page_url(self, destination: str) -> str | None:
        """URL stránky destinace, nebo None když ještě neexistuje."""
        ...

    def close(self) -> None: ...


def open_store(database_url: str = "", sqlite_path: str = "flight_deals.db") -> Store:
    """Vybere backend podle `DATABASE_URL`.

    Prázdné URL → SQLite (lokální vývoj, testy).
    postgres://… → Postgres (GitHub Actions, Neon/Supabase).
    """
    if database_url.startswith(("postgres://", "postgresql://")):
        from storage.postgres_store import PostgresStore

        store = PostgresStore(database_url)
    else:
        from storage.sqlite_store import SQLiteStore

        store = SQLiteStore(sqlite_path)
    store.init_schema()
    return store


def skip_repeats(
    observations: Sequence[FareObservation],
    last_stored: dict[str, datetime],
) -> list[FareObservation]:
    """Vyřadí nabídky uložené před méně než `REPEAT_INTERVAL_HOURS` hodinami.

    Rozhoduje čas pozorování, ne čas zápisu — stejná cena pozorovaná před
    týdnem a dnes jsou dvě platná pozorování. `last_stored` je fingerprint →
    poslední uložené `observed_at` (z databáze); funkce ho průběžně doplňuje,
    takže hlídá i opakování uvnitř jedné dávky.
    """
    interval = timedelta(hours=REPEAT_INTERVAL_HOURS)
    last = dict(last_stored)
    fresh: list[FareObservation] = []
    for obs in sorted(observations, key=lambda o: o.observed_at):
        fp = obs.fingerprint()
        previous = last.get(fp)
        if previous is not None and abs(obs.observed_at - previous) < interval:
            continue
        last[fp] = obs.observed_at
        fresh.append(obs)
    return fresh


def month_key(day: date) -> str:
    return day.strftime("%Y-%m")
