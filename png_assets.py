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
from character_assets import CharacterAssets, pose_asset, reference_prompt
from character_presets import is_template_character
from backend.illustrations import uploaded_background
from scene_logic import REAL_WORLD_RULES
from render_style import style_prompt, load_render_style, code_only_style


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def normalize_assets(script, context):
    """Enforce the selected style's asset policy, including saved screenplays."""
    result = copy.deepcopy(script)
    code_only = code_only_style(context)
    from motion_policy import articulated_assets
    articulated = articulated_assets(result)
    for asset in result['assets']:
        if code_only:
            asset['render_mode'] = 'code'
            asset['render_reason'] = 'Draw entirely with native Motion Canvas nodes, paths and text.'
            asset.pop('illustration_number', None)
            asset.pop('image_size', None)
            asset.pop('animation_mode', None)
            continue
        default = 'code' if asset.get('category') in ('effect', 'ui') else 'png'
        asset.setdefault('render_mode', default)
        if asset.get('category') == 'character' and asset.get('rig_type', 'biped') == 'biped':
            asset['render_mode'] = 'png'
        if (asset['id'] in articulated or asset.get('animation_mode') == 'rigged_png') and asset.get('illustration_number') is None:
            if asset.get('category') == 'character' and asset.get('rig_type', 'biped') == 'biped':
                asset['render_mode'] = 'png'
                asset['animation_mode'] = 'rigged_png'
                asset['render_reason'] = 'Preserve illustrated PNG identity; animate painted parts with the trusted skeletal rig.'
            elif asset.get('category') != 'character':
                asset['render_mode'] = 'code'
                asset['render_reason'] = 'Deform geometry continuously; no full-body pose dissolves.'
        if asset.get('illustration_number') is not None:
            asset['render_mode'] = 'png'
    if code_only:
        for phase in result['phases']:
            phase.pop('illustration_events', None)
            phase.pop('background_image', None)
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
                    preset_id = action[endpoint].get("preset_id")
                    if not pose:
                        continue
                    previous = poses.get(pose)
                    if previous and preset_id and previous != preset_id:
                        raise ValueError(f'{action["target"]}: pose {pose!r} có nhiều preset_id khác nhau.')
                    if pose not in poses or preset_id:
                        poses[pose] = preset_id
    return [{**asset, "poses": [{"id": f'{asset["id"]}--pose-{i}', "description": pose,
                                  **({"preset_id": preset} if preset else {})}
                                for i, (pose, preset) in enumerate(variants.get(asset["id"], {}).items(), 1)]}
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
    for asset in asset_spec(script):
        if asset.get('render_mode') == 'code':
            continue
        if asset.get('animation_mode') == 'rigged_png':
            from character_rigs import rig_views
            views = rig_views(script, asset)
            specs.append({**asset, 'width': 768, 'height': 1024, 'reference_size': [768,1024],
                          'transparent': True, 'base_pose': 'rig:'+views[0], 'rig_views': views,
                          'poses': [{'id': asset['id']+'--view-'+v, 'description': 'rig:'+v} for v in views[1:]]})
            continue
        background = asset["category"] == "background"
        sizes = re.findall(r"(\d+)\s*[x×]\s*(\d+)", asset.get("description", ""))
        width, height = (tuple(asset['image_size']) if 'image_size' in asset else
                         (1920, 1080) if background else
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
                asset_prompt(script, pose_asset(asset, pose), pose, style_context), encoding="utf-8")


class PNGAssetLibrary:
    def __init__(self, script, output, *, style_context=None, on_progress=None):
        self.script = normalize_assets(script, style_context or {})
        self.output = Path(output)
        self.context = style_context or {}
        self.progress = on_progress or (lambda *args: None)

    def prepare(self, *, on_asset=None):
        from asset_review import MANIFEST, load_review_images
        self.output.mkdir(parents=True, exist_ok=True)
        write_asset_prompts(self.script, self.output, self.context)
        specs = image_specs(self.script)
        reviewed = (load_review_images(self.output, self.script, complete=True)
                    if specs and on_asset is None and (self.output / MANIFEST).exists() else {})
        if specs:
            migrate_asset_image_cache(self.output / 'generated_images')
        characters = CharacterAssets(self.context, self.output)
        visual_references = uploaded_references(self.output) if specs else []
        from character_rigs import rig_image_count
        total = sum(len({characters.image_key(a, pose) for pose in
                        [a['base_pose'], *(p['description'] for p in a['poses'])]})
                    if a.get('animation_mode') != 'rigged_png' else rig_image_count(self.script,a) for a in specs)
        self.progress('images', 0, total)
        metadata, completed, generator = [], 0, None
        for asset in specs:
            if asset.get('animation_mode') == 'rigged_png':
                from character_rigs import CharacterRigLibrary
                if generator is None:
                    generator = ImageAssetGenerator(self.output / 'generated_images', resume=True)
                def rig_image_ready():
                    nonlocal completed
                    completed += 1
                    self.progress('images', completed, total)
                refs = (characters.references(asset) if characters.enabled and is_template_character(asset)
                        else visual_references)
                rigged = CharacterRigLibrary(self.script, self.output, self.context, generator,
                                             on_image=rig_image_ready).prepare(asset, refs)
                metadata.extend(rigged)
                if on_asset:
                    for row in rigged:
                        on_asset(row)
                continue
            generated, files, identity = {}, {}, []
            supplied = (uploaded_background(self.output, asset['illustration_number'])
                        if 'illustration_number' in asset else None)
            if supplied and asset['poses']:
                raise ValueError('Ảnh nền tải lên không có pose hoặc morph.')
            template = characters.enabled and is_template_character(asset)
            for aid, pose in [(asset['id'], asset['base_pose']),
                              *((p['id'], p['description']) for p in asset['poses'])]:
                key = characters.image_key(asset, pose)
                if key not in generated:
                    if supplied:
                        generated[key] = supplied
                        if reviewed and reviewed[aid][0].read_bytes() != supplied[0].read_bytes():
                            raise ValueError('Ảnh nền không khớp PNG đã xác nhận.')
                    elif reviewed:
                        generated[key] = reviewed[aid]
                    else:
                        selected = pose_asset(asset, pose)
                        refs = characters.references(selected) if template else [*identity, *visual_references][:5]
                        prompt = asset_prompt(self.script, selected, pose, self.context)
                        prompt += reference_prompt(refs, self.output)
                        if template:
                            prompt += characters.assembly_prompt(selected)
                        (self.output / 'prompts' / f'image_{digest(aid)[:16]}.txt').write_text(prompt, encoding='utf-8')
                        if generator is None:
                            generator = ImageAssetGenerator(self.output / 'generated_images', resume=True)
                        # Older character recipes allowed contact props to be painted in.
                        legacy = ([] if asset['category'] == 'character' else
                                  [legacy_asset_prompt(self.script, selected, pose, self.context)
                                   + reference_prompt(refs, self.output)])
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
                    subdir = 'characters/poses/' if characters.enabled and asset['category'] == 'character' else ''
                    relative = f'assets/{subdir}{digest(aid)[:16]}.png'
                    atomic_write(self.output / relative, data)
                    files[key] = relative
                row = {**info, 'id': aid, 'pose': pose, 'file': files[key],
                       'sha256': hashlib.sha256(data).hexdigest(), 'resumed': False,
                       'display_size': [asset['width'], asset['height']],
                       'assetId': asset['id'], 'transparent': asset['transparent']}
                metadata.append(row)
                if on_asset:
                    on_asset(row)
        self.metadata = metadata
        atomic_write(self.output / MANIFEST, json.dumps(
            {'version': 2 if any(r.get('role') for r in metadata) else 1,
             'assets': [{k: row[k] for k in ('id', 'pose', 'file', 'sha256', 'size')} for row in metadata]},
            ensure_ascii=False, indent=2).encode())
        self.fingerprint = digest({'script': self.script, 'style': self.context, 'assets': metadata})
        atomic_write(self.output / 'png_assets.json', json.dumps(
            {'version': 1, 'assets': metadata}, ensure_ascii=False, indent=2).encode())
        return self


def embedded_assets(output, metadata):
    """Only verified PNG bytes reach the trusted compiler; no URLs from scene code."""
    root = Path(output).resolve()
    result = {}
    for row in metadata:
        path = (root / row['file']).resolve()
        if not path.is_relative_to(root / 'assets') or path.suffix != '.png':
            raise ValueError('Đường dẫn PNG không hợp lệ.')
        data = path.read_bytes()
        validate_png(data)
        if hashlib.sha256(data).hexdigest() != row['sha256']:
            raise ValueError('PNG đã thay đổi sau khi dựng cảnh.')
        result[row['id']] = 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')
    return result


