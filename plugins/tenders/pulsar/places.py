# Copyright (c) 2026 ROKCT INTELLIGENCE (PTY) LTD
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, version 3.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""Which countries a grant is for, read from its listing's own words (Ray 2026-12-26: he was offered grants for Indian
and Portuguese startups). The public grant list names the countries of nearly every grant, as its source gives them (``countries``;
Ray 2026-12-28: "Sticks is not checking countries"), and then only they count. A grant without them is read by its title
("(Portugal)", "for Indian Startups").

Pure code, no model and no network. ``open_to`` answers one of three:
- "yes": the listing names the business's own country, its continent, or the whole world;
- "no": it names another place and none of those;
- "unclear": it names no country. It counts as open to the whole world (Ray 2026-12-28: "If no named can't it treat as
  global?") and is offered to everybody; the card tells the owner that the listing doesn't say. Where the funder itself
  sits never keeps a business out: a funder in Germany may well pay for work anywhere.
A business whose own records name no country gets what is open to everybody or names no country.
"""

import re

# code: continent | names, peoples, and the parts of a country that funders there name themselves by
_COUNTRIES = """
AD EU Andorra
AE AS United Arab Emirates, UAE, Emirati, Dubai, Abu Dhabi
AF AS Afghanistan, Afghan
AG AM Antigua, Barbuda
AL EU Albania, Albanian
AM AS Armenia, Armenian
AO AF Angola, Angolan
AR AM Argentina, Argentine, Argentinian
AT EU Austria, Austrian, Vienna, Tyrol, Styria
AU OC Australia, Australian, Queensland, New South Wales, NSW, Tasmania, Northern Territory, Aboriginal, Sydney, Melbourne, Perth
AZ AS Azerbaijan, Azerbaijani
BA EU Bosnia, Bosnian, Herzegovina
BB AM Barbados, Barbadian
BD AS Bangladesh, Bangladeshi
BE EU Belgium, Belgian, Flanders, Flemish, Wallonia
BF AF Burkina Faso, Burkinabe
BG EU Bulgaria, Bulgarian
BH AS Bahrain, Bahraini
BI AF Burundi, Burundian
BJ AF Benin, Beninese
BN AS Brunei
BO AM Bolivia, Bolivian
BR AM Brazil, Brazilian
BS AM Bahamas, Bahamian
BT AS Bhutan, Bhutanese
BW AF Botswana, Batswana
BY EU Belarus, Belarusian
BZ AM Belize, Belizean
CA AM Canada, Canadian, Ontario, Quebec, British Columbia, Alberta, Manitoba, Saskatchewan, Nova Scotia, New Brunswick, Newfoundland, Yukon, Nunavut, Edmonton, Toronto, Vancouver
CD AF Congo, Congolese, DRC
CF AF Central African Republic
CH EU Switzerland, Swiss
CI AF Ivory Coast, Côte d'Ivoire, Cote d'Ivoire, Ivorian
CL AM Chile, Chilean
CM AF Cameroon, Cameroonian
CN AS China, Chinese
CO AM Colombia, Colombian
CR AM Costa Rica, Costa Rican
CU AM Cuba, Cuban
CV AF Cape Verde, Cabo Verde
CY EU Cyprus, Cypriot
CZ EU Czech, Czechia
DE EU Germany, German, Bavaria, Berlin
DJ AF Djibouti
DK EU Denmark, Danish
DM AM Dominica
DO AM Dominican Republic
DZ AF Algeria, Algerian
EC AM Ecuador, Ecuadorian
EE EU Estonia, Estonian
EG AF Egypt, Egyptian
ER AF Eritrea, Eritrean
ES EU Spain, Spanish, Catalonia, Basque
ET AF Ethiopia, Ethiopian
FI EU Finland, Finnish
FJ OC Fiji, Fijian
FR EU France, French
GA AF Gabon, Gabonese
GB EU United Kingdom, UK, U.K., British, Britain, England, English, Scotland, Scottish, Wales, Welsh, Northern Ireland, London, Cornwall
GD AM Grenada
GE AS Georgia, Georgian
GH AF Ghana, Ghanaian
GM AF Gambia, Gambian
GN AF Guinea, Guinean
GQ AF Equatorial Guinea
GR EU Greece, Greek
GT AM Guatemala, Guatemalan
GW AF Guinea-Bissau
GY AM Guyana, Guyanese
HK AS Hong Kong, HKSTP
HN AM Honduras, Honduran
HR EU Croatia, Croatian
HT AM Haiti, Haitian
HU EU Hungary, Hungarian
ID AS Indonesia, Indonesian
IE EU Ireland, Irish, Dublin
IL AS Israel, Israeli
IN AS India, Indian, Bharat, Kerala, Karnataka, Tamil Nadu, Telangana, Gujarat, Maharashtra, Rajasthan, Odisha, Punjab, Delhi, Bengaluru, Hyderabad, StartupTN, IIT
IQ AS Iraq, Iraqi
IR AS Iran, Iranian
IS EU Iceland, Icelandic
IT EU Italy, Italian
JM AM Jamaica, Jamaican
JO AS Jordan, Jordanian
JP AS Japan, Japanese
KE AF Kenya, Kenyan
KG AS Kyrgyzstan, Kyrgyz
KH AS Cambodia, Cambodian
KI OC Kiribati
KM AF Comoros
KR AS South Korea, Korea, Korean
KW AS Kuwait, Kuwaiti
KZ AS Kazakhstan, Kazakh
LA AS Laos, Lao
LB AS Lebanon, Lebanese
LI EU Liechtenstein
LK AS Sri Lanka, Sri Lankan
LR AF Liberia, Liberian
LS AF Lesotho, Basotho
LT EU Lithuania, Lithuanian
LU EU Luxembourg
LV EU Latvia, Latvian
LY AF Libya, Libyan
MA AF Morocco, Moroccan
MC EU Monaco
MD EU Moldova, Moldovan
ME EU Montenegro, Montenegrin
MG AF Madagascar, Malagasy
MK EU North Macedonia, Macedonian
ML AF Mali, Malian
MM AS Myanmar, Burmese
MN AS Mongolia, Mongolian
MR AF Mauritania, Mauritanian
MT EU Malta, Maltese
MU AF Mauritius, Mauritian
MV AS Maldives, Maldivian
MW AF Malawi, Malawian
MX AM Mexico, Mexican
MY AS Malaysia, Malaysian
MZ AF Mozambique, Mozambican
NA AF Namibia, Namibian
NE AF Niger, Nigerien
NG AF Nigeria, Nigerian, Lagos
NI AM Nicaragua, Nicaraguan
NL EU Netherlands, Dutch, Nederlands, Holland, Amsterdam
NO EU Norway, Norwegian
NP AS Nepal, Nepali, Nepalese
NZ OC New Zealand, Aotearoa, Maori, Māori
OM AS Oman, Omani
PA AM Panama, Panamanian
PE AM Peru, Peruvian
PG OC Papua New Guinea
PH AS Philippines, Philippine, Filipino, Filipina
PK AS Pakistan, Pakistani
PL EU Poland, Polish
PS AS Palestine, Palestinian, Gaza, West Bank
PT EU Portugal, Portuguese
PY AM Paraguay, Paraguayan
QA AS Qatar, Qatari
RO EU Romania, Romanian
RS EU Serbia, Serbian
RU EU Russia, Russian
RW AF Rwanda, Rwandan
SA AS Saudi Arabia, Saudi
SB OC Solomon Islands
SC AF Seychelles
SD AF Sudan, Sudanese
SE EU Sweden, Swedish
SG AS Singapore, Singaporean
SI EU Slovenia, Slovenian
SK EU Slovakia, Slovak
SL AF Sierra Leone
SN AF Senegal, Senegalese
SO AF Somalia, Somali, Somaliland
SR AM Suriname
SS AF South Sudan, South Sudanese
ST AF Sao Tome
SV AM El Salvador, Salvadoran
SY AS Syria, Syrian
SZ AF Eswatini, Swaziland, Swazi
TD AF Chad, Chadian
TG AF Togo, Togolese
TH AS Thailand, Thai
TJ AS Tajikistan, Tajik
TL AS Timor-Leste, East Timor
TM AS Turkmenistan
TN AF Tunisia, Tunisian
TO OC Tonga, Tongan
TR AS Turkey, Turkish, Türkiye, Turkiye, TUBITAK
TT AM Trinidad, Tobago
TW AS Taiwan, Taiwanese
TZ AF Tanzania, Tanzanian, Zanzibar
UA EU Ukraine, Ukrainian
UG AF Uganda, Ugandan
US AM United States, USA, U.S., US, America, American, California, Texas, Florida, Alaska, Massachusetts, Chicago
UY AM Uruguay, Uruguayan
UZ AS Uzbekistan, Uzbek
VE AM Venezuela, Venezuelan
VN AS Vietnam, Vietnamese, Viet Nam
VU OC Vanuatu
WS OC Samoa, Samoan
YE AS Yemen, Yemeni
ZA AF South Africa, South African, RSA, Mzansi, Gauteng, Limpopo, KwaZulu-Natal, Mpumalanga, Western Cape, Eastern Cape, Northern Cape, North West Province, Johannesburg, Cape Town, Durban
ZM AF Zambia, Zambian
ZW AF Zimbabwe, Zimbabwean
"""

# Wider places. A name here takes in every country of the continent, or of the countries listed.
_REGIONS = {
    "AF": ("Africa", "African", "Africans", "Pan-African", "Sub-Saharan"),
    "EU": ("Europe", "European", "EU", "E.U.", "Nordic", "Baltic", "Balkans", "Scandinavian", "EEA", "ESA", "Eureka Network"),
    "AS": ("Asia", "Asian"),
    "AM": ("Latin America", "Latin American", "Caribbean", "North America", "South America", "CARICOM"),
    "OC": ("Pacific", "Oceania", "Pacific Islands"),
}
# Parts of a continent, and who is in them; a business elsewhere on it isn't meant.
_PARTS = {
    ("Southern Africa", "Southern African", "SADC"): "AO BW CD KM LS MG MW MU MZ NA SC SZ TZ ZA ZM ZW",
    ("East Africa", "East African", "Eastern Africa", "EAC", "Horn of Africa"): "BI CD DJ ER ET KE RW SO SS TZ UG",
    ("West Africa", "West African", "Western Africa", "ECOWAS"): "BF BJ CI CV GH GM GN GW LR ML MR NE NG SL SN TG",
    ("North Africa", "North African", "Northern Africa", "Maghreb"): "DZ EG LY MA MR SD TN",
    ("MENA",): "AE BH DZ EG IL IQ IR JO KW LB LY MA OM PS QA SA SY TN YE",
    ("Central Africa", "Central African", "Sahel"): "BF CD CF CM GA GQ ML MR NE TD",
    ("Middle East", "Middle Eastern"): "AE BH EG IL IQ IR JO KW LB OM PS QA SA SY TR YE",
    ("GCC",): "AE BH KW OM QA SA",
    ("ASEAN", "South East Asia", "Southeast Asia", "South-East Asia"): "BN KH ID LA MM MY PH SG TH TL VN",
    ("Mekong",): "KH LA MM TH VN",
    ("Central Asia",): "KG KZ TJ TM UZ",
}
WORLD = ("global", "globally", "worldwide", "around the world", "international", "internationally", "any country",
         "all countries")
# Richer countries, which "developing countries" and its like leave out (the World Bank's high-income group, for the
# countries above; the ones on its edge are left in, so that nobody there misses a grant).
_RICH = frozenset("AD AE AT AU BE BH BN CA CH CY CZ DE DK EE ES FI FR GB GR HK HR HU IE IL IS IT JP KR KW LI LT LU LV MC "
                  "MT NL NO NZ OM PL PT QA RO SA SE SG SI SK TW US".split())
_POORER = ("developing countries", "developing country", "developing nations", "developing world", "low- and middle-income",
           "low and middle income", "low-income countries", "emerging markets", "emerging economies", "global south", "LMICs")
# Two-letter domains that anybody uses, whatever country they were made for.
_ANYBODYS = frozenset("AI AM CC CO FM GG IO LA LY ME SO TO TV WS SH".split())

COUNTRIES = {}
_NAMES = {}
for _line in _COUNTRIES.strip().splitlines():
    _code, _continent, _names = _line.split(" ", 2)
    COUNTRIES[_code] = _continent
    for _n in _names.split(", "):
        _NAMES[_n] = frozenset((_code,))
for _continent, _names in _REGIONS.items():
    for _n in _names:
        _NAMES[_n] = frozenset(c for c, k in COUNTRIES.items() if k == _continent)
for _names, _codes in _PARTS.items():
    for _n in _names:
        _NAMES[_n] = frozenset(_codes.split())
for _n in _POORER:
    _NAMES[_n] = frozenset(COUNTRIES) - _RICH
_NAMES["BRICS"] = frozenset("AE BR CN EG ET ID IN IR RU ZA".split())
# The longest name first, so that "South Sudan" isn't read as "Sudan", nor "Papua New Guinea" as "Guinea". Names of
# two or three capitals count only in capitals ("US", never "us").
_EXACT = {n for n in _NAMES if n.replace(".", "").isupper()}
_FOLDED = {n.lower(): v for n, v in _NAMES.items() if n not in _EXACT}


def _pattern(names, flags=0):
    words = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(r"(?<![\w])(?:%s)(?![\w])" % words, flags)


_ANY = _pattern(_FOLDED, re.I)
_CAPITAL = _pattern(_EXACT)
_WORLDWIDE = _pattern(WORLD, re.I)


def code_of(country):
    """The two letters of a country by the name a Company record holds ("South Africa"), or "" when it isn't known."""
    text = str(country or "").strip()
    if text.upper() in COUNTRIES:
        return text.upper()
    found = _FOLDED.get(text.lower()) or _NAMES.get(text) or ()
    return next(iter(found)) if len(found) == 1 else ""


def name_of(code):
    """The country's name as a person writes it ("South Africa"), or ""."""
    return next((n for n, v in _NAMES.items() if v == {code}), "") if code in COUNTRIES else ""


def named(text):
    """Every place that a text names, each as the set of its countries."""
    text = str(text or "")
    out = [_FOLDED[m.group(0).lower()] for m in _ANY.finditer(text)]
    return out + [_NAMES[m.group(0)] for m in _CAPITAL.finditer(text)]


def _domain(link):
    """Whose web address it is: ffg.at is Austria's, a .eu one Europe's. Empty for .com, .org and what anybody uses."""
    m = re.match(r"https?://([^/?#:]+)", str(link or "").strip(), re.I)
    end = m.group(1).rsplit(".", 1)[-1].upper() if m else ""
    if end == "EU":
        return _NAMES["EU"]
    end = "GB" if end == "UK" else end
    return frozenset((end,)) if end in COUNTRIES and end not in _ANYBODYS else frozenset()


def _said(text, country):
    """What words about the grant itself say for this country: "yes", "no", or "" when they name no place."""
    places = named(text)
    if any(country in p for p in places):
        return "yes"
    if places:
        return "no"
    return "yes" if _WORLDWIDE.search(text) else ""


def for_everybody(item):
    """Whether a grant is open to businesses of every country: it says so, or its list names nearly all of them."""
    listed = str(item.get("countries") or item.get("country") or "")
    text = listed or str(item.get("title") or "")
    places = named(text)
    if places:
        return len(frozenset().union(*places)) >= 0.9 * len(COUNTRIES)
    return bool(_WORLDWIDE.search(text))


def open_to(item, country):
    """Whether a business in this country (two letters) may be meant by a grant: "yes", "no" or "unclear"."""
    if country not in COUNTRIES:
        if for_everybody(item):
            return "yes"
        return "no" if any(named(item.get(k)) for k in ("countries", "country", "title", "eligibility")) else "unclear"
    # The countries that the source lists decide alone: "Africa Prize" may well be for Nigeria only.
    listed = _said(" / ".join(str(item.get(k) or "") for k in ("countries", "country")), country)
    if listed:
        return listed
    link = str(item.get("applying_link") or "")
    # Then the words about the grant itself: "Government of Canada" may well fund a call for Africa.
    call = " / ".join((str(item.get("title") or ""), str(item.get("eligibility") or ""),
                       re.sub(r"[-_]+", " ", str(item.get("slug") or ""))))
    said = _said(call, country)
    if said:
        return said
    # undp.org/south-africa/...: the page of the funder's own office here.
    if any(p == {country} for p in named(re.sub(r"[-_/]+", " ", link))):
        return "yes"
    funder = str(item.get("organization") or "")
    if _WORLDWIDE.search(funder):  # "German Corporation for International Cooperation" pays far from home
        return "unclear"
    places = named(funder) or [_domain(link)]
    return "yes" if any(country in p for p in places) else "unclear"
