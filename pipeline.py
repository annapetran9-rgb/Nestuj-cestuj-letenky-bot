#!/usr/bin/env python3
"""Hlavní vstupní bod robota.

    python3 pipeline.py collect --origins PRG,BRQ,OSR --dry-run
    python3 pipeline.py collect --origins PRG,BRQ,OSR,VIE,KRK
    python3 pipeline.py stats
    python3 pipeline.py analyze --dry-run
    python3 pipeline.py analyze --notify

POZOR: `analyze --notify` nemá smysl zapínat dřív než po 2–4 týdnech sběru.
Bez vlastní historie robot nepozná akci od běžné ceny a posílal by nesmysly.
"""
from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from analysis.airports import (
    CONNECTION_HUBS, CZECH_ORIGINS, DEFAULT_ORIGINS, LONG_HAUL_ORIGINS, LONG_HAUL_TARGETS,
    ORIGIN_ACCESS_COST_CZK,
)
from analysis.scoring import Verdict, score_fare
from analysis.selection import select_deals
from analysis.usefulness import makes_sense
from analysis.airports import airport
from collectors import fx, places, ryanair, travelpayouts
from collectors.photos import Photo, fetch_photo, own_photo
from collectors.base import FareObservation, dedupe
from config import Settings, load_dotenv
from notify import mailer, telegram
from notify.format import format_email, format_plain, format_telegram
from notify.links import aviasales_link, offer_page_link
from storage.base import RETENTION_DAYS, QuotaExceededError, Store, open_store

PRAGUE = ZoneInfo("Europe/Prague")

log = logging.getLogger("pipeline")

#: Jak daleko do budoucnosti hledat.
SEARCH_WINDOW_DAYS = 180
#: Nejbližší odlet, který má smysl posílat (pod tím se to nedá zorganizovat).
MIN_DAYS_AHEAD = 7
#: Kolik nejlevnějších termínů si brát z jednoho cíleného dotazu na dálkovou trasu.
LONG_HAUL_RESULTS_PER_ROUTE = 20
#: U zpátečních letů z Česka se jich načte víc: nejlevnější bývají cesty na dvě
#: noci s více přestupy, které se neposílají, a rozumné termíny by chyběly.
CZECH_LONG_HAUL_FETCH = 100


def _add_czk(observations: list[FareObservation]) -> list[FareObservation]:
    """Doplní přepočet do CZK kurzem ČNB."""
    rates = fx.get_rates()
    result = []
    for obs in observations:
        czk = fx.to_czk(obs.price, obs.currency, rates)
        result.append(obs.with_czk(czk) if czk is not None else obs)
    return result


def month_windows(date_from: date, date_to: date) -> list[tuple[date, date]]:
    """Rozdělí období na kalendářní měsíce.

    Ryanair v režimu „kamkoliv" vrací jen jednu (nejlevnější) cenu na
    destinaci za celé zadané období. Kdybychom se ptali na 180 dní najednou,
    dostali bychom pro většinu měsíců žádná data — a baseline se počítá
    právě po měsících. Proto se ptáme měsíc po měsíci.
    """
    windows: list[tuple[date, date]] = []
    start = date_from
    while start <= date_to:
        next_month = (start.replace(day=1) + timedelta(days=32)).replace(day=1)
        end = min(next_month - timedelta(days=1), date_to)
        windows.append((start, end))
        start = next_month
    return windows


def photo_for(store: Store, settings: Settings, destination: str) -> Photo | None:
    """Fotka destinace: vlastní → uložená → nově nalezená na Unsplashi (a uložit)."""
    own = own_photo(destination)
    if own is not None:
        return own
    saved = store.get_photo(destination)
    if saved is not None:
        return saved
    if not settings.unsplash_access_key:
        return None
    info = airport(destination)
    place = places.lookup(destination)
    if place is not None:
        query = f"{place.city} {place.country}".strip()
    elif info is not None:
        query = info.name
    else:
        return None
    photo = fetch_photo(settings.unsplash_access_key, query)
    if photo is not None:
        store.save_photo(destination, photo, query)
        log.info("fotka pro %s (%s): %s", destination, query, photo.author)
    return photo


def departs_near_home(observation: FareObservation) -> bool:
    """Odlétá se z letiště v dosahu ČR? Jen takové nabídky se posílají.

    Jednosměrky z přestupních uzlů (Singapur → Manila) a lety zpět
    (Bangkok → Praha) se sbírají jako stavební kameny kombinovaných letů,
    samy o sobě ale pro čtenáře z ČR nabídkou nejsou.
    """
    return observation.origin in ORIGIN_ACCESS_COST_CZK


def long_haul_origin_now(now: datetime | None = None) -> str:
    """Které letiště se tuto hodinu prohledává na dálkové lety.

    78 cílů × 7 letišť by bylo přes 500 dotazů za hodinu — to by Travelpayouts
    nejspíš zablokoval. Letiště se proto střídají po hodinách: každé přijde na
    řadu zhruba 3× denně, což stačí, protože data Travelpayouts jsou z cache
    a mění se v řádu hodin až dní.

    Každou druhou hodinu je to Praha: odlety z Česka mají přednost a GitHub
    plánované běhy často vynechává (koncem prosince 2026 jich prošly 3 denně),
    takže by se na ni v prostém střídání dostalo jednou za dva dny.
    """
    moment = now or datetime.now(timezone.utc)
    hours_since_epoch = int(moment.timestamp() // 3600)
    if hours_since_epoch % 2:
        return "PRG"
    others = [origin for origin in LONG_HAUL_ORIGINS if origin != "PRG"]
    return others[hours_since_epoch // 2 % len(others)]


def cheapest_and_sensible(
    fares: list[FareObservation], count: int = LONG_HAUL_RESULTS_PER_ROUTE,
) -> list[FareObservation]:
    """`count` nejlevnějších a k nim až `count` dalších, které dávají smysl.

    Zbytek se zahodí, ať databáze zbytečně neroste. Vstup je seřazený podle ceny.
    """
    return fares[:count] + [o for o in fares[count:] if makes_sense(o)][:count]


def collect(
    settings: Settings, origins: list[str], dry_run: bool,
    long_haul: str = "rotate",
) -> int:
    """Projde zdroje a uloží pozorování.

    `long_haul`: "rotate" = dálkové lety z jednoho letiště (střídá se po
    hodinách), "all" = ze všech zadaných letišť v LONG_HAUL_ORIGINS
    (pro ruční testy), "none" = vůbec.
    """
    today = date.today()
    if long_haul == "rotate":
        long_haul_origins = {long_haul_origin_now()}
    elif long_haul == "all":
        long_haul_origins = set(LONG_HAUL_ORIGINS)
    else:
        long_haul_origins = set()
    log.info("dálkové lety tento běh z: %s",
             ", ".join(sorted(long_haul_origins)) or "nikde")
    date_from = today + timedelta(days=MIN_DAYS_AHEAD)
    date_to = today + timedelta(days=SEARCH_WINDOW_DAYS)

    collected: list[FareObservation] = []

    for origin in origins:
        # Ryanair, režim „kamkoliv" — tady se objevují nabídky,
        # o kterých člověk nevěděl, že existují. Po měsících, viz month_windows.
        for window_from, window_to in month_windows(date_from, date_to):
            collected.extend(
                ryanair.fetch_one_way_fares(
                    origin=origin, date_from=window_from, date_to=window_to,
                    currency="EUR",
                )
            )

        # Travelpayouts: co uživatelé Aviasales reálně našli za levné
        if settings.travelpayouts_token:
            collected.extend(
                travelpayouts.fetch_latest_prices(
                    token=settings.travelpayouts_token,
                    origin=origin,
                    marker=settings.travelpayouts_marker,
                )
            )

        # Travelpayouts cíleně: dálkové trasy, které plošný dotaz nikdy nevrátí.
        # Tři dotazy na cíl: zpáteční letenka, jednosměrka tam a jednosměrka
        # zpět. Jednosměrky jsou stavební kameny kombinovaných letů (6. milník):
        # tam do Singapuru, zpátky třeba z Manily.
        if settings.travelpayouts_token and origin in long_haul_origins:
            for destination in LONG_HAUL_TARGETS:
                for leg_from, leg_to, one_way in (
                    (origin, destination, False),
                    (origin, destination, True),
                    (destination, origin, True),
                ):
                    wide = leg_from in CZECH_ORIGINS and not one_way
                    collected.extend(cheapest_and_sensible(
                        travelpayouts.fetch_prices_for_dates(
                            token=settings.travelpayouts_token,
                            origin=leg_from,
                            destination=leg_to,
                            one_way=one_way,
                            limit=(CZECH_LONG_HAUL_FETCH if wide
                                   else LONG_HAUL_RESULTS_PER_ROUTE),
                            marker=settings.travelpayouts_marker,
                        )
                    ))

    # Přestupní uzly: nejlevnější jednosměrky dál po regionu (Singapur → Manila).
    # Jen stavební kameny pro kombinace, samostatně se z nich alert neposílá.
    if settings.travelpayouts_token and long_haul_origins:
        for hub in CONNECTION_HUBS:
            collected.extend(
                travelpayouts.fetch_latest_prices(
                    token=settings.travelpayouts_token,
                    origin=hub,
                    one_way=True,
                    marker=settings.travelpayouts_marker,
                )
            )

    collected = _add_czk(dedupe(collected))
    log.info("celkem %d unikátních pozorování", len(collected))

    if dry_run:
        for obs in sorted(collected, key=lambda o: o.price_czk or 1e9)[:40]:
            print(
                f"  {obs.source:14} {obs.origin}→{obs.destination} "
                f"{obs.depart_date} {obs.price_czk or '?':>8} Kč"
            )
        print(f"\n[dry-run] {len(collected)} pozorování by se uložilo")
        return len(collected)

    store = open_store(settings.database_url, settings.sqlite_path)
    try:
        inserted = store.add_observations(collected)
        pruned = store.prune()
        if pruned:
            log.info("smazáno %d pozorování starších než %d dní", pruned, RETENTION_DAYS)
        log.info("uloženo %d pozorování (celkem v DB: %d)",
                 inserted, store.observation_count())
        return inserted
    finally:
        store.close()


def start_of_local_day(now: datetime | None = None) -> datetime:
    """Dnešní půlnoc v Praze (pro otázku „odešel už dnes ranní souhrn?")."""
    local = (now or datetime.now(timezone.utc)).astimezone(PRAGUE)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def analyze(settings: Settings, notify: bool, hours: int = 24,
            errors_only: bool = False) -> int:
    """Vyhodnotí nedávná pozorování a případně pošle alerty."""
    store: Store = open_store(settings.database_url, settings.sqlite_path)
    sent = 0
    try:
        if errors_only and not store.regular_alert_since(start_of_local_day()):
            # GitHub plánované běhy občas vynechá nebo hodně zpozdí. Když ranní
            # souhrn dnes neodešel, pošle ho nejbližší hodinová kontrola.
            log.warning("ranní souhrn dnes neodešel — posílám ho teď")
            errors_only = False
        home_origins = tuple(ORIGIN_ACCESS_COST_CZK)
        candidates = store.recent_observations(hours=hours, origins=home_origins)
        log.info("vyhodnocuji %d pozorování z posledních %d h",
                 len(candidates), hours)

        # Statistika celé historie jedním dotazem, počítá ji databáze. Vynecháme stejné okno, z jakého bereme
        # kandidáty — jinak by si hodnocená nabídka snižovala vlastní laťku.
        baselines = store.route_baselines_bulk(
            home_origins, exclude_recent_hours=hours,
        )
        log.info("historie: %d tras × měsíců", len(baselines))
        # Na jednu trasu a termín jen nejlepší cena (kandidáti jsou seřazení
        # od nejnižší ceny, první výskyt vyhrává).
        seen_trips: set[tuple[str, str, str, str]] = set()
        deals: list[tuple[FareObservation, Verdict]] = []
        czech_total = czech_sensible = 0

        for obs in sorted(candidates, key=lambda o: o.price_czk or 1e9):
            if not departs_near_home(obs):
                continue  # úsek z přestupního uzlu nebo let zpět, ne nabídka z ČR
            if obs.price_czk is None:
                continue
            if (obs.depart_date - date.today()).days < MIN_DAYS_AHEAD:
                continue

            is_czech = obs.origin in CZECH_ORIGINS
            czech_total += is_czech
            if not makes_sense(obs):
                continue  # levné, ale nikdo by na to nejel (analysis/usefulness.py)

            czech_sensible += is_czech
            trip = (
                obs.origin, obs.destination,
                obs.depart_date.isoformat(),
                obs.return_date.isoformat() if obs.return_date else "oneway",
            )
            if trip in seen_trips:
                continue

            # Zpáteční a jednosměrné letenky mají každá svou historii.
            key = (obs.origin, obs.destination, obs.depart_month, not obs.is_round_trip)
            verdict = score_fare(
                obs,
                baselines.get(key),
                min_history=settings.min_history_observations,
                deal_drop_threshold=settings.deal_drop_threshold,
                error_fare_drop_threshold=settings.error_fare_drop_threshold,
            )
            if not verdict.is_deal:
                continue
            seen_trips.add(trip)
            deals.append((obs, verdict))

        log.info(
            "odlety z Česka: %d cen, %d dává smysl, akce: %s",
            czech_total, czech_sensible,
            ", ".join(f"{o.origin}→{o.destination} {v.score}" for o, v in deals
                      if o.origin in CZECH_ORIGINS) or "žádné",
        )
        # Z desítek akcí vybrat ty, které stojí za to poslat (analysis/selection.py)
        sent_before = store.recent_alerts(days=7)
        chosen = [
            d for d in select_deals(deals, sent_before,
                                    max_per_day=settings.max_alerts_per_day)
            if not store.was_alerted(d[0].fingerprint())  # přesně tahle už odešla
            # hodinová kontrola přes den hlídá jen chyby v ceně; běžné akce
            # chodí jednou denně v ranním souhrnu
            and (d[1].is_error_fare or not errors_only)
        ]
        log.info("akcí celkem %d, k odeslání vybráno %d", len(deals), len(chosen))
        if notify:
            # Bez klíče se kanál tiše přeskočí (nabídky dorazí aspoň jinudy) —
            # proto to musí být ve výpisu běhu na GitHubu dobře vidět.
            for name, value in (("TELEGRAM_BOT_TOKEN", settings.telegram_bot_token),
                                ("ECOMAIL_API_KEY", settings.ecomail_api_key),
                                ("UNSPLASH_ACCESS_KEY", settings.unsplash_access_key)):
                if not value:
                    log.warning("CHYBÍ %s — %s se nepošle/nenačte. Zkontroluj secrets "
                                "v repozitáři robota (Settings → Secrets → Actions).",
                                name, {"TELEGRAM_BOT_TOKEN": "Telegram",
                                       "ECOMAIL_API_KEY": "e-mail",
                                       "UNSPLASH_ACCESS_KEY": "fotky"}[name])

        # Nalezené nabídky: (pozorování, verdikt, letenka, web, fingerprint, telegram_ok)
        found: list[tuple[FareObservation, Verdict, str, str, str, bool]] = []
        photos: dict[str, Photo] = {}
        for obs, verdict in chosen:
            print(format_plain(obs, verdict))
            if not notify:
                continue
            photo = photo_for(store, settings, obs.destination)
            if photo is not None:
                photos[obs.destination] = photo
            place = places.lookup(obs.destination)
            page_links = {
                channel: offer_page_link(
                    obs, settings.site_base_url,
                    store.destination_page_url(obs.destination),
                    campaign=channel, photo=photo,
                    place_name=place.city if place else None,
                    country_name=place.country if place else None,
                    map_query=(f"{place.city}, {place.country}" if place else None),
                )
                for channel in ("telegram", "email")
            }
            page_url = page_links["telegram"]
            # Odkaz na srovnání cen (Aviasales s markerem = provize). Nákup u dopravce
            # doplní formátovače zprávy přes notify.links.airline_link.
            flight_url = aviasales_link(obs, settings.travelpayouts_marker)
            telegram_ok = False
            if settings.telegram_bot_token and settings.telegram_chat_id:
                message = format_telegram(obs, verdict, flight_url, page_url, photo)
                if photo is not None:
                    telegram_ok = telegram.send_photo(
                        settings.telegram_bot_token, settings.telegram_chat_id,
                        photo.url, message,
                    )
                else:
                    telegram_ok = telegram.send_message(
                        settings.telegram_bot_token, settings.telegram_chat_id, message,
                    )
            found.append((obs, verdict, flight_url, page_links["email"],
                          obs.fingerprint(), telegram_ok))

        email_ok = False
        if notify and found and settings.ecomail_api_key:
            subject, html, _ = format_email(
                [(obs, verdict, flight_url, page_url)
                 for obs, verdict, flight_url, page_url, _, _ in found],
                photos=photos,
            )
            stamp = datetime.now(timezone.utc).strftime("%-d. %-m. %Y %H:%M UTC")
            email_ok = mailer.send_campaign(
                settings.ecomail_api_key, settings.alert_email_from,
                settings.ecomail_list_id, settings.ecomail_segment_id,
                title=f"Akční letenky {stamp}",
                subject=subject, html=html,
                reply_to=settings.alert_email_reply_to,
            )

        # Za odeslané se nabídka považuje, když dorazila aspoň jedním kanálem.
        # Když nedorazila nikam, zkusí se to při příštím běhu znovu.
        for obs, verdict, _, _, fingerprint, telegram_ok in found:
            channels = [name for name, ok in
                        (("telegram", telegram_ok), ("email", email_ok)) if ok]
            if channels:
                store.mark_alerted(
                    fingerprint, obs.origin, obs.destination, obs.price_czk,
                    verdict.score, verdict.is_error_fare, "+".join(channels),
                )
                sent += 1

        if not notify:
            print("\n[dry-run] nic se neposlalo, spusť s --notify")
        else:
            log.info("odesláno %d alertů (e-mail: %s)", sent,
                     "ano" if email_ok else "ne")
        return sent
    finally:
        store.close()


def stats(settings: Settings) -> None:
    """Co už je nasbírané — kontrola, jestli má smysl zapínat alerty."""
    store = open_store(settings.database_url, settings.sqlite_path)
    try:
        total = store.observation_count()
        print(f"Pozorování v databázi: {total}")
        print(f"Minimum na trasu pro alerty: {settings.min_history_observations}\n")

        rows = store.route_summary(limit=25)
        if not rows:
            print("Zatím nic. Spusť `collect`.")
            return

        print(f"{'trasa':12} {'pozorování':>11} {'nejnižší':>12}")
        print("-" * 37)
        ready = 0
        for origin, destination, count, lowest in rows:
            mark = "✓" if count >= settings.min_history_observations else " "
            ready += 1 if count >= settings.min_history_observations else 0
            print(f"{mark} {origin}→{destination:<8} {count:>11} {lowest:>9.0f} Kč")
        print(f"\nTras s dostatečnou historií: {ready} z {len(rows)}")
    finally:
        store.close()


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    settings = Settings.from_env()

    parser = argparse.ArgumentParser(
        description="Robot na levné letenky pro Nestůj, cestuj!"
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument(
        "--db", default=None,
        help="cesta k SQLite souboru (ignoruje se, když je DATABASE_URL)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_collect = sub.add_parser("collect", help="posbírat ceny ze zdrojů")
    p_collect.add_argument(
        "--origins", default=",".join(DEFAULT_ORIGINS),
        help="IATA kódy odletových letišť oddělené čárkou",
    )
    p_collect.add_argument("--dry-run", action="store_true",
                           help="jen vypsat, neukládat")
    p_collect.add_argument(
        "--long-haul", choices=("rotate", "all", "none"), default="rotate",
        help="dálkové lety: rotate = jedno letiště za hodinu (výchozí), "
             "all = ze všech velkých letišť, none = vůbec",
    )

    p_analyze = sub.add_parser("analyze", help="vyhodnotit a případně poslat")
    p_analyze.add_argument("--notify", action="store_true",
                           help="skutečně poslat do Telegramu")
    p_analyze.add_argument("--hours", type=int, default=24)
    p_analyze.add_argument("--errors-only", action="store_true",
                           help="poslat jen chyby v ceně (hodinová kontrola přes den)")
    p_analyze.add_argument("--dry-run", action="store_true",
                           help="výchozí chování, uvedeno pro přehlednost")

    sub.add_parser("stats", help="co je nasbírané")

    args = parser.parse_args(argv)
    if args.db:
        settings = replace(settings, sqlite_path=args.db)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)-7s %(name)s: %(message)s",
    )

    try:
        run_command(settings, args)
    except QuotaExceededError as exc:
        # Sám se rozběhne, až se limit obnoví. Kdyby každý hodinový běh skončil
        # chybou, GitHub by majitelce poslal desítky e-mailů denně. Proto hlásí
        # chybu jen ranní souhrn (jednou denně), ostatní běhy jen varují.
        print(f"::warning::Běh přeskočen: {exc}")
        daily_run = args.command == "analyze" and args.notify and not args.errors_only
        return 1 if daily_run else 0
    return 0


def run_command(settings: Settings, args: argparse.Namespace) -> None:
    """Spustí zvolený příkaz."""
    if args.command == "collect":
        origins = [o.strip().upper() for o in args.origins.split(",") if o.strip()]
        collect(settings, origins, dry_run=args.dry_run, long_haul=args.long_haul)
    elif args.command == "analyze":
        analyze(settings, notify=args.notify, hours=args.hours,
                errors_only=args.errors_only)
    elif args.command == "stats":
        stats(settings)


if __name__ == "__main__":
    sys.exit(main())
