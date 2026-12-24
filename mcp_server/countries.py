"""Country names and nationality adjectives -> ISO 3166-1 alpha-2, for scholarship nationality rules.

Only used to compare a student's stated nationality with a published list. An unknown value resolves
to None, which the matcher reports as "unknown" and never as a failed condition.
"""
from __future__ import annotations

import re

from .normalization import normalize_country

_NAMES = {
    "AF": "afghanistan afghan", "AR": "argentina argentinian", "AU": "australia australian", "BD": "bangladesh bangladeshi",
    "BR": "brazil brazilian", "BW": "botswana motswana", "BZ": "belize belizean", "CA": "canada canadian", "CN": "china chinese",
    "CO": "colombia colombian", "DE": "germany german", "DM": "dominica dominican_islander", "DZ": "algeria algerian",
    "EG": "egypt egyptian", "ES": "spain spanish", "ET": "ethiopia ethiopian", "FJ": "fiji fijian", "FR": "france french",
    "GA": "gabon gabonese", "GB": "united_kingdom british", "GD": "grenada grenadian", "GH": "ghana ghanaian",
    "GM": "gambia the_gambia gambian", "GR": "greece greek", "GY": "guyana guyanese", "ID": "indonesia indonesian",
    "IE": "ireland irish", "IN": "india indian", "IQ": "iraq iraqi", "IR": "iran iranian", "IT": "italy italian",
    "JM": "jamaica jamaican", "JO": "jordan jordanian", "JP": "japan japanese", "KE": "kenya kenyan", "KG": "kyrgyz_republic kyrgyzstan kyrgyz",
    "KI": "kiribati", "KR": "south_korea south_korean korean", "KW": "kuwait kuwaiti", "LB": "lebanon lebanese", "LC": "saint_lucia",
    "LK": "sri_lanka sri_lankan", "LS": "lesotho basotho", "LY": "libya libyan", "MA": "morocco moroccan", "MG": "madagascar malagasy",
    "MS": "montserrat", "MU": "mauritius mauritian", "MV": "maldives maldivian", "MW": "malawi malawian", "MX": "mexico mexican",
    "MY": "malaysia malaysian", "MZ": "mozambique mozambican", "NA": "namibia namibian", "NG": "nigeria nigerian",
    "NL": "netherlands dutch", "NP": "nepal nepali nepalese", "NR": "nauru nauruan", "NZ": "new_zealand", "OM": "oman omani",
    "PE": "peru peruvian", "PG": "papua_new_guinea", "PH": "philippines filipino", "PK": "pakistan pakistani", "PL": "poland polish",
    "PS": "palestine palestinian", "PT": "portugal portuguese", "QA": "qatar qatari", "RO": "romania romanian", "RU": "russia russian",
    "RW": "rwanda rwandan", "SA": "saudi_arabia saudi", "SB": "solomon_islands", "SD": "sudan sudanese", "SG": "singapore singaporean",
    "SH": "saint_helena", "SL": "sierra_leone", "SY": "syria syrian", "SZ": "eswatini swazi", "TG": "togo togolese",
    "TH": "thailand thai", "TJ": "tajikistan tajik", "TN": "tunisia tunisian", "TO": "tonga tongan", "TR": "turkey turkiye türkiye turkish",
    "TV": "tuvalu", "TW": "taiwan taiwanese", "TZ": "tanzania tanzanian", "UA": "ukraine ukrainian", "UG": "uganda ugandan",
    "US": "united_states_of_america american", "VC": "saint_vincent_and_the_grenadines", "VN": "vietnam vietnamese",
    "VU": "vanuatu", "WS": "samoa samoan", "YE": "yemen yemeni", "ZA": "south_africa south_african", "ZM": "zambia zambian",
    "ZW": "zimbabwe zimbabwean",
    "AE": "united_arab_emirates emirati", "AT": "austria austrian", "BE": "belgium belgian", "BG": "bulgaria bulgarian",
    "CH": "switzerland swiss", "CL": "chile chilean", "CY": "cyprus cypriot", "CZ": "czech_republic czechia czech", "DK": "denmark danish",
    "EE": "estonia estonian", "FI": "finland finnish", "HK": "hong_kong", "HR": "croatia croatian", "HU": "hungary hungarian",
    "IS": "iceland icelandic", "LT": "lithuania lithuanian", "LU": "luxembourg luxembourgish", "LV": "latvia latvian", "MT": "malta maltese",
    "NO": "norway norwegian", "RS": "serbia serbian", "SE": "sweden swedish", "SI": "slovenia slovenian", "SK": "slovakia slovak",
}
_LOOKUP = {alias.replace("_", " "): code for code, names in _NAMES.items() for alias in names.split()}
_DISPLAY = {code: names.split()[0].replace("_", " ").title() for code, names in _NAMES.items()}

# Names only: "programs in Turkish" is about a language, not about Turkey.
_BY_NAME = {name.lower(): code for code, name in _DISPLAY.items()} | {
    "kyrgyzstan": "KG", "czechia": "CZ", "turkiye": "TR", "türkiye": "TR", "the gambia": "GM", "korea": "KR", "uae": "AE"}


def country_by_name(value: str) -> str | None:
    return _BY_NAME.get(re.sub(r"\s+", " ", value.strip().lower()))


def country_code(value: str | None) -> str | None:
    """ISO code for a country name, nationality adjective or known ISO code; None when not recognised."""
    if not value:
        return None
    text = re.sub(r"\s+", " ", value.strip())
    if len(text) == 2 and text.upper() in _NAMES:
        return text.upper()
    return _LOOKUP.get(text.lower()) or normalize_country(text)


def country_name(code: str) -> str:
    return _DISPLAY.get(code, code)
