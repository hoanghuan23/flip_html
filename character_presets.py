"""Shared character-template identity and preset descriptions."""

import json
from pathlib import Path
import re
import unicodedata


CONFIG = Path(__file__).resolve().parent / 'config/character_presets.json'


def load_character_presets():
    return json.loads(CONFIG.read_text(encoding='utf-8'))


def normalize(value):
    value = unicodedata.normalize('NFKD', str(value).lower()).replace('đ', 'd')
    return ' '.join(re.findall(r'[a-z0-9]+', ''.join(c for c in value if not unicodedata.combining(c))))


def is_template_character(asset, config=None):
    if asset.get('category') != 'character':
        return False
    character = (config or load_character_presets())['character']
    declared = asset.get('template_id')
    if declared is not None:
        return declared == character['id']
    text = normalize(' '.join(str(asset.get(key, '')) for key in ('id', 'name', 'description')))
    return any(re.search(r'\b' + re.escape(normalize(label)) + r'\b', text)
               for label in (character['id'], character['name']) if normalize(label))
