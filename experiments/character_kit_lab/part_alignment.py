"""Fit head, torso and lower clothing to observed reference geometry.

Nominal attachment coordinates describe the desired pose, not what the image
model actually drew. Measure both images before cropping and compositing them.
"""
import io
import math

from PIL import Image

from .models import PartFit


MEASUREMENTS = {
    'head': ('anchor = bottom center of the neck where it joins the collar; '
             'axis_end = top center of the hair/headwear; span_start/span_end = '
             'viewer-left/right outer hair/head silhouette at its widest level. '
             'Include hair and headwear consistently in both images.'),
    'suit': ('anchor = center of the neck opening at the top of the collar; '
             'axis_end = center of the bottom hem of the TORSO garment, including '
             'a tunic/apron extending below the belt. Do NOT substitute the belt '
             'or anatomical waist for that hem. span_start/span_end = viewer-left/'
             'right shoulder sleeve attachment points, excluding sleeves. '
             'Use the same garment boundaries in both images.'),
    'legs_pair': ('anchor = midpoint between the bottoms of both shoe soles; '
                  'axis_end = center of the upper VISIBLE trouser/skirt edge '
                  'immediately below the overlying torso garment hem; '
                  'span_start/span_end = viewer-left/right edges of the lower '
                  'trouser/skirt hem, just above the ankles. Ignore duplicated '
                  'torso fabric, sash and belt in the isolated legs layer. '
                  'Do not use the top of the entire isolated image as a hip.'),
}


def fit_part(raw, measurement, canvas):
    from .pipeline import png_bytes
    measurement = PartFit.model_validate(measurement).model_dump()
    audit = {'measurement': measurement, 'applied': False}

    def reject(detail):
        return raw, audit, [{'severity': 'error', 'detail': detail}]

    if not measurement['comparable']:
        return reject('Chưa đo được tỷ lệ bộ phận để ráp: ' + measurement['reason'])

    def pixels(geometry):
        return {key: tuple(point[i] * (canvas[i] - 1) for i in (0, 1))
                for key, point in geometry.items()}

    reference, generated = (pixels(measurement[key]) for key in ('reference', 'generated'))
    lengths = [math.dist(g['anchor'], g['axis_end']) for g in (reference, generated)]
    widths = [math.dist(g['span_start'], g['span_end']) for g in (reference, generated)]
    if min(*lengths, *widths) < 4:
        return reject('Không đo được chiều dài/bề rộng bộ phận hợp lệ.')
    scale = lengths[0] / lengths[1]
    source, target = generated['anchor'], reference['anchor']
    audit.update(scale=scale, measured_anchor=list(source), target_anchor=list(target),
                 span_ratio=widths[1] * scale / widths[0])
    if not .5 <= scale <= 2 or math.dist(source, target) > max(canvas) * .3:
        return reject('Bộ phận lệch tỷ lệ/vị trí quá lớn để tự căn; cần tạo lại.')

    issues = []
    if not .8 <= audit['span_ratio'] <= 1.2:
        issues.append({'severity': 'error', 'detail':
                       'Chiều dài và bề rộng bộ phận sai tỷ lệ so với dáng chuẩn; '
                       'co giãn đồng đều không sửa được, cần tạo lại.'})
    transformed_end = tuple(target[i] + scale * (generated['axis_end'][i] - source[i])
                            for i in (0, 1))
    if math.dist(transformed_end, reference['axis_end']) > max(8, lengths[0] * .12):
        issues.append({'severity': 'error', 'detail':
                       'Hướng bộ phận không khớp dáng tham chiếu; cần tạo lại.'})

    with Image.open(io.BytesIO(raw)) as opened:
        image = opened.convert('RGBA')
        bbox = image.getchannel('A').point(lambda value: 255 if value >= 128 else 0).getbbox()
        if bbox is None:
            return reject('Bộ phận không có vùng ảnh đủ rõ để căn.')
        bounds = [target[i % 2] + scale * (bbox[i] - source[i % 2]) for i in range(4)]
        if bounds[0] < 0 or bounds[1] < 0 or bounds[2] > canvas[0] or bounds[3] > canvas[1]:
            return reject('Căn bộ phận sẽ cắt cụt hình ở mép canvas; cần tạo lại.')
        inverse = (1 / scale, 0, source[0] - target[0] / scale,
                   0, 1 / scale, source[1] - target[1] / scale)
        aligned = image.convert('RGBa').transform(
            tuple(canvas), Image.Transform.AFFINE, inverse, Image.Resampling.BICUBIC,
            fillcolor=(0, 0, 0, 0)).convert('RGBA')
    audit['applied'] = True
    return png_bytes(aligned), audit, issues


def align_generated_part(service, label, raw, role, reference_path, canvas, output):
    from image_asset_generator import validate_png
    from .pipeline import write_bytes
    from .part_storage import work_dir
    validate_png(raw, transparent=True, expected_size=canvas)
    candidate = work_dir(output) / 'part_candidates' / (label + '.png')
    write_bytes(candidate, raw)
    prompt = (
        'Measure the SAME body part in TWO images on equal-sized canvases. '
        'Image 1 is the complete reference pose; image 2 is a generated isolated '
        'part that MAY have the WRONG position and scale. Measure actual drawn '
        'geometry in EACH image independently, never the requested coordinates. '
        'Return normalized [x,y] points from the full image top-left. Ignore '
        'faint stray pixels. Do not use the entire layer alpha bounding box. '
        'Use comparable=false if corresponding boundaries cannot be located '
        'reliably, or the clothing/anatomy differs. Do not invent measurements. '
        'SLOT: ' + role + '. ' + MEASUREMENTS[role]
        + ' Return SCHEMA JSON only.')
    measurement = service.vision('part_fit_' + label, prompt, [reference_path, candidate], PartFit)
    return fit_part(raw, measurement, canvas)
