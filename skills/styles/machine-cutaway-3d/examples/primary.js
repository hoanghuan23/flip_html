import {AmbientLight, BoxGeometry, CatmullRomCurve3, Color, CylinderGeometry, DirectionalLight,
  ExtrudeGeometry, Group, Mesh, MeshBasicMaterial, MeshStandardMaterial, Shape, SphereGeometry,
  TorusGeometry, TubeGeometry, Vector3} from 'three';

export default stage => {
  const {scene, camera, duration} = stage;
  const metal = (color, metalness, roughness) => new MeshStandardMaterial({color, metalness, roughness});
  const enamel = metal('#eba944', .28, .31), steel = metal('#bfcbd3', .82, .24);
  const housing = metal('#3b484b', .52, .36), bore = metal('#626f76', .75, .31);
  scene.background = new Color('#161d23');
  stage.studio(1.15);
  const key = new DirectionalLight('#fef1d8', 2.15);
  key.position.set(-4, 7, 5);
  const fill = new DirectionalLight('#8dccff', 1.25);
  fill.position.set(5, 3, -4);
  scene.add(key, fill, new AmbientLight('#bdd3e7', .6));
  const machine = stage.subject('pump', new Group());
  machine.position.set(.55, 0, 0);
  scene.add(machine);

  const sleeve = (radius, thickness, depth, start, end, material) => {
    const shape = new Shape();
    for (let i = 0; i <= 72; i++) {
      const a = start + (end - start) * i / 72;
      if (!i) shape.moveTo(Math.cos(a)*radius, Math.sin(a)*radius);
      else shape.lineTo(Math.cos(a)*radius, Math.sin(a)*radius);
    }
    for (let i = 72; i >= 0; i--) {
      const a = start + (end - start) * i / 72;
      shape.lineTo(Math.cos(a)*(radius-thickness), Math.sin(a)*(radius-thickness));
    }
    shape.closePath();
    return new Mesh(new ExtrudeGeometry(shape, {
      depth, bevelEnabled: true, bevelThickness: .025, bevelSize: .025, bevelSegments: 2,
    }), material);
  };
  const cylinder = (r, z, length, material, sides = 56) => {
    const mesh = new Mesh(new CylinderGeometry(r, r, length, sides), material);
    mesh.rotation.x = Math.PI/2;
    mesh.position.z = z;
    return mesh;
  };
  const base = new Mesh(new BoxGeometry(2.7,.25,2.1), housing);
  base.position.set(0,-1.67,-.55);
  machine.add(base);
  const volute = sleeve(1.57, .24, .52, .04, Math.PI*1.98, enamel);
  volute.position.z = -.84;
  machine.add(volute, cylinder(1.52,-.88,.18,housing));
  const shaft = cylinder(.176,-1.26,1.85,steel);
  machine.add(shaft, cylinder(.56,-1.42,.50,housing));
  for (let i=0;i<14;i++) {
    const a = i * stage.tau / 14;
    const bolt = cylinder(.075,-.25,.11,steel,6);
    bolt.position.set(Math.cos(a)*1.47,Math.sin(a)*1.47,-.25);
    machine.add(bolt);
  }
  const rotor = stage.model('impeller');
  rotor.position.z = -.66;
  machine.add(rotor);
  const backRing = new Mesh(new TorusGeometry(1.12,.058,16,72),bore);
  backRing.position.z = -.40;
  machine.add(backRing);
  const cover = new Group();
  cover.add(sleeve(1.52,.38,.24,-.06,Math.PI*1.13,enamel));
  const throat = sleeve(.43,.105,.64,.04,Math.PI*1.99,bore);
  throat.position.z = .05;
  cover.add(throat);
  const flange = sleeve(.60,.19,.17,.06,Math.PI*1.98,steel);
  flange.position.z = .58;
  cover.add(flange);
  for (let i=0;i<8;i++) {
    const bolt = cylinder(.048,.77,.088,steel,6);
    bolt.position.set(.52*Math.cos(i*stage.tau/8),.52*Math.sin(i*stage.tau/8),.77);
    cover.add(bolt);
  }
  machine.add(cover);
  const outlet = sleeve(.42,.10,.59,.025,Math.PI*1.99,housing);
  outlet.rotation.x = -Math.PI/2;
  outlet.position.set(.93,1.05,-.57);
  const outletFlange = new Mesh(new TorusGeometry(.48,.10,16,50),enamel);
  outletFlange.rotation.x = -Math.PI/2;
  outletFlange.position.set(.93,1.63,-.57);
  machine.add(outlet,outletFlange);

  const flow = new CatmullRomCurve3([new Vector3(0,0,.5),new Vector3(0,0,-.51),
    new Vector3(.42,.30,-.48),new Vector3(.87,.72,-.45),new Vector3(.93,1.58,-.54)]);
  const path = new Mesh(new TubeGeometry(flow,48,.022,8,false),
    new MeshBasicMaterial({color:'#56c8bd',transparent:true,opacity:.35}));
  machine.add(path);
  const droplets = Array.from({length: 9}, () => {
    const point = new Mesh(new SphereGeometry(.043,12,8), new MeshBasicMaterial({color:'#9fffe8'}));
    machine.add(point);
    return point;
  });
  const leader = (anchor, x, y, text, color) => {
    const p = stage.project(machine.localToWorld(anchor.clone()));
    if (!p.visible || p.x < 200 || p.x > 1780 || p.y < 160 || p.y > 930) return;
    stage.line([[p.x,p.y],[p.x+(x<p.x?-55:55),y],[x,y]],{color,size:2,alpha:.82});
    stage.label(text,x + (x<p.x?-10:10),y+9,{size:32,align:x<p.x?'right':'left',color});
  };
  return t => {
    const u = t/duration;
    const split = stage.smooth(.13,.55,u);
    const showFlow = stage.smooth(.56,.74,u);
    cover.position.set(1.0*split,-.38*split,.11+.83*split);
    cover.rotation.y = .35*split;
    rotor.rotation.z = -t*(1.95+showFlow*.9);
    rotor.position.z = -.66 + .20*split;
    camera.position.set(4.25-2.55*split,2.45-.63*split,8.6-.88*split);
    camera.lookAt(.20,.10,-.1);
    path.visible = showFlow > .02;
    droplets.forEach((point,i) => {
      point.visible = showFlow > .07;
      point.position.copy(flow.getPoint((i*.112+t*.40)%1));
      point.scale.setScalar(showFlow);
    });
    stage.label('Bơm ly tâm',102,146,{size:83,weight:780,color:'#fff3de'});
    stage.label('Mặt cắt minh họa',107,200,{size:30,color:'#9fadaf'});
    if (split > .36) {
      leader(new Vector3(.30,.32,-.44),410,445,'Bánh công tác','#a6eee2');
      leader(new Vector3(.93,1.59,-.57),1450,310,'Cửa ra','#eed0a6');
    }
    if (split > .76) leader(cover.position.clone().add(new Vector3(0,0,.51)),1435,740,'Cửa hút','#f4ede0');
  };
};
