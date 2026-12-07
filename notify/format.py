"""Text alertu.

Tón podle značky Nestůj, cestuj: přirozený, praktický, bez reklamního nadšení.
Žádné „ÚŽASNÁ NABÍDKA!!!" — jen co to je, kolik to stojí a co je potřeba vědět.
"""
from __future__ import annotations

from analysis.airports import airport
from analysis.scoring import Verdict
from collectors.base import FareObservation
from collectors.photos import Photo, unsplash_home
from collectors.places import lookup as place_lookup

SOURCE_LABELS = {
    "ryanair": "Ryanair",
    "travelpayouts": "Aviasales",
}


def _place(iata: str) -> str:
    info = airport(iata)
    if info is None:
        return iata
    return f"{info.name} ({iata})"


def _money(amount: float | None) -> str:
    if amount is None:
        return "?"
    return f"{amount:,.0f}".replace(",", " ") + " Kč"


def transfers_text(n: int) -> str:
    """1 přestup, 2 přestupy, 5 přestupů."""
    if n == 1:
        return "1 přestup"
    if 2 <= n <= 4:
        return f"{n} přestupy"
    return f"{n} přestupů"


def _nights_word(n: int) -> str:
    if n == 1:
        return "noc"
    if 2 <= n <= 4:
        return "noci"
    return "nocí"


def trip_type(observation: FareObservation) -> str:
    """„Zpáteční letenka" / „Jednosměrná letenka" — u každé nabídky musí být jasné."""
    return "Zpáteční letenka" if observation.return_date else "Jednosměrná letenka"


def price_note(observation: FareObservation, verdict: Verdict) -> str:
    """Poznámka pod nabídkou — stejná v e-mailu, na Telegramu i v textové verzi.

    Bez „mění se po hodinách" a bez štítku chyby v ceně (přání majitelky);
    u možné chyby v ceně jen doporučení nekupovat nic nevratného.
    """
    source = SOURCE_LABELS.get(observation.source, observation.source)
    note = (
        f"Cena zjištěna {observed_local(observation)} (zdroj {source}). "
        "Ceny letenek se mění, než začneš plánovat, ověř si ji."
    )
    if verdict.is_error_fare:
        note += " Může jít o chybu v ceně, proto zatím nekupuj nic nevratného."
    return note


def observed_local(observation: FareObservation) -> str:
    """Čas zjištění ceny v českém čase, např. „7. 12. v 11:42"."""
    from zoneinfo import ZoneInfo

    moment = observation.observed_at.astimezone(ZoneInfo("Europe/Prague"))
    return moment.strftime("%-d. %-m. v %H:%M")


def deal_lines(observation: FareObservation, verdict: Verdict) -> list[str]:
    """Údaje o nabídce jako prostý text — společný základ e-mailu i Telegramu."""
    lines = [
        trip_type(observation),
        f"{_place(observation.origin)} → {_place(observation.destination)}",
        _dates(observation),
    ]
    if observation.transfers:
        lines.append(transfers_text(observation.transfers))
    return lines


def format_telegram(
    observation: FareObservation,
    verdict: Verdict,
    flight_url: str,
    page_url: str,
    photo: Photo | None = None,
) -> str:
    """Zpráva pro Telegram (HTML parse mode) — stejné údaje jako karta v e-mailu.

    Fotku posílá telegram.send_photo (tenhle text je pak její popisek).
    `flight_url` se tu už nepoužívá: letenka je na stránce /nabidka.
    """
    trip, route, dates, *rest = deal_lines(observation, verdict)
    lines = [
        f"<b>✈️ {destination_title(observation.destination)}</b>",
        "",
        f"{'↔️' if observation.return_date else '➡️'} <b>{trip}</b>",
        route,
        f"📅 {dates}",
    ]
    if rest:
        lines.append(f"🛬 {rest[0]}")
    lines.append(f"💰 <b>{_money(observation.price_czk)}</b>")
    if verdict.reasons:
        lines.append("")
        lines.extend(f"• {reason}" for reason in verdict.reasons)
    lines.append("")
    lines.append(f'👉 <a href="{page_url}">Zjistit víc</a>')
    lines.append("")
    lines.append(f"<i>{price_note(observation, verdict)}</i>")
    if photo is not None:
        if photo.source == "unsplash":
            lines.append(
                f'<i>Foto: <a href="{photo.author_url}">{photo.author}</a> / '
                f'<a href="{unsplash_home()}">Unsplash</a></i>'
            )
        else:
            lines.append(f"<i>{photo.credit_text}</i>")
    return "\n".join(lines)


def format_plain(
    observation: FareObservation, verdict: Verdict,
    flight_url: str = "", page_url: str = "",
) -> str:
    """Jednoříádkový výpis pro konzoli a dry-run."""
    route = f"{observation.origin}→{observation.destination}"
    dates = observation.depart_date.strftime("%d.%m.")
    if observation.return_date:
        dates += observation.return_date.strftime("-%d.%m.")
    flag = "CHYBA?" if verdict.is_error_fare else "akce"
    return (
        f"[{flag:6}] {route:9} {dates:14} "
        f"{_money(observation.price_czk):>12} "
        f"(skóre {verdict.score:>4}) {'; '.join(verdict.reasons)}"
    )


# --------------------------------------------------------------------------
# E-mail
# --------------------------------------------------------------------------

#: Barvy a fonty webu nestuj-cestuj.cz (css/style.css). Fonty Baloo 2 a Outfit
#: zobrazí Apple Mail a většina mobilních klientů; Gmail a Outlook je neumí
#: a použijí náhradní písmo ze seznamu.
PRIMARY = "#304630"
ACCENT = "#D67230"
BG = "#F4F0E6"
BG_LIGHT = "#FAF8F4"
TEXT = "#1D261D"
MUTED = "#4B5A4B"
FONT_HEADING = "'Baloo 2','Trebuchet MS',Arial,sans-serif"
FONT_BODY = "'Outfit','Helvetica Neue',Helvetica,Arial,sans-serif"
#: Logo z hlavičky webu. WebP zobrazí Apple Mail, Gmail i mobily; až bude na webu
#: nasazené images/logo-nestuj-cestuj-email.png, přepni sem PNG (kvůli Outlooku).
LOGO_URL = "https://nestuj-cestuj.cz/images/logo-nestuj-cestuj.webp"

#: Jedna nabídka v e-mailu: pozorování, verdikt, odkaz na letenku, odkaz na web.
EmailDeal = tuple[FareObservation, Verdict, str, str]


def _dates(observation: FareObservation) -> str:
    if observation.return_date:
        return (
            f"{observation.depart_date.strftime('%-d. %-m.')} – "
            f"{observation.return_date.strftime('%-d. %-m. %Y')}"
            f" ({observation.nights} {_nights_word(observation.nights or 0)})"
        )
    return observation.depart_date.strftime('%-d. %-m. %Y')


def _headline(observation: FareObservation) -> str:
    return destination_title(observation.destination)


def destination_title(iata: str) -> str:
    """„Bangkok Suvarnabhumi, Thajsko"; u cílů mimo náš seznam „Basel, Switzerland"."""
    destination = airport(iata)
    if destination is not None:
        return f"{destination.name}, {destination.country}"
    place = place_lookup(iata, fetch=False)
    if place is not None:
        return f"{place.city}, {place.country}" if place.country else place.city
    return iata


def email_subject(deals: list[EmailDeal]) -> str:
    """Předmět: vždy emoji na začátku a krátký poutavý text.

    Nejzajímavější nabídka napřed (chyba v ceně, jinak nejlevnější),
    ať je vidět i v náhledu schránky na mobilu.
    """
    errors = [d for d in deals if d[1].is_error_fare]
    pool = errors or deals
    obs = min(pool, key=lambda d: d[0].price_czk or 1e12)[0]
    place = _headline(obs).split(",")[0]
    kind = "zpáteční" if obs.return_date else "jednosměrně"
    subject = f"😍 {place} za {_money(obs.price_czk)} {kind}"
    others = len(deals) - 1
    if others == 1:
        subject += " + 1 další akce"
    elif 2 <= others <= 4:
        subject += f" + {others} další akce"
    elif others >= 5:
        subject += f" + {others} dalších akcí"
    return subject


def format_email(
    deals: list[EmailDeal], photos: dict[str, Photo] | None = None,
) -> tuple[str, str, str]:
    """(předmět, HTML, prostý text) pro souhrnný e-mail s nabídkami.

    Každá nabídka má jediné tlačítko „Zjistit víc" na stránku /nabidka, kde je
    odkaz na letenky i ubytování. Žádné affiliate odkazy přímo v e-mailu
    (pravidlo z CLAUDE.md o session cookie u ubytování).
    """
    from html import escape

    ordered = sorted(deals, key=lambda d: (not d[1].is_error_fare, d[0].price_czk or 1e12))

    cards: list[str] = []
    texts: list[str] = []
    for obs, verdict, flight_url, page_url in ordered:
        trip, route, dates, *rest = deal_lines(obs, verdict)
        details = [escape(route), escape(dates), *[escape(r) for r in rest]]
        reasons = "".join(
            f'<li style="margin:3px 0">{escape(r)}</li>' for r in verdict.reasons
        )
        photo = (photos or {}).get(obs.destination)
        photo_html = photo_credit = ""
        if photo is not None:
            credit = (
                f'Foto: <a href="{escape(photo.author_url)}" style="color:{MUTED}">{escape(photo.author)}</a>'
                f' / <a href="{escape(unsplash_home())}" style="color:{MUTED}">Unsplash</a>'
                if photo.source == "unsplash" else escape(photo.credit_text)
            )
            photo_html = (
                f'<tr><td style="padding:0;line-height:0">'
                f'<a href="{escape(page_url)}"><img src="{escape(photo.url)}" width="556" '
                f'alt="{escape(_headline(obs))}" style="display:block;width:100%;max-width:556px;'
                f'height:auto;border:0;border-radius:16px 16px 0 0"></a></td></tr>'
            )
            photo_credit = (
                f'<div style="font-family:{FONT_BODY};font-size:11px;color:{MUTED};margin-top:6px">{credit}</div>'
            )
        cards.append(f"""
<tr><td style="padding:0 20px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#ffffff;border-radius:16px;box-shadow:0 8px 30px rgba(48,70,48,0.06)">
{photo_html}
<tr><td style="padding:22px 22px 20px">
  <div style="font-family:{FONT_BODY};font-size:13px;font-weight:600;letter-spacing:.03em;text-transform:uppercase;color:{ACCENT};margin:0 0 2px">{escape(trip)}</div>
  <div style="font-family:{FONT_HEADING};font-size:24px;line-height:1.15;font-weight:700;color:{PRIMARY};margin:0 0 6px">{escape(_headline(obs))}</div>
  <div style="font-family:{FONT_BODY};font-size:15px;line-height:1.55;color:{TEXT}">{'<br>'.join(details)}</div>
  <div style="font-family:{FONT_HEADING};font-size:32px;line-height:1.1;font-weight:700;color:{PRIMARY};margin:14px 0 0">{_money(obs.price_czk)}</div>
  <ul style="font-family:{FONT_BODY};font-size:14px;line-height:1.45;color:{MUTED};padding-left:18px;margin:12px 0 16px">{reasons}</ul>
  <table role="presentation" cellpadding="0" cellspacing="0"><tr>
    <td style="background:{ACCENT};border-radius:10px;padding:0">
      <a href="{escape(page_url)}" style="display:inline-block;padding:12px 22px;font-family:{FONT_BODY};font-size:15px;font-weight:600;color:#ffffff;text-decoration:none">Zjistit víc</a>
    </td>
  </tr></table>
  <div style="font-family:{FONT_BODY};font-size:12px;line-height:1.5;color:{MUTED};margin-top:14px">{escape(price_note(obs, verdict))}</div>
  {photo_credit}
</td></tr></table>
</td></tr>""")

        texts.append("\n".join([
            f"{_headline(obs)} – {trip}",
            route, dates, *rest,
            f"Cena: {_money(obs.price_czk)}",
            *[f"- {r}" for r in verdict.reasons],
            f"Zjistit víc: {page_url}",
            price_note(obs, verdict),
        ]))

    warning = (
        "Ceny letenek se mění a některé zdroje se aktualizují se zpožděním. "
        "Než začneš plánovat, ověř si cenu na odkazu."
    )
    count = len(ordered)
    intro = (
        "Máme pro tebe novou akční letenku." if count == 1
        else f"Máme pro tebe {count} nové akční letenky." if count < 5
        else f"Máme pro tebe {count} nových akčních letenek."
    )
    html = f"""<!doctype html>
<html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link href="https://fonts.googleapis.com/css2?family=Baloo+2:wght@600;700&family=Outfit:wght@400;500;600&display=swap" rel="stylesheet">
<style>@import url('https://fonts.googleapis.com/css2?family=Baloo+2:wght@600;700&family=Outfit:wght@400;500;600&display=swap');
</style>
</head>
<body style="margin:0;padding:0;background:{BG};font-family:{FONT_BODY};color:{TEXT}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{BG}">
<tr><td align="center" style="padding:20px 10px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:{BG_LIGHT};border-radius:24px;overflow:hidden">
<tr><td style="background:{PRIMARY};padding:22px 22px">
  <table role="presentation" cellpadding="0" cellspacing="0"><tr>
    <td style="padding-right:14px"><img src="{LOGO_URL}" width="56" height="56" alt="Nestůj, cestuj!" style="display:block;border:0"></td>
    <td>
      <div style="font-family:{FONT_BODY};font-size:13px;color:#ffffff;opacity:.8;letter-spacing:.04em">NESTŮJ, CESTUJ!</div>
      <div style="font-family:{FONT_HEADING};font-size:26px;line-height:1.1;font-weight:700;color:#ffffff">Akční letenky</div>
    </td>
  </tr></table>
</td></tr>
<tr><td style="padding:20px 22px 14px;font-family:{FONT_BODY};font-size:15px;color:{MUTED}">{intro}</td></tr>
{''.join(cards)}
<tr><td style="padding:6px 22px 24px;font-family:{FONT_BODY};font-size:12px;line-height:1.6;color:{MUTED}">
  {escape(warning)}<br><br>
  Tento e-mail dostáváš, protože ses na webu <a href="https://nestuj-cestuj.cz" style="color:{PRIMARY}">nestuj-cestuj.cz</a>
  přihlásil/a k odběru akčních letenek.
  <a href="*|UNSUB|*" style="color:{PRIMARY}">Odhlásit se</a>
</td></tr>
</table></td></tr></table></body></html>"""

    text = "Akční letenky – Nestůj, cestuj!\n\n" + "\n\n".join(texts) + f"\n\n{warning}\n"
    return email_subject(deals), html, text
