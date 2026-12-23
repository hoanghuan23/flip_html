"""Capabilities implemented by the shared screenplay and rendering pipeline."""
from typing import Literal
import json
import re

from pydantic import BaseModel, ConfigDict, model_validator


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


def contract(context):
    rules = capabilities(context)
    if rules is None:
        return ''
    prompt = '\nSTYLE CAPABILITIES (authoritative for input, planning and rendering):\n'
    prompt += json.dumps({'style': context['id'], **rules.model_dump()}, ensure_ascii=False)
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
                   'intermediate pose. Use motion="rigid" for transport of a fixed pose and '
                   '"expression" for expression alone.')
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
    if rules.character_kit == 'none' and (handles := kit_handles(text)):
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


def semantic_issues(value):
    if (not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value)):
        raise ValueError('unsupported_requirements phải là danh sách các yêu cầu không được hỗ trợ.')
    return [item.strip() for item in value]


def input_rules(context):
    rules = capabilities(context)
    if rules is None:
        return ''
    return ('\nKIỂM TRA PHẠM VI PHONG CÁCH\n'
            + json.dumps(rules.model_dump(), ensure_ascii=False, separators=(',', ':'))
            + '\nĐọc yêu cầu thực tế, không đánh giá chủ đề theo cảm tính. '
              'Chỉ xét nhân vật phải xuất hiện trong cảnh, không xét người được nhắc trong lời đọc. '
              'Ảnh minh họa là nội dung hiện trong cảnh; ảnh tham chiếu hướng dẫn tạo hình. '
              'Liệt kê TẤT CẢ yêu cầu không được hỗ trợ bằng tiếng Việt trong unsupported_requirements, '
              'mỗi mục nêu yêu cầu và lý do. Python tự báo lỗi cho @Kit và tệp đã tải, không lặp lại '
              'hai lỗi đó; vẫn báo các yêu cầu ngữ nghĩa khác. Không tự đổi nhân vật hoặc kỹ thuật.\n'
            + context.get('input_rules', '') + '\n')


def pose_states(action):
    return [state.get('pose') for state in (action['from'], *action.get('via', []), action['to'])]


def usable_pose_sequence(poses):
    return (len(poses) >= 3 and all(isinstance(p, str) and p.strip() for p in poses)
            and any(p != poses[0] for p in poses[1:-1]))


def complete_pose_modes(script, context):
    """An existing PNG pose sequence determines the missing animation mode."""
    from motion_policy import action_motion
    rules = capabilities(context)
    if not rules or rules.motion != 'image_and_code':
        return
    assets = {asset['id']: asset for asset in script['assets']}
    for phase in script['phases']:
        for action in phase['actions']:
            asset = assets[action['target']]
            if (asset.get('category') == 'character' and asset.get('render_mode') == 'png'
                    and not asset.get('kit_id') and 'animation_mode' not in asset
                    and action['type'] == 'morph' and action_motion(action, asset) == 'articulated'
                    and usable_pose_sequence(pose_states(action))):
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
        for action in phase['actions']:
            aid = action['target']
            asset = assets[aid]
            if methods.get(aid) != 'png':
                continue
            motion = action_motion(action, asset)
            if rules.motion == 'code' and (action['type'] == 'morph' or motion in ('articulated', 'expression')):
                problems.append(f'Phase {phase["id"]}, {aid}: dùng hình học code cho chuyển động đổi hình dạng.')
            if (rules.motion == 'image_and_code' and asset.get('category') == 'character'
                    and not asset.get('kit_id') and motion == 'articulated'):
                if (asset.get('animation_mode') != 'image_pose' or action['type'] != 'morph'
                        or not usable_pose_sequence(pose_states(action))):
                    problems.append(f'Phase {phase["id"]}, {aid}: động tác cần image_pose, pose đầu/cuối và pose trung gian.')
    return list(dict.fromkeys(problems))


def require_screenplay(script, context, uploads=()):
    issues = input_issues(context, uploads=uploads)
    if issues:
        raise rejection(context, issues)
    issues = screenplay_issues(script, context)
    if issues:
        raise ValueError('Kịch bản chưa tuân thủ khả năng phong cách:\n- ' + '\n- '.join(issues))
