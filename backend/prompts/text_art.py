"""Compile the desktop and Style Lab lettering options from the JSON recipe."""
import json
import unicodedata

from backend.svg.text import ASCII_RAMP, LANGUAGES
from .registry import read_json


def text_art_prompt(style='word_portrait', words='', language='English', layout='Tone fill',
                    detail='Standard', scope='Face only', subject_mode='single', face_count=1):
    if style not in ('ascii', 'word_portrait') or language not in LANGUAGES:
        raise ValueError('Choose ASCII or Words and a supported language.')
    words = unicodedata.normalize('NFC', ' '.join(words.split()))
    if style == 'word_portrait' and not 1 <= len(words) <= 160:
        raise ValueError('Enter 1 to 160 characters for the AI word portrait.')
    if scope not in ('Face only', 'Whole image') or layout not in ('Tone fill', 'Follow contours'):
        raise ValueError('Choose a supported image area and word layout.')
    if detail not in ('Coarse', 'Standard', 'Fine'):
        raise ValueError('Choose Coarse, Standard or Fine detail.')

    recipe = read_json('text-art.json')
    if scope == 'Whole image':
        subject = recipe['subjects']['whole_image']
    else:
        subject = recipe['subjects']['group' if subject_mode == 'group' else 'single']
        subject = subject.replace('{{face_count}}', str(face_count))

    letters = recipe['letters'][style]
    if style == 'word_portrait':
        letters = letters.replace('{{language}}', language).replace('{{words_json}}', json.dumps(words, ensure_ascii=False))
        lettering = recipe['layouts'][layout]
    else:
        letters = letters.replace('{{ascii_ramp}}', json.dumps(ASCII_RAMP))
        lettering = recipe['layouts']['Tone fill']

    return '\n'.join((recipe['introduction'], subject, recipe['areas'][scope], letters,
                     lettering['arrangement'], lettering['density'], recipe['ink_rules'], recipe['legibility'],
                     lettering['details'][detail], recipe['finish']))
