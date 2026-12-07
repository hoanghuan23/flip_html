"""Validate supplied rig assets and deterministic Motion Canvas articulation."""
import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from PIL import Image, ImageDraw, ImageOps

from character_rigs import PARTS, VERSION, assemble, load_rigs, rig_fingerprint, part_groups, layer_specs
from png_assets import embedded_assets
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


class RigManifestTests(unittest.TestCase):
    def test_supplied_kit_is_read_and_checked_without_generating_parts(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            rig = fixture_rig(output, capabilities=['walk'])
            rig['review'] = {'passed': True}
            manifest = output / 'character_rigs.json'
            manifest.write_text(json.dumps({'version': VERSION, 'rigs': {'BOY@side_right': rig}}))
            self.assertEqual(load_rigs(output, expected=[rig['preview']])['BOY@side_right']['assetId'], 'BOY')
            rig['parts']['torso']['sha256'] = '0' * 64
            manifest.write_text(json.dumps({'version': VERSION, 'rigs': {'BOY@side_right': rig}}))
            with self.assertRaisesRegex(ValueError, 'thay đổi'):
                load_rigs(output)


class KinematicsTests(unittest.TestCase):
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
