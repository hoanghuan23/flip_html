"""Review the actual animation PNG assets, grouped by phase, without a scene render."""
import json

from asset_review import load_review_images, phase_images, review_specs
from .output_paths import output_id


def load_stills(output, *, complete=False):
    from .local_preview_edits import phase_edits
    script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
    specs = review_specs(output, script)
    images = load_review_images(output, script, complete=complete, specs=specs)
    phases = phase_images(script, specs)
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
    from png_assets import PNGAssetLibrary, normalize_assets
    from style_capabilities import require_screenplay
    require_screenplay(script, context)
    script = normalize_assets(script, context)
    if any(p.get('character_media') for p in script['phases']):
        from character_composition import prepare_composition
        script = prepare_composition(script, output)
    (output / 'kich_ban.json').write_text(json.dumps(script, ensure_ascii=False), encoding='utf-8')
    ready = set()

    def asset_ready(metadata):
        ready.add(metadata['id'])
        on_progress('stills', len(ready), total)

    total = sum(1 + len(asset['poses']) for asset in review_specs(output, script))
    # Prepare the same library used after confirmation, without HTML, animation or TTS.
    on_progress('stills', 0, total)
    PNGAssetLibrary(script, output, style_context=context).prepare(on_asset=asset_ready)
