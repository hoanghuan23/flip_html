import {AmbientLight, BufferGeometry, CatmullRomCurve3, Color, CylinderGeometry, DirectionalLight,
  Group, Line, LineBasicMaterial, Mesh, MeshBasicMaterial, MeshStandardMaterial, Points,
  PointsMaterial, SphereGeometry, TorusGeometry, TubeGeometry, Vector3} from 'three';

export default stage => {
  const {scene, camera, duration} = stage;
  stage.studio(.85);
  const key = new DirectionalLight('#c5e8ff', 2.3);
  key.position.set(4, 6, 3);
  const rim = new DirectionalLight('#71a8ff', 1.1);
  rim.position.set(-4, 1, -3);
  scene.add(new AmbientLight('#729cbd', .78), key, rim);
  const earth = new Group();
  earth.position.set(1.3,-.35,0);
  scene.add(earth);
  earth.add(stage.globe(2.33,{appearance:'orbital',water:'#193c68',ground:'#809e9a',
    shore:'#4b80a0',grid:'#91c4e539'}));
  const track = stage.globeArc(-9, 45, -21, 36, 2.375, .055, 64);
  const surfaceLink = new Mesh(new TubeGeometry(new CatmullRomCurve3(track),64,.012,8,false),
    new MeshBasicMaterial({color:'#e9a762'}));
  earth.add(surfaceLink);
  const signal = stage.subject('signal',new Mesh(new SphereGeometry(.043,20,14),
    new MeshBasicMaterial({color:'#ffe0af'})));
  earth.add(signal);
  for (const p of [track[0], track.at(-1)]) {
    const dot = new Mesh(new SphereGeometry(.046,16,10),new MeshBasicMaterial({color:'#82dcff'}));
    dot.position.copy(p);
    earth.add(dot);
  }
  const seeded = stage.rng(941);
  const stars = new Points(new BufferGeometry().setFromPoints(Array.from({length:220}, () =>
    new Vector3((seeded()-.5)*37,(seeded()-.5)*23,-14-seeded()*4))),
    new PointsMaterial({color:'#6f9bbf',size:.026,sizeAttenuation:true}));
  scene.add(stars);

  const cable = new Group();
  cable.rotation.set(.05,-.20,-.19);
  cable.position.set(.42,-.10,.12);
  scene.add(cable);
  const material = (color,metalness,roughness) => new MeshStandardMaterial({color,metalness,roughness});
  const sheath = material('#2e689b',.43,.29);
  const cableMaterial = material('#aeb8c4',.81,.32);
  const copper = material('#b1723d',.75,.27);
  const insulation = material('#cbd7e1',.28,.47);
  const glass = new MeshBasicMaterial({color:'#ffbf67'});
  const section = (r,length,mat) => {
    const mesh = new Mesh(new CylinderGeometry(r,r,length,56,1,true),mat);
    mesh.rotation.z = Math.PI/2;
    cable.add(mesh);
    return mesh;
  };
  const layer = (radius, width, material) => {
    const group = new Group();
    const side = section(radius,width,material);
    group.add(side);
    const edge = new Mesh(new TorusGeometry(radius,.018,12,56),material);
    edge.rotation.y = Math.PI/2;
    edge.position.x = width/2;
    group.add(edge);
    cable.add(group);
    return group;
  };
  const jacket = layer(.56,3.06,sheath), armor = layer(.49,3.19,cableMaterial);
  const liner = layer(.365,3.25,insulation), tube = layer(.228,3.25,copper);
  for (let i=0;i<14;i++) {
    const path = [];
    for (let j=0;j<=96;j++) {
      const a = i*stage.tau/14 + (j/96)*stage.tau*1.48;
      path.push(new Vector3((j/96-.5)*3.19,.477*Math.cos(a),.477*Math.sin(a)));
    }
    armor.add(new Mesh(new TubeGeometry(new CatmullRomCurve3(path),96,.018,5,false),cableMaterial));
  }
  for (let i=0;i<6;i++) {
    const a = i*stage.tau/6;
    const strand = section(.036,3.67,glass);
    strand.position.set(.48,.111*Math.cos(a),.111*Math.sin(a));
    const tip = new Mesh(new SphereGeometry(.04,12,8),new MeshBasicMaterial({color:'#ffe1a8'}));
    tip.position.set(2.32,strand.position.y,strand.position.z);
    cable.add(tip);
  }
  const light = new Mesh(new SphereGeometry(.071,16,12),new MeshBasicMaterial({color:'#fff4c3'}));
  cable.add(light);
  return t => {
    const u = stage.unit(t/duration);
    const cut = u >= .45;
    earth.visible = !cut;
    stars.visible = !cut;
    cable.visible = cut;
    scene.background = new Color(cut ? '#102033' : '#091828');
    if (!cut) {
      const s = stage.smooth(0,.45,u);
      camera.position.copy(stage.globePoint(-15-12*s,33+5*s,7.95-1.1*s)).add(earth.position);
      camera.lookAt(0,.0,.18);
      signal.position.copy(track[Math.min(track.length-1,Math.floor(track.length*s))]);
      stage.label('Mạng cảm biến',100,160,{size:76,weight:730,color:'#e9f4ff'});
      stage.label('dưới đáy biển',100,238,{size:69,weight:630,color:'#9ed5f3'});
      stage.label('Sơ đồ kết nối qua cáp quang',105,317,{size:30,color:'#d7e4ee'});
      const marker = stage.project(earth.localToWorld(signal.position.clone()));
      if (marker.x > 705 && marker.x < 1475 && marker.y > 190 && marker.y < 780 && marker.visible) {
        stage.line([[marker.x,marker.y],[marker.x+80,marker.y-75],[marker.x+160,marker.y-75]],{color:'#f3be72',size:2});
        stage.label('Tuyến minh họa',marker.x+171,marker.y-65,{size:29,color:'#f3be72'});
      }
    } else {
      const open = stage.smooth(.45,.77,u);
      jacket.position.x = -1.72*open;
      armor.position.x = -1.05*open;
      liner.position.x = -.44*open;
      tube.position.x = .21*open;
      light.position.set(-.7+3.0*stage.unit((u-.68)/.32),.10,.08);
      camera.position.set(3.9-1.42*open,2.75-.5*open,6.9-1.18*open);
      camera.lookAt(.25,.10,0);
      stage.label('Bên trong cáp quang',100,143,{size:73,weight:730,color:'#e9f4ff'});
      stage.label('Mặt cắt minh họa',106,204,{size:30,color:'#a4bed3'});
      if (open > .27) {
        const steel = stage.project(cable.localToWorld(new Vector3(.31,.49,0)));
        const core = stage.project(cable.localToWorld(new Vector3(2.29,.1,0)));
        if (steel.visible && steel.y > 265 && steel.y < 820) {
          stage.line([[steel.x,steel.y],[steel.x-65,steel.y-84],[420,steel.y-84]],{size:2,color:'#b5d2e7'});
          stage.label('Áo giáp thép',400,steel.y-73,{align:'right',size:29,color:'#b5d2e7'});
        }
        if (core.visible && core.x < 1740 && core.y > 250 && core.y < 880) {
          stage.line([[core.x,core.y],[core.x-12,core.y+66],[1480,core.y+66]],{size:2,color:'#ffc577'});
          stage.label('Sợi quang',1494,core.y+78,{size:29,color:'#ffc577'});
        }
      }
    }
  };
};
