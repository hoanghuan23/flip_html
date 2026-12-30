"""Style design and static sample generation, isolated from HTTP requests."""
import base64
from contextlib import redirect_stdout, redirect_stderr
import json
from pathlib import Path
import sys

from .agent import text_request
from .state import read_worker_input
from .style_studio import StyleDesign, StyleDesignSpec, write_json
from render_style import ENGINES_ROOT
from .style_preview import generate_preview
from token_usage import collect_usage

DESIGN_PROMPT = '''You are a Vietnamese graphic style designer. Return ONLY a JSON object matching the schema below.
Interpret the whole conversation and attached reference images. Generate or refine a reusable style,
not a description tied to the sample subject. Speak Vietnamese in UI fields and assistant_message.
The user names the style separately. Do not generate or suggest a style name, including in assistant_message.
Set asset_mode to mixed for compatibility. Rendering methods are chosen later for each
screenplay subject within the style capabilities. Propose the capabilities object using
only schema options. Pipeline motion support follows the selected methods and renderer.
Use the input_rules field for interpreting the style's visuals and attachments.
Describe reusable visual characteristics in reason and assistant_message.
Provide concise input_rules, planning_rules, assets_rules and review_rules. Text/numbers/charts use code.
Optional references are reusable Markdown; optional examples are focused HTML/CSS/JS/SVG/Canvas
snippets for the scene author. Map specialized document and example filenames to relevant subject
keywords in phase_topics so only relevant scenes receive them. Never put remote resources or commands in documents.
Use references for visual characteristics, never embed an uploaded image as the preview itself.
Keep the previous sample_scene content unless the user asks for different subjects or scenery.
The Studio sample is ONE static illustration, 1920x1080, no captions or player controls.
Describe sample_scene as a single still composition, without a timeline or animated actions.
Keep animation rules for applying the saved style to future videos.
Do not tell the user that the sample is an animation, video or a 6-second scene.
Separate reusable visual/animation rules from sample_scene. No external paths, URLs or code.
If the user is vague, make a coherent initial proposal; do not block on optional details.
'''


def make_context(design, style_id='style-draft', revision=1):
    design = StyleDesign.model_validate(design).model_dump()
    preset = {key: design[key] for key in ('name', 'description', 'background', 'visual', 'palette', 'composition', 'animation')}
    preset.update(id=style_id, version=str(revision),
                  character_policy={'preserve_identity': True},
                  prompt={'positive': design['positive'], 'negative': design['negative']})
    from style_capabilities import StyleCapabilities
    preset['capabilities'] = StyleCapabilities.model_validate(design['capabilities'] or {}).model_dump()
    for field in ('input_rules', 'planning_rules', 'assets_rules', 'review_rules'):
        if design[field]:
            preset[field] = design[field]
    for group in ('references', 'examples'):
        if design[group]:
            preset[group] = list(design[group])
    if design['phase_topics']:
        preset['phase_topics'] = design['phase_topics']
    skill = ('---\nname: ' + style_id + '\ndescription: ' + json.dumps(design['description'], ensure_ascii=False)
             + '\n---\n\n# ' + design['name'] + '\n\n' + design['description']
             + '\n\n## Visual rules\n' + json.dumps(design['visual'], ensure_ascii=False, indent=2)
             + '\n\n## Animation adaptation\n' + json.dumps(design['animation'], ensure_ascii=False, indent=2)
             + '\n\nApply these visual rules to the screenplay subjects. Do not repeat the Studio sample scene.\n')
    runtime_revision = __import__('hashlib').sha256(
        json.dumps({'visual': design['visual'], 'animation': design['animation'],
                    'composition': design['composition']}, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    return {'id': style_id, 'asset_mode': 'mixed', 'style_revision': revision,
            'render_engine': 'codex', 'runtime_revision': runtime_revision,
            'skill': skill, 'preset': preset,
            'engine_skill': '', 'references': {}}


def generate(directory, emit):
    draft = read_worker_input(directory)
    revision = draft['revision']
    output = directory / 'versions' / str(revision)
    output.mkdir(parents=True, exist_ok=True)
    files = {path.stem: path for path in (directory / 'references').glob('*.png')}
    ordered_ids = [image['id'] for message in draft['messages'] for image in message.get('images', [])]
    refs = [files.pop(image_id) for image_id in dict.fromkeys(ordered_ids) if image_id in files]
    refs.extend(files[key] for key in sorted(files))
    attachments = ['data:image/png;base64,' + base64.b64encode(p.read_bytes()).decode('ascii') for p in refs]

    def request(prompt):
        return text_request.request_text(prompt, **({'reference_images': attachments} if attachments else {}))

    emit(stage='analyzing')
    previous_design = {key: value for key, value in (draft['design'] or {}).items() if key != 'name'}
    prompt = (DESIGN_PROMPT + '\nSCHEMA:\n' + json.dumps(StyleDesignSpec.model_json_schema(), ensure_ascii=False)
              + '\nPREVIOUS DESIGN:\n' + json.dumps(previous_design or None, ensure_ascii=False)
              + '\nCONVERSATION:\n' + json.dumps(draft['messages'], ensure_ascii=False))
    feedback = ''
    for attempt in range(3):
        try:
            response = text_request.extract_json(request(prompt + feedback))
            design = StyleDesign.model_validate({**response,
                'name': (draft.get('displayName') or '').strip() or 'Phong cách chưa đặt tên'}).model_dump()
            break
        except (ValueError, TypeError) as error:
            if attempt == 2:
                raise ValueError('AI chưa trả được phong cách hợp lệ: ' + str(error)) from error
            feedback = '\nRepair your JSON: ' + str(error)
    write_json(output / 'design.candidate.json', design)
    generate_preview(output, design, refs, emit)
    write_json(output / 'design.json', design)
    context = make_context(design, draft.get('id', 'style-draft'), revision)
    write_json(output / 'style.json', context['preset'])
    (output / 'SKILL.md').write_text(context['skill'], encoding='utf-8')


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
