"""Odkazy do alertů — affiliate i vlastní web.

Zásadní pravidlo projektu (viz CLAUDE.md): **affiliate odkazy na ubytování
nepatří do e-mailu.** Booking má session cookie, takže klik z e-mailu je
u ubytování téměř vždy promarněný — člověk řeší hotel za dva dny, ne v tu
minutu. E-mail proto vede na vlastní `/nabidka`, kde je Stay22 mapa a kde
cookie funguje ve chvíli, kdy ubytování skutečně řeší.

Z toho plyne, co se tady staví:
* odkaz na letenku → affiliate (Travelpayouts), provize hned,
* odkaz na vlastní web → `/nabidka` s parametry, dokud nemá destinace stránku.
"""
from __future__ import annotations

from datetime import date
from urllib.parse import urlencode

from analysis.airports import airport
from collectors.base import FareObservation
from collectors.photos import Photo

AVIASALES_SEARCH = "https://www.aviasales.com/search"


def aviasales_link(observation: FareObservation, marker: str) -> str:
    """Affiliate odkaz do vyhledávání Aviasales.

    Formát hledání je `PRG1403MNL28031`: odlet + DDMM + cíl + DDMM + počet osob.

    TODO: ověř si přesnou podobu odkazu ve svém Travelpayouts dashboardu —
    u některých kampaní se používá redirect přes tp.media. Tohle je funkční
    základ, ne poslední slovo.
    """
    out = observation.depart_date.strftime("%d%m")
    path = f"{observation.origin}{out}{observation.destination}"
    if observation.return_date:
        path += observation.return_date.strftime("%d%m")
    path += "1"  # jeden dospělý

    url = f"{AVIASALES_SEARCH}/{path}"
    return f"{url}?marker={marker}" if marker else url


def flight_link(observation: FareObservation, marker: str = "") -> str:
    """Nejlepší dostupný odkaz na letenku.

    U Ryanairu vede přímo na ryanair.com (affiliate program nemají), u ostatních
    na Aviasales s markerem.
    """
    if observation.source == "ryanair":
        return observation.deep_link or aviasales_link(observation, marker)
    if marker:
        return aviasales_link(observation, marker)
    return observation.deep_link or aviasales_link(observation, marker)


def offer_page_link(
    observation: FareObservation,
    site_base_url: str,
    destination_page_url: str | None = None,
    campaign: str = "telegram",
    photo: "Photo | None" = None,
    place_name: str | None = None,
    country_name: str | None = None,
    map_query: str | None = None,
) -> str:
    """Odkaz na vlastní web — stránka destinace, nebo univerzální `/nabidka`.

    Dokud destinace nemá vlastní stránku, posílá se na `/nabidka` s parametry.
    Jedna stránka obslouží celý svět, takže monetizace funguje od první nabídky
    a nemusí se čekat na vybudování sekce Destinace.
    """
    utm = {
        "utm_source": campaign,
        "utm_medium": "alert",
        "utm_campaign": "levne-letenky",
    }

    if destination_page_url:
        joiner = "&" if "?" in destination_page_url else "?"
        return f"{destination_page_url}{joiner}{urlencode(utm)}"

    info = airport(observation.destination)
    params = {
        "misto": info.name if info else (place_name or observation.destination),
        "iata": observation.destination,
        "zeme": info.country if info else (country_name or ""),
        "odlet": observation.origin,
        # kód dopravce pro tlačítko „Koupit u dopravce" (stránka si ho ověří sama)
        # u letu s přestupem se neposílá: jedna aerolinka celou cestu prodávat nemusí
        "dopravce": ("FR" if observation.source == "ryanair"
                     else "" if observation.transfers else (observation.airline or "")),
        "od": observation.depart_date.isoformat(),
        **(
            {"do": observation.return_date.isoformat()}
            if observation.return_date else {}
        ),
        **(
            {"cena": int(observation.price_czk)}
            if observation.price_czk else {}
        ),
        **utm,
    }
    if map_query:
        params["mapa"] = map_query  # „Bangkok, Thailand" pro mapu ubytování Stay22
    if photo is not None:
        # stránka si adresy ověří (jen images.unsplash.com a nestuj-cestuj.cz)
        params.update({"foto": photo.url, "foto_autor": photo.author,
                       "foto_odkaz": photo.author_url})
    clean = {k: v for k, v in params.items() if v != ""}
    return f"{site_base_url}/nabidka?{urlencode(clean)}"


# --------------------------------------------------------------------------
# Nákup přímo u dopravce
# --------------------------------------------------------------------------
# Lidé mají kupovat přímo u aerolinky (jistota při změnách a u chyb v ceně),
# Aviasales zůstává jako „Porovnat ceny" — tam je provize přes marker.
#
# U Ryanairu, Wizz Airu a easyJetu známe odkaz rovnou na vyhledávání letu
# (ověřeno v prohlížeči 26. 11. 2026). U ostatních vede odkaz na web aerolinky,
# kde si člověk let vyhledá sám. Neznámá aerolinka → tlačítko se neukáže.

#: IATA kód → (název, web). Kořenové domény přesměrují na českou verzi samy.
AIRLINES: dict[str, tuple[str, str]] = {
    "FR": ("Ryanair", "https://www.ryanair.com/cz/cs"),
    "W6": ("Wizz Air", "https://wizzair.com/cs-cz"),
    "W4": ("Wizz Air", "https://wizzair.com/cs-cz"),
    "W9": ("Wizz Air", "https://wizzair.com/cs-cz"),
    "5W": ("Wizz Air", "https://wizzair.com/cs-cz"),
    "U2": ("easyJet", "https://www.easyjet.com/cs"),
    "EC": ("easyJet", "https://www.easyjet.com/cs"),
    "DS": ("easyJet", "https://www.easyjet.com/cs"),
    "QS": ("Smartwings", "https://www.smartwings.com"),
    "EW": ("Eurowings", "https://www.eurowings.com"),
    "VY": ("Vueling", "https://www.vueling.com"),
    "HV": ("Transavia", "https://www.transavia.com"),
    "PC": ("Pegasus", "https://www.flypgs.com"),
    "LS": ("Jet2", "https://www.jet2.com"),
    "DY": ("Norwegian", "https://www.norwegian.com"),
    "D8": ("Norwegian", "https://www.norwegian.com"),
    "LH": ("Lufthansa", "https://www.lufthansa.com"),
    "OS": ("Austrian Airlines", "https://www.austrian.com"),
    "LX": ("Swiss", "https://www.swiss.com"),
    "LO": ("LOT", "https://www.lot.com"),
    "KL": ("KLM", "https://www.klm.com"),
    "AF": ("Air France", "https://www.airfrance.com"),
    "BA": ("British Airways", "https://www.britishairways.com"),
    "IB": ("Iberia", "https://www.iberia.com"),
    "TP": ("TAP Air Portugal", "https://www.flytap.com"),
    "AY": ("Finnair", "https://www.finnair.com"),
    "SK": ("SAS", "https://www.flysas.com"),
    "A3": ("Aegean", "https://www.aegeanair.com"),
    "JU": ("Air Serbia", "https://www.airserbia.com"),
    "TK": ("Turkish Airlines", "https://www.turkishairlines.com"),
    "QR": ("Qatar Airways", "https://www.qatarairways.com"),
    "EK": ("Emirates", "https://www.emirates.com"),
    "EY": ("Etihad", "https://www.etihad.com"),
    "FZ": ("flydubai", "https://www.flydubai.com"),
    "WY": ("Oman Air", "https://www.omanair.com"),
    "ET": ("Ethiopian Airlines", "https://www.ethiopianairlines.com"),
    "MS": ("EgyptAir", "https://www.egyptair.com"),
    "AT": ("Royal Air Maroc", "https://www.royalairmaroc.com"),
    "SQ": ("Singapore Airlines", "https://www.singaporeair.com"),
    "CX": ("Cathay Pacific", "https://www.cathaypacific.com"),
    "TG": ("Thai Airways", "https://www.thaiairways.com"),
    "MH": ("Malaysia Airlines", "https://www.malaysiaairlines.com"),
    "VN": ("Vietnam Airlines", "https://www.vietnamairlines.com"),
    "PR": ("Philippine Airlines", "https://www.philippineairlines.com"),
    "GA": ("Garuda Indonesia", "https://www.garuda-indonesia.com"),
    "UL": ("SriLankan Airlines", "https://www.srilankan.com"),
    "AI": ("Air India", "https://www.airindia.com"),
    "KE": ("Korean Air", "https://www.koreanair.com"),
    "NH": ("ANA", "https://www.ana.co.jp"),
    "JL": ("Japan Airlines", "https://www.jal.co.jp"),
    "UA": ("United", "https://www.united.com"),
    "DL": ("Delta", "https://www.delta.com"),
    "AA": ("American Airlines", "https://www.aa.com"),
    "AC": ("Air Canada", "https://www.aircanada.com"),
    "LA": ("LATAM", "https://www.latamairlines.com"),
}


def _wizz_link(obs: FareObservation) -> str:
    back = obs.return_date.isoformat() if obs.return_date else "null"
    return (
        "https://wizzair.com/cs-cz/booking/select-flight/"
        f"{obs.origin}/{obs.destination}/{obs.depart_date.isoformat()}/{back}/1/0/0/null"
    )


def _easyjet_link(obs: FareObservation) -> str:
    params = {
        "lang": "CS", "dep": obs.origin, "dest": obs.destination,
        "dd": obs.depart_date.isoformat(), "apax": 1, "cpax": 0, "ipax": 0,
    }
    if obs.return_date:
        params["rd"] = obs.return_date.isoformat()
    return "https://www.easyjet.com/deeplink?" + urlencode(params)


def airline_link(observation: FareObservation) -> tuple[str, str] | None:
    """(název dopravce, odkaz) pro nákup napřímo, nebo None když dopravce neznáme."""
    code = (observation.airline or "").upper()
    if observation.source == "ryanair":
        code = "FR"
    if code not in AIRLINES:
        return None
    name, homepage = AIRLINES[code]
    if code == "FR":
        from collectors.ryanair import booking_link

        return name, booking_link(observation.origin, observation.destination,
                                  observation.depart_date, observation.return_date)
    if name == "Wizz Air":
        return name, _wizz_link(observation)
    if name == "easyJet":
        return name, _easyjet_link(observation)
    return name, homepage
