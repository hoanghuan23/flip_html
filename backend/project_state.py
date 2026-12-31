"""Read a project's published results and independent jobs without starting workers."""
from pathlib import Path
import re
import stat
from typing import Any, Literal

from pydantic import BaseModel, Field

from background_music import with_music
from . import database
from .output_paths import output_id, resolve_output
from .state import JOB_STATE_COLUMNS, artifact_path, job_state_from_row, owner, published_artifact
from .projects import read_json, records

ACTIVE_STATUSES = ('queued', 'running', 'awaiting_confirmation')
PROJECT_JOB_KINDS = ('scripts', 'graphics', 'videos', 'exports', 'phase_edits', 'animation_edits', 'project_ops')


class ProjectTask(BaseModel):
    id: str
    type: Literal['video', 'script', 'graphics', 'export', 'phase_edit', 'animation_edit', 'operation']
    status: str
    stage: str | None = None
    progress: float | None = None
    error: str | None = None


class ProjectState(BaseModel):
    projectId: str
    activeTask: ProjectTask | None = None
    activeTasks: list[ProjectTask] = Field(default_factory=list)
    video: dict[str, Any] | None = None
    script: dict[str, Any] | None = None
    graphics: dict[str, Any] | None = None
    preview: dict[str, Any] | None = None
    export: dict[str, Any] | None = None
    lastSuccessfulExport: dict[str, Any] | None = None
    phaseEdit: dict[str, Any] | None = None
    animationEdit: dict[str, Any] | None = None
    error: str | None = None
    operation: dict[str, Any] | None = None
    latestSnapshot: dict[str, Any] | None = None
    latestExport: dict[str, Any] | None = None
    exportStale: bool = False


def creation_order(job):
    # A late completion of an older job must not replace a newer attempt.
    return job.get('createdAt') or job.get('updatedAt', ''), job['id']


def latest(jobs):
    return max(jobs, key=creation_order, default=None)


def export_view(storage, job):
    """Normalize file URLs for both historical and newly generated exports."""
    if job is None:
        return None
    result = dict(job)
    path = published_artifact(storage, job['id'], 'mp4') if job.get('status') == 'succeeded' else None
    metadata = None
    if path is not None:
        try:
            metadata = path.stat()
        except OSError:
            pass
    available = bool(metadata and stat.S_ISREG(metadata.st_mode) and metadata.st_size > 0)
    result['fileAvailable'] = available
    result['result'] = None
    if available:
        url = f"/api/exports/{job['id']}/file"
        result['result'] = {'videoUrl': url, 'downloadUrl': url + '?download=true',
                            'bytes': metadata.st_size}
    return result


def get_project_state(storage: Path, project_id: str):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', project_id):
        raise FileNotFoundError(project_id)

    if database.enabled():
        return postgres_project_state(storage, project_id)

    edits = list(records(storage, 'animation_edits'))
    committed = {job['id']: job['snapshot'] for job in edits
                 if job['status'] == 'succeeded' and job.get('snapshot')}
    stored = {kind: list(records(storage, kind))
              for kind in PROJECT_JOB_KINDS if kind not in ('exports', 'animation_edits')}
    stored['animation_edits'] = edits
    stored['scripts'] = [job for job in stored['scripts'] if not job.get('animationEditId')
                         or committed.get(job['animationEditId'], {}).get('scriptId') == job['id']]
    jobs = {kind: [row for row in rows if row.get('projectId') == project_id]
            for kind, rows in stored.items()}
    graphics_ids = {row['id'] for row in jobs['graphics']}
    sessions = {row['id']: row for row in jobs['phase_edits']}
    snapshots = {}
    snapshot_owners = {row['id']: row.get('projectId') for row in stored['graphics']}
    published = []
    for directory in (storage / 'previews').glob('*'):
        snapshot_id = output_id(directory)
        manifest = directory / 'snapshot.json'
        if not manifest.is_file():
            manifest = directory / 'preview.json'
        snapshot = read_json(manifest)
        # Noncanonical development copies can identify an old export's owner,
        # but cannot be served as a preview through the public preview routes.
        if isinstance(snapshot.get('id'), str) and snapshot.get('projectId'):
            snapshot_owners[snapshot['id']] = snapshot['projectId']
        if (snapshot_id is None or snapshot.get('id') != snapshot_id or
                snapshot.get('projectId', project_id if snapshot_id in graphics_ids else None) != project_id):
            continue
        if snapshot.get('animationEditId') and committed.get(snapshot['animationEditId'], {}).get('id') != snapshot_id:
            continue
        snapshots[snapshot_id] = snapshot
        session = sessions.get(snapshot.get('editSessionId'))
        # Workers write a new snapshot before committing it to the edit session.
        if snapshot.get('editSessionId') and (not session or (session.get('snapshot') or {}).get('id') != snapshot_id):
            continue
        try:
            modified = manifest.stat().st_mtime_ns
        except OSError:
            continue
        published.append((modified, snapshot_id, snapshot))
    preview = max(published, key=lambda row: row[:2])[2] if published else None
    phase_edit = None
    if preview:
        phase_edit = latest([row for row in jobs['phase_edits']
                             if (row.get('snapshot') or {}).get('id') == preview['id']])

    export_owners = {row['exportJobId']: row.get('projectId')
                     for row in stored['videos'] if row.get('exportJobId')}
    exports = []
    for row in records(storage, 'exports'):
        owner = (row.get('projectId') or snapshot_owners.get(row.get('snapshotId'))
                 or export_owners.get(row['id']) or f"recovered-{row.get('snapshotId')}")
        if owner == project_id:
            exports.append(row)
    if not any(jobs.values()) and not snapshots and not exports:
        raise FileNotFoundError(project_id)
    return state_view(storage, project_id, jobs, exports, preview, phase_edit)


def postgres_project_data(storage, project_id=None):
    with database.pool().connection() as db:
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        projects = db.execute(
            "SELECT p.id,p.external_id,p.title,p.updated_at FROM projects p WHERE p.user_id=%s AND p.scope='video'"
            " AND (%s::text IS NULL OR p.external_id=%s) ORDER BY p.updated_at DESC,p.id",
            (owner(storage), project_id, project_id)).fetchall()
        grouped = {row['id']: {'project': row, 'jobs': {kind: [] for kind in PROJECT_JOB_KINDS},
                               'selections': {}} for row in projects}
        if not grouped:
            return []
        for row in db.execute(f'SELECT project_id,kind,{JOB_STATE_COLUMNS} FROM jobs WHERE project_id=ANY(%s)'
                              ' AND kind=ANY(%s) ORDER BY created_at,id',
                              (list(grouped), list(PROJECT_JOB_KINDS))):
            grouped[row['project_id']]['jobs'][row['kind']].append(job_state_from_row(row))
        for row in db.execute(
            "SELECT project_id,step_key,id,data,storage_key FROM versions"
            " WHERE project_id=ANY(%s) AND is_current AND part_key='' AND step_key IN ('script','preview','export')",
            (list(grouped),)):
            grouped[row['project_id']]['selections'][row['step_key']] = row
    return list(grouped.values())


def selected_preview(storage, project):
    selected = project['selections'].get('preview')
    if selected and selected['storage_key']:
        path = artifact_path(storage, selected['storage_key'])
        if (path / 'snapshot.json').is_file():
            return selected['data'], path
    return None, None


def postgres_project_state(storage, project_id):
    found = postgres_project_data(storage, project_id)
    if not found:
        raise FileNotFoundError(project_id)
    project = found[0]
    jobs = project['jobs']
    preview, _ = selected_preview(storage, project)
    if not preview:
        graphics = latest(jobs['graphics'])
        candidate = (graphics or {}).get('result')
        if (candidate and candidate.get('complete') is False
                and (resolve_output(storage / 'previews', candidate['id']) / 'preview.json').is_file()):
            preview = candidate
    phase_edit = latest([row for row in jobs['phase_edits']
                         if preview and (row.get('snapshot') or {}).get('id') == preview['id']])
    return state_view(storage, project_id, jobs, jobs['exports'], preview, phase_edit)


def state_view(storage, project_id, jobs, exports, preview, phase_edit):
    preview = with_music(preview)
    video = latest(jobs['videos'])
    script = latest(jobs['scripts'])
    graphics = latest(jobs['graphics'])
    export = export_view(storage, latest(exports))
    playable = [view for row in exports if (view := export_view(storage, row))['fileAvailable']]
    last_successful = latest(playable)

    # A running pipeline represents its children. A child resumed separately
    # after its parent stopped must still be visible as an independent task.
    tasks = [('video', row) for row in jobs['videos']]
    for kind, rows, field in (('script', jobs['scripts'], 'scriptJobId'),
                              ('graphics', jobs['graphics'], 'graphicsJobId'),
                              ('export', exports, 'exportJobId')):
        for row in rows:
            parents = [parent for parent in jobs['videos'] if parent.get(field) == row['id']]
            if not parents or (not any(parent.get('status') in ACTIVE_STATUSES for parent in parents) and (
                    row.get('status') in ACTIVE_STATUSES or row.get('updatedAt', '') >
                    max(parent.get('updatedAt', '') for parent in parents))):
                tasks.append((kind, row))
    tasks += [('phase_edit', row) for row in jobs['phase_edits']]
    edits = jobs.get('animation_edits', [])
    tasks += [('animation_edit', row) for row in edits]
    tasks += [('operation', row) for row in jobs.get('project_ops', [])]
    tasks.sort(key=lambda item: (item[1].get('updatedAt') or item[1].get('createdAt', ''), item[1]['id']), reverse=True)

    active = []
    for kind, row in tasks:
        if row.get('status') in ACTIVE_STATUSES:
            active.append(ProjectTask(id=row['id'], type=kind, status=row['status'], stage=row.get('stage'),
                                      progress=row.get('progress'), error=row.get('error')))
    error = None
    if not active and tasks and tasks[0][1].get('status') in ('failed', 'rejected'):
        error = tasks[0][1].get('error')
    edit_summary = None
    if phase_edit:
        edit_summary = {key: phase_edit.get(key) for key in
                        ('id', 'revision', 'status', 'stage', 'error', 'operation', 'tokenUsage')}
    edit = latest(edits)  # Records kept from the removed legacy animation editor.
    ops = jobs.get('project_ops', [])
    operation = latest([row for row in ops if row.get('status') in ACTIVE_STATUSES] or ops)
    latest_export = latest([row for row in exports if row.get('status') == 'succeeded'])
    stale = bool(preview and latest_export and preview.get('id') != latest_export.get('snapshotId'))
    return ProjectState(projectId=project_id, activeTask=active[0] if active else None, activeTasks=active,
                        video=video, script=script, graphics=graphics, preview=preview, export=export,
                        lastSuccessfulExport=last_successful, phaseEdit=edit_summary,
                        animationEdit=({key: edit.get(key) for key in ('id', 'baseSnapshotId', 'status', 'stage', 'error',
                                                       'resultSnapshotId', 'message')} if edit else None), error=error,
                        operation=operation, latestSnapshot=preview, latestExport=export, exportStale=stale)
