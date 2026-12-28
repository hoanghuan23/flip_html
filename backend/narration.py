"""Local VieNeu TTS, immutable WAV cache and measured scene timing."""
from functools import lru_cache
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata
import wave


def probe_audio(path):
    if Path(path).suffix.lower() == '.wav':
        try:
            with wave.open(str(path), 'rb') as source:
                if source.getnchannels() < 1 or source.getframerate() < 1 or source.getnframes() < 1:
                    raise ValueError()
                return source.getnframes() / source.getframerate()
        except (OSError, wave.Error, ValueError):
            pass
    try:
        result = subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                                 'format=duration:stream=codec_type', '-of', 'json', str(path)],
                                check=True, capture_output=True, text=True, timeout=30)
        data = json.loads(result.stdout)
        duration = float(data['format']['duration'])
        if not math.isfinite(duration) or duration <= 0 or not any(
                s.get('codec_type') == 'audio' for s in data.get('streams', [])):
            raise ValueError()
        return duration
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
        raise ValueError('File thuyết minh không hợp lệ hoặc thiếu ffprobe trên máy chủ.') from error


def tts_config(voice=None):
    from plant_kurzge import load_env
    load_env()
    try:
        engine_version = version('vieneu')
    except PackageNotFoundError:
        raise ValueError('Chưa cài VieNeu trên máy chủ. Chạy python3 -m pip install -r requirements.txt.') from None
    return {'provider': 'vieneu', 'version': engine_version,
            'voice': voice or os.getenv('VIENEU_VOICE', '').strip() or 'Hải Đăng', 'format': 'wav'}


@lru_cache(maxsize=1)
def get_tts():
    """Load the default model once per graphics worker, shared by all its scenes."""
    try:
        from vieneu import Vieneu
        return Vieneu()
    except ImportError as error:
        raise ValueError('Thiếu thư viện VieNeu. Chạy python3 -m pip install -r requirements.txt.') from error
    except Exception as error:
        raise ValueError('Không khởi tạo được VieNeu. Hãy kiểm tra model và cấu hình máy chủ.') from error


def synthesize(text, cache, *, voice=None):
    config = tts_config(voice)
    identity = {'text': text, **config}
    digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    cache.mkdir(parents=True, exist_ok=True)
    audio, metadata = cache / f'{digest}.wav', cache / f'{digest}.json'
    if audio.exists() and metadata.exists():
        try:
            saved = json.loads(metadata.read_text(encoding='utf-8'))
            if saved['sha256'] != hashlib.sha256(audio.read_bytes()).hexdigest():
                raise ValueError()
            duration = probe_audio(audio)
            if (not isinstance(saved.get('duration'), (int, float)) or not math.isfinite(saved['duration'])
                    or abs(saved['duration'] - duration) > .01):
                raise ValueError('Thời lượng audio cache không khớp.')
            if saved['alignment'] is not None:
                raise ValueError('Cache VieNeu không có alignment từng ký tự.')
            return audio, saved
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            pass
    # Keep downloaded model files beside the writable audio cache when the
    # service has no explicit Hugging Face cache location (notably on Windows).
    os.environ.setdefault('HF_HOME', str(cache.parent / 'tools/hf-cache'))
    tts = get_tts()
    from token_usage import track_request
    try:
        with track_request(operation='narration', provider='vieneu', endpoint_id='local', aggregate=False):
            generated = tts.infer(text=text, voice=config['voice'])
    except Exception as error:
        raise ValueError('VieNeu không tạo được thuyết minh. Hãy kiểm tra VIENEU_VOICE và model trên máy chủ.') from error
    try:
        with tempfile.TemporaryDirectory(dir=cache) as temporary:
            path = Path(temporary) / 'audio.wav'
            tts.save(generated, str(path))
            duration = probe_audio(path)
            # VieNeu's waveform API has no word/character timestamps. Preserve
            # that absence so consumers use numeric scene timing.
            saved = {'duration': duration, 'alignment': None,
                     'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), **config}
            meta = Path(temporary) / 'audio.json'
            meta.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
            path.replace(audio)
            meta.replace(metadata)
        return audio, saved
    except Exception as error:
        raise ValueError('Không lưu được audio VieNeu hợp lệ. Hãy kiểm tra model, thư mục cache và ffprobe.') from error


def cue_time(alignment, phrase):
    if not alignment or not phrase:
        return None
    text = ''.join(alignment['characters'])
    index = text.lower().find(phrase.lower())
    return alignment['character_start_times_seconds'][index] if index >= 0 else None


def _speaker_key(value):
    return unicodedata.normalize('NFC', str(value)).strip().lstrip('@').casefold()


def character_voices(script):
    """Resolve configured character names and their screenplay asset IDs."""
    voices = {_speaker_key(name): voice for name, voice in script.get('character_voices', {}).items()}
    for asset in script.get('assets', []):
        if asset.get('category') == 'character' and (voice := voices.get(_speaker_key(asset.get('name', '')))):
            voices[_speaker_key(asset['id'])] = voice
    return voices


def phase_voice(phase, voices):
    speaker = phase.get('speaker')
    if speaker:
        return voices.get(_speaker_key(speaker))
    speakers = {cue['assetId'] for cue in phase.get('character_media', []) if cue.get('speech')}
    if phase.get('png_speaker'):
        speakers.add(phase['png_speaker'])
    return voices.get(_speaker_key(next(iter(speakers)))) if len(speakers) == 1 else None


def dialogue_turns(text, voices, default_voice):
    """Keep offsets in the source text while excluding speaker labels from TTS."""
    if not voices:
        return None
    # Speaker labels can appear inline or at the start of a line. Only names in the voice map are accepted below.
    names = '|'.join(re.escape(str(name).lstrip('@')) for name in voices)
    pattern = re.compile(r'(?<!\w)@?(' + names + r')[ \t]*[:ï¼š][ \t]*', re.IGNORECASE)
    labels = [(match, voices[_speaker_key(match[1])]) for match in pattern.finditer(text)
              if _speaker_key(match[1]) in voices]
    if not labels:
        return None
    turns = []
    if text[:labels[0][0].start()].strip():
        turns.append((0, labels[0][0].start(), default_voice))
    for index, (label, voice) in enumerate(labels):
        end = labels[index + 1][0].start() if index + 1 < len(labels) else len(text)
        if text[label.end():end].strip():
            turns.append((label.end(), end, voice))
    if not turns:
        raise ValueError('Lời thoại cần có nội dung sau tên nhân vật.')
    return turns


def synthesize_at_cues(text, cues, cache, *, voice=None, turns=None):
    """Synthesize at exact visual cue boundaries; the stitched WAV has exact cue times."""
    positions = {cue: text.index(cue) for cue in cues}
    pieces = []
    for start, end, selected_voice in turns or [(0, len(text), voice)]:
        boundaries = [start, *sorted({index for index in positions.values() if start < index < end}), end]
        pieces.extend((left, text[left:right], selected_voice) for left, right in zip(boundaries, boundaries[1:])
                      if text[left:right].strip())
    files = [synthesize(piece, cache, voice=selected_voice)[0] for _, piece, selected_voice in pieces]
    digest = hashlib.sha256(json.dumps({'text': text, 'pieces': pieces, 'tts': tts_config(voice)},
                                     ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    target = cache / f'{digest}.wav'
    if not target.exists():
        temporary = cache / f'{digest}.tmp.wav'
        with wave.open(str(temporary), 'wb') as result:
            parameters = None
            for source in files:
                with wave.open(str(source), 'rb') as part:
                    if parameters is None:
                        parameters = part.getparams()
                        result.setparams(parameters)
                    elif (part.getnchannels(), part.getsampwidth(), part.getframerate(), part.getcomptype()) != (
                            parameters.nchannels, parameters.sampwidth, parameters.framerate, parameters.comptype):
                        raise ValueError('Các đoạn thuyết minh không cùng định dạng WAV.')
                    result.writeframes(part.readframes(part.getnframes()))
        temporary.replace(target)
    elapsed = 0.0
    elapsed_positions = {}
    for (start, _, _), source in zip(pieces, files):
        elapsed_positions[start] = elapsed
        with wave.open(str(source), 'rb') as part:
            elapsed += part.getnframes() / part.getframerate()
    duration = probe_audio(target)
    cue_times = {}
    for cue, offset in positions.items():
        # A cue that includes a speaker label starts with the following spoken turn.
        start = next((start for start, piece, _ in pieces if offset < start + len(piece)), pieces[-1][0])
        cue_times[cue] = elapsed_positions[start]
    saved = {'duration': duration, 'alignment': None, 'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
             'cue_times': cue_times, **tts_config(voice)}
    if turns:
        saved['segments'] = [{'start': elapsed_positions[start],
                              'end': elapsed_positions[start] + probe_audio(source),
                              'voice': tts_config(selected_voice)['voice']}
                             for (start, _, selected_voice), source in zip(pieces, files)]
        saved['voice'] = None
    return target, saved


def retime_visuals(phase, duration, cue_times, alignment):
    from script_analysis import extend_pose_holds

    old = phase['duration']
    items = [*phase['actions'], *phase.get('character_media', [])]
    boundaries = sorted({item[field] for item in items for field in ('start', 'end')})
    ratio = min(1, duration / old)
    times = [duration if boundary == old and duration < old else boundary * ratio
             for boundary in boundaries]
    index_by_time = {boundary: index for index, boundary in enumerate(boundaries)}
    pending = {}
    for action in phase['actions']:
        cue = action.get('cue')
        anchor = cue_times.get(cue)
        if anchor is None:
            anchor = cue_time(alignment, cue)
        if anchor is not None and 0 <= anchor < duration:
            pending.setdefault(index_by_time[action['start']], anchor)

    # An adjacent anchor can make room for a previously blocked anchor.
    # Resolve all such moves in one pass through narration, including on resume.
    while pending:
        applied = []
        for index, anchor in pending.items():
            previous = times[index - 1] if index else -1
            following = times[index + 1] if index + 1 < len(times) else duration
            if previous < anchor < following:
                times[index] = anchor
                applied.append(index)
        if not applied:
            break
        for index in applied:
            pending.pop(index)

    # Only phase-second boundaries change. Interactions retain cue fractions.
    for item in items:
        for field in ('start', 'end'):
            item[field] = times[index_by_time[item[field]]]
    extend_pose_holds(phase, old, duration)


def _graphic_cues(phase, code_targets):
    """Measure a few distinct graphic beats at natural breaks in the narration."""
    text = phase['voiceover']
    cues = {}
    for action in phase['actions']:
        cue = action.get('cue')
        if action.get('target') not in code_targets or not cue or cue not in text:
            continue
        offset = text.index(cue)
        before = text[:offset].rstrip()
        if before and before[-1] in '.;:!?…':
            cues.setdefault(offset, cue)
    return [cues[offset] for offset in sorted(cues)[:4]]


def prepare_narration(script, output, cache, on_progress=None, *, sync_graphics=False):
    from character_speech import SMILE_TAIL
    from token_usage import phase_usage, usage_stage
    from script_analysis import authored_phase_seconds, reading_seconds, separate_voiceover_requirements
    # Older saved screenplays can still contain a document instruction footer.
    # Clean the text before the TTS cache key and the measured timeline are built.
    separate_voiceover_requirements(script, repair_timing=True)
    phases = script['phases']
    voices = character_voices(script)
    if sync_graphics:
        from scene_design import phase_layers
        categories = {asset['id']: asset['category'] for asset in script['assets']}
    for index, phase in enumerate(phases):
        if not phase.get('voiceover'):
            continue
        if on_progress:
            on_progress('narration', index, len(phases))
        events = phase.get('illustration_events', [])
        cues = [event['cue'] for event in events if event['operation'] != 'hide']
        if sync_graphics:
            targets = {aid for layer in phase_layers(script, phase) if layer['render_mode'] == 'code'
                       for aid in layer['asset_ids'] if categories[aid] != 'character'}
            cues.extend(_graphic_cues(phase, targets))
        with usage_stage('narration'), phase_usage(phase['id']):
            voice = phase_voice(phase, voices)
            turns = dialogue_turns(phase['voiceover'], voices, voice)
            audio, saved = (synthesize_at_cues(phase['voiceover'], cues, cache, voice=voice, turns=turns)
                            if cues or turns else synthesize(phase['voiceover'], cache, voice=voice))
        smile_tail = SMILE_TAIL if any(cue.get('speech') == 'narration_then_smile'
                                       for cue in phase.get('character_media', [])) else 0
        duration = math.ceil(max(saved['duration'] + smile_tail, reading_seconds(phase),
                                 authored_phase_seconds(phase)) * 30) / 30
        if duration > 120:
            raise ValueError(f"Cảnh {index + 1} cần hơn 120 giây cho lời đọc hoặc chú giải. "
                             "Hãy chia thành các cảnh ngắn hơn.")
        directory = output / 'assets' / 'audio'
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / audio.name
        shutil.copy2(audio, target)
        metadata = target.with_suffix('.json')
        metadata.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
        retime_visuals(phase, duration, saved.get('cue_times', {}), saved.get('alignment'))
        for event in events:
            if event['operation'] == 'hide':
                event['time'] = event.get('fraction', 0) * duration
            else:
                event['time'] = saved['cue_times'][event['cue']]
        events.sort(key=lambda event: event['time'])
        phase['duration'] = duration
        phase['audio'] = {'src': target.relative_to(output).as_posix(), 'duration': saved['duration'],
                          'alignment': metadata.relative_to(output).as_posix(), 'sha256': saved['sha256']}
        if on_progress:
            on_progress('narration', index + 1, len(phases))
    script['total_duration'] = math.fsum(p['duration'] for p in phases)
    if script['total_duration'] > 1800:
        raise ValueError('Tổng thời lượng vượt quá giới hạn 30 phút.')
