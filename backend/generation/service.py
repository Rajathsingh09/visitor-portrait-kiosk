"""One image request with private provenance; the returned artwork is never edited."""
import hashlib
from .gemini import GEMINI_IMAGE_MODEL, GeminiRequestError, configured_key, request_gemini_line_art
from backend.prompts.compiler import comparison_prompts, GEMINI_SEEDS, PROMPT_REVISION, PROMPT_REVISIONS
from backend.prompts.registry import read_json, style_record

DIRECT_GEMINI = 'direct_gemini'
LEGACY_PATTERN_GUIDE = 'ai_guide_then_local_pattern'


def generate_image(photo, style, *, words='', language='English', subject_mode='single',
                   subject_count=None, api_key=None, report=lambda _: None, on_dispatch=None):
    key = api_key or configured_key('Gemini')
    if not key:
        raise GeminiRequestError("gemini_access")
    options = {'subject_mode': subject_mode}
    if words:
        options.update(words=words, language=language)
    if style == 'words' and not words.strip():
        raise ValueError('Enter 1 to 20 characters for Word sketching.')
    record = style_record(style)
    revision = record.get('version', record.get('prompt_template_revision', PROMPT_REVISIONS.get(style, PROMPT_REVISION)))
    if record.get('generation_pipeline') == LEGACY_PATTERN_GUIDE:
        if subject_mode not in ('single', 'group'):
            raise ValueError('Choose a single or group portrait.')
        recipe = read_json('kiosk-patterns.json')
        framing = recipe['group' if subject_mode == 'group' else 'solo']
        if subject_mode == 'group' and subject_count:
            framing += f' The visitor reports {subject_count} people; verify against the photograph.'
        prompt = '\n\n'.join((recipe['introduction'], framing, recipe['styles'][style]))
        revision = recipe['version']
    else:
        prompt = comparison_prompts(options)[style]
        if subject_mode == 'group' and style not in ('continuous', 'contour', 'hatching', 'words'):
            framing = f'The visitor reports {subject_count} people. ' if subject_count else ''
            prompt += ('\nThis is a group portrait. All instructions about a single person now apply to every '
                       'person in the photo. ' + framing + 'Include everyone in the original arrangement, '
                       'including faces at the edges and behind others. Keep every head and hair silhouette '
                       "inside the frame and use white around the complete group. Preserve each person's likeness.")
    usage = {}
    seed = record.get('seed', GEMINI_SEEDS.get(style))
    image, seconds = request_gemini_line_art(photo, key, report, prompt_override=prompt,
                                            usage=usage, seed=seed, on_dispatch=on_dispatch)
    return image, {
        'style_id': style, 'subject_mode': subject_mode, 'seconds': seconds,
        'model': GEMINI_IMAGE_MODEL, 'seed': seed,
        'prompt_version': revision,
        'prompt': prompt, 'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(),
        'source_sha256': hashlib.sha256(photo.tobytes()).hexdigest(), 'cost_estimate': usage,
        'generation_pipeline': DIRECT_GEMINI,
    }
