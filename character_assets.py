"""Character reference images and presets for images generated within one job."""
import hashlib
import json
from pathlib import Path
import re

from character_presets import is_template_character, load_character_presets

PARTS = ('head', 'suit', 'arm_L', 'arm_R', 'legs_pair')
ASSET_ROOT = Path(__file__).resolve().parent / 'skills/templates/character_rig'


def local_file(root, relative):
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise ValueError('Đường dẫn nhân vật phải tương đối với thư viện.')
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Đường dẫn nhân vật nằm ngoài thư viện.')
    return path


def catalog_snapshot():
    presets = load_character_presets()
    files = {}
    for preset in presets['presets'].values():
        for slot in PARTS:
            relative = preset['parts'][slot]
            path = local_file(ASSET_ROOT, relative)
            files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    for kit in presets.get('kits', {}).values():
        for values in kit['parts'].values():
            for relative in values if isinstance(values, list) else [values]:
                path = local_file(ASSET_ROOT, relative)
                files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return {'presets': presets, 'files': files}


def pose_asset(asset, pose):
    """Apply the preset selected for this pose without changing the shared design."""
    for variant in asset.get('poses', []):
        if variant['description'] == pose and variant.get('preset_id'):
            return {**asset, 'preset_id': variant['preset_id']}
    return asset


def phase_assets(script, phase):
    text = json.dumps(phase, ensure_ascii=False)
    return [a for a in script['assets'] if a.get('category') == 'character'
            and any(re.search(r'(?<!\w)' + re.escape(str(a[k])) + r'(?!\w)', text, re.I)
                    for k in ('id', 'name') if a.get(k))]


def reference_prompt(paths, output):
    if not paths:
        return ''
    return ('\nATTACHED CHARACTER/STORYBOARD REFERENCES (in attachment order):\n'
            + json.dumps([{'file': p.resolve().relative_to(Path(output).resolve()).as_posix(),
                           'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths]))


class CharacterAssets:
    def __init__(self, context, output):
        self.context = context or {}
        self.enabled = bool(self.context.get('preset', {}).get('character_policy', {}).get('use_template_references'))
        self.output = Path(output).resolve()
        self.root = self.output / 'assets/characters'
        self.snapshot = self.context.get('character_library') or (catalog_snapshot() if self.enabled else {})
        if self.enabled:
            for relative, expected in self.snapshot['files'].items():
                target = local_file(self.root, relative)
                if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == expected:
                    continue
                raw = local_file(ASSET_ROOT, relative).read_bytes()
                if hashlib.sha256(raw).hexdigest() != expected:
                    raise ValueError('Ảnh bộ phận đã thay đổi sau khi tạo tác vụ. Hãy tạo lại đồ họa.')
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)

    def preset_id(self, asset):
        """Use the planner's selection; old scripts without one use the catalog default."""
        presets = self.snapshot.get('presets', {}).get('presets', {})
        selected = asset.get('preset_id') or self.snapshot.get('presets', {}).get('default_preset')
        if selected not in presets:
            raise ValueError(f'Preset nhân vật không tồn tại: {selected}')
        return selected

    def references(self, asset):
        if not self.enabled:
            return []
        preset = self.snapshot['presets']['presets'][self.preset_id(asset)]
        return [local_file(self.root, preset['parts'][slot]) for slot in PARTS]

    def assembly_prompt(self, asset):
        if not is_template_character(asset):
            return ''
        preset_id = self.preset_id(asset)
        config = self.snapshot['presets']
        character = config['character']
        description = config['presets'][preset_id]['description']
        return ('\nAssemble one complete character from the attached head, suit, left arm, '
                'right arm and legs. These parts establish identity, costume, proportions '
                'and view; draw the requested action pose even when the leg reference is '
                'a neutral standing pose. Preserve the supplied face design and expression '
                'unless the requested pose explicitly changes it. '
                f"Character {character['name']}: {character['description']} "
                f'Use preset {preset_id}: {description}')

    def image_key(self, asset, pose):
        """Explicit presets identify reusable artwork; prose identifies legacy poses."""
        if self.enabled and is_template_character(asset):
            variant = next((p for p in asset.get('poses', []) if p['description'] == pose), None)
            preset_id = (variant.get('preset_id') if variant is not None else
                         asset.get('preset_id') if pose == asset['base_pose'] else None)
            if preset_id:
                return (asset['id'], 'preset', preset_id)
        # An unspecified preset must not inherit the base pose's artwork.
        return (asset['id'], 'pose', pose)
