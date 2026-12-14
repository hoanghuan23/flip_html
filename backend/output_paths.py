"""Readable output folders with stable job IDs and legacy storage support."""
from pathlib import Path
import re
import unicodedata


def project_slug(title):
    value = unicodedata.normalize('NFKD', title.lower().replace('đ', 'd'))
    value = value.encode('ascii', 'ignore').decode('ascii')
    return re.sub(r'[^a-z0-9]+', '-', value).strip('-')[:100].rstrip('-') or 'du-an'


def output_id(directory):
    """Accept only UUID folders or our generated <slug>--<UUID> format."""
    match = re.fullmatch(r'(?:[a-z0-9]+(?:-[a-z0-9]+)*--)?([a-f0-9]{32})', Path(directory).name)
    return match[1] if match else None


def named_output(root, job_id, title):
    if not re.fullmatch(r'[a-f0-9]{32}', job_id):
        raise FileNotFoundError(job_id)
    return Path(root) / f'{project_slug(title)}--{job_id}'


def resolve_output(root, job_id):
    """Resolve API IDs without exposing folder names in URLs."""
    if not isinstance(job_id, str) or not re.fullmatch(r'[a-f0-9]{32}', job_id):
        raise FileNotFoundError(job_id)
    root = Path(root)
    legacy = root / job_id
    if legacy.is_dir():
        return legacy
    matches = [path for path in root.glob(f'*--{job_id}')
               if path.is_dir() and output_id(path) == job_id]
    if len(matches) > 1:
        raise ValueError(f'Nhiều thư mục kết quả cùng ID: {job_id}')
    return matches[0] if matches else legacy
