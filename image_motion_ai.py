"""PNG asset library from generate_image, animated by the main SVG/CSS pipeline."""

import base64
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import flat_motion_ai as vector
from image_asset_generator import ImageAssetGenerator, validate_png
from character_assets import CharacterAssets, pose_asset, reference_prompt
from character_presets import is_template_character
from backend.illustrations import background_id, phase_backgrounds, uploaded_background
from scene_logic import (REAL_WORLD_RULES, CONTRACT_PROMPT, align_background_relation_spaces,
                         align_overlapping_causality, clamp_rounded_relation_times,
                         cover_visible_background_support, align_morph_relation_handoffs,
                         check_scene, validate_contract)

VERSION = "image-motion-rig-v1"
NS = vector.NS
SCENERY_OWNERSHIP = (
    '\nSCENERY OWNERSHIP: Draw only the room/landscape/static environment described '
    'for this background. Leave space for foreground subjects. Do not add characters, '
    'props, supports or moving parts that are supplied as separate assets.')


def migrate_asset_image_cache(directory):
    """Alias the previous asset prompt format to the shorter one; preserve originals.

    Only removed scene context is stripped. The image client still matches the
    complete resulting recipe, including design, pose, style and reference hashes.
    """
    directory = Path(directory)
    decoder = json.JSONDecoder()
    migrated = 0
    for meta_path in sorted(directory.glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            metadata = json.loads(meta_path.read_text(encoding='utf-8'))
            recipe = metadata['recipe']
            prompt = recipe['prompt']
            if (not prompt.startswith('Generate exactly ONE PNG illustration asset, not a complete scene.\n')
                    or REAL_WORLD_RULES not in prompt):
                continue
            prompt = prompt.replace(REAL_WORLD_RULES, '\n', 1)
            for marker in ('\nSHARED CAST/OBJECT DESIGN CONTEXT: ',
                           '\nCAMERA/STATE CONTEXT (choose the view specified for this pose): '):
                start = prompt.index(marker)
                value, length = decoder.raw_decode(prompt[start + len(marker):])
                if not isinstance(value, list):
                    raise ValueError('Unexpected legacy scene context.')
                prompt = prompt[:start] + prompt[start + len(marker) + length:]
            if not recipe['transparent']:
                marker = ('\nSCENERY OWNERSHIP: Do NOT draw any of these independently rendered '
                          'subjects/objects, even if the background description mentions their '
                          'location or support region:\n')
                suffix = ('\nLeave their occupied regions available. Draw only the room/landscape/static '
                          'environment; a support supplied as a separate asset must not also be painted '
                          'into this image.')
                start = prompt.index(marker)
                value, length = decoder.raw_decode(prompt[start + len(marker):])
                end = start + len(marker) + length
                if not isinstance(value, list) or not prompt[end:].startswith(suffix):
                    raise ValueError('Unexpected legacy scenery context.')
                prompt = prompt[:start] + SCENERY_OWNERSHIP + prompt[end + len(suffix):]
            updated = {**recipe, 'prompt': prompt}
            key = hashlib.sha256(json.dumps(updated, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            target = directory / f'{key}.png'
            target_meta = target.with_suffix('.json')
            if target.is_file() and target_meta.is_file():
                continue
            data = meta_path.with_suffix('.png').read_bytes()
            if metadata.get('sha256') != hashlib.sha256(data).hexdigest():
                continue
            validate_png(data, transparent=recipe['transparent'])
            target.write_bytes(data)
            target_meta.write_text(json.dumps({**metadata, 'recipe': updated,
                'reused_from': meta_path.stem}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            migrated += 1
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # Unknown, damaged or unrelated entries never qualify as cache hits.
            continue
    return migrated


def hidden_pose(pose):
    return bool(re.search(r'\b(?:(?:chưa|không(?: còn)?)\s+(?:xuất hiện|hiển thị)'
                          r'|hidden|invisible|not\s+(?:visible|shown))\b', pose, re.I))


def image_specs(script):
    """One local canvas per asset, shared by all its poses and phases."""
    specs = []
    for asset in vector.asset_spec(script):
        background = asset["category"] == "background"
        sizes = re.findall(r"(\d+)\s*[x×]\s*(\d+)", asset.get("description", ""))
        width, height = ((1920, 1080) if background else
                         (max(int(w) for w, _ in sizes), max(int(h) for _, h in sizes)) if sizes else (512, 512))
        if not 1 <= width <= 8192 or not 1 <= height <= 8192:
            raise ValueError(f"{asset['id']}: kích thước asset ngoài khoảng 1..8192.")
        first = re.search(r"\bpose\s+([\w-]+)\s*:", asset.get("description", ""), re.I)
        base_pose = ("default" if is_template_character(asset) and asset.get('preset_id') else
                     first[1] if first else (asset["poses"][0]["description"] if asset["poses"] else "default"))
        # A shared canvas must contain the complete pose envelope. In particular,
        # turning a tall subject sideways must not shrink it to the old width.
        reference_size = [width, height]
        if not background and asset['poses']:
            width = height = max(width, height)
        camera_views = [{k: phase['camera'].get(k) for k in ('view', 'detail')}
                        for phase in script['phases']
                        if any(action['target'] == asset['id'] for action in phase['actions'])]
        specs.append({**asset, 'camera_views': camera_views,
                      "width": width, "height": height, "reference_size": reference_size, "transparent": not background,
                      "base_pose": base_pose})
    return specs


def legacy_asset_prompt(script, asset, pose, style_context=None):
    """Frozen pre-optimization wire format, used only to look up existing artwork."""
    prompt = ("Generate exactly ONE PNG illustration asset, not a complete scene.\n"
            "Keep palette, identity, lighting and anchor consistent across poses. "
            "No captions, watermark, invented labels or unrelated objects.\n"
            "Apply the illustration skill's visual style. The asset, pose, canvas and PNG output "
            "requirements below take precedence over its example compositions and workflows. "
            "Do not add example subjects or decor unless required by the Plan.\n"
            "IDENTITY AND POSE CONTRACT:\n"
            "Treat the asset description and complete pose list as one character/object design. "
            "Use the same face, anatomy, component structure, materials, markings and exact "
            "part-by-part clothing colors in every pose. Apply the skill and palette roles "
            "consistently; a new pose or outcome must not trigger a new outfit or color scheme. "
            "An explicit Plan change may alter the specified property (for example shape, "
            "material or clothing); preserve every other identity feature. Pose/expression "
            "changes alone are not a redesign. "
            "For a group, keep each member's identity, outfit, relative height and total count. "
            "Keep body/object scale and support anchor fixed on the shared local canvas. "
            "Allow a wider silhouette for a wider pose; do not independently fit each pose "
            "to fill the image or shrink the whole subject. Preserve margin for the full pose set. "
            "Respect declared visible bounds, contact points, handles and emission outlets. "
            "For primary subjects and backgrounds, do not bake moving parts supplied as "
            "separate assets, transient action effects, safety/result checkmarks or UI annotations "
            "into the base artwork. A dedicated effect asset must depict its requested effect. "
            "Render only the requested pose, never a pose sheet or multiple views.\n"
            + "\nILLUSTRATION SKILL:\n" + vector.load_style(style_context)
            + "\nASSET: " + json.dumps({k: asset.get(k) for k in ("id", "name", "category", "description")}, ensure_ascii=False)
            + "\nBASE POSE (shared identity/scale description): " + asset["base_pose"]
            + "\nCOMPLETE POSE SET (design consistently; render only the requested one): "
            + json.dumps([asset["base_pose"], *(p["description"] for p in asset["poses"])], ensure_ascii=False)
            + "\nRender ONLY this pose: " + pose
            + "\nSTYLE: " + json.dumps(script.get("style", {}), ensure_ascii=False)
            + f"\nLogical local canvas: {asset['width']}x{asset['height']}. "
            + f"Reference visible dimensions before a pose change: {asset['reference_size']}. "
              "The canvas reserves the envelope of all poses; empty space is allowed. "
              "Changing orientation does not shorten body/part lengths. "
            + ("Origin at top left (0,0), full scene canvas 1920x1080. "
               "Use the full canvas for scenery, with no reserved caption strip. Do not include foreground subjects."
               if not asset["transparent"] else
               "Origin at the center (0,0). True transparent alpha, including empty margins. "
               "Respect the described local coordinates and silhouette bounds. "
               "Do not crop tightly or recenter between poses. No scenery or painted background."))
    if not asset['transparent']:
        prompt += SCENERY_OWNERSHIP
    if hidden_pose(pose):
        visible = next((p['description'] for p in asset['poses'] if not hidden_pose(p['description'])),
                       asset.get('description', ''))
        prompt += ("\nVISIBILITY OVERRIDE: The requested hidden/not-yet-shown state belongs to the "
                   "animation timeline, not the PNG pixels. Draw the underlying subject fully visible "
                   "with nonzero alpha; only the surrounding background is transparent. "
                   "Never return a blank or fully transparent PNG. The animation will hide this image "
                   "with opacity=0 until its appearance cue. Use this visible artwork for the subject: "
                   + visible)
    return prompt


def asset_prompt(script, asset, pose, style_context=None):
    from render_style import image_style_prompt
    description = re.split(r'\bpose\s+[\w-]+\s*:', asset.get('description', ''),
                           maxsplit=1, flags=re.I)[0].strip()
    # Enumerations of alternative poses are timeline metadata, not identity.
    description = re.sub(r'(?:Có các pose|gồm các pose riêng):?[^.]*\.', '', description, flags=re.I)
    prompt = ('Generate exactly ONE PNG illustration asset, not a complete scene.\n'
              + image_style_prompt(style_context)
              + '\nASSET: ' + json.dumps({k: asset.get(k) for k in ('id', 'name', 'category')}, ensure_ascii=False)
              + '\nIDENTITY: ' + description
              + '\nRender ONLY this pose: ' + pose
              + '\nSTYLE: ' + json.dumps(script.get('style', {}), ensure_ascii=False, separators=(',', ':'))
              + f"\nLogical local canvas: {asset['width']}x{asset['height']}. "
              + f"Reference visible dimensions: {asset['reference_size']}. "
              'Keep identity, clothing colors, part lengths, scale and support anchor consistent. '
              'Preserve margins and local coordinates. No pose sheet, captions, watermark or unrelated objects. '
              'Do not bake separately animated parts or annotations into this asset. '
              + ('True transparent alpha; no scenery. Origin at center; never tightly crop or recenter.'
                 if asset['transparent'] else 'Opaque scenery, full canvas; origin top left.' + SCENERY_OWNERSHIP))
    if hidden_pose(pose):
        visible = next((p['description'] for p in asset['poses'] if not hidden_pose(p['description'])), description)
        prompt += ('\nVISIBILITY OVERRIDE: Draw the underlying subject fully visible with nonzero alpha. '
                   'The animation handles hiding. Visible subject: ' + visible)
    return prompt


def library_prompt(script, style_context=None):
    return "\n\n".join(asset_prompt(script, a, a["base_pose"], style_context) for a in image_specs(script)
                         if 'illustration_number' not in a)


def write_asset_prompts(script, output, style_context=None):
    prompts = output / "prompts"
    prompts.mkdir(exist_ok=True)
    (prompts / "assets.txt").write_text(library_prompt(script, style_context), encoding="utf-8")
    for asset in image_specs(script):
        if 'illustration_number' in asset:
            continue
        for aid, pose in [(asset["id"], asset["base_pose"]),
                          *((p["id"], p["description"]) for p in asset["poses"])]:
            # Asset IDs come from validated Plans; never use them as filesystem paths.
            name = vector.digest(aid)[:16]
            (prompts / f"image_{name}.txt").write_text(
                asset_prompt(script, pose_asset(asset, pose), pose, style_context), encoding="utf-8")


def prompt_library(script, metadata=None, *, index=None, previous=None):
    """Describe local geometry without sending PNG base64 to the text endpoint."""
    assets = image_specs(script)
    if index is not None:
        phase = script['phases'][index - 1]
        backgrounds = phase_backgrounds(script, phase)
        assets = [a for a in assets if a['category'] != 'background' or a['id'] in backgrounds]
        # Narrative references also cover static subjects absent from actions.
        text = json.dumps({key: phase.get(key) for key in (
            'name', 'description', 'camera', 'initial_state', 'final_state', 'actions', 'annotations',
        )}, ensure_ascii=False)
        source = phase.get('source')
        if isinstance(source, dict) and isinstance(source.get('animation'), str):
            text += source['animation']
        previous_ids = set()
        if previous:
            root = ET.fromstring(previous)
            previous_ids = {(node.get('href') or node.get('{http://www.w3.org/1999/xlink}href', ''))[1:]
                            for node in root.findall(f'.//{{{NS}}}use')}
        needed = {action['target'] for action in phase['actions']}
        for asset in assets:
            names = [asset['id'], asset.get('name', ''), *(pose['id'] for pose in asset['poses'])]
            if any(re.search(r'(?<![\w-])' + re.escape(name) + r'(?![\w-])', text, re.I)
                   for name in names if name):
                needed.add(asset['id'])
        # Preserve every ID used by the reference SVG; it remains interpretable.
        needed.update(aid.split('--pose-', 1)[0] for aid in previous_ids)
        if not any(a['category'] == 'background' and a['id'] in needed for a in assets):
            needed.update(a['id'] for a in assets if a['category'] == 'background')
        selected = []
        for asset in assets:
            if asset['id'] not in needed:
                continue
            poses = {endpoint.get('pose') for action in phase['actions']
                     if action['target'] == asset['id'] and action['type'] == 'morph'
                     for endpoint in (action['from'], action['to'])}
            row = {key: value for key, value in asset.items() if key != 'camera_views'}
            row['poses'] = [pose for pose in asset['poses']
                            if pose['description'] in poses or pose['id'] in previous_ids
                            or re.search(r'(?<![\w-])' + re.escape(pose['id']) + r'(?![\w-])', text)]
            # Pose enumerations in description duplicate the structured pose table.
            row['description'] = re.split(r'\bpose\s+[\w-]+\s*:', row.get('description', ''),
                                          maxsplit=1, flags=re.I)[0].strip()
            selected.append(row)
        assets = selected
    ids = {aid for asset in assets for aid in [asset['id'], *(p['id'] for p in asset['poses'])]}
    return json.dumps({'assets': assets,
                       'measured_geometry': [row for row in (metadata or []) if row['id'] in ids],
                       'coordinates': 'bounds are actual visible alpha in local SVG units; PNG margins are empty'},
                      ensure_ascii=False, separators=(',', ':'))


def phase_prompt(script, index, library, previous=None, *, style_context=None):
    if previous:
        root = ET.fromstring(previous)
        for element in list(root):
            if element.get("id") in {"program-assets", "program-captions", "scene-logic"}:
                root.remove(element)
        backgrounds = {asset['id'] for asset in script['assets'] if asset['category'] == 'background'}
        inactive = backgrounds - phase_backgrounds(script, script['phases'][index - 1])
        for parent in root.iter():
            for element in list(parent):
                href = element.get('href') or element.get('{http://www.w3.org/1999/xlink}href', '')
                if element.tag == f'{{{NS}}}use' and href.lstrip('#').split('--pose-', 1)[0] in inactive:
                    parent.remove(element)
        # Retain CSS and wrappers to preserve the exact final pose/placement.
        for key in list(root.attrib):
            if key.startswith('data-'):
                del root.attrib[key]
        previous = ET.tostring(root, encoding="unicode")
    number = script['phases'][index - 1].get('background_image')
    illustrations = [event for event in script['phases'][index - 1].get('illustration_events', [])
                     if event['operation'] != 'hide']
    illustration_prompt = ('\nẢNH CHÚ GIẢI TẢI LÊN: chương trình tự chèn đúng ảnh gốc theo timeline này: '
                           + json.dumps(illustrations, ensure_ascii=False) + '. '
                           'bounds là [x,y,width,height] trong khung 1920×1080; chừa trống vùng đó. '
                           'Không tạo use/instance hay hình thay thế cho @image_N. '
                           'Không lấy asset/pose từ phase trước để giả làm ảnh chú giải. '
                           'SVG phase trước chỉ là tham khảo chuyển cảnh; giữ đúng chủ thể của phase hiện tại.\n'
                           if illustrations else '')
    background_prompt = (f'\nẢNH NỀN TẢI LÊN: @image_{number} đã nằm trong asset {background_id(number)}. '
                         'Đây là bảng/ảnh trình chiếu tĩnh phía sau chủ thể, không phải sàn vật lý. '
                         f'Đặt <use id="uploaded-background" href="#{background_id(number)}"/> '
                         'làm phần tử đầu tiên trực tiếp trong artwork, giữ nguyên suốt phase. '
                         'artwork chỉ có thuộc tính id; đặt mọi transform/animation của chủ thể trong nhóm con. '
                         'Không thêm class/style/transform/x/y khác 0 cho use nền, không vẽ nền khác, '
                         'không chép chữ hoặc vẽ lại nội dung ảnh. Chương trình giữ đúng tỷ lệ và toàn bộ ảnh. '
                         'Đặt nhân vật/đồ vật và hiệu ứng phía trước ảnh theo bố cục kịch bản. '
                         'Khai báo instance nền mode environment; nhân vật dẫn chuyện là lớp screen overlay '
                         'với mode free và reason rõ, không gắn chân lên chi tiết bất kỳ trong ảnh.\n'
                         if number is not None else '')
    return (vector.phase_prompt(script, index, library, previous, style_context=style_context, compact=True).replace("texture, ảnh raster", "texture")
            + background_prompt
            + illustration_prompt
            + "\nTHƯ VIỆN PNG: chương trình đã vẽ mọi asset/pose qua generate_image. "
            "Chỉ tham chiếu các ID được liệt kê bằng <use>; không trả image, base64 hoặc defs. "
            "Mỗi PNG đã nằm trong nhóm local: nền gốc trên trái, asset khác gốc giữa. "
            "Morph dùng các pose PNG riêng và crossfade theo đúng mốc Plan, không nội suy path. "
            "Không vẽ lại chủ thể bằng hình học SVG. "
            "Canvas PNG có khoảng trong suốt; không coi cạnh canvas là silhouette hoặc điểm tiếp xúc. "
            "Với nhân vật đứng trên nền, dùng measured_geometry.bounds của TỪNG pose để "
            "tính vị trí chân sau transform; không dùng chung y của tâm PNG cho mọi pose. "
            "Đặt điểm chân thực lên cùng đường nền nhìn thấy được rồi khai báo supported_by "
            "cho TỪNG <use> pose suốt toàn bộ khoảng mà opacity của nó lớn hơn 0.02, "
            "kể cả lúc crossfade; mọi relation liên tiếp phải phủ kín mốc chuyển. "
            "Mỗi asset chỉ được có tối đa hai pose đang hiện trong lúc morph, tổng opacity "
            "không vượt 1; ngoài morph chỉ một pose được hiện. "
            "Dùng kích thước phần hình và các điểm neo/điểm phát mà Plan mô tả để đặt tỷ lệ và hiệu ứng. "
            "Không điều khiển riêng chi tiết đã nằm trong một PNG: gắn lớp SVG phụ cạnh <use> "
            "trong cùng hệ tọa độ, thay điểm gắn theo pose khi cần. Hiệu ứng hành động đã nêu "
            "được vẽ bằng SVG phụ theo quy tắc chung; không được bỏ chỉ vì không có PNG hiệu ứng riêng. "
            "Pose chỉ mô tả chưa xuất hiện/chưa hiển thị/ẩn vẫn có PNG chứa hình nhìn thấy được. "
            "Trong animation, trạng thái đó phải có opacity=0. Khi chuyển từ ẩn sang hiện, "
            "dùng opacity 0→1 theo mốc action; không crossfade hai ảnh cùng nhìn thấy được. "
            "Khi chuyển từ hiện sang ẩn, dùng opacity 1→0."
            + CONTRACT_PROMPT)


def measured_geometry(library):
    """Measure source alpha in the same uniform image transform used by SVG."""
    rows = []
    for group in ET.fromstring(library).find(f'{{{NS}}}defs'):
        image = group.find(f'{{{NS}}}image')
        if image is None:
            continue
        data = base64.b64decode(image.get('href').split(',', 1)[1], validate=True)
        info = validate_png(data)
        cw, ch = float(image.get('width')), float(image.get('height'))
        iw, ih = info['size']
        scale = min(cw / iw, ch / ih)
        x = float(image.get('x')) + (cw - iw * scale) / 2
        y = float(image.get('y')) + (ch - ih * scale) / 2
        left, top, right, bottom = info.get('visible_bbox', info['content_bbox'])
        rows.append({'id': group.get('id'), 'bounds': [x + left * scale, y + top * scale,
                                                      x + right * scale, y + bottom * scale]})
    return rows


class Renderer(vector.Renderer):
    def prepare(self, *, on_asset=None):
        from asset_review import MANIFEST, load_review_images
        reviewed = (load_review_images(self.output, self.script, complete=True)
                    if on_asset is None and (self.output / MANIFEST).exists() else {})
        write_asset_prompts(self.script, self.output, self.style_context)
        migrate_asset_image_cache(self.output / 'generated_images')
        generator = None
        characters = CharacterAssets(self.style_context, self.output)
        root = ET.Element(f"{{{NS}}}svg", {"viewBox": "0 0 1920 1080"})
        defs = ET.SubElement(root, f"{{{NS}}}defs", {"id": "shared-assets"})
        assets_dir = self.output / "assets"
        assets_dir.mkdir(exist_ok=True)
        metadata = []
        specs = image_specs(self.script)
        total = sum(len({characters.image_key(a, pose)
                        for pose in [a['base_pose'], *(p['description'] for p in a['poses'])]}) for a in specs)
        completed = 0
        self.progress('images', completed, total)
        for asset in specs:
            generated = {}
            files = {}
            supplied = (uploaded_background(self.output, asset['illustration_number'])
                        if 'illustration_number' in asset else None)
            if supplied is not None and asset['poses']:
                raise ValueError('Ảnh nền tải lên không có pose hoặc morph.')
            template_character = characters.enabled and is_template_character(asset)
            character = characters.enabled and asset['category'] == 'character'
            for aid, pose in [(asset["id"], asset["base_pose"]),
                              *((p["id"], p["description"]) for p in asset["poses"])]:
                key = characters.image_key(asset, pose)
                if key not in generated:
                    print(f"  Asset: {asset['id']} ({pose})…", flush=True)
                    try:
                        if supplied is not None:
                            generated[key] = supplied
                            if reviewed and reviewed[aid][0].read_bytes() != supplied[0].read_bytes():
                                raise ValueError('Ảnh nền không khớp PNG đã xác nhận. Hãy tạo lại đồ họa.')
                        elif reviewed:
                            generated[key] = reviewed[aid]
                        else:
                            selected = pose_asset(asset, pose)
                            references = characters.references(selected) if template_character else []
                            if not references:
                                for index, phase in enumerate(self.script['phases'], 1):
                                    still = self.output / f'phase_{index}.preview.png'
                                    if still.is_file() and asset['id'] in json.dumps(phase):
                                        references = [still]
                                        break
                            prompt = asset_prompt(self.script, selected, pose, self.style_context)
                            prompt += reference_prompt(references, self.output)
                            if template_character:
                                prompt += characters.assembly_prompt(selected)
                            (self.output / 'prompts' / f'image_{vector.digest(aid)[:16]}.txt').write_text(
                                prompt, encoding='utf-8')
                            if generator is None:
                                generator = ImageAssetGenerator(self.output / 'generated_images', resume=True)
                            generated[key] = generator.generate(
                                prompt, transparent=asset["transparent"],
                                requested_size=[asset["width"], asset["height"]], reference_images=references,
                                legacy_prompts=[legacy_asset_prompt(self.script, selected, pose, self.style_context)
                                                + reference_prompt(references, self.output)
                                                + (characters.assembly_prompt(selected) if template_character else '')])
                        print('    Đã dùng lại ảnh có sẵn.' if generated[key][1].get('resumed')
                              else '    Đã sinh ảnh mới.', flush=True)
                    except ValueError as error:
                        raise ValueError(f"Asset {asset['id']} ({pose}): {error}") from error
                    completed += 1
                    self.progress('images', completed, total)
                path, info = generated[key]
                data = path.read_bytes()
                if key not in files:
                    filename = vector.digest(aid)[:16] + ".png"
                    relative = 'characters/poses/' + filename if character else filename
                    target = assets_dir / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                    files[key] = relative
                relative = files[key]
                group = ET.SubElement(defs, f"{{{NS}}}g", {"id": aid})
                if supplied is not None:
                    ET.SubElement(group, f"{{{NS}}}rect", {
                        'width': str(asset['width']), 'height': str(asset['height']), 'fill': '#ffffff'})
                ET.SubElement(group, f"{{{NS}}}image", {
                    "href": "data:image/png;base64," + base64.b64encode(data).decode("ascii"),
                    "x": str(-asset["width"] / 2 if asset["transparent"] else 0),
                    "y": str(-asset["height"] / 2 if asset["transparent"] else 0),
                    "width": str(asset["width"]), "height": str(asset["height"]),
                    "preserveAspectRatio": "xMidYMid meet"})
                metadata.append({**info, "id": aid, "pose": pose, "file": "assets/" + relative,
                                 "sha256": hashlib.sha256(data).hexdigest()})
                if on_asset is not None:
                    on_asset(metadata[-1])
        self.library = ET.tostring(root, encoding="unicode")
        self.geometry = measured_geometry(self.library)
        bounds = {row['id']: row['bounds'] for row in self.geometry}
        for row in metadata:
            row['render_bounds'] = bounds[row['id']]
        self.fingerprint = vector.digest({"version": VERSION, "script": self.script, "library": self.library, "style": self.style_context})
        (self.output / "assets.svg").write_text(self.library, encoding="utf-8")
        (self.output / "assets.meta.json").write_text(json.dumps({"renderer": VERSION,
            "fingerprint": self.fingerprint, "assets": metadata}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return self

    def clean_phase(self, raw, index):
        # Strip only program-inserted cache layers before the strict SVG validator.
        # The trusted PNG library is always reattached from validated local images.
        if f'data-renderer="{VERSION}"' in raw:
            root = ET.fromstring(raw)
            if root.get("data-fingerprint") != self.fingerprint:
                raise ValueError("Cache khác kịch bản/thư viện/phiên bản đồ họa.")
            for element in list(root):
                if element.get("id") in {"program-assets", "program-captions"}:
                    root.remove(element)
            root.set("data-renderer", vector.VERSION)
            raw = ET.tostring(root, encoding="unicode")
        # Parse untrusted SVG through the existing security checks BEFORE browser
        # inspection. Remove only the machine contract for the vector validator.
        parsed = vector.parse_svg(raw, self.cleaner, animation=True)
        phase = self.script['phases'][index - 1]
        if phase.get('background_image') is not None:
            expected = background_id(phase['background_image'])
            artwork = parsed.find(f'{{{NS}}}g[@id="artwork"]')
            node = artwork[0] if artwork is not None and len(artwork) else None
            backgrounds = {a['id'] for a in self.script['assets'] if a['category'] == 'background'}
            uses = [use for use in parsed.findall(f'.//{{{NS}}}use')
                    if use.get('href', '').lstrip('#').split('--pose-', 1)[0] in backgrounds]
            if (node is None or uses != [node] or node.tag != f'{{{NS}}}use'
                    or node.get('href') != '#' + expected or set(artwork.attrib) != {'id'}
                    or set(node.attrib) - {'id', 'href', 'x', 'y'}
                    or node.get('x', '0') != '0' or node.get('y', '0') != '0'):
                raise ValueError('Ảnh nền tải lên phải là use đầu tiên trực tiếp trong artwork, '
                                 f'href="#{expected}", không transform/class/style; '
                                 'artwork chỉ có id, không dùng nền khác. Đặt chủ thể trong nhóm con.')
        align_background_relation_spaces(parsed, {asset['id'] for asset in image_specs(self.script)
                                                  if asset['category'] == 'background'})
        clamp_rounded_relation_times(parsed, self.script['phases'][index - 1]['duration'])
        align_overlapping_causality(parsed, self.script['phases'][index - 1])
        cover_visible_background_support(parsed, {asset['id'] for asset in image_specs(self.script)
                                                  if asset['category'] == 'background'},
                                         self.script['phases'][index - 1]['duration'])
        ids = {e.get('id') for e in ET.fromstring(self.library).iter() if e.get('id')}
        # Validate before merging handoffs so an invalid short-lived incoming
        # relation cannot disappear as a side effect of normalization.
        contract, _ = validate_contract(parsed, self.script['phases'][index - 1], ids)
        if phase.get('illustration_events'):
            from asset_review import phase_images
            local = {asset['assetId'] for asset in phase_images(self.script, image_specs(self.script))[index - 1]['assets']}
            for instance in contract['instances']:
                if instance['mode'] == 'overlay' and instance['asset'].split('--pose-', 1)[0] not in local:
                    raise ValueError(f"Asset {instance['asset']} không thuộc phase {index}. "
                                     'Không dùng đồ họa phase trước thay ảnh chú giải @image_N; '
                                     'chương trình tự chèn ảnh tải lên, hãy chừa trống vùng ảnh.')
        align_morph_relation_handoffs(parsed, self.script['phases'][index - 1])
        contract, description = validate_contract(parsed, self.script['phases'][index - 1], ids)
        parsed.remove(description)
        raw = ET.tostring(parsed, encoding='unicode')
        result = super().clean_phase(raw, index)
        # Each PNG group is self-contained. Embed only those used by this scene,
        # so a multi-scene player does not decode every full-resolution PNG nine times.
        root = ET.fromstring(result)
        used = {(e.get('href') or e.get('{http://www.w3.org/1999/xlink}href', ''))[1:]
                for e in root.findall(f'.//{{{NS}}}use')}
        defs = root.find(f'{{{NS}}}defs[@id="program-assets"]')
        for group in list(defs):
            if group.get('id') not in used:
                defs.remove(group)
        root.set('data-renderer', VERSION)
        root.insert(1, description)
        result = ET.tostring(root, encoding='unicode')
        if not hasattr(self, 'geometry'):
            self.geometry = measured_geometry(self.library)
        check_scene(result, contract, {r['id']: r for r in self.geometry},
                    self.script['phases'][index - 1], self.output, index)
        return result

    def render(self, index, previous=None):
        prompt = phase_prompt(self.script, index,
                              prompt_library(self.script, self.geometry, index=index, previous=previous),
                              previous, style_context=self.style_context)
        (self.output / "prompts" / f"phase_{index}.txt").write_text(prompt, encoding="utf-8")
        candidate = self.output / f"phase_{index}.candidate.svg"
        candidate_meta = self.output / f"phase_{index}.candidate.json"
        last_raw = ""
        error = ""
        try:
            reusable = (candidate.is_file() and candidate.stat().st_size <= 250_000
                        and json.loads(candidate_meta.read_text(encoding='utf-8')).get('fingerprint') == self.fingerprint)
        except (OSError, ValueError, AttributeError):
            reusable = False
        if reusable:
            last_raw = candidate.read_text(encoding="utf-8")
            try:
                return self.clean_phase(last_raw, index)
            except ValueError as problem:
                error = str(problem)
        for attempt in range(3):
            feedback = ""
            if error:
                feedback = "\nLẦN TRƯỚC LỖI: " + error
                if last_raw and len(last_raw) <= 60_000:
                    feedback += ("\nSVG TRƯỚC CẦN SỬA (giữ bố cục và các phần đúng; sửa lỗi nêu trên):\n"
                                 "```svg\n" + last_raw + "\n```")
                feedback += "\nTrả lại SVG đầy đủ đã sửa."
            raw = self.request(prompt + feedback)
            try:
                last_raw = self.cleaner(raw, require_animation=True)
                temporary = candidate.with_suffix('.tmp')
                temporary.write_text(last_raw, encoding='utf-8')
                temporary.replace(candidate)
                candidate_meta.write_text(json.dumps({'fingerprint': self.fingerprint}), encoding='utf-8')
            except ValueError:
                last_raw = ""
            try:
                return self.clean_phase(raw, index)
            except ValueError as problem:
                error = str(problem)
                print(f"  Lần {attempt + 1}: {error}", flush=True)
        raise ValueError(error)
