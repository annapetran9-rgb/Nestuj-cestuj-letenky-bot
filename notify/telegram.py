"""Odesílání do Telegramu.

Nejrychlejší a nejlevnější kanál: zdarma, bez schvalování šablon, doručení
v řádu sekund. U chybových cen, které platí někdy jen hodiny, rozhoduje
rychlost víc než cokoliv jiného — proto je tohle první kanál, ne e-mail.
"""
from __future__ import annotations

import html
import json
import re
import logging
import urllib.error
import urllib.parse
import urllib.request

from config import USER_AGENT

log = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"


#: Telegram povoluje u fotky popisek nejvýš 1024 znaků (počítá se bez HTML značek,
#: tady s rezervou včetně nich).
CAPTION_LIMIT = 1024


def send_photo(bot_token: str, chat_id: str, photo_url: str, caption: str) -> bool:
    """Pošle fotku s popiskem. Když to nejde (dlouhý text, nedostupný obrázek),
    pošle aspoň obyčejnou textovou zprávu — nabídka nesmí kvůli fotce propadnout."""
    if not bot_token or not chat_id:
        log.warning("Telegram není nastavený (chybí token nebo chat ID)")
        return False
    # Telegram počítá limit z viditelného textu — adresy v odkazech se nepočítají.
    # Dřív se počítaly a dlouhé odkazy shodily fotku na obyčejnou zprávu.
    visible = html.unescape(re.sub(r"<[^>]+>", "", caption))
    if len(visible) <= CAPTION_LIMIT:
        payload = urllib.parse.urlencode({
            "chat_id": chat_id, "photo": photo_url, "caption": caption,
            "parse_mode": "HTML",
        }).encode()
        request = urllib.request.Request(
            f"{API_BASE}/bot{bot_token}/sendPhoto", data=payload,
            headers={"User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                if json.loads(response.read().decode()).get("ok"):
                    return True
        except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as exc:
            log.warning("Telegram fotka selhala (%s), posílám text", exc)
    return send_message(bot_token, chat_id, caption, disable_preview=True)


def send_message(
    bot_token: str,
    chat_id: str,
    text: str,
    disable_preview: bool = True,
) -> bool:
    """Pošle zprávu. Vrací True při úspěchu, jinak zaloguje a vrátí False."""
    if not bot_token or not chat_id:
        log.warning("Telegram není nastavený (chybí token nebo chat ID)")
        return False

    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true" if disable_preview else "false",
    }).encode()

    request = urllib.request.Request(
        f"{API_BASE}/bot{bot_token}/sendMessage",
        data=payload,
        headers={"User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode())
        if not result.get("ok"):
            log.error("Telegram odmítl zprávu: %s", result.get("description"))
            return False
        return True
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as exc:
        log.error("Telegram selhal: %s", exc)
        return False
