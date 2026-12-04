"""Style AI and the existing Motion Canvas compiler, isolated from HTTP requests."""
import base64
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import json
from pathlib import Path
import shutil
import sys
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

import plant_kurzge as planner
from .style_studio import StyleDesign, StyleDesignSpec, write_json
from render_style import ENGINES_ROOT, script_planning_rules
from token_usage import collect_usage

class SampleAsset(BaseModel):
    model_config = ConfigDict(extra='allow')
    id: str = Field(pattern=r'^[A-Za-z_][A-Za-z0-9_-]*$')
    name: str
    category: Literal['background', 'character', 'object', 'effect', 'ui']
    description: str
    render_mode: Literal['code', 'png']
    render_reason: str


class SampleAction(BaseModel):
    model_config = ConfigDict(extra='allow')
    type: Literal['move', 'rotate', 'scale', 'fade', 'morph', 'loop']
    target: str
    start: float = Field(ge=0, lt=6)
    end: float = Field(gt=0, le=6)
    from_state: dict = Field(alias='from')
    to: dict


class SampleCamera(BaseModel):
    model_config = ConfigDict(extra='allow')
    view: Literal['top-down', 'side', 'section']
    detail: str


class SamplePhase(BaseModel):
    model_config = ConfigDict(extra='allow')
    id: Literal[1]
    name: str
    narration: str = ''
    description: str
    duration: Literal[6]
    camera: SampleCamera
    initial_state: str
    final_state: str
    actions: list[SampleAction] = Field(min_length=1)


class SampleScript(BaseModel):
    model_config = ConfigDict(extra='allow')
    title: str
    total_duration: Literal[6]
    assets: list[SampleAsset] = Field(min_length=1, max_length=8)
    phases: list[SamplePhase] = Field(min_length=1, max_length=1)


DESIGN_PROMPT = '''You are a Vietnamese graphic style designer. Return ONLY a JSON object matching the schema below.
Interpret the whole conversation and attached reference images. Generate or refine a reusable style,
not a description tied to the sample subject. Speak Vietnamese in UI fields and assistant_message.
The user names the style separately. Do not generate or suggest a style name, including in assistant_message.
Choose asset_mode yourself, based on actual complexity and animation needs:
- code (Canvas Only): basic geometry, charts, technical diagrams, kinetic typography,
  simple line art, stick figures, futuristic HUD; minimal cartoons can also be code.
- mixed (Hybrid = Motion Canvas + generated PNG): detailed cartoons, complex landscapes,
  watercolor/oil paint, photorealism, detailed anatomy, complex organic textures.
These are guidelines, not keyword rules. Reassess when requirements change. Explain your choice
briefly in reason and assistant_message. Hybrid still draws text/numbers/charts in code.
Use references for visual characteristics, never embed an uploaded image as the preview itself.
Keep the previous sample_scene content unless the user asks for different subjects or scenery.
The sample is one 6-second animated scene, 1920x1080, silent, no captions or player controls.
Separate reusable visual/animation rules from sample_scene. No external paths, URLs or code.
If the user is vague, make a coherent initial proposal; do not block on optional details.
'''


def make_context(design, style_id='style-draft', revision=1):
    design = StyleDesign.model_validate(design).model_dump()
    preset = {key: design[key] for key in ('name', 'description', 'background', 'visual', 'palette', 'composition', 'animation')}
    preset.update(id=style_id, version=str(revision),
                  character_policy={'preserve_identity': True, 'use_template_references': False},
                  prompt={'positive': design['positive'], 'negative': design['negative']})
    skill = ('---\nname: ' + style_id + '\ndescription: ' + json.dumps(design['description'], ensure_ascii=False)
             + '\n---\n\n# ' + design['name'] + '\n\n' + design['description']
             + '\n\n## Visual rules\n' + json.dumps(design['visual'], ensure_ascii=False, indent=2)
             + '\n\n## Motion Canvas animation adaptation\n' + json.dumps(design['animation'], ensure_ascii=False, indent=2)
             + '\n\nApply these visual rules to the screenplay subjects. Do not repeat the Studio sample scene.\n')
    from motion_canvas_motion import runtime_fingerprint
    return {'id': style_id, 'asset_mode': design['asset_mode'], 'style_revision': revision,
            'render_engine': 'motion-canvas', 'runtime_revision': runtime_fingerprint(),
            'skill': skill, 'preset': preset,
            'engine_skill': (ENGINES_ROOT / 'motion-canvas/SKILL.md').read_text(encoding='utf-8'),
            'references': {'contract.md': (ENGINES_ROOT / 'motion-canvas/references/contract.md').read_text(encoding='utf-8')}}


def sample_script(design, context, request, previous=None, output=None):
    """Use the screenplay validator without the news/research/narration workflow."""
    schema = {
        'title': 'Cảnh mẫu phong cách', 'total_duration': 6,
        'assets': [{'id': 'subject', 'name': 'Chủ thể', 'category': 'object',
                    'description': 'Detailed subject description and local size in px',
                    'render_mode': 'code', 'render_reason': 'simple geometry'}],
        'phases': [{'id': 1, 'name': 'Cảnh mẫu', 'narration': '', 'description': 'Full scene description',
                    'duration': 6, 'camera': {'view': 'side', 'detail': '1920x1080 framing, scale and anchors'},
                    'initial_state': 'Initial layout', 'final_state': 'End layout',
                    'actions': [{'type': 'move', 'target': 'subject', 'start': 0, 'end': 6,
                                 'from': {'x': 600, 'y': 540}, 'to': {'x': 1100, 'y': 540}}]}]}
    prompt = ('Return ONLY a complete JSON screenplay for ONE silent 6-second animated style sample. '
              'No voiceover, narration, captions, template characters, SVG or image URLs. '
              'Use meaningful motion matching the style; max 8 assets. Asset category is background, '
              'character, object, effect or ui. Action type MUST be exactly one of: '
              'move, rotate, scale, fade, morph, loop. Use morph for deformation or pose changes. '
              'Each action needs a declared target, numeric start/end within [0,6], and from/to OBJECTS. '
              'Asset render_mode is exactly code or png, chosen according to the style policy. '
              'Declare every action target. Use code for text/charts. '
              'Separate independently moving parts. Geometry in top-left 1920x1080 coordinates.\n'
              + script_planning_rules(context) + '\nSTYLE:\n' + json.dumps(context['preset'], ensure_ascii=False)
              + '\nSAMPLE CONTENT:\n' + design['sample_scene']
              + '\nPREVIOUS SAMPLE (preserve content when unchanged):\n' + json.dumps(previous, ensure_ascii=False)
              + '\nREQUIRED JSON SCHEMA:\n' + json.dumps(SampleScript.model_json_schema(), ensure_ascii=False)
              + '\nVALID EXAMPLE SHAPE (adapt subjects and asset policy):\n' + json.dumps(schema, ensure_ascii=False))
    feedback = ''
    for attempt in range(3):
        raw = ''
        try:
            raw = request(prompt + feedback)
            if output is not None:
                (output / f'screenplay.response_{attempt + 1}.txt').write_text(raw, encoding='utf-8')
            script = SampleScript.model_validate(planner.extract_json(raw)).model_dump(by_alias=True)
            errors = planner.validate(script)
            if errors:
                raise ValueError('; '.join(errors))
            if len(script['phases']) != 1 or script['total_duration'] != 6 or script['phases'][0]['duration'] != 6:
                raise ValueError('Cảnh mẫu phải có đúng một phase dài 6 giây.')
            if len(script['assets']) > 8:
                raise ValueError('Cảnh mẫu chỉ nhận tối đa 8 asset.')
            script['phases'][0]['narration'] = ''
            script['phases'][0].pop('voiceover', None)
            script['phases'][0].pop('caption', None)
            return script
        except (ValueError, KeyError, TypeError) as error:
            if attempt == 2:
                raise ValueError('Không tạo được kịch bản mẫu hợp lệ: ' + str(error)) from error
            feedback = ('\nPREVIOUS INVALID RESPONSE:\n' + raw[-50000:]
                        + '\nRepair this validation error and return the COMPLETE JSON screenplay: ' + str(error))


def generate(directory, emit):
    from motion_canvas_motion import build_preview, check_page, validate_published
    draft = json.loads((directory / 'job.json').read_text(encoding='utf-8'))
    revision = draft['revision']
    output = directory / 'versions' / str(revision)
    output.mkdir(parents=True, exist_ok=True)
    files = {path.stem: path for path in (directory / 'references').glob('*.png')}
    ordered_ids = [image['id'] for message in draft['messages'] for image in message.get('images', [])]
    refs = [files.pop(image_id) for image_id in dict.fromkeys(ordered_ids) if image_id in files]
    refs.extend(files[key] for key in sorted(files))
    attachments = ['data:image/png;base64,' + base64.b64encode(p.read_bytes()).decode('ascii') for p in refs]

    def request(prompt):
        return planner.request_text(prompt, **({'reference_images': attachments} if attachments else {}))

    emit(stage='analyzing')
    previous_design = {key: value for key, value in (draft['design'] or {}).items() if key != 'name'}
    prompt = (DESIGN_PROMPT + '\nSCHEMA:\n' + json.dumps(StyleDesignSpec.model_json_schema(), ensure_ascii=False)
              + '\nPREVIOUS DESIGN:\n' + json.dumps(previous_design or None, ensure_ascii=False)
              + '\nCONVERSATION:\n' + json.dumps(draft['messages'], ensure_ascii=False))
    feedback = ''
    for attempt in range(3):
        try:
            response = planner.extract_json(request(prompt + feedback))
            design = StyleDesign.model_validate({**response,
                'name': (draft.get('displayName') or '').strip() or 'Phong cách chưa đặt tên'}).model_dump()
            break
        except (ValueError, TypeError) as error:
            if attempt == 2:
                raise ValueError('AI chưa trả được phong cách hợp lệ: ' + str(error)) from error
            feedback = '\nRepair your JSON: ' + str(error)
    context = make_context(design, 'draft-' + draft['id'], revision)
    previous = None
    if draft.get('preview'):
        previous_path = directory / 'versions' / str(draft['preview']['revision']) / 'kich_ban.json'
        if previous_path.is_file():
            previous = json.loads(previous_path.read_text(encoding='utf-8'))
    emit(stage='planning')
    write_json(output / 'design.candidate.json', design)
    script = sample_script(design, context, request, previous, output)
    # Existing PNG generation consumes verified reference files via this manifest.
    manifest = []
    for index, path in enumerate(refs, 1):
        target = output / 'assets/references' / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        manifest.append({'number': index, 'kind': 'reference', 'src': target.relative_to(output).as_posix(),
                         'sha256': hashlib.sha256(target.read_bytes()).hexdigest()})
    write_json(output / 'references.json', manifest)
    def progress(stage, completed, total):
        # Code-only samples have zero images; move straight to scene generation.
        emit(stage='phases' if stage == 'images' and completed == total else stage)

    fingerprint = build_preview(script, output, request, style_context=context,
                                on_progress=progress, resume=False)
    # The build normalizes asset policy before saving; validate the canonical script.
    script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
    validate_published(output, script, fingerprint, context)
    emit(stage='checking')
    check_page((output / 'phase_1.html').read_text(encoding='utf-8'), script['phases'][0], output,
               screenshot=output / 'preview_style.png')
    write_json(output / 'design.json', design)


def run(directory):
    protocol = sys.stdout

    def emit(**event):
        print(json.dumps(event, ensure_ascii=True), file=protocol, flush=True)

    with (directory / 'worker.log').open('a', encoding='utf-8') as log, redirect_stdout(log), redirect_stderr(log):
        try:
            with collect_usage(directory, 'style', emit):
                generate(directory, emit)
            emit(status='succeeded')
        except Exception as error:
            import traceback
            traceback.print_exc()
            emit(status='failed', error=str(error) or 'Không thể tạo phong cách. Hãy thử lại.')


if __name__ == '__main__':
    run(Path(sys.argv[1]))
