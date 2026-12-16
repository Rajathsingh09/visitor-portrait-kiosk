"""Shared, local preflight for browser captures, submission, and resumed queue work."""
import json
import logging
from collections import OrderedDict
from functools import lru_cache
from hashlib import sha256
from threading import Lock

import cv2
import numpy as np
from PIL import Image

from backend.config.paths import resource
from .photo_quality import PhotoRejected, check_quality
from .photo_text import check_visible_text, read_text
from .setup_screening import CONTENT_MODEL, OCR_FILES

LOG = logging.getLogger(__name__)
SCREENING_LOCK = Lock()
APPROVED = OrderedDict()


class PhotoScreeningUnavailable(RuntimeError):
    """Local screening could not run, so the photo must stay local."""


def model_path(name):
    return resource("assets/models/screening/" + name)


@lru_cache(maxsize=3)
def session(name):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(model_path(name)), sess_options=options, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=1)
def content_metadata():
    return json.loads(model_path("content-model.json").read_text(encoding="utf-8"))


def content_scores(image):
    height, width = image.shape[:2]
    scale = 256 / max(height, width)
    rgb = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    small = rgb.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.BICUBIC)
    frame = Image.new("RGB", (256, 256), (128, 128, 128))
    frame.paste(small, ((256 - small.width) // 2, (256 - small.height) // 2))
    tensor = np.ascontiguousarray((np.asarray(frame, dtype=np.float32) / 127.5 - 1).transpose(2, 0, 1)[None])
    values = session(CONTENT_MODEL).run(["probs"], {"pixels": tensor})[0][0]
    return dict(zip(content_metadata()["labels"], values, strict=True))


def check_content(scores, metadata):
    rule = metadata["nsfw_profiles"]["block"]
    threshold = rule["photo"] if scores[rule["style_label"]] >= rule["style_cut"] else rule["drawn"]
    if any(scores[label] >= threshold for label in rule["labels"]):
        raise PhotoRejected("explicit_content", "This photo may contain explicit content. Please retake a regular portrait.")
    thresholds = metadata["thresholds_at_1pct_fpr"]
    if any(scores[label] >= thresholds[label] for label in ("violence/gore", "violence/self_harm", "violence/assault")):
        raise PhotoRejected("graphic_content", "This photo may contain graphic or violent content. Please retake a regular portrait.")


def preload_screening_models():
    with SCREENING_LOCK:
        try:
            for name in (CONTENT_MODEL, *OCR_FILES):
                session(name)
            content_metadata()
        except Exception:
            LOG.warning("Background screening model loading failed; the next photo check will retry.",
                        exc_info=True)


def screen_photo(photo, subjects):
    # Keep only digests and face counts, so preflight and submission can reuse
    # approval of the exact same sanitized image without retaining the photo.
    key = (sha256(photo).digest(), subjects)
    with SCREENING_LOCK:
        if key in APPROVED:
            APPROVED.move_to_end(key)
            return APPROVED[key]
        try:
            image = cv2.imdecode(np.frombuffer(photo, np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise PhotoRejected("invalid_photo", "The captured photo could not be opened. Please retake it.")
            faces = check_quality(image, subjects)
            check_content(content_scores(image), content_metadata())
            check_visible_text(read_text(image, session(OCR_FILES[0]), session(OCR_FILES[1])))
        except PhotoRejected:
            raise
        except Exception as error:
            LOG.exception("Local photo screening failed")
            raise PhotoScreeningUnavailable("Photo screening is unavailable. Please ask the kiosk operator.") from error
        APPROVED[key] = faces
        if len(APPROVED) > 32:
            APPROVED.popitem(last=False)
        return faces
