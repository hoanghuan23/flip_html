import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';
import {buildAssembly} from './assembly.js';
import blueprint from './blueprint.json';

const $=id=>document.getElementById(id);
function boot(){
  const viewport=$('viewport');
  const renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});
  renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));
  renderer.shadowMap.enabled=true;renderer.shadowMap.type=THREE.PCFSoftShadowMap;
  renderer.localClippingEnabled=true;renderer.toneMapping=THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure=.90;renderer.outputColorSpace=THREE.SRGBColorSpace;
  viewport.prepend(renderer.domElement);
  const scene=new THREE.Scene();scene.background=new THREE.Color('#e5ece7');
  const camera=new THREE.PerspectiveCamera(34,1,.1,100);
  const pmrem=new THREE.PMREMGenerator(renderer),room=new RoomEnvironment();
  const environment=pmrem.fromScene(room,.06);scene.environment=environment.texture;
  room.dispose();pmrem.dispose();scene.environmentIntensity=.7;
  scene.add(new THREE.HemisphereLight('#ffffff','#879c8b',1.3));
  const sun=new THREE.DirectionalLight('#fff4db',2.4);sun.position.set(-4,10,7);
  sun.castShadow=true;sun.shadow.mapSize.set(1024,1024);
  Object.assign(sun.shadow.camera,{left:-11,right:11,top:11,bottom:-11,near:.5,far:35});
  sun.shadow.bias=-.0004;sun.shadow.normalBias=.035;scene.add(sun);
  const rim=new THREE.DirectionalLight('#c9e6f2',1.6);rim.position.set(5,5,-7);scene.add(rim);
  const floor=new THREE.Mesh(new THREE.PlaneGeometry(200,200),new THREE.MeshStandardMaterial({color:'#dce5db',roughness:.95}));
  floor.rotation.x=-Math.PI/2;floor.position.y=-.01;floor.receiveShadow=true;scene.add(floor);
  const grid=new THREE.GridHelper(28,56,'#aabfb0','#c5d3c6');grid.position.y=.002;grid.material.transparent=true;grid.material.opacity=.25;scene.add(grid);
  const assembly=buildAssembly(blueprint);assembly.root.position.fromArray(blueprint.origin);scene.add(assembly.root);
  const partData=new Map(blueprint.parts.map(p=>[p.id,p]));
  const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=false;
  controls.minDistance=5;controls.maxDistance=32;controls.maxPolarAngle=Math.PI/2-.04;controls.enablePan=true;
  const plane=new THREE.Plane(new THREE.Vector3(0,-1,0),2.5);
  const state={time:9,playing:false,speed:1,manualView:'cutaway',selected:'rotor',cut:1,explode:0,angle:0};
  let previousStamp=null,dirty=true,lastCameraMode='';
  const smooth=(a,b,t)=>THREE.MathUtils.smoothstep(t,a,b);
  function cameraMode(view){
    controls.target.set(0,view==='exploded'?4:2.05,view==='exploded'?1.7:0);
    camera.position.set(view==='exploded'?14:8.4,view==='exploded'?12:8.0,view==='exploded'?19:10.7);
    camera.lookAt(controls.target);controls.update();lastCameraMode=view;
  }
  function modeAt(t){return t<3?'assembled':t<14?'cutaway':t<21?'exploded':'assembled';}
  function drawSignal(){
    const c=$('signal'),ctx=c.getContext('2d'),w=c.width,h=c.height;
    ctx.clearRect(0,0,w,h);ctx.strokeStyle='#ccd9c8';ctx.lineWidth=1;
    for(let x=15;x<w;x+=60){ctx.beginPath();ctx.moveTo(x,10);ctx.lineTo(x,h-10);ctx.stroke();}
    ctx.beginPath();ctx.moveTo(0,h/2);ctx.lineTo(w,h/2);ctx.stroke();
    const active=state.explode<.05,theta=state.angle*blueprint.signal.pole_pairs;
    ctx.strokeStyle=active?'#429277':'#9bafa0';ctx.lineWidth=3;ctx.beginPath();
    for(let x=0;x<w;x++){const y=h/2-(active?Math.sin(theta+(x/w-1)*Math.PI*4)*44:0);x?ctx.lineTo(x,y):ctx.moveTo(x,y);}
    ctx.stroke();ctx.fillStyle='#176c55';ctx.beginPath();ctx.arc(w-4,h/2-(active?Math.sin(theta)*44:0),4,0,Math.PI*2);ctx.fill();
    $('signal-state').textContent=active?'Từ thông thay đổi khi rotor quay':'Tách cụm · dừng minh họa phát điện';
  }
  const calloutDefinitions=[
    {id:'coil_01',text:'Cuộn dây stator',sub:'Đứng yên',x:.10,y:.35},
    {id:'rotor',text:'Rotor nam châm',sub:'Quay cùng trục',x:.66,y:.24},
    {id:'shaft',text:'Trục dẫn động',sub:'Cơ năng đầu vào',x:.70,y:.70}
  ];
  const calloutElements=calloutDefinitions.map(d=>{
    const e=document.createElement('div');e.className='callout';e.textContent=d.text;
    const small=document.createElement('small');small.textContent=d.sub;e.append(small);$('callouts').append(e);return e;
  });
  function labels(){
    const w=viewport.clientWidth,h=viewport.clientHeight;const paths=[];
    for(let i=0;i<calloutDefinitions.length;i++){
      const d=calloutDefinitions[i],el=calloutElements[i];
      const p=assembly.nodes.get(d.id).localToWorld(new THREE.Vector3(...partData.get(d.id).anchor)).project(camera);
      const hidden=state.cut<.1&&state.explode<.1||p.z>1||p.z< -1||Math.abs(p.x)>1||Math.abs(p.y)>1;
      el.hidden=hidden;if(hidden)continue;
      const x=THREE.MathUtils.clamp(d.x*w,12,w-el.offsetWidth-12),y=d.y*h;
      el.style.left=`${x}px`;el.style.top=`${y}px`;
      const px=(p.x+1)*w/2,py=(1-p.y)*h/2,ex=x+el.offsetWidth/2,ey=y+el.offsetHeight/2;
      paths.push(`<path d="M${px},${py} L${ex},${ey}"/><circle cx="${px}" cy="${py}" r="3.5"/>`);
    }
    $('leaders').innerHTML=paths.join('');
  }
  function render(){
    const t=state.time,view=state.manualView??modeAt(t);
    if(state.manualView){state.cut=view==='cutaway'?1:0;state.explode=view==='exploded'?1:0;}
    else{
      state.cut=smooth(3,5,t)*(1-smooth(14,15,t));
      state.explode=smooth(14,17,t)*(1-smooth(20,23,t));
    }
    // Rotor is stationary during disassembly, with no jumps on reassembly.
    const rotationTime=state.manualView==='exploded'?14:state.manualView?t:Math.min(t,14)+Math.max(0,t-23);
    for(const p of blueprint.parts){
      const node=assembly.nodes.get(p.id),base=assembly.base.get(p.id);
      node.position.copy(base.position);node.quaternion.copy(base.quaternion);
      if(p.explode)node.position.addScaledVector(new THREE.Vector3(...p.explode),state.explode);
      if(p.motion){
        const angle=rotationTime*p.motion.radians_per_second;
        node.rotateOnAxis(new THREE.Vector3(...p.motion.axis),angle);
        if(p.id===blueprint.signal.rotor_id)state.angle=angle;
      }
      const active=p.id===state.selected||(state.selected==='coil_10'&&p.category==='winding')||(state.selected==='rotor'&&p.category==='magnet');
      const mats=new Set();for(const child of node.children)if(child.isMesh)mats.add(child.material);
      for(const m of mats){
        plane.constant=2.5+2.6*(1-state.cut);
        m.clippingPlanes=p.section&&state.cut>.001?[plane]:null;m.clipShadows=true;
        m.emissive.set(active?'#94703c':'#000000');m.emissiveIntensity=active?.16:0;
      }
    }
    assembly.root.updateMatrixWorld(true);
    renderer.render(scene,camera);labels();drawSignal();
    const title=view==='assembled'?'Toàn bộ cụm máy':view==='exploded'?'Tách các cụm để quan sát':'Quan sát bên trong';
    $('scene-title').textContent=title;$('timeline').value=String(t);
    $('time').textContent=`00:${Math.floor(t).toString().padStart(2,'0')} / 00:24`;
    document.querySelectorAll('[data-view]').forEach(b=>{b.classList.toggle('active',b.dataset.view===view);b.setAttribute('aria-pressed',String(b.dataset.view===view));});
    const step=t<3?0:t<8?1:t<14?2:3;
    document.querySelectorAll('[data-time]').forEach((b,i)=>b.classList.toggle('active',i===step));
    dirty=false;
  }
  function select(id){
    if(!assembly.nodes.has(id))return;
    state.selected=id;const p=partData.get(id);$('part-title').textContent=p.label;$('part-description').textContent=p.description;
    document.querySelectorAll('[data-part]').forEach(b=>{b.classList.toggle('active',b.dataset.part===id);b.setAttribute('aria-pressed',String(b.dataset.part===id));});
    dirty=true;
  }
  const list=[['housing','Vỏ & chân đế','#428d83'],['stator','Lõi thép stator','#7f9192'],['coil_10','Cuộn dây đồng','#ce8747'],['rotor','Rotor & nam châm','#cb6e5a'],['shaft','Trục dẫn động','#91a6aa'],['front_cover','Nắp máy & ổ đỡ','#678e87']];
  list.forEach(([id,label,color],i)=>{
    const b=document.createElement('button');b.className='part';b.dataset.part=id;
    b.innerHTML=`<span class="number">0${i+1}</span><span class="name">${label}</span><span class="swatch" style="background:${color}"></span>`;
    b.addEventListener('click',()=>select(id));$('parts').append(b);
  });
  function play(value){state.playing=value;previousStamp=null;$('play').textContent=value?'Ⅱ':'▶';$('play').setAttribute('aria-label',value?'Tạm dừng trình diễn':'Phát trình diễn');}
  function seek(t,{manualView=null,resetCamera=true}={}){
    state.time=THREE.MathUtils.clamp(Number(t)||0,0,24);state.manualView=manualView;
    if(resetCamera)cameraMode(manualView??modeAt(state.time));
    render();return inspect();
  }
  function inspect(){
    let hash=2166136261;const pixels=renderer.domElement.toDataURL();
    for(let i=0;i<pixels.length;i++)hash=Math.imul(hash^pixels.charCodeAt(i),16777619);
    return {time:state.time,angle:state.angle,cut:state.cut,explode:state.explode,hash:(hash>>>0).toString(16),
      triangles:renderer.info.render.triangles,webglError:renderer.getContext().getError(),
      parts:Object.fromEntries([...assembly.nodes].map(([id,n])=>[id,{position:n.position.toArray(),quaternion:n.quaternion.toArray()}]))};
  }
  document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>{play(false);seek(state.time,{manualView:b.dataset.view});}));
  document.querySelectorAll('[data-time]').forEach(b=>b.addEventListener('click',()=>{play(false);seek(Number(b.dataset.time));}));
  $('timeline').addEventListener('input',e=>{play(false);seek(Number(e.target.value));});
  $('play').addEventListener('click',()=>{
    if(!state.playing){if(state.time>=24||state.manualView){state.time=0;cameraMode('assembled');}state.manualView=null;}
    play(!state.playing);dirty=true;
  });
  $('speed').addEventListener('click',()=>{state.speed=state.speed===1?2:state.speed===2?.5:1;$('speed').textContent=`${state.speed}×`;});
  $('reset').addEventListener('click',()=>{cameraMode(state.manualView??modeAt(state.time));dirty=true;});
  controls.addEventListener('change',()=>{dirty=true;});
  let pointerStart=null;
  renderer.domElement.addEventListener('pointerdown',e=>{pointerStart=[e.clientX,e.clientY];});
  renderer.domElement.addEventListener('pointerup',e=>{
    if(!pointerStart||Math.hypot(e.clientX-pointerStart[0],e.clientY-pointerStart[1])>5)return;
    const r=renderer.domElement.getBoundingClientRect(),ray=new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2((e.clientX-r.left)/r.width*2-1,1-(e.clientY-r.top)/r.height*2),camera);
    const hit=ray.intersectObjects(assembly.meshList,false).find(hit=>!hit.object.material.clippingPlanes?.some(p=>p.distanceToPoint(hit.point)<0));
    if(hit)select(hit.object.userData.partId);
  });
  const resize=new ResizeObserver(()=>{renderer.setSize(viewport.clientWidth,viewport.clientHeight,false);camera.aspect=viewport.clientWidth/viewport.clientHeight;camera.updateProjectionMatrix();dirty=true;});resize.observe(viewport);
  renderer.domElement.addEventListener('webglcontextlost',e=>{e.preventDefault();play(false);showError('Mất WebGL. Tải lại preview để tiếp tục.');});
  function tick(stamp){
    if(state.playing){
      if(previousStamp!==null)state.time=Math.min(24,state.time+Math.min((stamp-previousStamp)/1000,.1)*state.speed);
      previousStamp=stamp;
      const view=modeAt(state.time);if(lastCameraMode!==view)cameraMode(view);
      if(state.time>=24)play(false);dirty=true;
    }
    if(dirty)render();requestAnimationFrame(tick);
  }
  select('rotor');cameraMode('cutaway');
  renderer.setSize(viewport.clientWidth,viewport.clientHeight,false);camera.aspect=viewport.clientWidth/viewport.clientHeight;camera.updateProjectionMatrix();
  render();$('loading').remove();
  window.generatorDemo={seek,inspect,select,blueprint,play,get time(){return state.time;},setView:view=>seek(state.time,{manualView:view})};
  window.__previewReady=true;requestAnimationFrame(tick);
}
function showError(message){const e=document.createElement('div');e.className='error';e.textContent=`Không thể mở preview 3D: ${message}`;$('viewport').append(e);window.__previewError=String(message);}
try{boot();}catch(error){console.error(error);showError(error.message);}
