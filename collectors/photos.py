"""Náhledové fotky destinací.

Pořadí, odkud se fotka bere:
1. vlastní fotky Nestůj, cestuj! (`data/own_photos.json`) — osobnější, mají přednost,
2. fotka uložená v databázi z dřívějška (každá destinace se hledá jen jednou),
3. nové hledání na Unsplashi.

Unsplash (unsplash.com/license): zdarma i komerčně, bez žádání o svolení.
Podmínky API, které tu dodržujeme:
* obrázek se načítá přímo z images.unsplash.com (hotlinking, nestahuje se),
* u fotky je autor s odkazem na jeho profil a na Unsplash (s utm parametry),
* při použití fotky se zavolá `download_location` (počítadlo stažení).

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

SEARCH_URL = "https://api.unsplash.com/search/photos"
OWN_PHOTOS_PATH = ROOT / "data" / "own_photos.json"
#: Název aplikace pro utm parametry v odkazech na Unsplash (vyžadují to podmínky API)
APP_NAME = "nestuj_cestuj"
UTM = f"utm_source={APP_NAME}&utm_medium=referral"
#: Výřez fotky do e-mailu a na web: 1200×600, JPEG kvůli starším poštovním programům
IMAGE_PARAMS = "w=1200&h=600&fit=crop&crop=entropy&q=80&fm=jpg"


@dataclass(frozen=True, slots=True)
class Photo:
    url: str                  # přímý odkaz na obrázek
    author: str               # jméno autora
    author_url: str = ""      # profil autora
    source: str = "unsplash"  # "unsplash" | "vlastni"

    @property
    def credit_text(self) -> str:
        if self.source == "unsplash":
            return f"Foto: {self.author} / Unsplash"
        return f"Foto: {self.author}"


def own_photo(destination: str) -> Photo | None:
    """Vlastní fotka z data/own_photos.json, např. {"BKK": {"url": "...", "author": "..."}}."""
    try:
        data = json.loads(OWN_PHOTOS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    item = data.get(destination.upper())
    if not item or not str(item.get("url", "")).startswith("https://"):
        return None
    return Photo(url=item["url"], author=item.get("author") or "Nestůj, cestuj!",
                 author_url=item.get("author_url") or "https://nestuj-cestuj.cz",
                 source="vlastni")


def parse_search(payload: dict[str, Any]) -> tuple[Photo, str] | None:
    """Vybere nejlepší fotku z výsledků hledání → (fotka, download_location).

    Z prvních výsledků (seřazených podle relevance) bere tu s nejvíc lajky —
    relevance zajistí, že je to opravdu to město, lajky, že je to hezká fotka.
    """
    results = [r for r in (payload.get("results") or [])[:10]
               if (r.get("urls") or {}).get("raw") and (r.get("user") or {}).get("name")]
    if not results:
        return None
    best = max(results, key=lambda r: r.get("likes") or 0)
    raw = best["urls"]["raw"]
    joiner = "&" if "?" in raw else "?"
    user = best["user"]
    profile = (user.get("links") or {}).get("html") or "https://unsplash.com"
    photo = Photo(
        url=f"{raw}{joiner}{IMAGE_PARAMS}",
        author=user["name"],
        author_url=f"{profile}?{UTM}",
        source="unsplash",
    )
    return photo, (best.get("links") or {}).get("download_location") or ""


def fetch_photo(access_key: str, query: str) -> Photo | None:
    """Najde fotku na Unsplashi a zaznamená její použití. None, když nic nenašel."""
    if not access_key:
        return None
    headers = {"Authorization": f"Client-ID {access_key}", "Accept-Version": "v1"}
    try:
        payload = get_json(SEARCH_URL, params={
            "query": query, "orientation": "landscape", "per_page": 10,
            "content_filter": "high",
        }, headers=headers)
    except FetchError as exc:
        log.warning("Unsplash %r: %s", query, exc)
        return None
    found = parse_search(payload)
    if found is None:
        log.info("Unsplash: pro %r nic nenašel", query)
        return None
    photo, download_location = found
    if download_location:
        try:
            get_json(download_location, headers=headers)  # povinné počítadlo stažení
        except FetchError as exc:
            log.warning("Unsplash download_location selhal: %s", exc)
    return photo


def unsplash_home() -> str:
    """Odkaz na Unsplash do popisku fotky (s utm parametry podle podmínek API)."""
    return f"https://unsplash.com/?{UTM}"

