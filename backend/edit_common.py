"""Shared validation and file helpers for saved previews and edits."""
import hashlib
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ID = r'^[a-f0-9]{32}$'


class EditConflict(ValueError):
    pass


class TextCheck(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=1000)
    state: Literal['present', 'absent']
    time: float | None = Field(default=None, ge=0, allow_inf_nan=False)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def checked_id(value):
    if not re.fullmatch(ID, value):
        raise FileNotFoundError(value)
    return value


def validate_edit_source(output, snapshot):
    """Check saved artifacts, independently of today's generation-cache identity.

    An engine update invalidates generation caches, but does not invalidate a
    self-contained, previously checked bundle. New edits are still compiled and
    checked against the current runtime before a new snapshot is published.
    """
    from render_engines import engine_for_context
    context = read_json(output / 'render_config.json')
    script = read_json(output / 'kich_ban.json')
    engine = engine_for_context(context)
    if snapshot.get('renderer') != engine.VERSION or snapshot.get('complete') is False:
        raise ValueError('Preview chưa hoàn tất hoặc không khớp engine đã lưu.')
    phases = script['phases']
    published = snapshot['phases']
    if not phases or len(phases) != len(published):
        raise ValueError('Danh sách phase không khớp snapshot.')
    from png_assets import embedded_assets
    from character_media import load_media
    assets = engine.load_assets(output)
    load_media(output, script, assets)
    embedded_assets(output, assets)
    for index, (phase, row) in enumerate(zip(phases, published), 1):
        if (row['id'] != str(phase['id']) or row['duration'] != phase['duration']
                or row['name'] != phase['name']):
            raise ValueError('Phase không khớp snapshot.')
        engine.validate_phase(output, index, phase, snapshot['revision'])
        if phase.get('audio'):
            audio = phase['audio']
            path = (output / audio['src']).resolve()
            if (not path.is_relative_to((output / 'assets/audio').resolve())
                    or hashlib.sha256(path.read_bytes()).hexdigest() != audio['sha256']):
                raise ValueError('Audio đã thay đổi sau khi dựng cảnh.')
