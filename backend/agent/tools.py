"""Dynamic tools shared by project operations."""
import json
import shutil
from pathlib import Path

TOOLS = [
 {'type':'function','name':'request_tts','description':'Generate Vietnamese narration. Returns audio_path, duration and mouth_states: one character per 1/mouth_fps second from the start of the audio, 0 closed, 1 half open, 2 open, for lip-syncing the speaking character.','inputSchema':{'type':'object','properties':{'text':{'type':'string'},'voice':{'type':'string','description':'Omit for narration and voiceover: the server default voice (VIENEU_VOICE, Hải Đăng) reads it. Set only for a line spoken by a named character, using that character\'s voice from the style character_voices.'},'phase_id':{'type':'string'}},'required':['text'],'additionalProperties':False}},
 {'type':'function','name':'report_progress','description':'Report progress.','inputSchema':{'type':'object','properties':{'stage':{'type':'string'},'message':{'type':'string'},'phase_id':{'type':'string'}},'required':['stage','message'],'additionalProperties':False}},
 {'type':'function','name':'select_renderer','description':'Select an installed renderer.','inputSchema':{'type':'object','properties':{'renderer':{'type':'string'}},'required':['renderer'],'additionalProperties':False}},
 {'type':'function','name':'publish_phase','description':'Publish a reviewed phase. duration must lie between the narration length returned by request_tts and that length plus 1 second.','inputSchema':{'type':'object','properties':{'phase_id':{'type':'string'},'name':{'type':'string'},'html_path':{'type':'string'},'audio_path':{'type':'string'},'source_path':{'type':'string','description':'Main editable source of this phase (e.g. phase_1.tsx), kept for later style learning.'},'duration':{'type':'number'}},'required':['phase_id','name','html_path','duration'],'additionalProperties':False}},
 {'type':'function','name':'publish_script','description':'Publish screenplay.','inputSchema':{'type':'object','properties':{'script_path':{'type':'string'}},'required':['script_path'],'additionalProperties':False}},
 {'type':'function','name':'publish_asset','description':'Publish an image asset to the current preview gallery. The returned path belongs to the preview, not the workspace: phase HTML must load the image by its workspace path relative to the HTML file.','inputSchema':{'type':'object','properties':{'path':{'type':'string'},'kind':{'enum':['illustration','character','background','other']},'label':{'type':'string'},'phase_id':{'type':'string'}},'required':['path','kind','label'],'additionalProperties':False}},
 {'type':'function','name':'render_frames','description':'Screenshot a phase HTML page at given seconds in headless Chrome, loading it exactly as preview and MP4 export do. Returns PNG paths in review/ to inspect and problems: missing assets (404), JavaScript errors, missing renderAt. Review these frames, never a re-drawing of the scene made with another tool; publish only when problems is empty.','inputSchema':{'type':'object','properties':{'html_path':{'type':'string'},'times':{'type':'array','items':{'type':'number','minimum':0},'minItems':1,'maxItems':8}},'required':['html_path','times'],'additionalProperties':False}},
 {'type':'function','name':'finish_video','description':'Finish the video artifact.','inputSchema':{'type':'object','properties':{'script_path':{'type':'string'},'title':{'type':'string'}},'required':['script_path'],'additionalProperties':False}},
 {'type':'function','name':'reply_to_user','description':'Send the final short Vietnamese reply.','inputSchema':{'type':'object','properties':{'text':{'type':'string'},'phase_ids':{'type':'array','items':{'type':'string'}}},'required':['text'],'additionalProperties':False}}
]
from ..research_tools import tool_specs
TOOLS.extend(tool_specs())
from .map_tools import TOOL_SPECS as MAP_TOOL_SPECS
TOOLS.extend(MAP_TOOL_SPECS)

def publish_asset(session, args):
    """Copy a safe workspace image into the current preview assets directory."""
    path = session.safe_path(args.get('path', ''))
    if not path.is_file() or path.suffix.lower() not in {'.png','.jpg','.jpeg','.webp','.svg'}:
        raise ValueError('Asset phải là ảnh png, jpg, webp hoặc svg trong workspace.')
    kind = args.get('kind')
    if kind not in {'illustration','character','background','other'}:
        raise ValueError('Kind asset không hợp lệ.')
    label = str(args.get('label') or path.stem).strip()[:200]
    output = Path(session.output_root)
    assets_dir = output / 'assets'
    assets_dir.mkdir(parents=True, exist_ok=True)
    target = assets_dir / path.name
    if target.resolve() != path.resolve():
        stem, suffix = target.stem, target.suffix
        n = 2
        while target.exists():
            target = assets_dir / f'{stem}-{n}{suffix}'; n += 1
        shutil.copy2(path, target)
    preview_path = output / 'preview.json'
    try:
        data = json.loads(preview_path.read_text(encoding='utf-8')) if preview_path.is_file() else {}
    except (OSError, ValueError):
        data = {}
    row = {'path': target.relative_to(output).as_posix(), 'url': f'/api/previews/{session.snapshot_id}/{target.relative_to(output).as_posix()}', 'kind': kind, 'label': label}
    if args.get('phase_id'): row['phaseId'] = str(args['phase_id'])
    data.setdefault('assets', []).append(row)
    from ..codex_cli import write_json
    write_json(preview_path, data)
    if getattr(session, '_notify_progress', None):
        session._notify_progress('assets', f'Asset {label} đã publish', args.get('phase_id'),
                                 event='asset_published', data={'asset': row})
    elif getattr(session, 'progress', None):
        session.progress('assets', f'Asset {label} đã publish', args.get('phase_id'))
    return {'accepted': True, 'asset': row}
