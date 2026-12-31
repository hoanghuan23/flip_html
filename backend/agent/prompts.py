"""Prompts shared by project operations."""
import json

# Windows PowerShell rewrites Vietnamese with the ANSI code page ("năm" -> "n?m").
ENCODING_RULE = ('Write every text file as UTF-8 with apply_patch or Python (open(..., encoding="utf-8")). '
                 'Never use PowerShell Set-Content, Out-File, > or >> to write files containing Vietnamese.')
SYSTEM_INSTRUCTIONS = (
    'You are the sole autonomous Agent for this VideoStudio job. Use the workspace, shell, compiler, browser and installed renderers. '
    'Read the selected Skill, relevant references and render_config.json. Inspect the selected Golden Reference when available. '
    'It guides style and composition independently of original character artwork. Follow the Skill for identity and asset choices. '
    'The character_assets list identifies original kit artwork. Golden Reference previews are visual guides, never required scene sprites. '
    'Decide the number and order of phases. Write and edit source files directly, compile and inspect the actual output. '
    'Use request_tts for every narration, publish_asset for every generated image, and publish_phase after each valid phase. '
    'request_tts (VieNeu) is the only allowed narration source: never synthesize, download or substitute speech from any other tool or plugin. '
    'If request_tts rejects your arguments (empty text, wrong phase_id), fix them and call it again. '
    'Only when VieNeu itself fails to synthesize, stop the job without finish_video and report its error. '
    'Check that a shell command succeeded before using its output as tool arguments. '
    'VideoStudio shows each published phase to the user as finished, so publish_phase only a complete phase: '
    'its request_tts narration as audio_path, any speaking character lip-synced from the returned mouth_states, '
    'and final canvas graphics or images. Never publish silent drafts or placeholders. '
    'Pass source_path with the main editable source file of each phase (for example phase_1.tsx) whenever you publish it.'
)
DEVELOPER_INSTRUCTIONS = (
    'Do not create separate AI tasks or ask the backend to plan the production sequence. Keep one coherent context for research, screenplay, assets, code, render, review and fixes. '
    'Call publish_script as soon as the screenplay has valid names, descriptions, narration and durations so VideoStudio can display it while you continue. Call it again after screenplay edits. '
    'Do not return phase code as JSON. finish_video must point to a screenplay JSON file only because VideoStudio needs it for compatibility. Preserve valid artifacts and repair locally. '
    'For every selected style, before each publish_phase, call render_frames on the phase HTML (never a re-drawing of the scene in Python or another tool), fix every reported problem, inspect the returned frames yourself in this thread, and compare them to the brief, Skill and Golden Reference. '
    'Check visual quality, style fidelity, readability, framing, identity where relevant and loaded assets. Repair discrepancies and review again before publishing. '
    'Phase timing follows the voice: the screenplay durations are estimates. Call request_tts for a phase before building its animation, '
    'set the phase duration to the returned audio duration plus at most 1 second, time every cue to the spoken words and end the animation with the narration. '
    'Republish the screenplay with the measured durations. '
    'Short-form video: keep total narration within the brief delivery limits, 45-60 seconds by default and always under 90 seconds. '
    'When the source is longer, keep the 3-5 most important points for one coherent story and list the dropped points in the screenplay JSON field "luoc_bo". '
    'Use portable relative URLs and implement deterministic window.renderAt(seconds). ' + ENCODING_RULE
)
def create_prompt(content, *, style=None, category=None, brief=None):
    parts = [f"Nội dung yêu cầu:\n{content}"]
    if style: parts.append(f"Phong cách: {style}")
    if category: parts.append(f"Thể loại: {category}")
    if brief: parts.append("Brief bổ sung:\n" + json.dumps(brief, ensure_ascii=False))
    return "\n\n".join(parts)
def revise_script_prompt(*args, **kwargs):
    message = args[0] if args else kwargs.get('message', '')
    return (f'Chế độ sửa kịch bản. Đọc kich_ban.json và preview.json hiện tại. Yêu cầu người dùng: {message}\n'
            'Sửa trực tiếp kich_ban.json, giữ nguyên phase không bị ảnh hưởng, rồi gọi publish_script. Chỉ gọi request_tts '
            'cho lời thoại hoặc voice thực sự thay đổi. Dựng, kiểm tra screenshot và publish_phase đúng phase_id. '
            'Cuối lượt gọi đúng một lần reply_to_user bằng tiếng Việt ngắn gọn, nêu đã hiểu gì, phase nào sửa và sửa gì. '
            'Nếu yêu cầu mơ hồ, chỉ gọi reply_to_user hỏi lại một câu và không sửa. ' + ENCODING_RULE)

def edit_phase_prompt(*args, **kwargs):
    message = args[0] if args else kwargs.get('message', '')
    current = kwargs.get('current_phase_id') or (args[1] if len(args) > 1 else None)
    hint = f'Phase người dùng đang xem: {current}.' if current else 'Không có phase đang xem được chỉ định.'
    return (f'Chế độ sửa HTML/CSS/JS phase. {hint} Yêu cầu người dùng: {message}\n'
            'Snapshot mới nằm trong output_root của workspace Agent. Đọc preview.json để biết từng phase hiện có id, tên, '
            'file HTML và duration, rồi sửa đúng file trong workspace. Giữ nguyên lời thoại và audio, tuyệt đối không gọi request_tts. '
            'Nếu yêu cầu bắt buộc đổi lời thoại, không sửa và reply_to_user đề nghị chuyển sang sửa kịch bản. Render, kiểm tra screenshot, '
            'publish_phase chỉ các phase thay đổi, dùng đúng phase_id, kèm audio_path cũ và source_path là file nguồn đã sửa. Cuối lượt gọi đúng một lần reply_to_user bằng tiếng Việt ngắn gọn '
            'kèm phase_ids. Nếu mơ hồ, chỉ hỏi lại một câu. ' + ENCODING_RULE)

def improve_style_prompt(*args, **kwargs):
    """Stub for the stage-2 style operation."""
    raise NotImplementedError('improve_style_prompt dành cho giai đoạn 2.')
