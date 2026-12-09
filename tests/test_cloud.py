"""
Tests for the cloud-AI option, against a built-in stand-in API (no account, no internet needed):

    python tests/test_cloud.py
"""
import json, os, sys, tempfile, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["CV_DATA_DIR"] = tempfile.mkdtemp(prefix="vaglio_cloud_test_")
os.environ.pop("VAGLIO_SETTINGS", None)
for v in ("VAGLIO_PROVIDER", "VAGLIO_API_KEY", "VAGLIO_API_BASE", "VAGLIO_CLOUD_MODEL"):
    os.environ.pop(v, None)


def make_handler(MODE):
    hits = {"n": 0}
    class H(BaseHTTPRequestHandler):
        def log_message(s, *a): pass
        def send(s, code, obj):
            b = json.dumps(obj).encode(); s.send_response(code); s.send_header("Content-Type", "application/json"); s.end_headers(); s.wfile.write(b)
        def do_POST(s):
            hits["n"] += 1
            if s.headers.get("Authorization") != "Bearer sk-test-1234567890":
                return s.send(401, {"error": {"message": "Invalid API key"}})
            if hits["n"] == 1:
                return s.send(429, {"error": {"message": "rate limited"}})
            body = json.loads(s.rfile.read(int(s.headers["Content-Length"])))
            rf = body.get("response_format", {}).get("type")
            if MODE == "nojsonschema" and rf == "json_schema":
                return s.send(400, {"error": {"message": "response_format json_schema not supported"}})
            sysm, user = body["messages"][0]["content"], body["messages"][-1]["content"]
            if "extract facts" in sysm:
                out = {"name": "Giulia Bianchi", "title": "Sviluppatrice Backend", "languages": ["Italian", "English", "German", "Japanese", "Korean"],
                       "skills": ["Python", "SQL", "Docker", "Kubernetes", "Rust"], "education": ["Laurea Magistrale in Ingegneria Informatica"]}
            elif "screening" in sysm:
                out = {"match": True, "evidence": "Sviluppo di API in Python e SQL", "reason": "stated"}
            elif "job description" in sysm:
                out = {"requirements": [{"text": "Python", "importance": "must"}, {"text": "Kubernetes", "importance": "must"}]}
            elif "Say ok" in user:
                out = {"status": "ok"}
            else:
                return s.send(200, {"choices": [{"message": {"content": "- **Giulia Bianchi**: most experience"}}]})
            content = json.dumps(out)
            if rf != "json_schema": content = "```json\n" + content + "\n```"     # some models wrap JSON in fences
            s.send(200, {"choices": [{"message": {"role": "assistant", "content": content}}]})
    return H


def serve(mode):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(mode))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]


PORT1, PORT2 = serve("strict"), serve("nojsonschema")
import providers, core, jobmatch  # noqa: E402

ok = tot = 0
def chk(c, label):
    global ok, tot; tot += 1; ok += bool(c); print(("PASS " if c else "FAIL ") + label)

# 1) settings: validation, key never shown, default local
chk(providers.public_view()["provider"] == "ollama", "default is local (Ollama)")
try:
    providers.save({"provider": "cloud", "cloud": {"base_url": "http://127.0.0.1:%d/v1" % PORT1 + "", "model": "m", "api_key": "sk-test-1234567890"}})
    chk(False, "cloud refused without consent")
except ValueError as e:
    chk("Tick the box" in str(e), f"cloud refused without consent ({e})")
v = providers.save({"provider": "cloud", "cloud": {"preset": "custom", "base_url": "http://127.0.0.1:%d/v1" % PORT1 + "", "model": "small-model",
                                                   "api_key": "sk-test-1234567890", "consent": True}})
chk("sk-test" not in json.dumps(v) and v["cloud"]["key_hint"] == "…7890", f"key never sent back (hint {v['cloud']['key_hint']})")
v2 = providers.save({"provider": "cloud", "cloud": {"model": "small-model", "api_key": ""}})   # empty key keeps saved key
chk(v2["cloud"]["has_key"], "saving without retyping the key keeps it")
chk(core.model_status()["mode"] == "cloud", f"status shows cloud: {core.model_status()['provider']}")

# 2) test connection (first request is rate-limited -> retried)
t = providers.test_connection(); chk(t["ok"], f"test connection after a 429 retry: {t}")

# 3) full pipeline in the cloud: profile grounding still removes invented facts
A = core.CVAgent()
c = A.ingest("giulia_bianchi.pdf", open(os.path.join(ROOT, "sample-cvs", "giulia_bianchi.pdf"), "rb").read())
p = c["profile"]
chk("Japanese" not in p["languages"] and "Korean" not in p["languages"], f"invented languages removed: {p['languages']}")
chk("Kubernetes" not in p["skills"] and "Rust" not in p["skills"], f"invented skills removed: {p['skills']}")
a = jobmatch.analyze("Cerchiamo sviluppatore Python a Udine. Inglese fluente.", A.store.all(), use_ai=True)
texts = [r["text"] for r in a["requirements"]]
chk(a["ai_used"] and "Kubernetes" not in texts, f"cloud requirement not in the text dropped: {texts}")
res = [e for e in jobmatch.match(A.store.all(), a["requirements"], None, use_ai=True) if e["type"] == "result"]
chk(res and res[0]["tier"] in ("excellent", "good"), f"match works in cloud mode: {res[0]['score']:.0%} {res[0]['tier']}")

# 4) provider that rejects json_schema -> falls back to json_object / fenced JSON
providers.save({"provider": "cloud", "cloud": {"base_url": "http://127.0.0.1:%d/v1" % PORT2 + "", "model": "small-model", "consent": True}})
out = providers.cloud_chat([{"role": "system", "content": "screening"}, {"role": "user", "content": "x"}],
                           fmt={"type": "object", "properties": {"match": {"type": "boolean"}}}, max_tokens=50)
chk(json.loads(out)["match"] is True, "fallback when json_schema isn't supported (and ```json fences removed)")

# 5) wrong key -> clear error, no endless retry
providers.save({"provider": "cloud", "cloud": {"api_key": "sk-wrong-key-000", "consent": True}})
t = providers.test_connection(); chk(not t["ok"] and "401" in t["error"], f"wrong key gives a clear error: {t['error']}")

# 6) back to local
providers.save({"provider": "ollama"}); chk(not providers.is_cloud(), "switch back to local")
print(f"{ok}/{tot} passed")
sys.exit(0 if ok == tot else 1)
