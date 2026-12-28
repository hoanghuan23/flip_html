"""Prepare localized mouth PNGs and a seekable narration envelope for character layers."""

import base64
import hashlib
import io
import json
import math
import subprocess
from array import array
from sys import byteorder

from PIL import Image, ImageDraw, ImageFilter, ImageStat

from backend.video_tools import speech_ffmpeg
from image_asset_generator import atomic_write, validate_png

SPEECH_FPS = 30
SMILE_TAIL = .5


def speech_patches(cue):
    return (image_id for frame in cue.get('speech', {}).get('patches', []) if frame
            for image_id in frame['images'])


def mouth_states(levels):
    """Use a relative noise floor and two opening levels, sampled in scene seconds."""
    peak = max(levels, default=0)
    if not peak:
        return '0' * len(levels)
    sorted_levels = sorted(levels)
    floor = min(sorted_levels[len(levels) // 8] * 2, peak * .08)
    voiced = max(floor, peak * .035, .002)
    audible = [level for level in sorted_levels if level >= voiced]
    wide = max(voiced * 1.5, audible[len(audible) * 2 // 3]) if audible else voiced
    return ''.join('0' if level < voiced else '1' if level < wide else '2' for level in levels)


def audio_states(output, audio):
    path = (output / audio['src']).resolve()
    if (not path.is_relative_to(output / 'assets/audio') or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != audio['sha256']):
        raise ValueError('Audio khẩu hình không khớp với lời thoại đã lưu.')
    rate = 12000
    try:
        pcm = subprocess.run([speech_ffmpeg(), '-nostdin', '-v', 'error', '-i', str(path),
                              '-map', '0:a:0', '-ac', '1', '-ar', str(rate), '-f', 's16le', '-'],
                             check=True, capture_output=True, timeout=30).stdout
    except OSError as error:
        raise ValueError('Không chạy được ffmpeg để tạo khẩu hình. Kiểm tra quyền và đường dẫn.') from error
    except subprocess.TimeoutExpired as error:
        raise ValueError('Quá thời gian giải mã lời thoại để tạo khẩu hình.') from error
    except subprocess.CalledProcessError as error:
        raise ValueError('ffmpeg không giải mã được file lời thoại để tạo khẩu hình.') from error
    samples = array('h', pcm)
    if byteorder != 'little':
        samples.byteswap()
    if not samples:
        raise ValueError('Audio lời thoại không có mẫu cho khẩu hình.')
    step = rate // SPEECH_FPS
    levels = []
    for i in range(0, len(samples), step):
        window = samples[i:i + step]
        levels.append(math.sqrt(sum(sample * sample for sample in window) / len(window)) / 32768)
    return mouth_states(levels)


def png_bytes(image):
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


def valid_mouth(box):
    return (isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box)
            and 0 <= box[0] < box[2] <= 1000 and 0 <= box[1] < box[3] <= 1000
            and box[2] - box[0] <= 340 and box[3] - box[1] <= box[2] - box[0])


def mouth_layout_path(output, digest):
    return output / 'assets/characters/mouth_layout' / f'v1-{digest}.json'


def locate_mouths(output, frames):
    """Find each closed mouth on the actual painted frames, reusing unchanged results."""
    from plant_kurzge import extract_json, request_text
    from token_usage import usage_stage, request_details

    locations, pending = {}, []
    for frame in frames:
        key = frame['sha256']
        try:
            box = json.loads(mouth_layout_path(output, key).read_text(encoding='utf-8'))
            if not valid_mouth(box):
                raise ValueError()
            locations[key] = box
        except (ValueError, OSError):
            pending.append(frame)
    for start in range(0, len(pending), 5):
        batch = pending[start:start + 5]
        references = []
        for frame in batch:
            with Image.open(output / frame['file']) as source:
                image = source.convert('RGBA')
            image.thumbnail((640, 640), Image.Resampling.LANCZOS)
            background = Image.new('RGB', image.size, '#d1d5db')
            background.paste(image, mask=image.getchannel('A'))
            references.append('data:image/png;base64,' + base64.b64encode(png_bytes(background)).decode())
        prompt = ('Locate the visible closed lips of the main cartoon character in each attached PNG, '
                  'in attachment order. Measure against the COMPLETE PNG canvas, including blank margins. '
                  'Return only {"mouths":[[left,top,right,bottom], ...]}; each coordinate is an integer '
                  'from 0 to 1000, with [0,0] at the canvas upper left and [1000,1000] at its lower right. '
                  'Box the complete dark lip stroke tightly. Do not include the nose, chin, eyes, '
                  'cheeks or face outline. Use null if the mouth is fully hidden. '
                  f'Return exactly {len(batch)} entries.')
        with usage_stage('character_plan'), request_details(
                work_kind='mouth_layout', asset_id=batch[0].get('assetId'),
                asset_ids=[frame.get('assetId') for frame in batch],
                frame_hashes=[frame['sha256'] for frame in batch]):
            result = extract_json(request_text(prompt, reference_images=references))
        boxes = result.get('mouths')
        if (not isinstance(boxes, list) or len(boxes) != len(batch)
                or any(box is not None and not valid_mouth(box) for box in boxes)):
            raise ValueError('Không xác định được vị trí miệng trên các ảnh nhân vật. Hãy thử lại.')
        for frame, box in zip(batch, boxes):
            locations[frame['sha256']] = box
    return locations


def mouth_art(source, box):
    """Paint only the lips. Keep the costume, line art and body frame pixel-identical."""
    left, top, right, bottom = [round(v * size / 1000)
                                for v, size in zip(box, source.size * 2)]
    width = right - left
    height = bottom - top
    if width < 4 or height < 1:
        raise ValueError('Vùng miệng trên ảnh nhân vật quá nhỏ để tạo khẩu hình.')
    pad_x = max(2, round(width * .14))
    pad_y = max(2, round(width * .17))
    x, y = left - pad_x, top - pad_y
    area = (x, y, right + pad_x, bottom + pad_y)
    crop = source.crop(area)
    w, h = crop.size
    rgb = crop.convert('RGB')
    surrounding = [rgb.crop((0, 0, w, pad_y)), rgb.crop((0, h - pad_y, w, h))]
    upper, lower = [tuple(round(v) for v in ImageStat.Stat(part).median) for part in surrounding]
    lip_colors = rgb.crop((pad_x, pad_y, w - pad_x, h - pad_y)).getcolors(width * height)
    ink = min((color for _, color in lip_colors), key=sum)
    # Replace the original lip pixels with the local skin gradient, with a
    # feathered edge confined to the padding surrounding the lips.
    patch = Image.new('RGBA', crop.size)
    pen = ImageDraw.Draw(patch)
    for row in range(h):
        color = tuple(round(a + (b - a) * row / (h - 1)) for a, b in zip(upper, lower))
        pen.line((0, row, w, row), fill=color + (255,))
    mask = Image.new('L', crop.size)
    ImageDraw.Draw(mask).rectangle((1, 1, w - 2, h - 2), fill=255)
    patch.putalpha(mask.filter(ImageFilter.GaussianBlur(min(pad_x, pad_y) / 3)))
    variants = []
    scale = 4
    cx, cy = w * scale / 2, h * scale / 2
    stroke = max(2, round(width * scale * .08))
    for opening in (.17, .37, 0):
        lips = Image.new('RGBA', (w * scale, h * scale))
        brush = ImageDraw.Draw(lips)
        rx = width * scale * (.42 if opening else .52)
        if opening:
            ry = max(stroke, min(width * scale * opening / 2, cy - scale))
            brush.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=ink + (255,))
            if opening > .2 and ry > stroke * 1.5:
                brush.ellipse((cx - rx / 2, cy, cx + rx / 2, cy + ry * .76), fill='#ce7278')
        else:
            ry = min(rx * .42, cy - scale)
            brush.arc((cx - rx, cy - ry, cx + rx, cy + ry), 12, 168, fill=ink + (255,), width=stroke)
        variants.append(Image.alpha_composite(patch, lips.resize(crop.size, Image.Resampling.LANCZOS)))
    return [x, y, w, h], variants


def dialogue_windows(script, phase, output):
    """Map distinct cast voices to measured TTS intervals, including split lines."""
    from backend.narration import character_voices
    audio = phase.get('audio') or {}
    if not audio.get('alignment') or not script.get('character_voices'):
        return {}
    path = (output / audio['alignment']).resolve()
    if not path.is_relative_to((output / 'assets/audio').resolve()) or not path.is_file():
        return {}
    saved = json.loads(path.read_text(encoding='utf-8'))
    if saved.get('sha256') != audio['sha256']:
        return {}
    voices = character_voices(script)
    cast = {}
    for asset in script['assets']:
        if asset.get('category') == 'character':
            voice = voices.get(asset['id'].casefold())
            if voice:
                cast.setdefault(str(voice).casefold(), []).append(asset['id'])
    windows = {}
    for segment in saved.get('segments', []):
        actors = cast.get(str(segment.get('voice', '')).casefold(), [])
        if len(actors) == 1:
            windows.setdefault(actors[0], []).append((segment['start'], segment['end']))
    return windows


def speaking_frames(states, windows):
    result = ['0'] * len(states)
    for start, end in windows:
        # Keep a segment closed on its right edge. This prevents a mouth from
        # opening one frame before a speaker starts or lingering into the next
        # speaker's turn when a TTS boundary falls between video frames.
        first = max(0, math.ceil(start * SPEECH_FPS - 1e-9))
        last = min(len(states), math.ceil(end * SPEECH_FPS - 1e-9))
        result[first:last] = states[first:last]
    return ''.join(result)


def prepare_speech(script, definitions, rows, output):
    from token_usage import phase_usage
    from scene_design import kit_layer

    by_id = {row['id']: row for row in rows}
    artwork = {}
    for phase in script['phases']:
        audio = phase.get('audio')
        windows = dialogue_windows(script, phase, output) if phase.get('character_media') else {}
        cues = []
        for cue in phase.get('character_media', []):
            actor = cue['assetId']
            if actor not in definitions:
                continue
            saved = definitions[actor]['cues'][cue['media_id']]
            # A resumed preview may carry speech data made with an earlier
            # audio snapshot. Never leave that track attached when this phase
            # is rebuilt, even if the current cue no longer has a speaker
            # window.
            saved.pop('speech', None)
            mode = cue.get('speech')
            if (not mode and actor in windows and cue.get('view') != 'back'
                    and not cue.get('static_composite') and not kit_layer(phase, actor)):
                mode = 'narration'
            if mode:
                cues.append((mode, saved, windows.get(actor)))
        png_speaker = phase.get('png_speaker')
        png_cues = [cue for cue in definitions.get(png_speaker, {}).get('cues', {}).values()
                    if cue.get('phaseId') == phase['id']]
        for saved in png_cues:
            saved.pop('speech', None)
        if not audio or not (cues or png_cues):
            continue
        states = audio_states(output, audio)
        all_cues = cues + [('narration', cue, windows.get(png_speaker)) for cue in png_cues]
        pending = {frame_id: by_id[frame_id] for _, saved, _ in all_cues
                   for frame_id in saved['frames']
                   if frame_id not in artwork}
        with phase_usage(phase['id']):
            locations = locate_mouths(output, pending.values())
        for frame_id, row in pending.items():
            box = locations[row['sha256']]
            if box is None:
                artwork[frame_id] = None
                continue
            with Image.open(output / row['file']) as source:
                rect, variants = mouth_art(source.convert('RGBA'), box)
            atomic_write(mouth_layout_path(output, row['sha256']), json.dumps(box).encode())
            images = []
            for variant in variants:
                raw = png_bytes(variant)
                digest = hashlib.sha256(raw).hexdigest()
                image_id = 'kitmouth_' + digest[:24]
                if image_id not in by_id:
                    destination = output / 'assets/characters/media' / (digest + '.png')
                    atomic_write(destination, raw)
                    metadata = {**validate_png(raw), 'id': image_id, 'assetId': row['assetId'],
                                'file': destination.relative_to(output).as_posix(), 'sha256': digest,
                                'role': 'kit_media_mouth'}
                    by_id[image_id] = metadata
                    rows.append(metadata)
                images.append(image_id)
            artwork[frame_id] = {'rect': rect, 'images': images}
        for mode, saved, intervals in all_cues:
            patches = [artwork[frame_id] for frame_id in saved['frames']]
            if not any(patches):
                if 'phaseId' in saved:
                    continue
                raise ValueError(f'Phase {phase["id"]}: không thấy miệng nhân vật trong các khung ảnh Kit.')
            track = speaking_frames(states, intervals) if intervals is not None else states
            saved['speech'] = {'states': track, 'patches': patches, 'audioSha256': audio['sha256'],
                               'audioEnd': audio['duration'], 'smile': mode == 'narration_then_smile'}
        if png_cues and not any(cue.get('speech') for cue in png_cues):
            raise ValueError(f'Phase {phase["id"]}: không thấy miệng nhân vật {png_speaker} trong các pose PNG.')


def prepare_png_speakers(script, rows, output):
    """Register ordinary PNG poses with the same trusted player as kit frames."""
    from character_media import MANIFEST

    output = output.resolve()
    png_definitions = {}
    for phase in script['phases']:
        aid = phase.get('png_speaker')
        if not aid or not phase.get('audio'):
            continue
        poses = [row for row in rows if row.get('assetId') == aid and not row.get('role')
                 and row.get('asset_ids', [aid]) == [aid]
                 and (not row.get('phase_ids') or phase['id'] in row['phase_ids'])]
        if not poses:
            raise ValueError(f'Phase {phase["id"]}: thiếu lớp PNG riêng cho nhân vật nói {aid}.')
        definition = png_definitions.setdefault(aid, {'assetId': aid, 'kind': 'png_speaker', 'cues': {}})
        for row in poses:
            cue_id = f'p{phase["id"]}:{row["id"]}'
            definition['cues'][cue_id] = {'phaseId': phase['id'], 'kind': 'pose', 'frames': [row['id']],
                                         'durations': [100], 'loop': False, 'size': row['size'],
                                         'description': row['pose']}
    if png_definitions or any(phase.get('png_speaker') for phase in script['phases']):
        manifest = output / MANIFEST
        if manifest.is_file():
            from_disk = json.loads(manifest.read_text(encoding='utf-8'))
            kit_ids = {asset['id'] for asset in script['assets'] if asset.get('animation_mode') == 'kit_media'}
            kit_definitions = {aid: definition for aid, definition in from_disk.items() if aid in kit_ids}
        else:
            kit_definitions = {}
        prepare_speech(script, png_definitions, rows, output)
        atomic_write(manifest, json.dumps({**kit_definitions, **png_definitions}, ensure_ascii=False, sort_keys=True).encode())
