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
from image_asset_generator import atomic_write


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
    additions = [row for row in bundled['styles'] if row.get('bundle_revision') or row.get('builtin_pack')]
    with catalog_lock():
        current = models.load_style_config()
        changed = False
        for version, retired in ((2, REMOVED_V2_STYLES), (3, {'desktop-stickman-studio'})):
            if not current.get('version', 1) < version <= bundled.get('version', 1):
                continue
            retired = retired.difference(row['id'] for row in current['styles'] if row.get('user_created'))
            current['styles'] = [row for row in current['styles'] if row['id'] not in retired]
            if current['default_style'] in retired:
                current['default_style'] = bundled['default_style']
            for category in current['categories']:
                category['allowed_styles'] = [identifier for identifier in category['allowed_styles']
                                              if identifier not in retired]
                if not category['allowed_styles']:
                    category['allowed_styles'] = [current['default_style']]
            current['version'] = version
            changed = True
        known = {row['id']: row for row in current['styles']}
        style_ids = set()
        for style in additions:
            identifier = style['id']
            entry = known.get(identifier)
            target = STYLES_ROOT / identifier
            source = root / 'styles' / identifier
            if not (source / 'style.json').is_file():
                continue
            unrelated = (not entry and target.exists()
                         and (not (target / 'style.json').is_file()
                              or (target / 'style.json').read_bytes() != (source / 'style.json').read_bytes()))
            if (unrelated or target.is_symlink()
                    or (entry and (entry.get('user_created')
                                   or entry['style_path'] != style['style_path']
                                   or entry['skill_path'] != style['skill_path']
                                   or entry.get('builtin_pack') != style.get('builtin_pack')))):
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
            elif entry.get('bundle_revision', 0) < style.get('bundle_revision', 0):
                updates = json.loads((source / 'style.json').read_text(encoding='utf-8'))
                preset_path = target / 'style.json'
                preset = json.loads(preset_path.read_text(encoding='utf-8'))
                # Publish missing documents before declaring them, and keep any
                # user-approved revisions to existing fields and prose.
                for group in ('references', 'examples'):
                    for filename in updates.get(group, []):
                        path = target / group / filename
                        if not path.exists():
                            path.parent.mkdir(parents=True, exist_ok=True)
                            atomic_write(path, (source / group / filename).read_bytes())
                    if group in updates:
                        preset[group] = list(dict.fromkeys(preset.get(group, []) + updates[group]))
                for field in ('capabilities', 'phase_topics', 'input_rules', 'planning_rules', 'assets_rules', 'review_rules'):
                    if field in updates:
                        preset.setdefault(field, updates[field])
                write_json(preset_path, preset)
                entry.update(bundle_revision=style['bundle_revision'], revision=entry.get('revision', 1) + 1)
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
