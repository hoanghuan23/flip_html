"""Review the actual animation PNG assets, grouped by phase, without a scene render."""
import json

from asset_review import MANIFEST, load_review_images, phase_images
from image_asset_generator import atomic_write


def load_stills(output, *, complete=False):
    from png_assets import image_specs
    from .local_preview_edits import phase_edits
    script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
    images = load_review_images(output, script, complete=complete)
    from character_rigs import load_rigs
    rigs = load_rigs(output)
    part_names={'head':'Đầu','torso':'Thân','pelvis':'Hông','upper_arm':'Cánh tay',
                'forearm':'Cẳng tay','hand':'Bàn tay','thigh':'Đùi','shin':'Cẳng chân','foot':'Bàn chân'}
    def part_label(name):
        side=' trái' if name.endswith('_L') else ' phải' if name.endswith('_R') else ''
        return part_names.get(name[:-2] if side else name,name)+side
    phases = phase_images(script, image_specs(script))
    rows = []
    metadata_path = output / 'assets.meta.json'
    revision = json.loads(metadata_path.read_text(encoding='utf-8')).get('fingerprint') if metadata_path.exists() else ''
    for index, phase in enumerate(phases, 1):
        edits = phase_edits(output, index, revision)
        excluded = set(edits.get('excludedAssets', []))
        included = set(edits['includedImageIds']) if 'includedImageIds' in edits else None
        phase = {**phase, 'assets': [asset for asset in phase['assets']
                                   if asset['assetId'] not in excluded and asset['id'] not in excluded
                                   and (included is None or asset['id'] in included)]}
        assets = []
        seen = set()
        for asset in phase['assets']:
            if asset['id'] not in images:
                continue
            identity = (asset['assetId'], asset['pose'])
            if identity in seen:
                continue
            seen.add(identity)
            _, info = images[asset['id']]
            assets.append({**asset, 'width': info['size'][0], 'height': info['size'][1],
                           'sha256': info['sha256'],
                           'url': f"/api/graphics/{output.name}/previews/{info['sha256']}.png"})
            rig = next((r for r in rigs.values() if r['preview']['id'] == asset['id']), None)
            if rig:
                assets[-1]['parts'] = [
                    {'id': part['id'], 'name': ' + '.join(part_label(m) for m in part.get('members',[name])),
                     'url': f"/api/graphics/{output.name}/previews/{part['sha256']}.png"}
                    for name, part in rig['parts'].items()]
        rows.append({**phase, 'assets': assets,
                     'complete': all(a['id'] in images for a in phase['assets'])})
    return rows


def build_stills(script, output, context, on_progress):
    from png_assets import PNGAssetLibrary, image_specs, normalize_assets
    script = normalize_assets(script, context)
    (output / 'kich_ban.json').write_text(json.dumps(script, ensure_ascii=False), encoding='utf-8')
    rows = []

    def asset_ready(metadata):
        rows.append({key: metadata[key] for key in ('id', 'pose', 'file', 'sha256', 'size')})
        atomic_write(output / MANIFEST, json.dumps(
            {'version': 2 if any(a.get('animation_mode') == 'rigged_png' for a in script['assets']) else 1,
             'assets': rows}, ensure_ascii=False, indent=2).encode('utf-8'))
        on_progress('stills', len(rows), total)

    from character_rigs import rig_image_count
    total = sum(rig_image_count(script,asset,metadata=True) if asset.get('animation_mode') == 'rigged_png'
                else 1 + len(asset['poses']) for asset in image_specs(script))
    # Prepare the same library used after confirmation, without HTML, animation or TTS.
    on_progress('stills', 0, total)
    PNGAssetLibrary(script, output, style_context=context).prepare(on_asset=asset_ready)
