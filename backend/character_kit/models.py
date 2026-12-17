"""Strict boundaries for visual model output; paths/config are owned by Python."""
from typing import Literal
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


class Issue(StrictModel):
    target: str = Field(min_length=1, max_length=100)
    severity: Literal['warning', 'error']
    detail: str = Field(min_length=1, max_length=2000)


class Review(StrictModel):
    passed: bool
    summary: str = Field(min_length=1, max_length=3000)
    issues: list[Issue] = Field(max_length=50)


class PoseSpec(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=3000)
    pose_instruction: str = Field(min_length=1, max_length=4000)
    view: View | None = None
    grounded: bool | None = None

    @model_validator(mode='after')
    def valid_pose(self):
        if not all(value.strip() for value in (self.name, self.description, self.pose_instruction)):
            raise ValueError('Tư thế trong bộ cần tên, mô tả và chỉ dẫn cụ thể.')
        return self


class ChatPlan(StrictModel):
    operation: Literal['create', 'reply']
    assistant_message: str = Field(min_length=1, max_length=3000)
    name: str = Field(max_length=100)
    description: str = Field(max_length=3000)
    mode: Literal['new_pose']
    pose_instruction: str = Field(max_length=4000)
    view: View | None = None
    loop: bool = True
    airborne: bool = False
    align_ground: bool = True
    lock_feet: bool = False
    gait_cycle: bool = False
    frame_duration_ms: int = Field(default=100, ge=50, le=1000)
    pose_set: list[PoseSpec] = Field(default_factory=list, max_length=12)

    @model_validator(mode='after')
    def consistent_plan(self):
        if self.lock_feet and (self.airborne or not self.align_ground):
            raise ValueError('Chỉ khóa vị trí chân khi chân đứng yên trên cùng mặt đất.')
        if self.pose_set:
            if self.operation != 'create' or self.mode != 'new_pose' or len(self.pose_set) < 2:
                raise ValueError('Chuyển động cần từ 2 đến 12 khung hình trong một yêu cầu tạo.')
            for key in ('name', 'pose_instruction'):
                if len({getattr(pose, key).strip().casefold() for pose in self.pose_set}) != len(self.pose_set):
                    raise ValueError('Các tư thế trong bộ phải có tên và chỉ dẫn khác nhau.')
        if self.operation == 'create':
            if not self.name.strip() or not self.description.strip():
                raise ValueError('Preset mới cần tên và mô tả.')
            if not self.pose_instruction.strip():
                raise ValueError('Tư thế mới cần mô tả toàn thân.')
        return self


class ShotChatPlan(ChatPlan):
    invalid_support: int | None = Field(default=None, ge=1, le=2)
