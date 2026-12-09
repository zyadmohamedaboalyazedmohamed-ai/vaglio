"""
Self-test for Vaglio.  Run it from the project folder:

    python selftest.py                 # checks setup + runs the agent on 4 sample CVs
    python selftest.py C:\\path\\to\\cvs   # also reads YOUR CVs and shows what was understood

Copy the whole output into the chat if something fails.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="vaglio_test_"))
# use YOUR settings (local or cloud) but a separate, temporary candidate store
os.environ.setdefault("VAGLIO_SETTINGS", str(Path(os.getenv("CV_DATA_DIR", "data")).resolve() / "settings.json"))
os.environ["CV_DATA_DIR"] = str(TMP / "data")      # never touches your real data/ folder
sys.path.insert(0, str(Path(__file__).parent))

GREEN, RED, YEL, DIM, END = "\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[0m"
if os.name == "nt":
    os.system("")  # enable colours in the Windows terminal
OK, BAD, WARN = f"{GREEN}PASS{END}", f"{RED}FAIL{END}", f"{YEL}WARN{END}"
failures = 0


def line(status, what, detail=""):
    global failures
    failures += status == BAD
    print(f"  [{status}] {what}" + (f"  {DIM}{detail}{END}" if detail else ""))


# ------------------------------------------------------------------ 1. setup
print("\n1) Python packages")
for mod, why in [("fastapi", "web server"), ("uvicorn", "web server"), ("multipart", "file upload (python-multipart)"),
                 ("pydantic", "data models"), ("ollama", "talks to Ollama"),
                 ("liteparse", "reads PDF/image CVs with OCR"), ("pypdf", "PDF fallback"), ("docx", "DOCX CVs (python-docx)")]:
    try:
        __import__(mod)
        line(OK, mod)
    except Exception as e:  # noqa: BLE001
        line(BAD if mod in {"fastapi", "uvicorn", "pydantic", "ollama", "multipart"} else WARN,
             f"{mod} missing — needed for {why}", f"pip install {'python-multipart' if mod == 'multipart' else 'python-docx' if mod == 'docx' else mod}")

import core  # noqa: E402
import agent  # noqa: E402

st = core.model_status()
if st.get("mode") == "cloud":
    print(f"\n2) Cloud AI ({st['provider']}) — CVs are sent to this provider")
    if st["ok"]:
        import providers
        t = providers.test_connection()
        line(OK if t["ok"] else BAD, f"{st['provider']} · model {st['model']}",
             f"{t.get('seconds', '')}s" if t["ok"] else t.get("error", ""))
        st["ok"] = t["ok"]
    else:
        line(BAD, "cloud settings incomplete", st.get("error", ""))
else:
    print("\n2) Ollama (local AI)")
    if not st["ok"]:
        line(BAD, f"Ollama not reachable at {st['host']}", st.get("error", ""))
    else:
        line(OK, f"Ollama running at {st['host']}")
        line(OK if st["model_installed"] else BAD, f"screening model {st['model']}",
             "" if st["model_installed"] else f"run: ollama pull {st['model']}")
        line(OK if st["ask_model_installed"] else WARN, f"ask-tab model {st['ask_model']}",
             "" if st["ask_model_installed"] else f"optional: ollama pull {st['ask_model']}")
model_ok = st["ok"] and st["model_installed"]

if model_ok:
    try:
        t = time.perf_counter()
        raw = core._chat([{"role": "system", "content": core.VERDICT_PROMPT},
                          {"role": "user", "content": "CV:\nSkills: Python, SQL\n\nRequirement: Python"}],
                         fmt=core.Verdict.model_json_schema(), num_predict=120)
        v = core.Verdict.model_validate_json(raw)
        line(OK if v.match else WARN, f"model answers in JSON ({time.perf_counter() - t:.1f}s)", raw[:120])
    except Exception as e:  # noqa: BLE001
        line(BAD, "model call failed", f"{type(e).__name__}: {e}")

# ------------------------------------------------------------------ 2. sample CVs
SAMPLES = {
    "lina_haddad.txt": """Lina Haddad
Backend Developer | Udine, Italy | lina.haddad@example.com | +39 333 123 4567
EXPERIENCE
Backend Developer | Fincantieri Digital | 2019 - present
- Built REST APIs in Python and SQL, deployed with Docker
EDUCATION
MSc Computer Science | University of Udine | 2016 - 2018
LANGUAGES
Arabic (native), English (C1), Italiano (B2)
""",
    "marco_rossi.txt": """Marco Rossi
Marketing Manager - Bologna - marco.rossi@example.it
ESPERIENZA
Marketing Manager | Rossi Srl | 2012 - 2020
Gestione campagne SEO e Google Analytics, budget e reportistica in Excel.
ISTRUZIONE
Laurea in Economia | Università di Bologna | 2008 - 2011
LINGUE
Italiano madrelingua, Inglese B2
""",
    "sara_muller.txt": """Sara Müller
Project Manager · Munich · sara.mueller@example.de
Work experience
Project Manager | Siemens | 2010 - 2024
Led a team of 8 engineers; migrated services to Kubernetes; Java code reviews.
Education
Bachelor of Engineering | TU München | 2005 - 2009
Languages: Deutsch (Muttersprache), English (fluent)
""",
    # the exact OCR output of the CV you sent
    "john_williams.md": """# JOHN WILLIAMS
A 14 Tottenham Court Road, London, W1T 1JY & +44 20 7946 0638 ☒ john.williams@example.co.uk
<table><tr><td>Due to graduate in 2016, I have acquired technical knowledge and skills from my course as well as practical and business skills from my industrial year in a software company in the Netherlands. I have used a range of languages, operating systems and development tools as well as experiencing the system development life cycle. Specialising in mobile technology.</td>
<td></td>
<td></td>
</tr>
<tr>
<td>Junior software developer</td>
<td></td>
<td>2015 - present</td>
</tr>
<tr>
<td>Explore the web Itd, London</td>
</tr>
<tr>
<td>• Writing python applications</td>
</tr>
<tr>
<td>Database design and optimalisation Answering support tickets</td>
</tr>
<tr>
<td>Website analyst</td>
<td></td>
<td>2007 - 2010</td>
</tr>
<tr>
<td>Online marketingplan opstellen voor de diverse titels Content marketing en content management</td>
</tr>
<tr>
<td>Online marketing</td>
<td></td>
<td>2007 - 2010</td>
</tr>
<tr>
<td>• Leading large linkbuilding activities</td>
</tr>
<tr>
<td>• On-site SEO research and writing optimalisation rapports</td>
</tr>
<tr>
<td>EDUCATION AND QUALIFICATIONS</td>
</tr>
<tr>
<td>Computer Science and Software Engineering</td>
<td></td>
<td>2012 - 2014</td>
</tr>
<tr>
<td>University of London</td>
</tr>
<tr>
<td>BSc Computer Science and So4ware Engineering with industrial year. Predicted 2:1.</td>
</tr>
<tr>
<td>Microsoft Office</td>
<td>Expert</td>
</tr>
<tr>
<td>Google Analytics</td>
<td>Experienced</td>
</tr>
</table>""",
}

# question -> expected group per candidate (all / some / none)
EXPECT = {
    "who speaks English?":                   dict(lina="all", marco="all", sara="all", john="all"),
    "who speaks German?":                    dict(lina="none", marco="none", sara="all", john="none"),
    "Python and Arabic":                     dict(lina="all", marco="none", sara="none", john="some"),
    "SEO or Google Analytics":               dict(lina="none", marco="all", sara="none", john="all"),
    "5+ years experience":                   dict(lina="all", marco="all", sara="all", john="all"),
    "10+ years in marketing":                dict(lina="none", marco="none", sara="none", john="all"),
    "has a master's degree":                 dict(lina="all", marco="none", sara="none", john="none"),
    "bachelor's degree in computer science": dict(lina="all", marco="none", sara="none", john="all"),
    "Kubernetes or Docker":                  dict(lina="all", marco="none", sara="all", john="none"),
    "Italian and English, 5+ years":         dict(lina="all", marco="all", sara="some", john="some"),
}

print(f"\n3) Reading {len(SAMPLES)} sample CVs" + ("" if model_ok else f"  {DIM}(no model: profiles use simple rules){END}"))
cvagent = core.CVAgent()
for name, text in SAMPLES.items():
    try:
        t = time.perf_counter()
        c = cvagent.ingest(name, text.encode("utf-8"))
        p = c["profile"]
        line(OK, f"{name:18} → {p['name'] or '?':16}", f"{time.perf_counter() - t:4.1f}s  languages={p['languages']}  written in={p.get('cv_language') or '?'}")
    except Exception as e:  # noqa: BLE001
        line(BAD, f"{name} could not be read", f"{type(e).__name__}: {e}")

cands = cvagent.store.all()
key = {c["filename"].split("_")[0]: c for c in cands}

for use_ai in ([False, True] if model_ok else [False]):
    print(f"\n4{'b' if use_ai else 'a'}) Agent questions — {'Smart mode (with AI)' if use_ai else 'Instant mode (no AI)'}")
    for q, exp in EXPECT.items():
        crits = agent.plan(q)
        t = time.perf_counter()
        results = {r["candidate"]["filename"].split("_")[0]: r
                   for r in agent.run(cands, q, use_ai=use_ai) if r.get("type") == "result"}
        got = {k: results[k]["group"] for k in exp if k in results}
        wrong = {k: f"{got.get(k)}≠{v}" for k, v in exp.items() if got.get(k) != v}
        plan_txt = " + ".join(c.label for c in crits)
        line(BAD if wrong else OK, f"{q:40}", f"[{plan_txt}]  {time.perf_counter() - t:.1f}s  " +
             (f"wrong: {wrong}" if wrong else ", ".join(f"{k}:{v}" for k, v in got.items())))
        if wrong:
            for k in wrong:
                for ch in results[k]["checks"]:
                    print(f"         {DIM}{k}: {crits[ch['id']].label} → {ch['status']}  {ch['note']} {ch['evidence'][:70]}{END}")

# ------------------------------------------------------------------ 3. your own CVs
if len(sys.argv) > 1:
    folder = Path(sys.argv[1])
    files = [f for f in folder.glob("*") if f.suffix.lower() in core.SUPPORTED_EXT]
    print(f"\n5) Your CVs in {folder}  ({len(files)} files, parser: {cvagent.parser.backend})")
    for f in files:
        try:
            t = time.perf_counter()
            c = cvagent.ingest(f.name, f.read_bytes())
            full = cvagent.store.get(c["id"])
            text = agent.clean_text(full["text"])
            yrs, ranges = agent.experience_years(text)
            p = c["profile"]
            line(OK, f"{f.name}", f"{time.perf_counter() - t:.1f}s, {len(full['text'])} chars")
            print(f"        name={p['name']!r}  title={p['title']!r}  email={p['email']!r}")
            print(f"        languages={p['languages']}  written in={p.get('cv_language')!r}")
            print(f"        skills={p['skills'][:12]}")
            print(f"        experience≈{yrs:g} yrs from {ranges}")
            print(f"        {DIM}first text: {text[:160]!r}{END}")
        except Exception as e:  # noqa: BLE001
            line(BAD, f"{f.name}", f"{type(e).__name__}: {e}")
            traceback.print_exc()

print(f"\n{'All good ✔' if not failures else f'{failures} problem(s) found — copy this output into the chat.'}\n")
