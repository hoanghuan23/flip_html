"""VieNeu tests ported from main without the removed graphics renderers."""
import copy
import io
from importlib.metadata import PackageNotFoundError
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import wave

from backend.narration import (character_voices, dialogue_turns, get_tts, phase_voice, prepare_narration, probe_audio,
                               retime_visuals, synthesize, tts_config)
from backend.test_scripts import screenplay
from generate_audio import generate_audio, main


class NarrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        buffer = io.BytesIO()
        with wave.open(buffer, 'wb') as output:
            output.setparams((1, 2, 1000, 0, 'NONE', 'not compressed'))
            output.writeframes(b'\x00\x00' * 1710)
        cls.wav = buffer.getvalue()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        get_tts.cache_clear()
        self.addCleanup(get_tts.cache_clear)
        settings = patch.dict('os.environ', {'VIENEU_VOICE': ''})
        settings.start()
        self.addCleanup(settings.stop)
        version = patch('backend.narration.version', return_value='3.8.5')
        version.start()
        self.addCleanup(version.stop)

    def engine(self):
        tts = Mock()
        tts.save.side_effect = lambda audio, path: Path(path).write_bytes(self.wav)
        return patch('backend.narration.get_tts', return_value=tts)

    def test_tts_cache_and_invalid_cache_regeneration(self):
        with self.engine() as factory:
            path, metadata = synthesize('Độ cao 550 km.', self.root)
            synthesize('Độ cao 550 km.', self.root)
            tts = factory.return_value
            tts.infer.assert_called_once_with(text='Độ cao 550 km.', voice='Hải Đăng')
            self.assertEqual(factory.call_count, 1)
            self.assertEqual(path.suffix, '.wav')
            self.assertAlmostEqual(metadata['duration'], 1.71)
            self.assertEqual(metadata['provider'], 'vieneu')
            self.assertIsNone(metadata['alignment'])
            path.write_bytes(b'broken')
            synthesize('Độ cao 550 km.', self.root)
            self.assertEqual(tts.infer.call_count, 2)
            metadata_path = path.with_suffix('.json')
            saved = json.loads(metadata_path.read_text())
            saved['duration'] += 1
            metadata_path.write_text(json.dumps(saved))
            synthesize('Độ cao 550 km.', self.root)
            self.assertEqual(tts.infer.call_count, 3)
            with patch.dict('os.environ', {'VIENEU_VOICE': 'Minh Quân'}):
                other, _ = synthesize('Độ cao 550 km.', self.root)
            self.assertNotEqual(path, other)
            tts.infer.assert_called_with(text='Độ cao 550 km.', voice='Minh Quân')
            with patch('backend.narration.version', return_value='3.8.6'):
                upgraded, _ = synthesize('Độ cao 550 km.', self.root)
            self.assertNotEqual(path, upgraded)

    def test_tts_model_is_loaded_once_and_initialization_errors_are_clear(self):
        module = Mock()
        with patch.dict('sys.modules', {'vieneu': module}):
            self.assertIs(get_tts(), get_tts())
            module.Vieneu.assert_called_once_with()
            get_tts.cache_clear()
            module.Vieneu.side_effect = RuntimeError('model unavailable')
            with self.assertRaisesRegex(ValueError, 'khởi tạo được VieNeu'):
                get_tts()
        with patch('backend.narration.version', side_effect=PackageNotFoundError):
            with self.assertRaisesRegex(ValueError, 'pip install'):
                tts_config()

    def story(self):
        from render_style import load_render_style
        script = screenplay()
        script['character_voices'] = load_render_style('storytelling-cartoon-2d')['preset']['character_voices']
        script['assets'].extend([
            {'id': 'AN', 'category': 'character', 'name': 'An'},
            {'id': 'BINH', 'category': 'character', 'name': 'Bình'},
        ])
        return script

    def test_character_voices_override_default_and_use_separate_audio_caches(self):
        script = self.story()
        phase = script['phases'][0]
        phase.update(voiceover='Xin chào.', speaker='AN')
        other = copy.deepcopy(phase)
        other.update(id=2, speaker='@Bình')
        narrator = copy.deepcopy(phase)
        narrator.update(id=3, speaker='narrator')
        script['phases'].extend([other, narrator])
        output = self.root / 'output'
        with self.engine() as factory, patch.dict('os.environ', {'VIENEU_VOICE': 'Minh Quân'}):
            prepare_narration(script, output, self.root / 'cache')
            self.assertEqual([call.kwargs['voice'] for call in factory.return_value.infer.call_args_list],
                             ['Hải Đăng', 'Ngọc Huyền', 'Minh Quân'])
            prepare_narration(script, output, self.root / 'cache')
            self.assertEqual(factory.return_value.infer.call_count, 3)
        self.assertEqual(len({p['audio']['src'] for p in script['phases']}), 3)
        for p, voice in zip(script['phases'], ('Hải Đăng', 'Ngọc Huyền', 'Minh Quân')):
            metadata = json.loads((output / p['audio']['alignment']).read_text(encoding='utf-8'))
            self.assertEqual(metadata['voice'], voice)

    def test_character_voice_follows_speaking_cue_and_png_speaker(self):
        script = self.story()
        voices = character_voices(script)
        phase = script['phases'][0]
        phase['character_media'] = [{'assetId': 'AN'}, {'assetId': 'BINH', 'speech': 'narration'}]
        self.assertEqual(phase_voice(phase, voices), 'Ngọc Huyền')
        phase['character_media'][0]['speech'] = 'narration'
        self.assertIsNone(phase_voice(phase, voices))
        phase.update(character_media=[], png_speaker='BINH')
        self.assertEqual(phase_voice(phase, voices), 'Ngọc Huyền')

    def test_illustration_cues_keep_the_character_voice(self):
        script = self.story()
        phase = script['phases'][0]
        phase.update(speaker='Bình', voiceover='Xin chào. Nhìn bức ảnh này.',
                     illustration_events=[{'operation': 'show', 'cue': 'Nhìn bức ảnh này.', 'time': 0}])
        output = self.root / 'output'
        with self.engine() as factory:
            prepare_narration(script, output, self.root / 'cache')
        calls = factory.return_value.infer.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual([call.kwargs['voice'] for call in calls], ['Ngọc Huyền', 'Ngọc Huyền'])
        self.assertAlmostEqual(phase['illustration_events'][0]['time'], 1.71)

    def test_dialogue_changes_voice_inside_a_scene_without_speaking_names(self):
        script = self.story()
        phase = script['phases'][0]
        phase.update(voiceover='An: Xin chào.\nBình: Chào cậu!',
                     illustration_events=[{'operation': 'show', 'cue': 'Chào cậu!', 'time': 0}])
        output = self.root / 'output'
        with self.engine() as factory:
            prepare_narration(script, output, self.root / 'cache')
            calls = factory.return_value.infer.call_args_list
            self.assertEqual([(call.kwargs['text'].strip(), call.kwargs['voice']) for call in calls],
                             [('Xin chào.', 'Hải Đăng'), ('Chào cậu!', 'Ngọc Huyền')])
            self.assertEqual(phase['voiceover'], 'An: Xin chào.\nBình: Chào cậu!')
            self.assertAlmostEqual(phase['illustration_events'][0]['time'], 1.71)
            self.assertAlmostEqual(probe_audio(output / phase['audio']['src']), 3.42)
            metadata = json.loads((output / phase['audio']['alignment']).read_text(encoding='utf-8'))
            self.assertEqual([segment['voice'] for segment in metadata['segments']], ['Hải Đăng', 'Ngọc Huyền'])
            original_audio = phase['audio']['src']
            script['character_voices']['Bình'] = 'Minh Quân'
            prepare_narration(script, output, self.root / 'cache')
            self.assertNotEqual(phase['audio']['src'], original_audio)
            factory.return_value.infer.assert_called_with(text='Chào cậu!', voice='Minh Quân')

    def test_inline_dialogue_labels_are_removed_from_speech(self):
        source = 'An: Hello. Binh: Chao!'
        turns = dialogue_turns(source, {'an': 'Voice A', 'binh': 'Voice B'}, None)
        self.assertEqual([(source[start:end].strip(), voice)
                          for start, end, voice in turns], [
                              ('Hello.', 'Voice A'),
                              ('Chao!', 'Voice B'),
                          ])

    def test_story_planner_receives_character_voice_assignment(self):
        from render_style import load_render_style, script_planning_rules
        prompt = script_planning_rules(load_render_style('storytelling-cartoon-2d'))
        self.assertIn('"An": "Hải Đăng"', prompt)
        self.assertIn('"Bình": "Ngọc Huyền"', prompt)
        self.assertIn('phase.speaker', prompt)

    def test_editing_the_speaker_discards_previous_voice_audio(self):
        from backend.animation_edit_worker import Plan, prepare_candidate
        script = self.story()
        phase = script['phases'][0]
        phase.update(voiceover='Xin chào.', speaker='An', audio={'src': 'old.wav'})
        plan = Plan.model_validate({'intent': 'edit', 'message': 'Bình nói câu này.',
                                    'phases': [{'id': 1, 'instruction': 'Đổi người nói sang Bình.',
                                                'fields': {'speaker': 'Bình'}}]})
        candidate, _ = prepare_candidate(script, plan, set(), {})
        self.assertNotIn('audio', candidate['phases'][0])
        self.assertEqual(candidate['phases'][0]['voiceover'], 'Xin chào.')
        self.assertEqual(script['phases'][0]['audio'], {'src': 'old.wav'})

    def test_tts_errors_do_not_publish_broken_audio_or_metadata(self):
        with self.engine() as factory:
            tts = factory.return_value
            tts.infer.side_effect = RuntimeError('internal model error')
            with self.assertRaisesRegex(ValueError, 'VIENEU_VOICE'):
                synthesize('text', self.root)
            tts.infer.side_effect = None
            tts.save.side_effect = lambda audio, path: Path(path).write_bytes(b'broken wav')
            with self.assertRaisesRegex(ValueError, 'ffprobe'):
                synthesize('text', self.root)
            self.assertEqual(list(self.root.iterdir()), [])
            tts.save.side_effect = OSError('disk full')
            with self.assertRaisesRegex(ValueError, 'cache'):
                synthesize('text', self.root)
            self.assertEqual(list(self.root.iterdir()), [])

    def test_measured_audio_updates_timeline_and_preserves_unvoiced_scenes(self):
        script = screenplay()
        phase = script['phases'][0]
        unvoiced = copy.deepcopy(phase)
        unvoiced['id'] = 2
        script['phases'].append(unvoiced)
        phase['voiceover'] = 'Mây bay.'
        phase['actions'][0]['start'] = 2
        phase['actions'][0]['cue'] = 'Mây'
        original = copy.deepcopy(phase)
        progress = Mock()
        output = self.root / 'output'
        with self.engine():
            prepare_narration(script, output, self.root / 'cache', progress)
        self.assertAlmostEqual(phase['duration'], math.ceil(1.71 * 30) / 30)
        self.assertAlmostEqual(phase['actions'][0]['start'], 2 / original['duration'] * phase['duration'])
        self.assertAlmostEqual(phase['actions'][0]['end'], phase['duration'])
        self.assertEqual(script['phases'][1], unvoiced)
        self.assertAlmostEqual(script['total_duration'], phase['duration'] + unvoiced['duration'])
        audio = output / phase['audio']['src']
        self.assertEqual(audio.read_bytes(), self.wav)
        self.assertAlmostEqual(probe_audio(audio), 1.71)
        self.assertIsNone(json.loads((output / phase['audio']['alignment']).read_text())['alignment'])
        self.assertEqual(progress.call_args_list[0].args, ('narration', 0, 2))
        self.assertEqual(progress.call_args_list[-1].args, ('narration', 1, 2))

    def test_saved_screenplay_production_notes_are_removed_before_tts(self):
        script = screenplay()
        phase = script['phases'][0]
        speech = 'Xin chào và hẹn gặp lại!'
        notes = 'Yêu cầu dựng animation\nGiữ camera cố định.'
        contaminated = speech + '\n' + notes
        phase.update(voiceover=contaminated, source={'voiceover': contaminated,
                     'block': 'Cảnh 1\nLời thoại: ' + contaminated, 'animation': 'Xeko vẫy tay.'})
        phase['actions'][0]['cue'] = 'Giữ camera cố định.'
        output = self.root / 'output'
        with self.engine() as factory:
            prepare_narration(script, output, self.root / 'cache')
            factory.return_value.infer.assert_called_once_with(text=speech, voice='Hải Đăng')
            prepare_narration(script, output, self.root / 'cache')
            self.assertEqual(factory.return_value.infer.call_count, 1)
        self.assertEqual(phase['voiceover'], speech)
        self.assertEqual(phase['source']['voiceover'], speech)
        self.assertNotIn(notes, phase['source']['block'])
        self.assertNotIn('cue', phase['actions'][0])
        self.assertEqual(script['production_notes'], notes)

    def test_cartoon_graphic_beat_uses_the_measured_narration_boundary(self):
        script = screenplay()
        script['assets'][0]['render_mode'] = 'code'
        phase = script['phases'][0]
        phase['voiceover'] = 'Nhìn lên trời. Mây đang bay.'
        phase['actions'][0].update(start=2, cue='Mây đang bay')
        output = self.root / 'output'
        with self.engine() as factory:
            prepare_narration(script, output, self.root / 'cache', sync_graphics=True)
        self.assertEqual(factory.return_value.infer.call_count, 2)
        self.assertAlmostEqual(phase['actions'][0]['start'], 1.71)
        self.assertAlmostEqual(probe_audio(output / phase['audio']['src']), 3.42)

    def test_kit_cues_follow_measured_timeline_and_remain_valid_on_retry(self):
        from character_media import validate_cues

        for old_duration in (22, 1):
            with self.subTest(old_duration=old_duration):
                script = screenplay()
                script['assets'][0]['animation_mode'] = 'kit_media'
                phase = script['phases'][0]
                phase['duration'] = old_duration
                phase['voiceover'] = 'Mây bay.'
                phase['actions'][0].update(start=0, end=old_duration)
                phase['character_media'] = [
                    {'assetId': 'CLOUD', 'kind': 'motion', 'description': 'Bay sang phải.',
                     'view': 'side_right', 'start': 0, 'end': old_duration * .75},
                    {'assetId': 'CLOUD', 'kind': 'pose', 'description': 'Dừng lại.',
                     'view': 'front', 'start': old_duration * .75, 'end': old_duration},
                ]
                unvoiced = copy.deepcopy(phase)
                unvoiced.pop('voiceover')
                unvoiced['id'] = 2
                script['phases'].append(copy.deepcopy(unvoiced))
                original = copy.deepcopy(phase['character_media'])
                output = self.root / 'output'
                validate_cues(script)
                with self.engine() as factory:
                    prepare_narration(script, output, self.root / 'cache')
                    validate_cues(script)
                    duration = phase['duration']
                    active_duration = min(old_duration, duration)
                    self.assertAlmostEqual(phase['character_media'][0]['end'], active_duration * .75)
                    self.assertAlmostEqual(phase['character_media'][1]['start'], active_duration * .75)
                    self.assertAlmostEqual(phase['actions'][0]['end'], active_duration)
                    self.assertEqual(phase['character_media'][0]['start'], 0)
                    self.assertEqual(phase['character_media'][1]['end'], duration)
                    for before, after in zip(original, phase['character_media']):
                        self.assertEqual({k: v for k, v in before.items() if k not in ('start', 'end')},
                                         {k: v for k, v in after.items() if k not in ('start', 'end')})
                    synced = copy.deepcopy(script)
                    prepare_narration(script, output, self.root / 'cache')
                    validate_cues(script)
                    self.assertEqual(script, synced)
                    self.assertEqual(script['phases'][1], unvoiced)
                    self.assertLessEqual(factory.return_value.infer.call_count, 1)

    def test_illustration_cues_use_stitched_audio_boundaries(self):
        script = screenplay()
        phase = script['phases'][0]
        phase['voiceover'] = 'Xin chào. Mây bay. Mưa rơi.'
        phase['illustration_events'] = [
            {'operation': 'show', 'cue': 'Mây'},
            {'operation': 'replace', 'cue': 'Mưa'},
            {'operation': 'hide', 'fraction': .1},
        ]
        output = self.root / 'output'
        with self.engine() as factory:
            prepare_narration(script, output, self.root / 'cache')
            texts = [call.kwargs['text'] for call in factory.return_value.infer.call_args_list]
            self.assertEqual(texts, ['Xin chào. ', 'Mây bay. ', 'Mưa rơi.'])
            repeated = copy.deepcopy(script)
            prepare_narration(repeated, output, self.root / 'cache')
            self.assertEqual(repeated['phases'][0]['illustration_events'], phase['illustration_events'])
            self.assertEqual(factory.return_value.infer.call_count, 3)
        events = phase['illustration_events']
        self.assertEqual([event['operation'] for event in events], ['hide', 'show', 'replace'])
        self.assertAlmostEqual(events[0]['time'], phase['duration'] * .1)
        self.assertAlmostEqual(events[1]['time'], 1.71)
        self.assertAlmostEqual(events[2]['time'], 3.42)
        self.assertAlmostEqual(probe_audio(output / phase['audio']['src']), 5.13)

    def test_short_audio_preserves_estimated_annotation_reading_time(self):
        from script_analysis import reading_seconds

        script = screenplay()
        phase = script['phases'][0]
        phase.update(voiceover='Mây bay.', annotations=[{
            'text': 'Mây chuyển động về bên phải và dừng ở mép trên của khung hình.', 'target': 'CLOUD',
        }])
        with self.engine():
            prepare_narration(script, self.root / 'output', self.root / 'cache')
        self.assertAlmostEqual(phase['audio']['duration'], 1.71)
        self.assertAlmostEqual(phase['duration'], math.ceil(reading_seconds(phase) * 30) / 30)
        self.assertLessEqual(phase['actions'][0]['end'], phase['duration'])

    def test_authored_phase_range_and_smile_hold_survive_audio_measurement(self):
        script = screenplay()
        phase = script['phases'][0]
        phase.update(voiceover='Xin chào.', source={'heading': 'Phase 1 – Mở đầu (6–19 giây)'})
        phase['character_media'] = [{'kind': 'pose', 'assetId': script['assets'][0]['id'],
                                     'speech': 'narration_then_smile', 'start': 0,
                                     'end': phase['duration']}]
        with self.engine():
            prepare_narration(script, self.root / 'output', self.root / 'cache')
            self.assertEqual(phase['duration'], 13)
            self.assertEqual(phase['character_media'][0]['end'], 13)
            phase['source']['heading'] = 'Phase 1 – Mở đầu'
            prepare_narration(script, self.root / 'output', self.root / 'cache')
            self.assertGreaterEqual(phase['duration'] - phase['audio']['duration'], .5)

    def test_adjacent_audio_anchors_move_shared_boundaries_on_first_pass(self):
        interactions = [{'assetId': 'CARD', 'start': 0.25, 'end': 0.75, 'owner': 'actor'}]
        phase = {'duration': 5, 'actions': [
            {'start': 2, 'end': 3, 'cue': 'nhấc thẻ'},
            {'start': 3, 'end': 5, 'cue': 'đặt thẻ'},
        ], 'character_media': [
            {'start': 0, 'end': 2, 'kind': 'pose', 'assetId': 'ACTOR'},
            {'start': 2, 'end': 3, 'kind': 'motion', 'assetId': 'ACTOR', 'interactions': interactions},
            {'start': 3, 'end': 5, 'kind': 'pose', 'assetId': 'ACTOR'},
        ]}
        cue_times = {'nhấc thẻ': 3.2, 'đặt thẻ': 4.1}
        retime_visuals(phase, 6, cue_times, None)
        phase['duration'] = 6
        for collection, expected in (
            ('actions', [(3.2, 4.1), (4.1, 5)]),
            ('character_media', [(0, 3.2), (3.2, 4.1), (4.1, 6)]),
        ):
            self.assertEqual([(item['start'], item['end']) for item in phase[collection]], expected)
        self.assertEqual(interactions, [{'assetId': 'CARD', 'start': 0.25, 'end': 0.75, 'owner': 'actor'}])
        synced = copy.deepcopy(phase)
        retime_visuals(phase, 6, cue_times, None)
        self.assertEqual(phase, synced)

    def test_narration_duration_limits(self):
        script = screenplay()
        script['phases'][0]['voiceover'] = 'Mây bay.'
        audio = self.root / 'fixture.wav'
        audio.write_bytes(self.wav)
        metadata = {'duration': 120.01, 'alignment': None, 'sha256': 'test'}
        with patch('backend.narration.synthesize', return_value=(audio, metadata)):
            with self.assertRaisesRegex(ValueError, '120 giây'):
                prepare_narration(copy.deepcopy(script), self.root / 'output', self.root / 'cache')
            metadata['duration'] = 120
            script['phases'] = [copy.deepcopy(script['phases'][0]) for _ in range(16)]
            with self.assertRaisesRegex(ValueError, '30 phút'):
                prepare_narration(script, self.root / 'output', self.root / 'cache')

    def source_script(self):
        script = screenplay()
        script['phases'][0]['voiceover'] = 'Mây bay.'
        source = self.root / 'source.json'
        source.write_text(json.dumps(script, ensure_ascii=False), encoding='utf-8')
        return source

    def test_cli_generates_wav_and_synced_script_without_calling_text_ai(self):
        source = self.source_script()
        original = source.read_bytes()
        output = self.root / 'output'
        cache = self.root / 'cache'
        with self.engine() as engine, patch('plant_kurzge.request_text') as text_ai, \
                patch('sys.stdout', new_callable=io.StringIO), patch('sys.stderr', new_callable=io.StringIO):
            main(['--input', str(source), '--output', str(output), '--cache', str(cache)])
            main(['--input', str(source), '--output', str(output), '--cache', str(cache), '--overwrite'])
            engine.return_value.infer.assert_called_once()
            text_ai.assert_not_called()
        saved = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
        self.assertAlmostEqual(saved['total_duration'], math.ceil(1.71 * 30) / 30)
        self.assertTrue((output / saved['phases'][0]['audio']['src']).is_file())
        self.assertEqual(source.read_bytes(), original)
        self.assertFalse((output / 'kich_ban.tmp').exists())

    def test_cli_rejects_invalid_or_unvoiced_script_before_loading_model(self):
        source = self.source_script()
        output = self.root / 'output'
        with self.engine() as factory:
            for invalid in ({}, [], {'phases': []}):
                source.write_text(json.dumps(invalid))
                with self.assertRaisesRegex(ValueError, 'không hợp lệ'):
                    generate_audio(source, output, self.root / 'cache')
            for voiceover in (None, '', '   '):
                script = screenplay()
                script['phases'][0]['voiceover'] = voiceover
                source.write_text(json.dumps(script))
                with self.assertRaisesRegex(ValueError, 'chưa có voiceover'):
                    generate_audio(source, output, self.root / 'cache')
            factory.assert_not_called()
        self.assertFalse(output.exists())

    def test_cli_preserves_source_and_existing_output(self):
        source = self.source_script().rename(self.root / 'kich_ban.json')
        original = source.read_bytes()
        output = self.root / 'output'
        output.mkdir()
        existing = output / 'kich_ban.json'
        existing.write_text('existing result')
        with self.engine() as factory:
            for overwrite in (False, True):
                with self.assertRaisesRegex(ValueError, 'giữ nguyên'):
                    generate_audio(source, self.root, self.root / 'cache', overwrite=overwrite)
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                generate_audio(source, output, self.root / 'cache')
            factory.assert_not_called()
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(existing.read_text(), 'existing result')

    def test_cli_does_not_publish_script_when_tts_fails(self):
        source = self.source_script()
        output = self.root / 'output'
        with self.engine() as factory:
            factory.return_value.infer.side_effect = RuntimeError('model failed')
            with self.assertRaisesRegex(ValueError, 'VIENEU_VOICE'):
                generate_audio(source, output, self.root / 'cache')
        self.assertFalse((output / 'kich_ban.json').exists())


if __name__ == '__main__':
    unittest.main()
