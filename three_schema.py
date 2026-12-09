"""Versioned, data-only plans for the trusted Three.js runtime."""
import hashlib
import json
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ROOT = Path(__file__).resolve().parent
VERSION = 'three-motion-v1'
CATALOG_PATH = ROOT / 'assets/models/diesel-electric/catalog.json'
Number = Annotated[float, Field(allow_inf_nan=False)]
Vector = tuple[Number, Number, Number]


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()


def catalog_snapshot():
    catalog = json.loads(CATALOG_PATH.read_text(encoding='utf-8'))
    path = (ROOT / catalog['file']).resolve()
    if not path.is_relative_to((ROOT / 'assets/models').resolve()) or hashlib.sha256(path.read_bytes()).hexdigest() != catalog['sha256']:
        raise ValueError('Mô hình 3D không khớp catalog.')
    return catalog


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Camera(StrictModel):
    mode: Literal['wide', 'dolly', 'orbit', 'follow'] = 'wide'
    target: str = 'TRAIN'
    position: Vector = (23, 13, 24)
    end_position: Vector | None = None
    orbit_degrees: Number = 0
    fov: Annotated[float, Field(ge=20, le=70, allow_inf_nan=False)] = 38

    @model_validator(mode='after')
    def useful_distance(self):
        if any(sum(n*n for n in vector) < 1 for vector in (self.position, self.end_position) if vector is not None):
            raise ValueError('Camera cần cách điểm neo ít nhất 1 mét.')
        return self


class Action(StrictModel):
    type: Literal['drive', 'explode', 'highlight', 'rotate', 'brake', 'section']
    target: str
    start: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    end: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    from_: Number = Field(default=0, alias='from')
    to: Number = 1
    easing: Literal['linear', 'smooth', 'ease-in', 'ease-out'] = 'smooth'
    cue: str | None = Field(default=None, min_length=1, max_length=500)
    label: str | None = Field(default=None, min_length=1, max_length=100)


class Annotation(StrictModel):
    text: str = Field(min_length=1, max_length=200)
    target: str
    action_index: int | None = Field(default=None, ge=0)
    cue: str | None = None


class Phase(BaseModel):
    # Speech/source metadata is shared with the existing planner and UI.
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    id: int = Field(gt=0, strict=True)
    name: str = Field(min_length=1, max_length=160)
    narration: str = Field(default='', max_length=2000)
    description: str = Field(min_length=1, max_length=3000)
    duration: float = Field(gt=0, le=120)
    voiceover: str = Field(default='', max_length=10000)
    annotations: list[Annotation] = Field(default_factory=list)
    duration_status: Literal['estimated'] = 'estimated'
    camera: Camera = Field(default_factory=Camera)
    initial: dict[str, Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]] = Field(default_factory=dict)
    actions: list[Action] = Field(min_length=1, max_length=100)
    initial_state: str = ''
    final_state: str = ''
    branch_from: int | None = None
    caption: str = ''
    sound: str = ''
    added: bool = False
    audio: dict | None = None
    source: dict | None = None
    illustration_events: list[dict] = Field(default_factory=list)
    cue_times: dict[str, Number] = Field(default_factory=dict)


class Asset(StrictModel):
    id: Literal['TRAIN'] = 'TRAIN'
    name: str = 'Đầu máy diesel-điện'
    category: Literal['object'] = 'object'
    model_id: Literal['diesel-electric'] = 'diesel-electric'
    render_mode: Literal['model'] = 'model'
    description: str = 'Mô hình giải thích có nội thất giản lược.'


class Screenplay(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    schema_version: Literal['three-motion-v1']
    title: str = Field(min_length=1, max_length=160)
    total_duration: float = Field(gt=0, le=1800)
    assets: list[Asset] = Field(min_length=1, max_length=1)
    phases: list[Phase] = Field(min_length=1, max_length=100)
    warnings: list[str] = Field(default_factory=list)
    input_type: str | None = None
    research: dict | None = None
    style: dict | str | None = None


def validate_script(script, catalog=None):
    try:
        screenplay = Screenplay.model_validate(script)
        catalog = catalog or catalog_snapshot()
        parts = catalog['parts']
        targets = {'TRAIN', *parts}
        # Shared source/warning validation also checks safe HTTP(S) source URLs.
        # Annotation targets are GLB parts instead of 2D asset IDs in this schema.
        from script_analysis import review_errors
        metadata = {**script, 'assets': [{'id': target} for target in targets]}
        metadata_errors = review_errors(metadata)
        if metadata_errors:
            raise ValueError('; '.join(metadata_errors))
        if not math.isclose(screenplay.total_duration, sum(p.duration for p in screenplay.phases), abs_tol=1e-6):
            raise ValueError('total_duration không khớp tổng thời lượng phase.')
        for index, phase in enumerate(screenplay.phases, 1):
            if phase.id != index:
                raise ValueError('Phase cần ID liên tiếp từ 1.')
            if phase.branch_from is not None and not 1 <= phase.branch_from < index:
                raise ValueError('branch_from phải trỏ tới phase trước đó.')
            if phase.camera.target not in targets:
                raise ValueError(f'Phase {index}: camera target không có trong mô hình.')
            if any(key not in parts for key in phase.initial):
                raise ValueError(f'Phase {index}: initial có bộ phận không tồn tại.')
            windows = {}
            for action in phase.actions:
                if action.target not in targets:
                    raise ValueError(f'Phase {index}: target {action.target!r} không có trong mô hình.')
                if not 0 <= action.start < action.end <= phase.duration:
                    raise ValueError(f'Phase {index}: action cần 0 <= start < end <= duration.')
                if action.type == 'drive' and action.target != 'TRAIN':
                    raise ValueError('drive chỉ tác động TRAIN.')
                if action.type != 'drive' and action.target == 'TRAIN':
                    raise ValueError('Chọn bộ phận cụ thể cho hiệu ứng cơ khí.')
                if action.type == 'rotate' and not (action.target.startswith('WHEELSET_') or action.target == 'CRANKSHAFT'):
                    raise ValueError('Bộ phận này chưa có trục quay được xác nhận.')
                if action.type == 'brake' and action.target != 'BRAKES':
                    raise ValueError('brake chỉ tác động BRAKES.')
                if action.type == 'section' and action.target not in ('SHELL_LEFT', 'SHELL_RIGHT', 'ROOF'):
                    raise ValueError('section chỉ cắt lớp vỏ có nội thất phía trong.')
                if action.type == 'explode' and not any(parts[action.target]['explode']):
                    raise ValueError(f'{action.target}: chưa có hướng tháo rời.')
                if action.type in ('explode', 'highlight') and not (0 <= action.from_ <= 1 and 0 <= action.to <= 1):
                    raise ValueError('explode/highlight dùng giá trị 0..1.')
                if action.type == 'brake' and not (0 <= action.from_ <= .18 and 0 <= action.to <= .18):
                    raise ValueError('Hành trình phanh tối đa 0.18 m.')
                if action.cue is not None and (action.cue not in phase.voiceover or phase.voiceover.count(action.cue) != 1):
                    raise ValueError(f'Phase {index}: cue phải xuất hiện đúng một lần trong voiceover: {action.cue!r}.')
                if action.type == 'highlight' and phase.voiceover and not action.cue:
                    raise ValueError(f'Phase {index}: highlight cần cue lời đọc chính xác.')
                if phase.audio and action.cue and (action.cue not in phase.cue_times or
                        not math.isclose(action.start, phase.cue_times[action.cue], abs_tol=1e-6)):
                    raise ValueError(f'Phase {index}: thời điểm action không khớp cue audio.')
                key = (action.target, action.type)
                if any(action.start < end and action.end > start for start, end in windows.get(key, [])):
                    raise ValueError(f'Phase {index}: hai action cùng thuộc tính bị chồng thời gian.')
                windows.setdefault(key, []).append((action.start, action.end))
            for note in phase.annotations:
                if note.target not in targets or (note.action_index is not None and note.action_index >= len(phase.actions)):
                    raise ValueError('Chú giải trỏ tới bộ phận/action không tồn tại.')
                if note.cue is not None and (not note.cue or phase.voiceover.count(note.cue) != 1):
                    raise ValueError('Cue chú giải phải có đúng một lần trong lời đọc.')
            if phase.illustration_events:
                raise ValueError('Cảnh 3D chưa hỗ trợ chèn ảnh; dùng ảnh làm tham khảo phong cách.')
        return []
    except (ValidationError, ValueError, KeyError, TypeError, OSError) as error:
        return ['Three.js: ' + str(error)]


def planning_rules(catalog):
    return '''\nTHREE-MOTION CONTRACT (overrides 2D asset/camera/action rules):
Return schema_version="three-motion-v1" with the exact following JSON schema.
Use only the provided diesel-electric model and part IDs, never PNG or invented geometry.
This is a simplified teaching assembly, not a replica of a named train. Do not claim
manufacturer specifications. Diesel drives a generator; electricity feeds traction
motors, gearboxes and wheels. Do not introduce pantographs/steam propulsion.
For a generic train topic prefer six phases: moving exterior; remove roof and sides;
diesel/generator; traction/bogie; braking; reassembly and wide conclusion. For detailed
input preserve the user's phase count, names and exact speech instead.
Camera position/end_position are metre OFFSETS from the target part's anchor.
mode orbit rotates that offset by orbit_degrees. follow follows TRAIN travel.
Actions from/to are NUMBERS: drive = travelled metres along Z (wheel angle=distance/radius),
explode = fraction 0..1 along catalog vector, highlight = strength 0..1 (visible only
during its time window), rotate = radians around catalog axis, brake = actuator travel
0..0.18 m, section = X coordinate of clipping plane in train-local metres.
Initial is {partId: explodedFraction}; this state is phase-local. Use it to keep the
body open between phases. Explicitly animate explode 1->0 for reassembly.
Each narrated highlight MUST have a unique exact cue phrase from that phase voiceover.
Other narration-driven actions should also have cue. Do not invent word timestamps.
Labels are short Vietnamese names attached to a highlighted part; avoid a subtitle strip.
All action times are seconds within phase duration. Limit camera motion; keep the target
visible. Include annotations: [] when no supplementary notes are needed.
No code. No URLs. Reject unsupported subjects instead of substituting a locomotive.
Omit audio, cue_times, source and illustration_events; the application attaches them.
SCHEMA:\n''' + json.dumps(Screenplay.model_json_schema(), ensure_ascii=False) + '\nMODEL CATALOG:\n' + json.dumps(catalog, ensure_ascii=False)
