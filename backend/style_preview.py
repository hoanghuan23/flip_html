"""Generate and validate static artwork for Style Studio, without a video renderer."""
import hashlib
import json
from pathlib import Path

from image_asset_generator import ImageAssetGenerator, atomic_write, validate_png

SIZE = [1920, 1080]


def design_fingerprint(design):
    # Naming and video capability confirmation do not redraw a static sample.
    content = {key: value for key, value in design.items() if key not in ('name', 'capabilities')}
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate_preview(output, design):
    output = Path(output)
    data = (output / 'preview_style.png').read_bytes()
    validate_png(data, expected_size=SIZE)
    report = json.loads((output / 'preview.check.json').read_text(encoding='utf-8'))
    if (report.get('kind') != 'image'
            or report.get('sha256') != hashlib.sha256(data).hexdigest()
            or report.get('design') != design_fingerprint(design)):
        raise ValueError('Ảnh mẫu hoặc thiết kế đã thay đổi sau khi kiểm tra. Hãy tạo lại ảnh mẫu.')


def generate_preview(output, design, references, emit):
    output = Path(output)
    visual = {key: design[key] for key in
              ('description', 'background', 'palette', 'visual', 'composition', 'positive', 'negative')}
    prompt = ('Create ONE complete static illustration demonstrating the supplied graphic style. '
              'This is a finished sample artwork, with a full composition and background. '
              'Faithfully match the reference artwork\'s linework, shapes, palette, shading, '
              'textures and level of detail, interpreted through the style specification. '
              'Draw the sample subjects described below. No animation, storyboard panels, '
              'player controls, UI chrome, captions, watermarks or style labels. '
              'Generate new artwork; never return an uploaded reference image unchanged.\n'
              'STYLE:\n' + json.dumps(visual, ensure_ascii=False)
              + '\nSAMPLE CONTENT:\n' + design['sample_scene'])
    prompts = output / 'prompts'
    prompts.mkdir(parents=True, exist_ok=True)
    (prompts / 'preview.txt').write_text(prompt, encoding='utf-8')
    emit(stage='images')
    image, _ = ImageAssetGenerator(output / 'images', usage_stage='style').generate(
        prompt, transparent=False, requested_size=SIZE, reference_images=references,
        reference_instructions=('The attached images are graphic STYLE references. Match their visual '
                                'treatment. Subjects, poses and scenery follow SAMPLE CONTENT; '
                                'do not treat the references as mandatory character identities.'))
    emit(stage='checking')
    data = image.read_bytes()
    validate_png(data, expected_size=SIZE)
    atomic_write(output / 'preview_style.png', data)
    report = {'kind': 'image', 'sha256': hashlib.sha256(data).hexdigest(),
              'design': design_fingerprint(design)}
    atomic_write(output / 'preview.check.json', json.dumps(report).encode())
    validate_preview(output, design)
