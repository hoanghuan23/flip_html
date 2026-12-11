"""Fit measured arm geometry to the reference without stretching individual axes.

Vision supplies observed joints, not requested joints. Pixel transforms are local,
uniform, and recorded; uncertain or disproportionate anatomy still needs review.
"""
import io
import math

from PIL import Image

from . import prompts
from .models import ArmFit


def fit_arm(raw, measurement, target_shoulder, canvas):
    """Return full-canvas PNG, audit metadata and technical issues."""
    from .pipeline import png_bytes
    measurement = ArmFit.model_validate(measurement).model_dump()
    audit = {'measurement': measurement, 'applied': False}
    issues = []
    if not measurement['comparable']:
        issues.append({'severity': 'warning', 'detail':
                       'Chưa tự căn tỷ lệ tay: ' + measurement['reason']})
        return raw, audit, issues

    def points(geometry):
        return {key: tuple(geometry[key][i] * (canvas[i] - 1) for i in (0, 1))
                for key in ('shoulder', 'elbow', 'wrist')}

    reference, generated = (points(measurement[key]) for key in ('reference', 'generated'))

    def bones(points):
        return [math.dist(points['shoulder'], points['elbow']),
                math.dist(points['elbow'], points['wrist'])]

    reference_bones, generated_bones = bones(reference), bones(generated)
    if min(*reference_bones, *generated_bones) < 4 or min(
            measurement[key]['palm_width'] * canvas[0] for key in ('reference', 'generated')) < 2:
        issues.append({'severity': 'error', 'detail': 'Không đo được chiều dài tay/bề rộng bàn tay hợp lệ.'})
        return raw, audit, issues

    scale = sum(reference_bones) / sum(generated_bones)
    shoulder = generated['shoulder']
    target = tuple(target_shoulder[i] * (canvas[i] - 1) for i in (0, 1))
    audit.update(scale=scale, measured_shoulder=list(shoulder), target_shoulder=list(target))
    if not .5 <= scale <= 2 or math.dist(shoulder, target) > max(canvas) * .25:
        issues.append({'severity': 'error', 'detail':
                       'Tay lệch tỷ lệ/vị trí quá lớn để tự căn an toàn; cần tạo lại bộ phận.'})
        return raw, audit, issues

    bone_ratios = [generated_bones[i] * scale / reference_bones[i] for i in (0, 1)]
    palm_ratio = measurement['generated']['palm_width'] * scale / measurement['reference']['palm_width']
    audit.update(bone_ratios=bone_ratios, palm_ratio=palm_ratio)
    if any(not .8 <= ratio <= 1.2 for ratio in bone_ratios) or not .75 <= palm_ratio <= 1.25:
        issues.append({'severity': 'error', 'detail':
                       'Tỷ lệ bắp tay/cẳng tay/bàn tay không đồng nhất với ảnh chuẩn; '
                       'co giãn đồng đều không sửa được, cần tạo lại bộ phận.'})

    with Image.open(io.BytesIO(raw)) as source:
        image = source.convert('RGBA')
        bbox = image.getchannel('A').point(lambda value: 255 if value >= 128 else 0).getbbox()
        if bbox is None:
            issues.append({'severity': 'error', 'detail': 'Lớp tay không có vùng ảnh đủ rõ để căn.'})
            return raw, audit, issues
        bounds = [target[i % 2] + scale * (bbox[i] - shoulder[i % 2]) for i in range(4)]
        if bounds[0] < 0 or bounds[1] < 0 or bounds[2] > canvas[0] or bounds[3] > canvas[1]:
            issues.append({'severity': 'error', 'detail':
                           'Căn tay sẽ cắt cụt hình ở mép canvas; cần tạo lại bộ phận.'})
            return raw, audit, issues
        # PIL uses the inverse mapping: destination -> original source coordinates.
        inverse = (1 / scale, 0, shoulder[0] - target[0] / scale,
                   0, 1 / scale, shoulder[1] - target[1] / scale)
        aligned = image.convert('RGBa').transform(
            tuple(canvas), Image.Transform.AFFINE, inverse, Image.Resampling.BICUBIC,
            fillcolor=(0, 0, 0, 0)).convert('RGBA')
    audit['applied'] = True
    return png_bytes(aligned), audit, issues


def align_generated_arm(service, label, raw, role, reference_path, landmarks, canvas, output):
    """One cached vision measurement per generated arm; no image regeneration."""
    from .pipeline import write_bytes
    from .part_storage import work_dir
    from image_asset_generator import validate_png
    validate_png(raw, transparent=True, expected_size=canvas)
    candidate = work_dir(output) / 'arm_candidates' / (label + '.png')
    write_bytes(candidate, raw)
    prompt = (prompts.ARM_FIT + '\nMEASURE ONLY: ' + role
              + '\nVIEW: ' + landmarks.get('view', 'front')
              + '. L/R means anatomical character side. Viewer left/right is reversed '
              'only in front view. In profile measure the requested near/far arm; '
              'if hidden and not reliably measurable, use comparable=false.')
    measurement = service.vision('arm_fit_' + label, prompt,
                                 [reference_path, candidate], ArmFit)
    return fit_arm(raw, measurement, landmarks['shoulder_' + role[-1]], canvas)
