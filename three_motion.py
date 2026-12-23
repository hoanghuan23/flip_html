"""Three.js scenes use the same checked artifact and job lifecycle as Motion Canvas."""
from functools import partial
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import motion_canvas_motion as shared
from motion_policy import motion_checks
from scene_logic import REAL_WORLD_RULES

VERSION = 'three-js-v1'
ROOT = shared.ROOT
ENGINE_ROOT = ROOT / 'skills/render-engine/three-js'
TOOLCHAIN = ENGINE_ROOT / 'build.mjs'
SCRIPT_RULES = '''
THREE.JS: Plan each asset with the shared render_mode "code" or "png" and render_reason.
Within code, describe geometry, scale, material, pivots and labels; specify an approved
model ID in the description when a local model fits. Choose PNG for authored photo planes,
editorial inserts and textures, and preserve supplied illustration and character kit IDs.
Use a consistent world scale, lighting and coordinates across beats. The script's x/y
coordinates are projected placements on the 1920x1080 stage. Describe the actual view,
camera target and relative depth in scene_design, and preserve units and source data.
Distinguish geographic positions from a schematic, and actual dimensions from illustrative
proportions. Keep actions, narration and cue times on the shared phase clock.
'''

load_assets = shared.load_assets
artifact_hash = shared.artifact_hash
illustration_overlays = shared.illustration_overlays
scene_reference_sheet = shared.scene_reference_sheet
reference_options = shared.reference_options
scene_page = partial(shared.scene_page, version=VERSION)
validate_phase = partial(shared.validate_phase, version=VERSION)
check_page = partial(shared.check_page, renderer=VERSION)


def runtime_fingerprint():
    files = [ROOT / 'frontend/package-lock.json',
             *(p for p in sorted(ENGINE_ROOT.rglob('*')) if p.is_file())]
    digest = hashlib.sha256((shared.runtime_fingerprint() + VERSION).encode())
    digest.update(Path(__file__).read_bytes())
    for path in files:
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def scene_fingerprint(script, context, assets=()):
    return shared.scene_fingerprint(script, context, assets, runtime=runtime_fingerprint(), version=VERSION)


def validate_published(output, script, fingerprint, context, completed=None):
    return shared.validate_published(output, script, fingerprint, context, completed,
                                     engine=sys.modules[__name__])


def check_toolchain():
    if not (ROOT / 'frontend/node_modules/three/package.json').is_file():
        raise ValueError('Thiếu Three.js. Chạy npm ci trong frontend/.')


def compile_scene(code, duration, output, *, assets=None, overlays=None, code_only=False, media=None):
    check_toolchain()
    try:
        process = subprocess.run(['node', str(TOOLCHAIN)], cwd=ROOT, encoding='utf-8',
                                 capture_output=True, timeout=120,
                                 input=json.dumps({'code': code, 'duration': duration,
                                                   'output': str(output.resolve() / 'assets'),
                                                   'assets': assets or {}, 'overlays': overlays or [],
                                                   'media': media or {}, 'codeOnly': code_only}))
    except subprocess.TimeoutExpired as error:
        raise ValueError('Three.js: quá thời gian biên dịch cảnh.') from error
    if process.returncode:
        raise ValueError('Three.js: ' + process.stderr.strip()[-4500:])
    return json.loads(process.stdout)


def scene_prompt(script, index, context, previous, assets=(), media=None):
    phase = script['phases'][index - 1]
    visible = [row for row in assets if not row.get('phase_ids') or phase['id'] in row['phase_ids']]
    cues = {key: spec for key, spec in (media or {}).items()
            if any(cue.get('assetId') == key for cue in phase.get('character_media', []))}
    return ('Create ONE complete Three.js scene as JSON with exactly one field: code.\n'
            + context['skill'] + '\n' + context.get('engine_skill', '') + '\n'
            + '\n'.join(context.get('references', {}).values())
            + '\nPRESET:\n' + json.dumps(context['preset'], ensure_ascii=False)
            + '\nEXAMPLES (adapt the technique to this screenplay):\n'
            + '\n'.join(context.get('examples', {}).values())
            + '\nSCREENPLAY ASSETS:\n' + json.dumps(script['assets'], ensure_ascii=False)
            + ('\nVIDEO-WIDE PRODUCTION INSTRUCTIONS (visual direction only):\n' + script['production_notes']
               if script.get('production_notes') else '')
            + '\nVERIFIED IMAGE MANIFEST:\n' + json.dumps(visible, ensure_ascii=False)
            + '\nVERIFIED CHARACTER CUES:\n' + json.dumps(cues, ensure_ascii=False)
            + '\nCURRENT PHASE (aligned to narration):\n' + json.dumps(phase, ensure_ascii=False)
            + '\nMOTION CHECKS:\n' + json.dumps(motion_checks(script, index), ensure_ascii=False)
            + '\nUse scene_design and render_plan for composition. Use literal IDs for stage.image, stage.model, '
              'and stage.kit. Register each action target once with stage.subject and animate actual child parts '
              'for articulation. Use stage.label for text and project anchored labels every frame. '
              'Honor all illustration events through the trusted composition layer. '
              'Set transforms, camera and cue selection from absolute t. Keep the same motion cue ID and '
              'elapsed time from the cue start through all its intermediate beats. Retain scale, geometry, colors, '
              'pose and anchors in continuous beats. Never invent quantities, coastlines, cable routes '
              'or machine details. Label schematics as such. Return the full JSON only.\n'
            + ('PREVIOUS VALIDATED SCENE CODE:\n' + previous if previous else '') + REAL_WORLD_RULES)


def contact_instructions(plan):
    if not plan:
        return ''
    return ('\nCONTACT ALIGNMENT: Use the attached actor and support image pairs in cue order. '
            'Measurements use complete-asset normalized positions and top-left screen pixels. '
            'Any fit.position values are center-based pixels; project the kit and the '
            'support at their actual depths to match those pixel contacts. Keep the kit intact. '
            'For every required occlusion register kit.occlude(cueId, exact PNG ID, polygon) '
            'during setup. The polygon uses 0–1000 normalized coordinates of that PNG and '
            'only its measured foreground region. Place the PNG once with stage.image in the scene. '
            'Use sceneOpacity on separately drawn props during handoffs.\n'
            + json.dumps(plan['measurements'], ensure_ascii=False))


def build_preview(script, output, request, **options):
    return shared.build_preview(script, output, request, engine=sys.modules[__name__], **options)
