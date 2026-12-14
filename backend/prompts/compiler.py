"""One prompt composer shared by the kiosk and Style Lab."""
from backend.svg.text import DEFAULT_WORDS, LANGUAGES, clean_words
from .registry import desktop_one_line_prompt, read_json, style_ids, static_prompt, style_record, tone_guide_prompt
from .text_art import text_art_prompt
from .words import word_prompt

_catalog = read_json('catalog.json')
AI_TONE_GUIDE_PROMPT = tone_guide_prompt()
PROMPT_REVISION = _catalog['default_revision']
PROMPT_REVISIONS = _catalog['style_revisions']
GEMINI_SEEDS = _catalog['seeds']


def text_options(data):
    language = data.get('language', 'English')
    if language not in LANGUAGES:
        raise ValueError('Choose English, Hindi, or Kannada for Word sketching.')
    if data.get('word_size', 'Standard') not in ('Standard', 'Large'):
        raise ValueError('Choose Standard or Large lettering for Word sketching.')
    words, tokens = clean_words(data.get('words', DEFAULT_WORDS[language]), language)
    if len(words) > 20:
        raise ValueError('Enter up to 20 characters, including spaces, for Word sketching.')
    return language, words, tokens


def enhancement_prompt(style, data):
    language, words, _ = text_options(data)
    common = read_json('common.json')
    intro = common['enhancement_intro']
    if style == 'words':
        detail = 'Coarse' if data.get('word_size') == 'Large' else 'Standard'
        instructions = text_art_prompt(words=words, language=language, layout='Follow contours', detail=detail)
        return intro + common['enhancement_words'] + instructions
    if style == 'continuous':
        return intro + desktop_one_line_prompt('single')
    record = style_record(style)
    base = common['portrait_base'] if record.get('enhancement_uses_portrait_base') else ''
    return intro + base + record['enhancement_instructions']


def comparison_prompts(data):
    language, words, _ = text_options(data)
    mode = data.get('subject_mode', 'single')
    if mode not in ('single', 'group'):
        raise ValueError('Choose a single or group portrait.')
    prompts = {style: static_prompt(style, mode) for style in style_ids() if style != 'words'}
    prompt = word_prompt(words, language)
    if mode == 'group':
        prompt = style_record('words')['subject_prompts']['group'] + '\n\n' + prompt
    prompts['words'] = prompt
    return prompts
