"""Backend-only JSON recipes. No network, secrets, or user-supplied file paths."""
import json
import hashlib
from backend.config.paths import resource


def read_json(relative):
    return json.loads(resource('backend/prompts/' + relative).read_text(encoding='utf-8'))


def style_ids():
    return tuple(read_json('catalog.json')['styles'])


def style_record(style):
    if style not in style_ids():
        raise ValueError('Choose a supported sketch style.')
    return read_json('styles/' + style + '.json')


def tone_guide_prompt():
    return read_json('tone-guide.json')['instructions']


def desktop_one_line_prompt(subject_mode=None, face_count=1):
    instructions = style_record('continuous')['desktop_instructions']
    if subject_mode is None:
        return instructions
    subjects = read_json('subjects.json')
    key = 'desktop_group_suffix' if subject_mode == 'group' else 'single_suffix'
    return instructions + subjects[key].replace('{{face_count}}', str(face_count))


def static_prompt(style, subject_mode='single'):
    if subject_mode not in ('single', 'group'):
        raise ValueError('Choose a single or group portrait.')
    record = style_record(style)
    if record['generation_pipeline'] == 'ai_guide_then_local_pattern':
        return tone_guide_prompt()
    common, subjects = read_json('common.json'), read_json('subjects.json')
    prompt = ''.join(common[key] for key in record['common_parts']) + record['instructions']
    if subject_mode == 'single' and record.get('single_suffix'):
        prompt += subjects[record['single_suffix']]
    if subject_mode == 'group' and record.get('group_context'):
        prompt = subjects['group'] + '\n\n' + prompt
    expected = record.get(subject_mode.replace('single', 'solo') + '_prompt_sha256')
    if record.get('locked') and expected and hashlib.sha256(prompt.encode()).hexdigest() != expected:
        raise ValueError(f'The locked {style} prompt differs from its recorded version.')
    return prompt
