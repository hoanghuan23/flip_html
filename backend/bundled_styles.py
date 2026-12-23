"""Update built-in styles in an existing Docker catalog volume."""
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile

from render_style import STYLES_ROOT
from . import models
from .style_studio import catalog_lock, write_json


REMOVED_V2_STYLES = frozenset({
    'art-svg', 'nguoi-que', 'flat-vector-science-cosmos',
    'editorial-halftone-relief', 'geopolitics-chokepoint',
    'machine-cutaway-3d', '3d-globe-network',
})


def seed_bundled_styles():
    location = os.getenv('VIDEO_STYLE_PACK_ROOT')
    if not location:
        return
    root = Path(location)
    bundled = json.loads((root / 'style_config.json').read_text(encoding='utf-8'))
    additions = [row for row in bundled['styles'] if row.get('builtin_pack') == 'explainer']
    with catalog_lock():
        current = models.load_style_config()
        changed = False
        if current.get('version', 1) < 2 <= bundled.get('version', 1):
            current['styles'] = [row for row in current['styles'] if row['id'] not in REMOVED_V2_STYLES]
            if current['default_style'] in REMOVED_V2_STYLES:
                current['default_style'] = bundled['default_style']
            for category in current['categories']:
                category['allowed_styles'] = [identifier for identifier in category['allowed_styles']
                                              if identifier not in REMOVED_V2_STYLES]
                if not category['allowed_styles']:
                    category['allowed_styles'] = [current['default_style']]
            current['version'] = 2
            changed = True
        known = {row['id']: row for row in current['styles']}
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
