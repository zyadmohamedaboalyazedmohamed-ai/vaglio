"""
The screening agent.

    question ──► PLAN     split into criteria (language / skill / experience / education)
             ──► CHECK    every candidate × every criterion  →  met / likely / no  + evidence
             ──► GROUP    "Matches everything" · "Matches some" · "No match"

Most checks are decided from the CV text itself (fast and can't be invented).
The local model is only asked about a criterion when the words aren't in the CV
(e.g. "leadership" written as "led a team of 6"), and its answer only counts if
the quote it gives is really in the CV.
"""

from __future__ import annotations

import datetime as dt
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from typing import Iterator

from core import (
    LANGUAGE_SYNONYMS, MAX_CV_CHARS, STOPWORDS, WORKERS, workers, VERDICT_PROMPT, Verdict, _SYN_LOOKUP,
    _chat, _dedupe, _term_regex, evidence_in_text, normalize, public,
)

# ---------------------------------------------------------------- vocab

SKILL_SYNONYMS = {
    "javascript": ["javascript", "js", "ecmascript"],
    "typescript": ["typescript", "ts"],
    "python": ["python"],
    "java": ["java"],
    "c++": ["c++", "cpp"],
    "c#": ["c#", "csharp", ".net"],
    "sql": ["sql", "mysql", "postgresql", "postgres", "sqlite", "t-sql", "oracle db"],
    "database": ["database", "databases", "sql", "mysql", "postgresql", "mongodb"],
    "react": ["react", "react.js", "reactjs"],
    "node": ["node", "node.js", "nodejs"],
    "machine learning": ["machine learning", "ml", "deep learning"],
    "ai": ["ai", "artificial intelligence", "machine learning", "llm"],
    "seo": ["seo", "search engine optimization", "search engine optimisation", "search engine optimalisation"],
    "microsoft office": ["microsoft office", "ms office", "office 365", "microsoft 365", "pacchetto office"],
    "pacchetto office": ["microsoft office", "ms office", "office 365", "microsoft 365", "pacchetto office"],
    "teamwork": ["teamwork", "team working", "lavoro di squadra", "lavoro in team", "lavorare in team"],
    "lavoro di squadra": ["teamwork", "team working", "lavoro di squadra", "lavoro in team", "lavorare in team"],
    "driving license": ["driving license", "driving licence", "patente", "patente b", "patente di guida"],
    "patente b": ["driving license", "driving licence", "patente", "patente b", "patente di guida"],
    "sales": ["sales", "vendite", "vendita", "commerciale"],
    "sviluppatore": ["developer", "sviluppatore", "sviluppatrice", "programmatore", "programmatrice", "software engineer"],
    "developer": ["developer", "sviluppatore", "sviluppatrice", "programmatore", "programmatrice", "software engineer"],
    "informatica": ["informatica", "computer science", "computer engineering", "ingegneria informatica", "informatics"],
    "computer science": ["informatica", "computer science", "computer engineering", "ingegneria informatica"],
    "ingegneria": ["ingegneria", "engineering"], "engineering": ["ingegneria", "engineering"],
    "ingegneria informatica": ["ingegneria informatica", "computer engineering", "computer science", "informatica"],
    "economia": ["economia", "economics", "business", "management"], "economics": ["economia", "economics"],
    "accounting": ["accounting", "contabilità", "contabilita", "ragioneria", "bookkeeping"],
    "gestione progetti": ["project management", "gestione progetti", "gestione dei progetti", "project manager"],
    "marketing digitale": ["digital marketing", "marketing digitale", "online marketing", "web marketing"],
    "digital marketing": ["digital marketing", "marketing digitale", "online marketing", "web marketing"],
    "assistenza clienti": ["customer service", "assistenza clienti", "customer support", "servizio clienti"],
    "excel": ["excel", "microsoft excel", "spreadsheets"],
    "project management": ["project management", "project manager", "pmp", "prince2", "scrum master",
                           "gestione progetti", "gestione dei progetti"],
    "marketing": ["marketing", "digital marketing", "online marketing", "content marketing"],
    "leadership": ["leadership", "team lead", "team leader", "led a team", "leading", "managed a team"],
    "management": ["management", "manager", "managed", "managing"],
    "mobile": ["mobile", "android", "ios", "flutter", "react native", "kotlin", "swift"],
    "web": ["web", "html", "css", "javascript", "frontend", "front-end"],
    "communication": ["communication", "communicating", "presentation", "public speaking", "comunicazione",
                      "capacità comunicative"],
    "customer service": ["customer service", "customer support", "support tickets", "help desk", "helpdesk",
                         "assistenza clienti", "servizio clienti"],
}

DEGREES = {
    "phd": ("PhD", ["phd", "ph.d", "doctorate", "doctoral", "dottorato"]),
    "master": ("Master's degree", ["master", "masters", "master's", "msc", "m.sc", "mba", "meng", "m.eng",
                                   "ma", "laurea magistrale"]),
    "bachelor": ("Bachelor's degree", ["bachelor", "bachelors", "bachelor's", "bsc", "b.sc", "ba", "b.a",
                                       "beng", "b.eng", "laurea triennale", "laurea"]),
    "high_school": ("High school diploma", ["diploma", "maturità", "maturita", "high school", "liceo",
                                            "istituto tecnico", "a-level", "a-levels", "btec"]),
}
ANY_DEGREE = [s for _, (_, sp) in DEGREES.items() for s in sp] + ["degree", "university", "graduated"]
EDU_WORDS = ["university", "università", "college", "school", "academy", "institute", "istituto",
             "education", "degree", "diploma", "bsc", "msc", "bachelor", "master", "phd", "laurea",
             "btec", "a-level", "a level", "gcse", "qualification"]

EXTRA_STOP = set("""speaker speakers speak speaks speaking fluent native expert advanced basic good excellent
    strong solid deep has have having with who whom which that know knows knowing can able someone people
    candidate candidates person show find list give me any all are there least minimum more than over
    plus also well as in on of the a an degree
    di del della dei delle degli da dal in con per su tra fra il lo la i gli le un una uno e ed o che è sono
    conoscenza conoscenze ottima ottime buona buone discreta capacità competenze competenza esperienza
    richiesta richiesto richiesti requisito requisiti gradita gradito graditi preferibile almeno
    chi ha hanno sa sanno conosce conoscono parla parlano vive vivono abita abitano lavora lavorano quale quali
    candidato candidata candidati persona persone qualcuno c'è ci sono mostra trova elenca cerco cerca dammi
    laureato laureata possiede possiedono nel nella nello nei negli nelle sul sulla sullo come anni""".split())

EDU_HEADERS = ["education", "istruzione", "formazione", "ausbildung", "studies", "qualifications", "academic", "formation"]
WORK_HEADERS = ["experience", "esperienza", "employment", "work history", "berufserfahrung", "career", "expérience"]

YEARS_RE = re.compile(r"(?:at\s+least\s+|min(?:imum)?\s+|more\s+than\s+|over\s+)?(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?|anni|jahre|ans)\b")
RANGE_RE = re.compile(
    r"((?:19|20)\d{2})\s*(?:-|–|—|to|until|till|al|bis)\s*(?:\w+\.?\s+)?((?:19|20)\d{2}|present|current|now|today|ongoing|oggi|attuale|heute|presente)",
    re.IGNORECASE,
)
TOKEN_RE = re.compile(r"\.?[\w][\w+#.'\-]*[\w+#]|\.?[\w+#]")


# ---------------------------------------------------------------- plan

@dataclass
class Criterion:
    id: int
    kind: str                     # language | skill | experience | education
    label: str
    alternatives: list[list[str]] = field(default_factory=list)  # OR-groups of spellings
    min_years: float = 0
    domain: list[str] = field(default_factory=list)              # e.g. ["marketing"]
    level: str = ""                                              # phd | master | bachelor | any


def _content_words(chunk: str) -> list[str]:
    out = []
    for tok in TOKEN_RE.findall(chunk):
        tok = tok.rstrip(".-'")
        if tok and tok not in STOPWORDS and tok not in EXTRA_STOP and not tok.isdigit():
            out.append(tok)
    return out


def _skill_spellings(phrase: str) -> list[str]:
    p = normalize(phrase)
    if p in SKILL_SYNONYMS:
        return SKILL_SYNONYMS[p]
    for key, syns in SKILL_SYNONYMS.items():
        if p in syns:
            return syns
    return [p]


def plan(question: str) -> list[Criterion]:
    q = normalize(question).replace("?", " ").replace("!", " ")
    chunks = [c.strip() for c in re.split(r"\s*(?:,|;|&|\band\b|\bplus\b|\bas well as\b|\balso\b|\be\b|\bund\b)\s*", q) if c.strip()]
    crits: list[Criterion] = []

    for chunk in chunks:
        alts = [a.strip() for a in re.split(r"\s*(?:\bor\b|/|\boppure\b|\bo\b|\boder\b)\s*", chunk) if a.strip()]

        # 1) years of experience
        m = YEARS_RE.search(chunk)
        if m:
            n = float(m.group(1))
            rest = YEARS_RE.sub(" ", chunk)
            dom = [w for w in _content_words(rest) if w not in {"experience", "years", "year"}]
            crits.append(Criterion(len(crits), "experience",
                                   f"{n:g}+ years" + (f" in {' '.join(dom)}" if dom else ""),
                                   min_years=n, domain=dom))
            continue

        # 2) spoken languages
        langs = [_SYN_LOOKUP[t] for t in TOKEN_RE.findall(chunk) if t in _SYN_LOOKUP]
        if langs:
            langs = _dedupe(langs)
            crits.append(Criterion(len(crits), "language",
                                   "Speaks " + " or ".join(l.title() for l in langs),
                                   alternatives=[LANGUAGE_SYNONYMS[l] for l in langs]))
            continue

        # 3) education
        words = TOKEN_RE.findall(chunk)
        level = next((k for k in ("phd", "master", "bachelor", "high_school")
                      if any(" " in sp_ and re.search(r"(?<!\w)" + re.escape(sp_) + r"(?!\w)", chunk) for sp_ in DEGREES[k][1])), "")
        level = level or next((k for k in ("phd", "master", "bachelor", "high_school") if any(w in DEGREES[k][1] for w in words)), "")
        if level or "degree" in words or "graduate" in words or "graduated" in words:
            degree_words = {x for _, (_, sp) in DEGREES.items() for s_ in sp for x in s_.split()}
            field_words = [w for w in _content_words(chunk)
                           if w not in degree_words
                           and w not in {"graduate", "graduated", "studied", "study", "field"}]
            name = DEGREES[level][0] if level else "University degree"
            crits.append(Criterion(len(crits), "education",
                                   name + (f" in {' '.join(field_words)}" if field_words else ""),
                                   level=level or "any", domain=field_words))
            continue

        # 4) skills (each "or" alternative is a phrase)
        groups, labels = [], []
        for a in alts:
            words = _content_words(a)
            if not words:
                continue
            phrase = " ".join(w for w in words if w not in {"experience", "skills", "skill", "knowledge"}) or " ".join(words)
            groups.append(_skill_spellings(phrase))
            labels.append(phrase)
        if groups:
            crits.append(Criterion(len(crits), "skill", " or ".join(l.title() if len(l) > 3 else l.upper() for l in labels),
                                   alternatives=groups))
    return crits


# ---------------------------------------------------------------- text helpers

def clean_text(text: str) -> str:
    """OCR markdown → one table row per line, no HTML tags."""
    t = re.sub(r"\s*</t[dh]>\s*<t[dh][^>]*>\s*", " | ", text, flags=re.I)
    t = re.sub(r"</tr>|<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"(?:\s*\|\s*)+(?=\n|$)", "", t)          # trailing empty cells
    t = re.sub(r"(?:\|\s*){2,}", "| ", t)
    t = re.sub(r"[ \t]+", " ", t)
    return "\n".join(l.strip(" |") for l in t.splitlines() if l.strip(" |"))


def find_line(text: str, spellings: list[str], width: int = 160) -> str:
    for sp in spellings:
        m = _term_regex(sp).search(text)
        if m:
            s = text.rfind("\n", 0, m.start()) + 1
            e = text.find("\n", m.end())
            line = text[s: e if e != -1 else len(text)].strip(" •-*\t|")
            if len(line) > width:
                i = max(0, m.start() - s - width // 2)
                line = ("…" if i else "") + line[i:i + width].strip() + "…"
            return line
    return ""


def _has_any(text: str, spellings: list[str]) -> bool:
    return any(_term_regex(s).search(text) for s in spellings)


def experience_years(text: str) -> tuple[float, list[str]]:
    """Total years covered by job date ranges (education ranges are skipped)."""
    lines = text.splitlines()
    now = dt.date.today().year
    spans, shown = [], []
    section = ""
    for i, line in enumerate(lines):
        low = normalize(line).strip("#*: ")
        if len(low.split()) <= 4 and not RANGE_RE.search(line):       # a section header?
            if any(w in low for w in EDU_HEADERS):
                section = "edu"
            elif any(w in low for w in WORK_HEADERS):
                section = "work"
        for m in RANGE_RE.finditer(line):
            ctx = normalize(" ".join(lines[i: i + 2]))                 # this line + the next one
            if section == "edu" or any(re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", ctx) for w in EDU_WORDS):
                continue
            a = int(m.group(1))
            b = now if not m.group(2)[0].isdigit() else int(m.group(2))
            if 1950 <= a <= b <= now + 1:
                spans.append((a, b))
                shown.append(m.group(0))
    spans.sort()
    total, cur = 0, None
    for a, b in spans:                       # merge overlapping jobs
        if cur and a <= cur[1]:
            cur = (cur[0], max(cur[1], b))
        else:
            if cur:
                total += cur[1] - cur[0]
            cur = (a, b)
    if cur:
        total += cur[1] - cur[0]
    return float(total), _dedupe(shown)


# ---------------------------------------------------------------- check

def _ai_check(c: dict, text: str, crit: Criterion) -> dict | None:
    """Ask the local model; accept only if its quote is really in the CV."""
    try:
        raw = _chat(
            [{"role": "system", "content": VERDICT_PROMPT},
             {"role": "user", "content": f"CV:\n{text[:MAX_CV_CHARS]}\n\nRequirement: {crit.label}"}],
            fmt=Verdict.model_json_schema(), num_predict=160,
        )
        v = Verdict.model_validate_json(raw)
    except Exception:  # noqa: BLE001  (model offline / bad JSON → just no AI opinion)
        return None
    ev = v.evidence.strip()
    if v.match and len(ev) >= 4 and evidence_in_text(ev, text) and _quote_supports(ev, crit):
        return {"status": "likely", "evidence": ev, "note": "Found by AI — check the quote"}
    return None


def _quote_supports(evidence: str, crit: Criterion) -> bool:
    """The quote must actually talk about the requirement: it has to share a word
    (or a word stem, e.g. 'analytical' for 'analytics') with one of its spellings.
    Tiny models often 'prove' a skill with a heading like 'Education' or an
    unrelated line; a line that exists in the CV is not enough on its own."""
    ev_words = set(re.findall(r"[a-zà-ÿ0-9+#]+", normalize(evidence)))
    for spellings in crit.alternatives:
        for sp in spellings:
            for tok in re.findall(r"[a-zà-ÿ0-9+#]+", normalize(sp)):
                if len(tok) < 2 or tok in STOPWORDS or tok in EXTRA_STOP:
                    continue
                if tok in ev_words:
                    return True
                stem = tok[:5]
                if len(tok) >= 5 and any(w.startswith(stem) for w in ev_words):
                    return True
    return False


def check(c: dict, text: str, crit: Criterion, use_ai: bool) -> dict:
    p = c.get("profile", {})

    if crit.kind == "language":
        for spellings in crit.alternatives:
            if _has_any(text, spellings):
                return {"status": "met", "evidence": find_line(text, spellings), "note": ""}
        written = p.get("cv_language", "")
        for spellings in crit.alternatives:
            if written and written.lower() == spellings[0]:
                return {"status": "likely", "evidence": "",
                        "note": f"Not listed as a language, but the CV is written in {written}"}
        return {"status": "no", "evidence": "", "note": "Not mentioned in the CV"}

    if crit.kind == "experience":
        years, ranges = experience_years(text)
        if years == 0 and p.get("years_experience"):
            years = float(p["years_experience"])
        dom_ok = all(_has_any(text, _skill_spellings(w)) for w in crit.domain)
        dom_line = find_line(text, [s for w in crit.domain for s in _skill_spellings(w)]) if crit.domain else ""
        if years == 0:
            return {"status": "no", "evidence": dom_line, "note": "No job dates found in the CV"}
        note = f"≈{years:g} years of work ({', '.join(ranges[:4])})" if ranges else f"≈{years:g} years"
        if crit.domain and not dom_ok:
            return {"status": "no", "evidence": "", "note": f"{note}, but nothing about {' '.join(crit.domain)}"}
        if years >= crit.min_years:
            return {"status": "met" if not crit.domain else "likely", "evidence": dom_line,
                    "note": note + (f"; mentions {' '.join(crit.domain)}" if crit.domain else "")}
        return {"status": "no", "evidence": dom_line, "note": f"Only {note}"}

    if crit.kind == "education":
        spell = DEGREES[crit.level][1] if crit.level in DEGREES else ANY_DEGREE
        if crit.level == "bachelor":   # a master or PhD also satisfies "bachelor"
            spell = spell + DEGREES["master"][1] + DEGREES["phd"][1]
        if crit.level == "master":
            spell = spell + DEGREES["phd"][1]
        if crit.level == "high_school":   # any higher degree also counts
            spell = spell + DEGREES["bachelor"][1] + DEGREES["master"][1] + DEGREES["phd"][1]
        if not _has_any(text, spell):
            return {"status": "no", "evidence": "", "note": "No such degree found"}
        line = find_line(text, spell)
        if crit.domain and not all(_has_any(text, _skill_spellings(w)) for w in crit.domain):
            return {"status": "no", "evidence": line, "note": f"Has a degree, but not in {' '.join(crit.domain)}"}
        return {"status": "met", "evidence": line, "note": ""}

    # skill
    for spellings in crit.alternatives:
        if _has_any(text, spellings):
            return {"status": "met", "evidence": find_line(text, spellings), "note": ""}
    for spellings in crit.alternatives:          # all words present separately
        words = [w for w in spellings[0].split() if len(w) > 2]
        if len(words) > 1 and all(_has_any(text, [w]) for w in words):
            return {"status": "likely", "evidence": find_line(text, words[:1]),
                    "note": f"Words found separately: {', '.join(words)}"}
    if use_ai:
        ai = _ai_check(c, text, crit)
        if ai:
            return ai
    return {"status": "no", "evidence": "", "note": "Not found in the CV"}


def evaluate(c: dict, crits: list[Criterion], use_ai: bool) -> dict:
    text = clean_text(c.get("text", ""))
    checks = [{"id": cr.id, **check(c, text, cr, use_ai)} for cr in crits]
    pts = sum({"met": 1.0, "likely": 0.6}.get(ch["status"], 0) for ch in checks)
    n_ok = sum(ch["status"] != "no" for ch in checks)
    group = "all" if n_ok == len(checks) else "some" if n_ok else "none"
    return {"type": "result", "candidate": public(c), "group": group,
            "score": round(pts / max(1, len(checks)), 3), "checks": checks}


def run(cands: list[dict], question: str, use_ai: bool = True, filters: dict | None = None) -> Iterator[dict]:
    from facets import passes

    cands = [c for c in cands if passes(c, filters)]
    crits = plan(question)
    if not crits:
        yield {"type": "error", "message": "I couldn't find a skill, language, degree or years of experience "
                                           "in that question. Try: “Python and Arabic”, “5+ years in marketing”."}
        return
    yield {"type": "plan", "criteria": [asdict(c) for c in crits], "total": len(cands)}
    with ThreadPoolExecutor(max_workers=workers()) as pool:
        futs = [pool.submit(evaluate, c, crits, use_ai) for c in cands]
        for f in as_completed(futs):
            yield f.result()
