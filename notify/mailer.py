"""Odesílání e-mailu přes Brevo (transakční API).

Proč Brevo: na něm poběží i odběratelé (7. milník — seznam kontaktů,
double opt-in, odhlašování), takže e-mail se napojuje jen jednou.
Bezplatný tarif = 300 e-mailů denně.

Pravidlo z CLAUDE.md: do e-mailu patří jen odkaz na letenku a odkaz
na vlastní web. Affiliate odkazy na ubytování ne.
"""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

from config import USER_AGENT

log = logging.getLogger(__name__)

BREVO_SEND_URL = "https://api.brevo.com/v3/smtp/email"
SENDER_NAME = "Nestůj, cestuj! – akční letenky"


def build_payload(
    sender_email: str, to_email: str, subject: str, html: str, text: str,
) -> dict:
    """Tělo požadavku pro Brevo. Čistá funkce, kvůli testům."""
    return {
        "sender": {"name": SENDER_NAME, "email": sender_email},
        "to": [{"email": to_email}],
        "subject": subject,
        "htmlContent": html,
        "textContent": text,
    }


def send_email(
    api_key: str,
    sender_email: str,
    to_email: str,
    subject: str,
    html: str,
    text: str,
) -> bool:
    """Pošle e-mail. Vrací True při úspěchu, jinak zaloguje a vrátí False."""
    if not (api_key and sender_email and to_email):
        log.warning("e-mail není nastavený (chybí BREVO_API_KEY, "
                    "ALERT_EMAIL_FROM nebo ALERT_EMAIL_TO)")
        return False

    request = urllib.request.Request(
        BREVO_SEND_URL,
        data=json.dumps(
            build_payload(sender_email, to_email, subject, html, text)
        ).encode(),
        headers={
            "api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            response.read()
        return True
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        log.error("Brevo odmítl e-mail (%s): %s", exc.code, detail)
        return False
    except (urllib.error.URLError, TimeoutError) as exc:
        log.error("Brevo selhal: %s", exc)
        return False
