"""Strict boundaries for visual model output; paths/config are owned by Python."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


View = Literal['front', 'back', 'side_left', 'side_right']


class Identity(StrictModel):
    supported: bool
    reason: str = Field(min_length=1, max_length=1500)
    description: str = Field(min_length=1, max_length=3000)
    identity_traits: list[str] = Field(min_length=1, max_length=20)
    outfit: str = Field(min_length=1, max_length=3000)
    occluded_regions: list[str] = Field(max_length=20)
    view: View = 'front'


Coordinate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
PartSlot = Literal['head', 'suit', 'arm_L', 'arm_R', 'legs_pair']


class Landmarks(StrictModel):
    view: View = 'front'
    neck: list[Coordinate] = Field(min_length=2, max_length=2)
    shoulder_L: list[Coordinate] = Field(min_length=2, max_length=2)
    shoulder_R: list[Coordinate] = Field(min_length=2, max_length=2)
    hip: list[Coordinate] = Field(min_length=2, max_length=2)

    @model_validator(mode='after')
    def front_pose_geometry(self):
        if self.view == 'front' and self.shoulder_L[0] <= self.shoulder_R[0]:
            raise ValueError('Chính diện: vai trái nhân vật phải ở bên phải ảnh.')
        if not all(self.neck[1] < shoulder[1] < self.hip[1]
                   for shoulder in (self.shoulder_L, self.shoulder_R)):
            raise ValueError('Điểm cổ, vai và hông không theo thứ tự trên xuống dưới.')
        return self


class ArmGeometry(StrictModel):
    shoulder: list[Coordinate] = Field(min_length=2, max_length=2)
    elbow: list[Coordinate] = Field(min_length=2, max_length=2)
    wrist: list[Coordinate] = Field(min_length=2, max_length=2)
    # Palm breadth across the knuckles, excluding the thumb; normalized by width.
    palm_width: Coordinate


class ArmFit(StrictModel):
    reference: ArmGeometry
    generated: ArmGeometry
    comparable: bool
    reason: str = Field(min_length=1, max_length=1500)


class PartGeometry(StrictModel):
    anchor: list[Coordinate] = Field(min_length=2, max_length=2)
    axis_end: list[Coordinate] = Field(min_length=2, max_length=2)
    span_start: list[Coordinate] = Field(min_length=2, max_length=2)
    span_end: list[Coordinate] = Field(min_length=2, max_length=2)


class PartFit(StrictModel):
    reference: PartGeometry
    generated: PartGeometry
    comparable: bool
    reason: str = Field(min_length=1, max_length=1500)


class Issue(StrictModel):
    target: str = Field(min_length=1, max_length=100)
    severity: Literal['warning', 'error']
    detail: str = Field(min_length=1, max_length=2000)


class Review(StrictModel):
    passed: bool
    summary: str = Field(min_length=1, max_length=3000)
    issues: list[Issue] = Field(max_length=50)


class PartChange(StrictModel):
    slot: PartSlot
    instruction: str = Field(min_length=1, max_length=2000)
    reuse_from_preset: str | None = Field(default=None, max_length=100)


class PoseSpec(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=3000)
    pose_instruction: str = Field(min_length=1, max_length=4000)
    view: View | None = None
    layer_order: list[PartSlot] | None = Field(default=None, min_length=5, max_length=5)

    @model_validator(mode='after')
    def valid_pose(self):
        if not all(value.strip() for value in (self.name, self.description, self.pose_instruction)):
            raise ValueError('Tư thế trong bộ cần tên, mô tả và chỉ dẫn cụ thể.')
        if self.layer_order is not None and len(set(self.layer_order)) != 5:
            raise ValueError('Thứ tự lớp phải chứa đúng năm bộ phận, mỗi bộ phận một lần.')
        return self


class ChatPlan(StrictModel):
    operation: Literal['create', 'reply']
    assistant_message: str = Field(min_length=1, max_length=3000)
    name: str = Field(max_length=100)
    description: str = Field(max_length=3000)
    mode: Literal['replace_parts', 'new_pose']
    base_preset_id: str | None
    pose_instruction: str = Field(max_length=4000)
    changes: list[PartChange] = Field(max_length=5)
    layer_order: list[PartSlot] | None = Field(default=None, min_length=5, max_length=5)
    view: View | None = None
    loop: bool = True
    airborne: bool = False
    pose_set: list[PoseSpec] = Field(default_factory=list, max_length=12)

    @model_validator(mode='after')
    def consistent_plan(self):
        if self.pose_set:
            if self.operation != 'create' or self.mode != 'new_pose' or len(self.pose_set) < 2:
                raise ValueError('Chuyển động cần từ 2 đến 12 khung hình trong một yêu cầu tạo.')
            for key in ('name', 'pose_instruction'):
                if len({getattr(pose, key).strip().casefold() for pose in self.pose_set}) != len(self.pose_set):
                    raise ValueError('Các tư thế trong bộ phải có tên và chỉ dẫn khác nhau.')
        if self.layer_order is not None and len(set(self.layer_order)) != 5:
            raise ValueError('Thứ tự lớp phải chứa đúng năm bộ phận, mỗi bộ phận một lần.')
        if len({part.slot for part in self.changes}) != len(self.changes):
            raise ValueError('Kế hoạch bị trùng bộ phận.')
        if self.operation == 'create':
            if not self.name.strip() or not self.description.strip():
                raise ValueError('Preset mới cần tên và mô tả.')
            if self.mode == 'replace_parts' and (not self.base_preset_id or not self.changes):
                raise ValueError('Đổi bộ phận cần preset gốc và danh sách bộ phận cần đổi.')
            if self.mode == 'new_pose' and (not self.pose_instruction.strip() or self.changes):
                raise ValueError('Tư thế mới cần mô tả toàn thân; bộ phận do hệ thống xác định.')
        return self
