"""E-mailová upozornění jako kampaň v Ecomailu.

Proč kampaň a ne transakční e-mail: všichni odběratelé dostávají stejný
obsah, takže stačí obyčejná kampaň na segment LETENKY ve stávajícím seznamu
odběratelů. Přihlašování, double opt-in, odhlašování a GDPR řeší Ecomail.
Dokud je v segmentu jen majitelka webu, chodí upozornění jen jí — přechod
na ostrý provoz znamená jen to, že do segmentu začnou přibývat lidé.

Postup podle API Ecomailu (docs.ecomail.cz): POST /campaigns vytvoří koncept,
POST /campaigns/{id}/send ho zařadí do fronty k odeslání.

Pravidlo z CLAUDE.md: do e-mailu patří jen odkaz na letenku a odkaz
na vlastní web. Affiliate odkazy na ubytování ne.
"""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any

from config import USER_AGENT

log = logging.getLogger(__name__)

API_BASE = "https://api2.ecomailapp.cz"
SENDER_NAME = "Nestůj, cestuj!"


def build_campaign(
    title: str,
    subject: str,
    html: str,
    sender_email: str,
    list_id: int,
    segment_id: str,
    reply_to: str = "",
) -> dict[str, Any]:
    """Tělo požadavku na vytvoření kampaně. Čistá funkce, kvůli testům.

    Odesílá se ze subdomény ověřené v Ecomailu (letenky@novinky.…), kde žádná
    schránka není — odpovědi proto míří na `reply_to` (info@…).
    """
    return {
        "title": title,
        "from_name": SENDER_NAME,
        "from_email": sender_email,
        "reply_to": reply_to or sender_email,
        "subject": subject,
        "html_text": html,
        "recepient_lists": {
            "segments": [{"id": segment_id, "list": list_id}],
        },
        # Chytré doručování by mohlo upozornění přeskočit, když odběratel
        # dostal nedávno newsletter. U akční letenky rozhoduje čas, proto vypnuto.
        "smart_delivery": {"sending_policy_id": "unlimited"},
    }


def _post(api_key: str, path: str, body: dict[str, Any] | None = None) -> Any:
    request = urllib.request.Request(
        f"{API_BASE}{path}",
        data=json.dumps(body or {}).encode(),
        method="POST",
        headers={
            "key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read().decode()
    return json.loads(raw) if raw else None


def send_campaign(
    api_key: str,
    sender_email: str,
    list_id: str | int,
    segment_id: str,
    title: str,
    subject: str,
    html: str,
    reply_to: str = "",
) -> bool:
    """Vytvoří a odešle kampaň na segment. True při úspěchu, jinak zaloguje a False."""
    if not (api_key and sender_email and list_id and segment_id):
        log.warning("e-mail není nastavený (chybí ECOMAIL_API_KEY, ALERT_EMAIL_FROM, "
                    "ECOMAIL_LIST_ID nebo ECOMAIL_SEGMENT_ID)")
        return False
    try:
        payload = build_campaign(title, subject, html, sender_email,
                                 int(list_id), segment_id, reply_to)
    except ValueError:
        log.error("ECOMAIL_LIST_ID musí být číslo, je %r", list_id)
        return False

    try:
        created = _post(api_key, "/campaigns", payload)
        campaign_id = (created or {}).get("id")
        if not campaign_id:
            log.error("Ecomail nevrátil ID kampaně: %s", str(created)[:300])
            return False
        _post(api_key, f"/campaigns/{campaign_id}/send")
        log.info("Ecomail: kampaň %s odeslána na segment %s", campaign_id, segment_id)
        return True
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        log.error("Ecomail odmítl kampaň (%s): %s", exc.code, detail)
        return False
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        log.error("Ecomail selhal: %s", exc)
        return False
