"""
Where the AI runs: on this computer (Ollama, the default) or a cloud API the user chooses.

Cloud = any "OpenAI-compatible" chat API: Mistral (EU), OpenAI, Groq, OpenRouter, Azure OpenAI, or a local
server like LM Studio. Only the standard library is used, so nothing extra has to be installed.

Settings live in data/settings.json on this computer (git-ignored). The API key is never sent back to
the browser. Environment variables win over the file:
    VAGLIO_PROVIDER=cloud  VAGLIO_API_BASE=https://api.eu.mistral.ai/v1  VAGLIO_API_KEY=...  VAGLIO_CLOUD_MODEL=...
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

DATA_DIR = Path(os.getenv("CV_DATA_DIR", "data"))
SETTINGS_PATH = Path(os.getenv("VAGLIO_SETTINGS", str(DATA_DIR / "settings.json")))
_lock = threading.Lock()

# Ready-made choices for the settings panel. Model names change often, so no model is hard-coded:
# the user types a model ID from their provider's console ("Test connection" checks it).
PRESETS = [
    {"id": "mistral", "name": "Mistral AI (EU)", "base_url": "https://api.eu.mistral.ai/v1",
     "model_hint": "a model ID from your Mistral console (a Small model is enough)",
     "note": "French company. This EU regional endpoint keeps processing in the EU (Mistral adds a small surcharge)."},
    {"id": "openai", "name": "OpenAI", "base_url": "https://api.openai.com/v1",
     "model_hint": "a small chat model, e.g. gpt-…-mini", "note": "Choose the EU data residency option if your account has it."},
    {"id": "groq", "name": "Groq", "base_url": "https://api.groq.com/openai/v1",
     "model_hint": "an instruct model from your Groq console", "note": "Very fast; servers mainly outside the EU."},
    {"id": "openrouter", "name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
     "model_hint": "provider/model, e.g. mistralai/…", "note": "Routes to many providers."},
    {"id": "custom", "name": "Other (OpenAI-compatible)", "base_url": "",
     "model_hint": "", "note": "e.g. Azure OpenAI, LM Studio, vLLM."},
]

DEFAULTS = {"provider": "ollama",
            "cloud": {"preset": "mistral", "base_url": "https://api.eu.mistral.ai/v1", "model": "", "api_key": "",
                      "consent": False}}


# ------------------------------------------------------------------ settings

def load() -> dict:
    s = json.loads(json.dumps(DEFAULTS))
    try:
        if SETTINGS_PATH.exists():
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            s["provider"] = saved.get("provider", s["provider"])
            s["cloud"].update(saved.get("cloud") or {})
    except Exception:  # noqa: BLE001 - a broken file falls back to local
        pass
    env = os.environ
    if env.get("VAGLIO_PROVIDER"):
        s["provider"] = env["VAGLIO_PROVIDER"].strip().lower()
    for key, var in (("base_url", "VAGLIO_API_BASE"), ("api_key", "VAGLIO_API_KEY"), ("model", "VAGLIO_CLOUD_MODEL")):
        if env.get(var):
            s["cloud"][key] = env[var].strip()
    if env.get("VAGLIO_API_KEY"):
        s["cloud"]["consent"] = True       # whoever sets the key in the environment has decided
    if s["provider"] not in ("ollama", "cloud"):
        s["provider"] = "ollama"
    return s


def save(update: dict) -> dict:
    """Merge an update from the settings panel. An empty api_key keeps the saved one."""
    with _lock:
        s = load()
        if update.get("provider") in ("ollama", "cloud"):
            s["provider"] = update["provider"]
        cloud = update.get("cloud") or {}
        for k in ("preset", "base_url", "model"):
            if k in cloud and isinstance(cloud[k], str):
                s["cloud"][k] = cloud[k].strip()
        if cloud.get("api_key"):
            s["cloud"]["api_key"] = cloud["api_key"].strip()
        if cloud.get("clear_key"):
            s["cloud"]["api_key"] = ""
        if "consent" in cloud:
            s["cloud"]["consent"] = bool(cloud["consent"])
        if s["provider"] == "cloud":
            problems = cloud_problems(s)
            if problems:
                raise ValueError(problems[0])
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, indent=1), encoding="utf-8")
        tmp.replace(SETTINGS_PATH)
        try:
            os.chmod(SETTINGS_PATH, 0o600)     # key readable only by this user (no effect on Windows)
        except OSError:
            pass
        return public_view(s)


def cloud_problems(s: dict) -> list[str]:
    c = s["cloud"]
    out = []
    if not re.match(r"^https?://", c.get("base_url") or ""):
        out.append("Enter the provider's API address (it starts with https://).")
    if not c.get("model"):
        out.append("Enter the model name.")
    if not c.get("api_key"):
        out.append("Enter your API key.")
    if not c.get("consent"):
        out.append("Tick the box to confirm you may send CVs to this provider.")
    return out


def public_view(s: Optional[dict] = None) -> dict:
    """Settings for the browser: never the key itself."""
    s = s or load()
    c = s["cloud"]
    key = c.get("api_key") or ""
    return {
        "provider": s["provider"],
        "cloud": {"preset": c.get("preset"), "base_url": c.get("base_url"), "model": c.get("model"),
                  "consent": bool(c.get("consent")), "has_key": bool(key),
                  "key_hint": ("…" + key[-4:]) if len(key) >= 8 else ("set" if key else "")},
        "presets": PRESETS,
        "env_locked": bool(os.getenv("VAGLIO_PROVIDER") or os.getenv("VAGLIO_API_KEY")),
    }


def is_cloud() -> bool:
    return load()["provider"] == "cloud"


def provider_label(s: Optional[dict] = None) -> str:
    s = s or load()
    c = s["cloud"]
    preset = next((p for p in PRESETS if p["id"] == c.get("preset")), None)
    host = re.sub(r"^https?://", "", c.get("base_url") or "").split("/")[0]
    return (preset["name"] if preset and preset["id"] != "custom" else host) or "cloud"


# ------------------------------------------------------------------ cloud chat

class CloudError(RuntimeError):
    pass


def _post(url: str, key: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {key}",
        "User-Agent": "Vaglio/1.0 (+https://github.com/zyadmohamedaboalyazedmohamed-ai/vaglio)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode("utf-8", "replace")).get("error", "")
            detail = detail.get("message", "") if isinstance(detail, dict) else str(detail)
        except Exception:  # noqa: BLE001
            pass
        raise CloudError(f"{e.code} {detail or e.reason}") from e
    except urllib.error.URLError as e:
        raise CloudError(f"Cannot reach {url.split('/')[2]}: {e.reason}") from e


def _strip_fences(text: str) -> str:
    t = text.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.S)
    return m.group(1) if m else t


def cloud_chat(messages: list[dict], fmt: Optional[dict] = None, max_tokens: int = 512,
               timeout: float = 90.0) -> str:
    s = load()
    c = s["cloud"]
    problems = cloud_problems(s)
    if problems:
        raise CloudError(problems[0])
    url = c["base_url"].rstrip("/") + "/chat/completions"
    body = {"model": c["model"], "messages": messages, "temperature": 0, "max_tokens": max_tokens}

    # Providers differ in how they force JSON. Try the strictest first, then simpler ways.
    if fmt is None:
        variants = [(None, False)]
    else:
        variants = [({"type": "json_schema", "json_schema": {"name": "result", "schema": fmt, "strict": False}}, False),
                    ({"type": "json_object"}, True),
                    (None, True)]

    last: Optional[Exception] = None
    for response_format, schema_in_prompt in variants:
        b = dict(body)
        if response_format:
            b["response_format"] = response_format
        if schema_in_prompt:
            msgs = [dict(m) for m in messages]
            msgs[0]["content"] += ("\nReply with ONE JSON object that follows this JSON schema, and nothing else:\n"
                                   + json.dumps(fmt))
            b["messages"] = msgs
        for retry in range(3):
            try:
                data = _post(url, c["api_key"], b, timeout)
                content = data["choices"][0]["message"].get("content") or ""
                return _strip_fences(content) if fmt is not None else content
            except CloudError as e:
                last = e
                code = str(e)[:3]
                if code == "429" or code.startswith("5"):
                    time.sleep(1.5 * (retry + 1))   # rate limit / server hiccup: wait and retry
                    continue
                break                                # e.g. 400 "response_format not supported" -> next variant
            except (KeyError, IndexError, ValueError) as e:
                last = CloudError(f"Unexpected answer from the provider: {e}")
                break
        if last and str(last)[:3] in ("401", "403", "404"):
            break                                    # wrong key / model / address: other formats won't help
    raise last or CloudError("Cloud call failed")


def test_connection() -> dict:
    t = time.perf_counter()
    try:
        out = cloud_chat([{"role": "system", "content": "Reply with JSON only."},
                          {"role": "user", "content": 'Say ok as {"status": "ok"}'}],
                         fmt={"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]},
                         max_tokens=20, timeout=30)
        json.loads(out)
        return {"ok": True, "seconds": round(time.perf_counter() - t, 2), "provider": provider_label()}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e), "provider": provider_label()}
