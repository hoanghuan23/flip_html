"""Style capability contract declared in style.json (character kit, motion, images)."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator


class StyleCapabilities(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    character_kit: Literal['image', 'none'] = 'image'
    other_characters: Literal['image', 'code', 'both', 'none'] = 'both'
    motion: Literal['image_and_code', 'code'] = 'image_and_code'
    illustrations: bool = True
    reference_images: bool = True

    @model_validator(mode='after')
    def compatible_methods(self):
        if self.motion == 'code' and self.character_kit == 'image':
            raise ValueError('Character Kit dùng khung ảnh cần motion=image_and_code.')
        if not self.illustrations and self.other_characters in ('image', 'both'):
            raise ValueError('Nhân vật PNG ngoài Kit cần khả năng ảnh minh họa.')
        return self


def capabilities(context):
    preset = (context or {}).get('preset', {})
    if 'capabilities' not in preset:
        return None  # Previously saved jobs and custom styles keep their original contract.
    rules = StyleCapabilities.model_validate(preset['capabilities'])
    if (context.get('render_engine', 'motion-canvas') != 'motion-canvas'
            and (rules.character_kit == 'image' or rules.motion == 'image_and_code'
                 or rules.other_characters in ('image', 'both'))):
        raise ValueError('Character Kit và chuyển động bằng pose PNG cần renderer Motion Canvas.')
    return rules
