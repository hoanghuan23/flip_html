import * as THREE from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {createRailEnvironment} from './environment.js';

// MODEL_DATA is injected at bundle time. All frames are pure functions of t.
const config=window.__threeScene;
const {phase,catalog}=config;
const width=1920,height=1080;
const renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});
renderer.setSize(width,height,false);renderer.setPixelRatio(1);
renderer.shadowMap.enabled=true;renderer.shadowMap.type=THREE.PCFShadowMap;
renderer.outputColorSpace=THREE.SRGBColorSpace;renderer.toneMapping=THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure=1.18;renderer.localClippingEnabled=true;
renderer.domElement.style.cssText='position:absolute;inset:0;width:100%;height:100%';
const stage=document.getElementById('stage');stage.appendChild(renderer.domElement);
const labels=document.createElement('canvas');labels.width=width;labels.height=height;
labels.style.cssText=renderer.domElement.style.cssText;stage.appendChild(labels);
const ctx=labels.getContext('2d');
const scene=new THREE.Scene();
const camera=new THREE.PerspectiveCamera(phase.camera.fov??38,width/height,.1,1600);
const environment=createRailEnvironment(scene,renderer);

let train;const nodes=new Map(),base=new Map(),anchors=new Map(),materials=[];
function clamp(v,a=0,b=1){return Math.max(a,Math.min(b,v));}
function progress(action,t){let p=clamp((t-action.start)/(action.end-action.start));
 if(action.easing==='linear')return p;if(action.easing==='ease-in')return p*p;
 if(action.easing==='ease-out')return 1-(1-p)*(1-p);return p*p*(3-2*p);}
function value(action,t){const from=action.from??0,to=action.to??1;return from+(to-from)*progress(action,t);}
function anchor(id){if(id==='TRAIN')return train.localToWorld(new THREE.Vector3(0,2.4,0));
 return nodes.get(id).localToWorld(anchors.get(id).clone());}
function drawLabels(t){
 ctx.clearRect(0,0,width,height);ctx.font='600 26px Inter, sans-serif';
 let slot=0;const boxes=[];
 for(const action of phase.actions){
  if(action.type!=='highlight'||!action.label||t<action.start||t>=action.end)continue;
  const point=anchor(action.target).project(camera);
  if(point.z< -1||point.z>1||Math.abs(point.x)>1||Math.abs(point.y)>1)continue;
  const x=(point.x+1)*width/2,y=(1-point.y)*height/2;
  let text=action.label;
  if(ctx.measureText(text).width>606){while(text.length&&ctx.measureText(text+'…').width>606)text=text.slice(0,-1);text+='…';}
  const boxWidth=ctx.measureText(text).width+44;
  const bx=slot%2?width-boxWidth-135:135,by=140+Math.floor(slot/2)*100;slot++;
  ctx.strokeStyle='#f9c45b';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(bx+boxWidth/2,by+27);ctx.stroke();
  ctx.fillStyle='#f9c45b';ctx.beginPath();ctx.arc(x,y,6,0,Math.PI*2);ctx.fill();
  ctx.fillStyle='#162c3a';ctx.fillRect(bx,by,boxWidth,54);ctx.fillStyle='#fff8e9';ctx.fillText(text,bx+22,by+35);
  boxes.push({target:action.target,x:bx,y:by,width:boxWidth,height:54});
 }
 return boxes;
}
function render(t){
 t=clamp(Number(t)||0,0,phase.duration);
 if(renderer.getContext().isContextLost())throw Error('Mất kết nối WebGL. Hãy tải lại preview hoặc thử xuất lại.');
 if(window.__threeState?.t===t)return window.__threeState;
 for(const [id,node]of nodes){const b=base.get(id);node.position.copy(b.position);node.quaternion.copy(b.quaternion);}
 train.position.set(0,-.486,0);
 for(const material of materials){material.emissive.setHex(0);material.emissiveIntensity=0;material.clippingPlanes=null;}
 const explosion={...phase.initial};let distance=0;const highlights={};
 for(const action of [...phase.actions].sort((a,b)=>a.start-b.start)){
  if(t<action.start)continue;
  const v=value(action,t),node=nodes.get(action.target);
  if(action.type==='drive')distance=v;
  else if(action.type==='explode')explosion[action.target]=v;
  else if(action.type==='rotate')node.rotateOnAxis(new THREE.Vector3(...catalog.parts[action.target].axis),v);
  else if(action.type==='brake')node.position.z-=v;
  else if(action.type==='highlight'&&t<action.end)highlights[action.target]=v;
 }
 train.position.z=distance;
 for(const [id,fraction]of Object.entries(explosion))nodes.get(id).position.addScaledVector(new THREE.Vector3(...catalog.parts[id].explode),fraction);
 // Wheel rolling is coupled to actual path distance, including ease-out braking.
 for(const [id,node]of nodes)if(id.startsWith('WHEELSET_'))node.rotateX(-distance/catalog.parts[id].radius);
 train.updateMatrixWorld(true);
 for(const action of phase.actions){
  if(action.type!=='section'||t<action.start)continue;
  const plane=new THREE.Plane(new THREE.Vector3(-1,0,0),value(action,t));plane.applyMatrix4(train.matrixWorld);
  nodes.get(action.target).traverse(n=>{if(n.isMesh)for(const material of [n.material].flat())material.clippingPlanes=[plane];});
 }
 const activeMaterials=new Set();
 for(const [id,strength]of Object.entries(highlights))nodes.get(id).traverse(n=>{if(n.isMesh)for(const material of [n.material].flat()){
   activeMaterials.add(material);material.emissive.set('#ffb52c');material.emissiveIntensity=.75*strength;
 }});
 const target=anchor(phase.camera.target??'TRAIN');
 const p=t/phase.duration,initial=new THREE.Vector3(...(phase.camera.position??[23,13,24]));
 if(phase.camera.end_position)initial.lerp(new THREE.Vector3(...phase.camera.end_position),p*p*(3-2*p));
 if(phase.camera.mode==='orbit')initial.applyAxisAngle(new THREE.Vector3(0,1,0),THREE.MathUtils.degToRad(phase.camera.orbit_degrees??0)*p);
 camera.position.copy(target).add(initial);camera.lookAt(target);camera.updateMatrixWorld(true);
 environment.update(t,distance);
 renderer.render(scene,camera);const labelBoxes=drawLabels(t);
 const state={t,distance,explosion,highlights,labelBoxes,camera:camera.position.toArray(),environment:environment.stats,
  parts:Object.fromEntries([...nodes].map(([id,n])=>[id,{position:n.position.toArray(),quaternion:n.quaternion.toArray()}]))};
 window.__threeState=state;return state;
}
function inspect(){
 let hash=2166136261;const data=renderer.domElement.toDataURL();
 for(let i=0;i<data.length;i++)hash=Math.imul(hash^data.charCodeAt(i),16777619);
 const image=renderer.getContext().getError();
 return {hash:(hash>>>0).toString(16),state:window.__threeState,webglError:image,
   triangles:renderer.info.render.triangles,calls:renderer.info.render.calls};
}
function sendError(error){parent.postMessage({type:'preview-error',message:String(error.message??error)},'*');}
renderer.domElement.addEventListener('webglcontextlost',event=>{
 event.preventDefault();sendError(Error('Mất kết nối WebGL. Hãy tải lại preview hoặc thử xuất lại.'));
});
const ready=(async()=>{
 const data=Uint8Array.from(atob(MODEL_DATA),c=>c.charCodeAt(0));
 const loaded=await new GLTFLoader().parseAsync(data.buffer,'');train=loaded.scene.getObjectByName('TRAIN');
 if(!train)throw Error('Mô hình thiếu TRAIN');scene.add(train);
 train.traverse(n=>{if(n.isMesh){n.material=Array.isArray(n.material)?n.material.map(m=>m.clone()):n.material.clone();
   for(const m of [n.material].flat()){m.side=THREE.DoubleSide;materials.push(m);}
   // Exterior/chassis cast the contact shadows; small internal fittings receive
   // them without doubling hundreds of draw calls during frame-by-frame export.
   n.castShadow=n.geometry.type==='BufferGeometry';n.receiveShadow=true;}});
 for(const [id,part]of Object.entries(catalog.parts)){
  const node=train.getObjectByName(part.node);if(!node)throw Error('Mô hình thiếu '+id);nodes.set(id,node);
  base.set(id,{position:node.position.clone(),quaternion:node.quaternion.clone()});
 }
 train.updateMatrixWorld(true);
 for(const [id,part]of Object.entries(catalog.parts))anchors.set(id,nodes.get(id).worldToLocal(train.localToWorld(new THREE.Vector3(...part.anchor))));
 await document.fonts.ready;await renderer.compileAsync(scene,camera);render(0);
 parent.postMessage({type:'preview-ready'},'*');return true;
})();
window.previewReady=ready;
window.renderAt=async t=>{await ready;return render(t);};
window.configureRender=async()=>{await ready;};
window.inspectThree=inspect;
ready.catch(sendError);
let chain=Promise.resolve();
let latestPreview=null,previewQueued=false;
function schedulePreview(){
 if(previewQueued)return;previewQueued=true;
 chain=chain.then(async()=>{
  await ready;const t=latestPreview;latestPreview=null;
  if(t!==null)render(t);
 }).catch(sendError).finally(()=>{previewQueued=false;if(latestPreview!==null)schedulePreview();});
}
window.addEventListener('message',event=>{
 if(event.source!==parent)return;const message=event.data;if(!message||typeof message!=='object')return;
 if(message.type!=='motion-render'&&message.type!=='preview-probe'&&typeof message.t==='number'&&Number.isFinite(message.t)){
  latestPreview=message.t;schedulePreview();return;
 }
 chain=chain.then(async()=>{
  await ready;
  if(message.type==='preview-probe')parent.postMessage({type:'preview-ready'},'*');
  else if(typeof message.t==='number'&&Number.isFinite(message.t)){
   render(message.t);
   if(message.type==='motion-render')parent.postMessage({type:'motion-rendered',id:message.id,...(message.inspect?inspect():{})},'*');
  }
 }).catch(error=>{parent.postMessage({type:'motion-rendered',id:message.id,error:String(error.message??error)},'*');sendError(error);});
});
