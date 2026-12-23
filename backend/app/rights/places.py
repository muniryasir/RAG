"""Countries and regions, by the names that contracts and people use for them."""

import re

_EU = """Austria Belgium Bulgaria Croatia Cyprus Czechia Denmark Estonia Finland France Germany Greece Hungary Ireland Italy Latvia
Lithuania Luxembourg Malta Netherlands Poland Portugal Romania Slovakia Slovenia Spain Sweden""".split()
_EUROPE = [*_EU, "United Kingdom", "Norway", "Switzerland", "Iceland", "Liechtenstein", "Albania", "Andorra", "Belarus", "Monaco", "Moldova",
           "Bosnia and Herzegovina", "Montenegro", "North Macedonia", "San Marino", "Serbia", "Ukraine", "Vatican City", "Kosovo"]  # fmt: skip
_AMERICAS = """Argentina|Bahamas|Barbados|Belize|Bolivia|Brazil|Canada|Chile|Colombia|Costa Rica|Cuba|Dominican Republic|Ecuador|El Salvador|
Guatemala|Guyana|Haiti|Honduras|Jamaica|Mexico|Nicaragua|Panama|Paraguay|Peru|Puerto Rico|Suriname|Trinidad and Tobago|United States|Uruguay|
Venezuela"""
_ASIA = """Afghanistan|Armenia|Azerbaijan|Bahrain|Bangladesh|Bhutan|Brunei|Cambodia|China|Georgia|Hong Kong|India|Indonesia|Iran|Iraq|Israel|
Japan|Jordan|Kazakhstan|Kuwait|Kyrgyzstan|Laos|Lebanon|Macau|Malaysia|Maldives|Mongolia|Myanmar|Nepal|North Korea|Oman|Pakistan|Palestine|
Philippines|Qatar|Russia|Saudi Arabia|Singapore|South Korea|Sri Lanka|Syria|Taiwan|Tajikistan|Thailand|Turkey|Turkmenistan|
United Arab Emirates|Uzbekistan|Vietnam|Yemen"""
_AFRICA = """Algeria|Angola|Benin|Botswana|Burkina Faso|Burundi|Cameroon|Chad|Congo|Egypt|Eritrea|Ethiopia|Gabon|Gambia|Ghana|Guinea|
Ivory Coast|Kenya|Lesotho|Liberia|Libya|Madagascar|Malawi|Mali|Mauritania|Mauritius|Morocco|Mozambique|Namibia|Niger|Nigeria|Rwanda|Senegal|
Sierra Leone|Somalia|South Africa|Sudan|Tanzania|Togo|Tunisia|Uganda|Zambia|Zimbabwe"""


def _list(text: str) -> list[str]:
    return [" ".join(x.split()) for x in text.replace("\n", "").split("|")]


# Region: the countries it covers.
_UK = {"England", "Scotland", "Wales", "Northern Ireland"}
_EUROPE_PARTS = {*_EUROPE, *_UK}
_GULF = {"Saudi Arabia", "United Arab Emirates", "Qatar", "Kuwait", "Bahrain", "Oman"}
_SOUTH = {
    "Argentina",
    "Bolivia",
    "Brazil",
    "Chile",
    "Colombia",
    "Ecuador",
    "Guyana",
    "Paraguay",
    "Peru",
    "Suriname",
    "Uruguay",
    "Venezuela",
}
_CENTRAL = {"Belize", "Costa Rica", "El Salvador", "Guatemala", "Honduras", "Nicaragua", "Panama"}
REGIONS = {
    "United Kingdom": _UK,
    "European Union": set(_EU),
    "Europe": _EUROPE_PARTS - {"United Kingdom"},
    "Scandinavia": {"Denmark", "Norway", "Sweden"},
    "Nordic countries": {"Denmark", "Norway", "Sweden", "Finland", "Iceland"},
    "Benelux": {"Belgium", "Netherlands", "Luxembourg"},
    "Middle East": {*_GULF, "Yemen", "Iraq", "Iran", "Israel", "Palestine", "Jordan", "Lebanon", "Syria", "Turkey", "Egypt"},
    "Gulf states": _GULF,
    "South America": _SOUTH,
    "Central America": _CENTRAL,
    "North America": {"United States", "Canada", "Mexico"},
    "Asia": set(_list(_ASIA)),
    "Africa": set(_list(_AFRICA)),
    "Oceania": {"Australia", "New Zealand", "Fiji", "Papua New Guinea"},
}
COUNTRIES = sorted({*_EUROPE, *_UK, *_list(_AMERICAS), *_list(_ASIA), *_list(_AFRICA), *REGIONS["Oceania"]})
_ALIASES = {
    "Worldwide": r"world ?-?wide|the world|whole world|all (?:countries|territories)|global(?:ly)?|the universe",
    "United Kingdom": r"united kingdom|u\.k\.?|uk|great britain|britain",
    "United States": r"united states(?: of america)?|u\.s\.a?\.?|usa",  # "us" alone is usually a pronoun
    "Ireland": r"(?:republic of )?ireland",
    "Nordic countries": r"nordic(?: countries| region)?|the nordics",
    "Gulf states": r"gulf states|gcc(?: countries)?|(?:the )?gulf region",
    "Middle East": r"middle east(?:ern countries)?|mena",
    "European Union": r"european union|e\.u\.?|eu",
    "United Arab Emirates": r"united arab emirates|u\.a\.e\.?|uae",
    "Netherlands": r"netherlands|holland",
    "Czechia": r"czechia|czech republic",
    "Turkey": r"turkey|türkiye|turkiye",
    "Georgia": r"(?:the country of|republic of) georgia",
    "Jordan": r"(?:in|kingdom of) jordan",
    "Chad": r"(?:in|republic of) chad",
    "Niger": r"niger",
    "Guinea": r"(?<!new )(?<!equatorial )guinea",
}
_RX = {
    name: re.compile(rf"(?<![\w-])(?:{_ALIASES.get(name, re.escape(name))})(?!\w)", re.I)
    for name in dict.fromkeys(["Worldwide", *sorted({*REGIONS, *COUNTRIES}, key=len, reverse=True)])
}  # fmt: skip
# "Eastern Europe" or "mainland China" is less than the name alone says, and nobody agrees on where it ends.
_QUALIFIED = re.compile(
    r"\b(?!South Africa\b|(?:North|South|Central) America\b|(?:North|South) Korea\b|North Macedonia\b|South Sudan\b|Northern Ireland\b|Central African Republic\b)"
    r"(?:(?i:(?:north|south|east|west|central)(?:ern|east|west|eastern|western)?|south[- ]east|continental|mainland|parts? of|most of|latin|greater"
    r"|sub-saharan))[- ]+(?=[A-Z])[\w ]+?\b(?=[,.;)]|$| and | or | but )|\bNew (?:England|Mexico|South Wales)\b"
)
_FILLER = set(
    """the and or of in for to a an is are be may use used uses usage licence license licensed territory territories covers cover covered valid
    within throughout only this these all any country countries region regions its as by client clients company agency images image photographs
    photograph following limited rights right granted grant permitted applies apply available not other than except excluding exclusion with
    exception outside including included inclusive online requires require needs need further separate additional agreement subject to so far whole entire on at which where also both can will shall it""".split()
)


def _scan(text: str) -> tuple[list[str], str]:
    """(places in order, what is left). Long names go first, so "South Africa" isn't also "Africa"."""
    text = text.replace("’", "'")
    held: list[tuple[int, str]] = []

    def hold(m: re.Match) -> str:
        held.append((m.start(), m[0]))
        return "\x00" * len(m[0])

    text = _QUALIFIED.sub(hold, text)
    found = []
    for name, rx in [*_RX.items(), ("United States", re.compile(r"(?<![\w.])US(?!\w)"))]:
        if m := rx.search(text):
            found.append((m.start(), name))
            text = rx.sub(lambda m: " " * len(m[0]), text)
    for at, words in held:
        text = text[:at] + words + text[at + len(words) :]
    return list(dict.fromkeys(n for _, n in sorted(found))), text


def find(text: str) -> list[str]:
    """Every country or region in a text, in the order they appear."""
    return _scan(text)[0]


def strip(text: str) -> str:
    """The text without the places in it. A place that is only partly known ("Eastern Europe") is left in."""
    return _scan(text)[1]


def unknown(clause: str) -> str:
    """What a territory clause says beyond known places and filler words: a name or a limit that isn't understood."""
    words = re.findall(r"[^\W\d_][\w'’-]*", strip(clause))
    return " ".join(dict.fromkeys(w for w in words if w.lower() not in _FILLER))[:120]


def exact(text: str) -> str | None:
    """The one place a person typed, or None. "Worldwide except the US" isn't one place."""
    text = re.sub(r"^the\s+", "", text.strip(), flags=re.I)
    if text.upper() == "US":
        return "United States"
    for name, rx in _RX.items():
        if name.lower() == text.lower() or rx.fullmatch(text):
            return name
    return None


def _spread(names) -> set[str]:
    out = set()
    for n in names:
        for x in REGIONS.get(n, {n}):
            out |= REGIONS.get(x, {x})
    return out


def covers(territories: list[str], excluded: list[str], wanted: str) -> str:
    """yes, no, or ask when only part of what is wanted is covered."""
    want = {"Worldwide"} if wanted == "Worldwide" else _spread([wanted])
    out = _spread(excluded)
    if wanted == "Worldwide":
        return "no" if "Worldwide" not in territories else "ask" if out else "yes"
    allowed = want - out if "Worldwide" in territories else (want & _spread(territories)) - out
    return "yes" if allowed == want else "ask" if allowed else "no"
