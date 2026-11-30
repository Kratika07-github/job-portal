"""
The country of a job, read from its location text and allowed countries, for the country filter on the portal.

  country_of("Brookshire, TX, US, 77423")            -> "United States"
  country_of("Bengaluru, IND-29, IND, 560035")       -> "India"
  country_of("Plano, TX")                            -> "United States"
  country_of("Montreal, QC, CA, H3A 0A8")            -> "Canada"
  country_of("Remote", "USA, Canada")                -> "Multiple"
  country_of("Remote")                               -> None (not known)

  python -m app.ingest.countries --backfill          # fill the country of jobs stored before this existed
"""

from __future__ import annotations

import re

MULTIPLE = "Multiple"

# canonical name -> (ISO2, ISO3, other names)
COUNTRIES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "United States": ("US", "USA", ("united states of america", "u.s.a.", "u.s.")),
    "Canada": ("CA", "CAN", ()),
    "Mexico": ("MX", "MEX", ("méxico",)),
    "Brazil": ("BR", "BRA", ("brasil",)),
    "Argentina": ("AR", "ARG", ()),
    "Chile": ("CL", "CHL", ()),
    "Colombia": ("CO", "COL", ()),
    "Costa Rica": ("CR", "CRI", ()),
    "Peru": ("PE", "PER", ()),
    "United Kingdom": ("GB", "GBR", ("uk", "u.k.", "great britain", "england", "scotland", "northern ireland")),
    "Ireland": ("IE", "IRL", ()),
    "Germany": ("DE", "DEU", ("deutschland",)),
    "France": ("FR", "FRA", ()),
    "Spain": ("ES", "ESP", ("españa",)),
    "Portugal": ("PT", "PRT", ()),
    "Italy": ("IT", "ITA", ("italia",)),
    "Netherlands": ("NL", "NLD", ("the netherlands", "holland")),
    "Belgium": ("BE", "BEL", ()),
    "Switzerland": ("CH", "CHE", ()),
    "Austria": ("AT", "AUT", ()),
    "Sweden": ("SE", "SWE", ()),
    "Norway": ("NO", "NOR", ()),
    "Denmark": ("DK", "DNK", ()),
    "Finland": ("FI", "FIN", ()),
    "Poland": ("PL", "POL", ("polska",)),
    "Czech Republic": ("CZ", "CZE", ("czechia",)),
    "Hungary": ("HU", "HUN", ()),
    "Romania": ("RO", "ROU", ()),
    "Bulgaria": ("BG", "BGR", ()),
    "Greece": ("GR", "GRC", ()),
    "Turkey": ("TR", "TUR", ("türkiye", "turkiye")),
    "Ukraine": ("UA", "UKR", ()),
    "Israel": ("IL", "ISR", ()),
    "United Arab Emirates": ("AE", "ARE", ("uae", "dubai", "abu dhabi")),
    "Saudi Arabia": ("SA", "SAU", ("ksa",)),
    "Qatar": ("QA", "QAT", ()),
    "Egypt": ("EG", "EGY", ()),
    "South Africa": ("ZA", "ZAF", ()),
    "Nigeria": ("NG", "NGA", ()),
    "Kenya": ("KE", "KEN", ()),
    "India": ("IN", "IND", ("bharat",)),
    "Pakistan": ("PK", "PAK", ()),
    "Sri Lanka": ("LK", "LKA", ()),
    "Bangladesh": ("BD", "BGD", ()),
    "China": ("CN", "CHN", ("prc",)),
    "Hong Kong": ("HK", "HKG", ()),
    "Taiwan": ("TW", "TWN", ()),
    "Japan": ("JP", "JPN", ()),
    "South Korea": ("KR", "KOR", ("korea", "republic of korea")),
    "Singapore": ("SG", "SGP", ()),
    "Malaysia": ("MY", "MYS", ()),
    "Philippines": ("PH", "PHL", ()),
    "Indonesia": ("ID", "IDN", ()),
    "Thailand": ("TH", "THA", ()),
    "Vietnam": ("VN", "VNM", ("viet nam",)),
    "Australia": ("AU", "AUS", ()),
    "New Zealand": ("NZ", "NZL", ()),
    "Luxembourg": ("LU", "LUX", ()),
    "Cyprus": ("CY", "CYP", ()),
    "Serbia": ("RS", "SRB", ()),
    "Croatia": ("HR", "HRV", ()),
    "Slovenia": ("SI", "SVN", ()),
    "Slovakia": ("SK", "SVK", ()),
    "Estonia": ("EE", "EST", ()),
    "Latvia": ("LV", "LVA", ()),
    "Lithuania": ("LT", "LTU", ()),
    "Iceland": ("IS", "ISL", ()),
    "Armenia": ("AM", "ARM", ()),
    "Kazakhstan": ("KZ", "KAZ", ()),
    "Jordan": ("JO", "JOR", ()),
    "Lebanon": ("LB", "LBN", ()),
    "Morocco": ("MA", "MAR", ()),
    "Algeria": ("DZ", "DZA", ()),
    "Tunisia": ("TN", "TUN", ()),
    "Senegal": ("SN", "SEN", ()),
    "Namibia": ("NA", "NAM", ()),
    "Mauritius": ("MU", "MUS", ()),
    "Ecuador": ("EC", "ECU", ()),
    "Guatemala": ("GT", "GTM", ()),
    "El Salvador": ("SV", "SLV", ()),
    "Nicaragua": ("NI", "NIC", ()),
    "Dominican Republic": ("DO", "DOM", ()),
    "Barbados": ("BB", "BRB", ()),
    "Uruguay": ("UY", "URY", ()),
}
# Puerto Rico is part of the United States here (its jobs are US jobs)
_US_PLACES = ("puerto rico",)

# big cities alone ("London", "Bengaluru", "NYC - Hybrid") -> country; used only when nothing else names a country.
# Names shared by big cities in two countries (Cambridge, Birmingham, Manchester, Valencia ...) are left out.
CITIES: dict[str, tuple[str, ...]] = {
    "United States": ("new york", "nyc", "san francisco", "bay area", "los angeles", "chicago", "austin", "seattle", "boston",
                      "atlanta", "dallas", "houston", "denver", "charlotte", "san jose", "palo alto", "mountain view",
                      "sunnyvale", "menlo park", "san diego", "detroit", "phoenix", "miami", "philadelphia", "pittsburgh",
                      "salt lake city", "bellevue", "redmond", "el segundo", "cleveland", "evendale", "niskayuna",
                      "scotts valley", "san carlos", "grand rapids", "charleston", "minneapolis", "st. louis", "nashville",
                      "raleigh", "durham", "tampa", "orlando", "jacksonville", "indianapolis", "columbus, oh", "cincinnati",
                      "kansas city", "baltimore", "washington dc", "washington, d.c.", "arlington, va", "mclean", "reston",
                      "plano", "irving", "san antonio", "fort worth", "las vegas", "portland, or", "sacramento", "oakland",
                      "irvine", "santa clara", "honolulu", "anchorage", "milwaukee", "omaha", "boise", "albuquerque",
                      "tucson", "louisville", "memphis", "new orleans", "richmond, va", "hartford", "providence",
                      "mesa", "kettering", "greenville", "woonsocket", "lansdale"),
    "United Kingdom": ("london", "belfast", "norwich", "edinburgh", "glasgow", "bristol", "leeds", "liverpool", "reading",
                       "cardiff", "newcastle"),
    "Germany": ("berlin", "munich", "münchen", "hamburg", "frankfurt", "düsseldorf", "dusseldorf", "cologne", "köln",
                "stuttgart", "manching", "donauwörth", "bremen", "leipzig", "dresden", "nuremberg"),
    "France": ("paris", "toulouse", "marseille", "lyon", "nice", "nantes", "saint nazaire", "saint-nazaire", "bordeaux",
               "lille", "le mans", "rochefort", "lorient", "bayonne", "angers", "tours", "biarritz", "reims", "agen",
               "montpellier", "annecy", "méaulte", "meaulte", "marignane", "rennes", "grenoble", "strasbourg"),
    "Spain": ("madrid", "barcelona", "getafe", "seville", "sevilla", "bilbao", "malaga", "málaga"),
    "India": ("bengaluru", "bangalore", "mumbai", "gurugram", "gurgaon", "pune", "hyderabad", "chennai", "noida",
              "new delhi", "delhi", "kolkata", "hinjewadi", "ahmedabad", "kochi", "coimbatore", "chandigarh", "jaipur",
              "mysuru", "mysore", "trivandrum", "thiruvananthapuram", "indore", "nagpur", "bhubaneswar", "vadodara"),
    "Canada": ("toronto", "montreal", "montréal", "ottawa", "vancouver", "calgary", "edmonton", "mississauga", "waterloo",
               "winnipeg", "halifax", "quebec city"),
    "Netherlands": ("amsterdam", "rotterdam", "utrecht", "eindhoven", "the hague"),
    "Australia": ("sydney", "melbourne", "brisbane", "perth", "adelaide", "canberra"),
    "Japan": ("tokyo", "osaka", "yokohama"),
    "Brazil": ("são paulo", "sao paulo", "rio de janeiro", "petropolis", "petrópolis", "belo horizonte", "curitiba"),
    "Poland": ("warsaw", "warszawa", "gdansk", "gdańsk", "krakow", "kraków", "wroclaw", "wrocław", "poznan", "łódź"),
    "Sweden": ("stockholm", "gothenburg", "göteborg", "malmö", "malmo"),
    "Thailand": ("bangkok",),
    "Argentina": ("buenos aires",),
    "Ireland": ("dublin", "cork", "galway"),
    "New Zealand": ("auckland", "wellington"),
    "Czech Republic": ("prague", "praha", "brno"),
    "Israel": ("tel aviv", "haifa", "jerusalem"),
    "Philippines": ("manila", "makati", "cebu", "taguig"),
    "Romania": ("bucharest", "cluj"),
    "Hungary": ("budapest",),
    "Italy": ("milan", "milano", "rome", "roma", "turin", "torino", "champoluc"),
    "South Korea": ("seoul",),
    "Portugal": ("lisbon", "lisboa", "porto"),
    "Denmark": ("copenhagen",),
    "Cyprus": ("limassol", "nicosia"),
    "Malaysia": ("kuala lumpur", "penang"),
    "China": ("shanghai", "beijing", "shenzhen", "guangzhou", "wuxi", "tianjin", "suzhou", "chengdu", "hangzhou"),
    "Switzerland": ("zurich", "zürich", "geneva", "basel", "lausanne"),
    "Austria": ("vienna", "wien"),
    "Norway": ("oslo",),
    "Finland": ("helsinki",),
    "Belgium": ("brussels",),
    "Mexico": ("mexico city", "guadalajara", "monterrey"),
    "Colombia": ("bogota", "bogotá", "medellin", "medellín"),
    "Chile": ("santiago",),
    "Singapore": (),
    "United Arab Emirates": (),
    "Vietnam": ("ho chi minh", "hanoi"),
    "Indonesia": ("jakarta",),
    "Turkey": ("istanbul", "ankara"),
    "Egypt": ("cairo",),
    "South Africa": ("johannesburg", "cape town"),
    "Nigeria": ("lagos",),
    "Kenya": ("nairobi",),
}
# areas that cover several countries
REGIONS = re.compile(r"(?<![a-z])(europe|emea|latam|apac|asia|north america|south america|americas|global|worldwide|"
                     r"anywhere in the world|anywhere)(?![a-z])")

US_STATES = set(("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC "
                 "ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR").split())
US_STATE_NAMES = ("alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida",
                  "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine",
                  "maryland", "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska",
                  "nevada", "new hampshire", "new jersey", "new mexico", "new york", "north carolina", "north dakota", "ohio",
                  "oklahoma", "oregon", "pennsylvania", "rhode island", "south carolina", "south dakota", "tennessee", "texas",
                  "utah", "vermont", "virginia", "washington", "west virginia", "wisconsin", "wyoming", "district of columbia")
CA_PROVINCES = set("AB BC MB NB NL NS NT NU ON PE QC SK YT".split())

ISO2 = {v[0]: k for k, v in COUNTRIES.items()}
ISO3 = {v[1]: k for k, v in COUNTRIES.items()}
_NAMES: list[tuple[re.Pattern, str]] = []
for _name, (_i2, _i3, _others) in COUNTRIES.items():
    for _n in (_name.lower(), *_others):
        _NAMES.append((re.compile(r"(?<![a-z])" + re.escape(_n) + r"(?![a-z])"), _name))
for _n in _US_PLACES:
    _NAMES.append((re.compile(r"(?<![a-z])" + re.escape(_n) + r"(?![a-z])"), "United States"))
_NAMES.sort(key=lambda x: -len(x[0].pattern))  # longest first: "united states of america" before "america"
_CITIES: list[tuple[re.Pattern, str]] = sorted(
    ((re.compile(r"(?<![a-z])" + re.escape(c) + r"(?![a-z])"), country) for country, cities in CITIES.items() for c in cities),
    key=lambda x: -len(x[0].pattern))
# 3-letter codes that are also ordinary words: only trusted as the first word ("CAN DO ..." is not Canada)
_ISO3_AMBIGUOUS = {"CAN", "PER", "ARE", "COL", "CHE", "AUT", "BEL", "ARM", "MAR", "EST", "NAM", "DOM", "SEN", "IND",
                   "MUS"}
_UPPER_WORD = re.compile(r"(?<![A-Za-z])[A-Z]{2,3}(?![A-Za-z])")
# "TX - Houston", "Remote-MO", "KY - Louisville", "US FL JAX 347"
_STATE_FIRST = re.compile(r"^\s*(?:remote\s*-\s*)?([A-Z]{2})\s*-\s*", re.I)
_REMOTE_STATE = re.compile(r"^\s*remote\s*-\s*([A-Z]{2})\s*$", re.I)
# "Mooresville, NC (SSC) 1999", "Anchorage, AK (NE Anchorage) 2955", "Sanford, FL 1657": state, maybe a note, a store number
_STATE_STORE = re.compile(r",\s*([A-Z]{2})\s*(?:\([^)]*\)\s*)?(?:\d{3,5}\b|$)")
_STATE_NAME = re.compile(r"(?<![a-z])(" + "|".join(re.escape(s) for s in US_STATE_NAMES) + r")(?![a-z])")
_TOKEN_SPLIT = re.compile(r"[,;/|()\[\]]+|\s+-\s+|\s{2,}")
_ZIP = re.compile(r"^\d{5}(?:-\d{4})?$")


def _by_name(text: str) -> list[str]:
    low = text.lower()
    found: list[str] = []
    for pattern, name in _NAMES:
        if name not in found and pattern.search(low):
            found.append(name)
    return found


_MORE = re.compile(r"\s*\+\s*\d+\s*more.*$", re.I)  # "Katowice, PL, 40-202 +1 more…"
_POSTAL = re.compile(r"^[A-Z0-9][A-Z0-9 -]{2,9}$")  # a postal code of any country: "110037", "H3A 0A8", "SE1 2AF", "40-202"


def _by_codes(text: str) -> list[str]:
    text = _MORE.sub("", text)
    tokens = [t.strip() for t in _TOKEN_SPLIT.split(text) if t and t.strip()]
    found: list[str] = []

    def add(name: str) -> None:
        if name not in found:
            found.append(name)

    m = _STATE_FIRST.match(text) or _REMOTE_STATE.match(text)
    if m and m.group(1).upper() in US_STATES and (m.group(1).isupper() or text.lower().startswith("remote")):
        add("United States")
    m = _STATE_STORE.search(text)
    if m and m.group(1) in US_STATES:
        add("United States")
    for i, tok in enumerate(tokens):
        word = tok.split("-")[0].strip()  # "IND-29" -> "IND"
        if word in ISO3 and word.isupper():
            add(ISO3[word])
            continue
        if len(word) == 2 and word.isupper():
            before = tokens[i - 1].strip() if i else ""
            after = tokens[i + 1].strip() if i + 1 < len(tokens) else ""
            postal = bool(after) and bool(_POSTAL.match(after)) and any(ch.isdigit() for ch in after)
            # "City, REGION, CC, ZIP": a 2-letter code after a region code is the country
            if i >= 2 and 1 <= len(before) <= 3 and before.isupper() and word in ISO2:
                add(ISO2[word])
            # "New Delhi, National Capital Territory, IN, 110037", "Montréal, Québec, CA, H3A 0A8", "SG, 048583":
            # a country code before a postal code that is not a 5-digit US ZIP
            elif word in ISO2 and postal and not _ZIP.match(after):
                add(ISO2[word])
            # "Amman, JO", "Taguig, PH, 1634", "Cebu City, PH": a country code that is no US state or Canadian province
            elif i >= 1 and word in ISO2 and word not in US_STATES and word not in CA_PROVINCES:
                add(ISO2[word])
            elif word in US_STATES and (i == len(tokens) - 1 or _ZIP.match(tokens[i + 1].strip()) or tokens[i + 1].strip() in ("US", "USA")):
                add("United States")
            elif word in CA_PROVINCES and i == len(tokens) - 1:
                add("Canada")
            elif word in ("US", "UK"):
                add("United States" if word == "US" else "United Kingdom")
        else:
            parts = tok.split()
            if len(parts) == 2 and parts[0] in US_STATES and _ZIP.match(parts[1]):  # "TX 75024"
                add("United States")
            elif i >= 1 and len(parts) >= 2 and parts[0] in US_STATES and (parts[1].isdigit() or parts[1].startswith("(")):
                add("United States")  # "Mooresville, NC (SSC) 1999", "Sanford, FL 1657" (store numbers)
            elif i >= 1 and len(parts) == 2 and parts[0] in US_STATES and parts[1] in ("USA", "US"):
                add("United States")  # "Cambridge, MA USA"
    if not found:  # codes inside a token: "US FL JAX 347", "IND PUNE FL7", "USA Only", "MX-MEX-MUS"
        for j, w in enumerate(_UPPER_WORD.findall(text)):
            if w in ("US", "USA"):
                add("United States")
            elif w == "UK":
                add("United Kingdom")
            elif w in ISO3 and (w not in _ISO3_AMBIGUOUS or (j == 0 and text.strip().startswith(w))):
                add(ISO3[w])
            elif len(w) == 2 and j == 0 and text.strip().startswith(w + "-") and w in ISO2:
                add(ISO2[w])
    return found


def countries_in(text: str | None) -> list[str]:
    if not text or not text.strip():
        return []
    found = _by_name(text)
    for name in _by_codes(text):
        if name not in found:
            found.append(name)
    if not found and _STATE_NAME.search(text.lower()):
        found.append("United States")
    if not found:
        low = text.lower()
        for pattern, country in _CITIES:
            if country not in found and pattern.search(low):
                found.append(country)
    if not found and REGIONS.search(text.lower()):
        found.append(MULTIPLE)
    return found


def country_of(location: str | None, allowed: str | None = None) -> str | None:
    """One country name, "Multiple", or None when the location does not say."""
    for text in (allowed, location):
        found = countries_in(text)
        if len(found) == 1:
            return found[0]
        if MULTIPLE in found:
            return MULTIPLE
        if len(found) > 1:
            return MULTIPLE
    return None


def _each_job(fields: tuple, with_text: bool, batch: int):
    """Yield lists of job documents (id order), with `description` filled from job_texts when asked."""
    from app.mongo import jobsread
    from app.mongo.registry import mdb

    col = mdb()["jobs"]
    last_id = None
    while True:
        flt = {"_id": {"$gt": last_id}} if last_id is not None else {}
        rows = list(col.find(flt, {f: 1 for f in fields}).sort("_id", 1).limit(batch))
        if not rows:
            return
        if with_text:
            texts = jobsread.descriptions([r["_id"] for r in rows])
            for r in rows:
                r["description"] = texts.get(r["_id"])
        last_id = rows[-1]["_id"]
        yield rows


def _write(changes: dict) -> None:
    from pymongo import UpdateOne

    from app.mongo.registry import mdb

    if changes:
        mdb()["jobs"].bulk_write([UpdateOne({"_id": i}, {"$set": v}) for i, v in changes.items()], ordered=False)


def backfill(db=None, batch: int = 2000, log=print) -> int:
    """Fill jobs.country for every stored job (after a rules change). Writes only changed values."""
    done = 0
    for rows in _each_job(("location_raw", "countries_allowed", "country"), False, batch):
        changes = {}
        for r in rows:
            value = country_of(r.get("location_raw"), r.get("countries_allowed"))
            if value != r.get("country"):
                changes[r["_id"]] = {"country": value}
        _write(changes)
        done += len(rows)
        log(f"  {done} jobs done")
    return done


def main() -> int:
    import argparse

    from app.mongo.registry import mdb

    parser = argparse.ArgumentParser(description="Job countries")
    parser.add_argument("--backfill", action="store_true", help="fill the country of every stored job")
    args = parser.parse_args()
    if not args.backfill:
        parser.print_help()
        return 0
    n = backfill()
    rows = mdb()["jobs"].aggregate([{"$group": {"_id": "$country", "n": {"$sum": 1}}}, {"$sort": {"n": -1}}, {"$limit": 15}])
    print(f"Filled the country of {n} jobs. Most common:")
    for r in rows:
        print(f"  {r['_id'] or '(not known)':<24} {r['n']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
