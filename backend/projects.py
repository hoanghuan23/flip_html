"""Rebuild the project library from persisted pipeline results, without running jobs."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from .scripts import project_script
from .output_paths import output_id, resolve_output


def read_json(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def records(storage, kind):
    for path in (storage / kind).glob('*/job.json'):
        if output_id(path.parent):
            data = read_json(path)
            if data.get('id') == output_id(path.parent):
                yield data


def list_projects(storage: Path):
    scripts = {job['id']: job for job in records(storage, 'scripts')}
    graphics = {job['id']: job for job in records(storage, 'graphics')}
    videos = list(records(storage, 'videos'))
    projects = {}
    snapshots = {}
    preview_metadata = {}
    for directory in (storage / 'previews').glob('*'):
        snapshot = read_json(directory / 'snapshot.json') or read_json(directory / 'preview.json')
        if isinstance(snapshot.get('id'), str):
            preview_metadata[snapshot['id']] = snapshot

    def ensure(project_id, updated_at='', style_id=None, category_id=None):
        if not isinstance(project_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', project_id):
            return None
        if project_id not in projects:
            projects[project_id] = {
                'id': project_id, 'title': 'Dự án chưa đặt tên', 'sourceContent': '',
                'categoryId': category_id or 'all_styles',
                'styleId': style_id or 'character-cartoon',
                'scenes': [], 'messages': [], 'updatedAt': updated_at,
            }
        project = projects[project_id]
        project['updatedAt'] = max(project['updatedAt'], updated_at)
        return project

    def screenplay(project, script_id, directory=None):
        job = scripts.get(script_id, {})
        # Preview-local screenplays include measured durations and later edits.
        source = read_json(directory / 'kich_ban.json') if directory else {}
        try:
            result = project_script(source) if source else job.get('result')
        except (ValueError, KeyError, TypeError):
            result = job.get('result')
        if isinstance(result, dict) and result.get('scenes') and result.get('title'):
            project.update(title=result['title'], scenes=result['scenes'])
            project['scriptReview'] = {key: result[key] for key in ('input_type', 'research', 'warnings') if key in result}
        if job:
            project['scriptId'] = script_id
            try:
                project['sourceContent'] = (resolve_output(storage / 'scripts', script_id) / 'input.txt').read_text(encoding='utf-8')
            except OSError:
                pass
            if job.get('tokenUsage'):
                project['tokenUsage'] = job['tokenUsage']

    for job in sorted(scripts.values(), key=lambda row: row.get('updatedAt', '')):
        if job.get('status') != 'succeeded' or not job.get('result'):
            continue
        project = ensure(job.get('projectId'), job.get('updatedAt', ''), job.get('styleId'))
        if project is not None:
            screenplay(project, job['id'])

    # Only canonical output folders can be served through the preview API.
    directories = [path for path in (storage / 'previews').glob('*')
                   if path.is_dir() and output_id(path)]
    for directory in sorted(directories, key=lambda path: path.stat().st_mtime):
        manifest = directory / 'snapshot.json'
        if not manifest.is_file():
            manifest = directory / 'preview.json'
        snapshot = read_json(manifest)
        snapshot_id = output_id(directory)
        if snapshot.get('id') != snapshot_id or not snapshot.get('phases'):
            continue
        project_id = snapshot.get('projectId') or graphics.get(snapshot_id, {}).get('projectId')
        updated_at = datetime.fromtimestamp(manifest.stat().st_mtime, timezone.utc).isoformat()
        project = ensure(project_id, updated_at, snapshot.get('styleId'), snapshot.get('categoryId'))
        if project is None:
            continue
        snapshots[snapshot_id] = project['id']
        for key in ('styleId', 'categoryId', 'scriptId'):
            if snapshot.get(key):
                project[key] = snapshot[key]
        screenplay(project, snapshot.get('scriptId'), directory)
        project['snapshot'] = snapshot
        if snapshot_id in graphics:
            project['graphicsPreviewId'] = snapshot_id
        if snapshot.get('tokenUsage'):
            project['tokenUsage'] = {**project.get('tokenUsage', {}), **snapshot['tokenUsage']}

    # Reconnect unfinished pipelines even when no phase preview was published yet.
    # An older preview remains viewable, but must never restore an older script
    # over a successful screenplay revision that has not been rendered yet.
    latest = {}
    for job in scripts.values():
        if job.get('status') == 'succeeded' and job.get('result'):
            pid = job.get('projectId')
            if pid not in latest or job.get('createdAt', job.get('updatedAt', '')) > latest[pid].get('createdAt', latest[pid].get('updatedAt', '')):
                latest[pid] = job
    for pid, job in latest.items():
        if job.get('baseScriptId') and pid in projects:
            project = projects[pid]
            if project.get('scriptId') != job['id']:
                screenplay(project, job['id'])
            project['scriptRevision'] = {'parentId': job['baseScriptId'], 'sourceSignature': json.dumps({
                'content': project['sourceContent'], 'images': [],
            }, ensure_ascii=False, separators=(',', ':'))}
    for job in scripts.values():
        project = projects.get(job.get('projectId'))
        if (project is not None and job.get('baseScriptId') == project.get('scriptId')
                and job.get('status') in ('queued', 'running')):
            project['pendingScriptRevision'] = {key: job[key] for key in (
                'projectId', 'baseScriptId', 'requestId', 'instruction', 'scope', 'sceneId', 'operation')}
            project['pendingScriptRevision'].update(jobId=job['id'], sourceSignature=json.dumps({
                'content': project['sourceContent'], 'images': [],
            }, ensure_ascii=False, separators=(',', ':')))

    for video in sorted(videos, key=lambda row: row.get('updatedAt', '')):
        project = projects.get(video.get('projectId'))
        if (project is None or video.get('status') not in ('queued', 'running', 'failed')
                or not video.get('scriptJobId') or video['scriptJobId'] != project.get('scriptId')
                or video.get('styleId') != project['styleId']):
            continue
        if project.get('snapshot') and video.get('categoryId') != project['categoryId']:
            continue
        project['videoJobId'] = video['id']
        if video.get('categoryId'):
            project['categoryId'] = video['categoryId']
        child = graphics.get(video.get('graphicsJobId'), {})
        if (child.get('projectId') == project['id']
                and child.get('config', {}).get('scriptId') == project['scriptId']):
            project['graphicsPreviewId'] = child['id']

    export_owners = {video['exportJobId']: video for video in videos if video.get('exportJobId')}
    for job in sorted(records(storage, 'exports'), key=lambda row: row.get('updatedAt', '')):
        if job.get('status') != 'succeeded' or not (storage / 'exports' / job['id'] / 'video.mp4').is_file():
            continue
        owner = export_owners.get(job['id'], {})
        snapshot_id = job.get('snapshotId', '')
        metadata = preview_metadata.get(snapshot_id, {})
        project_id = (snapshots.get(snapshot_id) or owner.get('projectId') or
                      graphics.get(snapshot_id, {}).get('projectId') or metadata.get('projectId'))
        # Even an export whose source preview was removed remains watchable.
        project = ensure(project_id or f'recovered-{snapshot_id}', job.get('updatedAt', ''),
                         owner.get('styleId') or metadata.get('styleId'),
                         owner.get('categoryId') or metadata.get('categoryId'))
        if project is None:
            continue
        if not project['scenes']:
            screenplay(project, owner.get('scriptJobId') or metadata.get('scriptId'))
        if project['title'] == 'Dự án chưa đặt tên':
            project['title'] = Path(job.get('config', {}).get('filename', 'Video đã xuất')).stem[:160]
        project.update(jobId=job['id'], lastSuccessfulExportId=job['id'])

    return sorted(projects.values(), key=lambda project: project['updatedAt'], reverse=True)
