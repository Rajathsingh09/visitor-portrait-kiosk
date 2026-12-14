"""Historical Style Lab text treatments; the visitor uses the JSON style registry."""
import json
import unicodedata
from backend.svg.text import LANGUAGES, ASCII_RAMP

def text_art_prompt(style='word_portrait',words='',language='English',layout='Tone fill',detail='Standard',
                    scope='Face only',subject_mode='single',face_count=1):
    if style not in ('ascii','word_portrait') or language not in LANGUAGES:
        raise ValueError('Choose ASCII or Words and a supported language.')
    words=unicodedata.normalize('NFC',' '.join(words.split()))
    if style=='word_portrait' and not 1<=len(words)<=160:
        raise ValueError('Enter 1 to 160 characters for the AI word portrait.')
    if scope not in ('Face only','Whole image') or layout not in ('Tone fill','Follow contours'):
        raise ValueError('Choose a supported image area and word layout.')
    if detail not in ('Coarse','Standard','Fine'):
        raise ValueError('Choose Coarse, Standard or Fine detail.')
    letters=(f'Use only actual readable letters from this exact repeated phrase in {language}: {json.dumps(words,ensure_ascii=False)}. '
             'Preserve its spelling, script, ligatures and vowel marks. Do not invent extra words or pseudo-letters.'
             if style=='word_portrait' else f'Use only these ASCII symbols, one character per grid cell: {json.dumps(ASCII_RAMP)}.')
    subjects=(f'Include EVERY visible person in the photograph, in their original order. The local detector found {face_count}; '
              'that count is a guide, not a limit. Preserve each separate face.' if subject_mode=='group'
              else 'Depict only the main centred visitor, preserving their individual likeness.')
    if scope=='Whole image': subjects='Preserve all subjects and objects in the uploaded image, including any illustrated figures.'
    area=('Remove room objects and background. Show head, hair, beard and upper neck on plain white.' if scope=='Face only'
          else 'Recreate the uploaded picture, including its subjects, objects and background, entirely in lettering.')
    contour_words=style=='word_portrait' and layout=='Follow contours'
    arrangement=('Create a sparse word-contour portrait: the readable words themselves follow selected '
                 'observed contours of the outer head, hair silhouette, beard boundary, jaw, eyes, nose and lips. '
                 'Use short flowing word paths and only a few important directional curves in hair and beard. '
                 'Leave most of the forehead, cheeks, hair interior and beard interior white. '
                 'Do not draw independent contour lines or put lettering over a normal line drawing.' if contour_words
                 else 'Reconstruct recognisable eyes, nose, mouth, hair and beard using letter density and spacing throughout the portrait.')
    density=('Use one black pen with a constant fine stroke width. Use generous word spacing and '
             'large, easily readable lettering, with a consistent size wherever possible. '
             'Prioritise recognisable facial proportions and open white space. '
             'Do not fill shadows with text, pack letters into dark areas, form a word cloud, '
             'or tile the face with a regular text grid. Leave a contour incomplete rather than '
             'shrinking or overlapping words to fit it.' if contour_words else
             'Use one black pen with a constant fine stroke width. Keep lettering size consistent. '
             'Dark areas are densely packed letters; light areas have wider gaps and fewer letters.')
    lettering_detail=('Use fewer repetitions and only the contours needed for likeness. Every word must '
                      'remain readable at the final printed size; never use tiny text to recover shading.'
                      if contour_words else
                      {'Coarse':'Use large, easily readable lettering and fewer repetitions. Keep the composition simple.',
                       'Standard':'Use medium-size readable lettering, balancing facial detail and clear word shapes.',
                       'Fine':'Use more, smaller letters for facial detail, while keeping them readable; do not shrink into specks.'}[detail])
    if contour_words and detail == 'Coarse':
        lettering_detail += (' Make the individual letters approximately one and a half times the '
                             'usual size within the same head silhouette. Use fewer repetitions '
                             'and greater spacing. Keep complete words readable and allow gaps '
                             'in facial contours instead of shrinking the letters.')
    return '\n'.join([
        'Create the FINISHED black-on-white text-art portrait from the reference image. AI must compose the lettering itself, not just prepare an underdrawing.',
        subjects,area,letters,arrangement,
        density,
        'All visible ink must belong to actual characters. No filled black silhouettes, grayscale shading, hatching, stippling, normal face outlines, captions, logos or border.',
        'Keep letter strokes clean and separated enough to trace into pen paths. Tiny unreadable text is undesirable. Facial likeness, especially hair and beard, matters.',
        lettering_detail,
        'Separate pen lifts between letters are allowed. There is no requirement for one continuous stroke or a two-minute drawing limit.'
    ])

