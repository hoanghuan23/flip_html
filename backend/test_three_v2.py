"""Procedural planning, immutable models, measured highlights, edits and exports."""
import copy
import hashlib
import json
import tempfile
import unittest
import uuid
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import plant_kurzge as planner
import three_motion as three
from three_v2_schema import Assembly, Screenplay, validate_script
from render_style import load_render_context, script_planning_rules
from backend.output_paths import resolve_output
from backend.graphics import completed_snapshot
from backend.narration import prepare_narration
from backend.phase_edits import PhaseEditManager, OpenEdit, EditMessage, EditRevision, read_json, write_json
from backend.phase_edit_worker import execute
from render_hyperframes import collect_scenes, prepare_project
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.test_three_motion import checked


def sample_script(narrated=False):
    assembly={'name':'Quạt minh họa','materials':{'steel':{'color':'#7c939c'},'paint':{'color':'#167d85'}},
        'parts':[
            {'id':'base','label':'Chân đế','meshes':[{'geometry':{'type':'box','size':[3,.3,2]},'material':'paint','position':[0,-1.5,0]}]},
            {'id':'housing','label':'Vỏ động cơ','section':True,'explode':[0,2,0],
             'meshes':[{'geometry':{'type':'annular_sector','inner':.5,'outer':.7,'depth':1},'material':'paint'}]},
            {'id':'rotor','label':'Trục quay','motion':{'kind':'rotation','speed':1.5},
             'meshes':[{'geometry':{'type':'cylinder','radius':.15,'length':2},'material':'steel','rotation':[1.5707963267948966,0,0]}]},
            {'id':'blades','label':'Cánh quạt','parent':'rotor','position':[0,0,1],
             'meshes':[{'geometry':{'type':'box','size':[1,.32,.12]},'material':'steel','position':[.75,0,0],
                        'repeat':{'count':4,'rotation':[0,0,1.5707963267948966]}}]},
        ]}
    actions=[{'type':'operate','target':'ASSEMBLY','start':0,'end':4,'from':0,'to':4,'easing':'linear'},
             {'type':'highlight','target':'blades','start':1,'end':2.5,'from':1,'to':1,'label':'Cánh quạt'},
             {'type':'section','target':'housing','start':0,'end':1,'from':0,'to':.5},
             {'type':'explode','target':'housing','start':2.5,'end':3,'from':0,'to':1},
             {'type':'explode','target':'housing','start':3,'end':4,'from':1,'to':0}]
    if narrated:actions[1]['cue']='Cánh quạt'
    raw={'schema_version':'three-motion-v2','title':'Khám phá quạt','total_duration':4,'assembly':assembly,
         'assets':[{'name':'Quạt minh họa'}], 'phases':[{'id':1,'name':'Vận hành','description':'Xem cánh quạt quay và phát sáng vàng.',
         'narration':'Quan sát quạt','voiceover':'Cánh quạt quay cùng trục.' if narrated else '',
         'duration':4,'actions':actions,'annotations':[]}]}
    return Screenplay.model_validate(raw).model_dump(by_alias=True,exclude_none=True)


class V2SchemaTests(unittest.TestCase):
    def test_generic_subject_is_valid_and_not_forced_to_train(self):
        script=sample_script();self.assertEqual(validate_script(script),[])
        self.assertEqual(planner.validate_generated(script),[])
        rules=script_planning_rules(load_render_context('3d-technical-animation'))
        self.assertIn('THREE-MOTION V2 CONTRACT',rules)
        self.assertNotIn('CRANKSHAFT',rules)
        self.assertIn('WHITE STUDIO',rules)

    def test_invalid_hierarchy_motion_geometry_and_resources_rejected(self):
        cases=[lambda s:s['assembly']['parts'][0].update(parent='blades'),
               lambda s:s['assembly']['parts'][2]['motion'].update(driver='rotor'),
               lambda s:s['assembly']['parts'][2]['motion'].update(driver='base'),
               lambda s:s['assembly']['parts'][0]['meshes'][0]['geometry'].update(size=[-1,2,3]),
               lambda s:s['assembly']['parts'][0]['meshes'][0].update(material='missing'),
               lambda s:s['assembly']['parts'][2]['motion'].update(axis=[0,0,0]),
               lambda s:s['assembly']['parts'][3]['meshes'][0]['repeat'].update(count=100000),
               lambda s:s['phases'][0]['actions'][0].update(target='missing'),
               lambda s:s['phases'][0]['actions'][2].update(target='rotor')]
        # Make an actual hierarchy cycle for the first case.
        for i,change in enumerate(cases):
            with self.subTest(i=i):
                s=sample_script()
                if i==0:s['assembly']['parts'][2]['parent']='base'
                change(s);self.assertTrue(validate_script(s))

    def test_planner_researches_preserves_detailed_speech_and_repairs_model(self):
        speech='Cánh quạt quay cùng trục.'
        text='Cảnh 1: Vận hành\nHoạt ảnh: Cánh quạt quay, phát sáng vàng.\nAudio: '+speech
        valid=sample_script(True);bad=copy.deepcopy(valid);bad['assembly']['parts'][2]['motion']['driver']='ghost'
        with patch.object(planner,'validate_input',return_value={'valid':True,'input_type':'detailed_script'}), \
             patch.object(planner,'research_topic',return_value={'status':'unverified','sources':[],'summary':'Nguyên lý quạt.'}) as research, \
             patch.object(planner,'request_text',side_effect=[json.dumps(bad),json.dumps(valid)]) as request:
            s=planner.generate_script(text,prompt_suffix=script_planning_rules(load_render_context('3d-technical-animation')))
        self.assertEqual(s['phases'][0]['voiceover'],speech);self.assertEqual(s['assembly']['name'],'Quạt minh họa')
        self.assertEqual(request.call_count,2);research.assert_called_once();self.assertTrue(s['warnings'])
        self.assertEqual(validate_script(s),[])

    def test_planner_keeps_visual_script_silent_without_research(self):
        with patch.object(planner,'validate_input',return_value={'valid':True,'input_type':'visual_script'}), \
             patch.object(planner,'research_topic') as research, \
             patch.object(planner,'request_text',return_value=json.dumps(sample_script())) as request:
            script=planner.generate_script('Cánh quạt quay, không có audio.',
                prompt_suffix=script_planning_rules(load_render_context('3d-technical-animation')))
        research.assert_not_called()
        self.assertIn('this video has no audio',request.call_args.args[0])
        self.assertEqual(script['input_type'],'visual_script')
        self.assertEqual(script['phases'][0]['voiceover'],'')
        self.assertEqual(validate_script(script),[])

    def test_missing_material_errors_identify_every_mesh_and_declared_id(self):
        script=sample_script()
        script['assembly']['parts'][0]['id']='mainShaft'
        script['assembly']['parts'][0]['meshes'][0]['material']='Steel'
        script['assembly']['parts'][2]['meshes'][0]['material']='copper'
        errors='; '.join(validate_script(script))
        self.assertIn("assembly.parts[0] (mainShaft).meshes[0].material='Steel'",errors)
        self.assertIn("assembly.parts[2] (rotor).meshes[0].material='copper'",errors)
        self.assertIn('assembly.materials: steel, paint',errors)

    def test_planner_repairs_materials_using_previous_complete_candidate(self):
        bad=sample_script(True)
        bad['assembly']['parts'][0]['id']='mainShaft'
        bad['assembly']['parts'][0]['meshes'][0]['material']='Steel'
        bad['assembly']['parts'][2]['meshes'][0]['material']='copper'
        def respond(prompt):
            if 'PREVIOUS CANDIDATE:' not in prompt:
                return json.dumps(bad)
            candidate,diagnostic=prompt.split('PREVIOUS CANDIDATE:\n',1)[1].split('\nVALIDATION ERROR:\n')
            repaired=json.loads(candidate)
            self.assertEqual(repaired['assembly'],json.loads(json.dumps(bad['assembly'])))
            self.assertIn("(mainShaft).meshes[0].material='Steel'",diagnostic)
            self.assertIn("(rotor).meshes[0].material='copper'",diagnostic)
            self.assertIn('assembly.materials: steel, paint',diagnostic)
            repaired['assembly']['parts'][0]['meshes'][0]['material']='steel'
            repaired['assembly']['materials']['copper']={'color':'#b87333'}
            return json.dumps(repaired)
        with patch.object(planner,'validate_input',return_value={'valid':True,'input_type':'topic'}), \
             patch.object(planner,'research_topic',return_value={'status':'unverified','sources':[],'summary':''}), \
             patch.object(planner,'request_text',side_effect=respond) as request:
            script=planner.generate_script('cấu tạo của máy phát điện',
                prompt_suffix=script_planning_rules(load_render_context('3d-technical-animation')))
        self.assertEqual(request.call_count,2)
        self.assertEqual(validate_script(script),[])
        self.assertEqual(script['assembly']['parts'][0]['meshes'][0]['material'],'steel')
        self.assertEqual(script['assembly']['materials']['copper']['color'],'#b87333')

    def test_failed_material_repair_reports_only_actionable_error_and_attempt_count(self):
        bad=sample_script();bad['assembly']['parts'][0]['meshes'][0]['material']='missing'
        with patch.object(planner,'validate_input',return_value={'valid':True,'input_type':'topic'}), \
             patch.object(planner,'research_topic',return_value={'status':'unverified','sources':[],'summary':''}), \
             patch.object(planner,'request_text',return_value=json.dumps(bad)) as request:
            with self.assertRaises(ValueError) as caught:
                planner.generate_script('cấu tạo của máy phát điện',retries=1,
                    prompt_suffix=script_planning_rules(load_render_context('3d-technical-animation')))
        message=str(caught.exception)
        self.assertEqual(request.call_count,2)
        self.assertIn('sau 2 lần',message)
        self.assertIn("material='missing'",message)
        self.assertNotIn('PREVIOUS CANDIDATE',message)
        self.assertNotIn('REPAIR THE COMPLETE JSON',message)
        self.assertNotIn('errors.pydantic.dev',message)

    def test_audio_cues_are_pinned_for_v2(self):
        script=sample_script(True)
        def synthesize(text,cache):
            cache.mkdir(parents=True,exist_ok=True);p=cache/(hashlib.sha256(text.encode()).hexdigest()+'.wav')
            with wave.open(str(p),'wb') as f:
                f.setparams((1,2,8000,0,'NONE','not compressed'));f.writeframes(b'\0\0'*16000)
            return p,{'duration':2,'alignment':None}
        with tempfile.TemporaryDirectory() as directory,patch('backend.narration.synthesize',side_effect=synthesize), \
             patch('backend.narration.tts_config',return_value={'voice':'fixture'}):
            output=Path(directory)/'out';prepare_narration(script,output,Path(directory)/'cache')
            p=script['phases'][0];self.assertEqual(p['actions'][1]['start'],p['cue_times']['Cánh quạt'])
            self.assertEqual(validate_script(script),[])

    def test_repeated_sentence_highlights_follow_measured_audio_offsets(self):
        from three_highlights import ensure_highlights
        from three_cues import cue_key
        script=sample_script();phase=script['phases'][0]
        phase['voiceover']='Cánh quạt quay. Cánh quạt quay. Cánh quạt quay.'
        phase['actions']=[phase['actions'][0]];ensure_highlights(script)
        def synthesize(text,cache):
            cache.mkdir(parents=True,exist_ok=True);p=cache/(hashlib.sha256(text.encode()).hexdigest()+'.wav')
            with wave.open(str(p),'wb') as f:
                f.setparams((1,2,8000,0,'NONE','not compressed'));f.writeframes(b'\0\0'*16000)
            return p,{'duration':2,'alignment':None}
        with tempfile.TemporaryDirectory() as directory,patch('backend.narration.synthesize',side_effect=synthesize), \
             patch('backend.narration.tts_config',return_value={'voice':'fixture'}):
            prepare_narration(script,Path(directory)/'out',Path(directory)/'cache')
        hits=[a for a in phase['actions'] if a['type']=='highlight']
        self.assertEqual([a['start'] for a in hits],[0,2,4])
        self.assertTrue(all(phase['cue_times'][cue_key(a)]==a['start'] for a in hits))
        self.assertEqual(validate_script(script),[])

    def test_missing_repeated_mentions_get_exact_distinct_highlights(self):
        from three_highlights import ensure_highlights
        s=sample_script();p=s['phases'][0]
        p['voiceover']='Cánh quạt quay chậm. Cánh quạt nhận chuyển động từ trục quay.'
        p['actions']=[p['actions'][0]]
        ensure_highlights(s)
        hits=[a for a in p['actions'] if a['type']=='highlight' and a['target']=='blades']
        self.assertEqual(len(hits),2)
        self.assertTrue(all(p['voiceover'].count(a['cue'])==1 for a in hits))
        self.assertEqual(validate_script(s),[])

    def test_repeated_identical_sentences_keep_cues_at_the_spoken_name(self):
        from three_highlights import ensure_highlights
        s=sample_script();p=s['phases'][0];p['voiceover']='Cánh quạt quay. Cánh quạt quay. Cánh quạt quay.'
        p['actions']=[p['actions'][0]];ensure_highlights(s)
        hits=[a for a in p['actions'] if a['type']=='highlight' and a['target']=='blades']
        self.assertEqual(len(hits),3)
        for a,start in zip(hits,[0,16,32]):
            self.assertEqual(p['voiceover'].index(a['cue'])+a['cue_offset'],start)
        self.assertEqual(validate_script(s),[])

    def test_research_repairs_malformed_json_without_claiming_web_access(self):
        valid={'sufficient':True,'reason':'','summary':'Rotor quay trong stator.','status':'unverified','sources':[]}
        with patch.object(planner,'request_text',side_effect=['không phải JSON',json.dumps(valid)]) as request:
            result=planner.research_topic('Máy phát điện',retries=2)
        self.assertEqual(result['status'],'unverified')
        self.assertEqual(request.call_count,2)
        self.assertIn('REPAIR RESEARCH JSON ONLY',request.call_args.args[0])

    def test_structured_research_is_preserved_without_extra_requests(self):
        raw={'sufficient':True,'reason':'','summary':{'rotor':'quay','stator':'đứng yên'},'status':'unverified','sources':[]}
        with patch.object(planner,'request_text',return_value=json.dumps(raw)) as request:
            result=planner.research_topic('Máy phát điện',retries=2,structured_summary=True)
        self.assertEqual(json.loads(result['summary']),raw['summary'])
        request.assert_called_once()


class V2PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.storage=Path(self.temp.name);self.output=resolve_output(self.storage/'previews', 'a'*32)
        self.context=load_render_context('3d-technical-animation')
        # Real procedural compiler and bundle; only Chrome is stubbed in these unit integration tests.
        self.check=patch.object(three,'check_page',side_effect=checked).start();self.addCleanup(patch.stopall)
        self.script=sample_script()
        revision=three.build_preview(self.script,self.output,None,style_context=self.context)
        config={'projectId':'procedural','scriptId':'b'*32,'categoryId':'all_styles','styleId':'3d-technical-animation'}
        self.snapshot=completed_snapshot(self.storage,{'id':self.output.name,'config':config},revision)

    def test_real_model_snapshot_and_export(self):
        self.assertEqual(self.snapshot['renderer'],'three-motion-v2')
        catalog=three.load_assets(self.output);self.assertEqual(set(catalog['parts']),{'base','housing','rotor','blades'})
        self.assertEqual((self.output/catalog['file']).read_bytes()[:4],b'glTF')
        self.assertIn('three-motion-v2',(self.output/'index.html').read_text())
        scenes=collect_scenes([self.output]);self.assertEqual(scenes[0].kind,'three')
        prepare_project(scenes,self.storage/'export',30)
        self.assertIn('motion-rendered',(self.storage/'export/compositions/scene-001.html').read_text())
        context=read_json(self.output/'render_config.json');script=read_json(self.output/'kich_ban.json')
        for name in ['assembly.json',catalog['file'],'phase_1.plan.json']:
            file=self.output/name;original=file.read_bytes();file.write_bytes(b'{}')
            with self.assertRaises((ValueError,KeyError)):
                three.validate_published(self.output,script,self.snapshot['revision'],context)
            file.write_bytes(original)

    def test_edit_and_undo_use_same_geometry(self):
        with patch.object(PhaseEditManager,'run'):
            manager=PhaseEditManager(self.storage);self.addCleanup(manager.close)
            write_json(self.storage/'exports'/('c'*32)/'job.json',{'snapshotId':self.snapshot['id'],'status':'succeeded'})
            session=manager.open(OpenEdit(projectId='procedural',snapshotId=self.snapshot['id']))
            directory=manager.root/session['id']
            manager.submit(session['id'],'1',EditMessage(revision=0,requestId=uuid.uuid4().hex,text='Quay camera quanh quạt.'))
            response={'intent':'edit','message':'Đã đổi góc nhìn.','camera':{'target':'ASSEMBLY','mode':'orbit','position':[1.8,1.2,2.2],'space':'relative','orbit_degrees':25}}
            execute(directory,Mock(),request=Mock(return_value=json.dumps(response)))
            operation=manager.read(session['id'])['operation'];result=read_json(directory/'operations'/operation['id']/'result.json')
            accepted=manager.accept_result(session['id'],operation,result)
            revised=resolve_output(self.storage/'previews', accepted['snapshot']['id'])
            self.assertEqual(three.load_assets(self.output),three.load_assets(revised))
            self.assertEqual(read_json(self.output/'assembly.json'),read_json(revised/'assembly.json'))
            manager.submit(session['id'],'1',EditRevision(revision=1,requestId=uuid.uuid4().hex),undo=True)
            execute(directory,Mock(),request=Mock(side_effect=AssertionError('Undo must not call AI')))
            operation=manager.read(session['id'])['operation'];result=read_json(directory/'operations'/operation['id']/'result.json')
            undone=resolve_output(self.storage/'previews', result['snapshot']['id'])
            self.assertEqual(read_json(undone/'phase_1.plan.json'),read_json(self.output/'phase_1.plan.json'))

    def test_api_serves_new_renderer_and_pinned_model(self):
        with TestClient(create_app(self.storage)) as client:
            base='/api/previews/'+self.snapshot['id']
            response=client.get(base)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()['renderer'],'three-motion-v2')
            self.assertEqual(client.get(base+'/index.html').status_code,200)
            model=three.load_assets(self.output)['file']
            self.assertEqual(client.get(base+'/'+model).content[:4],b'glTF')


class V2BrowserTests(unittest.TestCase):
    def test_real_webgl_motion_cutaway_glow_and_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory);script=sample_script();context=load_render_context('3d-technical-animation')
            revision=three.build_preview(script,output,None,style_context=context)
            report=read_json(output/'phase_1.check.json');self.assertTrue(report['passed'])
            states=[s['state'] for s in report['samples']]
            bright=[s['materialState']['blades'] for s in report['samples'] if 'blades' in s['state']['highlights']]
            self.assertTrue(any(m['color']=='#ffcd00' and m['emissiveIntensity']>=.9 for m in bright))
            self.assertEqual(report['samples'][-1]['materialState']['blades']['emissiveIntensity'],0)
            self.assertTrue(any('blades' in s['highlights'] for s in states))
            self.assertNotIn('blades',states[-1]['highlights'])
            self.assertEqual(states[-1]['explosion']['housing'],0)
            self.assertEqual(states[0]['parts']['base'],states[-1]['parts']['base'])
            self.assertNotEqual(states[0]['parts']['rotor']['quaternion'],states[-1]['parts']['rotor']['quaternion'])
            self.assertTrue(all(s['environment']=='white-studio-v1' for s in states))
            three.validate_published(output,read_json(output/'kich_ban.json'),revision,read_json(output/'render_config.json'))

    def test_opaque_cover_is_temporarily_revealed_for_a_spoken_part(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory);script=sample_script()
            script['assembly']['parts'].append({'id':'guard','label':'Lớp vỏ chắn',
                'meshes':[{'geometry':{'type':'box','size':[4,4,.1]},'material':'paint','position':[0,0,2]}]})
            script['phases'][0]['camera']={'target':'ASSEMBLY','position':[0,0,8],'space':'absolute'}
            three.build_preview(script,output,None,style_context=load_render_context('3d-technical-animation'))
            samples=read_json(output/'phase_1.check.json')['samples']
            active=[s for s in samples if 'blades' in s['state']['highlights']]
            self.assertTrue(any('guard' in s['state']['revealed'] and s['materialState']['guard']['opacity']<=.1 for s in active))
            self.assertEqual(samples[-1]['materialState']['guard']['opacity'],1)


if __name__=='__main__':unittest.main()
