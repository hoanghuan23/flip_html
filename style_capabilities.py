"""Capabilities implemented by the shared screenplay and rendering pipeline."""
from typing import Literal
import json
import re
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator


class StyleCapabilities(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    character_kit: Literal['image', 'none'] = 'image'
    other_characters: Literal['image', 'code', 'both', 'none'] = 'both'
    motion: Literal['image_and_code', 'code'] = 'image_and_code'
    illustrations: bool = True
    reference_images: bool = True

    @model_validator(mode='after')
    def compatible_methods(self):
        if self.motion == 'code' and self.character_kit == 'image':
            raise ValueError('Character Kit dùng khung ảnh cần motion=image_and_code.')
        if not self.illustrations and self.other_characters in ('image', 'both'):
            raise ValueError('Nhân vật PNG ngoài Kit cần khả năng ảnh minh họa.')
        return self


def capabilities(context):
    preset = (context or {}).get('preset', {})
    if 'capabilities' not in preset:
        return None  # Previously saved jobs and custom styles keep their original contract.
    rules = StyleCapabilities.model_validate(preset['capabilities'])
    if (context.get('render_engine', 'motion-canvas') != 'motion-canvas'
            and (rules.character_kit == 'image' or rules.motion == 'image_and_code'
                 or rules.other_characters in ('image', 'both'))):
        raise ValueError('Character Kit và chuyển động bằng pose PNG cần renderer Motion Canvas.')
    return rules


GROUPS = {
    'pose': 'tư thế',
    'body': 'chuyển động cơ thể',
    'expression': 'biểu cảm khuôn mặt',
    'mouth': 'chuyển động miệng',
    'interaction': 'tương tác vật thể',
    'continuous': 'chuyển động liên tục',
    'graphics': 'chuyển động đồ họa',
}
MODES = {
    'body': {'rigid': 'di chuyển nguyên khối'},
    'mouth': {
        'narration': 'khẩu hình theo tín hiệu lời đọc của cảnh',
        'phoneme': 'lip-sync theo âm vị hoặc viseme',
        'speaker_tracks': 'khẩu hình theo các lượt thoại độc lập trong cùng cảnh',
    },
    'continuous': {
        'loop': 'chuyển động lặp theo chu kỳ',
        'interpolation': 'nội suy liên tục biến dạng của chủ thể',
    },
}

# Each entry describes a path through the existing planner, assets and renderer.
MOTION_PROFILES = {
    'kit_media': {
        'pose': ('default',), 'body': ('default', 'rigid'), 'expression': ('default',),
        'mouth': ('default', 'narration'), 'interaction': ('default',),
        'continuous': ('default', 'loop'),
    },
    'image_pose': {
        'pose': ('default',), 'body': ('default', 'rigid'), 'expression': ('default',),
        'mouth': ('default', 'narration'), 'interaction': ('default',), 'continuous': ('default',),
    },
    'png': {'pose': ('default',), 'body': ('rigid',)},
    'code': {
        'pose': ('default',), 'body': ('default', 'rigid'), 'expression': ('default',),
        'mouth': ('default',), 'interaction': ('default',),
        'continuous': ('default', 'loop', 'interpolation'),
    },
    'scene_code': {'graphics': ('default',), 'interaction': ('default',),
                   'continuous': ('default', 'loop', 'interpolation')},
}


def motion_profiles(rules):
    actors = []
    if rules.other_characters in ('image', 'both'):
        actors.append('image_pose' if rules.motion == 'image_and_code' else 'png')
    if rules.other_characters in ('code', 'both'):
        actors.append('code')
    return {'kit': ['kit_media'] if rules.character_kit == 'image' else [],
            'character': actors, 'scene': ['scene_code']}


def motion_summary(rules):
    profiles = motion_profiles(rules)
    active = dict.fromkeys(profile for options in profiles.values() for profile in options)
    methods = {profile: [group if mode == 'default' else f'{group}/{mode}'
                         for group, modes in MOTION_PROFILES[profile].items() for mode in modes]
               for profile in active}
    return '\nVisual capabilities by subject and method: ' + json.dumps(
        {'subjects': profiles, 'methods': methods}, ensure_ascii=False, separators=(',', ':')) + '\n'


def contract(context, *, include_summary=False):
    rules = capabilities(context)
    if rules is None:
        return ''
    prompt = '\nSTYLE CAPABILITIES (authoritative for input, planning and rendering):\n'
    prompt += json.dumps({'style': context['id'], **rules.model_dump()}, ensure_ascii=False)
    if include_summary:
        prompt += motion_summary(rules)
    if rules.character_kit != 'image':
        prompt += '\nDo not plan kit_media, character_media, spritesheets or GIFs for Character Kit.'
    if not rules.illustrations:
        prompt += '\nNo PNG illustrations, uploaded illustration overlays or PNG scenery. Use native code for supporting layers.'
    if rules.other_characters == 'none':
        prompt += ('\nUse diagrams, abstract symbols, visuals and information graphics. '
                   'Do not generate characters, including as part of generated artwork. '
                   'A person mentioned in the narration does not necessarily need to appear.')
    elif rules.other_characters == 'image':
        prompt += '\nNon-kit characters use PNG layers in every phase. Code can move their layers.'
    elif rules.other_characters == 'code':
        prompt += '\nNon-kit characters use code layers with connected geometry for articulated actions.'
    if rules.motion == 'code':
        prompt += ('\nAll movement is authored in code. PNG illustrations may be held or transformed '
                   'as a static image; do not use PNG pose sequences, spritesheets, animated images or GIF.')
    elif rules.other_characters in ('image', 'both'):
        prompt += ('\nFor physical motion of an image character use animation_mode="image_pose" '
                   'with a morph action and drawable from/via/to states, including a visibly distinct '
                   'intermediate pose. Use a morph with distinct facial poses and motion="expression" '
                   'for facial changes, and motion="rigid" for transport of a fixed pose.')
        prompt += ('\nFor one non-kit PNG character visibly speaking with the phase voiceover, set '
                   'phase.png_speaker to its asset ID. Keep the mouth visible on the separate character layer. '
                   'Use normal pose/body actions while the runtime opens and closes the mouth from audio. '
                   'Use Kit speech cues for a kit speaker instead.')
    if not rules.reference_images:
        prompt += '\nUser appearance references are unsupported. Illustration uploads are a separate capability.'
    return prompt + '\n'


def kit_handles(text):
    from script_analysis import ILLUSTRATION_MENTION
    return list(dict.fromkeys(re.findall(r'(?<![\w@])@[\w\u0300-\u036f-]+',
                                        ILLUSTRATION_MENTION.sub(' ', text))))


def kit_enabled(context):
    rules = capabilities(context)
    return rules is None or rules.character_kit == 'image'


def input_issues(context, text='', uploads=()):
    rules = capabilities(context)
    if rules is None:
        return []
    issues = []
    if text and context.get('id') == 'character-cartoon':
        import whiteboard
        if whiteboard.enabled(context) and (problem := whiteboard.layout_issue(text)):
            issues.append(problem)
    if rules.character_kit == 'none' and '@' in text:
        from script_analysis import split_visual_source
        visual, _ = split_visual_source(text)
        if handles := kit_handles(visual):
            issues.append('Sử dụng nhân vật ' + ', '.join(handles) + ' thuộc Character Kit.')
    for item in uploads:
        kind = item.get('kind')
        if (kind == 'reference' and not rules.reference_images
                or kind == 'illustration' and not rules.illustrations):
            label = 'tham chiếu' if kind == 'reference' else 'minh họa'
            name = item.get('filename') or item.get('name')
            issues.append(f'Sử dụng ảnh {label} tải lên' + (f' ({name}).' if name else '.'))
    return list(dict.fromkeys(issues))


def rejection(context, issues):
    from script_analysis import InputRejectedError
    name = context.get('style_name') or context.get('preset', {}).get('name') or context['id']
    return InputRejectedError(
        f'Phong cách {name} không hỗ trợ các yêu cầu sau:\n'
        + '\n'.join('- ' + reason for reason in dict.fromkeys(issues))
        + '\nVui lòng điều chỉnh nội dung hoặc lựa chọn phong cách đồ họa khác.')


class VisualRequirement(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    subject: Literal['kit', 'character', 'scene']
    group: str
    source: str = Field(min_length=1, max_length=1000)
    mode: str = 'default'
    method: Literal['png', 'code'] | None = None

    @model_validator(mode='after')
    def known_group_and_mode(self):
        if self.group not in GROUPS or (self.mode != 'default' and self.mode not in MODES.get(self.group, {})):
            raise ValueError('Nhóm hoặc mức chuyển động không hợp lệ.')
        return self


VISUAL_REQUIREMENTS = TypeAdapter(list[VisualRequirement])


def normalized_quote(text):
    return ' '.join(unicodedata.normalize('NFC', text).split()).casefold()


def _expand_visual_groups(value):
    if not isinstance(value, list):
        return value
    rows = []
    for item in value:
        if not isinstance(item, dict):
            rows.append(item)
            continue
        # Some models return the prompt's literal "bỏ qua" for an omitted mode.
        mode = item.get('mode', 'default')
        if str(mode).strip().casefold() in {'bỏ qua', 'bo qua', 'skip', 'none', ''}:
            mode = 'default'
        groups = item.get('group')
        if not isinstance(groups, list):
            # Models sometimes copy the group label into mode, for example
            # group=pose/mode=pose or group=graphics/mode=graphics. Those
            # groups have no specialized mode, so the intended value is default.
            if (isinstance(groups, str) and isinstance(mode, str)
                    and groups.casefold() == mode.casefold() and groups in GROUPS):
                mode = 'default'
            rows.append({**item, 'mode': mode})
            continue
        if not groups or not all(isinstance(group, str) for group in groups):
            raise ValueError('group trong visual_requirements phải gồm ít nhất một tên nhóm hợp lệ.')
        groups = [group.strip() for group in groups]
        # Apply a specific mode only to its group. Keep unmatched modes for validation.
        matched = any(mode in MODES.get(group, {}) for group in groups)
        for group in groups:
            same_label = (isinstance(mode, str) and mode.casefold() == group.casefold()
                          and group in GROUPS)
            group_mode = 'default' if same_label or (matched and mode not in MODES.get(group, {})) else mode
            rows.append({**item, 'group': group, 'mode': group_mode})
    return rows


def visual_issues(context, text, value):
    from script_analysis import split_visual_source
    rules = capabilities(context)
    if rules is None:
        return []
    try:
        requirements = VISUAL_REQUIREMENTS.validate_python(_expand_visual_groups(value))
    except ValidationError as error:
        too_long = [item for item in error.errors()
                    if item.get('type') == 'string_too_long'
                    and item.get('loc', ())[-1:] == ('source',)]
        if too_long:
            indexes = ', '.join(str(item['loc'][0]) for item in too_long)
            raise ValueError(
                f'visual_requirements.source vượt quá 1000 ký tự ở mục {indexes}. '
                'Hãy dùng một đoạn trích nguyên văn ngắn hơn, không chép toàn bộ kịch bản.'
            ) from error
        raise
    original = normalized_quote(text)
    visual, voice = map(normalized_quote, split_visual_source(text))
    profiles = motion_profiles(rules)
    issues = []
    for row in requirements:
        source = normalized_quote(row.source)
        if source not in original:
            raise ValueError('source trong visual_requirements phải trích nguyên văn yêu cầu người dùng.')
        if source in voice and source not in visual:
            raise ValueError('visual_requirements chỉ ghi yêu cầu hình ảnh nằm ngoài phần lời đọc.')
        options = profiles[row.subject]
        if (not options and row.subject == 'kit' and row.group == 'pose'
                and row.mode == 'default' and not row.method and kit_handles(row.source)):
            continue  # The explicit handle already has a diagnostic in input_issues().
        if row.method:
            options = [profile for profile in options if row.method == (
                'code' if profile in ('code', 'scene_code') else 'png')]
        if any(row.mode in MOTION_PROFILES[profile].get(row.group, ()) for profile in options):
            continue
        label = MODES.get(row.group, {}).get(row.mode, GROUPS[row.group])
        subject = {'kit': 'Character Kit', 'character': 'nhân vật trong cảnh', 'scene': 'đồ họa trong cảnh'}[row.subject]
        method = {'png': ' bằng PNG', 'code': ' bằng code'}.get(row.method, '')
        issues.append(f'“{row.source}” cần {label} cho {subject}{method}.')
    return list(dict.fromkeys(issues))


def input_rules(context, *, include_summary=True):
    rules = capabilities(context)
    if rules is None:
        return ''
    groups = ', '.join(f'{key}={label}' for key, label in GROUPS.items())
    modes = '; '.join(group + ' ' + ', '.join(f'{key}={label}' for key, label in choices.items())
                      for group, choices in MODES.items())
    return ('\nPHÂN TÍCH YÊU CẦU HÌNH ẢNH\n'
            + (motion_summary(rules) if include_summary else '')
            + 'Thêm visual_requirements vào JSON, trả [] nếu không có yêu cầu hình ảnh bắt buộc. '
              'Mỗi mục gồm subject (kit|character|scene), group, source (trích nguyên văn yêu cầu hiện tại). '
              'source phải là một đoạn trích nguyên văn ngắn, từ 1 đến 1000 ký tự. '
              'Không chép toàn bộ kịch bản, không thêm nhãn Kịch bản vào source, và không tóm tắt lại yêu cầu. '
              'mode (bỏ trường này nếu không có mức kỹ thuật, hoặc dùng đúng giá trị default), '
              'method (png|code, chỉ khi người dùng bắt buộc kỹ thuật tạo chuyển động).\n'
            + groups + '. Mức kỹ thuật: ' + modes + '.\n'
              'group và mode là hai trường khác nhau. Không chép tên group vào mode. Với group=pose, '
              'group=graphics, group=expression hoặc group=interaction, bỏ mode hoặc dùng mode=default. '
              'Ví dụ hợp lệ là {"subject":"character","group":"pose","source":"..."} và '
              '{"subject":"scene","group":"graphics","source":"...","mode":"default"}.\n'
              'Xét chủ thể phải hiện diện trong cảnh, kể cả nhân vật tĩnh (pose), bỏ qua người chỉ được nhắc trong lời đọc. '
              'kit là nhân vật Kit, character là nhân vật khác, scene là vật thể hoặc đồ họa. '
              'Ghi cả yêu cầu được hỗ trợ. group là một chuỗi duy nhất. Nếu cần nhiều nhóm, '
              'tạo một mục riêng cho từng nhóm với cùng source và mode phù hợp với nhóm đó. '
              'Dùng mouth/narration cho khẩu hình người nói hiện hình theo lời thoại, mouth/phoneme khi cần đúng hình miệng theo âm. '
              'Tư thế hoặc chuyển động mới có thể dùng ảnh sinh từ Kit. Việc chưa có ảnh không quyết định phạm vi. '
              'Python quyết định phạm vi, kể cả @Kit và tệp đính kèm. valid và rejection_reason chỉ đánh giá dữ kiện nguồn. '
              'Giữ nguyên yêu cầu gốc.\n'
            + context.get('input_rules', '') + '\n')


def visual_plan_schema(schema, enabled):
    if enabled:
        schema['properties']['visual_requirements'] = {'type': 'array', 'items': VisualRequirement.model_json_schema()}
        schema.setdefault('required', []).append('visual_requirements')
    return schema


def pose_states(action):
    return [state.get('pose') for state in (action['from'], *action.get('via', []), action['to'])]


def usable_pose_sequence(poses):
    return (len(poses) >= 3 and all(isinstance(p, str) and p.strip() for p in poses)
            and any(p != poses[0] for p in poses[1:-1]))


def valid_expression_poses(poses):
    return (all(isinstance(pose, str) and pose.strip() for pose in poses)
            and any(pose.strip() != poses[0].strip() for pose in poses[1:]))


def complete_pose_modes(script, context):
    """Infer animation mode when the screenplay already specifies distinct PNG poses."""
    from motion_policy import action_motion
    rules = capabilities(context)
    if not rules or rules.motion != 'image_and_code':
        return
    assets = {asset['id']: asset for asset in script['assets']}
    for phase in script['phases']:
        for action in phase['actions']:
            asset = assets[action['target']]
            motion = action_motion(action, asset)
            if (asset.get('category') == 'character' and asset.get('render_mode') == 'png'
                    and not asset.get('kit_id') and asset.get('animation_mode', 'static') == 'static'
                    and action['type'] == 'morph' and (
                        motion == 'articulated' and usable_pose_sequence(pose_states(action))
                        or motion == 'expression' and valid_expression_poses(pose_states(action)))):
                asset['animation_mode'] = 'image_pose'


def screenplay_issues(script, context):
    from motion_policy import action_motion
    rules = capabilities(context)
    if rules is None:
        return []
    problems = []
    assets = {a['id']: a for a in script['assets']}
    for aid, asset in assets.items():
        actor = asset.get('category') == 'character'
        mode = asset.get('animation_mode', 'static')
        if asset.get('category') not in ('background', 'character', 'object', 'prop', 'effect', 'ui'):
            problems.append(f'{aid}: category không hợp lệ.')
        if asset.get('kit_id') or mode == 'kit_media':
            if rules.character_kit != 'image' or not actor or mode != 'kit_media' or not asset.get('kit_id'):
                problems.append(f'{aid}: Character Kit phải dùng phương pháp đã khai báo ({rules.character_kit}).')
            elif asset.get('render_mode', 'png') != 'png':
                problems.append(f'{aid}: render_mode không khớp phương pháp Character Kit.')
        elif actor and rules.other_characters == 'none':
            problems.append(f'{aid}: phong cách không hỗ trợ nhân vật.')
        elif actor and rules.other_characters in ('image', 'code'):
            expected = 'png' if rules.other_characters == 'image' else 'code'
            if asset.get('render_mode', 'png') != expected:
                problems.append(f'{aid}: nhân vật ngoài Kit phải dùng render_mode={expected}.')
        if mode == 'image_pose' and (rules.motion == 'code' or asset.get('render_mode') != 'png' or not actor):
            problems.append(f'{aid}: chuyển động bằng chuỗi pose PNG không được hỗ trợ.')
    for phase in script['phases']:
        speaker = phase.get('png_speaker')
        if speaker is not None:
            asset = assets.get(speaker, {}) if isinstance(speaker, str) else {}
            if (rules.motion != 'image_and_code' or rules.other_characters not in ('image', 'both')
                    or asset.get('category') != 'character' or asset.get('render_mode', 'png') != 'png'
                    or asset.get('kit_id') or asset.get('animation_mode') == 'kit_media'
                    or not isinstance(phase.get('voiceover'), str) or not phase['voiceover'].strip()
                    or any(cue.get('speech') for cue in phase.get('character_media', []))):
                problems.append(f'Phase {phase["id"]}: png_speaker cần một nhân vật PNG ngoài Kit và lời đọc riêng của cảnh.')
        if phase.get('character_media') and rules.character_kit != 'image':
            problems.append(f'Phase {phase["id"]}: không dùng character_media dạng ảnh.')
        if not rules.illustrations and (phase.get('illustration_events') or phase.get('background_image')):
            problems.append(f'Phase {phase["id"]}: phong cách không hỗ trợ ảnh minh họa.')
        layers = phase.get('scene_design', {}).get('layers') or phase.get('render_plan') or [
            {'asset_ids': [a['id']], 'render_mode': a.get('render_mode', 'png')}
            for a in assets.values() if not a.get('phase_ids') or phase['id'] in a['phase_ids']]
        methods = {}
        for layer in layers:
            method = layer['render_mode']
            if isinstance(speaker, str) and speaker in layer['asset_ids'] and (method != 'png' or len(layer['asset_ids']) != 1):
                problems.append(f'Phase {phase["id"]}: png_speaker cần lớp PNG nhân vật riêng.')
            if method == 'png' and not rules.illustrations:
                if not all(assets[aid].get('animation_mode') == 'kit_media' for aid in layer['asset_ids']):
                    problems.append(f'Phase {phase["id"]}: lớp PNG minh họa không được hỗ trợ.')
            for aid in layer['asset_ids']:
                methods[aid] = method
                asset = assets[aid]
                if asset.get('category') != 'character':
                    continue
                wanted = ('png' if asset.get('animation_mode') == 'kit_media'
                          else {'image': 'png', 'code': 'code'}.get(rules.other_characters))
                if wanted and method != wanted:
                    problems.append(f'Phase {phase["id"]}, {aid}: lớp nhân vật phải dùng {wanted}.')
        if isinstance(speaker, str) and speaker not in methods:
            problems.append(f'Phase {phase["id"]}: png_speaker phải xuất hiện trong các lớp của cảnh.')
        for action in phase['actions']:
            aid = action['target']
            asset = assets[aid]
            if methods.get(aid) != 'png':
                continue
            motion = action_motion(action, asset)
            if rules.motion == 'code' and (action['type'] == 'morph' or motion in ('articulated', 'expression')):
                problems.append(f'Phase {phase["id"]}, {aid}: dùng hình học code cho chuyển động đổi hình dạng.')
            if (rules.motion == 'image_and_code' and asset.get('category') == 'character'
                    and not asset.get('kit_id')):
                image_pose = asset.get('animation_mode') == 'image_pose' and action['type'] == 'morph'
                if motion == 'articulated' and (not image_pose or not usable_pose_sequence(pose_states(action))):
                    problems.append(f'Phase {phase["id"]}, {aid}: động tác cần image_pose, pose đầu/cuối và pose trung gian.')
                if motion == 'expression' and (not image_pose or not valid_expression_poses(pose_states(action))):
                    problems.append(f'Phase {phase["id"]}, {aid}: đổi biểu cảm cần image_pose với các pose khác nhau.')
    return list(dict.fromkeys(problems))


def speech_plan_issues(phases, requirements, *, whiteboard_presenter=False):
    sources = [normalized_quote(row['source']) for row in _expand_visual_groups(requirements or [])
               if row['group'] == 'mouth' and row.get('mode') == 'narration']
    if not sources:
        return []
    if whiteboard_presenter:
        from whiteboard import presenter_speaks

        # The stage supplies Xeko's cue from the voiceover after planning.
        voiced = {phase['id'] for phase in phases if presenter_speaks(phase)}
    else:
        voiced = {phase['id'] for phase in phases if phase.get('png_speaker')
                  or any(cue.get('speech') for cue in phase.get('character_media', []))}
    if not voiced:
        return ['Lập cue speech cho nhân vật Kit hoặc png_speaker cho nhân vật PNG ngoài Kit cần khẩu hình theo lời đọc.']
    missing = [phase['id'] for phase in phases if phase['id'] not in voiced and any(
        source in normalized_quote((phase.get('source') or {}).get('animation') or '') for source in sources)]
    return [f'Phase {phase_id}: thiếu cue speech theo yêu cầu khẩu hình của cảnh.' for phase_id in missing]


def require_screenplay(script, context, uploads=()):
    issues = input_issues(context, uploads=uploads)
    if issues:
        raise rejection(context, issues)
    complete_pose_modes(script, context)
    issues = screenplay_issues(script, context)
    if issues:
        raise ValueError('Kịch bản chưa tuân thủ khả năng phong cách:\n- ' + '\n- '.join(issues))
