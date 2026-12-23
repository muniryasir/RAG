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
REGIONS = {
    "European Union": set(_EU),
    "Europe": set(_EUROPE),
    "North America": {"United States", "Canada", "Mexico"},
    "Asia": set(_list(_ASIA)),
    "Africa": set(_list(_AFRICA)),
    "Oceania": {"Australia", "New Zealand", "Fiji", "Papua New Guinea"},
}
COUNTRIES = sorted({*_EUROPE, *_list(_AMERICAS), *_list(_ASIA), *_list(_AFRICA), *REGIONS["Oceania"]})
_ALIASES = {
    "Worldwide": r"world ?-?wide|the world|whole world|all (?:countries|territories)|global(?:ly)?|the universe",
    "United Kingdom": r"united kingdom|u\.k\.?|uk|great britain|britain",
    "United States": r"united states(?: of america)?|u\.s\.a?\.?|usa",  # "us" alone is usually a pronoun
    "Ireland": r"(?:republic of )?(?<!northern )ireland",
    "European Union": r"european union|e\.u\.?|eu",
    "United Arab Emirates": r"united arab emirates|u\.a\.e\.?|uae",
    "Netherlands": r"netherlands|holland",
    "Czechia": r"czechia|czech republic",
    "Turkey": r"turkey|türkiye|turkiye",
    "Georgia": r"(?:the country of|republic of) georgia",
    "Jordan": r"(?:in|kingdom of) jordan",
    "Chad": r"(?:in|republic of) chad",
    "Niger": r"niger",
    "Guinea": r"(?<!new )(?:equatorial )?guinea",
}
_RX = {
    name: re.compile(rf"(?<![\w-])(?:{_ALIASES.get(name, re.escape(name))})(?!\w)", re.I)
    for name in ["Worldwide", *REGIONS, *COUNTRIES]
}  # fmt: skip
# Parts of a country. A right for one part isn't a right for the country, and the other way round is fine.
_PART = re.compile(r"(?<!\w)(?:england|scotland|wales|northern ireland)(?!\w)", re.I)


def find(text: str) -> list[str]:
    """Every country or region in a text, in the order they appear."""
    text = text.replace("’", "'")
    found = [(m.start(), n) for n, rx in _RX.items() if (m := rx.search(text))]
    if re.search(r"(?<![\w.])US(?!\w)", text) and "United States" not in [n for _, n in found]:
        found.append((re.search(r"(?<![\w.])US(?!\w)", text).start(), "United States"))
    return [n for _, n in sorted(found)]


def strip(text: str) -> str:
    """The text without the places in it."""
    for rx in _RX.values():
        text = rx.sub(" ", text)
    return _PART.sub(" ", re.sub(r"(?<![\w.])US(?!\w)", " ", text))


def part_of_uk(text: str) -> bool:
    return bool(_PART.search(text))


def exact(text: str) -> str | None:
    """The one place a person typed, or None. "Worldwide except the US" isn't one place."""
    text = re.sub(r"^the\s+", "", text.strip(), flags=re.I)
    if text.upper() == "US":
        return "United States"
    if m := _PART.fullmatch(text):
        return "United Kingdom" if m else None
    for name, rx in _RX.items():
        if name.lower() == text.lower() or rx.fullmatch(text):
            return name
    return None


def _spread(names) -> set[str]:
    out = set()
    for n in names:
        out |= REGIONS.get(n, {n})
    return out


def covers(territories: list[str], excluded: list[str], wanted: str) -> str:
    """yes, no, or ask when only part of what is wanted is covered."""
    want = {"Worldwide"} if wanted == "Worldwide" else _spread([wanted])
    out = _spread(excluded)
    if wanted == "Worldwide":
        return "no" if "Worldwide" not in territories else "ask" if out else "yes"
    allowed = want - out if "Worldwide" in territories else (want & _spread(territories)) - out
    return "yes" if allowed == want else "ask" if allowed else "no"
