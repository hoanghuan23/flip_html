"""Character reference images and presets for images generated within one job."""
import hashlib
import json
from pathlib import Path
import re

from character_presets import is_template_character, load_character_presets, normalize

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
    return {'presets': presets, 'files': files}


def pose_asset(asset, pose):
    """Apply the preset selected for this pose without changing the shared design."""
    for variant in asset.get('poses', []):
        if variant['description'] == pose and variant.get('preset_id'):
            return {**asset, 'preset_id': variant['preset_id']}
    return asset


def phase_has_template_character(script, phase):
    return any(is_template_character(a) for a in phase_assets(script, phase))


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
        self.generated = {}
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

    def preset_id(self, asset, pose):
        presets = self.snapshot.get('presets', {}).get('presets', {})
        explicit = asset.get('preset_id') or (pose if pose in presets else None)
        if explicit:
            if explicit not in presets:
                raise ValueError(f'Preset nhân vật không tồn tại: {explicit}')
            return explicit
        text = normalize(pose + ' ' + asset.get('description', ''))
        for words, key in [('khoc buon cry sad', 'front_cry'), ('suy nghi think confused', 'front_think'),
                           ('hao hung excited', 'front_excited'), ('cuoi laugh', 'front_laught')]:
            if any(re.search(r'\b' + word + r'\b', text) for word in words.split()):
                return key
        return self.snapshot.get('presets', {}).get('default_preset')

    def references(self, subject, asset=None):
        if not self.enabled:
            return []
        asset = asset or {'description': subject}
        preset = self.snapshot['presets']['presets'][self.preset_id(asset, subject)]
        return [local_file(self.root, preset['parts'][slot]) for slot in PARTS]

    def assembly_prompt(self, asset, pose):
        if not is_template_character(asset):
            return ''
        preset_id = self.preset_id(asset, pose)
        config = self.snapshot['presets']
        character = config['character']
        description = config['presets'][preset_id]['description']
        return ('\nAssemble one complete character from the attached head, suit, left arm, '
                'right arm and legs. Preserve their design and expression. '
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

    def prepare(self, script, generator, on_progress, *, preview_only=False):
        if not self.enabled:
            return
        from image_motion_ai import image_specs, asset_prompt, legacy_asset_prompt
        specs = [a for a in image_specs(script) if a['category'] == 'character']
        total = sum(1 if preview_only else len({self.image_key(a, pose)
                    for pose in [a['base_pose'], *(p['description'] for p in a['poses'])]}) for a in specs)
        completed = 0
        if total:
            on_progress('images', 0, total)
        for asset in specs:
            identity_reference = []
            generated = {}
            poses = ([asset['base_pose']] if preview_only else
                     dict.fromkeys([asset['base_pose'], *(p['description'] for p in asset['poses'])]))
            for pose in poses:
                key = self.image_key(asset, pose)
                if key not in generated:
                    selected = pose_asset(asset, pose)
                    refs = self.references(pose, selected) if is_template_character(selected) else identity_reference
                    prompt = asset_prompt(script, selected, pose, self.context) + reference_prompt(refs, self.output)
                    prompt += self.assembly_prompt(selected, pose)
                    path, _ = generator.generate(prompt, transparent=True,
                                                 requested_size=[asset['width'], asset['height']], reference_images=refs,
                                                 legacy_prompts=[legacy_asset_prompt(script, selected, pose, self.context)
                                                                 + reference_prompt(refs, self.output)
                                                                 + self.assembly_prompt(selected, pose)])
                    generated[key] = (path, hashlib.sha256(path.read_bytes()).hexdigest())
                    identity_reference = identity_reference or [path]
                    completed += 1
                    on_progress('images', completed, total)
                self.generated[(asset['id'], pose)] = generated[key]

    def phase_references(self, script, phase, *, fallback_to_base=False):
        from image_motion_ai import image_specs
        ids = {a['id'] for a in phase_assets(script, phase)}
        refs = []
        for asset in image_specs(script):
            if asset['id'] not in ids:
                continue
            pose = asset['base_pose']
            for scene in script['phases']:
                morphs = sorted((action for action in scene['actions']
                                 if action['type'] == 'morph' and action['target'] == asset['id']
                                 and action['to'].get('pose')), key=lambda action: action['end'])
                if morphs:
                    pose = morphs[-1]['to']['pose']
                if scene is phase or scene['id'] == phase['id']:
                    break
            generated = self.generated.get((asset['id'], pose))
            if generated is None and fallback_to_base:
                generated = self.generated.get((asset['id'], asset['base_pose']))
            if generated:
                reference, digest = generated
                if not reference.is_file() or hashlib.sha256(reference.read_bytes()).hexdigest() != digest:
                    raise ValueError('Ảnh nhân vật của tác vụ đã thay đổi hoặc bị thiếu.')
                refs.append(reference)
        return refs[:4]
