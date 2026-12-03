"""Code-only Motion Canvas scenes, compiled and checked before publication."""
import base64
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parent
ENGINE_ROOT = ROOT / 'skills/render-engine/motion-canvas'
VERSION = 'motion-canvas-v1'
SCRIPT_RULES = '''\nMOTION CANVAS: All visuals will be authored as 2D geometry, paths and text in code.
Plan concrete subjects and physical actions, not PNG assets or mandatory HUDs.
Preserve explicit source timings and voiceover. Do not request external pictures,
uploaded illustrations, stock footage or image generation.\n'''


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()


def runtime_fingerprint():
    sources = [Path(__file__), ENGINE_ROOT / 'runtime/adapter.js', ENGINE_ROOT / 'toolchain/build.mjs',
               ENGINE_ROOT / 'toolchain/package.json', ENGINE_ROOT / 'toolchain/package-lock.json',
               ROOT / 'frontend/scripts/check-motion-canvas.cjs',
               *sorted((ROOT / 'frontend/public/fonts').glob('inter-*.woff2'))]
    return hashlib.sha256(b''.join(path.read_bytes() for path in sources)).hexdigest()


def reject_raster_inputs(script, output):
    manifest = output / 'references.json'
    if ((manifest.is_file() and json.loads(manifest.read_text(encoding='utf-8')))
            or any(phase.get('background_image') is not None or phase.get('illustration_events')
                   for phase in script['phases'])):
        raise ValueError('Motion Canvas dựng toàn bộ bằng code. Hãy bỏ ảnh đính kèm và tham chiếu ảnh trước khi tạo.')


def run_tool(command, *, payload=None, timeout=120):
    try:
        result = subprocess.run(command, input=json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                                cwd=ROOT, text=True, encoding='utf-8', capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('Motion Canvas: quá thời gian biên dịch hoặc kiểm tra cảnh.') from exc
    if result.returncode:
        raise ValueError('Motion Canvas: ' + result.stderr.strip()[-4500:])
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise ValueError('Motion Canvas: công cụ không trả kết quả JSON hợp lệ.') from exc


def compile_scene(code, duration, output):
    if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file():
        raise OSError('Thiếu Motion Canvas. Chạy npm ci trong skills/render-engine/motion-canvas/toolchain/.')
    return run_tool(['node', str(ENGINE_ROOT / 'toolchain/build.mjs')],
                    payload={'code': code, 'duration': duration, 'output': str(output.resolve() / 'assets')})


def scene_prompt(script, index, context, previous):
    phase = script['phases'][index - 1]
    return ('Create ONE complete Motion Canvas TSX scene as JSON with exactly one field: code.\n'
            + context['skill'] + '\n' + context.get('engine_skill', '')
            + '\n'.join(context['references'].values())
            + '\nSTYLE:\n' + json.dumps(context['preset'], ensure_ascii=False)
            + '\nSCREENPLAY SUBJECT DEFINITIONS:\n' + json.dumps(script['assets'], ensure_ascii=False)
            + '\nCURRENT PHASE (timings already aligned to measured narration):\n' + json.dumps(phase, ensure_ascii=False)
            + ('\nPREVIOUS VALIDATED SCENE CODE (preserve recurring subject appearances):\n' + previous if previous else '')
            + '\nDraw the actual subjects and articulate their scripted actions. Return the complete JSON only.\n')


def scene_page(phase, bundle, fingerprint):
    fonts = []
    for subset in ('vietnamese', 'latin'):
        data = base64.b64encode((ROOT / f'frontend/public/fonts/inter-{subset}.woff2').read_bytes()).decode()
        fonts.append("@font-face{font-family:Inter;font-style:normal;font-weight:100 900;src:url(data:font/woff2;base64,"
                     + data + ") format('woff2');}")
    # Vietnamese font includes all glyphs used by the local title; load both explicitly before scene setup.
    fonts[0] = fonts[0].replace(';}', ';unicode-range:U+0102-0103,U+0110-0111,U+0128-0129,U+0168-0169,U+01A0-01A1,U+01AF-01B0,U+0300-0301,U+0303-0304,U+0308-0309,U+0323,U+0329,U+1EA0-1EF9,U+20AB;}')
    data = json.dumps({'phase': phase, 'renderer': VERSION, 'fingerprint': fingerprint}, ensure_ascii=False).replace('<', '\\u003c')
    return ('<!doctype html><html lang="vi"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'self\' \'unsafe-inline\'; '
            'style-src \'unsafe-inline\'; font-src data:; connect-src \'none\'; img-src \'none\'; media-src \'none\';">'
            '<title>' + html.escape(phase['name']) + '</title><style>' + ''.join(fonts)
            + 'html,body,#stage{margin:0;width:100%;height:100%;overflow:hidden;background:#f8fafc}</style>'
            '<script type="application/json" id="scene-data">' + data + '</script>'
            '</head><body><div id="stage" data-renderer="' + VERSION + '" data-fingerprint="' + fingerprint + '"></div>'
            '<script>window.previewReady=new Promise((resolve,reject)=>{window.__motionResolve=resolve;window.__motionReject=reject});'
            'window.renderAt=function(t){return window.previewReady.then(()=>window.renderAt(t))};'
            'window.configureRender=function(c){return window.previewReady.then(()=>window.configureRender(c))};'
            'window.addEventListener("error",e=>{window.__motionReject(Error(e.message));parent.postMessage({type:"preview-error",message:e.message},"*")});'
            '</script><script src="' + bundle + '"></script><script>'
            'window.previewReady.then(window.__motionResolve,window.__motionReject);</script></body></html>')


def check_page(page, phase, output, *, screenshot=None):
    result = run_tool(['node', str(ROOT / 'frontend/scripts/check-motion-canvas.cjs')],
                      payload={'html': page, 'root': str(output.resolve()), 'duration': phase['duration'],
                               **({'screenshot': str(screenshot)} if screenshot else {})}, timeout=120)
    if not result.get('passed'):
        raise ValueError('Motion Canvas: ' + '; '.join(result.get('errors', ['Browser check failed'])))
    return result


def artifact_hash(output, page, code, bundle):
    return digest({'page': page, 'code': code, 'bundle': hashlib.sha256((output / bundle).read_bytes()).hexdigest()})


def validate_phase(output, index, phase, fingerprint):
    saved = json.loads((output / f'phase_{index}.scene.json').read_text(encoding='utf-8'))
    report = json.loads((output / f'phase_{index}.check.json').read_text(encoding='utf-8'))
    page = (output / f'phase_{index}.html').read_text(encoding='utf-8')
    source = (output / f'phase_{index}.tsx').read_text(encoding='utf-8')
    if not isinstance(saved, dict) or not isinstance(report, dict):
        raise ValueError('Motion Canvas: metadata của phase không hợp lệ.')
    bundle = saved['bundle']
    if not isinstance(bundle, str) or not re.fullmatch(r'assets/motion-canvas-[a-f0-9]{24}\.js', bundle):
        raise ValueError('Đường dẫn bundle Motion Canvas không hợp lệ.')
    if (saved['fingerprint'] != fingerprint or not report.get('passed') or saved['code'] != source
            or saved.get('phase') != phase or report.get('fingerprint') != fingerprint
            or page != scene_page(phase, bundle, fingerprint)
            or report.get('artifact') != artifact_hash(output, page, source, bundle)):
        raise ValueError('Motion Canvas: phase/source/bundle không khớp lần dựng đã kiểm tra.')
    return source


def validate_published(output, script, fingerprint, context, completed=None):
    if fingerprint != digest({'script': script, 'context': context, 'runtime': runtime_fingerprint(), 'version': VERSION}):
        raise ValueError('Motion Canvas: kịch bản hoặc runtime đã thay đổi.')
    reject_raster_inputs(script, output)
    for index, phase in enumerate(script['phases'][:completed], 1):
        validate_phase(output, index, phase, fingerprint)


def build_preview(script, output, request, *, style_context=None, on_progress=None,
                  resume=True, redo=False, phase_number=None, plan_only=False, **kwargs):
    from plant_kurzge import validate, extract_json
    from token_usage import phase_usage
    from generate_kurzge import write_index
    output = Path(output)
    errors = validate(script)
    if errors:
        raise ValueError('Kịch bản không hợp lệ: ' + '; '.join(errors))
    if not style_context:
        raise ValueError('Motion Canvas cần phong cách đồ họa đã chọn để dựng cảnh.')
    context = style_context
    output.mkdir(parents=True, exist_ok=True)
    reject_raster_inputs(script, output)
    if not plan_only and not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file():
        raise ValueError('Thiếu Motion Canvas. Chạy npm ci trong skills/render-engine/motion-canvas/toolchain/.')
    if not plan_only and any(phase.get('voiceover') for phase in script['phases']):
        from backend.narration import prepare_narration
        cache_root = output.parent.parent if output.parent.name == 'previews' else output.parent
        prepare_narration(script, output, cache_root / 'audio_cache', on_progress)
        if on_progress:
            on_progress('synchronizing', len(script['phases']), len(script['phases']))
    (output / 'kich_ban.json').write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'render_config.json').write_text(json.dumps(context, ensure_ascii=False, indent=2), encoding='utf-8')
    fingerprint = digest({'script': script, 'context': context, 'runtime': runtime_fingerprint(), 'version': VERSION})
    (output / 'assets.meta.json').write_text(json.dumps({'fingerprint': fingerprint, 'renderer': VERSION}), encoding='utf-8')
    prompts = output / 'prompts'
    prompts.mkdir(exist_ok=True)
    selected = [phase_number] if phase_number else list(range(1, len(script['phases']) + 1))
    if any(type(index) is not int or not 1 <= index <= len(script['phases']) for index in selected):
        raise ValueError('Số phase không hợp lệ.')
    previous = None
    completed = 0
    for index in range(1, min(selected)):
        try:
            previous = validate_phase(output, index, script['phases'][index - 1], fingerprint)
        except (OSError, ValueError, KeyError):
            previous = None
    for index in selected:
        phase = script['phases'][index - 1]
        prompt = scene_prompt(script, index, context, previous)
        (prompts / f'phase_{index}.txt').write_text(prompt, encoding='utf-8')
        if plan_only:
            continue
        if resume and not redo:
            try:
                previous = validate_phase(output, index, phase, fingerprint)
                completed = index
                if on_progress:
                    on_progress('phases', completed, len(script['phases']))
                continue
            except (OSError, ValueError, KeyError):
                pass
        feedback = ''
        for attempt in range(1, 4):
            response_path = output / f'phase_{index}.response_{attempt}.txt'
            with phase_usage(phase['id']):
                raw = request(prompt + feedback)
            response_path.write_text(raw, encoding='utf-8')
            try:
                result = extract_json(raw)
                if not isinstance(result, dict) or set(result) != {'code'} or not isinstance(result['code'], str):
                    raise ValueError('Response must be a JSON object with exactly one code string')
                code = result['code']
                if on_progress:
                    on_progress('compiling', index - 1, len(script['phases']))
                compiled = compile_scene(code, phase['duration'], output)
                (output / f'phase_{index}.compile.json').write_text(json.dumps(compiled), encoding='utf-8')
                bundle = compiled['bundle']
                page = scene_page(phase, bundle, fingerprint)
                if on_progress:
                    on_progress('checking', index - 1, len(script['phases']))
                report = check_page(page, phase, output)
                saved = {'fingerprint': fingerprint, 'code': code, 'bundle': bundle, 'phase': phase}
                report.update(fingerprint=fingerprint, artifact=artifact_hash(output, page, code, bundle))
                # Publish the page last: partial snapshots must never expose unvalidated source.
                (output / f'phase_{index}.tsx').write_text(code, encoding='utf-8')
                (output / f'phase_{index}.scene.json').write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
                (output / f'phase_{index}.check.json').write_text(json.dumps(report), encoding='utf-8')
                target = output / f'phase_{index}.html'
                temporary = target.with_suffix('.tmp')
                temporary.write_text(page, encoding='utf-8')
                temporary.replace(target)
                previous = code
                break
            except (ValueError, KeyError) as error:
                detail = str(error)
                (prompts / f'phase_{index}_error_{attempt}.txt').write_text(detail, encoding='utf-8')
                if attempt == 3:
                    raise ValueError(f'Phase {index}: không dựng được Motion Canvas sau 3 lần thử. {detail}') from error
                feedback = '\nPREVIOUS RESPONSE:\n' + raw[-200000:] + '\nREPAIR THIS ERROR AND RETURN COMPLETE JSON:\n' + detail
        completed = index
        if on_progress:
            on_progress('phases', completed, len(script['phases']))
    if plan_only:
        return None
    # Only index a contiguous prefix of the current fingerprint.
    prefix = 0
    for index, phase in enumerate(script['phases'], 1):
        try:
            validate_phase(output, index, phase, fingerprint)
            prefix = index
        except (OSError, ValueError, KeyError):
            break
    write_index({**script, 'phases': script['phases'][:prefix]}, output, fingerprint)
    return fingerprint
