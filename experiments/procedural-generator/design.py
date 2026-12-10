"""Author the researched example as data; no model-specific runtime builder.

Rebuild: python3 experiments/procedural-generator/design.py
Then: node frontend/scripts/build-procedural-generator.mjs
The authoring choices below are this experiment's design, not an automatic
research service. New subjects can supply a different primitive blueprint.
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
PI = math.pi


def mesh(kind, material, position=(0, 0, 0), rotation=(0, 0, 0), **geometry):
    return dict(geometry=dict(type=kind, **geometry), material=material,
                position=position, rotation=rotation)


def sector(material, inner, outer, depth, start=0, sweep=2*PI, z=0):
    return mesh('annular_sector', material, (0, 0, z), inner=inner,
                outer=outer, depth=depth, start=start, sweep=sweep)


def cylinder(material, radius, length, z=0):
    return mesh('cylinder', material, (0, 0, z), (PI/2, 0, 0),
                radius=radius, length=length)


def rounded_loop(x, half_width, half_length, corner=.10):
    # Closed loop in the tangential / axial plane surrounding a radial tooth.
    points = []
    for cy, cz, a in [(half_width-corner, half_length-corner, 0),
                      (-half_width+corner, half_length-corner, 90),
                      (-half_width+corner, -half_length+corner, 180),
                      (half_width-corner, -half_length+corner, 270)]:
        for j in range(6):
            theta = math.radians(a + j*18)
            points.append([x, cy+corner*math.cos(theta), cz+corner*math.sin(theta)])
    return points


parts = []


def part(id, label, description, meshes, **extra):
    parts.append(dict(id=id, label=label, description=description, meshes=meshes, **extra))


part('housing', 'Vỏ máy', 'Vỏ bao quanh stator, có gân tản nhiệt và chân đế.',
     [sector('enamel', 1.98, 2.12, 3.2)] +
     [sector('enamel', 2.11, 2.23, .055, z=-1.42+i*.158) for i in range(19)],
     section=True, explode=[0, 4.8, 0], anchor=[-1.65, .4, .5])
part('feet', 'Chân đế', 'Đỡ thân máy trên mặt lắp.',
     [mesh('box', 'enamel', [x, -2.08, z], size=[.62, .55, .65])
      for x in [-1.05, 1.05] for z in [-1.1, 1.1]] +
     [mesh('box', 'enamel', [x, -2.35, 0], size=[.85, .12, 3.5]) for x in [-1.05, 1.05]],
     parent='housing', selectable=False)

core = [sector('lamination', 1.60, 1.96, .055, z=-1.17+i*.06) for i in range(40)]
for i in range(12):
    theta = i*PI/6
    core.append(mesh('box', 'steel', [1.38*math.cos(theta), 1.38*math.sin(theta), 0],
                     [0, 0, theta], size=[.48, .27, 2.4]))
    core.append(sector('steel', 1.10, 1.20, 2.4, theta-.155, .31))
part('stator', 'Lõi stator', 'Lõi thép ghép lá và các răng dẫn từ. Stator đứng yên quanh rotor.',
     core, section=True, anchor=[-1.45, -.6, 1.15])

for i in range(12):
    theta = i*PI/6
    copper = [mesh('tube', 'copper', points=rounded_loop(1.25+j*.048, .255, 1.34),
                   radius=.020, closed=True) for j in range(6)]
    part(f'coil_{i+1:02d}', f'Cuộn dây {i+1:02d}',
         'Dây đồng quấn quanh răng stator. Từ thông biến thiên qua cuộn dây tạo ra điện áp cảm ứng.',
         copper, rotation=[0, 0, theta], section=True,
         explode=[.65*math.cos(theta), .65*math.sin(theta), 0],
         anchor=[1.38, 0, 1.34], category='winding')

part('rotor', 'Rotor', 'Lõi rotor và bốn cực nam châm quay cùng trục. Hai cặp cực N/S đi qua các cuộn dây đứng yên.',
     [cylinder('steel', .83, 2.34)], motion=dict(axis=[0, 0, 1], radians_per_second=.65),
     explode=[0, .25, 4.1], anchor=[.75, -.2, .6])
part('shaft', 'Trục dẫn động', 'Nhận chuyển động quay từ nguồn cơ năng bên ngoài và truyền đến rotor.',
     [cylinder('polished', .235, 5.6), cylinder('steel', .36, .22, -1.38),
      cylinder('steel', .36, .22, 1.38),
      mesh('box', 'polished', [0, .235, 2.36], size=[.12, .09, .6])],
     parent='rotor', anchor=[0, 0, 2.65])
for i in range(4):
    theta = i*PI/2
    part(f'magnet_{i+1}', 'Cực Bắc · N' if i%2 == 0 else 'Cực Nam · S',
         'Nam châm vĩnh cửu gắn trên rotor. Màu đỏ/xanh chỉ cực tính để dễ quan sát.',
         [sector('north' if i%2 == 0 else 'south', .84, 1.015, 2.22, theta-.60, 1.20)],
         parent='rotor', anchor=[.98*math.cos(theta), .98*math.sin(theta), .5], category='magnet')

for side, z in [('front', 1.78), ('rear', -1.78)]:
    sign = 1 if z > 0 else -1
    cap = [sector('enamel', .57, 2.14, .15, z=z),
           sector('enamel', 2.13, 2.20, .21, z=z),
           sector('polished', .25, .57, .23, z=z)]
    for i in range(12):
        theta = i*PI/6
        cap.append(mesh('cylinder', 'polished', [1.94*math.cos(theta), 1.94*math.sin(theta), z+sign*.15],
                        [PI/2, 0, 0], radius=.07, length=.09, segments=6))
    part(side+'_cover', 'Nắp trước & ổ đỡ' if sign>0 else 'Nắp sau & ổ đỡ',
         'Nắp giữ ổ đỡ để định vị trục. Cụm vòng kim loại minh họa vị trí ổ đỡ, không mô phỏng bi bên trong.',
         cap, section=True, explode=[0, 0, 5.9 if sign>0 else -2.0],
         anchor=[.48, -.1, z])

data = dict(
    version='procedural-assembly-experiment-v1',
    title='Bên trong máy phát điện', subtitle='Nam châm vĩnh cửu · mô hình minh họa',
    units='illustrative', axis='Z', origin=[0, 2.5, 0],
    materials={
        'enamel': dict(color='#147f80', metalness=.5, roughness=.32),
        'steel': dict(color='#647782', metalness=.78, roughness=.34),
        'lamination': dict(color='#81929a', metalness=.72, roughness=.43),
        'polished': dict(color='#c4d3d8', metalness=.9, roughness=.2),
        'copper': dict(color='#df843e', metalness=.75, roughness=.28),
        'north': dict(color='#da6556', metalness=.38, roughness=.32),
        'south': dict(color='#4f8fcb', metalness=.38, roughness=.32),
    },
    parts=parts,
    signal=dict(rotor_id='rotor', pole_pairs=2, label='Điện áp một cuộn · chuẩn hóa · mô hình lý tưởng'),
    constraints=dict(rotor_outer_radius=1.015, stator_bore_radius=1.10,
                     shaft_radius=.235, bearing_bore_radius=.25),
    authoring='Designed by the assistant from research.json; all geometry is procedural. No downloaded model.'
)
(HERE / 'blueprint.json').write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
print(f'Wrote {len(parts)} logical parts to {HERE / "blueprint.json"}')
