"""
Tests for filters (city / education / contract) and job matching.
Runs WITHOUT the model (rules only), so results are the same on every PC:

    python tests/test_features.py
"""
import os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
os.environ["CV_DATA_DIR"] = tempfile.mkdtemp(prefix="vaglio_test_")
os.environ["OLLAMA_HOST"] = "http://127.0.0.1:9"      # unreachable on purpose: rules only, no AI

from sample_cvs import CVS                                    # noqa: E402
import core, jobmatch                                         # noqa: E402
from agent import clean_text                                  # noqa: E402
from facets import extract_facets, passes                     # noqa: E402

ok = total = 0
def check(cond, label):
    global ok, total
    total += 1; ok += bool(cond)
    print(("PASS " if cond else "FAIL ") + label)

print("1) City / education / contract read from each CV")
EXP = {
    "lina_haddad.txt": ("Udine", "master", []), "marco_rossi.txt": ("Bologna", "bachelor", []),
    "sara_muller.txt": ("Munich", "bachelor", []), "john_williams.md": ("London", "bachelor", []),
    "amelia_cv2.md": ("London", "bachelor", []), "amelia_cv.md": ("London", "high_school", []),
    "giulia_bianchi.md": ("Udine", "master", ["full_time", "permanent", "remote"]),
    "marco_neri.md": ("Pordenone", "high_school", ["internship"]),
    "luca_ferri.md": ("Milano", "phd", ["freelance", "part_time"]),
    "anna_rossi.md": ("", "high_school", []),
}
for name, raw in CVS.items():
    f = extract_facets(clean_text(raw))
    got = (f["city"], f["education_level"], sorted(f["contracts"]))
    exp = (EXP[name][0], EXP[name][1], sorted(EXP[name][2]))
    check(got == exp, f"{name:18} {got}" + ("" if got == exp else f"  expected {exp}"))

A = core.CVAgent()
for n, t in CVS.items():
    A.ingest(n, t.encode("utf-8"))
cands = A.store.all()
names = lambda flt: sorted(c["profile"]["name"] for c in cands if passes(c, flt))

print("\n2) Filters")
for flt, exp in [
    ({"cities": ["Udine"], "include_unknown": False}, ["Giulia Bianchi", "Lina Haddad"]),
    ({"cities": ["Londra"], "include_unknown": False}, ["Amelia Davis", "Amelia Davis", "John Williams"]),
    ({"min_education": "master", "include_unknown": False}, ["Giulia Bianchi", "Lina Haddad", "Luca Ferri"]),
    ({"contracts": ["internship"], "include_unknown": False}, ["Marco Neri"]),
    ({"contracts": ["full_time"], "cities": ["Udine"], "min_education": "bachelor", "include_unknown": False}, ["Giulia Bianchi"]),
]:
    got = names(flt)
    check(got == sorted(exp), f"{flt} → {got}")

print("\n3) Job descriptions (rules only)")
JD_IT = """Sviluppatore/trice Backend - Sede di lavoro: Udine
- Laurea in Informatica o Ingegneria Informatica
- Almeno 3 anni di esperienza come sviluppatore
- Ottima conoscenza di Python e SQL
- Inglese fluente
- Conoscenza di Docker costituisce titolo preferenziale
Offriamo: contratto a tempo indeterminato, full-time, smart working."""
JD_EN = """Digital Marketing Specialist (London)
Requirements: 3+ years experience in marketing, SEO and Google Analytics, Microsoft Office.
Nice to have: French or Spanish. Part-time or fixed-term contract."""
for jd, best, city in [(JD_IT, "Lina Haddad", "Udine"), (JD_EN, "John Williams", "London")]:
    a = jobmatch.analyze(jd, cands, use_ai=False)
    texts = [r["text"] for r in a["requirements"]]
    res = sorted((e for e in jobmatch.match(cands, a["requirements"], None, use_ai=False) if e["type"] == "result"),
                 key=lambda r: -r["score"])
    top = res[0]
    check(top["candidate"]["profile"]["name"] == best, f"best match = {top['candidate']['profile']['name']} "
          f"({top['score']:.0%}, {top['tier']}) — {top['why']['summary']}")
    check(city in a["filters"]["cities"], f"suggested city {a['filters']['cities']}")
    check(not any(t in ("Google", "Analytics", "Problem", "Solving") for t in texts), f"requirements: {texts}")

print("\n4) AI quotes must mention the requirement (Smart mode)")
from agent import _quote_supports, plan                       # noqa: E402
for q, ev, want in [
    ("Python", "Laurea in Economia | Università di Bologna | 2008-2011", False),
    ("Python", "Education", False),
    ("SEO or Google Analytics", "LANGUAGES", False),
    ("Kubernetes or Docker", "Specialising in mobile technology", False),
    ("Python", "Wrote Python scripts for reporting", True),
    ("Google Analytics", "Built analytical dashboards in Google tools", True),
]:
    check(_quote_supports(ev, plan(q)[0]) == want, f"{q!r} proved by {ev!r} → {want}")

print(f"\n{ok}/{total} passed")
sys.exit(0 if ok == total else 1)
