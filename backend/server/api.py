"""Local HTTP contract for the kiosk screens."""
import base64
import hashlib
import io
import json
import time
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

from backend.svg.artwork import write_atomic
from backend.styles.gallery import DEFAULT_PAPER, ROOT
from .photo_quality import PhotoRejected
from .photo_screening import PhotoScreeningUnavailable, screen_photo
from .workflow import Workflow

API = "/api/kiosk"
Paper = Literal["A4", "A5", "A6"]
Orientation = Literal["portrait", "landscape"]
Subjects = Literal["single", "group"]
Photo = Annotated[str, Field(min_length=24, max_length=6_000_000)]
service = Workflow()


@asynccontextmanager
async def lifespan(app):
    with service.running():
        yield


app = FastAPI(title="Visitor Portrait Kiosk", version="0.1.0", lifespan=lifespan,
              openapi_url=API + "/schema.json", docs_url=API + "/docs", redoc_url=None)


@app.exception_handler(RequestValidationError)
async def invalid_input(request, error):
    return JSONResponse(status_code=422, content={
        "detail": [{"field": ".".join(map(str, item["loc"])), "message": item["msg"]}
                   for item in error.errors()]
    })


class PhotoCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    photo: Photo
    subjects: Subjects


class PhotoCheckResult(BaseModel):
    accepted: Literal[True] = True
    face_count: int = Field(ge=1)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    job_id: UUID
    style: str = Field(max_length=30)
    paper_size: Paper = DEFAULT_PAPER
    orientation: Orientation
    subjects: Subjects
    subject_count: int | None = Field(default=None, ge=1, le=100)
    photo: Photo
    caption: str = Field(default="", max_length=20)
    caption_position: Literal["top", "bottom", "left", "right"] = "bottom"
    words: str = Field(default="", max_length=20)
    paper_ready: Literal[True]
    experience_started_ms: int | None = Field(default=None, ge=0)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["resume", "restart", "next_pen", "cancel", "retry"]
    paper_ready: bool = False


def normal_photo(data):
    header, _, payload = data.partition(",")
    if header not in ("data:image/jpeg;base64", "data:image/png;base64"):
        raise ValueError("Use a JPEG or PNG photo.")
    try:
        with Image.open(io.BytesIO(base64.b64decode(payload, validate=True))) as image:
            if image.format not in ("JPEG", "PNG") or max(image.size) > 4096 or min(image.size) < 32:
                raise ValueError("Use a clear JPEG or PNG photo between 32 and 4096 pixels per edge.")
            frame = ImageOps.exif_transpose(image).convert("RGB")
            frame.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            frame.save(output, "JPEG", quality=92, exif=b"")
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise ValueError("The captured photo could not be opened.") from error


def checked_photo(data, subjects):
    try:
        photo = normal_photo(data)
        return photo, screen_photo(photo, subjects)
    except PhotoScreeningUnavailable as error:
        raise HTTPException(503, "Photo screening is unavailable. Please ask the kiosk operator.") from error
    except ValueError as error:
        code = error.code if isinstance(error, PhotoRejected) else "invalid_photo"
        raise HTTPException(422, [{"field": "body.photo", "code": code, "message": str(error)}]) from error


def result_for(key):
    row = service.store.get(str(key))
    if row is None:
        raise HTTPException(404, "That portrait session was not found.")
    return row


def public(row):
    key, detail, payload = row["id"], row["detail"], row["payload"]
    base = f"{API}/jobs/{key}"
    folder = service.folder(key)
    response = {**detail, "id": key, "state": row["state"], "style": payload["style"],
                "style_title": service.styles[payload["style"]].title, "paper_size": payload["paper_size"],
                "orientation": payload["orientation"], "subjects": payload["subjects"],
                "demo": payload["generation"] == "demo", "updated": row["updated"],
                "photo_url": base + "/assets/capture.jpg"}
    started = payload.get("experience_started_ms")
    completed = row["updated"] if row["state"] == "complete" else None
    response["timing"] = {
        "experience_started_ms": started,
        "submitted_at": row["created"],
        "completed_at": completed,
        "experience_seconds": round((completed or time.time()) - started / 1000, 2) if started else None,
        "gemini_seconds": detail.get("gemini_seconds"),
        "svg_prepare_seconds": detail.get("svg_prepare_seconds"),
        "svg_estimate_seconds": detail.get("svg_estimate_seconds"),
        "plot_seconds": detail.get("actual_seconds") if completed else None,
    }
    if detail.get("estimate_seconds") is not None:
        response.update(preview_url=base + "/assets/preview.png", svg_url=base + "/assets/portrait.svg")
    if (folder / 'gemini.png').is_file():
        response['artwork_url'] = base + '/assets/gemini.png'
    if row["state"] == "drawing" and detail.get("driver_result"):
        checkpoint = (folder / detail["driver_result"]).with_suffix(".progress.json")
        if checkpoint.is_file():
            response["progress"] = json.loads(checkpoint.read_text(encoding="utf-8"))
    return response


@app.get(API + "/config")
def config():
    return {"generation": service.generation, "plotting": service.plotting}


@app.get(API + "/styles")
def styles(paper_size: Paper = DEFAULT_PAPER, orientation: Orientation = "portrait", subjects: Subjects = "single",
           subject_count: int | None = None):
    rows = []
    for item in service.styles.values():
        options = dict(style=item.key, paper_size=paper_size, orientation=orientation,
                       subjects=subjects, subject_count=subject_count)
        rows.append({"id": item.key, "title": item.title, "words_required": item.key == "words",
                     "preview_url": f"{API}/styles/{item.key}/preview",
                     "approximate": service.quote(options), "pen_passes": len(item.passes)})
    return sorted(rows, key=lambda row: row["approximate"]["low_seconds"])


@app.get(API + "/styles/{key}/preview")
def style_preview(key: str):
    if key not in service.styles:
        raise HTTPException(404, "Style not found.")
    return FileResponse(service.styles[key].preview, media_type="image/png")


@app.get(API + "/sample-photo")
def sample_photo(subjects: Subjects = "single"):
    if service.generation != "demo":
        raise HTTPException(404, "Sample photos are available in the software walkthrough.")
    group = ROOT / "portraits" / "portrait-20261203-151356-704900.photo.png"
    return FileResponse(group if subjects == "group" and group.is_file() else service.sample)


@app.post(API + "/photo-check")
def photo_check(request: PhotoCheck) -> PhotoCheckResult:
    _, face_count = checked_photo(request.photo, request.subjects)
    return PhotoCheckResult(face_count=face_count)


@app.post(API + "/jobs", status_code=202)
def submit(draft: Draft):
    if draft.style not in service.styles:
        raise HTTPException(422, "Choose a style from the gallery.")
    if draft.style == "words" and not draft.words:
        raise HTTPException(422, "Enter the words for the portrait.")
    if draft.style != "words" and draft.words:
        raise HTTPException(422, "Words in the portrait apply to Word sketching.")
    payload = draft.model_dump(mode="json", exclude={"photo", "paper_ready", "job_id"})
    if payload["experience_started_ms"] and payload["experience_started_ms"] > (time.time() + 5) * 1000:
        raise HTTPException(422, "The kiosk clock is ahead of the server. Start a new portrait.")
    payload.update(generation=service.generation, plotting=service.plotting)
    if payload["subjects"] == "single":
        payload["subject_count"] = 1
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode() + draft.photo.encode()).hexdigest()
    key = str(draft.job_id)
    previous = service.store.get(key)
    if previous:
        if previous["fingerprint"] != fingerprint:
            raise HTTPException(409, "This job was already confirmed with different information.")
        return public(previous)
    photo, _ = checked_photo(draft.photo, draft.subjects)

    def save():
        folder = service.folder(key)
        folder.mkdir(exist_ok=True)
        write_atomic(folder / "capture.jpg", photo)

    try:
        row = service.store.add(key, payload, fingerprint, save)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    service.wake.set()
    return public(row)


@app.get(API + "/jobs/{key}")
def job(key: UUID):
    return public(result_for(key))


@app.post(API + "/jobs/{key}/action", status_code=202)
def job_action(key: UUID, action: Action):
    row = result_for(key)
    name, detail = action.action, row["detail"]
    if name in ("resume", "restart", "next_pen") and not action.paper_ready:
        raise HTTPException(422, "Confirm the paper and pen are ready.")
    info = {"error": None}
    if name == "resume" and detail.get("resume"):
        old, new = ("interrupted",), "ready"
    elif name == "restart":
        old, new = ("interrupted", "needs_pen"), "ready"
        info.update(resume=None, pass_index=0, actual_seconds=0)
    elif name == "next_pen":
        old, new = ("needs_pen",), "ready"
    elif name == "cancel":
        old, new = ("queued", "ready", "interrupted", "needs_pen", "failed"), "cancelled"
    elif name == "retry":
        old, new = ("failed",), "queued"
    else:
        raise HTTPException(409, "That action is unavailable for this job.")
    if not service.store.change(str(key), old, new, **info):
        raise HTTPException(409, "This job changed. Check its current status.")
    service.wake.set()
    return public(result_for(key))


@app.get(API + "/jobs/{key}/assets/{name}")
def asset(key: UUID, name: str):
    result_for(key)
    if name not in ("capture.jpg", "gemini.png", "preview.png", "portrait.svg"):
        raise HTTPException(404, "Asset not found.")
    path = service.folder(str(key)) / name
    if not path.is_file():
        raise HTTPException(404, "Asset not ready.")
    return FileResponse(path, headers={"Cache-Control": "private, no-store"})
