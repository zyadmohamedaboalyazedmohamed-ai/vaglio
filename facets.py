"""
Filterable facts about each candidate, read straight from the CV text (Italian + English):

    city            from the home address  ("Via Roma 10, 33100 Udine (UD)" -> Udine)
    education       highest level           (high school < ITS < bachelor/laurea < master/magistrale < PhD)
    contracts       what the candidate is looking for (stage, tempo pieno, part-time, partita IVA…)

Everything comes with the CV line it was read from. HR can correct any value in the app;
corrections are stored separately and always win.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

# --------------------------------------------------------------------------- vocab

EDU_LEVELS = [
    ("high_school", "High school / Diploma"),
    ("its", "Post-diploma (ITS / IFTS / HND)"),
    ("bachelor", "Bachelor / Laurea triennale"),
    ("master", "Master / Laurea magistrale"),
    ("phd", "PhD / Dottorato"),
]
EDU_RANK = {k: i for i, (k, _) in enumerate(EDU_LEVELS)}
EDU_LABEL = dict(EDU_LEVELS)

EDU_PATTERNS = {   # checked from the highest level down
    "phd": r"\b(ph\.?\s?d|doctorate|doctoral|dottorato|dottore di ricerca)\b",
    "master": r"(?<!scrum )(?<!scrum-)\b(m\.?\s?sc|msc|master(?:'s|s)?(?: degree| of)?|mba|m\.?\s?eng|"
              r"laurea magistrale|laurea specialistica|magistrale a ciclo unico|ciclo unico|vecchio ordinamento|"
              r"master di (?:primo|secondo|i|ii) livello)\b",
    "bachelor": r"\b(b\.?\s?sc|bsc|b\.?\s?eng|bachelor(?:'s)?(?: degree| of)?|laurea triennale|laurea|"
                r"undergraduate degree|licence|licenciatura)\b",
    "its": r"\b(its|ifts|istituto tecnico superiore|higher national diploma|hnd)\b",
    "high_school": r"\b(diploma di maturit[aà]|maturit[aà]|diploma di scuola (?:media )?superiore|diploma|liceo|"
                   r"istituto tecnico|istituto professionale|high school|secondary school|a-?\s?levels?|gcse|btec|"
                   r"baccalaur[eé]at?e?)\b",
}
EDU_CONTEXT = re.compile(r"universit|politecnico|college|school|scuola|liceo|istituto|academy|accademia|"
                         r"education|istruzione|formazione|degree|laurea|diploma|graduat|qualification|"
                         r"bsc|msc|phd|dottorato|master|bachelor|its\b|ifts", re.I)
SCHOOL_RE = re.compile(r"universit[yàa]|politecnico|college|school|scuola|liceo|istituto|academy|accademia", re.I)
WORK_CUE = re.compile(r"\b(ltd|s\.?r\.?l|s\.?p\.?a|gmbh|inc|company|azienda|employer|datore)\b", re.I)

CONTRACTS = [
    ("internship", "Internship / Stage / Tirocinio",
     r"\b(internships?|intern|stage|stages|tirocini[oi]|tirocinante|traineeship|stagista|curriculare)\b"),
    ("full_time", "Full time / Tempo pieno", r"\b(full[- ]?time|tempo pieno)\b"),
    ("part_time", "Part time / Tempo parziale", r"\b(part[- ]?time|tempo parziale)\b"),
    ("permanent", "Permanent / Tempo indeterminato", r"\b(permanent|tempo indeterminato|indeterminato|open[- ]ended)\b"),
    ("fixed_term", "Fixed-term / Tempo determinato", r"\b(fixed[- ]term|temporary contract|tempo determinato|determinato)\b"),
    ("apprenticeship", "Apprenticeship / Apprendistato", r"\b(apprendistato|apprenticeship|apprentice)\b"),
    ("freelance", "Freelance / Partita IVA",
     r"\b(freelance|freelancer|partita iva|p\.?\s?iva|libero professionista|libera professione|contractor|"
     r"collaborazione occasionale|co\.?\s?co\.?\s?co)\b"),
    ("agency", "Agency / Somministrazione", r"\b(somministrazione|interinale|temp(?:orary)? agency|staff leasing)\b"),
    ("on_call", "On call / A chiamata", r"\b(lavoro a chiamata|a chiamata|intermittente|on[- ]call|zero[- ]hours?)\b"),
    ("remote", "Remote / Smart working", r"\b(remote|remoto|da remoto|smart[- ]working|telelavoro|hybrid|ibrido)\b"),
]
CONTRACT_LABEL = {k: lab for k, lab, _ in CONTRACTS}
PREF_CUE = re.compile(
    r"\b(disponibil\w*|available|availability|looking for|seeking|cerco|in cerca|ricerca di|interessat\w*|interested|"
    r"preferenz\w*|prefer\w*|obiettiv\w*|objective|open to|aperto a|aperta a|aspirazion\w*|desired|desiderat\w*|"
    r"contract type|tipo di contratto|contratto)\b", re.I)
PREF_HEADER = re.compile(r"^(disponibilit[aà]|availability|preferences|preferenze|obiettivo professionale|"
                         r"career objective|objective|tipo di contratto|contract)\b", re.I)
DATE_RANGE = re.compile(r"(19|20)\d{2}\s*(-|–|—|to|al|a)\s*((19|20)\d{2}|present|oggi|current|attuale|presente)", re.I)

# --------------------------------------------------------------------------- city

STREET = re.compile(r"\b(road|rd|street|st|avenue|ave|lane|ln|drive|boulevard|blvd|way|square|sq|place|close|"
                    r"via|viale|v\.le|piazza|p\.zza|piazzale|corso|c\.so|vicolo|largo|strada|contrada|località|"
                    r"loc|frazione|fraz|borgo|calle|rue|strasse|straße|str)\b\.?", re.I)
UK_POSTCODE = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}\b")
IT_CAP_CITY = re.compile(r"\b(\d{5})\s+([A-Za-zÀ-ÿ'][A-Za-zÀ-ÿ' .-]{1,40}?)\s*(?:\(\s*([A-Za-z]{2})\s*\))?\s*$")
EMAIL = re.compile(r"\S+@\S+")
PHONE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
URL = re.compile(r"\b(?:https?://|www\.)\S+|\b\S+\.(?:com|it|uk|nl|org|net)/\S*", re.I)
LABELS = re.compile(r"\b(address|indirizzo|residenza|residente(?: a| in)?|domicilio|domiciliat[oa](?: a| in)?|"
                    r"home|home address|via di residenza|phone(?: number)?|telefono|tel|cell(?:ulare)?|mobile|"
                    r"e-?mail(?: address)?|email address|nato a|born in)\b\s*[:|]?", re.I)
COUNTRIES = {"italy", "italia", "uk", "united kingdom", "england", "inghilterra", "regno unito", "germany",
             "germania", "france", "francia", "spain", "spagna", "netherlands", "paesi bassi", "olanda",
             "switzerland", "svizzera", "usa", "united states", "stati uniti", "gb", "great britain"}
ADDRESS_CUE = re.compile(r"\b(address|indirizzo|residenza|residente|domicilio|domiciliat[oa]|home)\b", re.I)
LIVES_IN = re.compile(r"\b(?:residente a|residente in|domiciliat[oa] a|vivo a|abito a|lives in|living in|"
                      r"based in|located in)\s+([A-ZÀ-Ý][\wÀ-ÿ'’-]+(?:\s+[A-ZÀ-Ý][\wÀ-ÿ'’-]+)?)")
CITY_CANON = {   # one name per city so "Londra" and "London" filter together
    "londra": "London", "milan": "Milano", "rome": "Roma", "turin": "Torino", "venice": "Venezia",
    "florence": "Firenze", "naples": "Napoli", "genoa": "Genova", "padua": "Padova", "parigi": "Paris",
    "monaco di baviera": "Munich", "munich": "Munich", "vienna": "Wien", "wien": "Wien",
}
# Italian provincial capitals + frequent cities abroad (used when the CV has no full address)
KNOWN_CITIES = """Agrigento Alessandria Ancona Aosta Arezzo|Ascoli Piceno|Asti Avellino Bari Barletta Andria Trani
Belluno Benevento Bergamo Biella Bologna Bolzano Brescia Brindisi Cagliari Caltanissetta Campobasso Carbonia
Caserta Catania Catanzaro Chieti Como Cosenza Cremona Crotone Cuneo Enna Fermo Ferrara Firenze Foggia Forlì
Cesena Frosinone Genova Gorizia Grosseto Imperia Isernia|L'Aquila|La Spezia|Latina Lecce Lecco Livorno Lodi
Lucca Macerata Mantova Massa Carrara Matera Messina Milano Modena Monza Napoli Novara Nuoro Oristano Padova
Palermo Parma Pavia Perugia Pesaro Urbino Pescara Piacenza Pisa Pistoia Pordenone Potenza Prato Ragusa Ravenna
|Reggio Calabria|Reggio Emilia|Rieti Rimini Roma Rovigo Salerno Sassari Savona Siena Siracusa Sondrio Taranto
Teramo Terni Torino Trapani Trento Treviso Trieste Udine Varese Venezia Mestre Verbania Vercelli Verona
|Vibo Valentia|Vicenza Viterbo Monfalcone Codroipo Cividale Sacile Tolmezzo Bassano Rovereto Merano
London Manchester Birmingham Liverpool Leeds Bristol Edinburgh Glasgow Dublin Paris Lyon Marseille Nice Berlin
Munich München Hamburg Frankfurt Cologne Köln Stuttgart Vienna Wien Graz Klagenfurt Zurich Zürich Geneva Lugano
Basel Bern Madrid Barcelona Valencia Lisbon Lisboa Porto Amsterdam Rotterdam Brussels Bruxelles Ljubljana Zagreb
Prague Praha Warsaw Budapest Athens Istanbul|New York|Boston Chicago|San Francisco|Toronto Dubai|Abu Dhabi|
Doha Riyadh Jeddah Amman Cairo Beirut Tunis Casablanca"""
KNOWN_CITY_LIST = [c.strip() for part in KNOWN_CITIES.replace("\n", " ").split("|")
                   for c in ([part] if " " in part.strip() and part.strip()[0].isupper() and part.strip().count(" ") <= 1
                             and part.strip() in {"Ascoli Piceno", "L'Aquila", "La Spezia", "Reggio Calabria",
                                                  "Reggio Emilia", "Vibo Valentia", "New York", "San Francisco",
                                                  "Abu Dhabi"} else part.split()) if c.strip()]
KNOWN_CITY_RE = re.compile(r"(?<![\w'])(" + "|".join(re.escape(c) for c in sorted(set(KNOWN_CITY_LIST + list(CITY_CANON)),
                                                                          key=len, reverse=True)) + r")(?![\w'])", re.I)

KNOWN_CITY_CS_RE = re.compile(r"(?<![\w'])(" + "|".join(re.escape(c) for c in sorted(
    set(KNOWN_CITY_LIST) | {k.title() for k in CITY_CANON} | {c.upper() for c in KNOWN_CITY_LIST if len(c) > 3},
    key=len, reverse=True)) + r")(?![\w'])")

NOT_CITY = re.compile(r"\b(phone|number|email|telefono|cellulare|linkedin|website|sito|nationality|nazionalità|"
                      r"date of birth|data di nascita|driving|patente)\b", re.I)


def canon_city(name: str) -> str:
    n = " ".join(name.replace("’", "'").split()).strip(" ,.-'")
    if not n:
        return ""
    key = n.casefold()
    if key in CITY_CANON:
        return CITY_CANON[key]
    return n.title() if (n.isupper() or n.islower()) else n


def _city_from_line(line: str) -> tuple[str, str]:
    """→ (city, province code)"""
    s = URL.sub(" ", EMAIL.sub(" ", line))
    s = PHONE.sub(" ", s) if not IT_CAP_CITY.search(s) else s
    s = LABELS.sub(" ", s)
    for seg in re.split(r"[,;|•·–—&☒]|\s-\s", s):
        seg = " ".join(seg.split())
        if not seg:
            continue
        m = IT_CAP_CITY.search(seg)
        if m:
            return canon_city(m.group(2)), (m.group(3) or "").upper()
        seg = UK_POSTCODE.sub(" ", seg)
        seg = re.sub(r"\(\s*[A-Z]{2}\s*\)", " ", seg)
        seg = " ".join(seg.split()).strip(" .")
        if not seg or STREET.search(seg) or re.search(r"\d", seg) or NOT_CITY.search(seg):
            continue
        if seg.casefold() in COUNTRIES:
            continue
        words = seg.split()
        if 1 <= len(words) <= 3 and all(re.fullmatch(r"[A-Za-zÀ-ÿ'’.-]+", w) for w in words) and len(seg) >= 3:
            return canon_city(seg), ""
    return "", ""


def _is_address(line: str, idx: int) -> bool:
    if ADDRESS_CUE.search(line):
        return True
    street = bool(STREET.search(line)) and bool(re.search(r"\d", line))
    post = bool(UK_POSTCODE.search(line) or re.search(r"\b\d{5}\b", line))
    contact = bool(EMAIL.search(line) or PHONE.search(line))
    if WORK_CUE.search(line) and not (street and post):
        return False
    return street or (post and contact and idx < 15)


def extract_city(lines: list[str]) -> dict:
    for i, line in enumerate(lines[:60]):
        if not _is_address(line, i):
            continue
        cands = [line]
        if i + 1 < len(lines) and len(line) < 40:           # "Address" label on its own line, or 2-line address
            cands.append(line + ", " + lines[i + 1])
            if i + 2 < len(lines):
                cands.append(lines[i + 1] + ", " + lines[i + 2])
        for c in cands:
            city, prov = _city_from_line(c)
            if city:
                return {"city": city, "province": prov, "evidence": c.strip(", ")}
    for line in lines[:80]:
        m = LIVES_IN.search(line)
        if m and m.group(1).casefold() not in COUNTRIES:
            return {"city": canon_city(m.group(1)), "province": "", "evidence": line}
    # header / contact line with a known city: "Backend Developer | Udine, Italy | lina@…"
    for i, line in enumerate(lines[:6]):
        if i == 0 and not (EMAIL.search(line) or PHONE.search(line)) and len(line.split()) <= 4:
            continue                                   # the name line
        if WORK_CUE.search(line) or DATE_RANGE.search(line):
            continue
        m = KNOWN_CITY_RE.search(line)
        if m:
            return {"city": canon_city(m.group(1)), "province": "", "evidence": line}
    return {"city": "", "province": "", "evidence": ""}


# --------------------------------------------------------------------------- education

def extract_education(lines: list[str]) -> dict:
    """Highest level found in education-like lines."""
    from agent import EDU_HEADERS, WORK_HEADERS  # noqa: WPS433 (avoid import cycle)

    section, scoped = "", []
    for line in lines:
        low = line.casefold().strip("#*: ")
        if len(low.split()) <= 5 and not DATE_RANGE.search(line):
            if any(h in low for h in EDU_HEADERS):
                section = "edu"
            elif any(h in low for h in WORK_HEADERS) or low.startswith(("skills", "competenze", "lingue", "languages")):
                section = "other"
        if section == "edu" or EDU_CONTEXT.search(line):
            scoped.append(line)
    best, best_line = "", ""
    for line in scoped:
        if re.search(r"\b(scrum master|master chef|masterchef|toastmaster|webmaster|master data)\b", line, re.I):
            continue
        for level in ("phd", "master", "bachelor", "its", "high_school"):
            if re.search(EDU_PATTERNS[level], line, re.I):
                if not best or EDU_RANK[level] > EDU_RANK[best]:
                    best, best_line = level, line
                break
    school = next((l for l in scoped if SCHOOL_RE.search(l)), "")
    return {"level": best, "evidence": best_line, "school": _school_name(school)}


def _school_name(line: str) -> str:
    if not line:
        return ""
    for part in re.split(r"[|,;–—]", line):
        if SCHOOL_RE.search(part):
            return " ".join(part.split())[:80]
    return ""


# --------------------------------------------------------------------------- contracts

def extract_contracts(lines: list[str]) -> dict:
    """Only lines that state a wish/availability count — not past jobs ('Stage at Microsoft 2015-2016')."""
    pref_lines, under_header = [], 0
    for line in lines:
        if PREF_HEADER.search(line.strip("#*: ")):
            under_header = 4
            pref_lines.append(line)
            continue
        if under_header:
            under_header -= 1
            if not DATE_RANGE.search(line):
                pref_lines.append(line)
                continue
        if PREF_CUE.search(line) and not DATE_RANGE.search(line):
            pref_lines.append(line)
    found, ev = [], []
    for line in pref_lines:
        for key, _, pat in CONTRACTS:
            if re.search(pat, line, re.I) and key not in found:
                found.append(key)
                if line not in ev:
                    ev.append(line)
    return {"contracts": found, "evidence": " · ".join(ev)[:300]}


# --------------------------------------------------------------------------- all together

def extract_facets(clean_text_: str) -> dict:
    lines = [unicodedata.normalize("NFKC", l).strip() for l in clean_text_.splitlines() if l.strip()]
    city = extract_city(lines)
    edu = extract_education(lines)
    con = extract_contracts(lines)
    return {
        "city": city["city"], "province": city["province"], "city_evidence": city["evidence"],
        "education_level": edu["level"], "education_evidence": edu["evidence"], "school": edu["school"],
        "contracts": con["contracts"], "contracts_evidence": con["evidence"],
    }


def effective(c: dict) -> dict:
    """Extracted facets with HR corrections applied."""
    f = dict(c.get("facets") or {})
    for k, v in (c.get("overrides") or {}).items():
        f[k] = v
        f[f"{k}_edited"] = True
    return f


# --------------------------------------------------------------------------- filtering

def passes(c: dict, flt: Optional[dict]) -> bool:
    if not flt:
        return True
    f = effective(c)
    unknown_ok = flt.get("include_unknown", True)
    cities = [canon_city(x).casefold() for x in flt.get("cities") or [] if x]
    if cities:
        city = (f.get("city") or "").casefold()
        if city:
            if city not in cities:
                return False
        elif not unknown_ok:
            return False
    lvl = flt.get("min_education") or ""
    if lvl in EDU_RANK:
        have = f.get("education_level") or ""
        if have in EDU_RANK:
            if EDU_RANK[have] < EDU_RANK[lvl]:
                return False
        elif not unknown_ok:
            return False
    wanted = set(flt.get("contracts") or [])
    if wanted:
        have = set(f.get("contracts") or [])
        if have:
            if not (have & wanted):
                return False
        elif not unknown_ok:
            return False
    return True


def facet_options(cands: list[dict]) -> dict:
    cities: dict[str, int] = {}
    for c in cands:
        city = effective(c).get("city")
        if city:
            cities[city] = cities.get(city, 0) + 1
    return {
        "cities": [{"name": k, "count": v} for k, v in sorted(cities.items(), key=lambda kv: (-kv[1], kv[0]))],
        "education_levels": [{"key": k, "label": lab} for k, lab in EDU_LEVELS],
        "contracts": [{"key": k, "label": lab} for k, lab, _ in CONTRACTS],
    }
