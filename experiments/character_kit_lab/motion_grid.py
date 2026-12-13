"""Read transparent sheet gutters before cutting frames from an AI-authored grid."""
from statistics import median

from PIL import Image


def _bands(values):
    # Ignore isolated alpha noise and bridge small gaps within one silhouette.
    spans = []
    start = None
    for index, value in enumerate([*values, 0]):
        if value >= 2 and start is None:
            start = index
        elif value < 2 and start is not None:
            if spans and start - spans[-1][1] <= max(2, len(values) // 50):
                spans[-1] = (spans[-1][0], index)
            else:
                spans.append((start, index))
            start = None
    return [(start, end) for start, end in spans if end - start >= len(values) / 40]


def _clear_cuts(values, cells):
    return all(max(values[max(0, round(len(values) * i / cells) - 2):
                          round(len(values) * i / cells) + 3], default=0) < 2
               for i in range(1, cells))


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
    if not (_clear_cuts(x_values, columns) and _clear_cuts(y_values, rows)):
        x_bands, y_bands = _bands(x_values), _bands(y_values)
        detected_columns, detected_rows = len(x_bands), len(y_bands)
        valid = (detected_columns > 0 and detected_rows > 0
                 and count <= detected_columns * detected_rows <= 12
                 and _clear_cuts(x_values, detected_columns) and _clear_cuts(y_values, detected_rows))
        for spans, length in ((x_bands, sheet.width), (y_bands, sheet.height)):
            valid = valid and all(start >= length * i / len(spans)
                                  and end <= length * (i + 1) / len(spans)
                                  for i, (start, end) in enumerate(spans))
        if not valid:
            raise ValueError('Sprite sheet không theo đúng lưới và chưa xác định được các ô riêng biệt. '
                             'Hãy gửi lại yêu cầu tạo chuyển động để tạo sheet mới.')
    actual = detected_columns * detected_rows
    changed = (detected_columns, detected_rows) != (columns, rows)
    indices = ([i * actual // count if loop else round(i * (actual - 1) / (count - 1))
                for i in range(count)] if changed else list(range(count)))
    images = []
    for index in indices:
        col, row = index % detected_columns, index // detected_columns
        box = (round(col * sheet.width / detected_columns), round(row * sheet.height / detected_rows),
               round((col + 1) * sheet.width / detected_columns), round((row + 1) * sheet.height / detected_rows))
        image = sheet.crop(box)
        if image.size != tuple(canvas):
            cell_width, cell_height = sheet.width / detected_columns, sheet.height / detected_rows
            scale = min(canvas[0] / cell_width, canvas[1] / cell_height)
            size = (round(cell_width * scale), round(cell_height * scale))
            resized = image.resize(size, Image.Resampling.LANCZOS)
            image = Image.new('RGBA', canvas)
            image.alpha_composite(resized, ((canvas[0] - size[0]) // 2, canvas[1] - size[1]))
        images.append(image)
    return images, {'columns': detected_columns, 'rows': detected_rows,
                    'sourceIndices': indices, 'adjusted': changed}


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
