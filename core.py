"""
Vaglio core: parsing, profile extraction, storage and candidate search.

Pipeline
--------
1. Parse   - LiteParse + OCRia-nano turns each PDF/image CV into text (cached by file hash).
2. Extract - the local LLM turns each CV into a structured profile (name, skills,
             languages, years of experience...) ONCE, at upload time.
3. Search  - every question is checked against each candidate separately:
               * a fast keyword pass (with language synonyms, e.g. German = Deutsch)
               * an LLM verdict per candidate that must quote evidence from the CV
             The quote is checked against the real CV text, so hallucinated
             matches are flagged instead of silently trusted.

Checking candidates one by one (instead of pasting every CV into one prompt)
is what makes this work with many CVs and with a small 0.8B model.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Iterator, Optional

from pydantic import BaseModel, Field

# --------------------------------------------------------------------------- config

# Tiny extraction model: reads each CV into JSON and gives the yes/no verdict per candidate.
MODEL = os.getenv("CV_MODEL", "hf.co/LiquidAI/LFM2.5-350M-GGUF:Q4_K_M")
# Bigger model only for the free-form "Ask about the pool" tab (comparing/reasoning).
ASK_MODEL = os.getenv("CV_ASK_MODEL", "qwen3.5:0.8b")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
NUM_CTX = int(os.getenv("CV_NUM_CTX", "8192"))          # Ollama's default is too small for CVs
MAX_CV_CHARS = int(os.getenv("CV_MAX_CHARS", "12000"))   # per-candidate text sent to the LLM
WORKERS = int(os.getenv("CV_WORKERS", "2"))              # match OLLAMA_NUM_PARALLEL for speed

DATA_DIR = Path(os.getenv("CV_DATA_DIR", "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "candidates.json"

SUPPORTED_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".docx", ".txt", ".md"}


def workers() -> int:
    """Parallel model calls: Ollama runs ~2 at a time; cloud APIs can take more."""
    import providers
    return max(WORKERS, 6) if providers.is_cloud() else max(1, WORKERS)


def _ollama():
    import ollama  # imported lazily so the app can start and report a clear error
    return ollama.Client(host=OLLAMA_HOST)


def _chat(messages: list[dict], fmt: Optional[dict] = None, num_predict: int = 512, model: str = "") -> str:
    """One call to the AI: local Ollama by default, or the cloud API chosen in Settings.
    Deterministic, JSON-schema output if asked."""
    import providers

    if providers.is_cloud():
        return providers.cloud_chat(messages, fmt=fmt, max_tokens=max(num_predict, 256))
    kwargs = dict(
        model=model or MODEL,
        messages=messages,
        keep_alive="30m",
        options={"temperature": 0.0, "num_predict": num_predict, "num_ctx": NUM_CTX},
    )
    if fmt is not None:
        kwargs["format"] = fmt
    client = _ollama()
    try:
        resp = client.chat(think=False, **kwargs)
    except TypeError:  # older ollama-python without the `think` argument
        resp = client.chat(**kwargs)
    except Exception as e:  # noqa: BLE001 - e.g. "model does not support thinking"
        if "think" not in str(e).lower():
            raise
        resp = client.chat(**kwargs)
    return resp.message.content or ""


def _installed(name: str, models: list[str]) -> bool:
    n = name.lower()
    return any(m.lower() == n or m.lower() == n + ":latest" for m in models)


def model_status() -> dict:
    """What the status pill shows: local Ollama models, or the cloud provider in use."""
    import providers

    s = providers.load()
    if s["provider"] == "cloud":
        c = s["cloud"]
        problems = providers.cloud_problems(s)
        return {"ok": not problems, "mode": "cloud", "provider": providers.provider_label(s), "model": c.get("model"),
                "ask_model": c.get("model"), "model_installed": not problems, "ask_model_installed": not problems,
                "host": c.get("base_url"), "error": problems[0] if problems else ""}
    return {"mode": "local", **ollama_status()}


def ollama_status() -> dict:
    try:
        models = [m.model for m in _ollama().list().models]
        return {
            "ok": True,
            "model": MODEL,
            "ask_model": ASK_MODEL,
            "model_installed": _installed(MODEL, models),
            "ask_model_installed": _installed(ASK_MODEL, models),
            "host": OLLAMA_HOST,
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "model": MODEL, "model_installed": False, "host": OLLAMA_HOST, "error": str(e)}


# --------------------------------------------------------------------------- parsing

class CVParser:
    """LiteParse + OCRia-nano (your original setup), with plain fallbacks."""

    def __init__(self) -> None:
        self._lp = None
        self.backend = "fallback"
        try:
            from liteparse import LiteParse

            self._lp = LiteParse(
                ocr_enabled=True,
                ocr_backend="ocria-nano",
                output_format="markdown",
                dpi=250,
                quiet=True,
            )
            self.backend = "liteparse/ocria-nano"
        except Exception:  # noqa: BLE001
            pass
        self._lock = threading.Lock()  # OCR models are rarely thread-safe

    def parse(self, path: Path) -> str:
        ext = path.suffix.lower()
        if ext in {".txt", ".md"}:
            return path.read_text(encoding="utf-8", errors="ignore")
        if ext == ".docx":
            from docx import Document  # pip install python-docx
            return "\n".join(p.text for p in Document(str(path)).paragraphs)
        if self._lp is not None:
            with self._lock:
                return self._lp.parse(str(path)).text or ""
        if ext == ".pdf":
            from pypdf import PdfReader
            return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
        raise RuntimeError("Image CVs need LiteParse with OCR installed (pip install liteparse).")


# --------------------------------------------------------------------------- schemas

class Profile(BaseModel):
    name: str = ""
    title: str = Field("", description="Current or most recent job title")
    email: str = ""
    phone: str = ""
    location: str = ""
    years_experience: Optional[float] = None
    languages: list[str] = Field(default_factory=list, description="Spoken languages, e.g. English, Arabic")
    skills: list[str] = Field(default_factory=list, description="Technical and professional skills")
    education: list[str] = Field(default_factory=list)
    summary: str = Field("", description="One sentence summary of the candidate")


class Verdict(BaseModel):
    match: bool
    evidence: str = Field("", description="Short exact quote copied from the CV that proves the match")
    reason: str = Field("", description="One short sentence")


PROFILE_PROMPT = (
    "You extract facts from a CV. Use ONLY information written in the CV. "
    "Leave a field empty if it is not stated. Do not invent anything. "
    "languages = ONLY human spoken languages that are written by name in the CV "
    "(e.g. a 'Languages' section). Phrases like 'a range of languages' mean programming "
    "languages: do NOT list any spoken language for them. If no spoken language is named, "
    "languages must be an empty list. "
    "Reply with JSON only."
)

VERDICT_PROMPT = (
    "You are an HR screening assistant. You get ONE candidate's CV and a requirement. "
    "Decide if the CV clearly shows the candidate meets the requirement. "
    "If yes, copy a short EXACT quote from the CV as evidence. "
    "If the CV does not mention it, match=false. Never guess. Reply with JSON only."
)


# --------------------------------------------------------------------------- storage

class Store:
    def __init__(self) -> None:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._items: dict[str, dict] = {}
        if DB_PATH.exists():
            self._items = json.loads(DB_PATH.read_text(encoding="utf-8"))

    def _save(self) -> None:
        tmp = DB_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._items, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(DB_PATH)

    def all(self) -> list[dict]:
        with self._lock:
            return sorted(self._items.values(), key=lambda c: c["added_at"], reverse=True)

    def get(self, cid: str) -> Optional[dict]:
        return self._items.get(cid)

    def put(self, cand: dict) -> None:
        with self._lock:
            self._items[cand["id"]] = cand
            self._save()

    def delete(self, cid: str) -> bool:
        with self._lock:
            cand = self._items.pop(cid, None)
            if cand:
                Path(cand["stored_path"]).unlink(missing_ok=True)
                self._save()
            return cand is not None


# --------------------------------------------------------------------------- helpers

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")

# Spoken-language synonyms (English name -> other spellings / native names).
LANGUAGE_SYNONYMS = {
    "english": ["english", "inglese", "anglais", "englisch", "الإنجليزية", "الانجليزية", "انجليزي"],
    "arabic": ["arabic", "arabo", "arabe", "arabisch", "العربية", "عربي"],
    "italian": ["italian", "italiano", "italien", "italienisch", "الإيطالية"],
    "german": ["german", "deutsch", "tedesco", "allemand", "الألمانية"],
    "french": ["french", "français", "francais", "francese", "französisch", "الفرنسية"],
    "spanish": ["spanish", "español", "espanol", "spagnolo", "espagnol", "spanisch", "الإسبانية"],
    "portuguese": ["portuguese", "português", "portugues", "portoghese"],
    "russian": ["russian", "русский", "russo", "russe"],
    "chinese": ["chinese", "mandarin", "中文", "普通话", "cinese"],
    "japanese": ["japanese", "日本語", "giapponese"],
    "turkish": ["turkish", "türkçe", "turco"],
    "hindi": ["hindi", "हिन्दी"],
    "urdu": ["urdu", "اردو"],
    "persian": ["persian", "farsi", "فارسی"],
    "hebrew": ["hebrew", "עברית"],
    "korean": ["korean", "한국어"],
    "dutch": ["dutch", "nederlands"],
    "polish": ["polish", "polski"],
    "romanian": ["romanian", "română", "romana"],
    "ukrainian": ["ukrainian", "ucraino", "українська"],
    "slovenian": ["slovenian", "sloveno", "slovene", "slovenščina"],
    "croatian": ["croatian", "croato", "hrvatski"], "serbian": ["serbian", "serbo", "srpski"],
    "albanian": ["albanian", "albanese", "shqip"], "greek": ["greek", "greco", "ελληνικά"],
    "bengali": ["bengali", "bangla", "বাংলা"], "punjabi": ["punjabi", "panjabi"],
    "gujarati": ["gujarati", "ગુજરાતી"], "tamil": ["tamil", "தமிழ்"], "swedish": ["swedish", "svedese", "svenska"],
}
_SYN_LOOKUP = {s: k for k, v in LANGUAGE_SYNONYMS.items() for s in v}

STOPWORDS = set(
    """a an and or the of in on at to for with who which whom whose what is are was were be been has have
    had having do does did can could should would will shall may might must candidate candidates person
    people someone anyone any all list show find give me us them they he she that this those these
    know knows knowing knowledge speak speaks speaking spoken fluent fluency language languages skill
    skills experience experienced years year good strong level native proficient proficiency please
    worked working work used using use familiar with from than more less least at about also both
    has_skill tell which ones one""".split()
)


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).casefold()
    return re.sub(r"\s+", " ", s).strip()


def _term_regex(term: str) -> re.Pattern:
    # word boundaries that also work for c++, c#, .net, node.js, arabic script...
    return re.compile(r"(?<![\w])" + re.escape(term) + r"(?![\w])", re.IGNORECASE)


def query_terms(query: str) -> list[list[str]]:
    """Split a question into terms; each term is a list of acceptable spellings."""
    q = normalize(query)
    # keep tech tokens like c++, c#, .net, node.js, react-native
    raw = re.findall(r"\.?[\w][\w+#.\-]*[\w+#]|\.?[\w+#]", q)
    terms: list[list[str]] = []
    seen: set[str] = set()
    for tok in raw:
        tok = tok.rstrip(".-")
        if not tok or tok in STOPWORDS or tok.isdigit() or tok in seen:
            continue
        seen.add(tok)
        canon = _SYN_LOOKUP.get(tok)
        terms.append(LANGUAGE_SYNONYMS[canon] if canon else [tok])
    return terms


def keyword_hits(cand: dict, terms: list[list[str]]) -> tuple[float, list[str]]:
    """Fraction of query terms found in the CV text or extracted profile."""
    if not terms:
        return 0.0, []
    p = cand.get("profile", {})
    haystack = " \n".join(
        [cand.get("text", "")] + p.get("skills", []) + p.get("languages", []) + [p.get("title", "")]
    )
    found = []
    for spellings in terms:
        if any(_term_regex(s).search(haystack) for s in spellings):
            found.append(spellings[0])
    return len(found) / len(terms), found


def evidence_in_text(evidence: str, text: str) -> bool:
    """Is the LLM's quote really in the CV? (fuzzy: 70% of its words must appear)"""
    ev = normalize(evidence).strip("\"'“” .")
    if len(ev) < 2:
        return False
    t = normalize(text)
    if ev in t:
        return True
    words = [w for w in re.findall(r"\w+", ev) if len(w) > 2]
    if not words:
        return False
    return sum(1 for w in words if w in t) / len(words) >= 0.7


FACETS_VERSION = 1


def compute_facets(cand: dict) -> dict:
    from agent import clean_text          # local imports avoid an import cycle
    from facets import canon_city, extract_facets

    f = extract_facets(clean_text(cand.get("text", "")))
    loc = (cand.get("profile") or {}).get("location", "")
    if not f["city"] and loc:             # model's location, already checked against the CV text
        f["city"], f["city_evidence"] = canon_city(loc.split(",")[0]), loc
    f["v"] = FACETS_VERSION
    return f


def public(cand: dict, with_text: bool = False) -> dict:
    from facets import effective

    out = {k: v for k, v in cand.items() if k not in {"text", "stored_path"}}
    out["info"] = effective(cand)
    if with_text:
        out["text"] = cand.get("text", "")
    return out


# --------------------------------------------------------------------------- grounding
# Small models invent things. Everything they extract is checked against the CV text.

def languages_in_text(text: str) -> list[str]:
    """Spoken languages actually named in the CV (any spelling we know)."""
    found = []
    for canon, spellings in LANGUAGE_SYNONYMS.items():
        if any(_term_regex(sp).search(text) for sp in spellings):
            found.append(canon.title())
    return found


def ground_languages(model_langs: list[str], text: str) -> list[str]:
    named = languages_in_text(text)
    keep = []
    for lang in model_langs:
        canon = _SYN_LOOKUP.get(normalize(lang).split(" ")[0])
        spellings = LANGUAGE_SYNONYMS.get(canon, [normalize(lang)])
        if any(_term_regex(sp).search(text) for sp in spellings):
            keep.append(canon.title() if canon else lang)
    # also add languages the model missed but the CV clearly names
    return _dedupe(keep + named)


def ground_list(items: list[str], text: str) -> list[str]:
    """Keep an item only if it (or most of its words) really appears in the CV."""
    t = normalize(text)
    keep = []
    for it in items:
        n = normalize(it)
        if not n:
            continue
        if n in t:
            keep.append(it)
            continue
        words = [w for w in re.findall(r"\w+", n) if len(w) > 2]
        if words and sum(w in t for w in words) / len(words) >= 0.6:
            keep.append(it)
    return keep


_LANG_STOPWORDS = {
    "English": "the and of to in with for as have from my this that is was on at by an".split(),
    "Italian": "il lo la di e che per con della delle sono nel nella degli gli un una".split(),
    "German": "und der die das mit ich für von zu den im ist eine auf bei".split(),
    "French": "le la et les des avec pour dans du une est sur au en".split(),
    "Spanish": "el la y de con para los las en del una por es al".split(),
    "Dutch": "de het en van voor met een op te bij als zijn".split(),
    "Portuguese": "o a e de com para os as em do da uma por é".split(),
}


def written_language(text: str) -> str:
    """Language the CV itself is written in (simple, deterministic)."""
    letters = [ch for ch in text if ch.isalpha()]
    if letters and sum("\u0600" <= ch <= "\u06ff" for ch in letters) / len(letters) > 0.3:
        return "Arabic"
    words = re.findall(r"[^\W\d_]+", text.casefold())
    if len(words) < 20:
        return ""
    scores = {lang: sum(words.count(w) for w in sw) for lang, sw in _LANG_STOPWORDS.items()}
    best = max(scores, key=scores.get)
    ranked = sorted(scores.values(), reverse=True)
    return best if ranked[0] >= 4 and ranked[0] >= 1.5 * ranked[1] else ""


def guess_name(text: str) -> str:
    """'Name | X' / 'Nome: X', else the first short line of letters only (skipping 'Curriculum vitae')."""
    flat = re.sub(r"\s*</t[dh]>\s*<t[dh][^>]*>\s*", " | ", text, flags=re.I)
    for raw in re.sub(r"<[^>]+>", "\n", flat).splitlines()[:60]:
        m = re.match(r"\s*(?:full name|name|nome e cognome|nome|nominativo)\s*[|:]?\s+([^|\d@]{3,60})$", raw.strip(), re.I)
        if m and 2 <= len(m.group(1).split()) <= 5:
            n = m.group(1).strip()
            return n.title() if n.isupper() else n
    skip = {"curriculum vitae", "curriculum", "cv", "resume", "résumé", "personal details", "informazioni personali"}
    for raw in re.sub(r"<[^>]+>", "\n", text).splitlines()[:8]:
        line = raw.strip(" #*|\t")
        words = line.split()
        if 2 <= len(words) <= 4 and line.casefold() not in skip and all(re.fullmatch(r"[^\W\d_][^\W\d_'.-]*", w) for w in words):
            return line.title() if line.isupper() else line
    return ""


def guess_title(text: str, name: str) -> str:
    """The short line right under the name is usually the job title ("Sviluppatrice Backend")."""
    lines = [l.strip(" #*|\t") for l in re.sub(r"<[^>]+>", "\n", text).splitlines() if l.strip(" #*|\t")]
    for i, l in enumerate(lines[:4]):
        if name and normalize(l) == normalize(name) and i + 1 < len(lines):
            cand = lines[i + 1]
            words = cand.split()
            if (1 <= len(words) <= 6 and not re.search(r"[@\d|:]", cand)
                    and cand.casefold() not in {"curriculum vitae", "curriculum", "cv", "resume"}):
                return cand
    return ""


def snippet(text: str, spellings: list[str], width: int = 140) -> str:
    """The line of the CV where a term appears (used as evidence)."""
    for sp in spellings:
        m = _term_regex(sp).search(text)
        if m:
            start = text.rfind("\n", 0, m.start()) + 1
            end = text.find("\n", m.end())
            line = text[start: end if end != -1 else len(text)].strip(" |•-*\t")
            line = re.sub(r"<[^>]+>", " ", line)
            line = re.sub(r"\s+", " ", line).strip()
            if len(line) > width:
                i = max(0, line.casefold().find(sp.casefold()) - width // 2)
                line = ("…" if i else "") + line[i:i + width].strip() + "…"
            return line
    return ""


def language_terms(terms: list[list[str]]) -> list[list[str]]:
    return [t for t in terms if t[0] in LANGUAGE_SYNONYMS]


# --------------------------------------------------------------------------- agent

class CVAgent:
    def __init__(self) -> None:
        self.parser = CVParser()
        self.store = Store()
        # clean up profiles saved by older versions (no model call needed)
        for c in self.store.all():
            changed = False
            if "cv_language" not in c.get("profile", {}):
                c["profile"] = self._ground(c["profile"], c["text"])
                changed = True
            if (c.get("facets") or {}).get("v") != FACETS_VERSION:
                c["facets"] = compute_facets(c)
                changed = True
            if changed:
                self.store.put(c)

    # ---- ingestion
    def ingest(self, filename: str, data: bytes) -> dict:
        ext = Path(filename).suffix.lower()
        if ext not in SUPPORTED_EXT:
            raise ValueError(f"Unsupported file type {ext}. Use: {', '.join(sorted(SUPPORTED_EXT))}")
        cid = hashlib.sha256(data).hexdigest()[:16]
        existing = self.store.get(cid)
        if existing:
            return {**public(existing), "duplicate": True}

        stored = UPLOAD_DIR / f"{cid}{ext}"
        stored.write_bytes(data)

        t0 = time.perf_counter()
        text = self.parser.parse(stored)
        parse_sec = time.perf_counter() - t0
        if not text.strip():
            stored.unlink(missing_ok=True)
            raise ValueError("No text could be read from this file.")

        t1 = time.perf_counter()
        profile = self.extract_profile(text, filename)
        extract_sec = time.perf_counter() - t1

        cand = {
            "id": cid,
            "filename": filename,
            "stored_path": str(stored),
            "text": text,
            "profile": profile,
            "parse_sec": round(parse_sec, 2),
            "extract_sec": round(extract_sec, 2),
            "added_at": time.time(),
        }
        cand["facets"] = compute_facets(cand)
        self.store.put(cand)
        return public(cand)

    def extract_profile(self, text: str, filename: str) -> dict:
        try:
            raw = _chat(
                [
                    {"role": "system", "content": PROFILE_PROMPT},
                    {"role": "user", "content": f"CV:\n{text[:MAX_CV_CHARS]}"},
                ],
                fmt=Profile.model_json_schema(),
                num_predict=700,
            )
            prof = Profile.model_validate_json(raw)
        except Exception:  # noqa: BLE001 - keep the CV even if the model fails
            prof = Profile()

        # deterministic fallbacks / clean-up
        if not prof.email and (m := EMAIL_RE.search(text)):
            prof.email = m.group(0)
        if not prof.phone and (m := PHONE_RE.search(text)):
            prof.phone = m.group(0).strip()
        if not prof.name:
            prof.name = re.sub(r"[_\-]+", " ", Path(filename).stem).strip().title()
        prof.skills = _dedupe(prof.skills)[:40]
        return self._ground(prof.model_dump(), text)

    @staticmethod
    def _ground(p: dict, text: str) -> dict:
        p["languages"] = ground_languages(p.get("languages", []), text)[:15]
        p["skills"] = ground_list(_dedupe(p.get("skills", [])), text)[:40]
        p["education"] = ground_list(p.get("education", []), text)[:10]
        if p.get("email") and normalize(p["email"]) not in normalize(text):
            p["email"] = (m.group(0) if (m := EMAIL_RE.search(text)) else "")
        if p.get("title") and not ground_list([p["title"]], text):
            p["title"] = ""
        if p.get("location") and not ground_list([p["location"]], text):
            p["location"] = ""
        if not p.get("name") or normalize(p["name"]) not in normalize(text):
            p["name"] = guess_name(text) or p.get("name", "")
        if not p.get("title"):
            p["title"] = guess_title(text, p.get("name", ""))
        p["cv_language"] = written_language(text)
        return p

    def reextract(self, cid: str) -> Optional[dict]:
        cand = self.store.get(cid)
        if not cand:
            return None
        cand["profile"] = self.extract_profile(cand["text"], cand["filename"])
        cand["facets"] = compute_facets(cand)
        self.store.put(cand)
        return public(cand)

    def set_overrides(self, cid: str, values: dict) -> Optional[dict]:
        """HR corrections for city / education_level / contracts. Empty value = back to automatic."""
        from facets import CONTRACT_LABEL, EDU_RANK, canon_city

        cand = self.store.get(cid)
        if not cand:
            return None
        ov = dict(cand.get("overrides") or {})
        if "city" in values:
            city = canon_city(str(values["city"] or ""))
            ov.pop("city", None) if values["city"] is None else ov.__setitem__("city", city)
        if "education_level" in values:
            lvl = values["education_level"]
            if lvl is None:
                ov.pop("education_level", None)
            elif lvl in EDU_RANK or lvl == "":
                ov["education_level"] = lvl
        if "contracts" in values:
            cons = values["contracts"]
            if cons is None:
                ov.pop("contracts", None)
            else:
                ov["contracts"] = [k for k in cons if k in CONTRACT_LABEL]
        cand["overrides"] = ov
        self.store.put(cand)
        return public(cand)

    # ---- search
    def search(self, query: str, mode: str = "smart", ids: Optional[list[str]] = None) -> Iterator[dict]:
        """Yields one result per candidate as soon as it is ready (for streaming)."""
        cands = [c for c in self.store.all() if not ids or c["id"] in ids]
        terms = query_terms(query)

        langs = language_terms(terms)
        if terms and len(langs) == len(terms):  # e.g. "who speaks English and German?"
            for c in cands:
                yield self._language_result(c, langs)
            return

        if mode == "fast":
            for c in cands:
                yield self._fast_result(c, terms)
            return

        with ThreadPoolExecutor(max_workers=workers()) as pool:
            futures = {pool.submit(self._smart_result, c, query, terms): c for c in cands}
            for fut in as_completed(futures):
                try:
                    yield fut.result()
                except Exception as e:  # noqa: BLE001
                    r = self._fast_result(futures[fut], terms)
                    r["reason"] = f"AI check failed ({e}); keyword result shown."
                    yield r

    def _fast_result(self, c: dict, terms: list[list[str]]) -> dict:
        kw, found = keyword_hits(c, terms)
        status = "match" if kw == 1 and terms else "partial" if kw > 0 else "no"
        return {
            "candidate": public(c),
            "status": status,
            "score": round(kw, 3),
            "keywords_found": found,
            "evidence": snippet(c["text"], found) if found else "",
            "verified": bool(found),
            "reason": f"Found: {', '.join(found)}" if found else "No keywords found",
        }

    def _language_result(self, c: dict, langs: list[list[str]]) -> dict:
        text, written = c["text"], c["profile"].get("cv_language", "")
        stated, inferred, missing, quotes = [], [], [], []
        for spellings in langs:
            name = spellings[0].title()
            if any(_term_regex(sp).search(text) for sp in spellings):
                stated.append(name)
                if q := snippet(text, spellings):
                    quotes.append(q)
            elif written == name:
                inferred.append(name)
            else:
                missing.append(name)

        if not missing and not inferred:
            status, score, reason = "match", 1.0, f"Listed in CV: {', '.join(stated)}"
        elif not missing:
            status, score = "partial", 0.6 if stated else 0.5
            reason = (f"{', '.join(inferred)} is not listed as a language, "
                      f"but the CV is written in {written}.")
        elif stated or inferred:
            status, score = "partial", 0.3
            reason = f"Not mentioned in CV: {', '.join(missing)}"
        else:
            status, score, reason = "no", 0.0, "Not mentioned in CV"
        return {
            "candidate": public(c),
            "status": status,
            "score": score,
            "keywords_found": [s.lower() for s in stated],
            "evidence": " · ".join(_dedupe(quotes))[:300],
            "verified": bool(quotes),
            "reason": reason,
        }

    def _smart_result(self, c: dict, query: str, terms: list[list[str]]) -> dict:
        kw, found = keyword_hits(c, terms)
        t0 = time.perf_counter()
        raw = _chat(
            [
                {"role": "system", "content": VERDICT_PROMPT},
                {
                    "role": "user",
                    "content": f"CV of {c['profile'].get('name') or c['filename']}:\n"
                    f"{c['text'][:MAX_CV_CHARS]}\n\nRequirement: {query}",
                },
            ],
            fmt=Verdict.model_json_schema(),
            num_predict=200,
        )
        v = Verdict.model_validate_json(raw)
        verified = v.match and evidence_in_text(v.evidence, c["text"])
        if v.match and not verified and found:
            # model's quote was made up, but the keyword is really there: show the real line
            v.evidence = snippet(c["text"], [t for spellings in terms for t in spellings if t in found] or found)
            verified = bool(v.evidence)

        # Combine the model's verdict with hard evidence from the text
        if v.match and verified:
            status, score = "match", 0.7 + 0.3 * kw
        elif v.match and kw > 0:
            status, score = "match", 0.55 + 0.3 * kw
        elif v.match:
            # model said yes but could not point to it in the CV -> treat as no proof
            status, score = "no", 0.1
            v.reason = "AI said yes, but couldn't find proof in the CV."
        elif kw == 1 and terms:
            status, score = "partial", 0.4   # words are in the CV but the model disagreed
        elif kw > 0:
            status, score = "partial", 0.15 + 0.2 * kw
        else:
            status, score = "no", 0.0

        missing_langs = [t[0].title() for t in language_terms(terms)
                         if not any(_term_regex(sp).search(c["text"]) for sp in t)]
        if missing_langs and status == "match":
            status, score = "partial", min(score, 0.45)
            v.reason = f"Not mentioned in CV: {', '.join(missing_langs)}. " + v.reason

        return {
            "candidate": public(c),
            "status": status,
            "score": round(score, 3),
            "keywords_found": found,
            "evidence": v.evidence if (v.match and verified) else "",
            "verified": verified,
            "reason": v.reason,
            "llm_sec": round(time.perf_counter() - t0, 2),
        }

    # ---- free-form question over the whole pool (uses compact profiles, not full CVs)
    def ask(self, question: str, ids: Optional[list[str]] = None) -> dict:
        cands = [c for c in self.store.all() if not ids or c["id"] in ids]
        if not cands:
            return {"answer": "No CVs uploaded yet.", "sec": 0}
        lines = []
        for i, c in enumerate(cands, 1):
            p = c["profile"]
            yrs = f"{p['years_experience']:g} yrs" if p.get("years_experience") is not None else "? yrs"
            lines.append(
                f"[{i}] {p.get('name')} | {p.get('title') or '-'} | {yrs} | {p.get('location') or '-'} | "
                f"Languages: {', '.join(p.get('languages', [])) or '-'} | "
                f"Skills: {', '.join(p.get('skills', [])) or '-'} | "
                f"Education: {'; '.join(p.get('education', [])) or '-'}"
            )
        t0 = time.perf_counter()
        answer = _chat(
            [
                {
                    "role": "system",
                    "content": "You help HR compare candidates. Answer ONLY from the candidate list. "
                    "Use candidate names. Be concise; use bullet points. If the list does not "
                    "contain the information, say so.",
                },
                {"role": "user", "content": "Candidates:\n" + "\n".join(lines) + f"\n\nQuestion: {question}"},
            ],
            num_predict=600,
            model=ASK_MODEL,
        )
        return {"answer": answer.strip(), "sec": round(time.perf_counter() - t0, 2)}


def _dedupe(items: list[str]) -> list[str]:
    seen, out = set(), []
    for it in items:
        it = (it or "").strip(" -•\t")
        if it and it.casefold() not in seen:
            seen.add(it.casefold())
            out.append(it)
    return out
