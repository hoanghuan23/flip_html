"""PNG and code-authored Motion Canvas scenes, checked before publication."""
import base64
import hashlib
import html
import json
import inspect
import io
import math
import os
from pathlib import Path
import re
import subprocess
from urllib.error import HTTPError, URLError
import contact_alignment as contacts
import whiteboard
from motion_policy import MOTION_RULES, motion_checks
from scene_logic import REAL_WORLD_RULES

ROOT = Path(__file__).resolve().parent
ENGINE_ROOT = ROOT / 'skills/render-engine/motion-canvas'
VERSION = 'motion-canvas-v1'
SCENE_ATTEMPTS = 3
RECOVERY_ATTEMPT = SCENE_ATTEMPTS + 1
SCRIPT_RULES = '''\nMOTION CANVAS + PNG: Choose independently for other assets within the style capabilities.
Record a short render_reason when choosing render_mode.
Motion Canvas uses native geometry for code layers, including charts and progressive drawing;
do not plan SVG dependencies. Plan x/y in top-left stage coordinates; the renderer converts them.
For an exceptional PNG zoom, image_size can request enough resolution for the closest view.\n'''


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()


def runtime_fingerprint():
    sources = [Path(__file__), ENGINE_ROOT / 'runtime/adapter.js', ENGINE_ROOT / 'toolchain/build.mjs',
               ENGINE_ROOT / 'toolchain/package.json', ENGINE_ROOT / 'toolchain/package-lock.json',
               ROOT / 'frontend/scripts/check-motion-canvas.cjs', ROOT / 'png_assets.py',
               ROOT / 'frontend/scripts/motion-quality.cjs', ROOT / 'motion_policy.py', ROOT / 'scene_logic.py',
               ROOT / 'render_style.py', ROOT / 'style_capabilities.py', ROOT / 'contact_alignment.py',
               ROOT / 'frontend/scripts/text-layout.cjs',
               ROOT / 'whiteboard.py', ROOT / 'character_media.py', ROOT / 'character_speech.py', ENGINE_ROOT / 'runtime/media.tsx',
               ENGINE_ROOT / 'runtime/cartoon.tsx', ROOT / 'cartoon_review.py',
               ROOT / 'backend/character_kit_artwork.py',
               ROOT / 'character_composition.py', ROOT / 'scene_design.py', ROOT / 'backend/character_kit/chat.py',
               ROOT / 'backend/character_kit/prompts.py', ROOT / 'backend/character_kit/motion_grid.py',
               ROOT / 'map_scene.py', ROOT / 'map_boundaries.py', ROOT / 'map_routes.py', ENGINE_ROOT / 'runtime/map.tsx',
               *sorted((ROOT / 'maps').glob('*.geojson')),
               *sorted((ROOT / 'frontend/public/fonts').glob('inter-*.woff2'))]
    return hashlib.sha256(b''.join(path.read_bytes() for path in sources)).hexdigest()


def scene_fingerprint(script, context, assets=(), *, runtime=None, version=VERSION):
    from png_assets import normalize_assets
    script = normalize_assets(script, context)
    data = {'script': script, 'context': context, 'runtime': runtime or runtime_fingerprint(), 'version': version,
            'reference_options': reference_options()}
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
            if whiteboard.active(phase):
                row['bounds'] = whiteboard.ILLUSTRATION.copy()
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


def compile_scene(code, duration, output, *, assets=None, overlays=None, code_only=False, media=None,
                  cartoon=False, presentation=None, map_data=None):
    if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file():
        raise OSError('Thiếu Motion Canvas. Chạy npm ci trong skills/render-engine/motion-canvas/toolchain/.')
    return run_tool(['node', str(ENGINE_ROOT / 'toolchain/build.mjs')],
                    payload={'code': code, 'duration': duration, 'output': str(output.resolve() / 'assets'),
                             'assets': assets or {}, 'overlays': overlays or [], 'codeOnly': code_only,
                             'media': media or {}, 'cartoon': cartoon, 'presentation': presentation,
                             'mapData': map_data})


def phase_resources(script, phase, context, assets, images, media, map_root=None):
    from render_style import code_only_script
    from style_capabilities import capabilities
    from character_speech import speech_patches
    from character_media import phase_media
    from map_scene import is_map_presentation, map_payload
    scoped = bool(capabilities(context))
    # Character frames and mouth patches belong only to the selected cues below;
    # their global cache entries have no phase_ids and must not leak into code scenes.
    ids = {row['id'] for row in assets if row.get('role') not in ('kit_media_frame', 'kit_media_mouth')
           and (not scoped or not row.get('phase_ids') or phase['id'] in row['phase_ids'])}
    definitions = phase_media(phase, media)
    for definition in definitions.values():
        for cue in definition['cues'].values():
            ids.update(cue['frames'])
            ids.update(speech_patches(cue))
    presentation = None
    if whiteboard.active(phase):
        presentation = whiteboard.resources(phase, assets, definitions)
        ids.add(presentation['background'])
    map_data = map_payload(script, phase, map_root) if is_map_presentation(context) and script.get('map') else None
    return {'assets': {aid: image for aid, image in images.items() if aid in ids},
            **({'presentation': presentation} if presentation else {}),
            'media': definitions, 'code_only': code_only_script(script, phase if scoped else None),
            **({'map_data': map_data} if map_data else {}),
            **({'cartoon': True} if context.get('visual_design_rules') else {})}


def scene_prompt(script, index, context, previous, assets=(), media=None, map_root=None):
    from render_style import code_only_script, scene_documents
    from scene_design import phase_layers
    from style_capabilities import contract
    from character_media import phase_media
    from map_scene import is_map_presentation, map_payload, planning_rules as map_planning_rules
    phase = script['phases'][index - 1]
    assets = [row for row in assets if not row.get('phase_ids') or phase['id'] in row['phase_ids']]
    visible = {aid for layer in phase_layers(script, phase) for aid in layer['asset_ids']}
    checks = motion_checks(script, index)
    stage_rules = ''
    if whiteboard.active(phase):
        hidden = {whiteboard.HOST, phase['stage']['background']}
        visible -= hidden
        checks = [check for check in checks if check['target'] not in hidden]
        assets = [a for a in assets if not hidden.intersection(a.get('asset_ids', [a['id']]))]
        phase = whiteboard.lesson_phase(phase)
        stage_rules = whiteboard.DRAW_RULES
    subjects = [asset for asset in script['assets'] if asset['id'] in visible]
    references, examples = scene_documents(context, phase, subjects)
    speaker = phase.get('png_speaker')
    used_media = {}
    speaking_poses = {}
    for aid, definition in phase_media(phase, media or {}).items():
        if stage_rules and aid == whiteboard.HOST:
            continue
        if aid == speaker:
            speaking_poses = {key: spec['description'] for key, spec in definition['cues'].items()}
            continue
        summaries = {}
        for cue_id, spec in definition['cues'].items():
            summaries[cue_id] = {key: value for key, value in spec.items() if key != 'speech'}
            if spec.get('speech'):
                summaries[cue_id]['speech'] = True
        used_media[aid] = {**definition, 'cues': summaries}
    image_rules = ('\nAll screenplay assets use render_mode code. Draw them with native nodes and paths. '
                   'Do not import Img or @flip/assets.\n'
                   if code_only_script(script, phase) else
                   '\nAVAILABLE PNG ASSETS (use exact id with asset(id), no URLs):\n'
                   + json.dumps([row for row in assets if not row.get('role', '').startswith('kit_media')], ensure_ascii=False)
                   + '\nPNG coordinates: size is source pixels; display_size is logical size. '
                     'visible_bbox is [left,top,right,bottom] of visible alpha in source pixels. '
                     'Use these bounds for scale, support/contact points and pose transitions. '
                     'Import {asset} from "@flip/assets"; use <Img src={asset("EXACT_ID")} .../>. '
                     'The asset helper returns an application-provided image. Do not redraw PNG subjects. '
                     'Uploaded backgrounds must be displayed full frame with preserved aspect ratio. '
                     'Illustration events are composed by the trusted runtime; reserve their specified bounds.\n')
    map_rules = ''
    if is_map_presentation(context) and script.get('map'):
        map_data = map_payload(script, phase, map_root)
        map_rules = ('\nMAP PRESENTATION map_v1. Import {MapBase, MapFeature, mapData} from "@flip/map". '
                     'The trusted map data is available to the compiler. Render MapBase first, then '
                     'MapFeature for only the feature_id listed in the phase show list. Use the same '
                     'view and projection for every map layer. Do not redraw roads, rivers, lakes or '
                     'zone polygons with approximate coordinates. Animate opacity, line drawing or '
                     'camera transforms around the trusted map components. For each traced boundary '
                     'show the annotation "Sơ đồ theo tuyến phố · © OpenStreetMap" and the cited source. '
                     'Import streetPoint from the same map module. For a vehicle on an osm_street_loop '
                     'use position={() => streetPoint(mapData, featureId, streetIndex, progress())}; '
                     'the zero-based index follows the source street order. Animate progress 0 to 1, '
                     'or 1 to 0 for reverse travel. Transform the map and vehicles together. Keep warning '
                     'icons offset from the vehicle, with a leader pointing to the boundary.\n'
                     + map_planning_rules() + '\nMAP DATA FOR THIS PHASE:\n'
                     + json.dumps({'view': map_data['view'], 'views': map_data['views'],
                                   'selected': map_data['selected'], 'source': map_data['source'],
                                   'boundaries': map_data['boundaries']}, ensure_ascii=False))
        if map_data.get('layout') == 'editorial':
            map_rules += ('\nEDITORIAL MAP RUNTIME: Import {MapStory,mapData} from "@flip/map". '
                          'Render exactly one <MapStory data={mapData} progress={progress}/> where progress is '
                          'a createSignal(0) animated to 1 within this phase. MapStory supplies the navy '
                          'left panel, light base map on the right, all selected geographic layers, cumulative '
                          'routes, dashed planned/solid operating styling and attribution. '
                          'Do not redraw the panel, roads or route geometry, or add MapBase/MapFeature again. '
                          'Pass key="subject:ASSET_ID" for the main code map asset when required by motion checks. '
                          'Optional zoom and pan props transform the shared geographic world only. '
                          'The runtime owns one global camera timeline across all phases. Do not animate camera '
                          'from content progress, do not reset camera at a phase boundary, and keep route, vehicle, '
                          'label and boundary animation independent from camera motion. '
                          'For a moving vehicle import routePoint. Put its keyed Node inside MapStory children '
                          'and set position={() => routePoint(mapData,"EXACT_FEATURE_ID",ride(),progress())}. '
                          'Animate ride 0 to 1 after/during the intended route reveal. Do not place the vehicle '
                          'in full-frame coordinates or draw stations for a route-only brief. '
                          'Retained routes start fully visible; revealed routes use progress. '
                          'All stage/card data is Python-provided, never replace mapData. '
                          'Keep other required subject roots separate for genuinely separate icons or overlays. '
                          'Use real changes of route progress/camera, not an opacity-only map animation.\n'
                          + json.dumps({key: map_data[key] for key in
                                        ('header', 'card', 'stage', 'retained', 'revealed')}, ensure_ascii=False))
    return ('Create ONE complete Motion Canvas TSX scene as JSON with exactly one field: code.\n'
            + context['skill'] + '\n' + context.get('engine_skill', '')
            + '\n' + references
            + (('\nIMPLEMENTATION EXAMPLES (adapt the technique to this screenplay):\n'
                + examples) if examples else '')
            + '\nSTYLE:\n' + json.dumps({k: v for k, v in context['preset'].items()
                                          if k not in ('references', 'examples', 'phase_topics',
                                                       'input_rules', 'planning_rules', 'assets_rules', 'review_rules',
                                                       'capabilities')}, ensure_ascii=False)
            + contract(context)
            + ('\nSTYLE REVIEW BEFORE RETURNING CODE:\n' + context['review_rules'] if context.get('review_rules') else '')
            + ('\nCARTOON DESIGN:\n' + context['visual_design_rules']
               + '\nFor repeated native graphics use named imports from @flip/cartoon. '
                 'CartoonText accepts Txt props and role title|value|label|note. '
                 'CartoonCard takes width, height, label, value, surface, outline and ink. '
                 'CartoonArrow takes from, to, color and optional strokeWidth. '
                 'CartoonIcon takes path, fill and optional stroke and strokeWidth. '
                 'All support key and the usual placement/opacity props. '
                 'Use the composition regions and common anchors when present. '
                 'Repeat the previous frame geometry at a continuous cut.\n'
               if context.get('visual_design_rules') else '')
            + ('\nCARTOON CHARACTER MOTION:\n' + context['character_motion_rules']
               if context.get('character_motion_rules') and any(
                   asset.get('category') == 'character' and asset.get('animation_mode') != 'kit_media'
                   for asset in subjects) else '')
            + '\nSCREENPLAY SUBJECT DEFINITIONS:\n' + json.dumps(subjects, ensure_ascii=False)
            + ('\nVIDEO-WIDE PRODUCTION INSTRUCTIONS (visual direction only):\n' + script['production_notes']
               if script.get('production_notes') else '')
            + '\nASSET METHOD PRIORITY: Follow the validated screenplay and style capabilities. '
              'Draw code assets with native nodes; compose png assets from the supplied manifest.\n'
            + map_rules
            + image_rules
            + ('\nNARRATED PNG: Render ' + speaker + ' using one KitMedia node from @flip/media with '
               'media={characterMedia("' + speaker + '")}, cue set to the initial pose below, and the planned height. '
               'The component is the subject root. Animate its transforms normally and call .show(cueId) at pose beats. '
               'Keep it visible while the character speaks. The runtime follows narration volume automatically. '
               'Use only these pose IDs: ' + json.dumps(speaking_poses, ensure_ascii=False)
               if speaking_poses else '')
            + ('\nIMAGE POSES: For image_pose actors use one persistent subject root and preloaded '
               'Img children with fixed sources for the planned pose IDs. Change the visible pose '
               'at the action beats within its window; keep the actor fully represented and hold the last pose. '
               'Use native transforms for travel and contact. Do not simulate articulation with a '
               'fade to empty space or replace the image character with code geometry.\n'
               if any(a.get('animation_mode') == 'image_pose' and a['id'] != speaker for a in subjects) else '')
            + ('''\nCOMPLETE CHARACTER KIT MEDIA API (use for every animation_mode kit_media asset):
Import {KitMedia, characterMedia} from '@flip/media'. Place one persistent
<KitMedia ref={actor} media={characterMedia("EXACT_ASSET_ID")}
cue="PLANNED_CUE_ID" height={340} position={[x,y]}/> for each character.
Its default key is subject:EXACT_ASSET_ID. Position is the image centre in
Motion Canvas coordinates. Never draw or assemble this character from parts.
For a still cue call actor().show("CUE_ID"); for a motion cue use
yield* actor().play("CUE_ID", seconds) for its full action window. Move the
KitMedia root concurrently when the character travels. Intermediate action beats
may change the root path or effects while the same motion cue keeps playing.
After the window ends, keep the last displayed frame and root state until the next
cue or planned hide. A narration tail is a hold; do not restart or stretch the motion.
KitMedia switches the reviewed static PNG frames according to the seekable
scene timeline. Keep the character as one layer and let KitMedia select the frames.
When a cue has speech, KitMedia selects its mouth PNG automatically using the
actual scene time and narration, including while playing or holding a body pose.
Keep the planned cues visible through the line and its ending hold.
For a locked shot preserve the preceding KitMedia height and root position for
a seated actor. Registration is already applied to frames and contact boards.
Do not compensate for a shorter silhouette during a nod or a raised hand during
a stretch. Keep the chair, floor and desk at their previous screen coordinates.
When a cue lists composition.external_assets, these objects are absent from
the actor PNGs and must be supplied by the listed scene layers. Align body,
hips, hands and feet with their actual supports/props in those assets; do not
draw a second bed, chair or traffic island. Preserve contact while switching
between lying, sitting and standing. Do not use the lowest visible pixel as
a floor anchor for a character lying on a bed or lowering its legs.
Composition version 2 is authoritative for each cue. Its included_assets are
already painted into the actor frames: NEVER draw another copy. Interactions
use fractions 0..1 of the cue window. At pickup, put-down, release or storage,
switch the scene object's visibility at precisely that ownership boundary;
there must be one visible copy, or none when owner=hidden. Do not use an old
mixed UI description to redraw a phone now owned by actor frames. Render text,
notifications and readable screen content as separate enlarged panels/effects,
not as overlays following the fingers. Preserve cue continuity start/end posture.
For composition.fixed_layer, KitMedia supplies every listed member as one
reviewed PNG. Never draw those members again. For full_frame=true use
height={1080} at [0,0] in the shared world. Apply any camera motion to that world.
When composition.static_composite is present, the supplied PNG is the ENTIRE
fixed foreground arrangement, including all its furniture and nearby props.
Use its actual landscape canvas/display_size to size and position the whole
group; old actor-only bounds do not describe its size. Do not render, draw or
load a separate asset for any included object, even if the original actions
mention it. Keep its pose and relative layout fixed. Pan/zoom the shared world
or camera, including the background, without animating the character's body.
Legacy synchronized scale/move actions on the members describe that single
camera transform. Combine presentation-only fade-ins into one reveal of the
whole group; do not create separate prop nodes for those presentation actions.
Use the supplied support reference and stable contact anchor for scene-owned
furniture. Keep it fixed when a character moves away from it.
For every separately drawn interacting object use its own persistent root with
key="subject:OBJECT_ID" and opacity={() => actor().sceneOpacity("OBJECT_ID")}.
Multiply that gate by any intentional opacity animation. This trusted gate follows
the displayed PNG frame and stays correct when seeking; do not approximate it
with a parallel fade. Do not wrap an entire mixed UI panel in this physical-object
gate; separate notifications and diagrams from the physical object first.
The available cues for this phase are listed below. Use their exact IDs and
their planned time windows; do not substitute a static PNG for a motion cue.
AVAILABLE CHARACTER MEDIA:\n'''
               + json.dumps(used_media, ensure_ascii=False)
               if used_media else '')
            + '\nScreenplay positions are top-left coordinates: convert [x,y] to [x-960,y-540].\n'
            + '\nCURRENT PHASE (timings already aligned to measured narration):\n' + json.dumps(phase, ensure_ascii=False)
            + '\nSHOT CONTRACT: scene_design establishes the complete composition before resources. '
              'Carry the preceding shot pose, scale and anchors through matching shot_id beats. '
              'Follow the planned timing of principal and supporting movements, reveals, holds and settling. '
              'render_plan gives the effective method for THIS phase; it overrides shared asset defaults. '
              'The PNG manifest maps physical image IDs to logical asset_ids and phase_ids. '
              'Use those exact physical IDs, including view/pose variants. A combined image replaces '
              'all its members; never draw them again. Code layers can share a world parent while '
              'independently moving children preserve the planned support/contact constraints. '
              'Use common signals/coordinates for interacting anchors, keep fixed layers fixed, '
              'and preserve depth order. Do not move a whole arrangement to simulate articulation. '
              'For action.via visit the intermediate states at evenly spaced fractions of its window. '
              'A returning action must visibly reach its intermediate state before returning.\n'
            + ('\nPREVIOUS VALIDATED SCENE CODE (preserve recurring subject appearances):\n' + previous if previous else '')
            + REAL_WORLD_RULES + MOTION_RULES
            + '\nMOTION CHECKS:\n' + json.dumps(checks, ensure_ascii=False)
            + '\nFor every checked target use exactly one persistent root with key="subject:EXACT_ID". '
            + ('For kit_media, the trusted component itself supplies this root; '
               'do not wrap it in another node with the same key. ' if used_media else '')
            + 'All other instances need unique explicit keys. '
              'Put its visible geometry and joint children inside that root. Animate that root for rigid motion '
              'and its connected child parts/geometry for articulated motion. Keep these nodes attached and '
              'visible during the action; do not recreate static poses or move an unrelated marker to pass checks. '
              'Checks sample the action window. Articulated actions need changing joint geometry '
              'or the planned, distinct image poses where image_pose is declared. '
              'These requirements override old screenplay wording about fading between physical poses.\n'
            + stage_rules
            + '\nDraw the actual subjects and articulate their scripted actions. Return the complete JSON only.\n')


def scene_page(phase, bundle, fingerprint, *, version=VERSION):
    fonts = []
    for subset in ('vietnamese', 'latin'):
        data = base64.b64encode((ROOT / f'frontend/public/fonts/inter-{subset}.woff2').read_bytes()).decode()
        fonts.append("@font-face{font-family:Inter;font-style:normal;font-weight:100 900;src:url(data:font/woff2;base64,"
                     + data + ") format('woff2');}")
    # Vietnamese font includes all glyphs used by the local title; load both explicitly before scene setup.
    fonts[0] = fonts[0].replace(';}', ';unicode-range:U+0102-0103,U+0110-0111,U+0128-0129,U+0168-0169,U+01A0-01A1,U+01AF-01B0,U+0300-0301,U+0303-0304,U+0308-0309,U+0323,U+0329,U+1EA0-1EF9,U+20AB;}')
    data = json.dumps({'phase': phase, 'renderer': version, 'fingerprint': fingerprint}, ensure_ascii=False).replace('<', '\\u003c')
    return ('<!doctype html><html lang="vi"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'self\' \'unsafe-inline\'; '
            'style-src \'unsafe-inline\'; font-src data:; connect-src \'none\'; img-src data:; media-src \'none\';">'
            '<title>' + html.escape(phase['name']) + '</title><style>' + ''.join(fonts)
            + 'html,body,#stage{margin:0;width:100%;height:100%;overflow:hidden;background:#f8fafc}</style>'
            '<script type="application/json" id="scene-data">' + data + '</script>'
            '</head><body><div id="stage" data-renderer="' + version + '" data-fingerprint="' + fingerprint + '"></div>'
            '<script>window.previewReady=new Promise((resolve,reject)=>{window.__motionResolve=resolve;window.__motionReject=reject});'
            'window.renderAt=function(t){return window.previewReady.then(()=>window.renderAt(t))};'
            'window.configureRender=function(c){return window.previewReady.then(()=>window.configureRender(c))};'
            'window.addEventListener("error",e=>{window.__motionReject(Error(e.message));parent.postMessage({type:"preview-error",message:e.message},"*")});'
            '</script><script src="' + bundle + '"></script><script>'
            'window.previewReady.then(window.__motionResolve,window.__motionReject);</script></body></html>')


class SceneCheckError(ValueError):
    def __init__(self, renderer, report):
        errors = report.get('errors') or ['Browser check failed']
        super().__init__(renderer + ': ' + '; '.join(errors))


def check_page(page, phase, output, *, screenshot=None, motion=None, text_checks=(), review_dir=None,
               contact_plan=None, request=None, screenshot_time=None, sample_times=(), renderer=VERSION,
               visual_review=None, cartoon_checks=False):
    targets = {'subject:' + m['actor'] for m in (contact_plan or {}).get('measurements', []) if m['occlusions']}
    speech = []
    if phase.get('audio'):
        for cue in phase.get('character_media', []):
            if cue.get('speech'):
                first = math.ceil(cue['start'] * 30 - 1e-7)
                middle = math.floor((cue['start'] + cue['end']) * 15)
                time = max(first, middle) / 30
                if time < cue['end']:
                    speech.append((f"subject:{cue['assetId']}", cue['media_id'], time))
    targets.update(key for key, _, _ in speech)
    if cartoon_checks:
        from script_analysis import requested_labels
        source = (phase.get('source') or {}).get('animation', phase.get('description', ''))
        text_checks = [*text_checks, *({'text': label, 'state': 'present'} for label in
                                    dict.fromkeys(requested_labels(source)) if label.strip())]
    png_speaker = f"subject:{phase['png_speaker']}" if phase.get('audio') and phase.get('png_speaker') else None
    if png_speaker:
        targets.add(png_speaker)
        end = min(phase['duration'], phase['audio']['duration'])
        sample_times = (*sample_times, *(end * fraction for fraction in (.15, .4, .65, .9)))
    result = run_tool(['node', str(ROOT / 'frontend/scripts/check-motion-canvas.cjs')],
                      payload={'html': page, 'root': str(output.resolve()), 'duration': phase['duration'],
                               'renderer': renderer,
                               'motionChecks': motion or [],
                               'textChecks': list(text_checks),
                               'sampleTimes': [*sample_times, *(time for _, _, time in speech)],
                               **({'contactTimes': contact_plan['times']} if contact_plan else {}),
                               'visualReviewTimes': [*(visual_review or {}).get('times', []),
                                                     *([0, phase['duration']] if cartoon_checks else [])],
                               **({'inspectionTargets': sorted(targets)} if targets else {}),
                               **({'reviewDir': str(review_dir)} if review_dir else {}),
                               **({'screenshot': str(screenshot), 'screenshotTime': screenshot_time} if screenshot else {})}, timeout=120)
    if speech:
        samples = {sample['t']: sample for sample in result.get('samples', [])}
        for key, cue_id, time in speech:
            sample = samples.get(time, {})
            media = sample.get('media', {}).get(key, {})
            visible = any(not node['root'] and node['opacity'] >= .05
                          for node in sample.get('subjects', {}).get(key, []))
            if media.get('cue') != cue_id or 'mouth' not in media or not visible:
                result['passed'] = False
                result.setdefault('errors', []).append(
                    f'Keep the visible KitMedia speaker on speech cue {cue_id} at {time:.2f}s.')
    if png_speaker and not any(
        sample['t'] < end and 'mouth' in sample.get('media', {}).get(png_speaker, {})
        and any(not node['root'] and node['opacity'] >= .05 for node in sample.get('subjects', {}).get(png_speaker, []))
        for sample in result.get('samples', [])
    ):
        result['passed'] = False
        result.setdefault('errors', []).append(f'Use the visible KitMedia PNG speaker {png_speaker} during the narration.')
    if not result.get('passed'):
        if review_dir:
            Path(review_dir).mkdir(parents=True, exist_ok=True)
            (Path(review_dir) / 'failed.check.json').write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
        raise SceneCheckError(renderer, result)
    if visual_review:
        from cartoon_review import review_scene
        review_scene(output, Path(review_dir), result, visual_review, contact_plan, request)
    elif contact_plan:
        contacts.review(output, Path(review_dir), contact_plan, result, request)
    return result


def reference_options():
    from backend.codex_cli import enabled as codex_enabled
    local = codex_enabled()
    return {'enabled': local or os.getenv('MOTION_CANVAS_REFERENCE_IMAGES', '').lower() in ('1', 'true'),
            'contacts': contacts.enabled(),
            'supported': local or os.getenv('CODEX_SUPPORTS_REFERENCE_IMAGES', '').lower() in ('1', 'true')}


def scene_reference_sheet(output, index, assets, request):
    """An optional labelled sheet in the existing TSX request, never a vision call."""
    options = reference_options()
    if not options['enabled']:
        return [], 'disabled; using bounds and anchors'
    if not options['supported']:
        return [], 'provider support not configured; using bounds and anchors'
    try:
        parameters = inspect.signature(request).parameters.values()
    except (TypeError, ValueError):
        return [], 'unknown request adapter capability; using bounds and anchors'
    if not any(p.name == 'reference_images' or p.kind == p.VAR_KEYWORD for p in parameters):
        return [], 'request adapter does not accept reference_images; using bounds and anchors'
    from PIL import Image, ImageDraw
    rows, seen_frames = [], set()
    for row in assets:
        if row.get('phase_ids') and index not in row['phase_ids']:
            continue
        if row.get('role') == 'kit_media_frame':
            identity = (row.get('assetId'), row.get('pose'))
            if identity in seen_frames:
                continue
            seen_frames.add(identity)
        rows.append(row)
    if not rows:
        return [], 'no raster layers'
    rows = rows[:24]
    columns = min(4, len(rows))
    sheet = Image.new('RGB', (columns * 320, ((len(rows) + columns - 1) // columns) * 220), '#e2e8f0')
    draw = ImageDraw.Draw(sheet)
    root = Path(output).resolve()
    for i, row in enumerate(rows):
        source = (root / row['file']).resolve()
        if not source.is_relative_to(root / 'assets'):
            raise ValueError('Đường dẫn ảnh tham chiếu cảnh không hợp lệ.')
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != row['sha256']:
            raise ValueError('Ảnh tham chiếu cảnh đã thay đổi.')
        with Image.open(io.BytesIO(data)) as original:
            thumb = original.convert('RGBA')
            thumb.thumbnail((304, 174))
        x, y = (i % columns) * 320, (i // columns) * 220
        sheet.paste(thumb, (x + (320 - thumb.width) // 2, y + 8), thumb)
        draw.text((x + 8, y + 184), row['id'], fill='#0f172a')
    stream = io.BytesIO()
    sheet.save(stream, format='PNG')
    target = root / 'checks' / f'phase_{index}_assets.png'
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(stream.getvalue())
    return ['data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode('ascii')], f'labelled sheet ({len(rows)} assets; maximum 24)'


def scene_upload_references(output, context, request):
    from style_capabilities import capabilities
    from png_assets import uploaded_references
    rules = capabilities(context)
    if not rules or not rules.reference_images or not reference_options()['supported']:
        return []
    try:
        parameters = inspect.signature(request).parameters.values()
    except (TypeError, ValueError):
        return []
    if not any(p.name == 'reference_images' or p.kind == p.VAR_KEYWORD for p in parameters):
        return []
    return ['data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode('ascii')
            for path in uploaded_references(output)]


def artifact_hash(output, page, code, bundle):
    return digest({'page': page, 'code': code, 'bundle': hashlib.sha256((output / bundle).read_bytes()).hexdigest()})


def validate_phase(output, index, phase, fingerprint, *, version=VERSION):
    saved = json.loads((output / f'phase_{index}.scene.json').read_text(encoding='utf-8'))
    report = json.loads((output / f'phase_{index}.check.json').read_text(encoding='utf-8'))
    page = (output / f'phase_{index}.html').read_text(encoding='utf-8')
    source = (output / f'phase_{index}.tsx').read_text(encoding='utf-8')
    if not isinstance(saved, dict) or not isinstance(report, dict):
        raise ValueError('Metadata của phase không hợp lệ.')
    bundle = saved['bundle']
    if not valid_bundle(bundle, version):
        raise ValueError('Đường dẫn bundle animation không hợp lệ.')
    if (saved['fingerprint'] != fingerprint or not report.get('passed') or saved['code'] != source
            or saved.get('phase') != phase or report.get('fingerprint') != fingerprint
            or page != scene_page(phase, bundle, fingerprint, version=version)
            or report.get('artifact') != artifact_hash(output, page, source, bundle)):
        raise ValueError('Phase/source/bundle không khớp lần dựng đã kiểm tra.')
    return source


def valid_bundle(bundle, version=VERSION):
    return isinstance(bundle, str) and bool(re.fullmatch(
        'assets/' + re.escape(version.rsplit('-', 1)[0]) + r'-[a-f0-9]{24}\.js', bundle))


def validate_published(output, script, fingerprint, context, completed=None, *, engine=None):
    from png_assets import embedded_assets, normalize_assets
    script = normalize_assets(script, context)
    from script_analysis import separate_voiceover_requirements
    separate_voiceover_requirements(script, repair_timing=True)
    assets = load_assets(output)
    from character_media import load_media
    load_media(output, script, assets)
    embedded_assets(output, assets)
    fingerprint_for = engine.scene_fingerprint if engine else scene_fingerprint
    check_phase = engine.validate_phase if engine else validate_phase
    if fingerprint != fingerprint_for(script, context, assets):
        raise ValueError('Kịch bản hoặc runtime đã thay đổi.')
    for index, phase in enumerate(script['phases'][:completed], 1):
        check_phase(output, index, phase, fingerprint)


def repair_prompt_signature(prompt):
    # The phase and the inputs above it stay comparable across runtime upgrades.
    # The preceding scene's source and the renderer instructions can change.
    marker = re.search(r'\nCURRENT PHASE \([^\n]*\):\n(?=\{)', prompt)
    if marker:
        body = prompt[marker.end():]
        _, end = json.JSONDecoder().raw_decode(body)
        return digest([prompt[:marker.start()], body[:end]])
    return digest(prompt)


def previous_scene_error(output, index, signature, old_prompt):
    checkpoint = output / 'prompts' / f'phase_{index}_repair.json'
    if checkpoint.is_file():
        try:
            saved = json.loads(checkpoint.read_text(encoding='utf-8'))
            if saved['signature'] == signature:
                return saved['error'], saved.get('response') or ''
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return '', ''
    # Jobs made before the checkpoint was added already have numbered errors.
    if not old_prompt:
        return '', ''
    for attempt in range(RECOVERY_ATTEMPT, 0, -1):
        error = output / 'prompts' / f'phase_{index}_error_{attempt}.txt'
        if error.is_file():
            response = output / f'phase_{index}.response_{attempt}.txt'
            return error.read_text(encoding='utf-8'), response.read_text(encoding='utf-8') if response.is_file() else ''
    return '', ''


def recover_scene(phase, index, prompt, references, checks, contact_plan,
                  request, compile_candidate, verify_candidate, output, on_stage, *, resume_repair=False,
                  old_prompt=False):
    from image_asset_generator import atomic_write
    from plant_kurzge import extract_json
    from token_usage import phase_usage, retry_usage
    from cartoon_review import ArtworkReviewMismatch, VisualReviewMismatch

    prompts = output / 'prompts'
    signature = repair_prompt_signature(prompt)
    checkpoint = prompts / f'phase_{index}_repair.json'
    prior_error, last_response = previous_scene_error(output, index, signature, old_prompt) if resume_repair else ('', '')
    feedback = ('\nRESUME THE FAILED SCENE. Diagnose the saved failure and repair only this scene. '
                'The original screenplay, timing and verified assets still apply.\n'
                + '\nLAST FAILED RESPONSE:\n' + last_response[-200000:]
                + '\nSAVED ERROR:\n' + prior_error[-4500:]) if prior_error else ''
    diagnostics = ['Previous run: ' + prior_error[-4500:]] if prior_error else []
    # A saved failure supplies diagnostics; this run still gets one visual repair.
    repaired_visual = False

    def save_error(detail):
        atomic_write(checkpoint, json.dumps({'signature': signature, 'error': detail[-4500:],
                                             'response': last_response[-200000:]}, ensure_ascii=False).encode())

    for attempt in range(1, RECOVERY_ATTEMPT + 1):
        if attempt > 1 or prior_error:
            on_stage('repairing')
        else:
            on_stage('scene_generation')
        if attempt == RECOVERY_ATTEMPT:
            feedback = ('\nREBUILD THIS SCENE FROM SCRATCH WITH SIMPLER GEOMETRY. Diagnose the previous failures '
                        'against the screenplay. Use the actual joint or part for a physical change. If the '
                        'source explicitly describes a hold, keep that state fixed instead of inventing motion. '
                        'Keep the same assets, narration and action windows. Return the complete JSON.\n'
                        + '\n'.join(diagnostics))
        raw = None
        try:
            with phase_usage(phase['id']), retry_usage(attempt > 1 or bool(prior_error)):
                raw = request(prompt + feedback, reference_images=references) if references else request(prompt + feedback)
            if not isinstance(raw, str):
                raise ValueError('Response must be text containing one JSON object')
            last_response = raw
            (output / f'phase_{index}.response_{attempt}.txt').write_text(raw, encoding='utf-8')
            result = extract_json(raw)
            if not isinstance(result, dict) or set(result) != {'code'} or not isinstance(result['code'], str):
                raise ValueError('Response must be a JSON object with exactly one code string')
            candidate = compile_candidate(result['code'])
            try:
                report = verify_candidate(candidate, checks, contact_plan, f'attempt_{attempt}')
            except ArtworkReviewMismatch as error:
                save_error(str(error))
                atomic_write(prompts / f'phase_{index}_artwork_candidate.json', json.dumps({
                    'phase': digest(phase), 'code': candidate[0]}, ensure_ascii=False).encode())
                raise
            return candidate, report
        except ArtworkReviewMismatch:
            raise
        except (ValueError, KeyError, URLError, TimeoutError) as error:
            detail = str(error)
            if isinstance(error, contacts.ContactMismatch):
                references = contact_plan['images'] + [error.preview]
                detail += ('\nThe last image shows the failed composite. Correct whole-actor placement, scale '
                           'or framing and keep the required KitMedia masks.')
            (prompts / f'phase_{index}_error_{attempt}.txt').write_text(detail, encoding='utf-8')
            save_error(detail)
            if isinstance(error, VisualReviewMismatch):
                if repaired_visual:
                    raise
                repaired_visual = True
                if reference_options()['supported']:
                    references = [*references, error.preview]
            diagnostics.append(f'Attempt {attempt}: {detail[-4500:]}')
            permanent_http_error = (isinstance(error, HTTPError) and 400 <= error.code < 500
                                    and error.code not in (408, 429))
            if attempt == RECOVERY_ATTEMPT or permanent_http_error:
                raise ValueError(f'Phase {index}: dựng HTML thất bại sau {attempt} lượt. {error}') from error
            if isinstance(raw, str):
                feedback = ('\nPREVIOUS RESPONSE:\n' + raw[-200000:]
                            + '\nREPAIR THIS ERROR AND RETURN COMPLETE JSON:\n' + detail)


def build_preview(script, output, request, *, style_context=None, on_progress=None,
                  resume=True, redo=False, phase_number=None, plan_only=False, engine=None, artwork_repair=None):
    from plant_kurzge import validate
    from token_usage import phase_usage
    from generate_kurzge import write_index
    from image_asset_generator import atomic_write
    from png_assets import PNGAssetLibrary, normalize_assets, write_asset_prompts, embedded_assets, image_specs
    from style_capabilities import require_screenplay, capabilities
    from cartoon_review import ArtworkReviewMismatch, review_plan
    output = Path(output)
    errors = validate(script, allow_empty_actions=isinstance(script, dict) and script.get('allow_static_phases') is True)
    if errors:
        raise ValueError('Kịch bản không hợp lệ: ' + '; '.join(errors))
    if not style_context:
        raise ValueError('Motion Canvas cần phong cách đồ họa đã chọn để dựng cảnh.')
    context = style_context
    from map_scene import prepare_map_dataset, validate_map_script
    map_root = output / 'maps'
    if context.get('preset', {}).get('presentation') == 'map_v1' and script.get('map'):
        try:
            prepare_map_dataset(script, map_root)
        except Exception as error:
            raise ValueError(f'Không lấy được dữ liệu bản đồ: {error}') from error
    map_errors = validate_map_script(script, context, map_root)
    if map_errors:
        raise ValueError('Bản đồ không hợp lệ: ' + '; '.join(map_errors))
    manifest = output / 'references.json'
    uploads = json.loads(manifest.read_text(encoding='utf-8')) if manifest.is_file() else []
    require_screenplay(script, context, uploads)
    version = engine.VERSION if engine else VERSION
    fingerprint_for = engine.scene_fingerprint if engine else scene_fingerprint
    check_phase = engine.validate_phase if engine else validate_phase
    make_prompt = engine.scene_prompt if engine else scene_prompt
    compile_phase = engine.compile_scene if engine else compile_scene
    make_page = engine.scene_page if engine else scene_page
    verify_page = engine.check_page if engine else check_page
    contact_prompt = engine.contact_instructions if engine else contacts.instructions
    has_kit_media = any(phase.get('character_media') for phase in script['phases'])
    if plan_only and has_kit_media:
        from character_composition import separate_scene_assets
        script = separate_scene_assets(script)
    script = normalize_assets(script, context)
    policies = capabilities(context)
    has_references = any(row['kind'] == 'reference' for row in uploads)
    if (not plan_only and policies and has_references and not reference_options()['supported']
            and (all(layer['render_mode'] == 'code' for phase in script['phases'] for layer in phase['render_plan'])
                 or any(asset.get('category') == 'character' and asset.get('render_mode') == 'code'
                        for asset in script['assets']))):
        raise ValueError('Dựng đối tượng code theo ảnh tham chiếu cần dịch vụ AI hỗ trợ ảnh.')
    output.mkdir(parents=True, exist_ok=True)
    if not plan_only and has_kit_media:
        from character_composition import prepare_composition
        script = prepare_composition(script, output, request=request)
        script = normalize_assets(script, context)
    if not plan_only:
        if engine:
            engine.check_toolchain()
        elif not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file():
            raise ValueError('Thiếu Motion Canvas. Chạy npm ci trong skills/render-engine/motion-canvas/toolchain/.')
    if not plan_only and any(phase.get('voiceover') for phase in script['phases']):
        from backend.narration import prepare_narration
        if voices := context.get('preset', {}).get('character_voices'):
            script['character_voices'] = dict(voices)
        cache_root = output.parent.parent if output.parent.name == 'previews' else output.parent
        prepare_narration(script, output, cache_root / 'audio_cache', on_progress,
                          **({'sync_graphics': True} if context.get('visual_design_rules') else {}))
        if on_progress:
            on_progress('synchronizing', len(script['phases']), len(script['phases']))
    atomic_write(output / 'kich_ban.json', json.dumps(script, ensure_ascii=False, indent=2).encode('utf-8'))
    (output / 'render_config.json').write_text(json.dumps(context, ensure_ascii=False, indent=2), encoding='utf-8')
    if plan_only:
        write_asset_prompts(script, output, context)
        assets = []
        media = {}
    else:
        options = {}
        if artwork_repair:
            from asset_review import load_review_images
            asset_id, detail = artwork_repair
            if on_progress:
                on_progress('repairing', 0, len(script['phases']))
            options = {'reuse_reviewed': load_review_images(output, script, complete=True),
                       'corrections': {asset_id: detail}}
        library = PNGAssetLibrary(script, output, style_context=context, on_progress=on_progress).prepare(**options)
        script, assets = library.script, library.metadata
        from character_media import load_media
        media = load_media(output, script, assets)
        atomic_write(output / 'kich_ban.json', json.dumps(script, ensure_ascii=False, indent=2).encode('utf-8'))
    images = embedded_assets(output, assets)
    fingerprint = fingerprint_for(script, context, assets)
    (output / 'assets.meta.json').write_text(json.dumps({'fingerprint': fingerprint, 'renderer': version}), encoding='utf-8')
    prompts = output / 'prompts'
    prompts.mkdir(exist_ok=True)
    selected = [phase_number] if phase_number else list(range(1, len(script['phases']) + 1))
    if any(type(index) is not int or not 1 <= index <= len(script['phases']) for index in selected):
        raise ValueError('Số phase không hợp lệ.')
    previous = None
    completed = 0
    from backend.codex_cli import enabled as codex_enabled
    repairable_artwork = set()
    if codex_enabled() and not plan_only:
        from asset_review import review_specs
        for asset in review_specs(output, script):
            if 'illustration_number' not in asset:
                repairable_artwork.update([asset['id'], *(pose['id'] for pose in asset['poses'])])

    def continuity_source(index, code):
        path = output / f'phase_{index}.decisions.json'
        if path.is_file():
            decisions = json.loads(path.read_text(encoding='utf-8'))
            if decisions.get('fallback', {}).get('kind') == 'storyboard':
                return None
        return code

    for index in range(1, min(selected)):
        try:
            previous = continuity_source(index, check_phase(output, index, script['phases'][index - 1], fingerprint))
        except (OSError, ValueError, KeyError):
            previous = None
    for index in selected:
        phase = script['phases'][index - 1]
        reference_index = phase.get('branch_from')
        if reference_index:
            try:
                previous = continuity_source(reference_index, check_phase(
                    output, reference_index, script['phases'][reference_index - 1], fingerprint))
            except (OSError, ValueError, KeyError):
                previous = None
        prompt_assets = assets if not plan_only else [
            {'id': aid, 'pose': pose, 'display_size': [asset['width'], asset['height']]}
            for asset in image_specs(script) for aid, pose in [(asset['id'], asset['base_pose']),
                *((p['id'], p['description']) for p in asset['poses'])]]
        prompt = (make_prompt(script, index, context, previous, prompt_assets, media, map_root=map_root)
                  if context.get('preset', {}).get('presentation') == 'map_v1'
                  else make_prompt(script, index, context, previous, prompt_assets, media))
        prompt_path = prompts / f'phase_{index}.txt'
        old_prompt_matches = False
        if resume and not redo and not plan_only and prompt_path.is_file():
            try:
                old_prompt_matches = repair_prompt_signature(prompt_path.read_text(encoding='utf-8')) == repair_prompt_signature(prompt)
            except (OSError, ValueError):
                pass
        if plan_only:
            prompt_path.write_text(prompt, encoding='utf-8')
            continue
        if resume and not redo:
            try:
                previous = continuity_source(index, check_phase(output, index, phase, fingerprint))
                completed = index
                if on_progress:
                    on_progress('phases', completed, len(script['phases']))
                continue
            except (OSError, ValueError, KeyError):
                pass
        visible_frames = set()
        for cue in phase.get('character_media', []):
            saved = media[cue['assetId']]['cues'][cue['media_id']]
            visible_frames.update(saved['frames'])
        reference_assets = [row for row in assets if not row.get('role', '').startswith('kit_media')
                            or row['id'] in visible_frames]
        contact_plan = None
        if phase.get('character_media'):
            with phase_usage(phase['id']):
                contact_plan = contacts.prepare(output, phase, index, reference_assets, media, request)
        if whiteboard.active(phase):
            excluded = {whiteboard.HOST, phase['stage']['background']}
            reference_assets = [a for a in reference_assets if not excluded.intersection(
                a.get('asset_ids', [a.get('assetId', a['id'])]))]
        references, reference_status = scene_reference_sheet(output, phase['id'], reference_assets, request)
        if contact_plan:
            references = contact_plan['images'] + references
            reference_status = 'measured contact references'
            prompt += contact_prompt(contact_plan)
        elif references:
            prompt += '\nAttached is the labelled asset sheet; match IDs to the manifest and preserve the shot contract.'
        extra = []
        if has_references:
            extra = scene_upload_references(output, context, request)
            if extra:
                references += extra
                prompt += ('\nThe final attachments are user appearance references. Use their relevant '
                           'visual traits; never embed the reference itself in the scene.')
        prompt_path.write_text(prompt, encoding='utf-8')
        decisions = {'layers': phase.get('render_plan', []), 'reference_images': reference_status,
                     'warnings': [layer['reason'] for layer in phase.get('render_plan', [])
                                  if layer.get('requested_mode')], 'visualReview': 'requires_frame_inspection'}
        if contact_plan:
            decisions['contactAlignment'] = contact_plan['measurements']
        overlays = illustration_overlays(output, phase)
        checks = motion_checks(script, index)
        visual = review_plan(script, index, context, bool(has_references))
        if visual and extra:
            visual['references'] = extra[:1]
        if visual and repairable_artwork:
            visual['repairable_artwork'] = sorted(repairable_artwork.intersection(row['id'] for row in reference_assets))

        def on_stage(stage):
            if on_progress:
                on_progress(stage, index - 1, len(script['phases']))

        def compile_candidate(code):
            on_stage('compiling')
            resources = phase_resources(script, phase, context, assets, images, media, map_root=map_root)
            if resources['assets'] or resources['media'] or overlays or resources.get('cartoon') or resources.get('map_data'):
                compiled = compile_phase(code, phase['duration'], output, overlays=overlays, **resources)
            else:
                compiled = compile_phase(code, phase['duration'], output, code_only=resources['code_only'])
            return compiled.get('normalizedCode', code), compiled, make_page(phase, compiled['bundle'], fingerprint)

        def verify_candidate(candidate, checks, plan, label):
            on_stage('checking')
            with phase_usage(phase['id']):
                return verify_page(candidate[2], phase, output, motion=checks,
                                   review_dir=output / 'checks' / f'phase_{index}' / label,
                                   contact_plan=plan, request=request,
                                   **({'visual_review': visual} if visual else {}),
                                   **({'cartoon_checks': True} if context.get('visual_design_rules') else {}))

        candidate = None
        artwork_candidate = prompts / f'phase_{index}_artwork_candidate.json'
        if old_prompt_matches or artwork_repair:
            # Recheck formerly approved source under the current runtime before
            # asking AI to redraft a scene that was already finished.
            try:
                if artwork_repair and artwork_candidate.is_file():
                    draft = json.loads(artwork_candidate.read_text(encoding='utf-8'))
                    if draft['phase'] != digest(phase) or not isinstance(draft['code'], str):
                        raise ValueError('Cảnh đã đổi sau khi yêu cầu sửa ảnh.')
                    source = draft['code']
                else:
                    saved = json.loads((output / f'phase_{index}.scene.json').read_text(encoding='utf-8'))
                    source = check_phase(output, index, phase, saved['fingerprint'])
                cached = compile_candidate(source)
                report = verify_candidate(cached, checks, contact_plan, 'restored')
                candidate = cached
            except ArtworkReviewMismatch:
                raise
            except (OSError, ValueError, KeyError, TypeError, URLError, TimeoutError):
                pass
        if candidate is None:
            candidate, report = recover_scene(
                phase, index, prompt, references, checks, contact_plan,
                request, compile_candidate, verify_candidate, output, on_stage, resume_repair=resume and not redo,
                old_prompt=old_prompt_matches)
        code, compiled, page = candidate
        bundle = compiled['bundle']
        if report.get('visualReview') == 'contacts_passed':
            decisions['visualReview'] = 'contacts_passed'
        for key in ('cartoonReview', 'mapReview'):
            if key in report:
                decisions[key] = report[key]
        report['renderDecisions'] = decisions
        saved = {'fingerprint': fingerprint, 'code': code, 'bundle': bundle, 'phase': phase}
        report.update(fingerprint=fingerprint, artifact=artifact_hash(output, page, code, bundle))
        # Publish the page last: partial snapshots must never expose unvalidated source.
        for extension, value in (('compile.json', compiled), ('decisions.json', decisions),
                                 ('scene.json', saved), ('check.json', report)):
            atomic_write(output / f'phase_{index}.{extension}', json.dumps(value, ensure_ascii=False).encode())
        atomic_write(output / f'phase_{index}.tsx', code.encode())
        atomic_write(output / f'phase_{index}.html', page.encode())
        (prompts / f'phase_{index}_repair.json').unlink(missing_ok=True)
        artwork_candidate.unlink(missing_ok=True)
        previous = code
        completed = index
        if on_progress:
            on_progress('phases', completed, len(script['phases']))
    if plan_only:
        return None
    # Only index a contiguous prefix of the current fingerprint.
    prefix = 0
    for index, phase in enumerate(script['phases'], 1):
        try:
            check_phase(output, index, phase, fingerprint)
            prefix = index
        except (OSError, ValueError, KeyError):
            break
    write_index({**script, 'phases': script['phases'][:prefix]}, output, fingerprint)
    return fingerprint
