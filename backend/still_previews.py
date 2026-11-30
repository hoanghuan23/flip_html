"""Review the actual animation PNG assets, grouped by phase, without a scene render."""
import json

from asset_review import MANIFEST, load_review_images, phase_images
from image_asset_generator import atomic_write


def load_stills(output, *, complete=False):
    from image_motion_ai import image_specs
    script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
    images = load_review_images(output, script, complete=complete)
    phases = phase_images(script, image_specs(script))
    rows = []
    for phase in phases:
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
        rows.append({**phase, 'assets': assets,
                     'complete': all(a['id'] in images for a in phase['assets'])})
    return rows


def build_stills(script, output, context, on_progress):
    from image_motion_ai import Renderer, image_specs
    rows = []

    def asset_ready(metadata):
        rows.append({key: metadata[key] for key in ('id', 'pose', 'file', 'sha256', 'size')})
        atomic_write(output / MANIFEST, json.dumps(
            {'version': 1, 'assets': rows}, ensure_ascii=False, indent=2).encode('utf-8'))
        on_progress('stills', len(rows), total)

    total = sum(1 + len(asset['poses']) for asset in image_specs(script))
    # Prepare the same library used after confirmation, without HTML, animation or TTS.
    on_progress('stills', 0, total)
    Renderer(script, output, None, None, style_context=context).prepare(on_asset=asset_ready)
