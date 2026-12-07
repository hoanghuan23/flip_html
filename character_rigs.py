"""Job-local illustrated cutout rigs. Images come from the image API, never geometry.

All calibration is measured on the final, resized PNG. Scene code receives only
validated descriptors and immutable image IDs, not filesystem paths or model text.
"""
import base64
import hashlib
import io
import json
import math
import os
import re
import unicodedata
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps, ImageChops

from image_asset_generator import atomic_write, validate_png, ImageServiceError

VERSION = 2
SUPPORTED_VERSIONS = (1, VERSION)
VIEWS = ('front', 'side_left', 'side_right', 'three_quarter_left', 'three_quarter_right', 'back')
# part, parent bone, proximal joint, distal joint, paint order
PARTS = (
    ('pelvis', None, 'pelvis', 'waist', 4),
    ('torso', 'pelvis', 'waist', 'neck', 7),
    ('head', 'torso', 'neck', 'crown', 10),
    ('upper_arm_L', 'torso', 'shoulder_L', 'elbow_L', 2),
    ('forearm_L', 'upper_arm_L', 'elbow_L', 'wrist_L', 3),
    ('hand_L', 'forearm_L', 'wrist_L', 'finger_L', 6),
    ('upper_arm_R', 'torso', 'shoulder_R', 'elbow_R', 11),
    ('forearm_R', 'upper_arm_R', 'elbow_R', 'wrist_R', 12),
    ('hand_R', 'forearm_R', 'wrist_R', 'finger_R', 13),
    ('thigh_L', 'pelvis', 'hip_L', 'knee_L', 0),
    ('shin_L', 'thigh_L', 'knee_L', 'ankle_L', 1),
    ('foot_L', 'shin_L', 'ankle_L', 'toe_L', 2),
    ('thigh_R', 'pelvis', 'hip_R', 'knee_R', 3),
    ('shin_R', 'thigh_R', 'knee_R', 'ankle_R', 4),
    ('foot_R', 'shin_R', 'ankle_R', 'toe_R', 5),
)
JOINTS = tuple(dict.fromkeys(j for _, _, a, b, _ in PARTS for j in (a, b)))
ANNOTATION_PREFIX = ('Visual annotation task. Inspect the attached images DIRECTLY and return the requested JSON only. '
                     'Do not call tools, run code, browse, generate/edit images, create files or ask questions. '
                     'Use the visible anatomical landmarks and supplied guide, not an external measurement workflow.\n')
PART_HINT = 'Do NOT fit the bone alone to fill the canvas: a short pelvis bone must keep the WIDE painted hips. '


def annotation_key(prompt, references):
    return digest({'prompt': ANNOTATION_PREFIX+prompt,
                   'references':[hashlib.sha256(p.read_bytes()).hexdigest() for p in references]})


def anchor_prompt(name, start, end, feedback='', *, anatomy_hint=True):
    anatomy = {
        'thigh': 'Hip to KNEE only; the knee is midway down the trousers, not the ankle or shoe. ',
        'shin': 'KNEE to ankle only; never measure waistband/hip to ankle as the shin. ',
        'upper_arm': 'Shoulder to ELBOW only; exclude neck, waist, wrist and hand from the bone. ',
        'forearm': 'ELBOW to wrist only, even when the hand is included in the painted layer. ',
        'foot': 'Ankle inside the shoe to shoe toe only; do not measure the trouser leg. ',
    }.get(name.rsplit('_', 1)[0], '') if anatomy_hint else ''
    return ('Measure the attached isolated '+name+' in its FINAL 512x512 PNG. '
            f'Return JSON {{"pivot":[x,y],"tip":[x,y]}} for the centres of joints {start} and {end}. '
            'Absolute PNG pixels. Both points must be in painted alpha, inside the overlap caps. '
            'The SECOND reference is the canonical crop: match the actual anatomical A/B points, '
            'NOT the top/bottom edges of this image or of its cutout. '
            'Do not include the cap extension in bone length. '+anatomy+feedback)


def motion_capabilities(script, asset, view=None):
    """Union the actual actions, not every motion a character could perform."""
    from motion_policy import action_motion
    capabilities = set()
    for phase in script['phases']:
        for action in phase['actions']:
            if action['target'] != asset['id'] or action_motion(action, asset) != 'articulated':
                continue
            if action['type'] != 'loop' and action.get('from') == action.get('to'):
                continue
            if view and action.get('rig_view') and action['rig_view'] != view:
                continue
            text = json.dumps({k: action.get(k) for k in ('from', 'to', 'note')}, ensure_ascii=False).lower()
            text = ''.join(c for c in unicodedata.normalize('NFD', text) if not unicodedata.combining(c)).replace('đ', 'd')
            found = set()
            for capability, pattern in (
                ('walk', r'\b(walk\w*|stepp?\w*|di bo|buoc|di chuyen)\b'),
                ('bend', r'\b(bend\w*|stoop\w*|crouch\w*|cui|gap nguoi)\b'),
                ('sit', r'\b(sit\w*|seat\w*|ngoi)\b'),
                ('reach', r'\b(reach\w*|grasp\w*|grab\w*|pick\w*|carry\w*|hold\w*|lift\w*|point\w*|voi tay|cam|nam|nhat|nhac|khuay|dua tay)\b'),
            ):
                if re.search(pattern, text):
                    found.add(capability)
            if action['type'] == 'move':
                found.add('walk')
            if not found:
                # Unknown physical poses need the core joints; do not silently
                # flatten a legacy morph whose prose we cannot classify.
                found.update(('walk', 'bend', 'sit', 'reach'))
            capabilities.update(found)
    return sorted(capabilities)


def part_groups(capabilities):
    """Image layers can share one bone while the invisible skeleton stays whole."""
    capabilities = set(capabilities)
    if not capabilities <= {'walk', 'bend', 'sit', 'reach'}:
        raise ValueError('Rig: khả năng chuyển động không hợp lệ.')
    if not capabilities:
        return {'torso': [p[0] for p in PARTS]}
    spine = bool(capabilities & {'bend', 'sit'})
    groups = {'torso': ['torso', 'head'] + ([] if spine else ['pelvis'])}
    if spine:
        groups['pelvis'] = ['pelvis']
    for side in ('L', 'R'):
        upper, forearm, hand = (p+'_'+side for p in ('upper_arm', 'forearm', 'hand'))
        groups[upper] = [upper] if 'reach' in capabilities else [upper, forearm, hand]
        if 'reach' in capabilities:
            groups[forearm] = [forearm, hand]
        thigh, shin, foot = (p+'_'+side for p in ('thigh', 'shin', 'foot'))
        groups[thigh] = [thigh] if capabilities & {'walk', 'bend', 'sit'} else [thigh, shin, foot]
        if capabilities & {'walk', 'bend', 'sit'}:
            groups[shin], groups[foot] = [shin], [foot]
    return groups


def layer_specs(groups):
    owners = {member: name for name, members in groups.items() for member in members}
    specs = []
    for name, parent, start, end, z in PARTS:
        if name not in groups:
            continue
        parent = owners[parent] if parent else None
        specs.append((name, None if parent == name else parent, start, end, z))
    return specs


def rig_image_count(script, asset, *, metadata=False):
    return sum(len(part_groups(motion_capabilities(script, asset, view))) + (2 if metadata else 1)
               for view in rig_views(script, asset))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()


def rig_views(script, asset):
    declared = asset.get('rig_views')
    if declared:
        return list(dict.fromkeys(declared))
    views = []
    for phase in script['phases']:
        for action in phase['actions']:
            if action['target'] != asset['id']:
                continue
            view = action.get('rig_view')
            if view:
                views.append(view)
            elif action['type'] == 'move' and 'x' in action['from'] and 'x' in action['to']:
                views.append('side_right' if action['to']['x'] >= action['from']['x'] else 'side_left')
    return list(dict.fromkeys(views)) or ['three_quarter_right']


def point(value, label):
    if (not isinstance(value, list) or len(value) != 2 or
            any(type(n) not in (int, float) or not math.isfinite(n) for n in value)):
        raise ValueError(f'Rig: {label} cần hai tọa độ hữu hạn.')
    return value


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def align_joints_to_alpha(joints, alpha, height):
    """Correct small annotation edge errors without changing the painted anatomy.

    Larger errors must be remeasured. All layers use the same corrected joint,
    including both sides of a connection; part-local anchors are never moved.
    """
    tolerance = max(3, min(12, height * .012))
    result = {}
    for name, q in joints.items():
        x, y = map(round, q)
        if 0 <= x < alpha.width and 0 <= y < alpha.height and alpha.getpixel((x, y)) >= 32:
            result[name] = list(q)
            continue
        candidates = []
        radius = math.ceil(tolerance)
        for py in range(max(0, y-radius), min(alpha.height, y+radius+1)):
            for px in range(max(0, x-radius), min(alpha.width, x+radius+1)):
                d = distance(q, [px, py])
                if d <= tolerance and alpha.getpixel((px, py)) >= 128:
                    candidates.append((d, px, py))
        if not candidates:
            raise ValueError(f'Khớp {name} không chạm hình nhân vật chuẩn; cần đo lại giải phẫu.')
        _, px, py = min(candidates)
        result[name] = [px, py]
    return result


def alpha_fitted_size(alpha, pivot, tip, start, end):
    angle=math.atan2(end[1]-start[1],end[0]-start[0])-math.atan2(tip[1]-pivot[1],tip[0]-pivot[0])
    scale=distance(start,end)/distance(pivot,tip)
    c,s=math.cos(angle)*scale,math.sin(angle)*scale
    det=c*c+s*s
    affine=(c/det,s/det,pivot[0]-(c*start[0]+s*start[1])/det,
            -s/det,c/det,pivot[1]+(s*start[0]-c*start[1])/det)
    mapped=alpha.transform((768,1024),Image.Transform.AFFINE,affine,resample=Image.Resampling.BILINEAR)
    box=mapped.point(lambda value:255 if value>=8 else 0).getbbox()
    if not box:raise ValueError('Bộ phận nằm ngoài canvas sau khi ráp.')
    return [box[2]-box[0],box[3]-box[1]]


def foot_overlap_alpha(alpha, pivot, tip, start, end, reference_bounds):
    """Keep the shoe and ankle cap; exclude a generated length of shin above it.

    Coordinates stay on the same PNG. Only alpha above the canonical foot's top
    plus its permitted overlap is removed; width/toe/sole errors still fail the
    usual proportional checks. This cannot shrink a wrong shoe to fit the guard.
    """
    overlap=max(12,distance(start,end)*.15)
    top=reference_bounds[1]-overlap
    allowed=Image.new('L',(768,1024))
    ImageDraw.Draw(allowed).rectangle((0,max(0,top),767,1023),fill=255)
    angle=math.atan2(end[1]-start[1],end[0]-start[0])-math.atan2(tip[1]-pivot[1],tip[0]-pivot[0])
    scale=distance(start,end)/distance(pivot,tip)
    c,s=math.cos(angle)*scale,math.sin(angle)*scale
    # Destination is the original part PNG; look up allowed canonical pixels.
    affine=(c,-s,start[0]-c*pivot[0]+s*pivot[1],s,c,start[1]-s*pivot[0]-c*pivot[1])
    mask=allowed.transform(alpha.size,Image.Transform.AFFINE,affine,resample=Image.Resampling.NEAREST)
    return ImageChops.multiply(alpha,mask)


def validate_joints(joints, canvas, ground):
    if set(joints) != set(JOINTS):
        raise ValueError('Thiếu hoặc thừa điểm khớp của ảnh nhân vật chuẩn.')
    for name, q in joints.items():
        point(q,name)
        if not (0 <= q[0] < canvas[0] and 0 <= q[1] < canvas[1]):
            raise ValueError(f'Khớp {name} ngoài ảnh chuẩn.')
    if type(ground) not in (int,float) or not math.isfinite(ground) or not 0 < ground < canvas[1]:
        raise ValueError('Rig: groundY không hợp lệ.')
    height=ground-joints['crown'][1]
    if height <= 0 or joints['pelvis'][1] >= min(joints['ankle_L'][1],joints['ankle_R'][1]):
        raise ValueError('Rig: nhân vật phải đứng, hông nằm phía trên cổ chân.')
    for side in ('L','R'):
        upper=distance(joints['shoulder_'+side],joints['elbow_'+side])
        forearm=distance(joints['elbow_'+side],joints['wrist_'+side])
        hand=distance(joints['wrist_'+side],joints['finger_'+side])
        thigh=distance(joints['hip_'+side],joints['knee_'+side])
        shin=distance(joints['knee_'+side],joints['ankle_'+side])
        if upper <= 0 or not .45 <= forearm/upper <= 1.6 or forearm <= 0 or not .10 <= hand/forearm <= 1.10:
            raise ValueError(f'Tỷ lệ tay {side} sai: upper={upper:.1f}, forearm={forearm:.1f}, hand={hand:.1f}. '
                             'Wrist is the base of the palm, NOT the rolled sleeve/cuff; elbow is the arm bend.')
        if shin <= 0 or not .45 <= thigh/shin <= 2:
            raise ValueError(f'Tỷ lệ đùi/cẳng chân {side} sai.')
    return height


def checked_image(output, row):
    root = Path(output).resolve()
    relative = row.get('file', '')
    path = (root / relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(root / 'assets') or path.suffix != '.png':
        raise ValueError('Rig: đường dẫn ảnh không hợp lệ.')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != row['sha256']:
        raise ValueError('Rig: ảnh bộ phận đã thay đổi.')
    validate_png(data, transparent=True, expected_size=row['size'])
    return path


def validate_rig(rig, output=None):
    if not isinstance(rig, dict) or rig.get('version') not in SUPPORTED_VERSIONS or rig.get('view') not in VIEWS:
        raise ValueError('Rig: phiên bản hoặc góc nhìn không hợp lệ.')
    joints = rig.get('joints', {})
    if set(joints) != set(JOINTS):
        raise ValueError('Rig: thiếu hoặc thừa điểm khớp.')
    for key, value in joints.items():
        point(value, key)
    height = rig.get('height')
    if type(height) not in (int, float) or not math.isfinite(height) or height <= 0:
        raise ValueError('Rig: chiều cao không hợp lệ.')
    if not math.isclose(height,validate_joints(joints,rig['canvas'],rig['groundY']),abs_tol=.01):
        raise ValueError('Rig: chiều cao không khớp các điểm xương.')
    if rig['version'] != 1:
        caps=rig.get('capabilities')
        if not isinstance(caps,list) or any(not isinstance(c,str) for c in caps) or len(set(caps))!=len(caps):
            raise ValueError('Rig: danh sách chuyển động không hợp lệ.')
    groups = ({p[0]: [p[0]] for p in PARTS} if rig['version'] == 1
              else part_groups(rig.get('capabilities', [])))
    if set(rig.get('parts', {})) != set(groups):
        raise ValueError('Rig: các lớp ảnh không khớp chuyển động đã chọn.')
    for name, parent, start, end, _ in layer_specs(groups):
        part = rig['parts'][name]
        if rig['version'] != 1 and part.get('members') != groups[name]:
            raise ValueError(f'Rig: vùng ảnh gộp {name} không hợp lệ.')
        if (part.get('parent'), part.get('start'), part.get('end')) != (parent, start, end):
            raise ValueError(f'Rig: quan hệ xương {name} không hợp lệ.')
        a, b = point(part.get('pivot'), name + '.pivot'), point(part.get('tip'), name + '.tip')
        size = part.get('size')
        if not isinstance(size, list) or len(size) != 2 or any(type(n) is not int or not 1 <= n <= 8192 for n in size):
            raise ValueError(f'Rig: kích thước {name} không hợp lệ.')
        if not all(0 <= q[0] < size[0] and 0 <= q[1] < size[1] for q in (a, b)):
            raise ValueError(f'Rig: điểm neo {name} nằm ngoài PNG.')
        length = distance(joints[start], joints[end])
        if distance(a, b) < 3 or not .008 * height <= length <= .65 * height:
            raise ValueError(f'Rig: chiều dài xương {name} không hợp lý.')
        if type(part.get('z')) is not int or not -100 <= part['z'] <= 100:
            raise ValueError(f'Rig: thứ tự lớp {name} không hợp lệ.')
        if output is not None:
            path = checked_image(output, part)
            with Image.open(path) as image:
                alpha = image.convert('RGBA').getchannel('A')
                for q in (a, b):
                    x, y = round(q[0]), round(q[1])
                    region = alpha.crop((max(0, x-3), max(0, y-3), min(size[0], x+4), min(size[1], y+4)))
                    if region.getextrema()[1] < 32:
                        raise ValueError(f'Rig: điểm neo {name} không chạm vùng hình nhìn thấy.')
    # Ankle and toe geometry must describe a standing, supported biped.
    if joints['pelvis'][1] >= min(joints['ankle_L'][1], joints['ankle_R'][1]):
        raise ValueError('Rig: hông phải nằm phía trên chân.')
    if output is not None:
        checked_image(output, rig['master'])
        checked_image(output, rig['preview'])
    return rig


def rig_fingerprint(rig):
    return digest({k: rig[k] for k in ('version','assetId','view','height','groundY','joints','parts','smoothing','capabilities') if k in rig})


def load_rigs(output, *, required=False, expected=None):
    path = Path(output) / 'character_rigs.json'
    if not path.exists() and not required:
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data,dict) or data.get('version') not in SUPPORTED_VERSIONS or not isinstance(data.get('rigs'), dict):
        raise ValueError('Danh sách rig nhân vật không hợp lệ.')
    for key, rig in data['rigs'].items():
        validate_rig(rig, output)
        if rig.get('review',{}).get('passed') is not True:
            raise ValueError('Rig: ảnh ráp chưa qua kiểm tra chất lượng.')
        if key != rig['assetId'] + '@' + rig['view']:
            raise ValueError('Rig: ID không khớp chủ thể/góc nhìn.')
        fingerprint = rig_fingerprint(rig)
        if rig['preview'].get('rig_digest') != fingerprint:
            raise ValueError('Rig: dữ liệu khớp không khớp ảnh đã kiểm tra.')
        if expected is not None:
            preview = next((r for r in expected if r['id'] == rig['preview']['id']), {})
            if preview.get('rig_digest') != fingerprint:
                raise ValueError('Rig: manifest khớp không khớp metadata của cảnh.')
    return data['rigs']


def rig_rows(rig):
    return [rig['preview'], rig['master'], *rig['parts'].values()]


def assemble(rig, output):
    """Rest-pose proof assembled from exactly the PNGs consumed by Motion Canvas."""
    width, height = rig['canvas']
    canvas = Image.new('RGBA', (width, height))
    for part in sorted(rig['parts'].values(), key=lambda p: p['z']):
        start, end = rig['joints'][part['start']], rig['joints'][part['end']]
        pivot, tip = part['pivot'], part['tip']
        scale = distance(start, end) / distance(pivot, tip)
        angle = math.atan2(end[1]-start[1], end[0]-start[0]) - math.atan2(tip[1]-pivot[1], tip[0]-pivot[0])
        c, s = math.cos(angle) * scale, math.sin(angle) * scale
        det = c*c+s*s
        # Inverse affine maps destination rest-canvas pixels back to part pixels.
        affine = (c/det, s/det, pivot[0]-(c*start[0]+s*start[1])/det,
                  -s/det, c/det, pivot[1]+(s*start[0]-c*start[1])/det)
        with Image.open(Path(output)/part['file']) as image:
            layer = image.convert('RGBA').transform((width, height), Image.Transform.AFFINE, affine,
                                                     resample=Image.Resampling.BICUBIC)
        canvas.alpha_composite(layer)
    stream = io.BytesIO()
    canvas.save(stream, format='PNG')
    return stream.getvalue()


def preserve_visible_art(rig, output):
    """Partition the canonical painting; generated pixels only fill occluded joints.

    Independent image generations cannot reproduce identical collars, folds and
    facial details. A shared ownership matte guarantees those visible pixels stay
    canonical. Hidden caps paint only below a connected foreground part, so the
    assembled rest silhouette has no duplicated clothing or foreign cutout edges.
    """
    output=Path(output)
    with Image.open(output/rig['master']['file']) as image:
        master=image.convert('RGBA')
    width,height=master.size;alpha=master.getchannel('A')
    joints=align_joints_to_alpha(rig['joints'],alpha,rig['height'])
    rig['joints']=joints
    rig['height']=validate_joints(joints,rig['canvas'],rig['groundY'])
    groups = ({p[0]: [p[0]] for p in PARTS} if rig['version'] == 1
              else part_groups(rig['capabilities']))
    group_owners = {member: name for name, members in groups.items() for member in members}
    pixels=master.load();owners=Image.new('L',master.size);labels=owners.load()
    bone_data=[]
    hip_y=max(joints['hip_L'][1],joints['hip_R'][1])
    for index,(name,parent,start,end,_) in enumerate(PARTS,1):
        a,b=joints[start],joints[end];dx,dy=b[0]-a[0],b[1]-a[1];norm=dx*dx+dy*dy
        bone=math.sqrt(norm)
        factor=.55 if name=='head' else .42 if name=='torso' else .30 if name.startswith('thigh') else .25
        radius=max(8,bone*factor)
        if name=='pelvis':radius=max(radius,distance(joints['hip_L'],joints['hip_R'])*1.1)
        if 'left' in rig['view'] and name.endswith(('_L','_R')):
            counterpart=name[:-1]+('R' if name.endswith('_L') else 'L')
            z=next(p[4] for p in PARTS if p[0]==counterpart)
        else:
            z=next(p[4] for p in PARTS if p[0]==name)
        bone_data.append((index,name,a,dx,dy,norm,radius*radius,z))
    for y in range(height):
        for x in range(width):
            if pixels[x,y][3]==0:continue
            best,index=math.inf,1
            for candidate,name,a,dx,dy,norm,radius,z in bone_data:
                if name=='head' and y>joints['neck'][1]+rig['height']*.02:continue
                if name=='torso' and not joints['neck'][1]-20<=y<=joints['waist'][1]+20:continue
                if name=='pelvis' and not joints['waist'][1]-20<=y<=hip_y+rig['height']*.09:continue
                if name.startswith(('thigh','shin','foot')) and y<hip_y:continue
                if name.startswith('hand') and y<joints['wrist_'+name[-1]][1]-10:continue
                t=max(0,min(1,((x-a[0])*dx+(y-a[1])*dy)/norm))
                score=((x-a[0]-t*dx)**2+(y-a[1]-t*dy)**2)/radius-z*1e-7
                if score<best:best,index=score,candidate
            labels[x,y]=index
    indices={name:i for i,(name,*_) in enumerate(PARTS,1)}
    masks={name:owners.point(lambda value,targets={indices[m] for m in members}:255 if value in targets else 0)
           for name,members in groups.items()}
    original_parts=rig['parts'];result={}
    opaque=alpha.point(lambda a:255 if a>=250 else 0)
    for name,parent,start,end,z in layer_specs(groups):
        part=original_parts[name];z=part['z'];observed=masks[name]
        hidden=Image.new('L',master.size)
        adjacent=[]
        for child,p,a,_,_ in PARTS:
            if not p:continue
            child_group,parent_group=group_owners[child],group_owners[p]
            if child_group==parent_group:continue
            if child_group==name:adjacent.append((parent_group,joints[a]))
            elif parent_group==name:adjacent.append((child_group,joints[a]))
        area=sum(observed.histogram()[1:])
        bone=distance(joints[start],joints[end])
        radius=max(bone*.15,(area/max(bone,1))*.6)
        radius=min(radius,rig['height']*(.18 if name in ('pelvis','torso') else .09))
        for neighbour,q in adjacent:
            if original_parts[neighbour]['z']<=z:continue
            circle=Image.new('L',master.size);draw=ImageDraw.Draw(circle)
            draw.ellipse((q[0]-radius,q[1]-radius,q[0]+radius,q[1]+radius),fill=255)
            hidden=ImageChops.lighter(hidden,ImageChops.multiply(circle,masks[neighbour]))
        hidden=ImageChops.multiply(hidden,opaque)
        a,b=part['pivot'],part['tip'];s,e=joints[start],joints[end]
        scale=distance(s,e)/distance(a,b)
        angle=math.atan2(e[1]-s[1],e[0]-s[0])-math.atan2(b[1]-a[1],b[0]-a[0])
        c,t=math.cos(angle)*scale,math.sin(angle)*scale;d=c*c+t*t
        affine=(c/d,t/d,a[0]-(c*s[0]+t*s[1])/d,-t/d,c/d,a[1]+(t*s[0]-c*s[1])/d)
        with Image.open(output/part['file']) as image:
            generated=image.convert('RGBA').transform(master.size,Image.Transform.AFFINE,affine,
                                                    resample=Image.Resampling.BICUBIC)
        generated.putalpha(ImageChops.multiply(generated.getchannel('A'),hidden))
        visible=master.copy();visible.putalpha(ImageChops.multiply(alpha,observed))
        generated.alpha_composite(visible)
        stream=io.BytesIO();generated.save(stream,format='PNG');data=stream.getvalue()
        raw={'sha256':part['sha256'],'size':part['size'],'pivot':part['pivot'],'tip':part['tip']}
        # Distinct final filename preserves the raw painted completion for a
        # targeted visual repair without running the image provider again.
        file='assets/characters/rigs/'+digest([part['id'],'canonical',hashlib.sha256(data).hexdigest()])[:24]+'.png'
        atomic_write(output/file,data)
        info=validate_png(data,transparent=True)
        result[name]={**part,**info,'file':file,'display_size':info['size'],
                      'sha256':hashlib.sha256(data).hexdigest(),'pivot':s,'tip':e,'completion':raw}
    rig['parts']=result
    return original_parts


def reference_sheet(paths, destination):
    """Pack template references without exceeding the provider's five-image limit."""
    sheet = Image.new('RGBA', (1024, 1024), (245, 242, 235, 255))
    draw = ImageDraw.Draw(sheet)
    for i, path in enumerate(paths):
        with Image.open(path) as image:
            tile = image.convert('RGBA')
            tile.thumbnail((320, 450))
            x, y = (i % 3)*340, (i//3)*500
            sheet.alpha_composite(tile, (x+(320-tile.width)//2, y+25))
            draw.text((x+8, y+8), f'Reference {i+1}', fill='#222222')
    stream = io.BytesIO()
    sheet.save(stream, format='PNG')
    atomic_write(destination, stream.getvalue())
    return destination


class CharacterRigLibrary:
    def __init__(self, script, output, context, generator, *, request=None, on_image=None):
        from plant_kurzge import request_text
        self.script, self.output, self.context = script, Path(output), context
        self.generator, self.request = generator, request or request_text
        self.on_image = on_image or (lambda: None)
        path = self.output/'character_rigs.json'
        self.saved = json.loads(path.read_text())['rigs'] if path.exists() else {}
        requested = {a['id']+'@'+v for a in script['assets'] if a.get('animation_mode') == 'rigged_png'
                     for v in rig_views(script,a)}
        self.saved = {key: value for key, value in self.saved.items() if key in requested}

    def json_request(self, prompt, references, cache):
        from plant_kurzge import extract_json
        key = annotation_key(prompt,references)
        prompt = ANNOTATION_PREFIX+prompt
        refs = [base64.b64encode(p.read_bytes()).decode() for p in references]
        if cache.is_file():
            try:
                cached = json.loads(cache.read_text())
                if cached.get('key') == key:
                    return cached['result']
            except (OSError,ValueError,KeyError,TypeError,AttributeError):
                pass
        from token_usage import usage_stage
        with usage_stage('images'):
            result = extract_json(self.request(prompt, reference_images=['data:image/png;base64,'+b for b in refs]))
        atomic_write(cache, json.dumps({'key': key, 'result': result}, ensure_ascii=False, allow_nan=False).encode())
        return result

    def style_reference(self):
        from render_style import load_render_style
        context = self.context
        spec = context.get('style_reference') or load_render_style(context['id']).get('style_reference')
        if not spec:
            raise ValueError('Cần ảnh mẫu phong cách hợp lệ để sinh nhân vật PNG đúng nét vẽ.')
        root = Path(__file__).resolve().parent
        path = (root/spec['file']).resolve()
        if not path.is_relative_to(root/'skills/styles'):
            raise ValueError('Ảnh mẫu style nằm ngoài thư mục phong cách.')
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != spec['sha256']:
            raise ValueError('Ảnh mẫu style đã thay đổi; hãy tạo lại tác vụ đồ họa.')
        validate_png(data)
        target = self.output/'assets/references/rig-style.png'
        atomic_write(target, data)
        return target

    def image_row(self, path, aid, asset, pose, role):
        data = Path(path).read_bytes()
        info = validate_png(data, transparent=True)
        relative = 'assets/characters/rigs/' + digest([aid,hashlib.sha256(data).hexdigest()])[:24] + '.png'
        atomic_write(self.output/relative, data)
        return {**info, 'id': aid, 'assetId': asset['id'], 'pose': pose,
                'role': role, 'transparent': True, 'file': relative,
                'display_size': info['size'], 'sha256': hashlib.sha256(data).hexdigest()}

    def part_guide(self, master, joints, spec, folder, members=None):
        name,_,start,end,_=spec
        a,b=joints[start],joints[end]
        size=distance(a,b)
        margin=max(12,size*.25)
        points=[a,b]
        if name=='pelvis':
            points += [joints['hip_L'],joints['hip_R']]
            margin=max(12,(joints['ankle_L'][1]-joints['crown'][1])*.055)
        elif name=='torso':
            points += [joints['shoulder_L'],joints['shoulder_R']]
            margin=max(16,size*.18)
        elif name=='head':margin=size*.58
        if members and len(members)>1:
            for member,_,ma,mb,_ in PARTS:
                if member not in members:continue
                points.extend((joints[ma],joints[mb]))
                if member=='pelvis':points.extend((joints['hip_L'],joints['hip_R']))
                extent=distance(joints[ma],joints[mb])
                margin=max(margin,extent*(.58 if member=='head' else .25))
        vertical_margin=size*.15 if name=='head' else margin
        left=max(0,int(min(p[0] for p in points)-margin))
        top=max(0,int(min(p[1] for p in points)-vertical_margin))
        right=min(768,int(max(p[0] for p in points)+margin+1))
        bottom=min(1024,int(max(p[1] for p in points)+vertical_margin+1))
        with Image.open(self.output/master['file']) as source:
            crop=source.convert('RGBA').crop((left,top,right,bottom))
            original_bbox=crop.getchannel('A').getbbox()
            guide=ImageOps.pad(crop,(512,512),method=Image.Resampling.LANCZOS,color=(0,0,0,0))
        ratio=min(512/(right-left),512/(bottom-top))
        offset=[(512-(right-left)*ratio)/2,(512-(bottom-top)*ratio)/2]
        local=lambda p:[(p[0]-left)*ratio+offset[0],(p[1]-top)*ratio+offset[1]]
        ga,gb=local(a),local(b)
        draw=ImageDraw.Draw(guide)
        for label,p,colour in [('A',ga,'#ff3366'),('B',gb,'#00b9ff')]:
            x,y=p;draw.ellipse((x-5,y-5,x+5,y+5),fill=colour,outline='white',width=2)
            draw.text((min(495,x+7),max(0,y-14)),label,fill=colour,stroke_width=1,stroke_fill='white')
        target=folder/(name+'-guide.png');stream=io.BytesIO();guide.save(stream,format='PNG')
        atomic_write(target,stream.getvalue())
        bounds=[original_bbox[0]+left,original_bbox[1]+top,original_bbox[2]+left,original_bbox[3]+top]
        return target,ga,gb,[original_bbox[2]-original_bbox[0],original_bbox[3]-original_bbox[1]],bounds

    def calibrate_part(self, row, asset, folder, joints, expected_size, bounds):
        name=row['pose'].split(':',1)[0]
        if row.get('size')!=[512,512]:
            raise ValueError('Bộ phận rig cần PNG sau chuẩn hóa 512x512.')
        a,b=point(row.get('pivot'),name),point(row.get('tip'),name)
        if distance(a,b)<3 or not all(0<=q[0]<512 and 0<=q[1]<512 for q in (a,b)):
            raise ValueError('Điểm khớp ngoài PNG hoặc chiều dài xương bằng 0.')
        path=checked_image(self.output,row)
        with Image.open(path) as source:
            image=source.convert('RGBA');alpha=image.getchannel('A')
        if name.startswith('foot_'):
            limited=foot_overlap_alpha(alpha,a,b,joints[row['start']],joints[row['end']],bounds)
            if ImageChops.difference(alpha,limited).getbbox():
                image.putalpha(limited)
                stream=io.BytesIO();image.save(stream,format='PNG')
                clean_path=folder/(name+'-overlap-'+row['sha256'][:16]+'.png')
                atomic_write(clean_path,stream.getvalue())
                source_sha=row.get('calibration_source_sha256',row['sha256'])
                row={**row,**self.image_row(clean_path,row['id'],asset,row['pose'],'rig_part'),
                     'calibration_source_sha256':source_sha}
                alpha=limited
        if any(alpha.getpixel((min(511,round(q[0])),min(511,round(q[1]))))<32 for q in (a,b)):
            raise ValueError('Điểm khớp nằm trong vùng trong suốt.')
        fitted=alpha_fitted_size(alpha,a,b,joints[row['start']],joints[row['end']])
        if any(actual<expected*.40 or actual>expected*2 for actual,expected in zip(fitted,expected_size)):
            raise ValueError(f'Kích thước ráp {fitted} lệch vùng mẫu {expected_size}; '
                             'remeasure anatomical A/B inside the part, not the cutout edges; preserve width/bone proportions.')
        return row

    def cached_part(self, asset, view, master, style, folder, spec, members, joints, guide, expected_size, bounds):
        """Resume a verified layer, including pre-checkpoint jobs, without any API."""
        name,parent,start,end,z=spec
        refs=[self.output/master['file'],guide,style]
        hashes=[hashlib.sha256(p.read_bytes()).hexdigest() for p in refs]
        key=digest({'version':2,'spec':spec,'members':members,'joints':joints,'references':hashes})
        checkpoint=folder/(name+'.part.json')
        try:
            saved=json.loads(checkpoint.read_text())
            if saved['key']==key:
                row=saved['part']
                if (row['id']!=asset['id']+'@'+view+'--'+name or row.get('pose')!=name+':'+view or row.get('members')!=members or
                    (row.get('parent'),row.get('start'),row.get('end'),row.get('z'))!=(parent,start,end,z)):
                    raise ValueError('Cached part topology changed')
                return self.calibrate_part(row,asset,folder,joints,expected_size,bounds),key
        except (OSError,ValueError,KeyError,TypeError):
            pass
        # Older failed jobs have PNG recipes and one hash-bound vision record
        # per layer. Recover only the image that record actually measured.
        try:
            measured=json.loads((folder/(name+'.json')).read_text())
        except (OSError,ValueError):
            return None,key
        for metadata in sorted((self.output/'generated_images').glob('*.json')):
            try:
                cached=json.loads(metadata.read_text());recipe=cached['recipe'];prompt=recipe['prompt']
                if (recipe.get('reference_sha256')!=hashes or recipe.get('requested_size')!=[512,512]
                    or recipe.get('transparent') is not True or
                    not prompt.startswith(f'Generate ONLY the {name} cutout of the attached canonical character, view {view}. ')
                    or f'regions: {json.dumps(members)}.' not in prompt or PART_HINT not in prompt):
                    continue
                source=metadata.with_suffix('.png')
                if hashlib.sha256(source.read_bytes()).hexdigest()!=cached['sha256']:continue
                old_feedback=prompt.split(PART_HINT,1)[1].split('\nPart generation attempt: ',1)[0]
                measurement_keys={annotation_key(anchor_prompt(name,start,end,old_feedback,anatomy_hint=hint),[source,guide])
                                  for hint in (True,False)}
                if measured.get('key') not in measurement_keys:
                    continue
                anchors=measured['result']
                if not isinstance(anchors,dict) or set(anchors)!={'pivot','tip'}:continue
                row=self.image_row(source,asset['id']+'@'+view+'--'+name,asset,name+':'+view,'rig_part')
                row.update(parent=parent,start=start,end=end,z=z,members=members,**anchors)
                row=self.calibrate_part(row,asset,folder,joints,expected_size,bounds)
                atomic_write(checkpoint,json.dumps({'key':key,'part':row},ensure_ascii=False,allow_nan=False).encode())
                return row,key
            except (OSError,ValueError,KeyError,TypeError,AttributeError):
                continue
        return None,key

    def generate_image(self, prompt, references, *, size=(512,512), reference_instructions=None):
        for retry in range(3):
            try:
                options = {'reference_instructions': reference_instructions} if reference_instructions else {}
                return self.generator.generate(prompt,transparent=True,requested_size=list(size),reference_images=references,
                                               **options)
            except ImageServiceError as error:
                if not error.transient or retry==2:raise
                time.sleep(retry+1)

    def prepare_part(self, asset, view, master, style, folder, spec, attempts, joints, feedback='', members=None):
        name, parent, start, end, z = spec
        members=members or [name]
        guide,guide_pivot,guide_tip,expected_size,bounds=self.part_guide(master,joints,spec,folder,members)
        if 'left' in view and name.endswith(('_L','_R')):
            counterpart=name[:-1]+('R' if name.endswith('_L') else 'L')
            z=next(p[4] for p in PARTS if p[0]==counterpart)
        cached,key=self.cached_part(asset,view,master,style,folder,(name,parent,start,end,z),members,joints,guide,expected_size,bounds)
        if cached and not feedback:return cached
        checkpoint=folder/(name+'.part.json')
        while attempts.get(name, 0) < 3:
            attempts[name] = attempts.get(name, 0)+1
            prompt = (f'Generate ONLY the {name} cutout of the attached canonical character, view {view}. '
                'Preserve exactly the painted face/clothes, ink, colour, texture and anatomy of this reference. '
                f'This is ONE merged painted layer containing exactly these regions: {json.dumps(members)}. '
                'Keep those regions connected in their canonical rest pose, including the entire hand/foot/head '
                'where it belongs to this merged layer. Do not split its internal joints. '
                'One isolated layer on transparent alpha, no regions outside that list and no props. '
                + ({'thigh': 'Draw only upper leg from hip to knee. NO lower leg, ankle, shoe, torso or sweater hem. ',
                    'shin': 'Draw only lower leg from knee to ankle. NO hip, waistband, upper leg, shoe or torso. ',
                    'upper_arm': 'Draw only upper arm from shoulder to elbow. NO head, torso, forearm or hand. ',
                    'forearm': 'Draw forearm and its hand only. NO upper arm, head or torso. ',
                    'foot': 'Draw shoe and ankle overlap only. NO full trouser leg, knee or hip. '
                   }.get(name.rsplit('_', 1)[0], '') if len(members)==1 or name.startswith('forearm_') else '')
                + f'The driving bone runs from anatomical joint {start} to {end}; the painted layer '
                'must include ALL the listed regions, including regions beyond that driving bone. '
                'Include painted overlap caps about 15% of bone length at EXTERNAL connections only. '
                'Never add cuts or caps between regions merged within this layer. '
                'Do not draw cut lines or dark outlines across internal joints. '
                'Paint complete hidden surfaces so rotation never reveals empty holes. '
                'The SECOND reference is an exact local anatomy crop: A (pink) is the proximal joint, '
                'B (blue) is the distal joint. Preserve that crop scale, silhouette proportions and orientation. '
                'Generate only the listed regions, completing hidden surfaces and making other body parts transparent. '
                'Never copy the coloured dots/labels, or outline a cut across a joint. '
                f'On the 512x512 output A is approximately {guide_pivot}, B approximately {guide_tip}. '
                + PART_HINT
                + feedback + f'\nPart generation attempt: {attempts[name]}.')
            try:
                path, _ = self.generate_image(prompt,[self.output/master['file'],guide,style],
                    reference_instructions='Reference 1 is character identity/context, reference 2 is local anatomy, '
                    'reference 3 is style only. Output ONLY the requested body regions. Do not copy the whole '
                    'character, head, outfit or full leg when only a segment is requested.')
                row = self.image_row(path, asset['id']+'@'+view+'--'+name, asset, name+':'+view, 'rig_part')
                anchor_feedback = feedback
                for measurement in range(2):
                    anchors = None
                    try:
                        anchors = self.json_request(anchor_prompt(name,start,end,anchor_feedback),
                            [self.output/row['file'],guide],folder/(name+'.json'))
                        if not isinstance(anchors,dict) or set(anchors) != {'pivot','tip'}:
                            raise ValueError('Kết quả hiệu chỉnh chỉ được chứa pivot và tip.')
                        candidate={**row,'parent':parent,'start':start,'end':end,'z':z,'members':members,**anchors}
                        candidate=self.calibrate_part(candidate,asset,folder,joints,expected_size,bounds)
                        row=candidate
                        break
                    except (ValueError,KeyError,TypeError) as error:
                        if measurement:raise
                        anchor_feedback=feedback+'\nRemeasure this SAME PNG before requesting new artwork. Previous anchors: '+json.dumps(anchors)+'. Failure: '+str(error)
                atomic_write(checkpoint,json.dumps({'key':key,'part':row},ensure_ascii=False,allow_nan=False).encode())
                return row
            except ImageServiceError:
                attempts[name]-=1
                raise
            except (ValueError, KeyError, TypeError) as error:
                feedback = f'\nREPAIR PREVIOUS FAILURE: {error}. Regenerate only the affected part/anchors.'
                if attempts[name] >= 3:
                    raise ValueError(f'{asset["id"]}/{name}: không hiệu chỉnh được rig sau 3 lượt: {error}') from error
        raise ValueError(f'{asset["id"]}/{name}: đã hết 3 lượt sửa bộ phận. {feedback}')

    def prepare(self, asset, references=()):
        from render_style import image_style_prompt
        style = self.style_reference()
        identity = list(references)
        if len(identity) > 3:
            identity = [reference_sheet(identity, self.output/'assets/references/rig-identity.png')]
        rows = []
        for i, view in enumerate(rig_views(self.script, asset)):
            key = asset['id']+'@'+view
            capabilities=motion_capabilities(self.script,asset,view)
            groups=part_groups(capabilities)
            specs=layer_specs(groups)
            recipe = digest({'asset': asset, 'style': self.context, 'view': view,
                             'refs': [hashlib.sha256(p.read_bytes()).hexdigest() for p in [style, *identity]],
                             'pipeline': VERSION, 'capabilities':capabilities})
            old = self.saved.get(key)
            if old and old.get('recipe') == recipe:
                try:
                    validate_rig(old, self.output)
                    if old.get('review',{}).get('passed') is not True:
                        raise ValueError('Cached rig has not passed visual review')
                except (OSError, ValueError, KeyError, TypeError):
                    pass
                else:
                    rows.extend(rig_rows(old))
                    for _ in range(1+len(specs)):
                        self.on_image()
                    identity = identity or [self.output/old['master']['file']]
                    continue
            folder = self.output/'rig_work'/digest(key)[:16]
            folder.mkdir(parents=True, exist_ok=True)
            master_prompt = ('Generate ONE complete full-body character model on real transparent alpha. '
                'This is the canonical identity reference for an articulated cutout rig. '
                'Standing rest pose, feet grounded, arms slightly away from the torso, all limbs visible. '
                'No props, scenery, labels, skeleton or generic vector simplification. '
                f'View: {view}. Character identity: {asset["description"]}. '
                'The FIRST reference supplies STYLE ONLY: match its ink, texture, shading and palette; '
                'do not copy its people, pose or background. Other references supply character identity.\n'
                + image_style_prompt(self.context))
            for master_attempt in range(3):
                try:
                    master_path, _ = self.generate_image(master_prompt,[style,*identity][:5],size=(768,1024))
                    break
                except ImageServiceError:
                    raise
                except ValueError as error:
                    if master_attempt==2:
                        raise ValueError(f'{asset["id"]}: không sinh được ảnh nhân vật chuẩn: {error}') from error
                    master_prompt+='\nREPAIR INVALID MASTER IMAGE: '+str(error)
            master = self.image_row(master_path, key+'--master', asset, 'reference:'+view, 'rig_reference')
            self.on_image()
            identity = identity or [self.output/master['file']]
            joints_prompt = ('Measure the attached full-body character in its FINAL 768x1024 PNG. '
                'Return JSON {"kind":"biped","joints":{NAME:[x,y],...},"groundY":number}. '
                'Coordinates are absolute pixels, x right/y down. Every joint must describe the actual painted anatomy. '
                'L/R means the CHARACTER left/right, consistently across all parts. '
                'pelvis is hip centre, waist is lower torso centre, crown is skull top; finger is hand tip, '
                'toe is shoe toe. Put ankle inside shoe, neck inside the head/neck overlap. '
                'IMPORTANT: wrist is at the base of the palm, NOT at the rolled sleeve/cuff. '
                'Trace the visible bare forearm all the way to the palm before placing the wrist. '
                'Measure elbow at its anatomical bend, even when hidden by the shirt. '
                'groundY is the sole contact line. Required joints: '+json.dumps(JOINTS)+'. '
                'Do not invent anatomy when the image is not a complete biped; return {"kind":"unsupported"}.')
            feedback = ''
            for calibration_attempt in range(3):
                calibration = {}
                try:
                    calibration = self.json_request(joints_prompt+feedback, [self.output/master['file']], folder/'joints.json')
                    if calibration.get('kind') != 'biped':
                        raise ValueError('Rig v1 cần nhân vật người hai chân nhìn thấy đầy đủ.')
                    joints,ground=calibration.get('joints',{}),calibration.get('groundY')
                    height=validate_joints(joints,[768,1024],ground)
                    with Image.open(self.output/master['file']) as image:
                        align_joints_to_alpha(joints,image.convert('RGBA').getchannel('A'),height)
                    break
                except (ValueError,KeyError,TypeError) as error:
                    if calibration_attempt==2:
                        raise ValueError(f'{asset["id"]}: không xác định được khớp sau 3 lượt: {error}') from error
                    feedback='\nREMEASURE THE ACTUAL ANATOMY. Previous invalid result: '+json.dumps(calibration)+'. Failure: '+str(error)
            rig = {'version': VERSION, 'assetId': asset['id'], 'view': view, 'recipe': recipe,
                   'canvas': [768, 1024], 'height': height, 'groundY': ground,
                   'joints': joints, 'parts': {}, 'master': master, 'capabilities':capabilities,
                   'smoothing':self.context.get('id')!='pixel-art'}
            attempts = {}
            try:
                workers=int(os.getenv('RIG_IMAGE_WORKERS','3'))
            except ValueError as error:
                raise ValueError('RIG_IMAGE_WORKERS cần số nguyên từ 1 đến 4.') from error
            if not 1<=workers<=4:
                raise ValueError('RIG_IMAGE_WORKERS cần số nguyên từ 1 đến 4.')
            with ThreadPoolExecutor(max_workers=workers,thread_name_prefix='rig-part') as executor:
                pending={executor.submit(copy_context().run,self.prepare_part,
                         asset,view,master,style,folder,spec,attempts,joints,members=groups[spec[0]]):spec[0] for spec in specs}
                try:
                    for future in as_completed(pending):
                        rig['parts'][pending[future]]=future.result()
                        self.on_image()
                except BaseException:
                    for future in pending:future.cancel()
                    raise
            rig['parts']={spec[0]:rig['parts'][spec[0]] for spec in specs}
            raw_parts=preserve_visible_art(rig,self.output)
            joints=rig['joints']
            preview_id = asset['id'] if i == 0 else asset['id']+'--view-'+view
            preview_path = folder/'assembled.png'
            review_prompt = ('Compare canonical character (first image) with the assembled cutout (second). '
                'The third image is the selected visual style: the canonical and cutout must match its illustration style. '
                'Check identity, face, costume, style/texture, body proportions, duplicate/missing limbs, '
                'visible holes and joint seams. Return JSON {"passed":boolean,"errors":[string],'
                '"repairParts":[part_name,...],"jointCorrections":{joint_name:[x,y],...}}. '
                'jointCorrections is optional: use it only to fix misplaced canonical anatomy in the '
                'FIRST 768x1024 reference, not to compensate for incorrectly generated part images. '
                'Reject simplified/vector substitutes. '
                'Small pose differences are allowed. These are intentionally merged layers, not missing anatomy. '
                'Available layers and their included regions: '+json.dumps(groups))
            for review_attempt in range(3):
                atomic_write(preview_path, assemble(rig, self.output))
                rig['preview'] = self.image_row(preview_path, preview_id, asset, 'rig:'+view, 'rig_preview')
                rig['preview']['rig_capabilities']=capabilities
                rig['preview']['rig_layer_count']=len(groups)
                rig['preview']['rig_digest'] = rig_fingerprint(rig)
                validate_rig(rig, self.output)
                review = self.json_request(review_prompt+'\nCalibration fingerprint: '+rig_fingerprint(rig),
                    [self.output/master['file'], self.output/rig['preview']['file'],style], folder/'review.json')
                if not isinstance(review,dict):
                    raise ValueError('Kết quả kiểm tra ảnh ráp rig không phải JSON object.')
                if review.get('passed') is True:
                    break
                feedback = '; '.join(map(str, review.get('errors', [])))
                if review_attempt == 2:
                    raise ValueError(f'{asset["id"]}: ảnh ráp rig chưa đạt sau 3 lượt: '+feedback)
                names = review.get('repairParts') or list(groups)
                if isinstance(names,list):
                    owners={m:name for name,members in groups.items() for m in members}
                    names=[owners.get(n,n) for n in names]
                if not isinstance(names,list) or any(n not in rig['parts'] for n in names):
                    raise ValueError('Kiểm tra hình rig trả danh sách bộ phận cần sửa không hợp lệ.')
                corrections=review.get('jointCorrections',{})
                if not isinstance(corrections,dict) or any(n not in joints for n in corrections):
                    raise ValueError('Kiểm tra rig trả điểm khớp cần sửa không hợp lệ.')
                if corrections:
                    joints={**joints,**corrections}
                    rig['height']=validate_joints(joints,rig['canvas'],ground)
                    rig['joints']=joints
                    names=list(set(names)|{name for name,_,a,b,_ in specs if a in corrections or b in corrections})
                for spec in specs:
                    if spec[0] in names:
                        raw_parts[spec[0]] = self.prepare_part(asset,view,master,style,folder,spec,attempts,joints,
                                                               '\nVISUAL REPAIR: '+feedback,members=groups[spec[0]])
                rig['parts']=raw_parts
                preserve_visible_art(rig,self.output)
                joints=rig['joints']
            rig['review'] = review
            self.saved[key] = rig
            atomic_write(self.output/'character_rigs.json', json.dumps({'version': VERSION, 'rigs': self.saved},
                         ensure_ascii=False, allow_nan=False).encode())
            rows.extend(rig_rows(rig))
        return rows
