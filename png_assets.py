"""PNG generation and immutable asset manifests for Motion Canvas scenes."""
import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import re
from PIL import Image, ImageOps

from image_asset_generator import ImageAssetGenerator, validate_png, atomic_write
from backend.illustrations import uploaded_background
from scene_logic import REAL_WORLD_RULES
from render_style import style_prompt, load_render_style


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def normalize_assets(script, context):
    """Use full kit media for named characters and native geometry for motion."""
    result = copy.deepcopy(script)
    from motion_policy import articulated_assets
    articulated = articulated_assets(result)
    for asset in result['assets']:
        if asset.get('animation_mode', 'static') not in ('static', 'kit_media'):
            raise ValueError(f"{asset['id']}: animation_mode không còn được hỗ trợ.")
        if any(field in asset for field in ('template_id', 'preset_id', 'rig_type', 'rig_views')):
            raise ValueError(f"{asset['id']}: dữ liệu kit nhân vật từ bộ phận không còn được hỗ trợ.")
        default = 'code' if asset.get('category') in ('effect', 'ui') else 'png'
        asset.setdefault('render_mode', default)
        if asset.get('illustration_number') is not None:
            asset['render_mode'] = 'png'
        elif asset.get('animation_mode') == 'kit_media':
            asset['render_mode'] = 'png'
            continue
        if (asset['id'] in articulated and asset.get('category') == 'character'
                and asset.get('illustration_number') is None):
            asset['render_mode'] = 'code'
        if asset['render_mode'] == 'code':
            asset.pop('animation_mode', None)
            continue
    return result


def uploaded_references(output):
    """Normalize reference copies to PNG without modifying the original uploads."""
    root = Path(output).resolve()
    path = root / 'references.json'
    rows = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else []
    references = []
    for row in rows:
        if row['kind'] != 'reference':
            continue
        source = (root / row['src']).resolve()
        if not source.is_relative_to(root / 'assets'):
            raise ValueError('Đường dẫn ảnh tham chiếu không hợp lệ.')
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != row['sha256']:
            raise ValueError('Ảnh tham chiếu đã thay đổi.')
        target = root / 'assets/references' / f"{row['sha256']}.png"
        with Image.open(io.BytesIO(data)) as image:
            stream = io.BytesIO()
            ImageOps.exif_transpose(image).convert('RGBA').save(stream, format='PNG')
        atomic_write(target, stream.getvalue())
        references.append(target)
    return references[:4]


def asset_spec(script):
    variants = {}
    for phase in script["phases"]:
        for action in phase["actions"]:
            if action["type"] == "morph":
                poses = variants.setdefault(action["target"], {})
                for endpoint in ("from", "to"):
                    pose = action[endpoint].get("pose")
                    if pose:
                        poses[pose] = None
    return [{**asset, "poses": [{"id": f'{asset["id"]}--pose-{i}', "description": pose}
                                for i, pose in enumerate(variants.get(asset["id"], {}), 1)]}
            for asset in script["assets"]]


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
    # Only omit physical files when every visible use is inside a static PNG.
    # Keep an asset available if another phase needs its independent scene layer.
    grouped = {item['assetId'] for phase in script['phases']
               for cue in phase.get('character_media', []) if cue.get('static_composite')
               for item in cue.get('interactions', []) if item['owner'] == 'actor'}
    from character_media import composition_for_phase
    separate = set()
    for phase in script['phases']:
        included = {item['assetId'] for cue in phase.get('character_media', [])
                    if cue.get('static_composite') for item in cue.get('interactions', [])
                    if item['owner'] == 'actor'}
        separate.update(row['id'] for row in (composition_for_phase(script, phase) or {}).get('external_assets', [])
                        if row['id'] not in included)
        separate.update(item['assetId'] for cue in phase.get('character_media', [])
                        for item in cue.get('interactions', []) if item['owner'] == 'scene')
    omitted = grouped - separate
    for asset in asset_spec(script):
        if asset.get('render_mode') == 'code' or asset.get('animation_mode') == 'kit_media':
            continue
        if asset['id'] in omitted:
            continue
        background = asset["category"] == "background"
        sizes = re.findall(r"(\d+)\s*[x×]\s*(\d+)", asset.get("description", ""))
        width, height = (tuple(asset['image_size']) if 'image_size' in asset else
                         (1920, 1080) if background else
                         (max(int(w) for w, _ in sizes), max(int(h) for _, h in sizes)) if sizes else (512, 512))
        if not 1 <= width <= 8192 or not 1 <= height <= 8192:
            raise ValueError(f"{asset['id']}: kích thước asset ngoài khoảng 1..8192.")
        first = re.search(r"\bpose\s+([\w-]+)\s*:", asset.get("description", ""), re.I)
        base_pose = first[1] if first else (asset["poses"][0]["description"] if asset["poses"] else "default")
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
            + "\nILLUSTRATION SKILL:\n" + style_prompt(style_context or load_render_style('character-cartoon'))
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
    description = re.sub(r'(?:Có các pose|gồm các pose riêng|Các pose cần dùng):?[^.]*\.',
                         '', description, flags=re.I)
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
              'ASSET OWNERSHIP: Render only this asset, never another object mentioned as a '
              'contact target in its description or pose. Held, carried, touched, discovered or '
              'planted props belong to their own animation layers, including their glow. '
              'For a character, draw empty hands shaped for the requested contact; do not '
              'paint the held object into the fingers, even when the pose says holding it. '
              'A reference image supplies identity, not permission to copy its props or effects. '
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
            name = digest(aid)[:16]
            (prompts / f"image_{name}.txt").write_text(
                asset_prompt(script, asset, pose, style_context), encoding="utf-8")


class PNGAssetLibrary:
    def __init__(self, script, output, *, style_context=None, on_progress=None):
        self.script = normalize_assets(script, style_context or {})
        self.output = Path(output)
        self.context = style_context or {}
        self.progress = on_progress or (lambda *args: None)

    def prepare(self, *, on_asset=None):
        from asset_review import MANIFEST, load_review_images
        self.output.mkdir(parents=True, exist_ok=True)
        from character_composition import prepare_composition
        self.script = prepare_composition(self.script, self.output)
        write_asset_prompts(self.script, self.output, self.context)
        specs = image_specs(self.script)
        # A previously approved background can still contain a support/object
        # reassigned by the new plan. Revalidate those recipes through the image
        # cache rather than blindly accepting the old review's same asset ID.
        changed = set(self.script.get('composition_changed_assets', []))
        changed_images = any(asset['id'] in changed for asset in specs)
        reviewed = (load_review_images(self.output, self.script, complete=True)
                    if specs and not changed_images and on_asset is None and (self.output / MANIFEST).exists() else {})
        if specs:
            migrate_asset_image_cache(self.output / 'generated_images')
        visual_references = uploaded_references(self.output) if specs else []
        total = sum(1 + len(a['poses']) for a in specs)
        self.progress('images', 0, total)
        metadata, completed, generator = [], 0, None
        for asset in specs:
            generated, files, identity = {}, {}, []
            supplied = (uploaded_background(self.output, asset['illustration_number'])
                        if 'illustration_number' in asset else None)
            if supplied and asset['poses']:
                raise ValueError('Ảnh nền tải lên không có pose hoặc morph.')
            for aid, pose in [(asset['id'], asset['base_pose']),
                              *((p['id'], p['description']) for p in asset['poses'])]:
                key = (asset['id'], pose)
                if key not in generated:
                    if supplied:
                        generated[key] = supplied
                        if reviewed and reviewed[aid][0].read_bytes() != supplied[0].read_bytes():
                            raise ValueError('Ảnh nền không khớp PNG đã xác nhận.')
                    elif reviewed:
                        generated[key] = reviewed[aid]
                    else:
                        refs = [*identity, *visual_references][:5]
                        prompt = asset_prompt(self.script, asset, pose, self.context)
                        (self.output / 'prompts' / f'image_{digest(aid)[:16]}.txt').write_text(prompt, encoding='utf-8')
                        if generator is None:
                            generator = ImageAssetGenerator(self.output / 'generated_images', resume=True)
                        # Older character recipes allowed contact props to be painted in.
                        legacy = ([] if asset['category'] == 'character' else
                                  [legacy_asset_prompt(self.script, asset, pose, self.context)])
                        try:
                            generated[key] = generator.generate(prompt, transparent=asset['transparent'],
                                requested_size=[asset['width'], asset['height']], reference_images=refs,
                                legacy_prompts=legacy)
                        except ValueError as error:
                            raise ValueError(f"Asset {asset['id']} ({pose}): {error}") from error
                    identity = identity or [generated[key][0]]
                    completed += 1
                    self.progress('images', completed, total)
                path, _ = generated[key]
                data = path.read_bytes()
                info = validate_png(data, transparent=asset['transparent'])
                if key not in files:
                    relative = f'assets/{digest(aid)[:16]}.png'
                    atomic_write(self.output / relative, data)
                    files[key] = relative
                row = {**info, 'id': aid, 'pose': pose, 'file': files[key],
                       'sha256': hashlib.sha256(data).hexdigest(), 'resumed': False,
                       'display_size': [asset['width'], asset['height']],
                       'assetId': asset['id'], 'transparent': asset['transparent']}
                metadata.append(row)
                if on_asset:
                    on_asset(row)
        atomic_write(self.output / 'scene_reference_assets.json', json.dumps(metadata, ensure_ascii=False).encode())
        from character_media import prepare_media
        media_rows, _ = prepare_media(self.script, self.context, self.output)
        self.metadata = metadata + media_rows
        atomic_write(self.output / MANIFEST, json.dumps(
            {'version': 2 if any(r.get('role') for r in metadata) else 1,
             'assets': [{k: row[k] for k in ('id', 'pose', 'file', 'sha256', 'size')} for row in metadata]},
            ensure_ascii=False, indent=2).encode())
        self.fingerprint = digest({'script': self.script, 'style': self.context, 'assets': self.metadata})
        atomic_write(self.output / 'png_assets.json', json.dumps(
            {'version': 1, 'assets': self.metadata}, ensure_ascii=False, indent=2).encode())
        return self


def embedded_assets(output, metadata):
    """Only verified PNG/GIF bytes reach the compiler; no URLs from scene code."""
    root = Path(output).resolve()
    result = {}
    for row in metadata:
        path = (root / row['file']).resolve()
        is_gif = row.get('role') == 'kit_media_gif' and path.suffix == '.gif'
        if not path.is_relative_to(root / 'assets') or (path.suffix != '.png' and not is_gif):
            raise ValueError('Đường dẫn PNG không hợp lệ.')
        data = path.read_bytes()
        if is_gif:
            from backend.character_kit_gif import validate_motion_gif
            validate_motion_gif(data)
        else:
            validate_png(data)
        if hashlib.sha256(data).hexdigest() != row['sha256']:
            raise ValueError(('GIF' if is_gif else 'PNG') + ' đã thay đổi sau khi dựng cảnh.')
        result[row['id']] = ('data:image/gif;base64,' if is_gif else 'data:image/png;base64,') + base64.b64encode(data).decode('ascii')
    return result


