/** Reproducible asset preparation. Input: pinned tevy CC0 GLB; output: self-contained GLB + catalog. */
import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import * as THREE from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {GLTFExporter} from 'three/addons/exporters/GLTFExporter.js';
import {MeshoptDecoder} from 'three/addons/libs/meshopt_decoder.module.js';

globalThis.FileReader = class {
  async readAsArrayBuffer(blob) {this.result = await blob.arrayBuffer(); this.onloadend?.();}
  async readAsDataURL(blob) {this.result = `data:${blob.type};base64,${Buffer.from(await blob.arrayBuffer()).toString('base64')}`; this.onloadend?.();}
};
const root = path.resolve(import.meta.dirname, '../..');
const input = process.argv[2] || path.join(root, 'assets/models/diesel-electric/source.glb');
const output = path.join(root, 'assets/models/diesel-electric');
await fs.mkdir(output, {recursive:true});
const original = await fs.readFile(input);
const sourceHash = crypto.createHash('sha256').update(original).digest('hex');
// Geometry and base colours are retained; source KTX textures are removed so the
// teaching asset needs no remote decoder/texture worker in preview or export.
const jsonLength = original.readUInt32LE(12);
const document = JSON.parse(original.subarray(20, 20 + jsonLength).toString());
for (const mat of document.materials) {
  delete mat.normalTexture; delete mat.occlusionTexture; delete mat.emissiveTexture;
  if (mat.pbrMetallicRoughness) {
    delete mat.pbrMetallicRoughness.baseColorTexture;
    delete mat.pbrMetallicRoughness.metallicRoughnessTexture;
  }
}
delete document.images; delete document.textures; delete document.samplers;
document.extensionsRequired = document.extensionsRequired.filter(x => x !== 'KHR_texture_basisu');
document.extensionsUsed = document.extensionsUsed.filter(x => x !== 'KHR_texture_basisu');
const encoded = Buffer.from(JSON.stringify(document));
const padded = Buffer.concat([encoded, Buffer.alloc((4-encoded.length%4)%4, 32)]);
const bin = original.subarray(20 + jsonLength);
const header = Buffer.alloc(20); header.write('glTF'); header.writeUInt32LE(2,4);
header.writeUInt32LE(20 + padded.length + bin.length,8); header.writeUInt32LE(padded.length,12); header.writeUInt32LE(0x4e4f534a,16);
const bytes = Buffer.concat([header,padded,bin]);
const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
const source = (await loader.parseAsync(bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength), '')).scene;
source.updateMatrixWorld(true);
const scene = new THREE.Scene(); const train = new THREE.Group(); train.name='TRAIN';scene.add(train);
const parts = {};
function part(id,label,anchor,explode=[0,0,0],parent=train) {
  const group=new THREE.Group(); group.name=id;parent.add(group);
  parts[id]={label,node:id,anchor,explode,axis:[1,0,0]};return group;
}
const chassis=part('CHASSIS','Khung gầm',[0,2,0]);
const cabin=part('CABIN','Buồng lái',[0,3.5,5.6],[0,1,3]);
const roof=part('ROOF','Mái khoang máy',[0,4.3,-2],[0,3.2,0]);
const shellL=part('SHELL_LEFT','Vỏ trái',[-1.5,3.3,-1],[-3.5,.3,0]);
const shellR=part('SHELL_RIGHT','Vỏ phải',[1.5,3.3,-1],[3.5,.3,0]);
const shellMats=new Map();
function plainMaterial(material) {
  if(!shellMats.has(material.uuid)) shellMats.set(material.uuid,new THREE.MeshStandardMaterial({
    color:material.color || '#365e59', metalness:.35,roughness:.55,side:THREE.DoubleSide}));
  return shellMats.get(material.uuid);
}
// Partition the source body by triangle centroid, keeping its actual geometry.
const body=source.getObjectByName('body');
const geom=body.geometry.index?body.geometry.toNonIndexed():body.geometry.clone();
const rawPositions=geom.getAttribute('position');
geom.setAttribute('position',new THREE.Float32BufferAttribute(Array.from({length:rawPositions.count},(_,i)=>[
  rawPositions.getX(i),rawPositions.getY(i),rawPositions.getZ(i)]).flat(),3));
geom.applyMatrix4(body.matrixWorld);
const positions=geom.getAttribute('position');const buckets=new Map([[chassis,[]],[cabin,[]],[roof,[]],[shellL,[]],[shellR,[]]]);
const bounds=new THREE.Box3().setFromBufferAttribute(positions);
console.error('Source body bounds:',bounds.min.toArray(),bounds.max.toArray());
for(let i=0;i<positions.count;i+=3){
  const p=new THREE.Vector3();for(let j=0;j<3;j++)p.add(new THREE.Vector3().fromBufferAttribute(positions,i+j));p.multiplyScalar(1/3);
  const group=p.y<2.3?chassis:p.z>3.65?cabin:p.y>4.05?roof:p.x<0?shellL:shellR;
  for(let j=0;j<3;j++)buckets.get(group).push(positions.getX(i+j),positions.getY(i+j),positions.getZ(i+j));
}
for(const [group,coords]of buckets){if(!coords.length)throw Error(`Empty partition ${group.name}`);
 const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(coords,3));g.computeVertexNormals();
 const color=group===chassis?'#35424b':group===roof?'#607c7b':'#356867';
 group.add(new THREE.Mesh(g,new THREE.MeshStandardMaterial({color,metalness:.35,roughness:.6,side:THREE.DoubleSide})));
}
function worldClone(name,group){const obj=source.getObjectByName(name);if(!obj)throw Error(`Missing source ${name}`);
 const copy=obj.clone(true);obj.matrixWorld.decompose(copy.position,copy.quaternion,copy.scale);group.add(copy);
 copy.traverse(n=>{if(n.isMesh){n.material=Array.isArray(n.material)?n.material.map(plainMaterial):plainMaterial(n.material);}});return copy;}
worldClone('fittings',chassis);
for(const [number,z]of [[1,6],[2,-6]]){
 const bogie=part(`BOGIE_${number}`,`Bogie ${number}`,[0,1.5,z],[0,-.3,number===1?1:-1]);
 const undercarriage=worldClone(number===1?'bogie_front_mesh':'bogie_rear_mesh',bogie);
 undercarriage.traverse(n=>{if(n.isMesh)n.material=new THREE.MeshStandardMaterial({color:'#36444d',metalness:.5,roughness:.6});});
 for(let j=0;j<3;j++){
  const n=(number-1)*3+j+1;const wheel=part(`WHEELSET_${n}`,`Trục bánh ${n}`,[0,1.171,z+1.9-j*1.9],[0,0,0],bogie);
  const obj=source.getObjectByName(`wheelset_${n}`);wheel.position.setFromMatrixPosition(obj.matrixWorld);
  const copy=obj.children[0].clone(true);copy.traverse(n=>{if(n.isMesh)n.material=new THREE.MeshStandardMaterial({color:'#64747e',metalness:.65,roughness:.5});});wheel.add(copy);
  parts[`WHEELSET_${n}`].radius=.565;
 }
}
const mats={silver:new THREE.MeshStandardMaterial({color:'#adb9c2',metalness:.65,roughness:.42}),
 dark:new THREE.MeshStandardMaterial({color:'#263440',metalness:.5,roughness:.55}),
 engine:new THREE.MeshStandardMaterial({color:'#c08d3a',metalness:.5,roughness:.48}),
 blue:new THREE.MeshStandardMaterial({color:'#4283ab',metalness:.45,roughness:.45}),
 red:new THREE.MeshStandardMaterial({color:'#a44f40',metalness:.35,roughness:.5})};
function box(group,size,pos,mat='silver'){const m=new THREE.Mesh(new THREE.BoxGeometry(...size),mats[mat]);m.position.set(...pos);group.add(m);return m;}
function cylinder(group,radius,length,pos,mat='silver',axis='z'){
 const m=new THREE.Mesh(new THREE.CylinderGeometry(radius,radius,length,24),mats[mat]);
 if(axis==='z')m.rotation.x=Math.PI/2;if(axis==='x')m.rotation.z=Math.PI/2;m.position.set(...pos);group.add(m);return m;}
function pipe(group,points,r=.045,mat='silver'){
 const curve=new THREE.CatmullRomCurve3(points.map(p=>new THREE.Vector3(...p)));
 const m=new THREE.Mesh(new THREE.TubeGeometry(curve,24,r,8,false),mats[mat]);group.add(m);
}
// Simplified, authored teaching internals; no manufacturer/exact-model claim.
const engine=part('DIESEL_ENGINE','Động cơ diesel',[0,3.25,-1],[0,1.4,0]);
box(engine,[1.7,.7,4.8],[0,2.75,-1],'engine');
for(let row=-1;row<=1;row+=2)for(let i=0;i<8;i++){
 const z=-3.1+i*.6;const head=box(engine,[.62,.55,.46],[row*.57,3.35,z],'engine');head.rotation.z=-row*.35;
 box(engine,[.7,.12,.52],[row*.57,3.69,z],'dark');
 pipe(engine,[[row*.85,3.36,z],[row*1.02,3.65,z],[row*.7,3.95,z]],.05);
}
for(const x of [-.84,.84])cylinder(engine,.095,4.7,[x,3.85,-1],'dark');
const shaft=part('CRANKSHAFT','Trục động cơ',[0,2.65,-1],[0,0,0],engine);
shaft.position.set(0,2.65,-1);parts.CRANKSHAFT.axis=[0,0,1];cylinder(shaft,.16,4.4,[0,0,0],'silver');
for(let i=0;i<8;i++){cylinder(shaft,.26,.12,[0,0,-2+i*.56],'dark');box(shaft,[.12,.6,.12],[0,.17,-2+i*.56],'engine');}
const gen=part('GENERATOR','Máy phát điện',[0,3.1,2.4],[0,1.3,1]);
cylinder(gen,.67,1.5,[0,3.05,2.45],'blue');for(let i=0;i<12;i++)cylinder(gen,.7,.035,[0,3.05,1.8+i*.12],'silver');
box(gen,[1.35,.16,1.5],[0,2.4,2.45],'dark');box(gen,[.6,.35,.5],[0,3.8,2.5],'blue');
const cool=part('COOLING','Hệ thống làm mát',[0,3.4,-6],[0,1.5,-1]);
box(cool,[2.2,1.25,1.6],[0,3.05,-6.2],'dark');
for(let i=0;i<17;i++)box(cool,[2.23,.035,1.63],[0,2.5+i*.07,-6.2]);
for(const z of [-6.6,-5.7]){cylinder(cool,.58,.12,[0,3.8,z],'dark','y');for(let i=0;i<6;i++){
 const blade=box(cool,[.18,.045,.95],[0,3.89,z],'silver');blade.rotation.y=i*Math.PI/3;}}
pipe(cool,[[.9,3.5,-6],[1.1,3.3,-4],[.85,3.2,-3.2]],.07,'blue');
const motors=part('TRACTION_MOTORS','Động cơ kéo',[0,1.25,6],[2,0,0]);
const gears=part('GEARBOX','Hộp số',[.7,1.2,6],[2.7,0,0]);
const brakes=part('BRAKES','Cơ cấu phanh',[1.15,1.2,6],[0,0,0]);parts.BRAKES.axis=[1,0,0];
for(const z of [7.9,6,4.1,-4.1,-6,-7.9]){
 cylinder(motors,.34,1.1,[0,1.32,z+.5],'blue','x');
 box(gears,[.32,.55,.66],[.6,1.2,z+.18],'engine');
 cylinder(gears,.22,.15,[.77,1.2,z],'silver','x');
 for(const side of [-1,1]){box(brakes,[.18,.32,.28],[side*.91,1.2,z+.5],'red');cylinder(brakes,.11,.45,[side*.82,1.2,z+.75],'silver');}
}
const fuel=part('FUEL_TANK','Thùng nhiên liệu',[0,1.3,0]);box(fuel,[2,1,4],[0,1.3,0],'dark');
const electric=part('ELECTRICAL','Tủ điều khiển điện',[0,3.1,4],[0,1,1]);box(electric,[1.8,1.3,.6],[0,3.05,3.8],'blue');
for(const x of [-.6,0,.6])pipe(electric,[[x,2.6,2.5],[x,2.15,2],[x,2.1,6]],.035,'red');
// Fit teaching internals inside the source's narrow long hood, including pipes.
for(const group of [engine,gen,cool,electric])group.scale.x=.72;
scene.traverse(n=>{if(n.isMesh){n.castShadow=true;n.receiveShadow=true;}});
const glb=Buffer.from(await new GLTFExporter().parseAsync(scene,{binary:true}));
await fs.writeFile(path.join(output,'diesel-electric.glb'),glb);
const catalog={version:1,id:'diesel-electric',name:'Đầu máy diesel-điện — mô hình giải thích',
 file:'assets/models/diesel-electric/diesel-electric.glb',sha256:crypto.createHash('sha256').update(glb).digest('hex'),
 source:{url:'https://tevy.dev/models/diesel-locomotive',download:'https://tevy.dev/models/diesel-locomotive/v1/lod0.glb',sha256:sourceHash,license:'CC0-1.0',author:'tevy.dev'},
 adaptation:'Source exterior partitioned; textures removed. Simplified teaching internals authored in prepare-diesel-model.mjs; not an engineering replica.',
 units:'meters',up:'Y',forward:'Z',wheelRadius:.565,sourceBounds:[bounds.min.toArray(),bounds.max.toArray()],
 capabilities:['drive','explode','section','highlight','rotate','brake'],parts};
await fs.writeFile(path.join(output,'catalog.json'),JSON.stringify(catalog,null,2)+'\n');
console.log(JSON.stringify({file:catalog.file,sha256:catalog.sha256,parts:Object.keys(parts).length,sourceBounds:catalog.sourceBounds}));
