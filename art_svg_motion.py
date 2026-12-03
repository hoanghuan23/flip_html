"""Declarative ink SVG scenes. Model output is data; only our bundled runtime executes."""
import hashlib
import html
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
STYLE_ROOT = ROOT / 'skills/styles/art-svg'
ENGINE_ROOT = ROOT / 'skills/render-engine/svg'
VERSION = 'art-svg-motion-v2'
NS = 'http://www.w3.org/2000/svg'
ET.register_namespace('', NS)
HUMAN_NAME = re.compile(r'\b(?:người|phụ nữ|đàn ông|trẻ|bác sĩ|công nhân|kimono|cyclist|walker|pedestrian|human|person|people|child|adult|doctor|worker)\b', re.I)
ID = re.compile(r'^[A-Za-z][A-Za-z0-9_-]{0,95}$')
TAGS = {'svg', 'g', 'defs', 'path', 'rect', 'circle', 'ellipse', 'line', 'polyline',
        'polygon', 'text', 'tspan', 'use', 'clipPath', 'linearGradient', 'radialGradient',
        'stop', 'pattern', 'title', 'desc'}
ATTRS = set(('id class viewBox d x y x1 y1 x2 y2 cx cy r rx ry width height points '
             'fill stroke stroke-width stroke-linecap stroke-linejoin stroke-dasharray '
             'stroke-dashoffset opacity fill-opacity stroke-opacity transform href '
             'clip-path clipPathUnits offset stop-color stop-opacity gradientUnits '
             'gradientTransform patternUnits patternTransform text-anchor font-size '
             'font-family preserveAspectRatio').split())
PROPERTIES = {'x', 'y', 'rotation', 'scale', 'opacity'}
ATTR_TRACKS = {'rotation', 'd', 'x', 'y', 'cx', 'cy', 'r', 'rx', 'ry', 'width', 'height', 'stroke-dashoffset', 'opacity'}
NUMBER = re.compile(r'[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?')
SCRIPT_RULES = (STYLE_ROOT / 'references/planning.md').read_text(encoding='utf-8')


class BrowserCheckError(RuntimeError):
    """Infrastructure failures must not trigger another paid scene request."""


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def number(value, low=-100000, high=100000):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('Giá trị timeline phải là số hữu hạn trong giới hạn.')
    return value


def parse_scene_response(raw):
    """Accept JSON fences and trailing commas without guessing missing scene data."""
    if len(raw.encode('utf-8')) > 1_000_000:
        raise ValueError('JSON cảnh quá lớn.')
    text = raw.strip().lstrip('\ufeff').strip()
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    try:
        return json.loads(text)
    except json.JSONDecodeError as original:
        # Remove only trailing commas outside strings. SVG paths/text stay intact.
        cleaned = []
        quoted = escaped = False
        previous = ''
        for index, char in enumerate(text):
            if quoted:
                cleaned.append(char)
                if escaped:
                    escaped = False
                elif char == '\\':
                    escaped = True
                elif char == '"':
                    quoted = False
                    previous = char
                continue
            if char == '"':
                quoted = True
            elif char == ',' and previous and previous not in '[{,:':
                following = index + 1
                while following < len(text) and text[following].isspace():
                    following += 1
                if following < len(text) and text[following] in ']}':
                    continue
            cleaned.append(char)
            if not char.isspace():
                previous = char
        try:
            return json.loads(''.join(cleaned))
        except json.JSONDecodeError:
            raise original from None


def scene_error_message(error):
    if isinstance(error, json.JSONDecodeError):
        nearby = error.doc[max(0, error.pos - 160):error.pos + 160]
        return (f'AI trả JSON cảnh không hợp lệ: {error}. '
                'Đoạn gần lỗi: ' + json.dumps(nearby, ensure_ascii=False))
    return str(error)


def scene_retry_feedback(raw, error):
    # Include the latest rejected response, not an accumulating history of attempts.
    if raw is None:
        previous = ''
    elif len(raw) <= 24000:
        previous = '\nPREVIOUS INVALID RESPONSE:\n' + raw
    else:
        previous = ('\nPREVIOUS INVALID RESPONSE (first and last 12000 characters; middle omitted):\n'
                    + raw[:12000] + '\n[... middle omitted ...]\n' + raw[-12000:])
    return ('\nFIX THIS VALIDATION ERROR:\n' + error + previous
            + '\nReturn the COMPLETE corrected scene JSON object, not a patch or explanation. '
              'Use JSON numeric literals, never arithmetic expressions, comments or trailing commas. '
              'Escape quotes and newlines inside SVG strings. Keep all required actors and tracks '
              'and follow the original screenplay. If the response was cut off, use more compact SVG.\n')


def safe_svg(raw):
    if not isinstance(raw, str) or len(raw.encode()) > 250000:
        raise ValueError('SVG quá lớn hoặc không phải chuỗi.')
    if re.search(r'<!|<\?|[\x00-\x08]', raw):
        raise ValueError('SVG không cho phép khai báo XML/DTD.')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as error:
        raise ValueError('SVG không phải XML hợp lệ.') from error
    if root.tag != '{' + NS + '}svg':
        raise ValueError('SVG cần namespace http://www.w3.org/2000/svg.')
    if root.get('id'):
        raise ValueError('Đặt ID trên phần tử con, không đặt ID trên thẻ svg gốc.')
    ids, refs = set(), set()
    for count, node in enumerate(root.iter()):
        if count > 6000 or node.tag not in {'{' + NS + '}' + tag for tag in TAGS}:
            raise ValueError('SVG chứa phần tử không được hỗ trợ hoặc quá nhiều chi tiết.')
        for key, value in node.attrib.items():
            if key not in ATTRS or re.search(r'[<>\\]|javascript:|data:|https?:|@', value, re.I):
                raise ValueError('SVG chứa thuộc tính hoặc tài nguyên không được phép: ' + key)
            if key == 'id':
                if not ID.fullmatch(value) or value in ids or value.startswith('art-runtime-'):
                    raise ValueError('SVG chứa ID trùng hoặc không hợp lệ.')
                ids.add(value)
            if key == 'href':
                if not re.fullmatch(r'#[A-Za-z][A-Za-z0-9_-]{0,95}', value):
                    raise ValueError('SVG chỉ cho phép href nội bộ.')
                refs.add(value[1:])
            if 'url' in value.lower():
                matches = re.findall(r'url\(#([A-Za-z][A-Za-z0-9_-]{0,95})\)', value)
                if re.sub(r'url\(#[A-Za-z][A-Za-z0-9_-]{0,95}\)', '', value).strip():
                    raise ValueError('SVG chỉ cho phép url(#id).')
                refs.update(matches)
    if refs - ids:
        raise ValueError('SVG tham chiếu ID không tồn tại.')
    return ET.tostring(root, encoding='unicode'), ids


def _validate_scene(raw, phase, assets):
    if not isinstance(raw, dict) or set(raw) - {'svg', 'actors', 'tracks', 'dayNight'}:
        raise ValueError('Cảnh cần svg, actors, tracks và dayNight tùy chọn.')
    duration = phase['duration']
    number(duration, .001, 120)
    svg, ids = safe_svg(raw.get('svg'))
    if ET.fromstring(svg).get('viewBox') != '0 0 1920 1080':
        raise ValueError('SVG nền cần viewBox="0 0 1920 1080".')
    actors = raw.get('actors', [])
    tracks = raw.get('tracks', [])
    if not isinstance(actors, list) or len(actors) > 80 or not isinstance(tracks, list) or len(tracks) > 500:
        raise ValueError('Tối đa 80 actor và 500 track mỗi cảnh.')
    known = {a['id'] for a in assets}
    human_assets = {a['id'] for a in assets if a.get('category') == 'character'
                    and HUMAN_NAME.search(a.get('name', ''))}
    used, actor_ids, normalized = set(), set(), []
    actor_fields = {'id', 'asset', 'rig', 'svg', 'x', 'y', 'scale', 'direction', 'color',
                    'subject', 'anatomy', 'start', 'end'}
    for actor in actors:
        if not isinstance(actor, dict) or set(actor) - actor_fields:
            extra = ', '.join(sorted(set(actor) - actor_fields)) if isinstance(actor, dict) else ''
            raise ValueError('Actor có thuộc tính không hỗ trợ' + (': ' + extra if extra else '')
                             + '. Trạng thái opacity/rotation của actor được đặt bằng tracks.')
        aid = actor.get('id', '')
        if not isinstance(aid, str) or not ID.fullmatch(aid) or aid in ids or aid.startswith('art-runtime-'):
            raise ValueError('Actor cần ID riêng, không trùng với SVG.')
        ids.add(aid)
        actor_ids.add(aid)
        if actor.get('asset') not in known:
            raise ValueError('Actor phải tham chiếu asset trong kịch bản.')
        used.add(actor['asset'])
        rig = actor.get('rig', 'custom')
        if rig != 'custom':
            raise ValueError('AI cần tự vẽ SVG cho actor với rig="custom"; không dùng mẫu nhân vật có sẵn.')
        result = {**actor, 'rig': rig}
        for key, default, lo, hi in [('x', 0, -10000, 10000), ('y', 0, -10000, 10000),
                                     ('scale', 1, .01, 50), ('start', 0, 0, duration), ('end', duration, 0, duration)]:
            result[key] = number(actor.get(key, default), lo, hi)
        if result['end'] <= result['start']:
            raise ValueError('Actor cần end > start.')
        if actor.get('direction', 1) not in (-1, 1) or isinstance(actor.get('direction'), bool):
            raise ValueError('direction phải là 1 hoặc -1.')
        if actor.get('subject', 'other') not in {'human', 'other'}:
            raise ValueError('subject phải là human hoặc other.')
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', actor.get('color', '#6e8071')):
            raise ValueError('Màu actor cần dạng #rrggbb.')
        if rig == 'custom':
            result['svg'], child_ids = safe_svg(actor.get('svg'))
            if ids & child_ids:
                raise ValueError('ID hình actor bị trùng.')
            ids.update(child_ids)
            if actor.get('subject') == 'human' or actor['asset'] in human_assets or 'anatomy' in actor:
                validate_anatomy(actor.get('anatomy'), child_ids)
        normalized.append(result)
    required = {a['target'] for a in phase['actions']}
    # Uploaded backgrounds are inserted by the program, never redrawn by the model.
    required -= {a['id'] for a in assets if a.get('illustration_number') == phase.get('background_image')
                 and phase.get('background_image') is not None}
    if required - used:
        raise ValueError('Cảnh thiếu asset: ' + ', '.join(sorted(required - used)))
    seen_tracks = set()
    for track in tracks:
        if not isinstance(track, dict) or set(track) - {'target', 'property', 'keyframes', 'easing', 'pivot'}:
            raise ValueError('Track có thuộc tính không hỗ trợ.')
        target, prop = track.get('target'), track.get('property')
        if target not in ids or prop not in (PROPERTIES if target in actor_ids else ATTR_TRACKS):
            raise ValueError('Track trỏ đến phần tử/thuộc tính không hợp lệ.')
        if (target, prop) in seen_tracks:
            raise ValueError('Không đặt hai track lên cùng thuộc tính.')
        seen_tracks.add((target, prop))
        if track.get('easing', 'linear') not in {'linear', 'smooth', 'step'}:
            raise ValueError('Easing không được hỗ trợ.')
        if prop == 'rotation' and target not in actor_ids:
            pivot = track.get('pivot')
            if not isinstance(pivot, list) or len(pivot) != 2:
                raise ValueError('Rotation của bộ phận SVG cần pivot [x,y] ở tọa độ local.')
            for value in pivot:
                number(value)
        elif 'pivot' in track:
            raise ValueError('pivot chỉ dùng cho rotation của bộ phận SVG.')
        keys = track.get('keyframes')
        if not isinstance(keys, list) or not 2 <= len(keys) <= 128:
            raise ValueError('Track cần 2 đến 128 keyframe [giây, giá trị].')
        last, template = -1, None
        for pair in keys:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError('Keyframe cần [giây, giá trị].')
            time, value = pair
            number(time, 0, duration)
            if time <= last:
                raise ValueError('Thời gian keyframe phải tăng dần.')
            last = time
            if prop == 'd':
                if not isinstance(value, str) or len(value) > 20000 or not re.fullmatch(r'[MmLlHhVvCcSsQqTtAaZz0-9eE.,+\s-]+', value):
                    raise ValueError('Path morph không hợp lệ.')
                signature = NUMBER.sub('#', value)
                if template is not None and signature != template:
                    raise ValueError('Path morph phải có cùng lệnh và số tọa độ.')
                for token in NUMBER.findall(value):
                    number(float(token))
                template = signature
            else:
                number(value, 0 if prop in {'opacity', 'scale', 'r', 'rx', 'ry', 'width', 'height'} else -100000,
                       1 if prop == 'opacity' else 50 if prop == 'scale' else 100000)
    day = raw.get('dayNight')
    if sum(len(t['keyframes']) for t in tracks) > 4096:
        raise ValueError('Cảnh có quá nhiều keyframe.')
    if sum(sum(1 for _ in ET.fromstring(source).iter()) for source in
           [svg, *[a['svg'] for a in normalized if a['rig'] == 'custom']]) > 12000:
        raise ValueError('Cảnh có quá nhiều phần tử SVG.')
    # Explicit screenplay coordinates/times remain authoritative after narration sync.
    for action in phase['actions']:
        properties = {'move': {'x', 'y'}, 'rotate': {'rotation'}, 'scale': {'scale'}, 'fade': {'opacity'}}.get(action['type'], set())
        expected = [(prop, endpoint, action[endpoint][prop]) for prop in properties for endpoint in ('from', 'to')
                    if prop in action[endpoint] and isinstance(action[endpoint][prop], (int, float))]
        if not expected:
            continue
        candidates = [actor for actor in normalized if actor['asset'] == action['target']]
        mismatches = []
        def matches(actor):
            matched = True
            for prop, endpoint, value in expected:
                time = action['start'] if endpoint == 'from' else action['end']
                actual = sample_actor_property(actor, tracks, prop, time)
                if actual is None or abs(actual - value) > .5:
                    matched = False
                    if len(mismatches) < 6:
                        measured = 'không xác định' if actual is None else f'{actual:.9g}'
                        mismatches.append(f'{actor["id"]}.{prop} tại t={time:.9g}s ({endpoint}): '
                                          f'cần {value:.9g}, thực tế {measured}')
            return matched
        if candidates and not any(matches(actor) for actor in candidates):
            raise ValueError('Actor không khớp tọa độ/trạng thái tại mốc action của ' + action['target']
                             + '. ' + '; '.join(mismatches)
                             + '. Đặt track chuyển động lên actor.id; fade toàn đối tượng lên actor.id '
                               'hoặc nhóm bao toàn bộ hình, không chỉ một phần SVG.')
    if day is not None:
        if not isinstance(day, dict) or set(day) != {'from', 'to'}:
            raise ValueError('dayNight cần from và to.')
        number(day['from'], 0, 1)
        number(day['to'], 0, 2)
    return {**raw, 'svg': svg, 'actors': normalized, 'tracks': tracks}


def validate_scene(raw, phase, assets):
    try:
        return _validate_scene(raw, phase, assets)
    except (TypeError, KeyError, OverflowError) as error:
        raise ValueError('JSON cảnh có giá trị hoặc cấu trúc không hợp lệ.') from error


def validate_anatomy(anatomy, child_ids):
    """Check declared parts without imposing a particular character or costume."""
    parts = {'head', 'torso', 'near_arm', 'far_arm', 'near_leg', 'far_leg'}
    if not isinstance(anatomy, dict) or set(anatomy) - parts - {'view', 'hidden'}:
        raise ValueError('Nhân vật người cần anatomy với ID các bộ phận trong SVG tự vẽ.')
    view = anatomy.get('view', 'full')
    if view not in {'full', 'portrait'}:
        raise ValueError('anatomy.view phải là full hoặc portrait.')
    hidden = anatomy.get('hidden', [])
    if (not isinstance(hidden, list) or any(not isinstance(p, str) or p not in parts - {'head', 'torso'} for p in hidden)
            or len(hidden) != len(set(hidden))):
        raise ValueError('anatomy.hidden chỉ được khai báo tay/chân thực sự bị che.')
    required = parts if view == 'full' else parts - {'near_leg', 'far_leg'}
    if required - set(anatomy) - set(hidden):
        raise ValueError('Nhân vật thiếu bộ phận trong anatomy: ' + ', '.join(sorted(required - set(anatomy) - set(hidden))))
    mapped = [anatomy[p] for p in parts if p in anatomy]
    if any(not isinstance(value, str) or value not in child_ids for value in mapped) or len(mapped) != len(set(mapped)):
        raise ValueError('Mỗi bộ phận anatomy cần ID riêng tồn tại bên trong SVG của chính actor.')


def sample_number(track, time):
    keys = track['keyframes']
    if time <= keys[0][0]:
        return keys[0][1]
    for (start, a), (end, b) in zip(keys, keys[1:]):
        if time <= end:
            u = (time - start) / (end - start)
            if track.get('easing') == 'smooth':
                u = u * u * (3 - 2 * u)
            elif track.get('easing') == 'step':
                u = 0 if time < end else 1
            return a + (b - a) * u
    return keys[-1][1]


def sample_actor_property(actor, tracks, prop, time):
    """Read the rendered actor state, including opacity of full-artwork wrappers."""
    def track_value(target, name, default):
        track = next((t for t in tracks if t['target'] == target and t['property'] == name), None)
        return sample_number(track, time) if track else default

    value = track_value(actor['id'], prop, actor.get(prop, 1 if prop in {'scale', 'opacity'} else 0))
    if prop != 'opacity':
        return value
    # The runtime imports the outer SVG's children, not its wrapper attributes.
    # Only follow single-child containers: a partial child fade must not count
    # as fading the whole asset. Defs and metadata do not paint visible content.
    container = ET.fromstring(actor['svg'])
    ignored = {'defs', 'title', 'desc'}
    while True:
        children = [node for node in container if node.tag.rsplit('}', 1)[-1] not in ignored]
        if len(children) != 1:
            return value
        node = children[0]
        source = node.get('opacity', '1').strip()
        try:
            opacity = float(source[:-1]) / 100 if source.endswith('%') else float(source)
        except ValueError:
            opacity = None
        opacity = track_value(node.get('id'), 'opacity', opacity)
        if opacity is None or not math.isfinite(opacity):
            return None
        value *= max(0, min(1, opacity))
        if node.tag.rsplit('}', 1)[-1] not in {'g', 'svg'}:
            return value
        container = node


def runtime_fingerprint():
    files = [ENGINE_ROOT / 'runtime.ts', *sorted((ENGINE_ROOT / 'lib').glob('*.ts')),
             ENGINE_ROOT / 'LICENSE', Path(__file__), ROOT / 'frontend/scripts/check-art-svg.cjs',
             ROOT / 'frontend/scripts/build-art-svg.mjs']
    return hashlib.sha256(b''.join(p.read_bytes() for p in files)).hexdigest()


def runtime_bundle(output):
    path = ROOT / 'frontend/.art-svg/art-svg-runtime.js'
    marker = path.with_suffix('.sha256')
    fingerprint = runtime_fingerprint()
    if not path.is_file() or not marker.is_file() or marker.read_text().strip() != fingerprint:
        result = subprocess.run(['node', 'scripts/build-art-svg.mjs'], cwd=ROOT / 'frontend',
                                capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise ValueError('Không biên dịch được Art SVG runtime: ' + result.stderr[-1500:])
    target = output / 'assets' / ('art-svg-' + hashlib.sha256(path.read_bytes()).hexdigest()[:16] + '.js')
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)
    return target.relative_to(output).as_posix()


def scene_prompt(script, index, context, previous=None):
    phase = script['phases'][index - 1]
    guides = '\n\n'.join('GUIDE: ' + name + '\n' + source for name, source in context['references'].items())
    return ('Create ONE readable SVG illustration/animation scene as strictly valid JSON. '
            'Author SVG for the requested subjects; use rig="custom" for every actor. '
            'No stock people, imported drawing code, Markdown, JavaScript or interaction handlers.\n'
            + context['skill'] + '\nRENDER ENGINE:\n' + context['engine_skill'] + '\n' + guides
            + '\nSTYLE PRESET:\n' + json.dumps(context['preset'], ensure_ascii=False)
            + '\nSCREENPLAY ASSETS:\n' + json.dumps(script['assets'], ensure_ascii=False)
            + '\nCURRENT PHASE:\n' + json.dumps(phase, ensure_ascii=False)
            + ('\nPREVIOUS SCENE (reuse established identities/scale where relevant):\n'
               + json.dumps(previous, ensure_ascii=False) if previous else '')
            + '\nBefore returning, inspect the data for complete silhouettes, connected body parts, '
              'supported contacts, consistent scale/pen widths and paper/colour hierarchy. '
              'Every human needs an anatomy map. Preserve explicit action anchors/times. '
              'Do not claim to have inspected screenshots or passed a visual review. '
              'All movement must be explicit tracks; there is no automatic gait. '
              'Uploaded backgrounds, overlays and voiceover are handled by the application. '
              'Return the complete scene JSON only.\n')


def scene_page(scene, phase, index, fingerprint, runtime, background, references=None):
    from backend.illustrations import overlay_fragment
    data = json.dumps({'scene': scene, 'phase': phase, 'renderer': VERSION}, ensure_ascii=False).replace('<', '\\u003c')
    root = ET.fromstring(scene['svg'])
    root.set('data-renderer', VERSION)
    root.set('data-fingerprint', fingerprint)
    root.set('id', 'art-runtime-stage')
    root.set('aria-label', phase['name'])
    # Keep the original shape tree in the document for offline export and inspection.
    page = ('<!doctype html><html lang="vi"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'self\' \'unsafe-inline\'; style-src \'unsafe-inline\'; img-src data:">'
            '<title>' + html.escape(phase['name']) + '</title>'
            '<style>html,body{margin:0;width:100%;height:100%;overflow:hidden;background:' + background + '}'
            'svg#art-runtime-stage{width:100%;height:100%;display:block;color:#1c1c1c;--paper:' + background + '}'
            '.pp{fill:var(--paper)}svg text{font-family:system-ui,sans-serif}</style>'
            '<script type="application/json" id="scene-data">' + data + '</script></head><body>'
            + ET.tostring(root, encoding='unicode')
            + '<script src="' + runtime + '"></script><script>window.renderAt=function(t){window.ArtSVG.renderAt(t)};'
              'window.previewReady=window.ArtSVG.start();window.previewReady.catch(function(e){parent.postMessage({type:"preview-error",message:e.message},"*")});</script>')
    if references and phase.get('illustration_events'):
        page += overlay_fragment(phase, references)
    return page + '</body></html>'


def check_page(page, scene, phase, output, index, fingerprint):
    path = output / f'phase_{index}.check.json'
    cache_key = digest({'page': page, 'fingerprint': fingerprint})
    try:
        cached = json.loads(path.read_text())
        if cached.get('fingerprint') == cache_key and cached.get('passed'):
            return
    except (OSError, ValueError):
        pass
    result = subprocess.run(['node', str(ROOT / 'frontend/scripts/check-art-svg.cjs')],
                            input=json.dumps({'html': page, 'root': str(output), 'scene': scene, 'duration': phase['duration']}),
                            text=True, capture_output=True, cwd=ROOT, timeout=60)
    if result.returncode:
        raise BrowserCheckError('Art SVG kiểm tra trình duyệt: ' + result.stderr.strip()[-1500:])
    report = json.loads(result.stdout)
    report['fingerprint'] = cache_key
    path.write_text(json.dumps(report), encoding='utf-8')
    if not report.get('passed'):
        raise ValueError('Art SVG: ' + '; '.join(report.get('errors', [])))


def build_preview(script, output, request, *, style_context, on_progress=None,
                  resume=True, redo=False, phase_number=None, plan_only=False, **kwargs):
    from backend.illustrations import reference_data
    from render_style import caption_colors
    from token_usage import phase_usage
    output.mkdir(parents=True, exist_ok=True)
    context = style_context
    if context.get('runtime_revision') != runtime_fingerprint():
        raise ValueError('Thư viện Art SVG đã thay đổi. Bấm Tạo để dùng phiên bản mới.')
    manifest_path = output / 'references.json'
    references = reference_data(output, json.loads(manifest_path.read_text()) if manifest_path.exists() else [])
    if not plan_only and any(p.get('voiceover') for p in script['phases']):
        from backend.narration import prepare_narration
        cache_root = output.parent.parent if output.parent.name == 'previews' else output.parent
        prepare_narration(script, output, cache_root / 'audio_cache', on_progress)
    (output / 'kich_ban.json').write_text(json.dumps(script, ensure_ascii=False), encoding='utf-8')
    (output / 'render_config.json').write_text(json.dumps(context, ensure_ascii=False), encoding='utf-8')
    runtime = runtime_bundle(output) if not plan_only else ''
    fingerprint = digest({'script': script, 'context': context, 'runtime': runtime_fingerprint(), 'version': VERSION})
    (output / 'assets.meta.json').write_text(json.dumps({'fingerprint': fingerprint}), encoding='utf-8')
    background = caption_colors(context)[0]
    selected = [phase_number] if phase_number else list(range(1, len(script['phases']) + 1))
    prompts = output / 'prompts'
    prompts.mkdir(exist_ok=True)
    if on_progress:
        on_progress('phases', 0, len(selected))
    for done, index in enumerate(selected, 1):
        phase = script['phases'][index - 1]
        path = output / f'phase_{index}.scene.json'
        scene = None
        if resume and not redo:
            try:
                cached = json.loads(path.read_text(encoding='utf-8'))
                if cached['fingerprint'] == fingerprint:
                    scene = validate_scene(cached['scene'], phase, script['assets'])
            except (OSError, ValueError, KeyError):
                pass
        previous = None
        if index > 1:
            prior = output / f'phase_{phase.get("branch_from") or index - 1}.scene.json'
            try:
                old = json.loads(prior.read_text(encoding='utf-8'))
                if old.get('fingerprint') == fingerprint:
                    previous = old['scene']
            except (OSError, ValueError, KeyError):
                pass
        prompt = scene_prompt(script, index, context, previous)
        (prompts / f'phase_{index}.txt').write_text(prompt, encoding='utf-8')
        if plan_only:
            continue
        feedback = ''
        for attempt in range(3):
            raw = json.dumps(scene, ensure_ascii=False) if scene is not None else None
            response_path = prompts / f'phase_{index}_response_{attempt + 1}.txt'
            try:
                if scene is None:
                    request_prompt = prompt + feedback
                    (prompts / f'phase_{index}_request_{attempt + 1}.txt').write_text(request_prompt, encoding='utf-8')
                    with phase_usage(phase['id']):
                        raw = request(request_prompt)
                    response_path.write_text(raw, encoding='utf-8')
                    scene = validate_scene(parse_scene_response(raw), phase, script['assets'])
                page = scene_page(scene, phase, index, fingerprint, runtime, background, references)
                if phase.get('background_image') is not None:
                    number_ = phase['background_image']
                    if number_ not in references:
                        raise ValueError('Không tìm thấy ảnh nền tải lên.')
                    # Trusted, original uploaded pixels behind all model artwork.
                    page = page.replace('<body>', '<body><img alt="" src="' + references[number_] + '" style="position:absolute;width:100%;height:100%;object-fit:contain">')
                # Keep a validated model response even if Chrome/export infrastructure fails.
                temporary = path.with_suffix('.tmp')
                temporary.write_text(json.dumps({'fingerprint': fingerprint, 'scene': scene}, ensure_ascii=False), encoding='utf-8')
                temporary.replace(path)
                check_page(page, scene, phase, output, index, fingerprint)
                break
            except (ValueError, ET.ParseError) as exc:
                error = scene_error_message(exc)
                error_path = prompts / f'phase_{index}_error_{attempt + 1}.txt'
                error_path.write_text(error, encoding='utf-8')
                if attempt == 2:
                    detail_path = response_path if raw is not None and response_path.is_file() else error_path
                    raise ValueError(f'Phase {index}: không tạo được cảnh hợp lệ sau 3 lần thử. '
                                     f'{error} Chi tiết: {detail_path.relative_to(output).as_posix()}') from exc
                feedback = scene_retry_feedback(raw, error)
                scene = None
        (output / f'phase_{index}.html').write_text(page, encoding='utf-8')
        if on_progress:
            on_progress('phases', done, len(selected))
    if plan_only:
        return None
    write_autoplay_index(script, output, fingerprint, background)
    return fingerprint


def validate_published(output, script, fingerprint, context, completed=None):
    """Validate immutable scene inputs and browser results before publishing/export."""
    if fingerprint != digest({'script': script, 'context': context, 'runtime': runtime_fingerprint(), 'version': VERSION}):
        raise ValueError('Art SVG không khớp phiên bản kịch bản/runtime.')
    for index, phase in enumerate(script['phases'][:completed], 1):
        cached = json.loads((output / f'phase_{index}.scene.json').read_text(encoding='utf-8'))
        if cached['fingerprint'] != fingerprint:
            raise ValueError('Art SVG scene không khớp fingerprint.')
        scene = validate_scene(cached['scene'], phase, script['assets'])
        page = (output / f'phase_{index}.html').read_text(encoding='utf-8')
        if (f'data-fingerprint="{fingerprint}"' not in page
                or not re.search(r'\bwindow\s*\.\s*renderAt\s*=', page)):
            raise ValueError('Art SVG thiếu HTML animation hợp lệ.')
        check_page(page, scene, phase, output, index, fingerprint)


def write_autoplay_index(script, output, fingerprint, background):
    entries = []
    for index, phase in enumerate(script['phases'], 1):
        page = output / f'phase_{index}.html'
        if page.is_file() and f'data-fingerprint="{fingerprint}"' in page.read_text(encoding='utf-8'):
            entries.append({'src': page.name, 'title': phase['name'], 'duration': phase['duration']})
    if not entries:
        return
    data = json.dumps(entries, ensure_ascii=False).replace('<', '\\u003c')
    source = '''<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-src 'self'">
<title>Art SVG animation</title><style>html,body,#stage{margin:0;width:100%;height:100%;overflow:hidden;background:BACKGROUND}
iframe{position:absolute;width:100%;height:100%;border:0;visibility:hidden}</style></head><body><div id="stage"></div>
<script type="application/json" id="data">DATA</script><script>
const phases=JSON.parse(document.getElementById('data').textContent),total=phases.reduce((s,p)=>s+p.duration,0);
const frames=phases.map(p=>{const f=document.createElement('iframe');f.title=p.title;f.sandbox='allow-scripts allow-same-origin';document.getElementById('stage').appendChild(f);return f});
let manual=false,origin=performance.now(),requested=0;
function draw(t){let start=0,i=0;while(i<phases.length-1&&t>=start+phases[i].duration){start+=phases[i].duration;i++}
frames.forEach((f,k)=>{if(k===i||k===i+1){if(!f.dataset.loaded){f.dataset.loaded='1';f.src=phases[k].src}}else if(f.dataset.loaded){f.src='about:blank';delete f.dataset.loaded}
f.style.visibility=k===i?'visible':'hidden'});frames[i].contentWindow.postMessage({t:t-start},'*')}
window.renderAt=function(t){manual=true;requested=Math.max(0,Math.min(total,t));draw(requested)};
frames.forEach(f=>f.addEventListener('load',()=>{if(manual)draw(requested)}));
function tick(now){if(manual)return;draw(((now-origin)/1000)%total);requestAnimationFrame(tick)}requestAnimationFrame(tick);
</script></body></html>'''
    (output / 'index.html').write_text(source.replace('BACKGROUND', background).replace('DATA', data), encoding='utf-8')
