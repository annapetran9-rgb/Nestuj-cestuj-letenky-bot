"""Názvy měst a zemí podle IATA kódu (veřejná data Travelpayouts).

V datech z Travelpayouts jsou cíle často kódy měst (PAR, MIL, EAP), které
v `analysis/airports.py` nejsou. Bez tohohle modulu by v nadpisu nabídky stálo
„EAP" místo „Basel" a Unsplash by neměl podle čeho hledat fotku.

Data (města, letiště, země) jsou veřejná, bez tokenu. Stahují se jen když
je potřeba neznámý kód, a ukládají se do `data/tp_places.local.json`
(mimo git, viz .gitignore: data/*.local.*). Travelpayouts je má jen anglicky.

Pravidlo z CLAUDE.md: fetch a parse jsou oddělené, parse je čistá funkce.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from collectors.http import FetchError, get_json
from config import ROOT

log = logging.getLogger(__name__)

DATA_URL = "https://api.travelpayouts.com/data/en/{name}.json"
CACHE_PATH = ROOT / "data" / "tp_places.local.json"


@dataclass(frozen=True, slots=True)
class Place:
    city: str       # anglicky, např. „Basel"
    country: str    # anglicky, např. „Switzerland"


def parse_places(
    cities: list[dict[str, Any]],
    airports: list[dict[str, Any]],
    countries: list[dict[str, Any]],
) -> dict[str, list[str]]:
    """IATA kód letiště i města → [město, země]. Čistá funkce."""
    country_names = {
        c.get("code"): c.get("name") or (c.get("name_translations") or {}).get("en")
        for c in countries
    }
    city_info: dict[str, list[str]] = {}
    for city in cities:
        name = city.get("name") or (city.get("name_translations") or {}).get("en")
        code = city.get("code")
        if code and name:
            city_info[code] = [name, country_names.get(city.get("country_code")) or ""]
    result = dict(city_info)
    for airport in airports:
        code, city_code = airport.get("code"), airport.get("city_code")
        if code and city_code in city_info and code not in result:
            result[code] = city_info[city_code]
    return result


_cache: dict[str, list[str]] | None = None


def _load() -> dict[str, list[str]]:
    global _cache
    if _cache is not None:
        return _cache
    if CACHE_PATH.exists():
        try:
            _cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            return _cache
        except (OSError, json.JSONDecodeError):
            log.warning("cache míst je poškozená, stahuju znovu")
    try:
        data = parse_places(
            get_json(DATA_URL.format(name="cities")),
            get_json(DATA_URL.format(name="airports")),
            get_json(DATA_URL.format(name="countries")),
        )
    except FetchError as exc:
        log.warning("číselník míst nedostupný: %s", exc)
        _cache = {}
        return _cache
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        log.warning("cache míst se nepodařilo zapsat: %s", exc)
    _cache = data
    return _cache


def lookup(iata: str, fetch: bool = True) -> Place | None:
    """Město a země k IATA kódu, nebo None.

    `fetch=False` nesahá na síť — jen čte už stažený číselník (pro formátovače
    zpráv; pipeline ho předem načte přes `lookup(..., fetch=True)`).
    """
    if not fetch and _cache is None and not CACHE_PATH.exists():
        return None
    found = _load().get(iata.upper())
    return Place(found[0], found[1]) if found else None
