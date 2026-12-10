import * as THREE from 'three';

// Data-only toolkit. Neither the subject nor its part IDs influence builders.
function geometry(g){
  const n=g.segments??32;
  switch(g.type){
    case 'box':return new THREE.BoxGeometry(...g.size);
    case 'cylinder':return new THREE.CylinderGeometry(g.radius_top??g.radius,g.radius,g.length,n);
    case 'cone':return new THREE.ConeGeometry(g.radius,g.length,n);
    case 'sphere':return new THREE.SphereGeometry(g.radius,n,Math.max(8,n/2));
    case 'torus':return new THREE.TorusGeometry(g.radius,g.tube,8,n,g.sweep??Math.PI*2);
    case 'capsule':return new THREE.CapsuleGeometry(g.radius,g.length,8,n);
    case 'lathe':return new THREE.LatheGeometry(g.profile.map(p=>new THREE.Vector2(...p)),n,g.start??0,g.sweep??Math.PI*2);
    case 'tube':{
      const curve=new THREE.CatmullRomCurve3(g.points.map(p=>new THREE.Vector3(...p)),g.closed??false,'centripetal');
      return new THREE.TubeGeometry(curve,Math.max(48,g.points.length*2),g.radius,6,g.closed??false);
    }
    case 'extrude':{
      const shape=new THREE.Shape(g.profile.map(p=>new THREE.Vector2(...p)));shape.closePath();
      return new THREE.ExtrudeGeometry(shape,{depth:g.depth,bevelEnabled:false,curveSegments:n}).translate(0,0,-g.depth/2);
    }
    case 'annular_sector':{
      const {inner,outer,depth,start=0,sweep=Math.PI*2}=g;
      const shape=new THREE.Shape();
      if(sweep>=Math.PI*2-.00001){
        shape.absarc(0,0,outer,0,Math.PI*2,false);
        const hole=new THREE.Path();hole.absarc(0,0,inner,0,Math.PI*2,true);shape.holes.push(hole);
      }else{
        shape.moveTo(outer*Math.cos(start),outer*Math.sin(start));
        shape.absarc(0,0,outer,start,start+sweep,false);
        shape.lineTo(inner*Math.cos(start+sweep),inner*Math.sin(start+sweep));
        shape.absarc(0,0,inner,start+sweep,start,true);shape.closePath();
      }
      return new THREE.ExtrudeGeometry(shape,{depth,bevelEnabled:false,curveSegments:n}).translate(0,0,-depth/2);
    }
    default:throw Error('Unsupported geometry '+g.type);
  }
}

export function buildAssembly(data){
  const root=new THREE.Group();root.name='ASSEMBLY';
  const nodes=new Map(),cache=new Map();let meshes=0,triangles=0;
  for(const p of data.parts){
    const node=new THREE.Group();node.name=p.id;node.position.fromArray(p.position??[0,0,0]);node.rotation.set(...(p.rotation??[0,0,0]));
    node.userData={label:p.label};
    const materials=new Map();
    for(const m of p.meshes){
      const key=JSON.stringify(m.geometry);
      if(!cache.has(key))cache.set(key,geometry(m.geometry));
      const geo=cache.get(key);const position=geo.getAttribute('position');
      if(!position?.count||!Array.from(position.array).every(Number.isFinite))throw Error(p.id+': invalid geometry');
      if(!materials.has(m.material)){
        const spec=data.materials[m.material];
        materials.set(m.material,new THREE.MeshStandardMaterial({...spec,transparent:spec.opacity<1,side:THREE.DoubleSide}));
      }
      const count=m.repeat?.count??1;
      for(let i=0;i<count;i++){
        meshes++;triangles+=(geo.index?.count??position.count)/3;
        if(meshes>1500||triangles>600000)throw Error('Geometry budget exceeded (1500 meshes / 600000 triangles)');
        const item=new THREE.Mesh(geo,materials.get(m.material));
        item.position.fromArray(m.position??[0,0,0]);item.rotation.set(...(m.rotation??[0,0,0]));item.scale.fromArray(m.scale??[1,1,1]);
        if(m.repeat){
          const q=new THREE.Quaternion().setFromEuler(new THREE.Euler(...m.repeat.rotation.map(x=>x*i)));
          item.position.applyQuaternion(q).addScaledVector(new THREE.Vector3(...m.repeat.offset),i);item.quaternion.premultiply(q);
        }
        item.castShadow=true;item.receiveShadow=true;node.add(item);
      }
    }
    nodes.set(p.id,node);
  }
  for(const p of data.parts)(p.parent?nodes.get(p.parent):root).add(nodes.get(p.id));
  root.updateMatrixWorld(true);
  const box=new THREE.Box3().setFromObject(root);
  if(box.isEmpty()||!Number.isFinite(box.min.length()+box.max.length())||box.getSize(new THREE.Vector3()).length()>10000)throw Error('Empty or excessively large assembly');
  const parts={};
  for(const p of data.parts){
    const node=nodes.get(p.id),inverse=node.matrixWorld.clone().invert(),localBox=new THREE.Box3();
    node.traverse(n=>{
      if(!n.isMesh)return;n.geometry.computeBoundingBox();
      localBox.union(n.geometry.boundingBox.clone().applyMatrix4(inverse.clone().multiply(n.matrixWorld)));
    });
    if(localBox.isEmpty())throw Error(p.id+': logical part has no geometry or descendants');
    const axis=new THREE.Vector3(...p.section_axis),projections=[];
    for(const x of [localBox.min.x,localBox.max.x])for(const y of [localBox.min.y,localBox.max.y])for(const z of [localBox.min.z,localBox.max.z])projections.push(axis.dot(new THREE.Vector3(x,y,z)));
    parts[p.id]={...p,node:p.id,anchor:p.anchor??localBox.getCenter(new THREE.Vector3()).toArray(),
      bounds:{min:localBox.min.toArray(),max:localBox.max.toArray()},section_range:[Math.min(...projections),Math.max(...projections)]};
    delete parts[p.id].meshes;
  }
  return {root,nodes,parts,meshes,triangles,bounds:{min:box.min.toArray(),max:box.max.toArray(),center:box.getCenter(new THREE.Vector3()).toArray(),radius:box.getBoundingSphere(new THREE.Sphere()).radius}};
}
