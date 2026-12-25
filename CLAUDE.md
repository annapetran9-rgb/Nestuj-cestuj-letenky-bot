# CLAUDE.md — pravidla projektu

Robot, který hledá levné letenky z ČR a okolních letišť do celého světa,
detekuje mimořádné ceny a posílá je do Telegramu a e-mailem.
Součást projektu **Nestůj, cestuj!** (nestuj-cestuj.cz).

Tento soubor je závazný. Když se v něm něco neshoduje s kódem, ptej se — neměň pravidla sám.

---

## Architektonické invarianty

1. **Collector vrací jen `FareObservation`.** Nikdy nic neposílá, nic nehodnotí,
   nic neukládá. Collector = zdroj dat, nic jiného.
2. **Fetch a parse jsou vždy dvě oddělené funkce.** `fetch_*()` sahá na síť,
   `parse_*()` je čistá funkce nad už načteným JSONem. Bez této separace nejde
   psát testy a parsery se rozbijí při každé změně API.
3. **`analysis/` neobsahuje žádné I/O.** Žádná síť, žádná databáze, žádné soubory.
   Jen čisté funkce nad seznamy čísel a `FareObservation`. Proto jsou testovatelné.
4. **Databáze jen přes `storage.base.Store`.** Nikdy nepiš SQL mimo
   `storage/*_store.py`. Změna SQLite → Postgres nesmí znamenat změnu v pipeline.
5. **Nic se neposílá bez deduplikace.** Každý alert má fingerprint
   (`origin|destination|depart|return|price`). Co už bylo odesláno, se neposílá znovu.
   Navíc platí: na jednu trasu a termín jde jen nejlepší cena. Dvě skoro stejné
   nabídky na stejný termín jsou pro čtenáře šum.
6. **Kandidát se nikdy nepočítá do své vlastní historie.** `route_prices` i `route_baselines_bulk` se volají
   s `exclude_recent_hours` rovným okénku, z jakého se berou kandidáti. Kdyby se
   hodnocená nabídka počítala do baseline, snižovala by si sama laťku a výjimečná
   cena by vypadala jako běžná. Tohle je snadné omylem rozbít a projeví se to tím,
   že systém přestane hlásit ty nejlepší nabídky.
7. **Žádný signál sám nestačí na alert.** `DEAL_SCORE_THRESHOLD` je záměrně nad
   hodnotou nejsilnějšího jednotlivého signálu — musí se potkat aspoň dva.
   Hlavní pojistka proti falešným poplachům.

## Pravidla pro data

- **Ceny se ukládají v originální měně** plus přepočet do CZK kurzem ČNB
  z dne pozorování. Nikdy nepřepočítávej zpětně aktuálním kurzem.
- **Žádné alerty, dokud není historie.** Minimum je `MIN_HISTORY_OBSERVATIONS`
  pozorování na trasu (výchozí 30). Bez historie robot nepozná akci od běžné ceny.
  Jediná výjimka je absolutní regionální strop.
- **Cena z Travelpayouts je z cache** (2–7 dní). Do alertu vždy patří čas pozorování
  a věta, že cenu je potřeba ověřit.
- Letiště se vždy drží IATA kódů, velkými písmeny, tři znaky.

## Pravidla pro síť

- **Minimálně 1 sekunda mezi požadavky na stejný host.** Řeší `collectors/http.py`,
  nepřeskakuj ho a nevolej `urllib`/`requests` přímo z collectoru.
- Žádné paralelní stahování. Tento robot nemá spěchat, má běžet dlouho a nenápadně.
- Vždy posílej slušný `User-Agent` s odkazem na projekt.
- Když API vrátí chybu, zaloguj a pokračuj dalším letištěm. Jeden mrtvý endpoint
  nesmí shodit celý běh.

## Bezpečnost a soukromí

- **Tokeny jen z prostředí** (`os.environ`), nikdy v kódu, nikdy v commitu.
  Vzor je v `.env.example`.
- **Databáze odběratelů se nikdy necommituje.** `.gitignore` to hlídá, nerozbíjej ho.
  Repo může být veřejné, data odběratelů ne.
- Odběratelé: double opt-in povinně, odhlášení v každém e-mailu.

## Monetizace — nepřehlédnutelné pravidlo

- **Affiliate odkazy na ubytování nepatří do e-mailu.** Booking má session cookie,
  klik z e-mailu je u ubytování téměř vždy promarněný. E-mail vede na
  `/nabidka/` na vlastním webu, kde je Stay22 mapa.
- E-mail i Telegram mají u každé nabídky jediný odkaz „Zjistit víc" na `/nabidka`
  (rozhodnutí majitelky 7. 12. 2026). Letenky (Aviasales s markerem, dopravce)
  a ubytování (Stay22 mapa + odkazy) jsou až na této stránce.
- E-mail a Telegram mají stejný obsah: typ letenky, trasa, termín, přestupy, cena,
  důvody, poznámka o ověření ceny. Žádná „cena i s dopravou na letiště", žádný
  štítek chyby v ceně, žádné „mění se po hodinách".

## Konvence kódu

- Identifikátory anglicky, komentáře a docstringy česky.
- Python 3.11+, standardní knihovna kdekoliv to jde. Každá nová závislost
  potřebuje důvod — běží to na GitHub Actions, kde se každá instalace platí minutami.
- Type hinty všude.
- **Každý nový collector musí mít fixture test.** Ulož reálnou odpověď API do
  `tests/fixtures/` a testuj parser proti ní. Testy nikdy nesahají na síť.
- Před commitem `pytest`.

## Stav milníků

- [x] 1. Skelet, schéma DB, Ryanair collector, dry-run
- [x] 2. Travelpayouts collector, normalizace
- [x] 3. GitHub Actions cron, sběr dat naprázdno (26. 11. – 7. 12. 2026)
- [x] 4a. Scoring a detekce chybových cen (zbývá verifikace přes SerpApi)
- [x] 5a. Telegram notifier + univerzální stránka `/nabidka` (žije v repu webu: `nabidka.html` + `js/nabidka.js`)
- [x] 5b. E-mailová upozornění jako kampaň v Ecomailu na segment LETENKY (`notify/mailer.py`);
  dokud je v segmentu jen majitelka, chodí jen jí
- [ ] 6. Grafové skládání tras (open-jaw, víceúsekové cesty) — sběr úseků běží od 26. 11. 2026
  (jednosměrky tam/zpět + `CONNECTION_HUBS`), samotné skládání zatím chybí
- [ ] 7. Formulář na webu (přes stávající `api/subscribe.php` webu → Ecomail, preference
  „Levné letenky"), denní souhrn místo e-mailu po každém běhu

- [x] 4b. Výběr nabídek (`analysis/selection.py`): každá destinace 1×, pauza 7 dní,
  max `MAX_ALERTS_PER_DAY` denně, max 2 na region (Evropa 3); chyby v ceně mimo limit.
  Od 25. 12. 2026 (přání majitelky): `analysis/usefulness.py` vyřadí cesty, na které by
  nikdo nejel (přestupy, délka pobytu), polovina míst patří přednostně odletům z Česka,
  jednosměrka nejvýš jedna denně.
  Alerty zapnuté 7. 12. 2026: ráno souhrn, přes den hodinově jen chyby v ceně.

Když dokončíš milník, zaškrtni ho tady.

## Fotky destinací

`collectors/photos.py`: vlastní fotky (`data/own_photos.json`, IATA → URL na webu)
→ uložená fotka (tabulka destination_photos) → hledání na Unsplashi (každá destinace
jen jednou). Podmínky Unsplash API: hotlinking z images.unsplash.com, autor + odkaz
na Unsplash s utm parametry, volat download_location. Na webu musí CSP (img-src
v .htaccess i v nabidka.html) povolovat https://images.unsplash.com.
Anglické názvy měst pro hledání a pro cíle mimo `analysis/airports.py` bere
`collectors/places.py` z veřejného číselníku Travelpayouts.

## Místo v databázi

Bezplatný Neon má 512 MB. Proto: `deep_link` se neukládá, pozorování starší
než `RETENTION_DAYS` (75) se mažou při každém sběru, u dálkových tras se bere
20 termínů. Odhad ustáleného stavu ~400 MB — při růstu nad limit sniž
`RETENTION_DAYS` nebo `LONG_HAUL_RESULTS_PER_ROUTE`.

## Měsíční přenos z databáze

Bezplatný Neon má i měsíční limit přenosu (5 GB) a výpočetního času (100 CU-hodin).
Po vyčerpání databázi zastaví do dalšího zúčtovacího období; stalo se to
23. 12. 2026. Proto: statistiku historie počítá databáze (`route_baselines_bulk`),
nikdy nestahuj celou historii do Pythonu. Při vyčerpaném limitu běhy končí jen
varováním, chybou skončí jednou denně ranní souhrn.

## Co zatím chybí a ví se o tom

- `notify/links.py` — formát affiliate odkazu je potřeba ověřit v Travelpayouts
  dashboardu, výchozí šablona je odhad.
- Stránka `/nabidka` je v repu webu (Nestůj, cestuj web), ne tady. Ubytování řeší
  odkazy na Booking/Airbnb/Hostelworld, které Stay22 (letmeallez) po souhlasu s cookies
  převede na provizní. Odkaz na letenku si stránka skládá sama — z URL ho nikdy nebere.
- `worker/` — zastaralý stub (Cloudflare + Brevo). Web už má přihlašování do Ecomailu
  v `api/subscribe.php`, 7. milník půjde tudy; worker lze smazat.
- `analysis/distance.py` — souřadnice jen pro vybraná letiště, rozšiřuj podle potřeby.
- `tests/fixtures/` — obě fixtures jsou ručně sestavené, ne reálné odpovědi API.
  Až to půjde, nahraď je skutečnou odpovědí Ryanairu a Travelpayouts.
- `collectors/travelpayouts.py` — `/get_latest_prices` vrací jiné názvy polí
  než `/prices_for_dates` (`depart_date`, `value`, `number_of_changes`),
  ověřeno proti živému API 26. 11. 2026. Reálná fixture zatím chybí.
