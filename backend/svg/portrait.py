"""Local camera portrait geometry and NextDraw integration."""
from __future__ import annotations

import heapq
import json
import math
import os
from pathlib import Path
import time
import urllib.request
import xml.etree.ElementTree as ET

import cv2
import numpy as np

from backend.config.paths import DATA_ROOT, BUNDLE_ROOT, resource
from backend.plotter.notifications import notify_completion

ROOT = DATA_ROOT
OUTPUT = ROOT / "portraits"
MODELS = BUNDLE_ROOT / "models"
MODEL_URLS = {
    "face_landmarker.task": "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task",
    "selfie_multiclass.tflite": "https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/float32/latest/selfie_multiclass_256x256.tflite",
}
LIMIT_SECONDS = 110.0


def select_face_points(faces, width, height, subject_mode="single"):
    """Single: main centred visitor. Group: all detected faces in left-right order."""
    if not faces:
        raise ValueError("No clear face found. Look towards the camera and capture again.")
    points = [np.array([(p.x*width, p.y*height) for p in face], dtype=float) for face in faces]
    if subject_mode == "group":
        return sorted(points, key=lambda item: float(item[:, 0].mean()))
    def score(item):
        center = item[:468].mean(axis=0) / [width, height]
        area = float(np.prod(np.ptp(item[:468], axis=0)))
        return area / (1 + 8 * float(np.sum((center - [0.5, 0.5]) ** 2)))
    return [max(points, key=score)]


def head_crop(bgr, points):
    h, w = bgr.shape[:2]
    all_points = np.vstack([item[:468] for item in points])
    lo, hi = all_points.min(axis=0), all_points.max(axis=0)
    # Padding uses a typical face size, rather than making group margins enormous.
    fw, fh = np.median([np.ptp(item[:468], axis=0) for item in points], axis=0)
    left, top = np.maximum(0, lo - [fw*0.45, fh*0.4]).astype(int)
    right, bottom = np.minimum([w, h], hi + [fw*0.45, fh*0.55]).astype(int)
    return bgr[top:bottom, left:right].copy(), (left, top)


def merge_face_points(candidates):
    """Merge repeated detections from overlapping group-photo crops."""
    unique = []
    for points in sorted(candidates, key=lambda p: float(np.prod(np.ptp(p[:468], axis=0))), reverse=True):
        low, high = points[:468].min(axis=0), points[:468].max(axis=0)
        area = max(1.0, float(np.prod(high-low)))
        duplicate = False
        for existing in unique:
            elo, ehi = existing[:468].min(axis=0), existing[:468].max(axis=0)
            intersection = float(np.prod(np.maximum(0, np.minimum(high,ehi)-np.maximum(low,elo))))
            union = area + max(1.0,float(np.prod(ehi-elo))) - intersection
            if intersection / union > 0.4:
                duplicate = True
                break
        if not duplicate:
            unique.append(points)
    return sorted(unique, key=lambda points: float(points[:468,0].mean()))


def ensure_models(report=print):
    MODELS.mkdir(exist_ok=True)
    for name, url in MODEL_URLS.items():
        path = MODELS / name
        if not path.exists():
            report(f"Downloading {name} (first run only)...")
            temp = path.with_suffix(".download")
            urllib.request.urlretrieve(url, temp)
            temp.replace(path)


def plot_settings():
    """Use saved Inkscape extension values, including its actual INX defaults."""
    folder = Path(os.environ.get("APPDATA", "")) / "inkscape"
    wanted = {"handling", "speed_pendown", "speed_penup", "accel", "pen_pos_up",
              "pen_pos_down", "pen_rate_raise", "pen_rate_lower", "pen_delay_up",
              "pen_delay_down", "model", "penlift", "homing"}
    settings = {"model": 8, "pen_pos_up": 60, "pen_pos_down": 30,
                "speed_pendown": 50, "speed_penup": 75, "accel": 50,
                "handling": 1, "penlift": 1, "homing": True}

    def convert(value):
        if value.lower() in ("true", "false"):
            return value.lower() == "true"
        return float(value) if "." in value else int(value)

    inx = folder / "extensions" / "nextdraw.inx"
    if inx.exists():
        for element in ET.parse(inx).iter():
            if element.tag.rsplit("}", 1)[-1] == "param" and element.get("name") in wanted:
                value = (element.text or "").strip()
                if not value:
                    options = list(element)
                    value = options[0].get("value", "") if options else ""
                try:
                    settings[element.get("name")] = convert(value)
                except ValueError:
                    pass
    prefs = folder / "preferences.xml"
    if prefs.exists():
        for element in ET.parse(prefs).iter():
            for key, value in element.attrib.items():
                prefix = "command.bantamtools.nextdraw-manager."
                if key.startswith(prefix) and key[len(prefix):] in wanted:
                    settings[key[len(prefix):]] = convert(value)
    custom = ROOT / "plot_settings.json"
    if not custom.exists():
        custom = resource("plot_settings.json")
    if custom.exists():
        settings.update({k: v for k, v in json.loads(custom.read_text()).items() if k in wanted})
    settings.update(model=8, auto_rotate=False, reordering=0, random_start=False)
    return settings


def nextdraw_job(svg, preview):
    from nextdraw import NextDraw
    job = NextDraw()
    job.plot_setup(str(svg))
    for key, value in plot_settings().items():
        setattr(job.options, key, value)
    job.options.preview = preview
    job.options.report_time = False
    # Force driver failures to surface instead of looking like a successful drawing.
    job.errors.connect = True
    job.errors.disconnect = True
    job.errors.button = True
    job.errors.keyboard = True
    job.errors.power = True
    job.errors.homing = True
    return job


def estimate_svg(svg, settings=None):
    job = nextdraw_job(svg, True)
    if settings is not None:
        for key, value in settings.items():
            setattr(job.options, key, value)
    job.plot_run()
    return {"seconds": round(job.time_estimate, 2), "distance_m": round(job.distance_pendown, 6),
            "penup_distance_m": round(max(0, job.distance_total-job.distance_pendown), 6),
            "total_distance_m": round(job.distance_total, 6), "pen_lifts": job.pen_lifts}


def draw_svg(svg, drawing_style="line_art"):
    if drawing_style not in ("line_art", "floyd_steinberg", "vector_art", "ascii", "word_portrait"):
        raise ValueError("Unknown drawing style. No drawing was started.")
    estimate = estimate_svg(svg)
    if not math.isfinite(estimate["seconds"]) or estimate["seconds"] <= 0:
        raise ValueError("The driver could not estimate this drawing. No drawing was started.")
    if drawing_style not in ("ascii", "word_portrait") and estimate["seconds"] > LIMIT_SECONDS:
        raise ValueError("This portrait exceeds the drawing time budget. Capture again or reduce size.")
    if drawing_style == "line_art" and estimate["pen_lifts"] != 1:
        raise ValueError("This SVG is no longer one continuous stroke. No drawing was started.")
    if estimate["pen_lifts"] < 1:
        raise ValueError("This SVG has no drawable strokes. No drawing was started.")
    job = nextdraw_job(svg, False)
    started = time.perf_counter()
    try:
        updated = job.plot_run(True)
    except Exception as error:
        # Keep the driver's document and reason when an actual plot is interrupted.
        try:
            interrupted = Path(svg).with_suffix(".interrupted.svg")
            job.document.write(str(interrupted), encoding="utf-8", xml_declaration=True)
            interrupted.with_suffix(".json").write_text(json.dumps({
                "svg": str(svg), "reason": str(error), "error_code": job.errors.code,
                "elapsed_seconds": round(time.perf_counter()-started, 2)
            }, indent=2), encoding="utf-8")
        except Exception:
            pass
        raise
    Path(svg).with_suffix(".plotted.svg").write_text(updated, encoding="utf-8")
    seconds = round(time.perf_counter() - started, 2)
    try:
        from backend.plotter.metrics import append_metrics
        details = json.loads(Path(svg).with_suffix(".json").read_text(encoding="utf-8"))
        details.update({"drawing_style": drawing_style, "actual_seconds": seconds,
                        "actual_pen_lifts": job.pen_lifts,
                        "actual_distance_m": job.distance_pendown, "actual_total_distance_m": job.distance_total})
        Path(svg).with_suffix(".drawing.json").write_text(json.dumps(details, indent=2), encoding="utf-8")
        append_metrics(details, event="drawn", actual_seconds=seconds)
    except Exception:
        from backend.server.events import record_event
        record_event("physical_metrics_unavailable", svg=str(svg), actual_seconds=seconds)
    notify_completion(svg, seconds)
    return seconds


class PortraitEngine:
    def __init__(self, report=print):
        ensure_models(report)
        import mediapipe as mp
        self.mp = mp
        report("Loading face and hair models...")
        base = mp.tasks.BaseOptions
        vision = mp.tasks.vision
        self.face = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=base(model_asset_path=str(MODELS / "face_landmarker.task")),
            running_mode=vision.RunningMode.IMAGE, num_faces=4,
            min_face_detection_confidence=0.6, min_face_presence_confidence=0.6))
        self.hair = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
            base_options=base(model_asset_path=str(MODELS / "selfie_multiclass.tflite")),
            running_mode=vision.RunningMode.IMAGE, output_category_mask=True))

    def detect_face_points(self, bgr, subject_mode="single"):
        h, w = bgr.shape[:2]
        def detect(crop, x_offset=0):
            ch,cw = crop.shape[:2]
            image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB,
                                  data=np.ascontiguousarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)))
            return [np.array([(p.x*cw+x_offset,p.y*ch) for p in face],dtype=float)
                    for face in self.face.detect(image).face_landmarks]
        if subject_mode != "group":
            return select_face_points(self.face.detect(self.mp.Image(
                image_format=self.mp.ImageFormat.SRGB,
                data=np.ascontiguousarray(cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)))).face_landmarks,w,h,"single")
        points = detect(bgr)
        # Smaller people at the sides are easily missed in a wide webcam frame.
        # These overlapping, full-height crops increase their size for detection.
        width = max(1,round(w*0.55))
        for x in sorted({0,max(0,(w-width)//2),max(0,w-width)}):
            points.extend(detect(bgr[:,x:x+width],x))
        points = merge_face_points(points)
        if not points:
            raise ValueError("No clear faces found. Ask everyone to face the camera and move closer.")
        if len(points)>4:
            raise ValueError("Group portraits support up to four people. Frame only the intended group.")
        return points

    def extract(self, bgr):
        h, w = bgr.shape[:2]
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB,
                              data=np.ascontiguousarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)))
        faces = self.face.detect(image).face_landmarks
        pts = select_face_points(faces, w, h, "single")[0]
        if np.ptp(pts[:, 0]) < w * 0.12:
            raise ValueError("Please move closer so your face fills more of the camera preview.")
        features = []

        def add(indices, closed=False):
            curve = pts[indices]
            if closed:
                curve = np.vstack([curve, curve[0]])
            features.append(curve)

        # Actual landmark contours, rather than templated features or a full face mesh.
        jaw = [356,454,323,361,288,397,365,379,378,400,377,
               152,148,176,149,150,136,172,58,132,93,234,127]
        add(jaw)
        add([33,7,163,144,145,153,154,155,133,173,157,158,159,160,161,246], True)
        add([263,249,390,373,374,380,381,382,362,398,384,385,386,387,388,466], True)
        add([70,63,105,66,107])
        add([336,296,334,293,300])
        add([168,6,197,195,5,4,1,19,94,2])
        add([98,97,2,326,327])
        add([61,40,37,0,267,270,291,321,314,17,84,91], True)
        add([61,78,81,13,311,308,291])
        # Iris circles give the portrait a gaze, keeping each stroke short.
        add([469,470,471,472], True)
        add([474,475,476,477], True)

        # Capture a substantial dark beard from the photo; landmarks alone omit it.
        luminance = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)[:, :, 0]
        skin_samples = []
        for x, y in pts[[117, 346, 50, 280]]:
            x, y = int(x), int(y)
            patch = luminance[max(y-4, 0):min(y+5, h), max(x-4, 0):min(x+5, w)]
            if patch.size:
                skin_samples.append(float(np.median(patch)))
        face_height = pts[152, 1] - pts[10, 1]
        if skin_samples and face_height > 0:
            facial_mask = np.zeros((h, w), np.uint8)
            hull = cv2.convexHull(np.int32(pts[:468]))
            cv2.fillConvexPoly(facial_mask, hull, 255)
            lower_start = max(0, int(pts[2, 1] - 0.16 * face_height))
            facial_mask[:lower_start] = 0
            threshold = max(20, min(95, np.median(skin_samples) * 0.57))
            dark = np.uint8((luminance < threshold) & (facial_mask > 0)) * 255
            kernel = max(3, int(face_height / 55) | 1)
            dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((kernel, kernel), np.uint8))
            dark = np.uint8(cv2.GaussianBlur(dark, (kernel * 2 + 1, kernel * 2 + 1), 0) > 127) * 255
            beard_contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if beard_contours:
                contour = max(beard_contours, key=cv2.contourArea)
                _, by, bw, bh = cv2.boundingRect(contour)
                face_area = max(1, cv2.contourArea(hull))
                if (cv2.contourArea(contour) > face_area * 0.09
                        and by + bh > pts[152, 1] - face_height * 0.07
                        and bw > np.ptp(pts[:468, 0]) * 0.4):
                    beard = cv2.approxPolyDP(contour, face_height * 0.009, True).reshape(-1, 2)
                    features.append(np.vstack([beard, beard[0]]).astype(float))

        segmented = self.hair.segment(image).category_mask.numpy_view().copy()
        mask = np.uint8(segmented == 1) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        face_min, face_max = pts[:468].min(axis=0), pts[:468].max(axis=0)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:2]:
            if cv2.contourArea(contour) < mask.size * 0.002:
                continue
            curve = cv2.approxPolyDP(contour, 1.0, True).reshape(-1, 2).astype(float)
            curve *= [w / mask.shape[1], h / mask.shape[0]]
            center = curve.mean(axis=0)
            if not (face_min[0] - (face_max[0]-face_min[0]) < center[0] < face_max[0] + (face_max[0]-face_min[0])):
                continue
            features.append(np.vstack([curve, curve[0]]))
        if not contours:
            add([127,162,21,54,103,67,109,10,338,297,332,284,251,389,356])
        return features

    def generate_ai_text(self, bgr, api_key, report=print, provider="Gemini", subject_mode="single",
                         scope="Face only", report_usage=None, **options):
        from backend.generation.gemini import request_line_art
        from backend.generation.text_art import text_art_prompt, prepare_ai_art
        started = time.perf_counter()
        points = self.detect_face_points(bgr, subject_mode) if scope == "Face only" else []
        crop = head_crop(bgr, points)[0] if points and subject_mode == "single" else bgr.copy()
        prompt = text_art_prompt(subject_mode=subject_mode, face_count=len(points), scope=scope,
                                 **{k:v for k,v in options.items() if k in ("style","words","language","layout","detail")})
        usage = {}
        report(f"Sending the photo to {provider} to compose the finished text portrait...")
        artwork, seconds = request_line_art(crop, api_key, report, provider=provider,
                                            subject_mode=subject_mode, face_count=len(points), usage=usage,
                                            prompt_override=prompt)
        if usage and report_usage: report_usage(usage)
        return prepare_ai_art(bgr, artwork, report, provider=provider, subject_mode=subject_mode,
                              scope=scope, usage=usage, ai_seconds=seconds, prompt=prompt, started=started, **options)

    def generate_text(self, bgr, report=print, subject_mode="single", scope="Face only", **options):
        from backend.svg.text import generate_text
        if scope not in ("Face only", "Whole image"):
            raise ValueError("Choose Face only or Whole image.")
        metadata = {"subject_mode": subject_mode, "text_scope": scope, "background_removed": False}
        crop = bgr.copy()
        if scope == "Face only":
            report("Finding the visitor crop for text art...")
            points = self.detect_face_points(bgr, subject_mode)
            crop, offset = head_crop(bgr, points)
            image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB,
                                  data=np.ascontiguousarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)))
            mask = self.hair.segment(image).category_mask.numpy_view().copy()
            mask = cv2.resize(mask, (crop.shape[1], crop.shape[0]), interpolation=cv2.INTER_NEAREST)
            crop[mask == 0] = 255
            metadata.update(face_count=len(points), crop_offset=list(map(int, offset)), background_removed=True)
        return generate_text(bgr, crop, report, metadata=metadata, **options)

    def generate_dither(self, bgr, report=print, height_mm=110, subject_mode="single", reference=None):
        from experiments.generators.dithering import generate_dither
        started = time.perf_counter()
        report("Finding the visitor crop for dithering...")
        points = self.detect_face_points(bgr, subject_mode)
        crop, offset = head_crop(bgr, points)
        crop_image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB,
                                   data=np.ascontiguousarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)))
        segmentation = self.hair.segment(crop_image)
        mask = segmentation.category_mask.numpy_view().copy()
        mask = cv2.resize(mask, (crop.shape[1], crop.shape[0]), interpolation=cv2.INTER_NEAREST)
        crop[mask == 0] = 255  # Background is excluded from portrait marks.
        metadata = {"subject_mode": subject_mode, "face_count": len(points),
                    "crop_offset": list(map(int, offset)), "background_removed": True}
        if reference:
            from backend.plotter.metrics import source_digest
            metadata.update({"comparison_reference_svg": reference["svg"],
                             "comparison_reference_height_mm": reference["height_mm"],
                             "comparison_reference_width_mm": reference["width_mm"],
                             "comparison_exact_source": reference.get("source_sha256") == source_digest(bgr),
                             "comparison_same_settings": reference.get("settings") == plot_settings()})
        return generate_dither(bgr, crop, report, height_mm, started=started, metadata=metadata)

    def generate(self, bgr, report=print, height_mm=110, subject_mode="single"):
        started = time.perf_counter()
        report("Finding face and hair contours...")
        if subject_mode == "group":
            faces = self.detect_face_points(bgr, "group")
            features = []
            for face in faces:
                crop, offset = head_crop(bgr, [face])
                features.extend([curve + offset for curve in self.extract(crop)])
        else:
            features = self.extract(bgr)
        return self.finish(bgr, features, report, height_mm, started,
                           metadata={"subject_mode": subject_mode})

    def generate_ai(self, bgr, api_key, report=print, height_mm=110, provider="OpenAI",
                    subject_mode="single", report_usage=None):
        from backend.generation.gemini import request_line_art, trace_centerlines, IMAGE_MODEL, GEMINI_IMAGE_MODEL
        started = time.perf_counter()
        points = self.detect_face_points(bgr, subject_mode)
        # Group generation sees the whole photo even if a local face detection
        # was missed. Single-visitor generation retains its existing head crop.
        crop = bgr.copy() if subject_mode == "group" else head_crop(bgr, points)[0]
        report(f"Preparing {'group of ' + str(len(points)) if subject_mode == 'group' else 'the main centred visitor'}...")
        usage = {}
        line_art, api_seconds = request_line_art(crop, api_key, report, provider=provider,
                                                subject_mode=subject_mode, face_count=len(points), usage=usage)
        if usage and report_usage:
            report_usage(usage)
        OUTPUT.mkdir(exist_ok=True)
        draft = OUTPUT / f"ai-draft-{time.strftime('%Y%m%d-%H%M%S')}.png"
        cv2.imwrite(str(draft), line_art)
        draft.with_suffix(".json").write_text(json.dumps({
            "provider": provider, "ai_seconds": api_seconds, "cost_estimate": usage,
            "model": GEMINI_IMAGE_MODEL if provider == "Gemini" else IMAGE_MODEL
        }, indent=2), encoding="utf-8")
        report("Tracing the AI drawing into pen centerlines...")
        try:
            features = trace_centerlines(line_art, minimum_length=20 if subject_mode == "group" else 10,
                                         epsilon=2.4 if subject_mode == "group" else 1.1,
                                         maximum_curves=600 if subject_mode == "group" else 300)
        except ValueError as error:
            raise ValueError(f"{error} AI draft saved as {draft.name} in the portraits folder.") from error
        return self.finish(bgr, features, report, height_mm, started,
                           metadata={"mode": "ai", "provider": provider,
                                     "model": GEMINI_IMAGE_MODEL if provider == "Gemini" else IMAGE_MODEL,
                                     "ai_seconds": api_seconds, "cost_estimate": usage,
                                     "subject_mode": subject_mode, "face_count": len(points),
                                     "reference_scope": "full_photo" if subject_mode == "group" else "head_crop"}, ai_image=line_art,
                           minimum_height=50 if subject_mode == "group" else 80)

    def finish(self, bgr, features, report, height_mm, started,
               metadata=None, ai_image=None, minimum_height=0):
        requested_height_mm = height_mm
        OUTPUT.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1000000:06d}"
        base = OUTPUT / f"portrait-{stamp}"
        report("Joining contours into one continuous pen stroke...")
        route = continuous_route(features)
        # Landscape A4 matches the 8511's long X / short Y travel.
        svg = base.with_suffix(".svg")
        for _ in range(5):
            max_width = 170 * height_mm / 110 if (metadata or {}).get("subject_mode") == "group" else 170
            physical = fit_to_page(route, height_mm, maximum_width=max_width)
            svg.write_text(svg_text(physical), encoding="utf-8")
            report("Estimating physical drawing time...")
            estimate = estimate_svg(svg)
            if estimate["seconds"] <= LIMIT_SECONDS:
                break
            next_height = height_mm * max(0.65, min(0.9, LIMIT_SECONDS / estimate["seconds"] * 0.88))
            if height_mm <= minimum_height and estimate["seconds"] > LIMIT_SECONDS:
                raise ValueError("The AI drawing is too complex to fit the time budget at a useful portrait size. Your previous portrait is still available.")
            height_mm = max(minimum_height, next_height)
        if estimate["seconds"] > LIMIT_SECONDS:
            raise ValueError("Could not meet the time budget. No drawing was started.")
        if estimate["pen_lifts"] != 1:
            raise ValueError("The plotter did not interpret this as one continuous stroke. No drawing was started.")
        cv2.imwrite(str(base.with_suffix(".photo.png")), bgr)
        render_preview(physical, base.with_suffix(".png"))
        from backend.plotter.metrics import source_digest, append_metrics
        result = {"svg": str(svg), "photo": str(base.with_suffix(".photo.png")),
                  "preview": str(base.with_suffix(".png")), **estimate,
                  "height_mm": round(np.ptp(physical[:, 1]), 1),
                  "width_mm": round(np.ptp(physical[:, 0]), 1),
                  "vertices": len(route), "processing_seconds": round(time.perf_counter()-started, 2),
                  "settings": plot_settings(), "mode": "local", "drawing_style": "line_art",
                  "source_sha256": source_digest(bgr), "requested_height_mm": requested_height_mm,
                  "stroke_count": 1}
        if metadata:
            result.update(metadata)
        if ai_image is not None:
            ai_path = base.with_suffix(".ai.png")
            cv2.imwrite(str(ai_path), ai_image)
            result["ai_image"] = str(ai_path)
        base.with_suffix(".json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        (OUTPUT / "latest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        append_metrics(result)
        return result


def continuous_route(features, *, max_bridge=None):
    """Connect contours with an MST, then Euler-walk them with minimal local retracing.

    Curves retain their measured geometry; bridges and retraces are visible ink.
    Closed features are traversed once. Odd vertices are paired over existing edges.
    """
    coords, groups, edges = [], [], []
    for feature in features:
        feature = cv2.approxPolyDP(np.float32(feature).reshape(-1, 1, 2), 0.6, False).reshape(-1, 2)
        closed = np.linalg.norm(feature[0] - feature[-1]) < 1.0
        if closed:
            feature = feature[:-1]
        if len(feature) < 2:
            continue
        ids = list(range(len(coords), len(coords)+len(feature)))
        coords.extend(feature.tolist())
        groups.append(ids)
        edges.extend(zip(ids[:-1], ids[1:]))
        if closed:
            edges.append((ids[-1], ids[0]))
    points = np.asarray(coords, dtype=float)
    if not groups:
        raise ValueError("Not enough facial contours detected.")
    # Prim's minimum spanning tree between the independent facial features.
    joined = {0}
    newest = 0
    nearest = {}
    while len(joined) < len(groups):
        a = points[groups[newest]]
        for j in range(len(groups)):
            if j in joined:
                continue
            b = points[groups[j]]
            ds = ((a[:, None, :] - b[None, :, :]) ** 2).sum(axis=2)
            ai, bj = np.unravel_index(ds.argmin(), ds.shape)
            candidate = (ds[ai, bj], groups[newest][ai], groups[j][bj], j)
            if j not in nearest or candidate[0] < nearest[j][0]:
                nearest[j] = candidate
        best = min(nearest.values(), key=lambda item: item[0])
        if max_bridge is not None and best[0] > max_bridge ** 2:
            raise ValueError("The generated line has a gap too large to draw as one stroke.")
        edges.append((best[1], best[2]))
        joined.add(best[3])
        newest = best[3]
        del nearest[newest]
    adjacency = [[] for _ in coords]
    degree = [0] * len(coords)
    for a, b in edges:
        weight = float(np.linalg.norm(points[a]-points[b]))
        adjacency[a].append((b, weight))
        adjacency[b].append((a, weight))
        degree[a] += 1
        degree[b] += 1
    odds = {i for i, d in enumerate(degree) if d % 2}
    # Pair odd-degree nodes using shortest paths. This never adds a new long chord.
    while odds:
        start = min(odds)
        odds.remove(start)
        distances = {start: 0.0}
        prev = {}
        heap = [(0.0, start)]
        end = None
        while heap:
            dist, node = heapq.heappop(heap)
            if dist != distances[node]:
                continue
            if node in odds:
                end = node
                break
            for neighbor, weight in adjacency[node]:
                trial = dist + weight
                if trial < distances.get(neighbor, math.inf):
                    distances[neighbor] = trial
                    prev[neighbor] = node
                    heapq.heappush(heap, (trial, neighbor))
        if end is None:
            raise ValueError("Unable to connect portrait into a continuous stroke.")
        odds.remove(end)
        while end != start:
            previous = prev[end]
            edges.append((previous, end))
            end = previous
    walk_graph = [[] for _ in coords]
    for edge_id, (a, b) in enumerate(edges):
        walk_graph[a].append((b, edge_id))
        walk_graph[b].append((a, edge_id))
    used, stack, result = set(), [int(np.argmin(points[:, 1]))], []
    while stack:
        node = stack[-1]
        while walk_graph[node] and walk_graph[node][-1][1] in used:
            walk_graph[node].pop()
        if not walk_graph[node]:
            result.append(stack.pop())
        else:
            neighbor, edge_id = walk_graph[node].pop()
            used.add(edge_id)
            stack.append(neighbor)
    if len(used) != len(edges):
        raise ValueError("Portrait path is disconnected.")
    return points[result[::-1]]


def fit_to_page(route, height_mm, maximum_width=170):
    lo, hi = route.min(axis=0), route.max(axis=0)
    scale = min(height_mm / max(hi[1]-lo[1], 1), maximum_width / max(hi[0]-lo[0], 1))
    return (route - (lo+hi)/2) * scale + np.array([148.5, 105.0])


def svg_text(points):
    d = "M " + " L ".join(f"{x:.3f},{y:.3f}" for x, y in points)
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" '
            'viewBox="0 0 297 210"><title>Continuous visitor portrait</title>'
            f'<path d="{d}" fill="none" stroke="black" stroke-width="0.35" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg>')


def render_preview(points, filename):
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (1188, 840), "white")
    draw = ImageDraw.Draw(image)
    draw.line([tuple(p*4) for p in points], fill="#151515", width=2, joint="curve")
    image.save(filename)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", action="store_true")
    parser.add_argument("--photo")
    parser.add_argument("--estimate")
    parser.add_argument("--ai", choices=("Gemini", "OpenAI"))
    parser.add_argument("--key-stdin", action="store_true")
    parser.add_argument("--line-art", help="Convert an existing AI drawing; no API request")
    parser.add_argument("--subjects", choices=("single", "group"), default="single")
    args = parser.parse_args()
    if args.models:
        ensure_models()
    if args.photo:
        photo = cv2.imread(args.photo)
        if photo is None:
            raise SystemExit("Could not read photo")
        engine = PortraitEngine()
        if args.line_art:
            from backend.generation.gemini import trace_centerlines
            line_art = cv2.imread(args.line_art)
            if line_art is None:
                raise SystemExit("Could not read AI drawing")
            started = time.perf_counter()
            features = trace_centerlines(line_art)
            result = engine.finish(photo, features, print, 110, started,
                                   metadata={"mode": "ai", "provider": args.ai or "Imported",
                                             "imported_ai": True}, ai_image=line_art,
                                   minimum_height=80)
        elif args.ai:
            import sys
            from backend.generation.gemini import configured_key
            key = sys.stdin.readline().strip() if args.key_stdin else configured_key(args.ai)
            result = engine.generate_ai(photo, key, provider=args.ai, subject_mode=args.subjects)
        else:
            result = engine.generate(photo, subject_mode=args.subjects)
        print(json.dumps(result, indent=2))
    if args.estimate:
        print(json.dumps(estimate_svg(args.estimate), indent=2))
