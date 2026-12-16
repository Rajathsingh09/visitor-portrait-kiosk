"""Gemini/OpenAI image clients and pen-centerline tracing for the desktop app.

Nothing is uploaded on import, startup, or ordinary local generation. An AI capture
or explicit AI regeneration uploads the captured head crop and drawing instructions.
"""
import base64
import os
import time

import cv2
import numpy as np
import requests
from backend.prompts.registry import desktop_one_line_prompt

IMAGE_MODEL = "gpt-image-2"
GEMINI_IMAGE_MODEL = "gemini-3.1-flash-image"
GEMINI_API_ORIGIN = "https://generativelanguage.googleapis.com"
EDIT_URL = "https://api.openai.com/v1/images/edits"
USD_INR_REFERENCE = 92.5699  # RBI/FBIL, 30 November 2026; estimates, before taxes.

GEMINI_ERRORS = {
    "gemini_billing": "Gemini billing needs attention. Ask the kiosk operator to check credits, billing, or the project’s spend limit.",
    "gemini_quota": "Gemini has reached a usage limit. Ask the kiosk operator to check quota or try again later.",
    "gemini_access": "Gemini access needs attention. Ask the kiosk operator to check the API key and project access.",
    "gemini_timeout": "Gemini took too long to respond. Try again in a moment.",
    "gemini_unavailable": "The kiosk could not reach Gemini or the service is temporarily unavailable. Try again in a moment.",
    "gemini_no_image": "Gemini returned no image the kiosk could use. Try again or use a different photo.",
    "gemini_request": "Gemini could not process this request. Ask the kiosk operator for help.",
}


class GeminiRequestError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(GEMINI_ERRORS[code])


def gemini_http_error(response):
    try:
        error = response.json().get("error", {})
        diagnostic = str(error).casefold()
    except (ValueError, AttributeError):
        diagnostic = ""
    status = response.status_code
    if status == 402 or any(marker in diagnostic for marker in (
        "billing_disabled", "billing_not_active", "billing_not_enabled", "billing is not enabled", "enable billing",
        "set up billing", "prepay", "insufficient credits", "credits exhausted", "insufficient funds", "spend cap", "spend limit",
        "billing account is inactive", "billing account is disabled", "no billing account",
        "billing account is suspended", "payment required",
    )):
        return GeminiRequestError("gemini_billing")
    if status == 429:
        return GeminiRequestError("gemini_quota")
    if status in (401, 403) or any(marker in diagnostic for marker in ("api_key_invalid", "api key not valid", "api key expired")):
        return GeminiRequestError("gemini_access")
    if status >= 500:
        return GeminiRequestError("gemini_unavailable")
    return GeminiRequestError("gemini_request")


def estimate_gemini_cost(usage):
    """Gemini 3.1 Flash Image 1K standard rates checked 30 November 2026."""
    details = usage.get("candidatesTokensDetails", []) or []
    image_tokens = sum(int(item.get("tokenCount", 0)) for item in details
                       if item.get("modality") == "IMAGE") or 1120
    text_tokens = sum(int(item.get("tokenCount", 0)) for item in details
                      if item.get("modality") == "TEXT")
    if not text_tokens:
        text_tokens = max(0, int(usage.get("candidatesTokenCount", 0)) - image_tokens)
    text_tokens += int(usage.get("thoughtsTokenCount", 0))
    prompt_tokens = int(usage.get("promptTokenCount", 0))
    usd = (prompt_tokens * 0.50 + text_tokens * 3.00 + image_tokens * 60.00) / 1_000_000
    return {"estimated_usd": round(usd, 6), "estimated_inr": round(usd * USD_INR_REFERENCE, 3),
            "input_tokens": prompt_tokens, "text_thinking_output_tokens": text_tokens,
            "image_output_tokens": image_tokens, "usd_inr": USD_INR_REFERENCE,
            "rates_checked": "2026-11-30", "before_tax": True}


def subject_prompt(subject_mode, face_count):
    mode = 'group' if subject_mode == 'group' else 'single'
    return desktop_one_line_prompt(mode, face_count)


def drawing_prompt():
    prompt = desktop_one_line_prompt()
    if not prompt:
        raise ValueError("The desktop One line drawing instructions are empty.")
    return prompt


def configured_key(provider="OpenAI"):
    names = ("GEMINI_API_KEY", "GOOGLE_API_KEY") if provider == "Gemini" else ("OPENAI_API_KEY",)
    value = next((os.environ.get(name, "").strip() for name in names if os.environ.get(name, "").strip()), "")
    if value:
        return value
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as registry:
                for name in names:
                    try:
                        value = winreg.QueryValueEx(registry, name)[0].strip()
                        if value:
                            return value
                    except OSError:
                        continue
        except OSError:
            pass
    return ""


def request_line_art(bgr, api_key, report=print, provider="OpenAI", subject_mode="single", face_count=1, usage=None, prompt_override=None, reference_bgr=None, seed=None):
    if not api_key.strip():
        raise ValueError(f"Enter a {provider} API key in the app's private API key field first.")
    if provider == "Gemini":
        return request_gemini_line_art(bgr, api_key, report, subject_mode, face_count, usage, prompt_override=prompt_override, reference_bgr=reference_bgr, seed=seed)
    if provider != "OpenAI":
        raise ValueError("Unknown AI provider; no photo was uploaded.")
    prompt = prompt_override or subject_prompt(subject_mode, face_count)
    ok, photo = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise ValueError("Could not encode the portrait photo.")
    report("Sending the reference photo to OpenAI for finished text artwork..." if prompt_override
           else "Sending the selected head crop to OpenAI for a likeness-focused line drawing...")
    started = time.perf_counter()
    # One request, no automatic retries or automatic model changes.
    try:
        response = requests.post(
            EDIT_URL,
            headers={"Authorization": "Bearer " + api_key.strip()},
            data={"model": IMAGE_MODEL, "prompt": prompt, "size": "1024x1024",
                  "quality": "medium", "output_format": "png", "n": "1"},
            files={"image": ("visitor.jpg", photo.tobytes(), "image/jpeg")},
            timeout=(15, 180), allow_redirects=False)
    except requests.Timeout as error:
        raise ValueError("OpenAI took too long to respond. No drawing was started.") from error
    except requests.RequestException as error:
        raise ValueError("Could not reach OpenAI. Check the internet connection. No drawing was started.") from error
    if response.status_code != 200:
        try:
            detail = response.json().get("error", {}).get("message", "Request failed")
        except (ValueError, AttributeError):
            detail = "Request failed"
        detail = str(detail).replace(api_key.strip(), "[key]")[:400]
        raise ValueError(f"OpenAI returned HTTP {response.status_code}: {detail}")
    try:
        payload = response.json()
        raw = base64.b64decode(payload["data"][0]["b64_json"], validate=True)
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
    except (ValueError, KeyError, TypeError, IndexError) as error:
        raise ValueError("OpenAI did not return a usable line-art image.") from error
    if image is None:
        raise ValueError("OpenAI returned an unreadable line-art image.")
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    elif image.shape[2] == 4:
        alpha = image[:, :, 3:4].astype(float) / 255
        image = np.uint8(image[:, :, :3] * alpha + 255 * (1-alpha))
    return image, round(time.perf_counter()-started, 2)


def request_gemini_line_art(bgr, api_key, report=print, subject_mode="single", face_count=1, usage=None,
                            prompt_override=None, reference_bgr=None, *, framing_context=None, seed=None,
                            on_dispatch=None):
    prompt = prompt_override or subject_prompt(subject_mode, face_count)
    # Preserve small glyphs and dither marks losslessly in an offline sketch input.
    extension = '.png' if reference_bgr is not None else '.jpg'
    ok, photo = cv2.imencode(extension, bgr, [] if extension=='.png' else [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise ValueError("Could not encode the portrait photo.")
    report("Sending the reference photo to Gemini for finished text artwork..." if prompt_override else
           "Sending the full group photograph to Gemini for a continuous contour portrait..."
           if subject_mode == "group" else "Sending the selected head crop to Gemini for a continuous contour portrait...")
    started = time.perf_counter()
    endpoint = f"{GEMINI_API_ORIGIN}/v1beta/models/{GEMINI_IMAGE_MODEL}:generateContent"
    parts = [
        {"text": "Image 1 is the offline sketch to enhance. Image 2 is the original photo for identity only."
                  if reference_bgr is not None else
                  "Create the finished artwork from this photograph, following all supplied drawing instructions."
                  if prompt_override else "Create the continuous contour portrait of this person following the drawing instructions."},
        {"inlineData": {"mimeType": "image/png" if reference_bgr is not None else "image/jpeg", "data": base64.b64encode(photo).decode("ascii")}}
    ]
    if reference_bgr is not None:
        ok, reference = cv2.imencode('.jpg', reference_bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            raise ValueError('Could not encode the identity reference photo.')
        parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(reference).decode('ascii')}})
    instructions = [{"text": prompt}]
    if framing_context:
        instructions.append({"text": framing_context})
    body = {
        "systemInstruction": {"parts": instructions},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"responseModalities": ["TEXT", "IMAGE"],
                             "imageConfig": {"aspectRatio": "1:1", "imageSize": "1K"}}
    }
    if seed is not None:
        # Best-effort repeatability per Gemini's GenerationConfig; not a guarantee of identical images.
        body["generationConfig"]["seed"] = int(seed)
    if on_dispatch is not None:
        on_dispatch(time.time_ns() // 1_000_000)
    try:
        response = requests.post(endpoint, headers={"x-goog-api-key": api_key.strip()},
                                 json=body, timeout=(15, 180), allow_redirects=False)
    except requests.Timeout as error:
        raise GeminiRequestError("gemini_timeout") from error
    except requests.RequestException as error:
        raise GeminiRequestError("gemini_unavailable") from error
    if response.status_code != 200:
        raise gemini_http_error(response)
    try:
        payload = response.json()
        for candidate in payload.get("candidates", []):
            for part in candidate.get("content", {}).get("parts", []):
                inline = part.get("inlineData", part.get("inline_data", {}))
                if inline.get("data") and not part.get("thought", False):
                    raw = base64.b64decode(inline["data"], validate=True)
                    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
                    if image is not None:
                        if usage is not None:
                            usage.update(estimate_gemini_cost(payload.get("usageMetadata", {})))
                        return image, round(time.perf_counter()-started, 2)
    except (ValueError, TypeError, AttributeError) as error:
        raise GeminiRequestError("gemini_no_image") from error
    raise GeminiRequestError("gemini_no_image")


def trace_centerlines(bgr, minimum_length=10, maximum_curves=300, epsilon=1.1):
    """Thin raster ink into centerlines, then walk every branch and isolated loop.

    Outline tracing would draw both edges of thick strokes. Thinning avoids that.
    Short specks are discarded before the continuous-route stage adds bridges.
    """
    h, w = bgr.shape[:2]
    scale = min(1, 1024 / max(h, w))
    if scale < 1:
        bgr = cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    ink = np.uint8(gray < 180) * 255
    density = np.count_nonzero(ink) / ink.size
    if density > 0.12:
        raise ValueError("The AI image contains too much shading or filled ink for a fast line portrait. Keep the local version or try a sparser image.")
    if np.count_nonzero(ink) < 40:
        raise ValueError("The AI image has too few usable strokes.")
    skeleton = cv2.ximgproc.thinning(ink)
    yy, xx = np.where(skeleton > 0)
    pixels = set(zip(xx.tolist(), yy.tolist()))
    graph = {}
    for x, y in pixels:
        neighbors = []
        for dx, dy in ((-1,-1), (0,-1), (1,-1), (-1,0), (1,0), (-1,1), (0,1), (1,1)):
            neighbor = (x+dx, y+dy)
            if neighbor not in pixels:
                continue
            # A diagonal beside an orthogonal edge makes false triangular branches.
            if dx and dy and ((x+dx, y) in pixels or (x, y+dy) in pixels):
                continue
            neighbors.append(neighbor)
        graph[(x, y)] = neighbors
    used = set()
    raw_curves = []

    def edge(a, b):
        return (a, b) if a < b else (b, a)

    def walk(start, following):
        path = [start]
        previous, node = start, following
        used.add(edge(previous, node))
        while True:
            path.append(node)
            if len(graph[node]) != 2:
                break
            candidates = [candidate for candidate in graph[node]
                          if candidate != previous and edge(node, candidate) not in used]
            if not candidates:
                break
            previous, node = node, candidates[0]
            used.add(edge(previous, node))
        return np.array(path, dtype=np.float32)

    for node in sorted(graph):
        if len(graph[node]) == 2:
            continue
        for neighbor in graph[node]:
            if edge(node, neighbor) not in used:
                raw_curves.append(walk(node, neighbor))
    # The remaining edges belong to loops without junctions or endpoints.
    for node in sorted(graph):
        for neighbor in graph[node]:
            if edge(node, neighbor) not in used:
                raw_curves.append(walk(node, neighbor))

    curves = []
    for curve in raw_curves:
        if len(curve) < 2:
            continue
        length = float(np.linalg.norm(np.diff(curve, axis=0), axis=1).sum())
        if length < minimum_length:
            continue
        simplified = cv2.approxPolyDP(curve.reshape(-1, 1, 2), epsilon, False).reshape(-1, 2)
        if len(simplified) >= 2:
            curves.append((length, simplified.astype(float)))
    curves.sort(key=lambda item: item[0], reverse=True)
    if not curves:
        raise ValueError("No usable centerline curves were found in the AI drawing.")
    # A resource guard, not a proxy for plot time: the final route is simulated.
    # Branching contours can create many short curves while still plotting quickly.
    if len(curves) > maximum_curves:
        raise ValueError("The AI drawing is too detailed for this fast continuous portrait mode. Keep the local version or use a sparser image.")
    return [curve for _, curve in curves]
