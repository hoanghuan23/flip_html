"""Review the actual animation PNG assets, grouped by phase, without a scene render."""
import json

from asset_review import MANIFEST, load_review_images, phase_images
from image_asset_generator import atomic_write
from .output_paths import output_id


def load_stills(output, *, complete=False):
    from png_assets import image_specs
    from .local_preview_edits import phase_edits
    script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
    images = load_review_images(output, script, complete=complete)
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
                           'url': f"/api/graphics/{output_id(output) or output.name}/previews/{info['sha256']}.png"})
        rows.append({**phase, 'assets': assets,
                     'complete': all(a['id'] in images for a in phase['assets'])})
    return rows


def build_stills(script, output, context, on_progress):
    from png_assets import PNGAssetLibrary, image_specs, normalize_assets
    script = normalize_assets(script, context)
    from character_composition import prepare_composition
    script = prepare_composition(script, output)
    (output / 'kich_ban.json').write_text(json.dumps(script, ensure_ascii=False), encoding='utf-8')
    rows = []

    def asset_ready(metadata):
        rows[:] = [r for r in rows if r['id'] != metadata['id']]
        rows.append({key: metadata[key] for key in ('id', 'pose', 'file', 'sha256', 'size', 'recipe')})
        atomic_write(output / MANIFEST, json.dumps(
            {'version': 1, 'assets': rows}, ensure_ascii=False, indent=2).encode('utf-8'))
        on_progress('stills', len(rows), total)

    total = sum(1 + len(asset['poses']) for asset in image_specs(script))
    # Prepare the same library used after confirmation, without HTML, animation or TTS.
    on_progress('stills', 0, total)
    PNGAssetLibrary(script, output, style_context=context).prepare(on_asset=asset_ready)
