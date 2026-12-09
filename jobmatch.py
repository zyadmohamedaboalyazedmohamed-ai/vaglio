"""
Match candidates to a job description ("the perfect candidate"), with reasons.

  1. ANALYZE  the description → requirements (must-have / nice-to-have) + suggested filters
              - rules: languages, years of experience, degrees, contract type, work city
              - vocabulary: skills already present in your candidate pool + common skills
              - local model: other requirement phrases, kept ONLY if they are written in the description
     HR can edit the list before matching.
  2. MATCH    every candidate × every requirement → met / likely / missing + the CV line as proof
  3. RANK     must-haves weigh double; tiers + a plain-language "why" built only from verified checks
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from typing import Iterator, Literal, Optional

from pydantic import BaseModel

from agent import (
    DEGREES, SKILL_SYNONYMS, YEARS_RE, Criterion, _skill_spellings, check, clean_text, experience_years, plan,
)
from core import WORKERS, _chat, workers, _dedupe, _term_regex, normalize, public
from facets import (
    CONTRACT_LABEL, CONTRACTS, EDU_LABEL, EDU_PATTERNS, EDU_RANK, KNOWN_CITY_CS_RE, canon_city, effective, passes,
)

NICE = re.compile(r"\b(nice to have|preferred|preferably|a plus|is a plus|plus|bonus|desirable|ideally|advantage|"
                  r"gradit[oaie]|preferibil\w*|costituir[àa] titolo|titolo preferenziale|apprezzat[oaie]|"
                  r"auspicabil\w*|un plus|ottional\w*|optional)\b", re.I)
MUST = re.compile(r"\b(required|must|mandatory|essential|requirements?|richiest[oaie]|requisit[oi]|necessari[oa]|"
                  r"obbligatori[oa]|indispensabil[ei]|fondamental[ei])\b", re.I)
WORK_CITY = re.compile(r"\b(?:sede(?: di lavoro)?|luogo di lavoro|location|based in|office in|sede a|lavoro a|"
                       r"presso la sede di|job location|work location)\s*[:\-]?\s*([A-ZÀ-Ý][\wÀ-ÿ'’-]+(?:\s+[A-ZÀ-Ý][\wÀ-ÿ'’-]+)?)")
COMMON_SKILLS = """python java javascript typescript c++ c# .net php ruby go rust kotlin swift sql mysql postgresql
mongodb html css react angular vue node.js django flask spring laravel docker kubernetes aws azure gcp linux git
excel word powerpoint outlook sap salesforce hubspot photoshop illustrator indesign figma canva autocad solidworks
revit sketchup blender premiere seo sem google analytics google ads wordpress shopify power bi tableau
machine learning data analysis statistics r matlab plc arduino networking cisco cybersecurity accounting
bookkeeping payroll logistics warehouse forklift welding haccp customer service sales marketing social media
copywriting project management scrum agile teamwork leadership communication problem solving negotiation""".split()
MULTI_SKILLS = ["google analytics", "google ads", "power bi", "machine learning", "data analysis", "customer service",
                "social media", "project management", "problem solving", "microsoft office", "pacchetto office",
                "assistenza clienti", "lavoro di squadra", "gestione progetti", "marketing digitale",
                "digital marketing", "patente b", "driving license", "driving licence", "public speaking"]
GENERIC = set("""team company azienda candidate candidato candidata role ruolo position posizione job lavoro work
opportunity opportunità growth crescita environment ambiente client clienti customers people persone""".split())


class _Req(BaseModel):
    text: str
    importance: Literal["must", "nice"] = "must"


class _Reqs(BaseModel):
    requirements: list[_Req] = []


AI_PROMPT = (
    "You read a job description (Italian or English). List what the ideal CANDIDATE must have: skills, tools, "
    "spoken languages, degrees, certifications, licences, years of experience. Each item: 1 to 4 words copied "
    "from the text. importance = 'nice' if the text says preferred / a plus / gradito / preferibile, else 'must'. "
    "Do not list company benefits or duties. Do not invent anything. Reply with JSON only."
)


# ------------------------------------------------------------------ analyze

def _split_lines(jd: str) -> list[str]:
    parts = []
    for raw in jd.replace("\r", "").split("\n"):
        raw = raw.strip(" \t-•*·▪●◦–")
        if not raw:
            continue
        parts += [p.strip() for p in re.split(r"(?<=[.;!?])\s+(?=[A-ZÀ-Ý])|;\s*", raw) if p.strip()]
    return parts


def _vocab(cands: list[dict]) -> list[str]:
    v = set(COMMON_SKILLS) | set(MULTI_SKILLS) | set(SKILL_SYNONYMS)
    for c in cands:
        for s in (c.get("profile") or {}).get("skills", []):
            s = normalize(s)
            if 2 <= len(s) <= 40 and len(s.split()) <= 4:
                v.add(s)
    return sorted(v, key=len, reverse=True)


def _key(text: str) -> str:
    sp = _skill_spellings(normalize(text))
    return sp[0] if sp else normalize(text)


def analyze(jd: str, cands: list[dict], use_ai: bool = True) -> dict:
    lines = _split_lines(jd)
    reqs: list[dict] = []
    seen: set[str] = set()

    def add(req: dict) -> None:
        k = req["kind"] + ":" + (req.get("key") or _key(req["text"]))
        if k in seen:
            if req["importance"] == "must":           # a must elsewhere wins over a nice
                for r in reqs:
                    if r["kind"] + ":" + (r.get("key") or _key(r["text"])) == k:
                        r["importance"] = "must"
            return
        seen.add(k)
        reqs.append(req)

    vocab = _vocab(cands)
    for line in lines:
        imp = "nice" if NICE.search(line) else "must"
        low = normalize(line)
        # languages, years, degrees via the same planner as search
        for cr in plan(line):
            if cr.kind == "language":
                add({"text": cr.label, "kind": "language", "importance": imp, "source": "rule",
                     "alternatives": cr.alternatives, "key": cr.label.casefold()})
            elif cr.kind == "experience":
                dom = _experience_field(line)
                add({"text": f"{cr.min_years:g}+ years" + (f" as/in {' '.join(dom)}" if dom else " of experience"),
                     "kind": "experience", "importance": imp, "source": "rule", "min_years": cr.min_years,
                     "domain": dom, "key": f"exp{cr.min_years}"})
        # education level (also high school, which the search planner doesn't cover)
        if re.search(r"\b(laureando|laureanda|studente|student)\b", low) is None:
            # "diploma o laurea in corso" -> the LOWEST level mentioned is the minimum; degrees "in corso"
            # (in progress) don't count as a requirement
            edu_line = re.sub(r"\b(laurea|degree|master|bachelor)\w*\s+(in corso|in progress|ongoing)\b", " ", line, flags=re.I)
            levels = [lv for lv in ("high_school", "its", "bachelor", "master", "phd")
                      if re.search(EDU_PATTERNS[lv], edu_line, re.I)]
            if levels:
                level = levels[0]
                fields = [] if level == "high_school" else _degree_fields(edu_line)
                add({"text": EDU_LABEL[level] + " or higher" + (f" — {' / '.join(fields)}" if fields else ""),
                     "kind": "education", "importance": imp, "source": "rule", "level": level,
                     "fields": fields, "key": f"edu{level}"})
        # skills from vocabulary (longest first; a matched phrase is removed so "Google Analytics"
        # doesn't also produce "Google" and "Analytics")
        for term in vocab:
            if len(term) < 2 or term in GENERIC:
                continue
            if _term_regex(term).search(low):
                low = _term_regex(term).sub(" | ", low)
                orig = _term_regex(term).search(line)          # keep the job ad's own spelling ("Power BI")
                shown = orig.group(0) if orig else term
                if shown.islower() and len(shown) <= 3:
                    shown = shown.upper()
                elif shown[:1].islower():
                    shown = shown[0].upper() + shown[1:]
                add({"text": shown,
                     "kind": "skill", "importance": imp, "source": "rule", "key": _key(term)})

    ai_used = False
    if use_ai:
        try:
            raw = _chat([{"role": "system", "content": AI_PROMPT}, {"role": "user", "content": jd[:6000]}],
                        fmt=_Reqs.model_json_schema(), num_predict=500)
            ai_used = True
            flat = normalize(jd)
            for r in _Reqs.model_validate_json(raw).requirements[:30]:
                t = " ".join(r.text.split()).strip(" .,:;")
                n = normalize(t)
                words = [w for w in re.findall(r"[\w+#.]+", n) if len(w) > 1]
                if not words or len(words) > 5 or all(w in GENERIC for w in words):
                    continue
                if not all(re.search(r"(?<![\w])" + re.escape(w) + r"(?![\w])", flat) for w in words):
                    continue                          # not written in the description → invented, dropped
                crs = plan(t)
                if crs and crs[0].kind in ("language", "experience", "education"):
                    continue                          # rules already handle these reliably
                if any(re.search(pat, t, re.I) for pat in EDU_PATTERNS.values()):
                    continue
                if any(_key(t) == r.get("key") or normalize(t) in normalize(r["text"]) for r in reqs):
                    continue
                add({"text": t, "kind": "skill", "importance": r.importance, "source": "ai", "key": _key(t)})
        except Exception:  # noqa: BLE001 - model offline → rules only
            ai_used = False

    # a skill that only repeats a degree field or an experience field is not a separate requirement
    covered = set()
    for r in reqs:
        for fld in r.get("fields") or []:
            covered |= {fld, *fld.split()}
        covered |= set(r.get("domain") or [])
    covered_keys = {_key(x) for x in covered}
    reqs = [r for r in reqs if not (r["kind"] == "skill" and (normalize(r["text"]) in covered or r.get("key") in covered_keys))]
    for i, r in enumerate(reqs):
        r["id"] = i
    return {"requirements": reqs, "filters": suggest_filters(jd, cands), "ai_used": ai_used}


FIELD_STOP = {"maturità", "maturita", "corso", "progress", "ongoing", "o", "or", "e", "and", "equivalente", "equivalent", "affini", "affine", "related", "simili",
              "materie", "discipline", "ambito", "campo", "field", "the", "a", "un", "una", "with", "con",
              "preferibilmente", "preferably", "similar", "analoghe", "analoga", "tecniche", "technical", "degree",
              "laurea", "triennale", "magistrale", "specialistica", "diploma", "master", "bachelor", "phd",
              "dottorato", "msc", "bsc", "of", "in", "di", "the", "s", "is", "required", "richiesta", "richiesto"}


def _degree_fields(line: str) -> list[str]:
    """'Laurea in Informatica o Ingegneria Informatica' -> ['informatica', 'ingegneria informatica']"""
    m = re.search(r"(?:laurea|degree|master|bachelor|diploma|dottorato|phd|msc|bsc)\w*(?:\s+\w+)?\s+(?:in|di|of)\s+"
                  r"([A-Za-zÀ-ÿ ,/]+)", line, re.I)
    if not m:
        return []
    out = []
    for alt in re.split(r"\s*(?:,|/|\bo\b|\bor\b|\boppure\b)\s*", m.group(1)):
        words = [w for w in alt.casefold().split() if w not in FIELD_STOP]
        if words:
            out.append(" ".join(words[:3]))
    return _dedupe(out)[:4]


EXP_FIELD = re.compile(r"(?:\d+\s*\+?\s*(?:years?|yrs?|anni)[^.;]*?)\b(?:in|as|come|nel(?:la|lo)?|nel settore(?: del| della)?|"
                       r"of experience (?:in|as)|di esperienza (?:in|come|nel(?:la)?))\s+([A-Za-zÀ-ÿ ]{3,40})", re.I)


def _experience_field(line: str) -> list[str]:
    m = EXP_FIELD.search(line)
    if not m:
        return []
    words = [w for w in m.group(1).casefold().split() if w not in FIELD_STOP and w not in
             {"esperienza", "experience", "ruolo", "role", "analogo", "simile", "settore", "maturata", "posizione",
              "similar", "almeno", "least", "years", "anni", "un", "uno", "ambito", "come", "as", "nel", "the"}]
    return words[:2]


def suggest_filters(jd: str, cands: list[dict]) -> dict:
    cities = []
    m = WORK_CITY.search(jd)
    if m:
        cities.append(canon_city(m.group(1)))
    for m in KNOWN_CITY_CS_RE.finditer(re.sub(r"\bNice to have\b", " ", jd, flags=re.I)):
        c = canon_city(m.group(1))
        if c not in cities:
            cities.append(c)
    pool = {(effective(c).get("city") or "").casefold() for c in cands}
    contracts = [k for k, _, pat in CONTRACTS if re.search(pat, jd, re.I)]
    return {"cities": cities[:5], "cities_in_pool": [c for c in cities if c.casefold() in pool],
            "contracts": contracts, "min_education": ""}


# ------------------------------------------------------------------ match

W = {"must": 2.0, "nice": 1.0}
V = {"met": 1.0, "likely": 0.6, "no": 0.0}


def _criterion(req: dict, i: int) -> Optional[Criterion]:
    kind = req.get("kind")
    if kind == "language" and req.get("alternatives"):
        return Criterion(i, "language", req["text"], alternatives=req["alternatives"])
    if kind == "experience":
        return Criterion(i, "experience", req["text"], min_years=float(req.get("min_years") or 0),
                         domain=req.get("domain") or [])
    if kind == "skill" and req.get("key"):
        return Criterion(i, "skill", req["text"], alternatives=[_skill_spellings(req["key"])])
    crs = plan(req["text"])                           # typed by HR → understand it like a search
    if crs:
        c = crs[0]
        c.id, c.label = i, req["text"]
        return c
    return None


def _edu_check(c: dict, req: dict) -> dict:
    f = effective(c)
    have, need = f.get("education_level") or "", req.get("level") or "bachelor"
    ev = f.get("education_evidence") or ""
    if have not in EDU_RANK:
        return {"status": "no", "evidence": "", "note": "Education level not found in the CV"}
    if EDU_RANK[have] < EDU_RANK[need]:
        return {"status": "no", "evidence": ev, "note": f"Highest level: {EDU_LABEL[have]}"}
    fields = req.get("fields") or []
    if fields:
        text = clean_text(c.get("text", ""))
        if not any(all(any(_term_regex(s).search(text) for s in _skill_spellings(w)) for w in fld.split())
                   or any(_term_regex(s).search(text) for s in _skill_spellings(fld)) for fld in fields):
            return {"status": "likely", "evidence": ev,
                    "note": f"{EDU_LABEL[have]}, but the field ({' / '.join(fields)}) isn't stated"}
    return {"status": "met", "evidence": ev, "note": EDU_LABEL[have]}


def evaluate(c: dict, reqs: list[dict], use_ai: bool) -> dict:
    text = clean_text(c.get("text", ""))
    checks = []
    for r in reqs:
        if r.get("kind") == "education":
            res = _edu_check(c, r)
        else:
            cr = _criterion(r, r["id"])
            res = check(c, text, cr, use_ai) if cr else {"status": "no", "evidence": "", "note": "Not understood"}
        checks.append({"id": r["id"], **res})

    tot = sum(W[r["importance"]] for r in reqs) or 1
    score = sum(W[r["importance"]] * V[ch["status"]] for r, ch in zip(reqs, checks)) / tot
    musts = [(r, ch) for r, ch in zip(reqs, checks) if r["importance"] == "must"]
    nices = [(r, ch) for r, ch in zip(reqs, checks) if r["importance"] == "nice"]
    must_missing = [r["text"] for r, ch in musts if ch["status"] == "no"]
    if not must_missing and score >= 0.85:
        tier = "excellent"
    elif len(must_missing) <= 1 and score >= 0.6:
        tier = "good"
    elif score >= 0.35:
        tier = "partial"
    else:
        tier = "weak"
    return {"type": "result", "candidate": public(c), "score": round(score, 3), "tier": tier,
            "checks": checks, "why": explain(c, text, reqs, checks, musts, nices, must_missing)}


def explain(c, text, reqs, checks, musts, nices, must_missing) -> dict:
    """Plain-language reasons, built only from verified checks and facts read from the CV."""
    m_ok = sum(ch["status"] != "no" for _, ch in musts)
    n_ok = sum(ch["status"] != "no" for _, ch in nices)
    parts = []
    if musts:
        parts.append(f"meets {m_ok} of {len(musts)} must-haves")
    if nices:
        parts.append(f"{n_ok} of {len(nices)} nice-to-haves")
    headline = ("Has every must-have" if musts and not must_missing else
                "Missing " + ", ".join(must_missing[:3]) if must_missing else "Matches the profile")
    strengths = [{"text": r["text"], "evidence": ch["evidence"], "likely": ch["status"] == "likely"}
                 for r, ch in zip(reqs, checks) if ch["status"] != "no"]
    gaps = [{"text": r["text"], "importance": r["importance"], "note": ch["note"]}
            for r, ch in zip(reqs, checks) if ch["status"] == "no"]
    f = effective(c)
    facts = []
    yrs, _ = experience_years(text)
    if yrs:
        facts.append(f"≈{yrs:g} years of work")
    if f.get("education_level"):
        facts.append(EDU_LABEL[f["education_level"]] + (f" ({f['school']})" if f.get("school") else ""))
    if f.get("city"):
        facts.append(f"lives in {f['city']}" + (f" ({f['province']})" if f.get("province") else ""))
    if f.get("contracts"):
        facts.append("looking for " + ", ".join(CONTRACT_LABEL[k].split(" / ")[0].lower() for k in f["contracts"]))
    sentence = headline + ": " + ", ".join(parts) + "." if parts else headline + "."
    if strengths:
        def short(r):
            if r.get("kind") == "education":
                return "education"
            if r.get("kind") == "experience":
                return f"{float(r.get('min_years') or 0):g}+ years' experience"
            return r["text"].replace("Speaks ", "")
        ok_reqs = [r for r, ch in zip(reqs, checks) if ch["status"] != "no"]
        top = [short(r) for r in ok_reqs[:5]]
        sentence += " Strong on " + ", ".join(top) + "."
    return {"summary": sentence, "strengths": strengths, "gaps": gaps, "facts": facts}


def match(cands: list[dict], reqs: list[dict], filters: Optional[dict], use_ai: bool = True) -> Iterator[dict]:
    reqs = [dict(r, id=i, importance=r.get("importance") if r.get("importance") in W else "must")
            for i, r in enumerate(reqs) if (r.get("text") or "").strip()]
    pool = [c for c in cands if passes(c, filters)]
    yield {"type": "plan", "requirements": reqs, "total": len(pool), "filtered_out": len(cands) - len(pool)}
    if not reqs or not pool:
        return
    with ThreadPoolExecutor(max_workers=workers()) as ex:
        futs = [ex.submit(evaluate, c, reqs, use_ai) for c in pool]
        for fu in as_completed(futs):
            yield fu.result()
