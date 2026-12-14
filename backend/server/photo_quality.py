"""CPU-only photo checks on the exact image the kiosk would send to Gemini."""
from functools import lru_cache

import cv2
import numpy as np

from backend.config.paths import resource


class PhotoRejected(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def downsize(image, limit):
    height, width = image.shape[:2]
    scale = min(1.0, limit / max(height, width))
    if scale < 1:
        image = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))),
                           interpolation=cv2.INTER_AREA)
    return image


@lru_cache(maxsize=1)
def face_detector():
    model = resource("assets/models/face_detection_yunet_2026may.onnx")
    return cv2.FaceDetectorYN.create(str(model), "", (640, 640), .75, .3, 200)


def face_regions(image, gray):
    frame = downsize(image, 640)
    height, width = frame.shape[:2]
    detector = face_detector()
    detector.setInputSize((width, height))
    _, faces = detector.detect(frame)
    if faces is None:
        return []
    original_height, original_width = gray.shape
    scale_x, scale_y = original_width / width, original_height / height
    regions = []
    for x, y, w, h, *_ in faces:
        left = max(0, round((x + .1 * w) * scale_x))
        right = min(original_width, round((x + .9 * w) * scale_x))
        top = max(0, round((y + .1 * h) * scale_y))
        bottom = min(original_height, round((y + .9 * h) * scale_y))
        if right > left and bottom > top:
            region = gray[top:bottom, left:right]
            center_distance = ((x + w / 2) / width - .5) ** 2 + ((y + h / 2) / height - .5) ** 2
            regions.append((center_distance, region))
    return regions


def check_quality(image, subjects):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    regions = face_regions(image, gray)
    if regions:
        faces = [region for _, region in regions] if subjects == "group" else [min(regions, key=lambda item: item[0])[1]]
    else:
        height, width = gray.shape
        faces = [gray[height // 4:3 * height // 4, width // 4:3 * width // 4]]

    # Standardize crop size before comparing sharpness. Use highlights for the
    # exposure check so skin tone alone does not determine whether a face passes.
    patches = [cv2.resize(face, (96, 96), interpolation=cv2.INTER_AREA) for face in faces]
    if any(np.percentile(patch, 85) < 48 for patch in patches):
        message = ("A face in the group is too dark. Face the light and retake the photo."
                   if regions and subjects == "group" else "This photo is too dark. Face the light and retake it.")
        raise PhotoRejected("too_dark", message)
    if any(cv2.Laplacian(patch, cv2.CV_32F).var() < 15 and (regions or patch.std() >= 10) for patch in patches):
        message = ("A face in the group is blurry. Ask everyone to hold still and retake the photo."
                   if regions and subjects == "group" else "This photo is blurry. Hold still and retake it.")
        raise PhotoRejected("too_blurry", message)
    if not regions:
        raise PhotoRejected("no_face", "No clear face is visible. Face the camera and retake the photo.")
    return len(regions)
