"""Local HTTP contract for the kiosk screens."""
import base64
import hashlib
import io
import json
import time
from contextlib import asynccontextmanager
from threading import Thread
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from backend.svg.artwork import validate_caption, validate_paper_registration, write_atomic
from backend.styles.gallery import DEFAULT_PAPER, ROOT
from backend.config.environment import port
from .network import NetworkUnavailable
from .photo_quality import PhotoRejected
from .photo_screening import PhotoScreeningUnavailable, preload_screening_models, screen_photo
from .workflow import PlotterUnavailable, Workflow
from .wifi import WifiError, open_manager, wifi_mode

API = "/api/kiosk"
Paper = Literal["A4", "A5", "A6", "POSTCARD"]
Orientation = Literal["portrait", "landscape"]
Subjects = Literal["single", "group"]
Photo = Annotated[str, Field(min_length=24, max_length=6_000_000)]
service = Workflow()


@asynccontextmanager
async def lifespan(app):
    with service.running():
        Thread(target=preload_screening_models, name="screening-preload", daemon=True).start()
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
    photo_captured_at_ms: int | None = Field(default=None, ge=0)
    photo_preflight_ms: int | None = Field(default=None, ge=0)
    confirmed_at_ms: int | None = Field(default=None, ge=0)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["resume", "restart", "next_pen", "cancel", "retry", "pause", "stop", "retake"]
    paper_ready: bool = False


EventValue = bool | int | float | Annotated[str, Field(max_length=40)] | None


class ClientEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    kind: str = Field(max_length=40)
    at_ms: int | None = Field(default=None, ge=0, le=4_102_444_800_000)  # before 2100; server re-checks skew
    visit_id: UUID | None = None
    job_id: UUID | None = None
    data: dict[Annotated[str, Field(max_length=40)], EventValue] = Field(default_factory=dict)


class EventBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[ClientEvent] = Field(max_length=100)


class WifiJoin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ssid: str = Field(min_length=1, max_length=32)
    password: SecretStr = Field(max_length=63)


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


def elapsed_ms(start, end):
    return round((end - start) / 1000, 3) if start is not None and end is not None and end >= start else None


def public(row):
    key, detail, payload = row["id"], row["detail"], row["payload"]
    base = f"{API}/jobs/{key}"
    folder = service.folder(key)
    response = {**detail, "id": key, "state": row["state"], "style": payload["style"],
                "style_title": service.styles[payload["style"]].title, "paper_size": payload["paper_size"],
                "orientation": payload["orientation"], "subjects": payload["subjects"],
                "demo": payload["generation"] == "demo", "updated": row["updated"]}
    if not detail.get("expired") and (folder / "capture.jpg").is_file():  # deleted once the artwork is saved
        response["photo_url"] = base + "/assets/capture.jpg"
    started = payload.get("experience_started_ms")
    completed = row["updated"] if row["state"] == "complete" else None
    captured = payload.get("photo_captured_at_ms")
    preflight_ms = payload.get("photo_preflight_ms")
    confirmed = payload.get("confirmed_at_ms")
    dispatched = detail.get("gemini_dispatched_at_ms")
    response["timing"] = {
        "experience_started_ms": started,
        "submitted_at": row["created"],
        "completed_at": completed,
        "experience_seconds": round((completed or time.time()) - started / 1000, 2) if started else None,
        "photo_captured_at_ms": captured,
        "gemini_dispatched_at_ms": dispatched,
        "photo_preflight_seconds": elapsed_ms(0, preflight_ms),
        "photo_review_seconds": elapsed_ms(captured + preflight_ms, confirmed)
        if captured is not None and preflight_ms is not None else None,
        "capture_to_gemini_seconds": elapsed_ms(captured, dispatched),
        "confirm_to_gemini_seconds": elapsed_ms(confirmed, dispatched),
        "gemini_seconds": detail.get("gemini_seconds"),
        "svg_prepare_seconds": detail.get("svg_prepare_seconds"),
        "svg_estimate_seconds": detail.get("svg_estimate_seconds"),
        "plot_seconds": detail.get("actual_seconds") if completed else None,
    }
    if detail.get("estimate_seconds") is not None and not detail.get("expired"):
        response.update(preview_url=base + "/assets/preview.png", svg_url=base + "/assets/portrait.svg")
    if not detail.get('expired') and (folder / 'gemini.png').is_file():
        response['artwork_url'] = base + '/assets/gemini.png'
    if row["state"] == "drawing" and detail.get("driver_result"):
        checkpoint = (folder / detail["driver_result"]).with_suffix(".progress.json")
        if checkpoint.is_file():
            response["progress"] = json.loads(checkpoint.read_text(encoding="utf-8"))
    return response


@app.get(API + "/config")
def config():
    return {"generation": service.generation, "plotting": service.plotting,
            "plotter_connected": service.plotter_connected() if service.plotting == "live" else None,
            "network_available": service.network.reachable() if service.generation == "gemini" else None,
            "wifi_mode": wifi_mode()}


def require_local_wifi(request, message="Wi-Fi controls are available on the kiosk only."):
    hosts = {f"{host}:{number}" for host in ("127.0.0.1", "localhost")
             for number in (port("KIOSK_WEB_PORT", 8800), port("KIOSK_API_PORT", 8801))}
    origin = request.headers.get("origin")
    if (not request.client or request.client.host not in ("127.0.0.1", "::1")
            or request.headers.get("host") not in hosts
            or (origin is not None and origin not in {f"http://{host}" for host in hosts})
            or (request.method == "POST" and not origin)):
        raise HTTPException(403, message)


def wifi_response_error(error):
    status = 503 if error.code in ("unavailable", "scan_failed", "timeout") else 409
    return HTTPException(status, [{"code": error.code, "message": str(error)}])


@app.get(API + "/wifi/status")
async def wireless_status(request: Request):
    require_local_wifi(request)
    try:
        async with open_manager() as manager:
            return await manager.status()
    except WifiError as error:
        raise wifi_response_error(error) from None


@app.get(API + "/wifi/scan")
async def wireless_scan(request: Request):
    require_local_wifi(request)
    try:
        async with open_manager() as manager:
            return await manager.scan()
    except WifiError as error:
        raise wifi_response_error(error) from None


@app.post(API + "/wifi/connect")
async def wireless_connect(request: Request, credentials: WifiJoin):
    require_local_wifi(request)
    password = credentials.password.get_secret_value()
    if "\0" in credentials.ssid or "\0" in password or len(credentials.ssid.encode("utf-8")) > 32:
        raise HTTPException(422, "Enter a valid Wi-Fi network and password.")
    with service.submission_lock:
        if service.wifi_switching or service.store.list("queued", "creating", "preparing", "ready", "drawing",
                                                        "paused", "interrupted", "needs_pen"):
            raise HTTPException(409, "Finish the active portrait or cancel it before changing Wi-Fi.")
        service.wifi_switching = True
    try:
        async with open_manager() as manager:
            return await manager.connect(credentials.ssid, password)
    except WifiError as error:
        raise wifi_response_error(error) from None
    finally:
        with service.submission_lock:
            service.wifi_switching = False


def require_generation_connections(*, saved_artwork=False):
    try:
        service.require_plotter()
        if not saved_artwork:
            service.require_network()
    except (PlotterUnavailable, NetworkUnavailable) as error:
        raise HTTPException(503, [{"code": error.code, "message": str(error)}]) from error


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
    started = time.monotonic()
    outcome, reason, face_count = "error", "other", None
    try:
        _, face_count = checked_photo(request.photo, request.subjects)
        outcome, reason = "accepted", None
        return PhotoCheckResult(face_count=face_count)
    except HTTPException as error:
        if error.status_code == 503:
            reason = "screening_unavailable"
        elif isinstance(error.detail, list) and error.detail:
            outcome, reason = "rejected", error.detail[0].get("code")
        raise
    finally:
        service.analytics.record("screening", outcome=outcome, reason=reason, subjects=request.subjects,
                                 group_size=face_count, duration_ms=(time.monotonic() - started) * 1000)


@app.post(API + "/analytics/events", status_code=202)
def analytics_events(request: Request, batch: EventBatch):
    # Kiosk screen only: loopback client, kiosk Host and Origin. Never reachable through the phone relay.
    require_local_wifi(request, "Analytics are recorded by the kiosk only.")
    if any(len(event.data) > 20 for event in batch.events):
        raise HTTPException(422, "Too many event fields.")
    return {"accepted": service.analytics.ingest_client([event.model_dump(mode="json") for event in batch.events])}


@app.post(API + "/jobs", status_code=202)
def submit(draft: Draft):
    if draft.style not in service.styles:
        raise HTTPException(422, "Choose a style from the gallery.")
    if draft.style == "words" and not draft.words:
        raise HTTPException(422, "Enter the words for the portrait.")
    if draft.style != "words" and draft.words:
        raise HTTPException(422, "Words in the portrait apply to Word sketching.")
    payload = draft.model_dump(mode="json", exclude={"photo", "paper_ready", "job_id"})
    for name in ("photo_captured_at_ms", "photo_preflight_ms", "confirmed_at_ms"):
        if payload[name] is None:
            del payload[name]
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
    require_generation_connections()
    try:
        validate_paper_registration(draft.paper_size, draft.orientation)
    except ValueError as error:
        raise HTTPException(503, str(error)) from error
    try:
        validate_caption(payload)
    except ValueError as error:
        raise HTTPException(422, [{"field": "body.caption", "message": str(error)}]) from error
    photo, _ = checked_photo(draft.photo, draft.subjects)

    def save():
        folder = service.folder(key)
        folder.mkdir(exist_ok=True)
        write_atomic(folder / "capture.jpg", photo)

    try:
        with service.submission_lock:
            if service.wifi_switching:
                raise HTTPException(503, "Wait for the kiosk to finish changing Wi-Fi.")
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
    name = action.action
    if name in ("resume", "restart", "next_pen") and not action.paper_ready:
        raise HTTPException(422, "Confirm the paper and pen are ready.")
    with service.submission_lock:
        if service.wifi_switching and name not in ("pause", "stop", "retake", "cancel"):
            raise HTTPException(503, "Wait for the kiosk to finish changing Wi-Fi.")
        for _ in range(3):
            row = result_for(key)
            state, detail = row["state"], row["detail"]
            new, info = plot_action(name, state, detail)
            if name == "retry":
                require_generation_connections(saved_artwork=(service.folder(str(key)) / "gemini.png").is_file())
            if service.store.change(str(key), (state,), new, **info):
                break
        else:
            raise HTTPException(409, "This job changed. Check its current status.")
    if new == "cancelled":
        service.sweep(only=str(key))  # purge now unless the worker is still inside this job
    service.wake.set()
    return public(result_for(key))


def plot_action(name, state, detail):
    if detail.get("expired") and name in ("resume", "restart", "next_pen", "retry"):
        raise HTTPException(409, "This portrait expired and its files were deleted. Start a new portrait.")
    if state == "drawing" and name in ("pause", "stop", "retake"):
        pending = detail.get("control")
        if not pending or pending == "pause" or pending == name:
            return state, {"control": name}
    if state == "paused" and name == "pause":
        return state, {}
    if name == "retake" and state in ("complete", "cancelled"):
        return state, {"retake": True}
    if name == "resume" and state in ("paused", "interrupted") and detail.get("resume"):
        return "ready", {"error": None}
    if name == "restart" and state in ("paused", "interrupted", "needs_pen"):
        return "ready", {"resume": None, "pass_index": 0, "actual_seconds": 0, "error": None}
    if name == "next_pen" and state == "needs_pen":
        return "ready", {"error": None}
    if name == "retry" and state == "failed":
        return "queued", {"error": None}
    cancellable = ("queued", "ready", "interrupted", "needs_pen", "failed", "paused")
    if (name in ("cancel", "stop", "retake") and state in cancellable) or (
            name in ("stop", "retake") and state in ("creating", "preparing")):
        return "cancelled", {"retake": name == "retake", "control": None, "resume": None, "error": None}
    raise HTTPException(409, "That action is unavailable for this job.")


@app.get(API + "/jobs/{key}/assets/{name}")
def asset(key: UUID, name: str):
    if result_for(key)["detail"].get("expired"):
        raise HTTPException(404, "Asset expired.")
    if name not in ("capture.jpg", "gemini.png", "preview.png", "portrait.svg"):
        raise HTTPException(404, "Asset not found.")
    path = service.folder(str(key)) / name
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise HTTPException(404, "Asset not ready.")
    return FileResponse(path, headers={"Cache-Control": "private, no-store"})
