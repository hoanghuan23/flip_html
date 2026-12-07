"""Validate and load character rigs supplied with a job.

Rig generation is intentionally absent; a future user-provided kit can use this
reader and the Motion Canvas runtime without synthesizing body-part images.
"""
import hashlib
import io
import json
import math
from pathlib import Path

from PIL import Image

from image_asset_generator import validate_png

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


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()


def point(value, label):
    if (not isinstance(value, list) or len(value) != 2 or
            any(type(n) not in (int, float) or not math.isfinite(n) for n in value)):
        raise ValueError(f'Rig: {label} cần hai tọa độ hữu hạn.')
    return value


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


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
