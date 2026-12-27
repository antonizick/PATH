"""Minimal XTTS v2 voice-cloning service — the surface PATH's Speech lane uses.

Vendored into PATH (rather than referenced from a sibling project) so a clone of
this repository alone can bring the optional GPU narration engine up with
`docker compose --profile gpu up -d`.

Endpoints consumed by `backend/app/tts.py`:
    GET  /api/references            list uploaded reference clips
    POST /api/upload                add a reference clip (multipart `file`)
    POST /api/generate              synthesize (form: text, reference, language)
    GET  /audio/outputs/{filename}  fetch the generated wav
    GET  /api/status                readiness probe

Licensing: the XTTS-v2 model ships under the Coqui Public Model License
(non-commercial). Review it before any commercial deployment. Piper — PATH's
default engine — has no such restriction.
"""
import os
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

UPLOADS = Path(os.getenv("XTTS_UPLOADS", "/app/uploads"))
OUTPUTS = Path(os.getenv("XTTS_OUTPUTS", "/app/outputs"))
UPLOADS.mkdir(parents=True, exist_ok=True)
OUTPUTS.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="PATH XTTS", version="1.0.0")
_tts = None


def get_tts():
    """Load XTTS lazily so the container answers health checks while it warms."""
    global _tts
    if _tts is None:
        import torch
        from TTS.api import TTS

        device = "cuda" if torch.cuda.is_available() else "cpu"
        _tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(device)
        print(f"[XTTS] model loaded on {device}", flush=True)
    return _tts


@app.get("/api/status")
def status() -> dict:
    return {"loaded": _tts is not None, "references": len(list(UPLOADS.glob("*.wav")))}


@app.get("/api/references")
def references() -> list[dict]:
    out = []
    for f in sorted(UPLOADS.glob("*.wav")):
        meta = f.with_suffix(".name")
        out.append({
            "filename": f.name,
            "original": meta.read_text(encoding="utf-8").strip() if meta.is_file() else f.name,
        })
    return out


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)) -> dict:
    if not (file.filename or "").lower().endswith((".wav", ".mp3", ".flac")):
        raise HTTPException(400, "reference must be a .wav, .mp3 or .flac clip")
    stored = f"{uuid.uuid4().hex}.wav"
    (UPLOADS / stored).write_bytes(await file.read())
    (UPLOADS / stored).with_suffix(".name").write_text(file.filename, encoding="utf-8")
    return {"filename": stored, "original": file.filename}


@app.post("/api/generate")
def generate(text: str = Form(...), reference: str = Form(...),
             language: str = Form("en")) -> dict:
    ref = UPLOADS / reference
    if not ref.is_file():
        raise HTTPException(404, f"unknown reference {reference!r}")
    out = OUTPUTS / f"{uuid.uuid4().hex}.wav"
    get_tts().tts_to_file(text=text, speaker_wav=str(ref), language=language,
                          file_path=str(out))
    return {"filename": out.name}


@app.get("/audio/outputs/{filename}")
def audio(filename: str) -> FileResponse:
    # Resolve inside OUTPUTS — never serve an arbitrary path.
    path = (OUTPUTS / filename).resolve()
    if not path.is_file() or not path.is_relative_to(OUTPUTS.resolve()):
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type="audio/wav")
