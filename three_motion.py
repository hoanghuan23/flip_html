"""Build, check and publish immutable Three.js scenes from validated JSON plans."""
import copy
import hashlib
import html
import json
from pathlib import Path
import re
import shutil
import subprocess

from three_schema import ROOT, VERSION, catalog_snapshot, digest, validate_script as validate_legacy_script


def validate_script(script, catalog=None):
    if script.get('schema_version') == 'three-motion-v2':
        from three_v2_schema import validate_script as validate_v2
        return validate_v2(script, catalog)
    return validate_legacy_script(script, catalog)


def runtime_fingerprint():
    paths = [ROOT / p for p in ('three_motion.py', 'three_schema.py',
             'skills/render-engine/three-motion/runtime.js', 'skills/render-engine/three-motion/environment.js',
             'frontend/scripts/build-three-motion.mjs',
             'frontend/scripts/check-three-motion.cjs', 'frontend/package-lock.json',
             'three_v2_schema.py', 'three_planner.py', 'three_highlights.py', 'three_cues.py',
             'skills/render-engine/three-motion/v2/geometry.js',
             'skills/render-engine/three-motion/v2/runtime.js',
             'frontend/scripts/prepare-procedural-model.mjs')]
    return hashlib.sha256(b''.join(p.read_bytes() for p in paths)).hexdigest()


def run_tool(command, *, payload=None, timeout=120):
    try:
        result = subprocess.run(command, input=json.dumps(payload, ensure_ascii=False, allow_nan=False),
                                cwd=ROOT, text=True, encoding='utf-8', capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise ValueError('Three.js: quá thời gian dựng hoặc kiểm tra cảnh.') from error
    if result.returncode:
        raise ValueError('Three.js: ' + result.stderr.strip()[-4500:])
    try:
        return json.loads(result.stdout)
    except ValueError as error:
        raise ValueError('Three.js: công cụ không trả JSON hợp lệ.') from error


def scene_fingerprint(script, context, assets=None):
    return digest({'script': script, 'context': context, 'model': assets or context['model_catalog'], 'renderer': script.get('schema_version', VERSION)})


def load_assets(output):
    return json.loads((output / 'model_assets.json').read_text(encoding='utf-8'))


def prepare_assets(output, context, script=None):
    if script and script.get('schema_version') == 'three-motion-v2':
        assembly = script['assembly']
        identity = digest(assembly)
        try:
            catalog = load_assets(output)
            path = output / catalog['file']
            if (catalog.get('assembly_sha256') == identity
                    and re.fullmatch(r'assets/model-[a-f0-9]{64}\.glb', catalog['file'])
                    and hashlib.sha256(path.read_bytes()).hexdigest() == catalog['sha256']):
                write_json(output / 'assembly.json', assembly)
                context['model_catalog'] = copy.deepcopy(catalog)
                return catalog
        except (OSError, ValueError, KeyError):
            pass
        catalog = run_tool(['node', str(ROOT / 'frontend/scripts/prepare-procedural-model.mjs')], payload={
            'assembly': assembly, 'assembly_sha256': identity, 'output': str(output.resolve())})
        write_json(output / 'assembly.json', assembly)
        write_json(output / 'model_assets.json', catalog)
        context['model_catalog'] = copy.deepcopy(catalog)
        return catalog
    catalog = copy.deepcopy(context['model_catalog'])
    filename = f"assets/model-{catalog['sha256']}.glb"
    destination = output / filename
    # Existing snapshot copies are self-contained even if the library later changes.
    if not destination.exists():
        source = (ROOT / catalog['file']).resolve()
        if not source.is_relative_to((ROOT / 'assets/models').resolve()):
            raise ValueError('Mô hình nằm ngoài thư viện.')
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    if hashlib.sha256(destination.read_bytes()).hexdigest() != catalog['sha256']:
        raise ValueError('Mô hình không khớp revision đã chọn.')
    catalog['file'] = filename
    write_json(output / 'model_assets.json', catalog)
    return catalog


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    temporary.replace(path)


def scene_page(phase, bundle, fingerprint, catalog):
    version = catalog.get('schema_version', VERSION)
    data = json.dumps({'phase': phase, 'catalog': catalog, 'renderer': version, 'fingerprint': fingerprint},
                      ensure_ascii=False, allow_nan=False).replace('<', '\\u003c')
    import base64
    fonts = ''
    for index, font in enumerate(sorted((ROOT / 'frontend/public/fonts').glob('inter-*.woff2'))):
        encoded = base64.b64encode(font.read_bytes()).decode()
        # Restrict subsets so the last @font-face cannot shadow Vietnamese glyphs.
        unicode = ('U+0102-0103,U+0110-0111,U+0128-0129,U+0168-0169,U+01A0-01A1,U+01AF-01B0,U+0300-0301,U+0303-0304,U+0308-0309,U+0323,U+0329,U+1EA0-1EF9,U+20AB'
                   if 'vietnamese' in font.name else 'U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD')
        fonts += f'@font-face{{font-family:Inter;src:url(data:font/woff2;base64,{encoded});font-weight:100 900;unicode-range:{unicode};}}'
    return ('<!doctype html><html lang="vi"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'self\' \'unsafe-inline\'; '
            'style-src \'unsafe-inline\'; font-src data:; connect-src \'none\'; img-src data:; media-src \'none\';">'
            '<title>' + html.escape(phase['name']) + '</title><style>' + fonts
            + 'html,body,#stage{margin:0;width:100%;height:100%;overflow:hidden;background:' + ('#ffffff' if version == 'three-motion-v2' else '#b5d4e1') + '}</style>'
            '<script type="application/json" id="scene-data">' + data + '</script></head><body>'
            '<div id="stage" data-renderer="' + version + '" data-fingerprint="' + fingerprint + '"></div>'
            '<script>window.__threeScene=JSON.parse(document.getElementById("scene-data").textContent);'
            'window.previewReady=new Promise((resolve,reject)=>{window.__threeResolve=resolve;window.__threeReject=reject});'
            'window.renderAt=function(t){return window.previewReady.then(()=>window.renderAt(t))};'
            'window.addEventListener("error",e=>{window.__threeReject(Error(e.message));parent.postMessage({type:"preview-error",message:e.message},"*")});'
            '</script><script src="' + bundle + '"></script>'
            '<script>window.previewReady.then(window.__threeResolve,window.__threeReject);</script></body></html>')


def artifact_hash(output, page, plan, bundle):
    return digest({'page': page, 'plan': plan, 'bundle': hashlib.sha256((output / bundle).read_bytes()).hexdigest()})


def check_page(page, phase, output, *, screenshot=None, screenshot_time=None):
    catalog = load_assets(output)
    report = run_tool(['node', str(ROOT / 'frontend/scripts/check-three-motion.cjs')], payload={
        'html': page, 'root': str(output.resolve()), 'duration': phase['duration'],
        'expectedParts': list(catalog['parts']), 'renderer': catalog.get('schema_version', VERSION),
        'captureOnly': bool(screenshot),
        'actions': phase['actions'], **({'screenshot': str(screenshot)} if screenshot else {}),
        **({'screenshotTime': screenshot_time} if screenshot_time is not None else {})}, timeout=180)
    if not report.get('passed'):
        raise ValueError('Three.js: ' + '; '.join(report.get('errors', ['Browser check failed'])))
    return report


def validate_phase(output, index, phase, fingerprint, catalog):
    saved = json.loads((output / f'phase_{index}.scene.json').read_text(encoding='utf-8'))
    report = json.loads((output / f'phase_{index}.check.json').read_text(encoding='utf-8'))
    plan = json.loads((output / f'phase_{index}.plan.json').read_text(encoding='utf-8'))
    page = (output / f'phase_{index}.html').read_text(encoding='utf-8')
    bundle = saved['bundle']
    if not isinstance(bundle, str) or not re.fullmatch(r'assets/three-motion-[a-f0-9]{24}\.js', bundle):
        raise ValueError('Đường dẫn bundle Three.js không hợp lệ.')
    if (saved.get('fingerprint') != fingerprint or report.get('fingerprint') != fingerprint
            or not report.get('passed') or saved.get('phase') != phase or plan != phase
            or page != scene_page(phase, bundle, fingerprint, catalog)
            or report.get('artifact') != artifact_hash(output, page, plan, bundle)):
        raise ValueError('Three.js: phase/plan/bundle đã thay đổi sau kiểm tra.')
    return saved


def validate_published(output, script, fingerprint, context, completed=None):
    catalog = load_assets(output)
    expected = {**context['model_catalog'], 'file': catalog['file']}
    if catalog != expected or not re.fullmatch(r'assets/model-[a-f0-9]{64}\.glb', catalog['file']):
        raise ValueError('Catalog không khớp mô hình của snapshot.')
    if hashlib.sha256((output / catalog['file']).read_bytes()).hexdigest() != catalog['sha256']:
        raise ValueError('Mô hình snapshot đã thay đổi.')
    if script.get('schema_version') == 'three-motion-v2':
        assembly = json.loads((output / 'assembly.json').read_text(encoding='utf-8'))
        if assembly != script['assembly'] or digest(assembly) != catalog.get('assembly_sha256'):
            raise ValueError('Bản thiết kế snapshot đã thay đổi.')
    errors = validate_script(script, catalog)
    if errors:
        raise ValueError('; '.join(errors))
    if scene_fingerprint(script, context, catalog) != fingerprint:
        raise ValueError('Kịch bản/mô hình không khớp snapshot.')
    for index, phase in enumerate(script['phases'][:completed], 1):
        validate_phase(output, index, phase, fingerprint, catalog)
        audio = phase.get('audio')
        if phase.get('voiceover') and not audio:
            raise ValueError('Cảnh có lời đọc nhưng thiếu audio.')
        if audio:
            from backend.narration import probe_audio
            path = (output / audio['src']).resolve()
            if (not path.is_relative_to((output / 'assets/audio').resolve())
                    or hashlib.sha256(path.read_bytes()).hexdigest() != audio['sha256']
                    or abs(probe_audio(path) - audio['duration']) > .01
                    or audio['duration'] > phase['duration'] + .01):
                raise ValueError('Audio đã thay đổi sau khi kiểm tra cảnh 3D.')


def publish_phases(script, output, context, *, bundle, on_progress=None, changed_index=None, selected=None):
    """Check before replacing pages. Reuse other phases' bundle bytes on edits."""
    from generate_kurzge import write_index
    catalog = load_assets(output)
    errors = validate_script(script, catalog)
    if errors:
        raise ValueError('; '.join(errors))
    fingerprint = scene_fingerprint(script, context, catalog)
    write_json(output / 'kich_ban.json', script)
    write_json(output / 'assets.meta.json', {'fingerprint': fingerprint, 'renderer': script.get('schema_version', VERSION)})
    for index, phase in enumerate(script['phases'], 1):
        if selected is not None and index not in selected:
            continue
        previous = output / f'phase_{index}.scene.json'
        phase_bundle = (json.loads(previous.read_text())['bundle']
                        if changed_index is not None and index != changed_index and previous.exists() else bundle)
        page = scene_page(phase, phase_bundle, fingerprint, catalog)
        if on_progress:
            on_progress('checking', index - 1, len(script['phases']))
        report = check_page(page, phase, output)
        report.update(fingerprint=fingerprint, artifact=artifact_hash(output, page, phase, phase_bundle))
        write_json(output / f'phase_{index}.plan.json', phase)
        write_json(output / f'phase_{index}.scene.json', {'phase': phase, 'bundle': phase_bundle, 'fingerprint': fingerprint})
        write_json(output / f'phase_{index}.check.json', report)
        temporary = output / f'phase_{index}.html.tmp'
        temporary.write_text(page, encoding='utf-8')
        temporary.replace(output / f'phase_{index}.html')
        if on_progress:
            on_progress('phases', index, len(script['phases']))
    prefix = 0
    for index, phase in enumerate(script['phases'], 1):
        try:
            validate_phase(output, index, phase, fingerprint, catalog)
            prefix = index
        except (OSError, ValueError, KeyError):
            break
    write_index({**script, 'phases': script['phases'][:prefix]}, output, fingerprint)
    return fingerprint


def build_preview(script, output, request, *, style_context, on_progress=None, resume=True,
                  redo=False, phase_number=None, plan_only=False, **kwargs):
    from backend.narration import prepare_narration
    if script.get('schema_version') == 'three-motion-v2':
        from three_v2_schema import Screenplay
    else:
        from three_schema import Screenplay
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    context = copy.deepcopy(style_context)
    if script.get('schema_version') != context.get('schema_version', VERSION):
        raise ValueError('Kịch bản không khớp phiên bản phong cách 3D. Hãy tạo lại kịch bản.')
    if phase_number is not None and (type(phase_number) is not int or not 1 <= phase_number <= len(script.get('phases', []))):
        raise ValueError('Số phase không hợp lệ.')
    errors = validate_script(script, context.get('model_catalog'))
    if errors:
        raise ValueError('; '.join(errors))
    # Materialize defaults once; pages and checks share exactly this plan.
    script = Screenplay.model_validate(script).model_dump(mode='json', by_alias=True, exclude_none=True)
    write_json(output / 'render_config.json', context)
    if plan_only:
        write_json(output / 'kich_ban.json', script)
        return None
    catalog = prepare_assets(output, context, script)
    write_json(output / 'render_config.json', context)
    cache_root = output.parent.parent if output.parent.name == 'previews' else output.parent
    prepare_narration(script, output, cache_root / 'audio_cache', on_progress)
    fingerprint = scene_fingerprint(script, context, catalog)
    if resume and not redo:
        try:
            validate_published(output, script, fingerprint, context)
            return fingerprint
        except (OSError, ValueError, KeyError):
            pass
    compiled = run_tool(['node', str(ROOT / 'frontend/scripts/build-three-motion.mjs')], payload={
        'model': str((output / catalog['file']).resolve()), 'output': str((output / 'assets').resolve()),
        'renderer': script.get('schema_version', VERSION)})
    return publish_phases(script, output, context, bundle=compiled['bundle'], on_progress=on_progress,
                          selected={phase_number} if phase_number is not None else None)
