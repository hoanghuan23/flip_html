"""Place the existing VieNeu takes on the metro timeline and mux without re-encoding video."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import wave


def run(args):
    return subprocess.run(args, check=True, capture_output=True, text=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path('previews/f2cba6e77cdc446faf7ac79aae73f56e'))
    parser.add_argument('--video', type=Path, default=Path('previews/metro-18-tuyen-sharp.mp4'))
    parser.add_argument('--output', type=Path, default=Path('previews/metro-18-tuyen-co-voice.mp4'))
    args = parser.parse_args()
    directory = args.project / 'assets/audio'
    script = json.loads((args.project / 'kich_ban.json').read_text())
    sources = json.loads((directory / 'narration-sources.json').read_text())
    if len(sources) != len(script['phases']):
        raise ValueError('Missing narration takes.')
    probe = json.loads(run(['ffprobe','-v','error','-show_entries','format=duration','-of','json',str(args.video)]).stdout)
    total = float(probe['format']['duration'])
    command = ['ffmpeg','-v','error','-y']
    filters, stages, cursor = [], [], 0.0
    for index, (phase, source) in enumerate(zip(script['phases'], sources)):
        if source['phase'] != phase['id'] or source['text'] != phase['voiceover']:
            raise ValueError('Narration does not match the screenplay.')
        duration = phase['duration'] if index < len(sources)-1 else total-cursor
        lead = .35 if index != 1 else .25
        if source['duration'] + lead + .15 > duration:
            raise ValueError(f'Phase {phase["id"]} needs more time; speech must not be cut.')
        command += ['-i',str(directory / source['file'])]
        filters.append(f'[{index}:a]aresample=48000,aformat=channel_layouts=mono,adelay={round(lead*1000)},apad,atrim=duration={duration:.9f},asetpts=PTS-STARTPTS[p{index}]')
        stages.append({'id':phase['id'],'start':cursor,'duration':duration,'speech_start':cursor+lead,
                       'speech_end':cursor+lead+source['duration'],'raw_duration':source['duration'],
                       'text':source['text'],'voice':source['voice'],'provider':source['provider']})
        cursor += duration
    filters.append(''.join(f'[p{i}]' for i in range(len(sources)))+f'concat=n={len(sources)}:v=0:a=1[mix]')
    with tempfile.TemporaryDirectory(prefix='metro-narration-') as temporary:
        raw = Path(temporary)/'assembled.wav'
        run(command+['-filter_complex',';'.join(filters),'-map','[mix]','-c:a','pcm_s16le',str(raw)])
        measurement = run(['ffmpeg','-hide_banner','-i',str(raw),'-af','loudnorm=I=-16:TP=-1.5:LRA=7:print_format=json','-f','null','-']).stderr
        measured, _ = json.JSONDecoder().raw_decode(measurement[measurement.rfind('{'):])
        normalizer = ('loudnorm=I=-16:TP=-1.5:LRA=7:linear=true:'
                      f'measured_I={measured["input_i"]}:measured_TP={measured["input_tp"]}:'
                      f'measured_LRA={measured["input_lra"]}:measured_thresh={measured["input_thresh"]}:'
                      f'offset={measured["target_offset"]}')
        narration = directory/'narration.wav'
        run(['ffmpeg','-v','error','-y','-i',str(raw),'-af',normalizer,'-ar','48000','-ac','1','-c:a','pcm_s16le',str(narration)])
    for phase, stage in zip(script['phases'], stages):
        name = f'phase-{phase["id"]}.wav'
        path = directory/name
        run(['ffmpeg','-v','error','-y','-i',str(narration),'-ss',f'{stage["start"]:.9f}',
             '-t',f'{stage["duration"]:.9f}','-c:a','pcm_s16le',str(path)])
        with wave.open(str(path)) as audio:
            duration = audio.getnframes()/audio.getframerate()
        metadata = {'duration':duration,'alignment':None,'voice':'Ngọc Huyền','provider':'vieneu',
                    'version':'3.9.0','sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                    'lead_in':stage['speech_start']-stage['start'],'raw_duration':stage['raw_duration']}
        path.with_suffix('.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
        phase['audio'] = {'src':'assets/audio/'+name,'duration':duration,
                          'alignment':'assets/audio/'+path.with_suffix('.json').name,'sha256':metadata['sha256']}
    # Keep the original visual timeline and original voiceover text intact.
    (args.project/'kich_ban.json').write_text(json.dumps(script,ensure_ascii=False,indent=2)+'\n')
    (directory/'narration-timeline.json').write_text(json.dumps({'duration':total,'stages':stages,'normalization':{'target_lufs':-16,'true_peak_db':-1.5,'measurement':measured}},ensure_ascii=False,indent=2)+'\n')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    pending = args.output.with_name(args.output.stem+'.pending.mp4')
    try:
        run(['ffmpeg','-v','error','-y','-i',str(args.video),'-i',str(narration),'-map','0:v:0','-map','1:a:0',
             '-c:v','copy','-c:a','aac','-b:a','192k','-ar','48000','-t',f'{total:.9f}',
             '-metadata:s:a:0','language=vie','-metadata:s:a:0','title=Thuyết minh tiếng Việt — Ngọc Huyền',
             '-disposition:a:0','default','-movflags','+faststart',str(pending)])
        pending.replace(args.output)
    finally:
        pending.unlink(missing_ok=True)
    print(json.dumps({'video':str(args.output),'duration':total,'stages':stages},ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
