<div align="center">

# Vaglio

**Private CV screening that shows its proof — Italiano + English**

*Vagliare i CV* — Italian for "to screen CVs". Vaglio reads a pile of CVs on your own computer,
finds who matches what you need, and shows the exact line from each CV that proves it.

![Match a job — ranking with reasons](docs/ranking-with-reasons.png)

**[▶ 48-second demo video](docs/vaglio-demo.mp4)** · **[Landing page](https://zyadmohamedaboalyazedmohamed-ai.github.io/vaglio/)**

</div>

> **Beta · decision support only.** Vaglio helps HR read CVs faster — it never decides.
> A person makes every hiring decision. See [Responsible use](#responsible-use).

## Why Vaglio

- **Nothing leaves your computer by default.** CVs are read and analysed locally with small open models (via [Ollama](https://ollama.com)). No account, no API key. A [cloud model](#cloud-model-optional) is available if you choose it.
- **Proof, not vibes.** Every match comes with the line from the CV that supports it. If the AI claims something it can't point to in the CV, the claim is dropped.
- **Built for Italy, works in English.** Ask *"chi parla inglese?"* or *"who speaks Italian?"*. It understands Italian CVs (Europass, *Laurea magistrale*, *Patente B*, *Via Roma 10, 33100 Udine*) and Italian contract types (*stage, tempo indeterminato, partita IVA, apprendistato…*).
- **Runs on a normal laptop.** The main model has 350M parameters. Most checks are plain rules that need no AI at all, so they're instant and can't hallucinate.

## Features

| | |
|---|---|
| **Find candidates** | Ask in plain Italian or English: *"Python and SQL"*, *"chi vive a Udine?"*, *"5+ years in marketing"*, *"laurea magistrale"*. Your question is split into requirements; everyone is sorted into *matches everything / matches some / no match*, with the proof line for each requirement. |
| **Match a job** | Paste a job description or describe the perfect candidate. Vaglio lists the requirements (must-have / nice-to-have — you can edit them), then ranks every candidate with a tier, a score and the reasons: what they meet, with proof, and what's missing. |
| **Filters** | City (from the home address), minimum education (diploma → ITS → laurea → magistrale → dottorato), contract wanted (stage, full/part time, indeterminato, determinato, apprendistato, partita IVA, somministrazione, a chiamata, smart working). |
| **HR corrections** | Every value read from a CV shows where it came from, and HR can correct it. Corrections always win. |
| **Ask about the pool** | Free questions that compare everyone, e.g. *"who has the most experience?"* |
| **Export** | CSV for the pool, for any search and for job rankings (opens correctly in Excel, accents included). |
| **Formats** | PDF, scanned PDF / JPG / PNG (OCR), DOCX, TXT. |

<table>
<tr>
<td><img src="docs/search-and-filters.png" alt="Search and filters"></td>
<td><img src="docs/candidate-panel.png" alt="Candidate panel with editable filter details"></td>
</tr>
<tr>
<td align="center"><sub>Search in Italian with filters</sub></td>
<td align="center"><sub>Candidate panel — every value shows its source</sub></td>
</tr>
</table>

## Quick start

You need **[Python 3.10+](https://www.python.org/downloads/)** and **[Ollama](https://ollama.com/download)**.

**Windows:** download this repository (green **Code** button → *Download ZIP*), unzip it and double-click **`start.bat`**.

**macOS / Linux:**
```bash
git clone https://github.com/zyadmohamedaboalyazedmohamed-ai/vaglio.git
cd vaglio
./start.sh
```

The first start installs everything and downloads the models (about 1 GB). After that it opens
**http://127.0.0.1:8000** in your browser. To try it, drag the files from [`sample-cvs`](sample-cvs)
(16 fictional CVs) into the page, then paste a job from [`sample-jobs`](sample-jobs) into **Match a job**.

<details>
<summary>Manual install</summary>

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
ollama pull hf.co/LiquidAI/LFM2.5-350M-GGUF:Q4_K_M   # reads CVs (required)
ollama pull qwen3.5:0.8b                              # "Ask about the pool" tab (optional)
lit models pull ocria-nano                            # OCR for scanned CVs (optional)
python app.py
```
</details>

## How it works

```
CV (PDF / scan / DOCX)
   │  LiteParse + OCRia-nano-1  → text, on your CPU
   ▼
Profile   name, contacts, skills, languages ← small local model (LFM2.5-350M)
          city, education level, contract wanted, years of work ← rules
          everything is checked against the CV text; anything not found there is removed
   ▼
Your question / job description
   │  split into requirements (language · skill · years · degree)
   ▼
Every candidate × every requirement → met / likely / missing + the CV line as proof
   │  rules first; the AI is asked only when the exact words aren't in the CV,
   │  and its answer counts only if its quote is really in the CV
   ▼
Groups / ranking with reasons  →  a person decides
```

## Cloud model (optional)

Local is the default. If your computer is slow, or you want better answers, open **⚙ Settings** and choose
**Cloud model**: any OpenAI-compatible API works (presets for Mistral EU, OpenAI, Groq, OpenRouter, or a custom URL).

- You must tick a consent box first: with a cloud model, **CV text is sent to that provider**. Check its data terms and your GDPR basis. Mistral's EU endpoint keeps data in the EU.
- The API key is stored only in `data/settings.json` on your computer (git-ignored) and is never shown again in the interface.
- **Test connection** checks the key and model before you rely on them; the top bar shows *Cloud · provider* while it's on, and you can switch back to local at any time.
- Same grounding rules apply: whatever the model claims must still be found in the CV text.

Environment variables override the settings panel: `VAGLIO_PROVIDER` (`local`/`cloud`), `VAGLIO_API_BASE`, `VAGLIO_API_KEY`, `VAGLIO_CLOUD_MODEL`.

## Models and licences

Vaglio's code is **Apache 2.0**. It doesn't include any AI model — it downloads open models that run on your
computer, each under its own licence (summary in [`NOTICE.md`](NOTICE.md)):

| Model | Used for | Licence |
|---|---|---|
| [LFM2.5-350M](https://huggingface.co/LiquidAI/LFM2.5-350M) · Liquid AI | Reading CVs, checking requirements | LFM Open License v1.0 (free commercial use under USD 10M revenue) |
| [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B) · Alibaba | "Ask about the pool" (optional) | Apache 2.0 |
| [OCRia-nano-1](https://huggingface.co/llamaindex/OCRia-nano-1) · LlamaIndex | Scanned CVs (optional) | Modified Open RAIL-M (commercial licence above USD 2M revenue/funding) |

You can switch models with environment variables (`CV_MODEL`, `CV_ASK_MODEL`; see below).

## Responsible use

AI that screens job applicants is regulated. In short, and **not legal advice**:

- **EU AI Act:** recruitment and CV screening are *high-risk* uses (Annex III). The obligations for high-risk systems are scheduled to apply from 2 December 2027.
- **Italy (Law 132/2025):** employers must tell candidates and workers when AI is used in recruitment, and final hiring decisions must be made by people.
- **GDPR:** CVs are personal data. Vaglio keeps them on your computer (the `data/` folder), but you're still the one responsible for them. Use the fictional [`sample-cvs`](sample-cvs) for demos.

How Vaglio is designed for this: it never rejects anyone automatically, every result is explained with proof from the CV, everything runs offline unless you turn on a cloud model, and HR can correct any value.

**Known limits:** small models miss things that aren't written explicitly (e.g. "led a team of 6" as *leadership*), so a missing match doesn't mean the candidate lacks the skill. Vaglio has **not** been audited for bias. Always read the CVs you shortlist.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `CV_MODEL` | `hf.co/LiquidAI/LFM2.5-350M-GGUF:Q4_K_M` | Model that reads CVs and checks requirements |
| `CV_ASK_MODEL` | `qwen3.5:0.8b` | Model for "Ask about the pool" |
| `CV_DATA_DIR` | `data` | Where CVs and profiles are stored (git-ignored) |
| `CV_WORKERS` | `2` | Parallel checks (match `OLLAMA_NUM_PARALLEL`) |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama address |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Web address (keep `127.0.0.1` so only your PC can open it) |

## Tests

```bash
python selftest.py               # checks your setup + search on sample CVs
python tests/test_features.py    # filters and job matching (no model needed)
python tests/test_cloud.py       # cloud option, against a built-in stand-in API (no key needed)
```

## Roadmap

- [ ] Italian interface (Italiano / English switch)
- [ ] "Or" requirements in job matching (e.g. *Power BI or Tableau* as one requirement)
- [ ] Bias test suite (same CV, different names)
- [ ] One-click installer for Windows

Feedback from HR people is very welcome — open an [issue](../../issues).

## Landing page

The page in [`docs/`](docs) is served by GitHub Pages: repository **Settings → Pages → Deploy from a branch → `main` / `/docs`**.

## Licence

[Apache 2.0](LICENSE) for Vaglio's code. Third-party models: see [`NOTICE.md`](NOTICE.md).
