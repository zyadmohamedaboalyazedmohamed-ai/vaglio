"""
Vaglio - web server.

Run:
    pip install -r requirements.txt
    ollama pull hf.co/LiquidAI/LFM2.5-350M-GGUF:Q4_K_M     # screening (350M)
    ollama pull qwen3.5:0.8b                               # 'Ask' tab only (optional)
    python app.py            ->  open http://localhost:8000
"""

from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import agent as screening
import jobmatch
import providers
from core import SUPPORTED_EXT, CVAgent, model_status, public
from facets import facet_options, passes

app = FastAPI(title="Vaglio")
agent = CVAgent()
MAX_UPLOAD_MB = 25


class Filters(BaseModel):
    cities: list[str] = []
    min_education: str = ""        # high_school | its | bachelor | master | phd
    contracts: list[str] = []      # internship, full_time, part_time, permanent, fixed_term, ...
    include_unknown: bool = True   # keep candidates whose CV doesn't say


class SearchBody(BaseModel):
    query: str
    mode: str = "smart"            # "smart" (AI + evidence) or "fast" (keywords only)
    ids: Optional[list[str]] = None
    filters: Optional[Filters] = None


class FacetEdit(BaseModel):
    city: Optional[str] = None             # null = back to the value read from the CV
    education_level: Optional[str] = None
    contracts: Optional[list[str]] = None
    reset: list[str] = []                  # fields to reset to automatic


class JobText(BaseModel):
    text: str
    mode: str = "smart"


class JobMatch(BaseModel):
    requirements: list[dict]
    filters: Optional[Filters] = None
    mode: str = "smart"


class AskBody(BaseModel):
    question: str
    ids: Optional[list[str]] = None


@app.get("/api/status")
def status():
    return {
        **model_status(),
        "parser": agent.parser.backend,
        "candidates": len(agent.store.all()),
        "supported": sorted(SUPPORTED_EXT),
    }


@app.get("/api/candidates")
def list_candidates():
    return [public(c) for c in agent.store.all()]


@app.get("/api/candidates/{cid}")
def get_candidate(cid: str):
    c = agent.store.get(cid)
    if not c:
        raise HTTPException(404, "Candidate not found")
    return public(c, with_text=True)


@app.get("/api/candidates/{cid}/file")
def get_file(cid: str):
    c = agent.store.get(cid)
    if not c or not Path(c["stored_path"]).exists():
        raise HTTPException(404, "File not found")
    return FileResponse(c["stored_path"], filename=c["filename"], content_disposition_type="inline")


@app.delete("/api/candidates/{cid}")
def delete_candidate(cid: str):
    if not agent.store.delete(cid):
        raise HTTPException(404, "Candidate not found")
    return {"ok": True}


@app.post("/api/candidates/{cid}/reextract")
def reextract(cid: str):
    c = agent.reextract(cid)
    if not c:
        raise HTTPException(404, "Candidate not found")
    return c


@app.post("/api/upload")
def upload(file: UploadFile = File(...)):
    # sync endpoint -> FastAPI runs it in a thread, so OCR doesn't block the server
    data = file.file.read()
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"File larger than {MAX_UPLOAD_MB} MB")
    try:
        return agent.ingest(file.filename or "cv", data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Could not process CV: {e}") from e


@app.post("/api/search")
def search(body: SearchBody):
    """Agent search. Streams NDJSON: first the plan (criteria), then one result per candidate."""
    if not body.query.strip():
        raise HTTPException(400, "Empty query")
    cands = [c for c in agent.store.all() if not body.ids or c["id"] in body.ids]

    flt = body.filters.model_dump() if body.filters else None

    def gen():
        for event in screening.run(cands, body.query.strip(), use_ai=body.mode != "fast", filters=flt):
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.get("/api/plan")
def plan(q: str):
    """Debug helper: see how a question is split into criteria."""
    from dataclasses import asdict
    return [asdict(c) for c in screening.plan(q)]


@app.get("/api/settings")
def get_settings():
    return providers.public_view()


@app.put("/api/settings")
def put_settings(body: dict):
    try:
        return providers.save(body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/settings/test")
def test_settings():
    return providers.test_connection()


@app.get("/api/facets")
def facets():
    """Options for the filter panel (cities found in your pool, education levels, contract types)."""
    return facet_options(agent.store.all())


@app.patch("/api/candidates/{cid}/facets")
def edit_facets(cid: str, body: FacetEdit):
    values = {k: v for k, v in body.model_dump(exclude={"reset"}).items() if v is not None}
    for k in body.reset:
        if k in ("city", "education_level", "contracts"):
            values[k] = None
    c = agent.set_overrides(cid, values)
    if not c:
        raise HTTPException(404, "Candidate not found")
    return c


@app.post("/api/job/analyze")
def job_analyze(body: JobText):
    if len(body.text.strip()) < 10:
        raise HTTPException(400, "Paste a job description first")
    return jobmatch.analyze(body.text[:20000], agent.store.all(), use_ai=body.mode != "fast")


@app.post("/api/job/match")
def job_match(body: JobMatch):
    """Streams NDJSON: plan, then one ranked result per candidate (with reasons)."""
    flt = body.filters.model_dump() if body.filters else None
    cands = agent.store.all()

    def gen():
        for event in jobmatch.match(cands, body.requirements, flt, use_ai=body.mode != "fast"):
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.post("/api/ask")
def ask(body: AskBody):
    if not body.question.strip():
        raise HTTPException(400, "Empty question")
    try:
        return agent.ask(body.question.strip(), body.ids)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"Model unavailable: {e}") from e


@app.get("/api/export.csv")
def export_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "Title", "Email", "Phone", "Location", "Years", "Languages", "Skills", "Education", "File"])
    for c in agent.store.all():
        p = c["profile"]
        w.writerow([
            p.get("name"), p.get("title"), p.get("email"), p.get("phone"), p.get("location"),
            p.get("years_experience") or "", "; ".join(p.get("languages", [])),
            "; ".join(p.get("skills", [])), "; ".join(p.get("education", [])), c["filename"],
        ])
    return StreamingResponse(
        iter(["﻿" + buf.getvalue()]),  # BOM so Excel shows Arabic/accents correctly
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=candidates.csv"},
    )


# Frontend (must be mounted last so /api routes win)
app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))
