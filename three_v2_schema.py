"""Bounded procedural geometry and data-only animation plans for Three.js v2."""
import json
import math
from typing import Annotated, Literal
from pydantic import Field, ValidationError, model_validator
from three_schema import StrictModel, Number, Vector, Phase as LegacyPhase, Camera as LegacyCamera, digest

VERSION = 'three-motion-v2'
ID = Annotated[str, Field(pattern=r'^[A-Za-z][A-Za-z0-9_]{0,63}$')]
Positive = Annotated[float, Field(gt=0, le=10000, allow_inf_nan=False)]
Fraction = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Material(StrictModel):
    color: str = Field(pattern=r'^#[0-9a-fA-F]{6}$')
    metalness: Fraction = .4
    roughness: Fraction = .4
    opacity: Fraction = 1


class Geometry(StrictModel):
    type: Literal['box', 'cylinder', 'cone', 'sphere', 'torus', 'capsule', 'annular_sector', 'tube', 'extrude', 'lathe']
    size: Vector | None = None
    radius: Positive | None = None
    radius_top: Annotated[float, Field(ge=0, le=10000, allow_inf_nan=False)] | None = None
    length: Positive | None = None
    tube: Positive | None = None
    inner: Positive | None = None
    outer: Positive | None = None
    depth: Positive | None = None
    start: Number = 0
    sweep: Annotated[float, Field(gt=0, le=math.tau, allow_inf_nan=False)] = math.tau
    points: list[Vector] | None = Field(default=None, min_length=2, max_length=96)
    profile: list[tuple[Number, Number]] | None = Field(default=None, min_length=2, max_length=96)
    closed: bool = False
    segments: int = Field(default=32, ge=3, le=64)

    @model_validator(mode='after')
    def valid_shape(self):
        fields = {'box': ('size',), 'cylinder': ('radius', 'length'), 'cone': ('radius', 'length'),
                  'sphere': ('radius',), 'torus': ('radius', 'tube'), 'capsule': ('radius', 'length'),
                  'annular_sector': ('inner', 'outer', 'depth'), 'tube': ('radius', 'points'),
                  'extrude': ('profile', 'depth'), 'lathe': ('profile',)}[self.type]
        if any(getattr(self, f) is None for f in fields):
            raise ValueError(f'{self.type} cần {", ".join(fields)}')
        if self.size and any(v <= 0 or v > 10000 for v in self.size):
            raise ValueError('Kích thước box phải dương và <= 10000.')
        if self.type == 'annular_sector' and self.inner >= self.outer:
            raise ValueError('annular_sector cần inner < outer.')
        if self.type == 'torus' and self.tube >= self.radius:
            raise ValueError('torus cần tube < radius.')
        if self.points:
            if any(sum((a-b)**2 for a,b in zip(p,q)) < 1e-12 for p,q in zip(self.points,self.points[1:])):
                raise ValueError('Đường dẫn có điểm liên tiếp trùng nhau.')
            if self.closed and len(self.points) < 3:
                raise ValueError('Đường dẫn kín cần ít nhất 3 điểm khác nhau.')
        if self.type == 'extrude':
            points = self.profile
            area = sum(p[0]*q[1]-q[0]*p[1] for p,q in zip(points,points[1:]+points[:1]))
            if len(points)<3 or abs(area)<1e-8:
                raise ValueError('Biên dạng extrude cần đa giác có diện tích khác 0.')
        if self.type == 'lathe' and (any(p[0]<0 for p in self.profile) or not any(p[0]>0 for p in self.profile)):
            raise ValueError('Bán kính biên dạng lathe không âm và không rỗng.')
        return self


class Repeat(StrictModel):
    count: int = Field(ge=1, le=64)
    offset: Vector = (0,0,0)
    rotation: Vector = (0,0,0)


class Mesh(StrictModel):
    geometry: Geometry
    material: ID
    position: Vector = (0,0,0)
    rotation: Vector = (0,0,0)
    scale: Vector = (1,1,1)
    repeat: Repeat | None = None

    @model_validator(mode='after')
    def nonzero_scale(self):
        if any(v<=0 or v>100 for v in self.scale):
            raise ValueError('Mesh scale phải > 0 và <= 100.')
        return self


class Motion(StrictModel):
    kind: Literal['rotation', 'translation', 'oscillation', 'slider_crank']
    axis: Vector = (0,0,1)
    speed: Annotated[float, Field(ge=-100,le=100,allow_inf_nan=False)] = 1
    amplitude: Annotated[float, Field(ge=0,le=10000,allow_inf_nan=False)] = 1
    phase: Number = 0
    driver: ID | None = None
    ratio: Annotated[float, Field(ge=-100,le=100,allow_inf_nan=False)] = 1
    crank_radius: Positive | None = None
    rod_length: Positive | None = None

    @model_validator(mode='after')
    def constraints(self):
        if not math.isclose(sum(v*v for v in self.axis),1,abs_tol=1e-5):
            raise ValueError('Trục chuyển động phải có độ dài 1.')
        if self.kind=='slider_crank' and (self.crank_radius is None or self.rod_length is None or self.rod_length<=self.crank_radius):
            raise ValueError('slider_crank cần rod_length > crank_radius > 0.')
        return self


class Part(StrictModel):
    id: ID
    label: str = Field(min_length=1,max_length=100)
    description: str = Field(default='',max_length=1000)
    speech_names: list[Annotated[str, Field(min_length=1,max_length=100)]] = Field(default_factory=list,max_length=8)
    parent: ID | None = None
    position: Vector = (0,0,0)
    rotation: Vector = (0,0,0)
    anchor: Vector | None = None
    axis: Vector = (0,0,1)
    explode: Vector = (0,0,0)
    section: bool = False
    section_space: Literal['assembly','local'] = 'assembly'
    section_axis: Vector = (0,1,0)
    meshes: list[Mesh] = Field(default_factory=list,max_length=128)
    motion: Motion | None = None

    @model_validator(mode='after')
    def axes(self):
        for axis in (self.axis,self.section_axis):
            if not math.isclose(sum(v*v for v in axis),1,abs_tol=1e-5):
                raise ValueError('Trục phải có độ dài 1.')
        return self


class Assembly(StrictModel):
    id: Literal['ASSEMBLY'] = 'ASSEMBLY'
    name: str = Field(min_length=1,max_length=160)
    description: str = Field(default='',max_length=3000)
    units: Literal['illustrative'] = 'illustrative'
    materials: dict[ID,Material]
    parts: list[Part] = Field(min_length=1,max_length=64)
    limitations: list[str] = Field(default_factory=list,max_length=20)

    @model_validator(mode='after')
    def references_and_budget(self):
        if not 1<=len(self.materials)<=32:
            raise ValueError('Cần 1..32 vật liệu.')
        parts={p.id:p for p in self.parts}
        if len(parts)!=len(self.parts) or any(k in {'ASSEMBLY','constructor','prototype'} for k in parts):
            raise ValueError('ID bộ phận trùng hoặc là ID dành riêng.')
        count=0;estimated=0
        missing_materials=[]
        for part_index,part in enumerate(self.parts):
            for edge in ('parent','driver'):
                seen={part.id};node=part
                while True:
                    target=node.parent if edge=='parent' else node.motion.driver if node.motion else None
                    if target is None:break
                    if target not in parts or target in seen:raise ValueError(f'{part.id}: tham chiếu {edge} không hợp lệ hoặc tạo vòng lặp.')
                    if edge=='driver' and not parts[target].motion:raise ValueError(f'{target}: driver cần motion.')
                    seen.add(target);node=parts[target]
            for mesh_index,mesh in enumerate(part.meshes):
                if mesh.material not in self.materials:
                    missing_materials.append(
                        f'assembly.parts[{part_index}] ({part.id}).meshes[{mesh_index}].material={mesh.material!r}')
                n=mesh.repeat.count if mesh.repeat else 1
                count+=n
                g=mesh.geometry
                estimated+=n*({'box':12,'cylinder':g.segments*4,'cone':g.segments*4,
                    'sphere':g.segments*g.segments*2,'torus':g.segments*16,'capsule':g.segments*32,
                    'annular_sector':g.segments*16,'tube':max(48,len(g.points or [])*2)*12,
                    'extrude':len(g.profile or [])*8,'lathe':len(g.profile or [])*g.segments*2}[g.type])
        if missing_materials:
            raise ValueError('Vật liệu không tồn tại: '+'; '.join(missing_materials)+
                '. Các ID đã khai báo trong assembly.materials: '+', '.join(self.materials)+
                '. Sửa material cho khớp chính xác một ID đã khai báo hoặc khai báo vật liệu còn thiếu.')
        if count<1 or count>1500 or estimated>600000:
            raise ValueError(f'Ngân sách hình học: {count} mesh, khoảng {estimated} tam giác; tối đa 1500 mesh / 600000 tam giác.')
        return self


class Camera(LegacyCamera):
    target: str = 'ASSEMBLY'
    position: Vector = (1.7,1.1,2.0)
    space: Literal['relative','absolute'] = 'relative'


class Action(StrictModel):
    type: Literal['operate','rotate','translate','explode','highlight','section','opacity','visibility']
    target: str
    start: Annotated[float,Field(ge=0,allow_inf_nan=False)]
    end: Annotated[float,Field(gt=0,allow_inf_nan=False)]
    from_: Number = Field(default=0,alias='from')
    to: Number = 1
    easing: Literal['linear','smooth','ease-in','ease-out'] = 'smooth'
    cue: str | None = Field(default=None,min_length=1,max_length=500)
    cue_offset: int = Field(default=0,ge=0,le=499)
    label: str | None = Field(default=None,min_length=1,max_length=100)


class PartState(StrictModel):
    explode: Fraction = 0
    section: Fraction = 0
    opacity: Fraction = 1
    visible: bool = True


class Phase(LegacyPhase):
    camera: Camera = Field(default_factory=Camera)
    initial: dict[str,PartState] = Field(default_factory=dict)
    actions: list[Action] = Field(min_length=1,max_length=100)


class Asset(StrictModel):
    id: Literal['ASSEMBLY'] = 'ASSEMBLY'
    name: str = Field(min_length=1,max_length=160)
    category: Literal['object'] = 'object'
    model_id: Literal['procedural'] = 'procedural'
    render_mode: Literal['model'] = 'model'
    description: str = ''


class Screenplay(StrictModel):
    schema_version: Literal['three-motion-v2']
    title: str = Field(min_length=1,max_length=160)
    total_duration: Annotated[float,Field(gt=0,le=1800,allow_inf_nan=False)]
    assembly: Assembly
    assets: list[Asset] = Field(min_length=1,max_length=1)
    phases: list[Phase] = Field(min_length=1,max_length=100)
    warnings: list[str] = Field(default_factory=list)
    input_type: str | None = None
    research: dict | None = None
    style: dict | str | None = None
    voiceoverText: str | None = None


def validate_script(script,catalog=None):
    try:
        s=Screenplay.model_validate(script)
        parts={p.id:p for p in s.assembly.parts};targets={'ASSEMBLY',*parts}
        if not math.isclose(s.total_duration,sum(p.duration for p in s.phases),abs_tol=1e-6):raise ValueError('Tổng thời lượng không khớp.')
        from script_analysis import review_errors
        errors=review_errors({**script,'assets':[{'id':x} for x in targets]})
        if errors:raise ValueError('; '.join(errors))
        if catalog is not None and catalog.get('assembly_sha256')!=digest(s.assembly.model_dump(exclude_none=True)):
            raise ValueError('Bản thiết kế không khớp mô hình đã lưu.')
        for i,p in enumerate(s.phases,1):
            if p.id!=i:raise ValueError('ID cảnh cần liên tiếp từ 1.')
            if p.branch_from is not None and not 1<=p.branch_from<i:raise ValueError('branch_from không hợp lệ.')
            if p.camera.target not in targets:raise ValueError('Camera target không tồn tại.')
            if any(k not in parts for k in p.initial):raise ValueError('initial tham chiếu bộ phận không tồn tại.')
            for k,state in p.initial.items():
                if state.section and not parts[k].section:raise ValueError(f'{k} chưa khai báo mặt cắt.')
            windows={}
            for a in p.actions:
                if a.target not in targets:raise ValueError(f'{a.target}: bộ phận không tồn tại.')
                if not 0<=a.start<a.end<=p.duration:raise ValueError('Action cần 0 <= start < end <= duration.')
                if a.type=='operate' and a.target!='ASSEMBLY':raise ValueError('operate tác động ASSEMBLY.')
                if a.type not in ('operate','rotate','translate','highlight') and a.target=='ASSEMBLY':raise ValueError('Hiệu ứng cần bộ phận cụ thể.')
                if a.type in ('explode','highlight','section','opacity','visibility') and not (0<=a.from_<=1 and 0<=a.to<=1):raise ValueError('Hiệu ứng dùng giá trị 0..1.')
                if a.type=='section' and not parts[a.target].section:raise ValueError(f'{a.target}: không có mặt cắt.')
                if a.type=='explode' and not any(parts[a.target].explode):raise ValueError(f'{a.target}: không có hướng tách.')
                if a.cue and (a.cue not in p.voiceover or p.voiceover.find(a.cue)!=p.voiceover.rfind(a.cue)):raise ValueError('Cue cần xuất hiện đúng một lần trong lời đọc.')
                if a.cue_offset and (not a.cue or a.cue_offset>=len(a.cue)):raise ValueError('cue_offset nằm ngoài cụm từ cue.')
                if a.type=='highlight' and p.voiceover and not a.cue:raise ValueError('Highlight cần cue chính xác theo lời đọc.')
                if p.audio and a.cue:
                    from three_cues import cue_key
                    key=cue_key(a.model_dump())
                    if key not in p.cue_times or not math.isclose(a.start,p.cue_times[key],abs_tol=1e-6):raise ValueError('Thời điểm highlight không khớp cue audio.')
                key=(a.target,a.type)
                if any(a.start<end and a.end>start for start,end in windows.get(key,[])):raise ValueError('Hai action cùng thuộc tính bị chồng thời gian.')
                windows.setdefault(key,[]).append((a.start,a.end))
            for note in p.annotations:
                if note.target not in targets or note.action_index is not None and note.action_index>=len(p.actions):raise ValueError('Chú thích trỏ tới bộ phận/action không tồn tại.')
                if note.cue and p.voiceover.count(note.cue)!=1:raise ValueError('Cue chú thích không hợp lệ.')
            if p.illustration_events:raise ValueError('Cảnh 3D dùng hình học, chưa hỗ trợ chèn ảnh.')
        return []
    except (ValidationError,ValueError,TypeError,KeyError) as error:
        return ['Three.js v2: '+str(error)]


def planning_rules():
    return '''THREE-MOTION V2 CONTRACT
Design new 3D subjects with bounded procedural geometry; no train template or downloaded model required.
Use the provided schema. JSON only, no executable code, URLs in geometry, or external assets.
The environment is ALWAYS a built-in WHITE STUDIO with soft lighting/shadows. Never design scenery.
Technical style: distinguish painted metal, steel, copper, rubber by color/roughness, smooth curved surfaces.
Declare every material in assembly.materials, a dictionary keyed by material ID, before referencing it.
Every parts[].meshes[].material must match one of those keys EXACTLY (case-sensitive), not a color or label.
For example: "materials":{"steel":{"color":"#7c939c"}} and a mesh with "material":"steel".
Geometry conventions: cylinder/cone/capsule and lathe run along Y; annular_sector/extrude depth runs along Z;
angles are radians. tube follows points. extrude profile is a closed XY polygon; lathe profile is [radius,Y].
For a hollow cylindrical cover or stator, use annular_sector (rotate X by PI/2 for a Y-axis shell),
or a closed lathe profile tracing BOTH inner and outer walls. A cylinder is SOLID: never use it as
a cover around internal parts. Leave real clearance between a rotating part and the surrounding bore.
Mesh repeat applies rotation*i around the PART origin to mesh position/orientation, then offset*i;
use this for radial blades/coils and linear fins instead of duplicating coordinates.
Each part is a logical selectable group with a local pivot at position, optional parent, local anchor,
unit axis, explode vector, and optional section_axis. Geometry must fit and parts must be connected.
section_space defaults to assembly: section_axis and the clipping fraction use the SAME original whole
assembly bounds for every selected part, so a half cut remains aligned across covers and windings.
Use section_space=local only to cut a single part relative to its own local bounds.
Reusable motion types: rotation, translation, oscillation, slider_crank (piston displacement only).
A motion driver references another moving part; ratio couples its motion parameter, phase adds offset.
Do not claim a connecting rod, fluid, force or stress simulation unless actually represented.
For unsupported details state limitations; never replace the requested subject with a different object.
All scenes share ONE assembly. Do not redesign shapes between phases.
Actions: operate ASSEMBLY from/to = mechanism time in seconds; rotate = radians; translate = local distance;
explode = fraction along part.explode; section = fraction of part clipped along section_axis;
opacity/visibility = 0..1. Reset every phase: initial[part] has explode,section,opacity,visible.
Camera positions are offsets from the target anchor. space=relative scales offsets by assembly radius;
space=absolute uses model units. Default whole-model position [1.7,1.1,2.0]; close-ups use absolute offsets.
Use moving camera only when useful. Avoid hiding narrated parts behind opaque covers.
If speech starts with an internal part, reveal it in initial state from the FIRST frame; do not schedule
the opening later than its cue. For a cutaway showing a rotating shaft and surrounding parts, choose
a cutting plane through the shaft axis (normal perpendicular to the shaft), rather than an axial chop.
For EVERY named part explained in voiceover, provide a highlight action on its real ID, label in Vietnamese,
and speech_names with the exact common names used for that part in the speech, including short aliases,
and cue copied EXACTLY once from that phase's voiceover. Runtime makes the part glow bright YELLOW and
restores its material afterwards. Do not merely tint it. Do not invent word timestamps.
Leave cue_offset at 0; the application sets character offsets when repeated phrases need disambiguation.
Keep highlight windows separate per part and short enough to follow the explanation.
Preserve detailed input scene count, names, order and exact speech. Include annotations: [].
Omit audio, cue_times, source, illustration_events (application-owned).
Schema and resource limits are authoritative. Use groups, repeated meshes, and moderate tessellation.
''' + '\nSCHEMA:\n'+json.dumps(Screenplay.model_json_schema(),ensure_ascii=False,separators=(',',':'))
