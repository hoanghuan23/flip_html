import * as THREE from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';
import {EffectComposer} from 'three/addons/postprocessing/EffectComposer.js';
import {TexturePass} from 'three/addons/postprocessing/TexturePass.js';
import {UnrealBloomPass} from 'three/addons/postprocessing/UnrealBloomPass.js';
import {OutputPass} from 'three/addons/postprocessing/OutputPass.js';

const {phase,catalog}=window.__threeScene;
const width=1920,height=1080;
const renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});
renderer.setSize(width,height,false);renderer.setPixelRatio(1);
renderer.shadowMap.enabled=true;renderer.shadowMap.type=THREE.PCFShadowMap;
renderer.outputColorSpace=THREE.SRGBColorSpace;renderer.toneMapping=THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure=.95;renderer.localClippingEnabled=true;
renderer.domElement.style.cssText='position:absolute;inset:0;width:100%;height:100%';
const stage=document.getElementById('stage');stage.appendChild(renderer.domElement);
const labels=document.createElement('canvas');labels.width=width;labels.height=height;
labels.style.cssText=renderer.domElement.style.cssText;stage.appendChild(labels);
const ctx=labels.getContext('2d');
// Composite the lit model over white AFTER tone mapping. Otherwise the white
// studio itself is tone mapped to grey and contributes to the bloom.
const scene=new THREE.Scene();scene.background=null;
const radius=Math.max(.1,catalog.bounds.radius);
const camera=new THREE.PerspectiveCamera(phase.camera.fov??38,width/height,radius*.001,radius*300);
const pmrem=new THREE.PMREMGenerator(renderer),room=new RoomEnvironment();
scene.environment=pmrem.fromScene(room,.035).texture;scene.environmentIntensity=.65;room.dispose();pmrem.dispose();
scene.add(new THREE.HemisphereLight('#ffffff','#b3b3b3',1.3));
const sun=new THREE.DirectionalLight('#fff6e6',2.3);sun.position.set(-radius*2,radius*4,radius*3);
sun.castShadow=true;sun.shadow.mapSize.set(1024,1024);
Object.assign(sun.shadow.camera,{left:-radius*5,right:radius*5,top:radius*5,bottom:-radius*5,near:radius*.1,far:radius*15});
sun.shadow.bias=-.0003;sun.shadow.normalBias=radius*.004;scene.add(sun);
const fill=new THREE.DirectionalLight('#dfeeff',1.5);fill.position.set(radius*3,radius*2,-radius*3);scene.add(fill);
const floor=new THREE.Mesh(new THREE.PlaneGeometry(radius*200,radius*200),new THREE.ShadowMaterial({color:'#42494e',opacity:.16}));
floor.rotation.x=-Math.PI/2;floor.position.y=-radius*.002;floor.receiveShadow=true;scene.add(floor);
const modelTarget=new THREE.WebGLRenderTarget(width,height,{type:THREE.HalfFloatType});
const composer=new EffectComposer(renderer);composer.addPass(new TexturePass(modelTarget.texture));
const bloom=new UnrealBloomPass(new THREE.Vector2(width/2,height/2),.12,.12,1.3);
composer.addPass(bloom);
const output=new OutputPass();output.uniforms.tCoverage={value:modelTarget.texture};
output.material.fragmentShader=output.material.fragmentShader
 .replace('uniform sampler2D tDiffuse;','uniform sampler2D tDiffuse;\nuniform sampler2D tCoverage;')
 .replace(/}\s*$/, 'gl_FragColor.rgb = mix(vec3(1.0), gl_FragColor.rgb, clamp(texture2D(tCoverage, vUv).a, 0.0, 1.0));\ngl_FragColor.a = 1.0;\n}');
composer.addPass(output);

let assembly;const nodes=new Map(),base=new Map(),materials=[],meshes=[];
const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
function progress(a,t){let p=clamp((t-a.start)/(a.end-a.start));
 if(a.easing==='linear')return p;if(a.easing==='ease-in')return p*p;if(a.easing==='ease-out')return 1-(1-p)*(1-p);return p*p*(3-2*p);}
const value=(a,t)=>(a.from??0)+((a.to??1)-(a.from??0))*progress(a,t);
function anchor(id){
 if(id==='ASSEMBLY')return new THREE.Box3().setFromObject(assembly).getCenter(new THREE.Vector3());
 return nodes.get(id).localToWorld(new THREE.Vector3(...catalog.parts[id].anchor));
}
function drawLabels(t){
 ctx.clearRect(0,0,width,height);ctx.font='600 28px Inter, sans-serif';const boxes=[];
 const active=phase.actions.filter(a=>a.type==='highlight'&&a.label&&t>=a.start&&t<a.end);
 for(const [i,a]of active.entries()){
  const point=anchor(a.target).project(camera);if(point.z< -1||point.z>1||Math.abs(point.x)>1||Math.abs(point.y)>1)continue;
  const x=(point.x+1)*width/2,y=(1-point.y)*height/2;
  let label=a.label;while(label.length>1&&ctx.measureText(label).width>500)label=label.slice(0,-2)+'…';
  const w=ctx.measureText(label).width+44,bx=i%2?width-w-100:100,by=120+Math.floor(i/2)*92;
  ctx.strokeStyle='#d49a00';ctx.lineWidth=2.5;ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(bx+w/2,by+30);ctx.stroke();
  ctx.fillStyle='#ffdc20';ctx.beginPath();ctx.arc(x,y,6,0,Math.PI*2);ctx.fill();
  ctx.fillStyle='#fffdf1';ctx.fillRect(bx,by,w,60);ctx.strokeRect(bx,by,w,60);
  ctx.fillStyle='#493f15';ctx.fillText(label,bx+22,by+39);boxes.push({target:a.target,x:bx,y:by,width:w,height:60});
 }
 return boxes;
}
function revealHighlights(highlights){
 const revealed=new Set(),ray=new THREE.Raycaster();
 for(const id of Object.keys(highlights)){
  if(id==='ASSEMBLY')continue;
  const targetNode=nodes.get(id),targetMeshes=new Set();
  targetNode.traverse(n=>{if(n.isMesh)targetMeshes.add(n);});
  const point=anchor(id),direction=point.clone().sub(camera.position),distance=direction.length();
  ray.set(camera.position,direction.normalize());ray.far=distance;
  for(const hit of ray.intersectObjects(meshes,false)){
   if(targetMeshes.has(hit.object))continue;
   let current=hit.object,visible=true,owner=null;
   while(current&&current!==assembly){
    if(!current.visible)visible=false;
    if(catalog.parts[current.name])owner=current.name;
    current=current.parent;
   }
   if(!visible)continue;
   const hitMaterial=Array.isArray(hit.object.material)?hit.object.material[hit.face?.materialIndex??0]:hit.object.material;
   if(hitMaterial.clippingPlanes?.some(p=>p.distanceToPoint(hit.point)<0))continue;
   if(owner)revealed.add(owner);
   // An internal part must stay legible even if an AI plan leaves a cover
   // closed at the exact spoken cue. Apply a temporary X-ray to blockers.
   (owner?nodes.get(owner):hit.object).traverse(n=>{
    if(n.isMesh&&!targetMeshes.has(n))for(const m of [n.material].flat()){
     if(!m.transparent)m.needsUpdate=true;
     m.opacity=Math.min(m.opacity,.10);m.transparent=true;m.depthWrite=false;
    }
   });
  }
 }
 return [...revealed];
}
function render(t){
 t=clamp(Number(t)||0,0,phase.duration);
 if(renderer.getContext().isContextLost())throw Error('Mất WebGL. Hãy tải lại preview.');
 if(window.__threeState?.t===t)return window.__threeState;
 for(const[id,n]of nodes){const b=base.get(id);n.position.copy(b.position);n.quaternion.copy(b.quaternion);n.visible=true;}
 assembly.position.set(0,-catalog.bounds.min[1],0);assembly.quaternion.identity();
 for(const saved of materials){const m=saved.material;
  m.color.copy(saved.color);m.emissive.setHex(0);m.emissiveIntensity=0;m.opacity=saved.opacity;
  if(m.transparent!==(saved.opacity<1))m.needsUpdate=true;
  m.transparent=saved.opacity<1;m.depthWrite=saved.opacity>=1;m.metalness=saved.metalness;m.roughness=saved.roughness;m.clippingPlanes=null;
 }
 const states=Object.fromEntries(Object.entries(catalog.parts).map(([id])=>[id,{explode:0,section:0,opacity:1,visible:true,...phase.initial[id]}]));
 const highlights={},rotations={},translations={};let mechanismTime=0;
 for(const a of [...phase.actions].sort((a,b)=>a.start-b.start)){
  if(t<a.start)continue;const v=value(a,t);
  if(a.type==='operate')mechanismTime=v;
  else if(a.type==='rotate')rotations[a.target]=v;
  else if(a.type==='translate')translations[a.target]=v;
  else if(a.type==='visibility')states[a.target].visible=v>=.5;
  else if(a.type==='highlight'){
   if(t<a.end)highlights[a.target]=Math.max(.85,v)*Math.min(1,(t-a.start)/.06+.3,(a.end-t)/.08);
  }else states[a.target][a.type]=v;
 }
 const motionValues={};
 function motionValue(id){
  if(id in motionValues)return motionValues[id];const m=catalog.parts[id].motion;
  return motionValues[id]=(m.driver?motionValue(m.driver)*m.ratio:mechanismTime*m.speed)+m.phase;
 }
 for(const[id,part]of Object.entries(catalog.parts)){
  const n=nodes.get(id),s=states[id];n.visible=s.visible;
  n.position.addScaledVector(new THREE.Vector3(...part.explode),s.explode);
  if(part.motion){
   const m=part.motion,u=motionValue(id),axis=new THREE.Vector3(...m.axis);
   if(m.kind==='rotation')n.rotateOnAxis(axis,u);
   else{
    const d=m.kind==='oscillation'?m.amplitude*Math.sin(u):m.kind==='slider_crank'?
     m.crank_radius*Math.cos(u)+Math.sqrt(m.rod_length*m.rod_length-(m.crank_radius*Math.sin(u))**2)-m.crank_radius-m.rod_length:u;
    n.position.addScaledVector(axis,d);
   }
  }
  if(id in rotations)n.rotateOnAxis(new THREE.Vector3(...part.axis),rotations[id]);
  if(id in translations)n.position.addScaledVector(new THREE.Vector3(...part.axis),translations[id]);
 }
 if('ASSEMBLY'in rotations)assembly.rotateY(rotations.ASSEMBLY);
 if('ASSEMBLY'in translations)assembly.position.z+=translations.ASSEMBLY;
 assembly.updateMatrixWorld(true);
 // Parent effects include their children; highlights are applied last.
 for(const[id,s]of Object.entries(states)){
  const n=nodes.get(id),part=catalog.parts[id];
  let clipping=null;
  if(s.section>0){
   let [lo,hi]=part.section_range;
   if(part.section_space!=='local'){
    const axis=new THREE.Vector3(...part.section_axis),projections=[];
    for(const x of [catalog.bounds.min[0],catalog.bounds.max[0]])for(const y of [catalog.bounds.min[1],catalog.bounds.max[1]])for(const z of [catalog.bounds.min[2],catalog.bounds.max[2]])projections.push(axis.dot(new THREE.Vector3(x,y,z)));
    lo=Math.min(...projections);hi=Math.max(...projections);
   }
   clipping=new THREE.Plane(new THREE.Vector3(...part.section_axis).negate(),hi-(hi-lo)*s.section);
   clipping.applyMatrix4(part.section_space==='local'?n.matrixWorld:assembly.matrixWorld);
  }
  n.traverse(child=>{if(child.isMesh)for(const m of [child.material].flat()){
   if(clipping){m.clippingPlanes=[...(m.clippingPlanes??[]),clipping];m.clipShadows=true;}
   m.opacity*=s.opacity;if(m.transparent!==(m.opacity<1))m.needsUpdate=true;
   m.transparent=m.opacity<1;m.depthWrite=m.opacity>=1;
  }});
 }
 for(const[id,strength]of Object.entries(highlights))(id==='ASSEMBLY'?assembly:nodes.get(id)).traverse(n=>{
  if(n.isMesh)for(const m of [n.material].flat()){
   m.color.set('#ffcd00');m.emissive.set('#ffb800');m.emissiveIntensity=1.1*strength;
   m.metalness=.85;m.roughness=.48;
  }
 });
 const target=anchor(phase.camera.target),p=t/phase.duration;
 const offset=new THREE.Vector3(...phase.camera.position);
 if(phase.camera.end_position)offset.lerp(new THREE.Vector3(...phase.camera.end_position),p*p*(3-2*p));
 if(phase.camera.mode==='orbit')offset.applyAxisAngle(new THREE.Vector3(0,1,0),THREE.MathUtils.degToRad(phase.camera.orbit_degrees??0)*p);
 if(phase.camera.space==='relative'){
  const currentRadius=new THREE.Box3().setFromObject(assembly).getBoundingSphere(new THREE.Sphere()).radius;
  offset.multiplyScalar(Math.max(radius,currentRadius));
 }
 if(phase.camera.target==='ASSEMBLY'){
  // A whole-assembly shot must still fit after parts separate. Absolute
  // close-up offsets are allowed for individual parts, not cropped overviews.
  const currentRadius=new THREE.Box3().setFromObject(assembly).getBoundingSphere(new THREE.Sphere()).radius;
  const minimum=currentRadius/Math.sin(THREE.MathUtils.degToRad(camera.fov/2))*1.05;
  if(offset.length()<minimum)offset.setLength(minimum);
 }
 camera.position.copy(target).add(offset);camera.lookAt(target);camera.updateMatrixWorld(true);
 const revealed=revealHighlights(highlights);
 renderer.setRenderTarget(modelTarget);renderer.setClearColor(0x000000,0);renderer.clear();renderer.render(scene,camera);
 renderer.setRenderTarget(null);composer.render(0);const labelBoxes=drawLabels(t);
 window.__threeState={t,mechanismTime,highlights,explosion:Object.fromEntries(Object.entries(states).map(([id,s])=>[id,s.explode])),
  sections:Object.fromEntries(Object.entries(states).map(([id,s])=>[id,s.section])),labelBoxes,camera:camera.position.toArray(),
  environment:'white-studio-v1',revealed,parts:Object.fromEntries([...nodes].map(([id,n])=>[id,{position:n.position.toArray(),quaternion:n.quaternion.toArray(),visible:n.visible}]))};
 return window.__threeState;
}
function inspect(){
 let hash=2166136261;const pixels=renderer.domElement.toDataURL();for(let i=0;i<pixels.length;i++)hash=Math.imul(hash^pixels.charCodeAt(i),16777619);
 const materialState=Object.fromEntries([...nodes].map(([id,node])=>{
  let emissiveIntensity=0,color=null,opacity=1;node.traverse(n=>{if(n.isMesh)for(const m of [n.material].flat()){
   opacity=Math.min(opacity,m.opacity);
   if(m.emissiveIntensity>=emissiveIntensity){emissiveIntensity=m.emissiveIntensity;color='#'+m.color.getHexString();}
  }});return[id,{color,emissiveIntensity,opacity}];
 }));
 return {hash:(hash>>>0).toString(16),state:window.__threeState,materialState,webglError:renderer.getContext().getError(),triangles:catalog.geometry_stats.triangles,calls:renderer.info.render.calls};
}
function sendError(error){parent.postMessage({type:'preview-error',message:String(error.message??error)},'*');}
renderer.domElement.addEventListener('webglcontextlost',e=>{e.preventDefault();sendError(Error('Mất kết nối WebGL.'));});
const ready=(async()=>{
 const bytes=Uint8Array.from(atob(MODEL_DATA),c=>c.charCodeAt(0));
 const loaded=await new GLTFLoader().parseAsync(bytes.buffer,'');assembly=loaded.scene.getObjectByName('ASSEMBLY');
 if(!assembly)throw Error('Mô hình thiếu ASSEMBLY.');scene.add(assembly);
 assembly.traverse(n=>{if(n.isMesh){
  meshes.push(n);
  n.material=Array.isArray(n.material)?n.material.map(m=>m.clone()):n.material.clone();
  n.castShadow=true;n.receiveShadow=true;
  for(const m of [n.material].flat()){
   m.side=THREE.DoubleSide;materials.push({material:m,color:m.color.clone(),opacity:m.opacity,metalness:m.metalness,roughness:m.roughness});
  }
 }});
 for(const[id,p]of Object.entries(catalog.parts)){
  const n=assembly.getObjectByName(p.node);if(!n)throw Error('Thiếu bộ phận '+id);
  nodes.set(id,n);base.set(id,{position:n.position.clone(),quaternion:n.quaternion.clone()});
 }
 await document.fonts.ready;render(0);parent.postMessage({type:'preview-ready'},'*');return true;
})();
window.previewReady=ready;
window.renderAt=async t=>{await ready;return render(t);};
window.configureRender=async()=>{await ready;};window.inspectThree=inspect;ready.catch(sendError);
let chain=Promise.resolve(),latestPreview=null,previewQueued=false;
function schedulePreview(){
 if(previewQueued)return;previewQueued=true;
 chain=chain.then(async()=>{await ready;const t=latestPreview;latestPreview=null;if(t!==null)render(t);})
  .catch(sendError).finally(()=>{previewQueued=false;if(latestPreview!==null)schedulePreview();});
}
window.addEventListener('message',event=>{
 if(event.source!==parent)return;const m=event.data;if(!m||typeof m!=='object')return;
 if(m.type!=='motion-render'&&m.type!=='preview-probe'&&typeof m.t==='number'&&Number.isFinite(m.t)){latestPreview=m.t;schedulePreview();return;}
 chain=chain.then(async()=>{
  await ready;
  if(m.type==='preview-probe')parent.postMessage({type:'preview-ready'},'*');
  else if(typeof m.t==='number'&&Number.isFinite(m.t)){
   render(m.t);if(m.type==='motion-render')parent.postMessage({type:'motion-rendered',id:m.id,...(m.inspect?inspect():{})},'*');
  }
 }).catch(error=>{parent.postMessage({type:'motion-rendered',id:m.id,error:String(error.message??error)},'*');sendError(error);});
});
