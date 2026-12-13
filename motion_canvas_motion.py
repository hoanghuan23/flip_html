"""PNG and code-authored Motion Canvas scenes, checked before publication."""
import base64
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess
from motion_policy import MOTION_RULES, motion_checks
from scene_logic import REAL_WORLD_RULES

ROOT = Path(__file__).resolve().parent
ENGINE_ROOT = ROOT / 'skills/render-engine/motion-canvas'
VERSION = 'motion-canvas-v1'
SCRIPT_RULES = '''\nMOTION CANVAS + PNG: Plan each asset with render_mode: "png" or "code"
and render_reason explaining the choice for that specific subject's detail and motion.
For @named kit characters use render_mode png and animation_mode kit_media.
Use complete PNG poses and GIF motion from the style kit library; never assemble
body parts or redraw a named kit character with geometry.
Choose independently for other assets in EVERY style, including characters. The selected
style controls appearance, not the rendering method; ignore legacy style-wide code-only
or PNG-only restrictions. Preserve these per-asset choices during animation generation.
Screenplay x/y use top-left coordinates
on the 1920x1080 frame; convert to Motion Canvas positions [x-960,y-540]. Use PNG for detailed illustration, architecture,
plants and textured objects; use code for all text, numbers, chart marks, arrows and
simple geometry. Do not generate text or charts as pictures. Choose code also when a
shape must deform or be drawn progressively. Do not use SVG files, SVG markup or the
SVG component. Render everything in the Motion Canvas scene with TypeScript nodes.
Separate subjects and parts that move independently before generating images.
Keep a shared palette, line weight, camera perspective and subject scale across assets.
For PNG optionally declare image_size: [width,height], allowing the maximum planned zoom.
Keep pose anchors and visible bounds consistent; a rigid moving PNG is not walking.
Preserve source timings, voiceover, contacts and phase boundaries. Images are generated
once and reused across phases; a phase with only code must not call image generation.\n'''


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()


def runtime_fingerprint():
    sources = [Path(__file__), ENGINE_ROOT / 'runtime/adapter.js', ENGINE_ROOT / 'toolchain/build.mjs',
               ENGINE_ROOT / 'toolchain/package.json', ENGINE_ROOT / 'toolchain/package-lock.json',
               ROOT / 'frontend/scripts/check-motion-canvas.cjs', ROOT / 'png_assets.py',
               ROOT / 'frontend/scripts/motion-quality.cjs', ROOT / 'motion_policy.py', ROOT / 'scene_logic.py',
               ROOT / 'frontend/scripts/text-layout.cjs',
               ROOT / 'character_rigs.py', ENGINE_ROOT / 'runtime/rig.tsx', ENGINE_ROOT / 'runtime/rig-math.ts',
               ROOT / 'character_kits.py', ROOT / 'character_assets.py', ENGINE_ROOT / 'runtime/kit.tsx',
               ROOT / 'character_media.py', ENGINE_ROOT / 'runtime/media.tsx',
               *sorted((ROOT / 'frontend/public/fonts').glob('inter-*.woff2'))]
    return hashlib.sha256(b''.join(path.read_bytes() for path in sources)).hexdigest()


def scene_fingerprint(script, context, assets=()):
    from png_assets import normalize_assets
    script = normalize_assets(script, context)
    data = {'script': script, 'context': context, 'runtime': runtime_fingerprint(), 'version': VERSION}
    if assets:
        data['assets'] = assets
    return digest(data)


def load_assets(output):
    path = output / 'png_assets.json'
    return json.loads(path.read_text(encoding='utf-8'))['assets'] if path.is_file() else []


def illustration_overlays(output, phase):
    from backend.illustrations import uploaded_background
    rows = []
    for event in phase.get('illustration_events', []):
        row = dict(event)
        row['time'] = event.get('time', event.get('fraction', 0) * phase['duration'])
        if event['operation'] != 'hide':
            path, _ = uploaded_background(output, event['number'])
            row['src'] = 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode('ascii')
        rows.append(row)
    return sorted(rows, key=lambda row: row['time'])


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


def compile_scene(code, duration, output, *, assets=None, overlays=None, code_only=False, rigs=None, characters=None, media=None):
    if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file():
        raise OSError('Thiếu Motion Canvas. Chạy npm ci trong skills/render-engine/motion-canvas/toolchain/.')
    return run_tool(['node', str(ENGINE_ROOT / 'toolchain/build.mjs')],
                    payload={'code': code, 'duration': duration, 'output': str(output.resolve() / 'assets'),
                             'assets': assets or {}, 'overlays': overlays or [], 'codeOnly': code_only,
                             'rigs': rigs or {}, 'characters': characters or {}, 'media': media or {}})


def scene_prompt(script, index, context, previous, assets=(), characters=None, media=None):
    from render_style import code_only_script
    phase = script['phases'][index - 1]
    image_rules = ('\nAll screenplay assets use render_mode code. Draw them with native nodes and paths. '
                   'Do not import Img, @flip/assets or @flip/rig.\n'
                   if code_only_script(script) else
                   '\nAVAILABLE PNG ASSETS (use exact id with asset(id), no URLs):\n'
                   + json.dumps(list(assets), ensure_ascii=False)
                   + '\nPNG coordinates: size is source pixels; display_size is logical size. '
                     'visible_bbox is [left,top,right,bottom] of visible alpha in source pixels. '
                     'Use these bounds for scale, support/contact points and pose transitions. '
                     'Import {asset} from "@flip/assets"; use <Img src={asset("EXACT_ID")} .../>. '
                     'The asset helper returns an application-provided image. Do not redraw PNG subjects. '
                     'Uploaded backgrounds must be displayed full frame with preserved aspect ratio. '
                     'Illustration events are composed by the trusted runtime; reserve their specified bounds.\n')
    return ('Create ONE complete Motion Canvas TSX scene as JSON with exactly one field: code.\n'
            + context['skill'] + '\n' + context.get('engine_skill', '')
            + '\n'.join(context['references'].values())
            + '\nSTYLE:\n' + json.dumps(context['preset'], ensure_ascii=False)
            + '\nSCREENPLAY SUBJECT DEFINITIONS:\n' + json.dumps(script['assets'], ensure_ascii=False)
            + '\nASSET METHOD PRIORITY: Follow each screenplay asset render_mode, regardless of '
              'style-wide restrictions in legacy style instructions. Style controls visual appearance only. '
              'Draw code assets with native nodes; compose png assets from the supplied manifest.\n'
            + image_rules
            + ('''\nCOMPLETE CHARACTER KIT MEDIA API (use for every animation_mode kit_media asset):
Import {KitMedia, characterMedia} from '@flip/media'. Place one persistent
<KitMedia ref={actor} media={characterMedia("EXACT_ASSET_ID")}
cue="PLANNED_CUE_ID" height={340} position={[x,y]}/> for each character.
Its default key is subject:EXACT_ASSET_ID. Position is the image centre in
Motion Canvas coordinates. Never draw or assemble this character from parts.
For a still cue call actor().show("CUE_ID"); for a motion cue use
yield* actor().play("CUE_ID", seconds) for its full action window. Move the
KitMedia root concurrently when the character travels; frame playback supplies
the body movement. GIF playback is tied to the scene timeline and seekable.
The available cues for this phase are listed below. Use their exact IDs and
their planned time windows; do not substitute a static PNG for a motion cue.
AVAILABLE CHARACTER MEDIA:\n'''
               + json.dumps({key: {**value, 'cues': {cue_id: spec for cue_id, spec in value['cues'].items()
                                                    if cue_id in {cue.get('media_id') for cue in phase.get('character_media', [])}}}
                             for key, value in (media or {}).items()
                             if any(cue.get('assetId') == key for cue in phase.get('character_media', []))}, ensure_ascii=False)
               if media else '')
            + ('''\nSUPPLIED TEMPLATE CHARACTER API (takes priority over all geometry advice):
Import {KitCharacter, character} from '@flip/kit'. Every animation_mode template_kit
subject MUST use <KitCharacter ref={actor} character={character("EXACT_ID")}
preset="PLANNED_PRESET_ID" height={340} position={[x,y]}/>.
This supplies key="subject:EXACT_ID"; it IS the checked subject root. Do not add
a parent or another instance with that same key. For a crowd, keep one primary
KitCharacter with that key and give every extra instance a unique explicit key
(for example key="crowd:EXACT_ID:2"). Attach extra instances beneath the primary
KitCharacter when the whole crowd must move as one checked target.
Position is the GROUND POINT in centre-based
canvas coordinates, not the body/image centre. For a running scene, locate the actual
track surface in the background and place the ground point inside a running lane,
below the grass, wall and spectator seating. Do not blindly reuse an old character
centre as a foot anchor. Keep the background pan active throughout a tracking shot.
Height is final screen pixels. All PNG parts, calibrated pivots,
running gait and shoe clearance are managed by the trusted runtime. Do not draw,
regenerate, rebuild, or directly import the template part images.
yield* actor().run(seconds,{cadence:2.5,endCadence:3.2,lean:0.075});
// cadence is complete left/right cycles per second; lean is radians.
run works in place for tracking cameras; animate actor().position concurrently
with all() if the runner moves within the frame. Run throughout every running
interval, including acceleration and the final seconds; never do one morph then
waitFor the rest of a running scene. Retain measured duration and source actions;
extend the continuous gait through holds only when the phase says still running.
yield* actor().jump(seconds,{height:140}); // screen pixels above the ground
// jump supplies an arc, folded leg PNGs and arm balance, followed by run landing.
// Translate position.x concurrently to cross the actual obstacle. Do NOT animate
// root y for the same jump: the component already supplies vertical clearance.
yield* actor().poseTo('PLANNED_PRESET_ID',seconds); // stop/celebrate, same view
yield* actor().laugh(seconds); // shoulder/head laughter using the planned front face
Choose the phase's initial preset explicitly; defaultPreset belongs to the whole
screenplay. Front/side view changes require an editorial cut with the appropriate
initial preset, not a physical poseTo across views. Do not run with a front preset.
Join all action generators and keep each jump/pose transition in its action window.
SUPPLIED CHARACTERS (only these presets and kits are available):\n'''
               + json.dumps({key: {field: value[field] for field in ('assetId', 'defaultPreset', 'presets', 'kits')}
                             for key, value in (characters or {}).items()}, ensure_ascii=False)
               if characters else '')
            + '\nScreenplay positions are top-left coordinates: convert [x,y] to [x-960,y-540].\n'
            + '\nCURRENT PHASE (timings already aligned to measured narration):\n' + json.dumps(phase, ensure_ascii=False)
            + ('\nPREVIOUS VALIDATED SCENE CODE (preserve recurring subject appearances):\n' + previous if previous else '')
            + REAL_WORLD_RULES + MOTION_RULES
            + ('''\nILLUSTRATED CHARACTER RIG API (@flip/rig):
Import {RiggedCharacter, rig} from '@flip/rig'. For each animation_mode rigged_png
use <RiggedCharacter ref={actor} rig={rig("EXACT_CHARACTER_ID","EXACT_VIEW")}
height={screenHeight} position={[x,y]}/>; the component supplies key subject:ID.
Its position is the GROUND MIDPOINT, not the old image centre. Convert screenplay
centres using the character height and actual foot contact. Available views are
the rig:VIEW poses in the PNG manifest. All coordinates below are parent-space
Motion Canvas coordinates; height is final screen pixels.
rig_capabilities on each preview lists the supported actions; the painted layers
are merged according to the screenplay. Use only those capabilities. Do not invent
extra motions or split the images again. Head follows torso; hands follow forearms.
yield* actor().walkTo([x,y],seconds); // alternating legs + planted feet
yield* actor().poseTo('bend',seconds); // feet stay planted
yield* actor().poseTo('sit',seconds,{seat:[x,y]}); // actual pelvis/seat contact
yield* actor().poseTo('stand',seconds);
yield* actor().reachTo('L' or 'R',[x,y],seconds);
actor().attach(prop(),'L' or 'R'); actor().release(prop()); // grasp/release cues
For sit you may supply feet:{L:[x,y],R:[x,y]} for the actual support points.
Do not import master/part PNGs and reconstruct the character manually, draw code
substitutes, stretch limbs, or replace physical morphs with full-body poses.
Place all physical character action inside its existing action window.\n'''
               if any(a.get('animation_mode') == 'rigged_png' for a in script['assets']) else '')
            + '\nMOTION CHECKS:\n' + json.dumps(motion_checks(script, index), ensure_ascii=False)
            + '\nFor every checked target use exactly one persistent root with key="subject:EXACT_ID". '
              'For template_kit, rigged_png or kit_media, the trusted component itself supplies this root; '
              'do not wrap it in another node with the same key. All other instances need unique explicit keys. '
              'Put its visible geometry and joint children inside that root. Animate that root for rigid motion '
              'and its connected child parts/geometry for articulated motion. Keep these nodes attached and '
              'visible during the action; do not recreate static poses or move an unrelated marker to pass checks. '
              'Checks sample the action window and reject opacity-only changes and rigid-only articulated actions. '
              'These requirements override old screenplay wording about fading between physical poses.\n'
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
            'style-src \'unsafe-inline\'; font-src data:; connect-src \'none\'; img-src data:; media-src \'none\';">'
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


def check_page(page, phase, output, *, screenshot=None, motion=None):
    result = run_tool(['node', str(ROOT / 'frontend/scripts/check-motion-canvas.cjs')],
                      payload={'html': page, 'root': str(output.resolve()), 'duration': phase['duration'],
                               'motionChecks': motion or [],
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
    from png_assets import embedded_assets, normalize_assets
    script = normalize_assets(script, context)
    assets = load_assets(output)
    embedded_assets(output, assets)
    from character_kits import load_characters
    load_characters(output, script, context, assets)
    from character_media import load_media
    load_media(output, script, assets)
    from character_rigs import load_rigs
    rigs = load_rigs(output, expected=assets) if any(a.get('animation_mode') == 'rigged_png' for a in script['assets']) else {}
    if any(a.get('animation_mode') == 'rigged_png' for a in script['assets']) and not rigs:
        raise ValueError('Thiếu bộ ảnh/khớp nhân vật đã kiểm tra.')
    if fingerprint != scene_fingerprint(script, context, assets):
        raise ValueError('Motion Canvas: kịch bản hoặc runtime đã thay đổi.')
    for index, phase in enumerate(script['phases'][:completed], 1):
        validate_phase(output, index, phase, fingerprint)


def build_preview(script, output, request, *, style_context=None, on_progress=None,
                  resume=True, redo=False, phase_number=None, plan_only=False, **kwargs):
    from plant_kurzge import validate, extract_json
    from render_style import code_only_script
    from token_usage import phase_usage
    from generate_kurzge import write_index
    from png_assets import PNGAssetLibrary, normalize_assets, write_asset_prompts, embedded_assets, image_specs
    output = Path(output)
    errors = validate(script)
    if errors:
        raise ValueError('Kịch bản không hợp lệ: ' + '; '.join(errors))
    if not style_context:
        raise ValueError('Motion Canvas cần phong cách đồ họa đã chọn để dựng cảnh.')
    context = style_context
    script = normalize_assets(script, context)
    output.mkdir(parents=True, exist_ok=True)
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
    if plan_only:
        write_asset_prompts(script, output, context)
        from character_kits import prepare_characters
        assets, characters = prepare_characters(script, context, output)
        media = {}
    else:
        assets = PNGAssetLibrary(script, output, style_context=context, on_progress=on_progress).prepare().metadata
        from character_kits import load_characters
        characters = load_characters(output, script, context, assets)
        from character_media import load_media
        media = load_media(output, script, assets)
    images = embedded_assets(output, assets)
    from character_rigs import load_rigs
    rigs = (load_rigs(output, expected=assets) if not plan_only and
            any(a.get('animation_mode') == 'rigged_png' for a in script['assets']) else {})
    fingerprint = scene_fingerprint(script, context, assets)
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
        reference_index = phase.get('branch_from')
        if reference_index:
            try:
                previous = validate_phase(output, reference_index, script['phases'][reference_index - 1], fingerprint)
            except (OSError, ValueError, KeyError):
                previous = None
        prompt_assets = assets if not plan_only else [
            {'id': aid, 'pose': pose, 'display_size': [asset['width'], asset['height']]}
            for asset in image_specs(script) for aid, pose in [(asset['id'], asset['base_pose']),
                *((p['id'], p['description']) for p in asset['poses'])]]
        prompt = scene_prompt(script, index, context, previous, prompt_assets, characters, media)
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
                overlays = illustration_overlays(output, phase)
                if images or overlays or media:
                    compiled = compile_scene(code, phase['duration'], output, assets=images, overlays=overlays,
                                             **({'rigs': rigs} if rigs else {}),
                                             **({'characters': characters} if characters else {}), media=media)
                else:
                    compiled = compile_scene(code, phase['duration'], output,
                                             code_only=code_only_script(script))
                (output / f'phase_{index}.compile.json').write_text(json.dumps(compiled), encoding='utf-8')
                bundle = compiled['bundle']
                page = scene_page(phase, bundle, fingerprint)
                if on_progress:
                    on_progress('checking', index - 1, len(script['phases']))
                report = check_page(page, phase, output, motion=motion_checks(script, index))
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
