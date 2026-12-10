import * as THREE from 'three';

// Geometry tools shared by browser preview and GLB export. No subject names.
function geometry(spec) {
  switch (spec.type) {
    case 'box': return new THREE.BoxGeometry(...spec.size);
    case 'cylinder': return new THREE.CylinderGeometry(spec.radius, spec.radius, spec.length, spec.segments ?? 48);
    case 'sphere': return new THREE.SphereGeometry(spec.radius, 24, 16);
    case 'tube': {
      const curve = new THREE.CatmullRomCurve3(spec.points.map(p => new THREE.Vector3(...p)), spec.closed, 'centripetal');
      return new THREE.TubeGeometry(curve, Math.max(48, spec.points.length * 2), spec.radius, 6, spec.closed);
    }
    case 'annular_sector': {
      const {inner, outer, depth, start=0, sweep=Math.PI*2} = spec;
      const shape = new THREE.Shape();
      if (sweep >= Math.PI*2-.00001) {
        shape.absarc(0, 0, outer, 0, Math.PI*2, false);
        const hole = new THREE.Path();hole.absarc(0, 0, inner, 0, Math.PI*2, true);shape.holes.push(hole);
      } else {
        shape.moveTo(outer*Math.cos(start), outer*Math.sin(start));
        shape.absarc(0, 0, outer, start, start+sweep, false);
        shape.lineTo(inner*Math.cos(start+sweep), inner*Math.sin(start+sweep));
        shape.absarc(0, 0, inner, start+sweep, start, true);shape.closePath();
      }
      const result = new THREE.ExtrudeGeometry(shape, {depth, bevelEnabled:false, curveSegments:32});
      return result.translate(0, 0, -depth/2);
    }
    default: throw new Error(`Unsupported geometry: ${spec.type}`);
  }
}

export function validateBlueprint(data) {
  if (data.version !== 'procedural-assembly-experiment-v1') throw new Error('Unsupported blueprint version');
  if (!Array.isArray(data.parts) || !data.parts.length || data.parts.length > 64) throw new Error('Expected 1–64 logical parts');
  const ids=new Set(data.parts.map(p=>p.id));
  if (ids.size!==data.parts.length) throw new Error('Duplicate part IDs');
  const byId=new Map(data.parts.map(p=>[p.id,p]));
  const finite=(x)=>typeof x==='number' && Number.isFinite(x);
  const vector=(v)=>Array.isArray(v) && v.length===3 && v.every(finite);
  const positive=(v)=>finite(v) && v>0;
  for (const p of data.parts) {
    const seen=new Set([p.id]);let next=p.parent;
    while(next) {if(!ids.has(next)||seen.has(next))throw new Error(`Invalid hierarchy: ${p.id}`);seen.add(next);next=byId.get(next).parent;}
    for(const key of ['position','rotation','explode','anchor']) if(p[key] && !vector(p[key]))throw new Error(`Invalid ${key}: ${p.id}`);
    if(p.motion && (!vector(p.motion.axis)||!finite(p.motion.radians_per_second)||Math.abs(Math.hypot(...p.motion.axis)-1)>1e-6))throw new Error('Invalid rotation axis');
    if(!Array.isArray(p.meshes)||p.meshes.length>256)throw new Error('Invalid mesh count');
    for (const m of p.meshes) {
      if(!data.materials[m.material]||!vector(m.position)||!vector(m.rotation))throw new Error(`Invalid mesh: ${p.id}`);
      const g=m.geometry;
      if(g.type==='box' && (!vector(g.size)||!g.size.every(positive)))throw new Error('Invalid box');
      if(g.type==='cylinder' && (!positive(g.radius)||!positive(g.length)||(g.segments!==undefined&&(!Number.isInteger(g.segments)||g.segments<3||g.segments>96))))throw new Error('Invalid cylinder');
      if(g.type==='sphere' && !positive(g.radius))throw new Error('Invalid sphere');
      if(g.type==='annular_sector' && (!positive(g.inner)||!positive(g.outer)||g.inner>=g.outer||!positive(g.depth)||!finite(g.start)||!positive(g.sweep)||g.sweep>Math.PI*2))throw new Error('Invalid sector');
      if(g.type==='tube' && (!positive(g.radius)||!Array.isArray(g.points)||g.points.length<4||g.points.length>128||!g.points.every(vector)))throw new Error('Invalid path');
      if(!['box','cylinder','sphere','annular_sector','tube'].includes(g.type))throw new Error('Unknown geometry');
    }
  }
  return true;
}

export function buildAssembly(data) {
  validateBlueprint(data);
  const root=new THREE.Group();root.name='ASSEMBLY';
  const nodes=new Map(), base=new Map(), meshList=[];
  const geometries=new Map();
  for(const p of data.parts){
    const node=new THREE.Group();node.name=p.id;
    node.position.fromArray(p.position??[0,0,0]);node.rotation.fromArray([...(p.rotation??[0,0,0]),'XYZ']);
    node.userData={label:p.label, description:p.description, partId:p.id};
    const materialCache=new Map();
    for(const m of p.meshes){
      const key=JSON.stringify(m.geometry);
      if(!geometries.has(key))geometries.set(key,geometry(m.geometry));
      if(!materialCache.has(m.material))materialCache.set(m.material,new THREE.MeshStandardMaterial({...data.materials[m.material],side:THREE.DoubleSide}));
      const item=new THREE.Mesh(geometries.get(key),materialCache.get(m.material));
      item.position.fromArray(m.position);item.rotation.set(...m.rotation);
      item.castShadow=true;item.receiveShadow=true;item.userData.partId=p.id;
      node.add(item);meshList.push(item);
    }
    nodes.set(p.id,node);base.set(p.id,{position:node.position.clone(),quaternion:node.quaternion.clone()});
  }
  for(const p of data.parts)(p.parent?nodes.get(p.parent):root).add(nodes.get(p.id));
  return {root,nodes,base,meshList};
}
