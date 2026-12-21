import {AmbientLight, BoxGeometry, BufferGeometry, CatmullRomCurve3, Color, DirectionalLight, Group, Line,
  ExtrudeGeometry, LineBasicMaterial, Mesh, MeshBasicMaterial, MeshStandardMaterial, Shape, ShapeGeometry,
  SphereGeometry, TubeGeometry, Vector3} from 'three';

export default stage => {
  const {scene, camera, duration} = stage;
  scene.background = new Color('#102831');
  scene.add(new AmbientLight('#e5e0cd', 1.08));
  const sun = new DirectionalLight('#fff1cb', 2.1);
  sun.position.set(3, 5, 6);
  scene.add(sun);
  const world = new Group();
  world.position.x = .8;
  scene.add(world);
  world.add(stage.globe(2.35, {appearance:'relief',water:'#315466',ground:'#c9b893',
    shore:'#648388',grid:'#f1e5b93c'}));
  const points = [[-79.93, 9.36], [-79.91, 9.23], [-79.83, 9.12], [-79.61, 8.98], [-79.54, 8.89]];
  const route = points.slice(1).flatMap(([x,y], i) =>
    stage.globeArc(points[i][0], points[i][1], x, y, 2.405, .004, 10));
  const track = new Line(new BufferGeometry().setFromPoints(route), new LineBasicMaterial({color:'#5be0cd'}));
  world.add(track);
  const marker = stage.subject('channel', new Mesh(new SphereGeometry(.034, 14, 8), new MeshBasicMaterial({color:'#f4b764'})));
  world.add(marker);
  const center = stage.globePoint(-79.8, 9.1, 2.35);
  const view = stage.globePoint(-84, 12.1, 1);
  const tag = stage.globePoint(points[0][0], points[0][1], 2.42);
  const chart = new Group();
  const land = (outline, color, y) => {
    const shape = new Shape();
    outline.forEach(([x,z],i) => i ? shape.lineTo(x,-z) : shape.moveTo(x,-z));
    shape.closePath();
    const mesh = new Mesh(new ShapeGeometry(shape),new MeshStandardMaterial({color,roughness:.85}));
    mesh.rotation.x = -Math.PI/2;
    mesh.position.y = y;
    chart.add(mesh);
  };
  const centerline = x => -.62*Math.sin(x*.58)+.13*Math.sin(x*1.34);
  const halfWidth = x => .65 + Math.abs(x)*.11 + .11*Math.cos(x*1.5);
  for (const side of [-1,1]) {
    for (let level=0;level<5;level++) {
      const edge = Array.from({length:43},(_,i) => {
        const x = -5+i*10/42;
        return [x, centerline(x) + side*(halfWidth(x)+level*.086)];
      });
      land([...edge,[5,4*side],[-5,4*side]],
        ['#557881','#76928b','#a2a68b','#b7a984','#c5b38c'][level], .025+level*.017);
    }
  }
  const water = new Mesh(new BoxGeometry(10,.15,8),new MeshStandardMaterial({color:'#335868',roughness:.73}));
  water.position.y = -.07;
  chart.add(water);
  for (const side of [-1,1]) {
    for (let i=0;i<17;i++) {
      const curve = Array.from({length:49},(_,j) => {
        const x = -4.9+j*.20;
        return new Vector3(x,.095,centerline(x)+side*(halfWidth(x)+.38+i*.12+
          Math.sin(x*2.3+i*.51)*.06));
      });
      chart.add(new Line(new BufferGeometry().setFromPoints(curve),new LineBasicMaterial({
        color:i%4===0?'#746e59':'#9a8c69',transparent:true,opacity:i%4===0?.46:.28,
      })));
    }
  }
  const shipping = new CatmullRomCurve3(Array.from({length:23},(_,i) => {
    const x=-4.6+i*9.2/22;
    return new Vector3(x,.15,centerline(x));
  }));
  const lane = new Mesh(new TubeGeometry(shipping,72,.028,8,false),new MeshBasicMaterial({color:'#8afbda'}));
  chart.add(lane);
  const ship = new Group();
  const outline = new Shape();
  [[-.17,.38],[.17,.38],[.21,.20],[.21,-.35],[.13,-.48],[0,-.55],[-.13,-.48],[-.21,-.35],[-.21,.20]]
    .forEach(([x,z],i) => i?outline.lineTo(x,z):outline.moveTo(x,z));
  outline.closePath();
  const hull = new Mesh(new ExtrudeGeometry(outline,{depth:.11,bevelEnabled:true,bevelSize:.015,bevelThickness:.018,bevelSegments:1}),
    new MeshStandardMaterial({color:'#4b392d',roughness:.68}));
  hull.rotation.x = -Math.PI/2;
  ship.add(hull);
  const bridge = new Mesh(new BoxGeometry(.31,.15,.16),new MeshStandardMaterial({color:'#f4e7c9'}));
  bridge.position.set(0,.19,-.29);
  ship.add(bridge);
  const cargo = ['#bb8651','#526c71','#a25042'];
  for(let i=0;i<21;i++) {
    const load = new Mesh(new BoxGeometry(.106,.073,.063),
      new MeshStandardMaterial({color:cargo[(i+i%3)%3],roughness:.81}));
    load.position.set((i%3-1)*.115,.15,-.15+Math.floor(i/3)*.071);
    ship.add(load);
  }
  ship.add(new Line(new BufferGeometry().setFromPoints(
    [new Vector3(-.4,-.134,-1.43),new Vector3(-.15,-.125,-.48),new Vector3(.15,-.125,-.48),new Vector3(.4,-.134,-1.43)]),
    new LineBasicMaterial({color:'#9bb9b8',transparent:true,opacity:.58})));
  chart.add(ship);
  scene.add(chart);
  return t => {
    const a = stage.smooth(0, duration, t);
    const localChart = a > .61;
    world.visible = !localChart;
    chart.visible = localChart;
    if (localChart) {
      const drift = stage.smooth(.61,1,a);
      camera.position.set(4.3-2.8*drift,7.6-2.45*drift,7.75-1.3*drift);
      camera.lookAt(.2,.93,.03);
      const u = .12 + .86*drift;
      ship.position.copy(shipping.getPoint(u));
      const bearing = shipping.getTangent(u);
      ship.rotation.y = Math.atan2(bearing.x,bearing.z);
      stage.label('Qua eo đất Panama',104,142,{size:69,weight:780,color:'#fff0d1'});
      stage.label('Sơ đồ minh họa · địa hình giản lược',108,200,{size:30,color:'#d1dbcb'});
      const p = stage.project(ship.position);
      if (p.visible && p.x > 240 && p.x < 1490 && p.y > 280 && p.y < 880) {
        stage.line([[p.x,p.y],[p.x+85,p.y-65],[p.x+164,p.y-65]],{color:'#f6c777',size:3});
        stage.label('Tàu qua kênh',p.x+180,p.y-55,{size:31,color:'#ffe1a6'});
      }
      stage.label('Bờ kênh', 150, 978, {size:28,color:'#e9d2a7'});
      stage.line([[295,968],[390,968]],{color:'#cbb58b',size:4});
      stage.label('Luồng tàu', 427, 978, {size:28,color:'#ddf8e8'});
      stage.line([[578,968],[675,968]],{color:'#83f9d8',size:4});
      return;
    }
    camera.position.copy(view).multiplyScalar(9 - 4.9*a).add(world.position);
    const look = new Vector3().copy(center).multiplyScalar(.16+.78*a).add(world.position);
    look.x -= .45 * (1-a) + .13 * a;
    camera.lookAt(look);
    marker.position.copy(route[Math.min(route.length-1, Math.floor(t/duration*route.length))]);
    const p = stage.project(world.localToWorld(tag.clone()));
    stage.label('KÊNH ĐÀO PANAMA', 96, 130, {size:62, color:'#f6e8c7', weight:800});
    stage.label('Đại Tây Dương ↔ Thái Bình Dương', 100, 207, {size:29, color:'#b1cfc9'});
    if (a > .36 && p.visible && p.x > 360 && p.x < 1580 && p.y > 300 && p.y < 880) {
      stage.line([[p.x,p.y],[p.x-92,p.y-68],[p.x-202,p.y-68]], {color:'#f4b764', size:3, alpha:a});
      stage.label('Colón', p.x-211, p.y-58, {align:'right', size:33, color:'#f4b764', alpha:a});
    }
    stage.label('Đường bờ tổng quát · tuyến kênh minh họa', 100, 995, {size:26, color:'#d5dfcf'});
  };
};
