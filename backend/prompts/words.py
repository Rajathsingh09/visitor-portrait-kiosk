"""Visitor inputs for the bold calligram recipe; no drawing or API side effects."""
import json
import re
import unicodedata

from backend.config.paths import resource
from backend.svg.text import LANGUAGES


def word_prompt(words, language="English"):
    if language not in LANGUAGES:
        raise ValueError("Choose English, Hindi, or Kannada for Word sketching.")
    words = unicodedata.normalize("NFC", " ".join(words.split()))
    if not 1 <= len(words) <= 20:
        raise ValueError("Enter 1 to 20 characters, including spaces, for the word portrait.")
    record = json.loads(resource("approved-word-portrait.json").read_text(encoding="utf-8"))
    template = record["prompt_template"]
    values = {"words_json": json.dumps(words, ensure_ascii=False), "language": language}
    # One pass keeps template-looking visitor text literal instead of expanding it.
    return re.sub(r"\{\{(words_json|language)\}\}", lambda match: values[match[1]], template)
