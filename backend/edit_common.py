"""Shared ID and JSON helpers for saved previews and skill improvements."""
import json
import re

ID = r'^[a-f0-9]{32}$'


class EditConflict(ValueError):
    pass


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
