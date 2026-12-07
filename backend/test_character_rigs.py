"""Cutout generation, calibration, immutable assets and deterministic real rigs."""
import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageOps, ImageChops

from character_rigs import (PARTS, VERSION, CharacterRigLibrary, assemble, load_rigs,
                            rig_fingerprint, validate_rig, alpha_fitted_size,
                            motion_capabilities, part_groups, layer_specs, rig_image_count, preserve_visible_art)
from character_rigs import foot_overlap_alpha, annotation_key, anchor_prompt, PART_HINT
from character_rigs import align_joints_to_alpha
from image_asset_generator import ImageServiceError
from backend.test_scripts import screenplay
from png_assets import normalize_assets, PNGAssetLibrary, embedded_assets
from render_style import load_render_context
import motion_canvas_motion as mc

JOINTS = {'pelvis':[384,525], 'waist':[384,475], 'neck':[384,260], 'crown':[384,90],
          'shoulder_L':[330,290], 'elbow_L':[310,425], 'wrist_L':[295,550], 'finger_L':[292,595],
          'shoulder_R':[438,290], 'elbow_R':[458,425], 'wrist_R':[473,550], 'finger_R':[476,595],
          'hip_L':[350,545], 'knee_L':[345,715], 'ankle_L':[340,900], 'toe_L':[385,920],
          'hip_R':[418,545], 'knee_R':[423,715], 'ankle_R':[428,900], 'toe_R':[473,920]}


def fixture_rig(output, asset_id='BOY', view='side_right', capabilities=None):
    output = Path(output)
    (output/'assets').mkdir(parents=True,exist_ok=True)
    rig = {'version':1,'assetId':asset_id,'view':view,'canvas':[768,1024],
           'height':845,'groundY':935,'joints':copy.deepcopy(JOINTS),'parts':{}}
    def row(path, aid, role):
        with Image.open(path) as image:
            size = list(image.size)
        return {'id':aid,'assetId':asset_id,'file':str(path.relative_to(output)),
                'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'size':size,
                'display_size':size,'pose':role,'role':role,'transparent':True}
    for name,parent,start,end,z in PARTS:
        path = output/'assets'/(name+'.png')
        image=Image.new('RGBA',(512,512))
        draw=ImageDraw.Draw(image)
        colour='#557386' if name in ('torso','pelvis') or 'arm' in name else '#b8a782'
        if name in ('head','hand_L','hand_R'):
            colour='#d7ad80'
        box=((46,65,466,445) if name=='pelvis' else (136,65,376,445) if name=='head'
             else (106,65,406,445) if name=='torso' else (205,65,307,445))
        draw.rounded_rectangle(box,radius=48,fill=colour,outline='#614c3c',width=6)
        for y in range(135,385,42):
            draw.line((220,y,292,y+5),fill='#91816a',width=2)
        image.save(path)
        rig['parts'][name]={**row(path,asset_id+'@'+view+'--'+name,'rig_part'),
            'parent':parent,'start':start,'end':end,'z':z,'pivot':[256,110],'tip':[256,400]}
    path=output/'assets/master.png'
    path.write_bytes(assemble(rig,output))
    rig['master']=row(path,asset_id+'@'+view+'--master','rig_reference')
    if capabilities is not None:
        groups=part_groups(capabilities);original=rig['parts'];merged={}
        for name,parent,start,end,z in layer_specs(groups):
            selected={**rig,'parts':{m:original[m] for m in groups[name]}}
            image=Image.open(io.BytesIO(assemble(selected,output)))
            path=output/'assets'/('merged-'+name+'.png')
            ImageOps.pad(image,(512,512),color=(0,0,0,0)).save(path)
            local=lambda p:[p[0]/2+64,p[1]/2]
            merged[name]={**row(path,asset_id+'@'+view+'--'+name,'rig_part'),
                          'parent':parent,'start':start,'end':end,'z':z,'members':groups[name],
                          'pivot':local(JOINTS[start]),'tip':local(JOINTS[end])}
        rig.update(version=VERSION,capabilities=capabilities,parts=merged)
    path=output/'assets/preview.png'
    path.write_bytes(assemble(rig,output))
    rig['preview']=row(path,asset_id,'rig_preview')
    rig['preview']['pose']='rig:'+view
    rig['preview']['rig_digest']=rig_fingerprint(rig)
    return rig


def fixture_anchors(fixture, prompt):
    name=next(name for name in fixture['parts'] if 'isolated '+name+' in' in prompt)
    return json.dumps({k:fixture['parts'][name][k] for k in ('pivot','tip')})


class GenerationTests(unittest.TestCase):
    def test_small_joint_annotation_errors_snap_to_paint_but_large_errors_require_remeasurement(self):
        alpha=Image.new('L',(768,1024))
        ImageDraw.Draw(alpha).rectangle((335,257,400,500),fill=255)
        joints={'shoulder_R':[329,254],'elbow_R':[350,413]}
        fitted=align_joints_to_alpha(joints,alpha,976)
        self.assertEqual(fitted['shoulder_R'],[335,257])
        self.assertEqual(fitted['elbow_R'],joints['elbow_R'])
        self.assertEqual(joints['shoulder_R'],[329,254],'Measurements remain immutable for cache reuse')
        with self.assertRaisesRegex(ValueError,'cần đo lại'):
            align_joints_to_alpha({'shoulder_R':[300,254]},alpha,976)

    def test_bad_part_anchors_are_remeasured_on_the_same_png_before_regenerating(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);rig=fixture_rig(root,capabilities=['walk'])
            script=screenplay();asset=script['assets'][0];images=[];measurements=[]
            spec=next(s for s in layer_specs(part_groups(['walk'])) if s[0]=='shin_R')
            class Generator:
                def generate(self,prompt,**kwargs):
                    images.append((prompt,kwargs))
                    return root/rig['parts']['shin_R']['file'],{}
            def request(prompt,**kwargs):
                measurements.append(kwargs['reference_images'])
                if len(measurements)==1:return json.dumps({'pivot':[0,0],'tip':[0,400]})
                return fixture_anchors(rig,prompt)
            library=CharacterRigLibrary(script,root,{},Generator(),request=request)
            folder=root/'work';folder.mkdir();attempts={}
            library.prepare_part(asset,'side_right',rig['master'],root/rig['master']['file'],folder,spec,
                                 attempts,JOINTS,members=['shin_R'])
            self.assertEqual(len(images),1)
            self.assertEqual(len(measurements),2)
            self.assertEqual(measurements[0],measurements[1])
            self.assertIn('NO hip, waistband, upper leg, shoe or torso',images[0][0])
            self.assertIn('Output ONLY the requested body regions',images[0][1]['reference_instructions'])
            self.assertEqual(attempts['shin_R'],1)

    def test_extra_trouser_on_foot_is_limited_without_repainting_the_shoe(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);script=screenplay();asset=script['assets'][0]
            library=CharacterRigLibrary(script,root,{},None)
            image=Image.new('RGBA',(512,512));draw=ImageDraw.Draw(image)
            draw.rectangle((210,48,445,350),fill='#332e29')
            draw.polygon([(88,385),(245,335),(400,337),(409,434),(90,434)],fill='#655748')
            source=root/'foot.png';image.save(source)
            row=library.image_row(source,'CLOUD@side_left--foot_R',asset,'foot_R:side_left','rig_part')
            row.update(parent='shin_R',start='ankle_R',end='toe_R',z=2,members=['foot_R'],pivot=[365,358],tip=[105,395])
            joints={'ankle_R':[420,975],'toe_R':[339,987]}
            before=alpha_fitted_size(image.getchannel('A'),row['pivot'],row['tip'],joints['ankle_R'],joints['toe_R'])
            self.assertGreater(before[1],54*2)
            fixed=library.calibrate_part(row,asset,root,joints,[123,54],[319,954,442,1008])
            with Image.open(root/fixed['file']) as cleaned:
                self.assertEqual(cleaned.size,(512,512))
                self.assertEqual(cleaned.getpixel((200,400)),image.getpixel((200,400)))
                self.assertEqual(cleaned.getpixel((300,100))[3],0)
                self.assertGreater(cleaned.getpixel(tuple(row['pivot']))[3],32)
            self.assertEqual(fixed['pivot'],row['pivot']);self.assertEqual(fixed['tip'],row['tip'])
            self.assertEqual(fixed['calibration_source_sha256'],row['sha256'])
            self.assertEqual(source.read_bytes(),(root/row['file']).read_bytes(),'Original cached paint stays intact')
            with self.assertRaisesRegex(ValueError,'Kích thước ráp'):
                library.calibrate_part(row,asset,root,joints,[30,54],[319,954,442,1008])

    def test_partial_layers_resume_after_failure_without_repeating_successful_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);fixture=fixture_rig(root/'fixture',asset_id='CLOUD',capabilities=['walk'])
            script=screenplay();script['assets'][0]['category']='character';context=load_render_context('lang-que')
            script=normalize_assets(script,context);calls=[];broken=True
            class Generator:
                def generate(self,prompt,**kwargs):
                    if 'canonical identity' in prompt:return root/'fixture'/fixture['master']['file'],{}
                    name=next(n for n in fixture['parts'] if 'ONLY the '+n+' cutout' in prompt);calls.append(name)
                    if broken and name=='foot_R':raise ValueError('invalid PNG')
                    return root/'fixture'/fixture['parts'][name]['file'],{}
            def request(prompt,**kwargs):
                if 'Required joints' in prompt:return json.dumps({'kind':'biped','joints':JOINTS,'groundY':935})
                if 'Compare canonical' in prompt:return json.dumps({'passed':True})
                return fixture_anchors(fixture,prompt)
            output=root/'job'
            with self.assertRaises(ValueError):
                CharacterRigLibrary(script,output,context,Generator(),request=request).prepare(script['assets'][0])
            self.assertEqual(len(list((output/'rig_work').glob('*/*.part.json'))),8)
            broken=False;calls.clear()
            CharacterRigLibrary(script,output,context,Generator(),request=request).prepare(script['assets'][0])
            self.assertEqual(calls,['foot_R'])

    def test_legacy_partial_cache_requires_the_exact_measured_image_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);rig=fixture_rig(root,capabilities=['walk'])
            script=screenplay();asset=script['assets'][0];asset['id']='BOY'
            library=CharacterRigLibrary(script,root,{},None)
            groups=part_groups(['walk']);spec=next(s for s in layer_specs(groups) if s[0]=='foot_R')
            folder=root/'work';folder.mkdir();style=root/rig['master']['file']
            guide,_,_,size,bounds=library.part_guide(rig['master'],JOINTS,spec,folder,groups['foot_R'])
            generated=root/'generated_images';generated.mkdir();source=generated/'previous.png'
            source.write_bytes((root/rig['parts']['foot_R']['file']).read_bytes())
            references=[root/rig['master']['file'],guide,style]
            feedback='\nREPAIR PREVIOUS FAILURE: service failure. '
            prompt=('Generate ONLY the foot_R cutout of the attached canonical character, view side_right. '
                    'regions: ["foot_R"]. '+PART_HINT+feedback+'\nPart generation attempt: 3.')
            source.with_suffix('.json').write_text(json.dumps({'recipe':{'prompt':prompt,'transparent':True,
                'requested_size':[512,512],'reference_sha256':[hashlib.sha256(p.read_bytes()).hexdigest() for p in references]},
                'sha256':hashlib.sha256(source.read_bytes()).hexdigest()}))
            anchors={k:rig['parts']['foot_R'][k] for k in ('pivot','tip')}
            measured=folder/'foot_R.json';record={'key':annotation_key(anchor_prompt('foot_R','ankle_R','toe_R',feedback),[source,guide]),'result':anchors}
            measured.write_text(json.dumps(record))
            part,_=library.cached_part(asset,'side_right',rig['master'],style,folder,spec,groups['foot_R'],JOINTS,guide,size,bounds)
            self.assertIsNotNone(part)
            (folder/'foot_R.part.json').unlink()
            record['key']=annotation_key(anchor_prompt('foot_R','ankle_R','toe_R',feedback,anatomy_hint=False),[source,guide])
            measured.write_text(json.dumps(record))
            part,_=library.cached_part(asset,'side_right',rig['master'],style,folder,spec,groups['foot_R'],JOINTS,guide,size,bounds)
            self.assertIsNotNone(part,'Previous annotation prompts still reuse only their hash-bound PNG')
            (folder/'foot_R.part.json').unlink();record['key']='wrong-image';measured.write_text(json.dumps(record))
            part,_=library.cached_part(asset,'side_right',rig['master'],style,folder,spec,groups['foot_R'],JOINTS,guide,size,bounds)
            self.assertIsNone(part)

    def test_transient_image_service_failure_does_not_spend_a_geometry_repair(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);rig=fixture_rig(root,capabilities=['walk']);script=screenplay();asset=script['assets'][0]
            spec=next(s for s in layer_specs(part_groups(['walk'])) if s[0]=='shin_R');calls=[]
            class Generator:
                def generate(self,prompt,**kwargs):
                    calls.append(prompt)
                    if len(calls)==1:raise ImageServiceError('HTTP 502',status=502,transient=True)
                    return root/rig['parts']['shin_R']['file'],{}
            library=CharacterRigLibrary(script,root,{},Generator(),request=lambda p,**k:fixture_anchors(rig,p))
            folder=root/'work';folder.mkdir();attempts={}
            with patch('character_rigs.time.sleep'):
                library.prepare_part(asset,'side_right',rig['master'],root/rig['master']['file'],folder,spec,attempts,JOINTS,members=['shin_R'])
            self.assertEqual(len(calls),2);self.assertEqual(calls[0],calls[1]);self.assertEqual(attempts['shin_R'],1)

    def test_layers_follow_actions_and_views_instead_of_fixed_fifteen(self):
        script=screenplay();asset=script['assets'][0];asset['category']='character'
        action=script['phases'][0]['actions'][0]
        self.assertEqual(motion_capabilities(script,asset),['walk'])
        self.assertEqual(len(part_groups(['walk'])),9)
        self.assertEqual(part_groups(['walk'])['upper_arm_L'],['upper_arm_L','forearm_L','hand_L'])
        self.assertEqual(len(part_groups(['reach'])),7)
        self.assertEqual(len(part_groups(['walk','bend','sit','reach'])),12)
        self.assertEqual(len(part_groups([])),1)
        action.update(type='morph',motion='articulated',rig_view='front',
                      **{'from':{'pose':'đứng'},'to':{'pose':'cúi người, với tay nhặt đồ'}})
        self.assertEqual(motion_capabilities(script,asset,'front'),['bend','reach'])
        self.assertEqual(motion_capabilities(script,asset,'side_right'),[])
        action['to']={'pose':'unclassified physical pose'}
        self.assertEqual(motion_capabilities(script,asset),['bend','reach','sit','walk'])
        action['motion']='presentation'
        self.assertEqual(motion_capabilities(script,asset),[])

    def test_merged_layers_preserve_rest_art_and_reject_wrong_membership(self):
        with tempfile.TemporaryDirectory() as directory:
            rig=fixture_rig(directory,capabilities=['walk'])
            preserve_visible_art(rig,directory)
            proof=Image.open(io.BytesIO(assemble(rig,directory))).convert('RGBA')
            master=Image.open(Path(directory)/rig['master']['file']).convert('RGBA')
            # Hidden overlaps can affect antialiasing, but must not repaint the
            # canonical face, clothing or silhouette with independent generations.
            diff=ImageChops.difference(proof,master)
            self.assertLessEqual(max(channel[1] for channel in diff.getextrema()),12)
            validate_rig(rig,directory)
            rig['parts']['torso']['members'].remove('head')
            with self.assertRaisesRegex(ValueError,'ảnh gộp'):
                validate_rig(rig,directory)

    def test_fitted_proportions_ignore_rotated_transparent_corners(self):
        alpha=Image.new('L',(512,512))
        ImageDraw.Draw(alpha).line((50,50,450,450),fill=255,width=20)
        width,height=alpha_fitted_size(alpha,[50,50],[450,450],[300,100],[300,400])
        self.assertLess(width,20,'A diagonal thin limb must not become a wide rectangle in validation')
        self.assertGreater(height,280)
    def test_character_rendering_uses_ai_choice_independently_of_style(self):
        script=screenplay()
        script['assets'][0].update(category='character',render_mode='code')
        hybrid=normalize_assets(script,load_render_context('lang-que'))
        self.assertEqual(hybrid['assets'][0]['render_mode'],'code')
        self.assertNotIn('animation_mode',hybrid['assets'][0])
        script['assets'][0]['render_mode']='png'
        native=normalize_assets(script,load_render_context('art-svg'))
        self.assertEqual(native['assets'][0]['render_mode'],'png')
        self.assertEqual(native['assets'][0]['animation_mode'],'rigged_png')
        script['assets'][0]['render_mode']='code'
        script['assets'][0]['animation_mode']='rigged_png'
        native=normalize_assets(script,load_render_context('art-svg'))
        self.assertNotIn('animation_mode',native['assets'][0])
        self.assertEqual(script['assets'][0]['render_mode'],'code')

    def test_generation_uses_style_and_identity_refs_calibrates_final_png_and_reuses(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            fixture=fixture_rig(root/'fixture',asset_id='CLOUD',capabilities=['walk'])
            script=screenplay();script['assets'][0]['category']='character'
            context=load_render_context('lang-que')
            script=normalize_assets(script,context)
            output=root/'job'
            calls=[];vision=[]
            class Generator:
                def generate(self,prompt,**kwargs):
                    calls.append((prompt,kwargs))
                    if 'canonical identity' in prompt:
                        return root/'fixture'/fixture['master']['file'],{}
                    name=next(n for n,*_ in PARTS if 'ONLY the '+n+' cutout' in prompt)
                    return root/'fixture'/fixture['parts'][name]['file'],{}
            def request(prompt,**kwargs):
                vision.append((prompt,kwargs))
                data=base64.b64decode(kwargs['reference_images'][0].split(',')[1])
                with Image.open(io.BytesIO(data)) as image:
                    self.assertEqual(image.size,(768,1024) if 'Required joints' in prompt or 'Compare canonical' in prompt else (512,512))
                if 'Required joints' in prompt:
                    return json.dumps({'kind':'biped','joints':JOINTS,'groundY':935})
                if 'Compare canonical' in prompt:
                    return json.dumps({'passed':True,'errors':[],'repairParts':[]})
                return fixture_anchors(fixture,prompt)
            library=CharacterRigLibrary(script,output,context,Generator(),request=request)
            rows=library.prepare(script['assets'][0])
            self.assertEqual(len(rows),11)
            self.assertEqual(len(calls),10)
            self.assertEqual(len(vision),11)
            self.assertTrue(all(kwargs['reference_images'] for _,kwargs in calls))
            self.assertEqual(calls[0][1]['requested_size'],[768,1024])
            self.assertIn('STYLE ONLY',calls[0][0])
            self.assertEqual(len(load_rigs(output,expected=rows)),1)
            self.assertEqual(rig_image_count(script,script['assets'][0]),10)
            CharacterRigLibrary(script,output,context,Generator(),request=request).prepare(script['assets'][0])
            self.assertEqual(len(calls),10,'Retry must reuse all verified painted parts')
            # Calibration tampering must invalidate the descriptor even when PNG bytes remain intact.
            manifest=json.loads((output/'character_rigs.json').read_text())
            manifest['rigs']['CLOUD@side_right']['joints']['knee_L'][0]+=5
            (output/'character_rigs.json').write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError,'khớp'):
                load_rigs(output,expected=rows)

    def test_invalid_alpha_anchors_bone_length_and_missing_parts_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            rig=fixture_rig(Path(directory))
            validate_rig(rig,directory)
            for change in ('anchor','missing','length','hash'):
                bad=copy.deepcopy(rig)
                if change=='anchor':bad['parts']['head']['pivot']=[0,0]
                elif change=='missing':bad['parts'].pop('head')
                elif change=='length':bad['joints']['waist']=bad['joints']['pelvis']
                else:bad['parts']['head']['sha256']='0'*64
                with self.subTest(change=change),self.assertRaises(ValueError):
                    validate_rig(bad,directory)

    def test_legacy_fifteen_layer_manifest_still_loads(self):
        with tempfile.TemporaryDirectory() as directory:
            rig=fixture_rig(directory);rig['review']={'passed':True}
            Path(directory,'character_rigs.json').write_text(json.dumps({'version':1,'rigs':{'BOY@side_right':rig}}))
            self.assertEqual(len(load_rigs(directory)['BOY@side_right']['parts']),15)

    def test_cuff_mistaken_for_wrist_is_rejected_before_generating_parts(self):
        with tempfile.TemporaryDirectory() as directory:
            rig=fixture_rig(Path(directory))
            rig['joints']['wrist_L']=[310,440]
            with self.assertRaisesRegex(ValueError,'Wrist is the base'):
                validate_rig(rig,directory)

    def test_full_png_library_review_gallery_and_resume_keep_rig_parts_internal(self):
        from backend.still_previews import build_stills,load_stills
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);fixture=fixture_rig(root/'fixture',asset_id='CLOUD',capabilities=['walk'])
            script=screenplay();script['assets'][0]['category']='character'
            context=load_render_context('lang-que');output=root/'job';output.mkdir()
            calls=[]
            class Generator:
                def generate(self,prompt,**kwargs):
                    calls.append(prompt)
                    if 'canonical identity' in prompt:return root/'fixture'/fixture['master']['file'],{}
                    name=next(n for n,*_ in PARTS if 'ONLY the '+n+' cutout' in prompt)
                    return root/'fixture'/fixture['parts'][name]['file'],{}
            def request(prompt,**kwargs):
                if 'Required joints' in prompt:return json.dumps({'kind':'biped','joints':JOINTS,'groundY':935})
                if 'Compare canonical' in prompt:return json.dumps({'passed':True,'errors':[]})
                return fixture_anchors(fixture,prompt)
            with patch('png_assets.ImageAssetGenerator',return_value=Generator()),patch('plant_kurzge.request_text',side_effect=request):
                build_stills(script,output,context,lambda *a:None)
                gallery=load_stills(output,complete=True)
                self.assertEqual(len(gallery[0]['assets']),1)
                self.assertEqual(len(gallery[0]['assets'][0]['parts']),9)
                self.assertTrue(any('Bàn tay' in part['name'] for part in gallery[0]['assets'][0]['parts']))
                self.assertTrue(gallery[0]['complete'])
                PNGAssetLibrary(script,output,style_context=context).prepare()
            self.assertEqual(len(calls),10)
            metadata=json.loads((output/'png_assets.json').read_text())['assets']
            self.assertEqual(len(embedded_assets(output,metadata)),11)
            self.assertEqual(len(load_rigs(output,expected=metadata)),1)

    def test_visual_repair_regenerates_only_affected_part_and_caps_retries(self):
        for always_fail in (False,True):
            with self.subTest(always_fail=always_fail),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);fixture=fixture_rig(root/'fixture',asset_id='CLOUD',capabilities=['walk'])
                script=screenplay();script['assets'][0]['category']='character'
                context=load_render_context('lang-que');script=normalize_assets(script,context)
                calls=[];reviews=[]
                class Generator:
                    def generate(self,prompt,**kwargs):
                        if 'canonical identity' in prompt:return root/'fixture'/fixture['master']['file'],{}
                        name=next(n for n,*_ in PARTS if 'ONLY the '+n+' cutout' in prompt);calls.append(name)
                        if name=='torso' and calls.count(name)>1 and not always_fail:
                            repaired=root/'torso-repaired.png'
                            with Image.open(root/'fixture'/fixture['parts'][name]['file']) as image:
                                image.putpixel((256,250),(190,150,110,255));image.save(repaired)
                            return repaired,{}
                        return root/'fixture'/fixture['parts'][name]['file'],{}
                def request(prompt,**kwargs):
                    if 'Required joints' in prompt:return json.dumps({'kind':'biped','joints':JOINTS,'groundY':935})
                    if 'Compare canonical' in prompt:
                        reviews.append(prompt)
                        return json.dumps({'passed':not always_fail and len(reviews)>1,
                                           'errors':['Head seam'],'repairParts':['head']})
                    return fixture_anchors(fixture,prompt)
                library=CharacterRigLibrary(script,root/'job',context,Generator(),request=request)
                # Changed artwork is reviewed afresh; repeated bad artwork can
                # never become a successful rig just because retry count rose.
                if always_fail:
                    with self.assertRaises(ValueError):library.prepare(script['assets'][0])
                    self.assertFalse((root/'job/character_rigs.json').exists())
                else:
                    library.prepare(script['assets'][0])
                    self.assertEqual(calls.count('torso'),2,'Head repair must target its merged torso layer')
                    self.assertEqual(len(calls),10)


class KinematicsTests(unittest.TestCase):
    def test_parallel_part_usage_retains_stage_and_does_not_lose_requests(self):
        from token_usage import collect_usage, track_request, usage_stage
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            def request():
                with usage_stage('images'),track_request() as observe:
                    observe({'usage':{'input_tokens':3,'output_tokens':2,'cached_input_tokens':1}})
            with collect_usage(root,'animation',lambda **event:None):
                with ThreadPoolExecutor(max_workers=3) as executor:
                    futures=[executor.submit(copy_context().run,request) for _ in range(30)]
                    for future in futures:future.result()
            usage=json.loads((root/'token_usage.json').read_text())
            self.assertEqual(usage['images']['requests'],30)
            self.assertEqual(usage['images']['input_tokens'],90)
            self.assertEqual(usage['images']['output_tokens'],60)
            self.assertEqual(usage['animation']['requests'],0)

    def test_ik_lengths_world_foot_contacts_both_directions_and_speed_limit(self):
        code='''import fs from 'node:fs';
import assert from 'node:assert/strict';
import ts from './skills/render-engine/motion-canvas/toolchain/node_modules/typescript/lib/typescript.js';
const source=fs.readFileSync('./skills/render-engine/motion-canvas/runtime/rig-math.ts','utf8');
const js=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const m=await import('data:text/javascript;base64,'+Buffer.from(js).toString('base64'));
for(const target of [[60,20],[-60,20],[0,0],[500,0]]){
 const solved=m.solveTwoBone([0,0],target,50,45,-1);
 assert.ok(Math.abs(m.length(solved.joint)-50)<1e-6);
 assert.ok(Math.abs(m.length(m.sub(solved.end,solved.joint))-45)<1e-6);
 if(target[0]===500)assert.ok(solved.error>400);
}
for(const direction of [-1,1]){
 const plan=m.planWalk([0,0],[direction*120,0],{L:[-12,-5],R:[12,-5]},150,3);
 const previous={},swings=new Set();
 for(let i=0;i<=240;i++)for(const side of ['L','R']){
  const foot=m.footAt(plan,side,i/240),before=previous[side];
  if(!foot.stance)swings.add(side);
  if(before?.stance && foot.stance && before.contact===foot.contact)
   assert.ok(m.length(m.sub(before.point,foot.point))<1e-8,'stance foot slid');
  previous[side]=foot;
 }
 assert.equal(swings.size,2);
 assert.ok(Math.abs(previous.L.point[0]-(direction*120-12))<1e-8);
 assert.ok(Math.abs(previous.R.point[0]-(direction*120+12))<1e-8);
}
assert.throws(()=>m.planWalk([0,0],[1000,0],{L:[0,0],R:[0,0]},150,.1),/too far/);
'''
        result=subprocess.run(['node','--input-type=module','-e',code],cwd=mc.ROOT,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)


RIG_CODE='''import {makeScene2D, Circle} from '@motion-canvas/2d';
import {createRef, waitFor} from '@motion-canvas/core';
import {RiggedCharacter, rig} from '@flip/rig';
export default makeScene2D(function* (view) {
  const actor=createRef<RiggedCharacter>();
  view.fill('#eee5d4');
  view.add(<RiggedCharacter ref={actor} rig={rig('BOY','side_right')} height={320} x={-120} y={240}/>);
  yield* actor().walkTo([-30,240],2.5);
  yield* actor().poseTo('bend',.6);
  yield* actor().poseTo('stand',.6);
  yield* actor().poseTo('sit',.7,{seat:[-30,160]});
  yield* waitFor(.2);
});'''


class RigBrowserTests(unittest.TestCase):
    def test_walk_only_nine_layers_and_reach_only_seven_layers(self):
        cases=[('walk',"yield* actor().walkTo([0,240],2.5);",'move',2.5),
               ('reach',"const hand=actor().handPosition('R'); yield* actor().reachTo('R',[hand[0]+5,hand[1]-15],1);",'morph',1)]
        for capability,action,kind,duration in cases:
            with self.subTest(capability=capability),tempfile.TemporaryDirectory() as directory:
                output=Path(directory);definition=fixture_rig(output,capabilities=[capability])
                self.assertEqual(len(definition['parts']),9 if capability=='walk' else 7)
                code='''import {makeScene2D} from '@motion-canvas/2d';
import {createRef, waitFor} from '@motion-canvas/core';
import {RiggedCharacter, rig} from '@flip/rig';
export default makeScene2D(function* (view) {
 const actor=createRef<RiggedCharacter>();
 view.fill('#eee5d4');
 view.add(<RiggedCharacter ref={actor} rig={rig('BOY','side_right')} height={320} x={-90} y={240}/>);
 ACTION
 yield* waitFor(.2);
});'''.replace('ACTION',action)
                images=embedded_assets(output,[definition['master'],definition['preview'],*definition['parts'].values()])
                bundle=mc.compile_scene(code,duration+.2,output,assets=images,rigs={'BOY@side_right':definition})['bundle']
                check={'action':0,'target':'BOY','key':'subject:BOY','type':kind,'start':0,'end':duration,
                       'articulated':True,'rigged':True}
                report=mc.run_tool(['node',str(mc.ROOT/'frontend/scripts/check-motion-canvas.cjs')],
                    payload={'html':mc.scene_page({'name':capability,'duration':duration+.2},bundle,'fixture'),
                             'root':str(output),'duration':duration+.2,'motionChecks':[check],'fpses':[24,30,60]})
                self.assertTrue(report['passed'],report)

    def test_hand_attachment_release_and_camera_parent_preserve_contacts(self):
        code='''import {makeScene2D, Node, Circle} from '@motion-canvas/2d';
import {createRef, waitFor} from '@motion-canvas/core';
import {RiggedCharacter, rig} from '@flip/rig';
export default makeScene2D(function* (view) {
 const camera=createRef<Node>(),actor=createRef<RiggedCharacter>(),prop=createRef<Circle>();
 view.fill('#eee5d4');
 view.add(<Node ref={camera} position={[80,-20]} rotation={3} scale={.9}>
  <RiggedCharacter ref={actor} rig={rig('BOY','side_right')} height={320} x={-80} y={200}/>
  <Circle ref={prop} size={12} fill={'#728949'}/>
 </Node>);
 prop().position(actor().handPosition('R'));
 actor().attach(prop(),'R');
 yield* actor().walkTo([0,200],2);
 const hand=actor().handPosition('R');
 yield* actor().reachTo('R',[hand[0],hand[1]-8],.5);
 const before=prop().absolutePosition();
 actor().release(prop());
 const after=prop().absolutePosition();
 if(before.sub(after).magnitude>0.01)throw new Error('Release moved the prop');
 yield* actor().poseTo('bend',.5);
 yield* waitFor(.2);
});'''
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory);definition=fixture_rig(output)
            images=embedded_assets(output,[definition['master'],definition['preview'],*definition['parts'].values()])
            bundle=mc.compile_scene(code,3.2,output,assets=images,rigs={'BOY@side_right':definition})['bundle']
            phase={'name':'Prop contact and camera','duration':3.2}
            check={'action':0,'target':'BOY','key':'subject:BOY','type':'move','start':0,'end':2,
                   'articulated':True,'rigged':True}
            report=mc.check_page(mc.scene_page(phase,bundle,'fixture'),phase,output,motion=[check])
            self.assertTrue(report['passed'],report)

    def test_real_png_rig_walk_pose_and_seek_at_all_frame_rates(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)
            definition=fixture_rig(output,capabilities=['walk','bend','sit','reach'])
            self.assertEqual(len(definition['parts']),12)
            rows=[definition['master'],definition['preview'],*definition['parts'].values()]
            images=embedded_assets(output,rows)
            bundle=mc.compile_scene(RIG_CODE,4.6,output,assets=images,rigs={'BOY@side_right':definition})['bundle']
            phase={'name':'Illustrated boy rig','duration':4.6}
            check={'action':0,'target':'BOY','key':'subject:BOY','type':'move','start':0,'end':2.5,
                   'articulated':True,'rigged':True}
            checks=[check,*[{**check,'action':i+1,'type':'morph','start':a,'end':b}
                           for i,(a,b) in enumerate([(2.5,3.1),(3.1,3.7),(3.7,4.4)])]]
            report=mc.run_tool(['node',str(mc.ROOT/'frontend/scripts/check-motion-canvas.cjs')],
                payload={'html':mc.scene_page(phase,bundle,'fixture'),'root':str(output),'duration':4.6,
                         'motionChecks':checks,'fpses':[24,30,60]})
            self.assertTrue(report['passed'],report)
            self.assertTrue(all(r['articulation'] for r in report['motionReports']))
            # Export packaging must preserve the exact bundle and its pixels.
            from render_hyperframes import read_scene,prepare_project
            page_path=output/'phase_1.html'
            page_path.write_text(mc.scene_page(phase,bundle,'fixture'))
            export=output.parent/(output.name+'-export')
            try:
                prepare_project([read_scene(page_path)],export,30)
                exported=export/'assets/previews/source-001'
                replay=mc.check_page((exported/'phase_1.html').read_text(),phase,exported,motion=checks)
                self.assertEqual([s['hash'] for s in report['samples'] if s['fps']==30],
                                 [s['hash'] for s in replay['samples']])
                self.assertFalse(list(export.rglob('*.tsx')))
            finally:
                import shutil
                shutil.rmtree(export,ignore_errors=True)
            with self.assertRaisesRegex(ValueError,'Unknown verified rig'):
                mc.compile_scene(RIG_CODE.replace("'BOY','side_right'","'MISSING','side_right'"),4.6,output,
                                 assets=images,rigs={'BOY@side_right':definition})
            with self.assertRaisesRegex(ValueError,'native Motion Canvas'):
                mc.compile_scene(RIG_CODE,4.6,output,code_only=True)
            bad=copy.deepcopy(definition);bad['parts']['torso']['members'].remove('head')
            with self.assertRaisesRegex(ValueError,'Invalid trusted rig layer'):
                mc.compile_scene(RIG_CODE,4.6,output,assets=images,rigs={'BOY@side_right':bad})


if __name__=='__main__':unittest.main()
