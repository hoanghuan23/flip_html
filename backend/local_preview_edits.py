"""Job-local preview edits reapplied whenever cached phases are published."""
import json


def phase_edits(output, index, revision=None):
    path = output / 'preview_edits.json'
    if not path.exists():
        return {}
    edits = json.loads(path.read_text(encoding='utf-8'))
    if edits.get('version') != 1 or not isinstance(edits.get('phases'), dict):
        raise ValueError('Cấu hình sửa preview không hợp lệ.')
    if revision is not None and edits.get('revision') != revision:
        return {}
    phase = edits['phases'].get(str(index), {})
    if not isinstance(phase, dict):
        raise ValueError('Cấu hình sửa phase không hợp lệ.')
    return phase
