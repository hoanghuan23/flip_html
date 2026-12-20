"""Read transparent sheet gutters before cutting frames from an AI-authored grid."""
from statistics import median
import unicodedata

from PIL import Image, ImageChops


def _bands(values, *, bridge=None):
    # Ignore isolated alpha noise and bridge small gaps within one silhouette.
    spans = []
    start = None
    for index, value in enumerate([*values, 0]):
        if value >= 2 and start is None:
            start = index
        elif value < 2 and start is not None:
            gap = max(2, len(values) // 50) if bridge is None else bridge
            if spans and start - spans[-1][1] <= gap:
                spans[-1] = (spans[-1][0], index)
            else:
                spans.append((start, index))
            start = None
    return [(start, end) for start, end in spans if end - start >= len(values) / 40]


def _clear_cuts(values, cells):
    return all(max(values[max(0, round(len(values) * i / cells) - 2):
                          round(len(values) * i / cells) + 3], default=0) < 2
               for i in range(1, cells))


def _recover_edges(values, cells):
    """Fit one common column/row pitch inside oversized outer margins.

    Do not recenter each silhouette: doing that would erase authored movement.
    Only accept a complete, regularly spaced lattice with clear gutters.
    """
    if _clear_cuts(values, cells):
        return [round(len(values) * i / cells) for i in range(cells + 1)]
    spans = _bands(values, bridge=max(2, len(values) // 500))
    if len(spans) != cells or cells < 2:
        return None
    centres = [(start + end) / 2 for start, end in spans]
    pitch = median(right - left for left, right in zip(centres, centres[1:]))
    origin = median(centre - i * pitch for i, centre in enumerate(centres))
    if any(abs(centre - (origin + i * pitch)) > pitch * .1 for i, centre in enumerate(centres)):
        return None
    edges = [max(0, min(len(values), round(origin + (i - .5) * pitch))) for i in range(cells + 1)]
    if max(values[:edges[0]], default=0) >= 2 or max(values[edges[-1]:], default=0) >= 2:
        return None
    for i, (start, end) in enumerate(spans):
        if start <= edges[i] + 2 or end >= edges[i + 1] - 2:
            return None
    if any(max(values[max(0, edge - 2):edge + 3], default=0) >= 2 for edge in edges[1:-1]):
        return None
    return edges


def slice_motion_sheet(sheet, count, columns, rows, canvas, *, loop):
    """Keep the requested count, sampling extra authored phases at equal intervals.

    Correctly authored sheets are cropped verbatim. Only infer another layout
    when the planned boundaries cut visible artwork and clear uniform gutters
    identify the alternative. Every repaired crop uses the same scale/offset.
    """
    alpha = sheet.getchannel('A').point(lambda value: 255 if value >= 128 else 0)
    x_values = list(alpha.resize((sheet.width, 1), Image.Resampling.BOX).tobytes())
    y_values = list(alpha.resize((1, sheet.height), Image.Resampling.BOX).tobytes())
    detected_columns, detected_rows = columns, rows
    x_edges = [round(sheet.width * i / columns) for i in range(columns + 1)]
    y_edges = [round(sheet.height * i / rows) for i in range(rows + 1)]
    recovered = False
    def occupancy(xs, ys):
        return [bool(alpha.crop((left, top, right, bottom)).getbbox())
                for top, bottom in zip(ys, ys[1:])
                for left, right in zip(xs, xs[1:])]

    expected = [True] * count + [False] * (columns * rows - count)
    if not (_clear_cuts(x_values, columns) and _clear_cuts(y_values, rows)
            and occupancy(x_edges, y_edges) == expected):
        x_bands, y_bands = _bands(x_values), _bands(y_values)
        detected_columns, detected_rows = len(x_bands), len(y_bands)
        valid = (detected_columns > 0 and detected_rows > 0
                 and count <= detected_columns * detected_rows <= 12
                 and _clear_cuts(x_values, detected_columns) and _clear_cuts(y_values, detected_rows))
        for spans, length in ((x_bands, sheet.width), (y_bands, sheet.height)):
            valid = valid and all(start >= length * i / len(spans)
                                  and end <= length * (i + 1) / len(spans)
                                  for i, (start, end) in enumerate(spans))
        if valid:
            candidate_x = [round(sheet.width * i / detected_columns) for i in range(detected_columns + 1)]
            candidate_y = [round(sheet.height * i / detected_rows) for i in range(detected_rows + 1)]
            valid = all(occupancy(candidate_x, candidate_y))
        if not valid:
            # Some models keep the planned lattice but centre tightly packed
            # columns in the sheet. Projection bands with the old wide gap
            # bridge incorrectly merge these otherwise separate silhouettes.
            detected_columns, detected_rows = columns, rows
            x_edges = _recover_edges(x_values, columns)
            y_edges = _recover_edges(y_values, rows)
            if x_edges is None or y_edges is None:
                raise ValueError('Sprite sheet không theo đúng lưới và chưa xác định được các ô riêng biệt. '
                                 'Bấm Tạo để chạy tiếp; chỉ cần tạo lại ảnh nếu không thể tách các ô an toàn.')
            recovered = True
        else:
            x_edges = [round(sheet.width * i / detected_columns) for i in range(detected_columns + 1)]
            y_edges = [round(sheet.height * i / detected_rows) for i in range(detected_rows + 1)]
    actual = detected_columns * detected_rows
    changed = (detected_columns, detected_rows) != (columns, rows)
    indices = ([i * actual // count if loop else round(i * (actual - 1) / (count - 1))
                for i in range(count)] if changed else list(range(count)))
    images = []
    # One scale for the entire lattice, including minor rounding differences.
    cell_width, cell_height = ((x_edges[-1] - x_edges[0]) / detected_columns,
                              (y_edges[-1] - y_edges[0]) / detected_rows)
    scale = min(canvas[0] / cell_width, canvas[1] / cell_height)
    source_rects = []
    for index in indices:
        col, row = index % detected_columns, index // detected_columns
        box = (x_edges[col], y_edges[row], x_edges[col + 1], y_edges[row + 1])
        source_rects.append(list(box))
        image = sheet.crop(box)
        if image.size != tuple(canvas):
            size = (round(image.width * scale), round(image.height * scale))
            resized = image.resize(size, Image.Resampling.LANCZOS)
            image = Image.new('RGBA', canvas)
            image.alpha_composite(resized, ((canvas[0] - size[0]) // 2, canvas[1] - size[1]))
        images.append(image)
    if recovered:
        # Never silently accept missing/extra poses in a recovered planned grid.
        if occupancy(x_edges, y_edges) != expected:
            raise ValueError('Sprite sheet có ô thiếu hoặc ô thừa; không thể khôi phục đúng thứ tự khung.')
    if any(not image.getchannel('A').point(lambda value: 255 if value >= 128 else 0).getbbox()
           for image in images):
        raise ValueError('Sprite sheet có khung nhân vật trống sau khi tách ảnh.')
    return images, {'columns': detected_columns, 'rows': detected_rows,
                    'sourceIndices': indices, 'adjusted': changed or recovered,
                    **({'recoveredGutters': True, 'sourceRects': source_rects} if recovered else {})}


def normalize_character_scale(frames):
    """Enlarge an underfilled motion sheet with one transform for every frame."""
    if not frames:
        return frames, None
    canvas_width, canvas_height = frames[0].size
    bounds = [frame.getchannel('A').point(lambda alpha: 255 if alpha >= 128 else 0).getbbox()
              for frame in frames]
    if not all(bounds):
        return frames, None
    left = min(box[0] for box in bounds)
    top = min(box[1] for box in bounds)
    right = max(box[2] for box in bounds)
    bottom = max(box[3] for box in bounds)
    max_width = max(box[2] - box[0] for box in bounds)
    max_height = max(box[3] - box[1] for box in bounds)
    scale = min(3.0, .88 * canvas_width / max_width, .85 * canvas_height / max_height,
                .94 * canvas_width / (right - left), .94 * canvas_height / (bottom - top))
    if scale < 1.25:
        return frames, None
    center_x = (left + right) / 2
    target_bottom = min(.88 * canvas_height, canvas_height - .03 * canvas_height)
    target_bottom = max(target_bottom, .03 * canvas_height + scale * (bottom - top))
    target_bottom = min(target_bottom, canvas_height - .03 * canvas_height)
    transformed = []
    for frame in frames:
        # Ignore nearly invisible generator residue far outside the character.
        box = frame.getchannel('A').point(lambda alpha: 255 if alpha >= 4 else 0).getbbox()
        cropped = frame.crop(box)
        resized = cropped.resize((round(cropped.width * scale), round(cropped.height * scale)),
                                 Image.Resampling.LANCZOS)
        x = round(canvas_width / 2 + (box[0] - center_x) * scale)
        y = round(target_bottom + (box[1] - bottom) * scale)
        output = Image.new('RGBA', frame.size)
        output.alpha_composite(resized, (x, y))
        transformed.append(output)
    return transformed, round(scale, 4)


def locomotion_shape_review(frames):
    """Measure visible leg-area changes without counting canvas translation."""
    masks = []
    for frame in frames:
        alpha = frame.getchannel('A').point(lambda value: 255 if value >= 128 else 0)
        box = alpha.getbbox()
        if box is None:
            return {'passed': False, 'adjacentChanges': [], 'reason': 'Khung chuyển động trống.'}
        lower = (box[0], box[1] + round((box[3] - box[1]) * .45), box[2], box[3])
        masks.append(alpha.crop(lower).resize((256, 128), Image.Resampling.NEAREST))
    changes = []
    for first, second in zip(masks, masks[1:] + masks[:1]):
        changed = ImageChops.difference(first, second).histogram()[255]
        union = ImageChops.lighter(first, second).histogram()[255]
        changes.append(round(changed / union, 3) if union else 0.0)
    distinct = sum(change >= .18 for change in changes)
    passed = bool(changes) and median(changes) >= .18 and distinct >= len(changes) / 2
    return {'passed': passed, 'adjacentChanges': changes,
            'reason': '' if passed else 'Các dáng chân giữa các khung quá giống nhau để đọc thành nhịp đi/chạy rõ ràng.'}


def _ground_contact(pose):
    if pose.get('grounded') is not None:
        return pose['grounded']
    label = ' '.join(str(pose.get(key, '')) for key in ('name', 'description', 'pose_instruction'))
    plain = ''.join(char for char in unicodedata.normalize('NFD', label.casefold())
                    if unicodedata.category(char) != 'Mn').replace('đ', 'd')
    if any(phrase in plain for phrase in ('pha bay', 'bay duoi', 'bay co', 'tren khong',
                                           'ca bon chan roi dat', 'ca hai chan roi dat',
                                           'airborne', 'flight')):
        return False
    if any(phrase in plain for phrase in ('tiep dat', 'cham dat', 'chong dat', 'dat chan',
                                           'chiu luc', 'nen chuan bi', 'nen tren',
                                           'day bang chan', 'ha xuong', 'landing',
                                           'ground contact', 'ground support')):
        return True
    return None


def align_ground_contacts(frames, poses, *, loop):
    """Align contacts and keep every planned flight above the shared floor."""
    if not frames or len(frames) != len(poses):
        return frames, None
    bounds = [frame.getchannel('A').point(lambda alpha: 255 if alpha >= 128 else 0).getbbox()
              for frame in frames]
    if not all(bounds):
        return frames, None
    contacts = [index for index, pose in enumerate(poses) if _ground_contact(pose) is True]
    if not contacts:
        return frames, None
    count = len(frames)
    states = [_ground_contact(pose) for pose in poses]
    expected_bottoms = []
    for index in range(count):
        if index in contacts:
            expected_bottoms.append(bounds[index][3])
            continue
        before = max((item for item in contacts if item < index), default=None)
        after = min((item for item in contacts if item > index), default=None)
        if loop:
            before = before if before is not None else contacts[-1] - count
            after = after if after is not None else contacts[0] + count
        elif before is None or after is None:
            expected_bottoms.append(bounds[after if before is None else before][3])
            continue
        fraction = (index - before) / (after - before)
        expected_bottoms.append(bounds[before % count][3] * (1 - fraction)
                                + bounds[after % count][3] * fraction)
    body_height = median(box[3] - box[1] for box in bounds)
    min_flight = max(8, round(body_height * .025))
    max_flight = max(min_flight, round(body_height * .12))
    relative_bottoms = []
    for state, box, predicted in zip(states, bounds, expected_bottoms):
        if state is True:
            relative_bottoms.append(0)
        elif state is False:
            lift = max(min_flight, min(max_flight, round(predicted - box[3])))
            relative_bottoms.append(-lift)
        else:
            relative_bottoms.append(min(0, round(box[3] - predicted)))
    height = frames[0].height
    margin = round(height * .025)
    lowest = max(margin - box[1] - relative + box[3]
                 for box, relative in zip(bounds, relative_bottoms))
    highest = min(height - margin - relative for relative in relative_bottoms)
    if lowest > highest:
        return frames, None
    baseline = round(max(lowest, min(round(height * .88), highest)))
    offsets = [round(baseline + relative - box[3])
               for box, relative in zip(bounds, relative_bottoms)]
    aligned = []
    for frame, offset in zip(frames, offsets):
        if not offset:
            aligned.append(frame)
            continue
        moved = Image.new('RGBA', frame.size)
        moved.paste(frame, (0, offset))
        aligned.append(moved)
    return aligned, offsets


def align_grounded_frames(frames):
    """Remove whole-cell vertical drift while keeping each pose at its authored scale."""
    bounds = [frame.getchannel('A').point(lambda alpha: 255 if alpha >= 128 else 0).getbbox()
              for frame in frames]
    bottoms = [box[3] for box in bounds if box]
    if not bottoms:
        return frames, [0] * len(frames)
    baseline = round(median(bottoms))
    aligned, offsets = [], []
    for frame, box in zip(frames, bounds):
        offset = baseline - box[3] if box else 0
        if abs(offset) <= 2 or (box and (box[1] + offset < 0 or box[3] + offset > frame.height)):
            offset = 0
        if offset:
            moved = Image.new('RGBA', frame.size)
            moved.paste(frame, (0, offset))
            aligned.append(moved)
        else:
            aligned.append(frame)
        offsets.append(offset)
    return aligned, offsets


def align_stationary_feet(frames):
    """Correct horizontal cell drift only for explicitly planted-foot gestures.

    Use the lower silhouette, not the whole-body bounds: turning the head or
    extending an arm must not move the anchor. Keep frame one's position for
    continuity with the preceding cue. Never resize or silently clip a pose.
    """
    anchors, bounds = [], []
    for frame in frames:
        alpha = frame.getchannel('A').point(lambda value: 255 if value >= 128 else 0)
        box = alpha.getbbox()
        if box is None:
            raise ValueError('Không tìm thấy nhân vật để căn vị trí chân.')
        band = max(1, round((box[3] - box[1]) * .12))
        feet = alpha.crop((0, box[3] - band, frame.width, box[3])).getbbox()
        anchors.append((feet[0] + feet[2]) / 2)
        bounds.append(box)
    if not frames:
        return [], []
    offsets = [round(anchors[0] - anchor) for anchor in anchors]
    aligned = []
    for frame, box, offset in zip(frames, bounds, offsets):
        if box[0] + offset < 0 or box[2] + offset > frame.width:
            raise ValueError('Căn vị trí chân sẽ cắt mất nhân vật; cần tạo lại sprite sheet.')
        if offset:
            moved = Image.new('RGBA', frame.size)
            moved.paste(frame, (offset, 0))
            aligned.append(moved)
        else:
            aligned.append(frame)
    return aligned, offsets
