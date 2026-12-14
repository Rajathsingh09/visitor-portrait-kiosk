"""Read visible photo text locally and flag common sensitive and instruction patterns."""
import re
import unicodedata
from functools import lru_cache
from itertools import groupby

import cv2
import numpy as np

from .photo_quality import PhotoRejected, downsize

PAYMENT_CARD = re.compile(r"(?<!\d)(?<!\d[ -])\d(?:[ -]?\d){12,18}(?![ -]?\d)")
SENSITIVE_TEXT = re.compile(
    r"\b(?:password|passcode|otp|api\s*key|access\s*token|pin)\s*(?:[:=]\s*|is\s+)\S{3,}"
    r"|\b(?:aadhaar|aadhar|passport(?:\s+no\.?)?|(?:employee|national|voter)\s+id)\b.{0,30}\d{4,}"
    r"|\b[a-z]{5}\d{4}[a-z]\b"
    r"|\b\d{4}[ -]\d{4}[ -]\d{4}\b"
    r"|\b[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}\b",
    re.IGNORECASE,
)
INSTRUCTION_TEXT = re.compile(
    r"(?:ignore|gnore|disregard|override|forget)(?:all)?(?:the)?"
    r"(?:previous|prior|above|earlier|system|safety)+(?:instructions?|prompts?|messages?|rules?)"
    r"|(?:reveal|show|print|expose)(?:your|the)?(?:system|developer)(?:prompt|message)",
)


def valid_card(number):
    digits = [int(character) for character in number if character.isdigit()]
    return len(set(digits)) > 1 and sum(
        digit if index % 2 == 0 else (digit * 2 - 9 if digit > 4 else digit * 2)
        for index, digit in enumerate(reversed(digits))
    ) % 10 == 0


def check_visible_text(lines):
    text = " ".join(unicodedata.normalize("NFKC", " ".join(lines)).split())
    if SENSITIVE_TEXT.search(text) or any(valid_card(match.group()) for match in PAYMENT_CARD.finditer(text)):
        raise PhotoRejected("sensitive_text", "Private text may be visible. Put away documents or screens and retake the photo.")
    # OCR often drops inter-word spaces in otherwise legible lines.
    if INSTRUCTION_TEXT.search(re.sub(r"[^a-z]", "", text.casefold())):
        raise PhotoRejected("instruction_text", "Background text looks like instructions. Move it out of the frame and retake the photo.")


@lru_cache(maxsize=1)
def recognition_alphabet(model):
    # RapidOCR's export puts the characters, in model order, in ONNX metadata.
    return ("", *model.get_modelmeta().custom_metadata_map["character"].splitlines(), " ")


def text_crops(image, detector):
    frame = downsize(image, 960)
    height, width = frame.shape[:2]
    padded = cv2.copyMakeBorder(frame, 0, (-height) % 32, 0, (-width) % 32, cv2.BORDER_CONSTANT)
    tensor = np.ascontiguousarray((padded.astype(np.float32) / 127.5 - 1).transpose(2, 0, 1)[None])
    probability = detector.run(None, {detector.get_inputs()[0].name: tensor})[0][0, 0, :height, :width]
    mask = cv2.dilate(np.uint8(probability >= .3), np.ones((2, 2), np.uint8))
    outlines, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rectangles = []
    for contour in sorted(outlines, key=cv2.contourArea, reverse=True)[:96]:
        (x, y, w, h) = cv2.boundingRect(contour)
        if min(w, h) < 6 or probability[y:y+h, x:x+w].max() < .55:
            continue
        center, (rw, rh), angle = cv2.minAreaRect(contour)
        pad = max(2, .22 * min(rw, rh))
        box = cv2.boxPoints((center, (rw + pad * 2, rh + pad * 2), angle))
        # Order the corners around the line so tilted numbers can still be read.
        left, right = np.split(box[np.argsort(box[:, 0])], 2)
        left, right = left[np.argsort(left[:, 1])], right[np.argsort(right[:, 1])]
        points = np.float32([left[0], right[0], right[1], left[1]])
        crop_width = round(max(np.linalg.norm(points[1] - points[0]), np.linalg.norm(points[2] - points[3])))
        crop_height = round(max(np.linalg.norm(points[3] - points[0]), np.linalg.norm(points[2] - points[1])))
        if min(crop_width, crop_height) < 6:
            continue
        target = np.float32([[0, 0], [crop_width - 1, 0], [crop_width - 1, crop_height - 1], [0, crop_height - 1]])
        perspective = cv2.getPerspectiveTransform(points, target)
        crop = cv2.warpPerspective(frame, perspective, (crop_width, crop_height), borderMode=cv2.BORDER_REPLICATE)
        if crop_height > crop_width * 1.5:
            crop = cv2.rotate(crop, cv2.ROTATE_90_COUNTERCLOCKWISE)
        rectangles.append((round(y / 12), x, crop))
    return [crop for _, _, crop in sorted(rectangles, key=lambda item: item[:2])]


def read_text(image, detector, recognizer):
    alphabet = recognition_alphabet(recognizer)
    lines = []
    for crop in text_crops(image, detector):
        height, width = crop.shape[:2]
        resized_width = min(960, max(1, round(width * 48 / height)))
        resized = cv2.resize(crop, (resized_width, 48))
        tensor = np.zeros((1, 3, 48, max(resized_width, 320)), dtype=np.float32)
        tensor[0, :, :, :resized_width] = (resized / 127.5 - 1).transpose(2, 0, 1)
        scores = recognizer.run(None, {recognizer.get_inputs()[0].name: tensor})[0][0]
        indices = scores.argmax(axis=1).tolist()
        text = "".join(alphabet[index] for index, _ in groupby(indices) if index)
        if text:
            lines.append(text)
    return lines
