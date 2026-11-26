"""Text alertu.

Tón podle značky Nestůj, cestuj: přirozený, praktický, bez reklamního nadšení.
Žádné „ÚŽASNÁ NABÍDKA!!!" — jen co to je, kolik to stojí a co je potřeba vědět.
"""
from __future__ import annotations

from analysis.airports import airport
from analysis.scoring import Verdict
from collectors.base import FareObservation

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


def format_telegram(
    observation: FareObservation,
    verdict: Verdict,
    flight_url: str,
    page_url: str,
) -> str:
    """Zpráva pro Telegram (HTML parse mode)."""
    destination = airport(observation.destination)
    headline = destination.name if destination else observation.destination
    country = f", {destination.country}" if destination else ""

    if verdict.is_error_fare:
        title = f"⚠️ Možná chyba v ceně: {headline}{country}"
    else:
        title = f"✈️ {headline}{country}"

    lines = [f"<b>{title}</b>", ""]
    lines.append(f"{_place(observation.origin)} → {_place(observation.destination)}")

    if observation.return_date:
        lines.append(
            f"📅 {observation.depart_date.strftime('%-d. %-m.')} – "
            f"{observation.return_date.strftime('%-d. %-m. %Y')}"
            f" ({observation.nights} nocí)"
        )
    else:
        lines.append(
            f"📅 {observation.depart_date.strftime('%-d. %-m. %Y')} (jednosměrný)"
        )

    lines.append(f"💰 <b>{_money(observation.price_czk)}</b>")

    access = verdict.total_cost_czk - (observation.price_czk or 0)
    if access > 0:
        lines.append(
            f"   {_money(verdict.total_cost_czk)} i s dopravou na letiště"
        )

    if observation.transfers:
        lines.append(f"🔁 {observation.transfers}× přestup")

    if verdict.reasons:
        lines.append("")
        lines.extend(f"• {reason}" for reason in verdict.reasons)

    lines.append("")
    lines.append(f'<a href="{flight_url}">Zobrazit letenku</a>')
    lines.append(f'<a href="{page_url}">Kde spát a co vidět</a>')

    source = SOURCE_LABELS.get(observation.source, observation.source)
    observed = observation.observed_at.strftime("%-d. %-m. %H:%M")
    lines.append("")
    lines.append(
        f"<i>Zdroj {source}, cena zjištěna {observed} UTC. "
        f"Ceny se mění po hodinách — ověř si ji, než budeš plánovat dál.</i>"
    )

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

#: Jedna nabídka v e-mailu: pozorování, verdikt, odkaz na letenku, odkaz na web.
EmailDeal = tuple[FareObservation, Verdict, str, str]


def _dates(observation: FareObservation) -> str:
    if observation.return_date:
        return (
            f"{observation.depart_date.strftime('%-d. %-m.')} – "
            f"{observation.return_date.strftime('%-d. %-m. %Y')}"
            f" ({observation.nights} nocí)"
        )
    return f"{observation.depart_date.strftime('%-d. %-m. %Y')} (jednosměrná)"


def _headline(observation: FareObservation) -> str:
    destination = airport(observation.destination)
    if destination is None:
        return observation.destination
    return f"{destination.name}, {destination.country}"


def email_subject(deals: list[EmailDeal]) -> str:
    """Předmět: nejlevnější nabídka napřed, ať je vidět i v náhledu schránky."""
    cheapest = min(deals, key=lambda d: d[0].price_czk or 1e12)
    obs = cheapest[0]
    place = _headline(obs).split(",")[0]
    error = any(d[1].is_error_fare for d in deals)
    prefix = "⚠️ Možná chyba v ceně" if error else "✈️ Akční letenky"
    if len(deals) == 1:
        return f"{prefix}: {place} za {_money(obs.price_czk)}"
    return f"{prefix}: {place} za {_money(obs.price_czk)} a {len(deals) - 1} další"


def format_email(deals: list[EmailDeal]) -> tuple[str, str, str]:
    """(předmět, HTML, prostý text) pro souhrnný e-mail s nabídkami.

    Pravidlo z CLAUDE.md: jen odkaz na letenku a na vlastní web,
    žádné affiliate odkazy na ubytování.
    """
    from html import escape

    ordered = sorted(deals, key=lambda d: (not d[1].is_error_fare, d[0].price_czk or 1e12))

    cards: list[str] = []
    texts: list[str] = []
    for obs, verdict, flight_url, page_url in ordered:
        label = "⚠️ Možná chyba v ceně · " if verdict.is_error_fare else ""
        details = [
            f"{escape(_place(obs.origin))} → {escape(_place(obs.destination))}",
            escape(_dates(obs)),
        ]
        if obs.transfers:
            details.append(f"{obs.transfers}× přestup")
        access = verdict.total_cost_czk - (obs.price_czk or 0)
        price_note = (
            f'<br><span style="color:#666;font-size:13px">'
            f"{_money(verdict.total_cost_czk)} i s dopravou na letiště</span>"
            if access > 0 else ""
        )
        reasons = "".join(
            f'<li style="margin:2px 0">{escape(r)}</li>' for r in verdict.reasons
        )
        source = SOURCE_LABELS.get(obs.source, obs.source)
        observed = obs.observed_at.strftime("%-d. %-m. %H:%M")
        cards.append(f"""
<tr><td style="padding:16px 20px;border-bottom:1px solid #eee">
  <div style="font-size:13px;color:#c0392b;font-weight:600">{label}</div>
  <div style="font-size:18px;font-weight:700;margin:2px 0 6px">{escape(_headline(obs))}</div>
  <div style="font-size:14px;color:#333;line-height:1.5">{'<br>'.join(details)}</div>
  <div style="font-size:22px;font-weight:700;margin:8px 0 2px">{_money(obs.price_czk)}{price_note}</div>
  <ul style="font-size:13px;color:#444;padding-left:18px;margin:8px 0">{reasons}</ul>
  <a href="{escape(flight_url)}" style="display:inline-block;background:#D67230;color:#fff;text-decoration:none;padding:9px 16px;border-radius:6px;font-weight:600;font-size:14px">Zobrazit letenku</a>
  &nbsp;
  <a href="{escape(page_url)}" style="display:inline-block;color:#D67230;text-decoration:none;padding:9px 4px;font-size:14px">Kde spát a co vidět →</a>
  <div style="font-size:12px;color:#888;margin-top:8px">Zdroj {escape(source)}, cena zjištěna {observed} UTC.</div>
</td></tr>""")

        texts.append("\n".join([
            f"{'[MOŽNÁ CHYBA V CENĚ] ' if verdict.is_error_fare else ''}{_headline(obs)}",
            f"{_place(obs.origin)} → {_place(obs.destination)}",
            _dates(obs),
            f"Cena: {_money(obs.price_czk)}"
            + (f" ({_money(verdict.total_cost_czk)} i s dopravou na letiště)" if access > 0 else ""),
            *[f"- {r}" for r in verdict.reasons],
            f"Letenka: {flight_url}",
            f"Kde spát a co vidět: {page_url}",
            f"Zdroj {source}, cena zjištěna {observed} UTC.",
        ]))

    warning = (
        "Ceny se mění po hodinách a některé zdroje mají zpoždění až několik dní. "
        "Než začneš plánovat, ověř si cenu na odkazu."
    )
    html = f"""<!doctype html>
<html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;background:#F4F0E6;font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#222">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F4F0E6;padding:16px 0">
<tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:#fff;border-radius:10px;overflow:hidden">
<tr><td style="padding:18px 20px;background:#304630;color:#fff">
  <div style="font-size:13px;opacity:.85">Nestůj, cestuj!</div>
  <div style="font-size:20px;font-weight:700">Akční letenky</div>
</td></tr>
{''.join(cards)}
<tr><td style="padding:16px 20px;font-size:12px;color:#777;line-height:1.5">
  {escape(warning)}<br><br>
  Tyhle e-maily posílá robot webu <a href="https://nestuj-cestuj.cz" style="color:#777">nestuj-cestuj.cz</a>,
  protože ses přihlásil/a k odběru akčních letenek.
  <a href="*|UNSUB|*" style="color:#777">Odhlásit se</a>
</td></tr>
</table></td></tr></table></body></html>"""

    text = "Akční letenky – Nestůj, cestuj!\n\n" + "\n\n".join(texts) + f"\n\n{warning}\n"
    return email_subject(deals), html, text
