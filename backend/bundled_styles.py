"""Seed new built-in styles into an existing Docker catalog volume."""
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile

from render_style import STYLES_ROOT
from . import models
from .style_studio import catalog_lock, write_json


def seed_bundled_styles():
    location = os.getenv('VIDEO_STYLE_PACK_ROOT')
    if not location:
        return
    root = Path(location)
    bundled = json.loads((root / 'style_config.json').read_text(encoding='utf-8'))
    additions = [row for row in bundled['styles'] if row.get('builtin_pack') == 'explainer']
    with catalog_lock():
        current = models.load_style_config()
        known = {row['id']: row for row in current['styles']}
        changed = False
        style_ids = set()
        for style in additions:
            identifier = style['id']
            entry = known.get(identifier)
            target = STYLES_ROOT / identifier
            source = root / 'styles' / identifier
            unrelated = not entry and target.exists() and (
                not (target / 'style.json').is_file() or
                (target / 'style.json').read_bytes() != (source / 'style.json').read_bytes())
            if unrelated or target.is_symlink() or (entry and entry.get('builtin_pack') != style['builtin_pack']):
                logging.getLogger(__name__).warning('Giữ phong cách đã có với ID %s.', identifier)
                continue
            if not target.exists():
                with tempfile.TemporaryDirectory(prefix='.bundle-', dir=STYLES_ROOT) as directory:
                    stage = Path(directory) / 'style'
                    shutil.copytree(source, stage)
                    stage.replace(target)
            if not entry:
                current['styles'].append(style)
                changed = True
            style_ids.add(identifier)
        bundled_categories = {category['id']: category['allowed_styles'] for category in bundled['categories']}
        for category in current['categories']:
            for identifier in bundled_categories.get(category['id'], []):
                if identifier in style_ids and identifier not in category['allowed_styles']:
                    category['allowed_styles'].append(identifier)
                    changed = True
        if changed:
            write_json(models.STYLE_CONFIG_PATH, current)
