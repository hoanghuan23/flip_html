import * as THREE from 'three';

/** Local, repeatable rural railway scenery. No downloaded textures or frame-time randomness. */
function seeded(seed) {
  let state = seed >>> 0;
  return () => {state = (Math.imul(state, 1664525) + 1013904223) >>> 0; return state / 4294967296;};
}

function surfaceTexture(kind) {
  const random = seeded(kind === 'ballast' ? 7103 : kind === 'soil' ? 1091 : 8201);
  const canvas = document.createElement('canvas');canvas.width = canvas.height = 512;
  const ctx = canvas.getContext('2d');
  const gravel = kind === 'ballast',soil = kind === 'soil';
  ctx.fillStyle = gravel ? '#737773' : soil ? '#b49a77' : '#b7b181';ctx.fillRect(0, 0, 512, 512);
  for (let i = 0; i < (gravel ? 6500 : 18000); i++) {
    const x = random() * 512,y = random() * 512,v = random();
    if (gravel) {
      const size = 2 + random() * 8;
      ctx.fillStyle = ['#73766d','#8d9186','#a3a49a','#b6b6a6','#606659','#c1b9a1'][Math.floor(v * 6)];
      ctx.beginPath();ctx.ellipse(x, y, size, size * (.45 + random() * .5), random() * Math.PI, 0, Math.PI * 2);ctx.fill();
      ctx.fillStyle = '#d3d0bc';ctx.globalAlpha = .25;ctx.fillRect(x - size / 2, y - size / 3, size, 1);ctx.globalAlpha = 1;
    } else {
      ctx.fillStyle = soil ? ['#c4aa86','#978061','#d0bc97'][Math.floor(v * 3)] :
        ['#d5ca96','#a3a774','#c3bc87','#e1d5a5','#8f9b6d'][Math.floor(v * 5)];
      ctx.globalAlpha = .25 + random() * .5;
      ctx.fillRect(x, y, .5 + random() * 2, 1 + random() * (soil ? 4 : 8));ctx.globalAlpha = 1;
    }
  }
  const map = new THREE.CanvasTexture(canvas);
  map.wrapS = map.wrapT = THREE.RepeatWrapping;map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 8;return map;
}

function canopyGeometry() {
  const geometry = new THREE.IcosahedronGeometry(1, 2),positions = geometry.getAttribute('position');
  for (let i = 0; i < positions.count; i++) {
    const x = positions.getX(i),y = positions.getY(i),z = positions.getZ(i);
    const roughness = .91 + .12 * Math.sin(x * 23 + z * 17) * Math.cos(y * 19 - x * 7);
    positions.setXYZ(i, x * roughness, y * roughness, z * roughness);
  }
  // IcosahedronGeometry is unindexed: recomputing normals alone makes every
  // triangle flat. Radial normals keep the irregular crowns softly shaded.
  const normals = geometry.getAttribute('normal');
  for (let i = 0; i < positions.count; i++) {
    const normal = new THREE.Vector3().fromBufferAttribute(positions, i).normalize();
    normals.setXYZ(i, normal.x, normal.y, normal.z);
  }
  return geometry;
}

function leafTexture() {
  const random = seeded(942),canvas = document.createElement('canvas');canvas.width = canvas.height = 256;
  const ctx = canvas.getContext('2d');ctx.fillStyle = '#afb78a';ctx.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 2200; i++) {
    ctx.fillStyle = ['#ccd1a1','#94a574','#d9d5a1','#829664','#b8c08c'][Math.floor(random() * 5)];
    ctx.beginPath();ctx.ellipse(random() * 256, random() * 256, 1 + random() * 3, 1 + random() * 1.6, random() * 3.14, 0, Math.PI * 2);ctx.fill();
  }
  const texture = new THREE.CanvasTexture(canvas);texture.colorSpace = THREE.SRGBColorSpace;
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;texture.repeat.set(3, 3);return texture;
}

function foliageTexture() {
  const random = seeded(517),canvas = document.createElement('canvas');canvas.width = canvas.height = 128;
  const ctx = canvas.getContext('2d');
  ctx.strokeStyle = '#6d7149';ctx.lineWidth = 2;
  ctx.beginPath();ctx.moveTo(63, 120);ctx.quadraticCurveTo(57, 70, 67, 14);ctx.stroke();
  for (let i = 0; i < 32; i++) {
    const y = 16 + random() * 91,side = i % 2 ? 1 : -1,x = 64 + side * (9 + random() * 30);
    ctx.strokeStyle = '#6d7149';ctx.lineWidth = 1;
    ctx.beginPath();ctx.moveTo(64, y + 8);ctx.lineTo(x, y);ctx.stroke();
    ctx.fillStyle = ['#a7b680','#809d62','#bdc496','#6b8b52','#9caf78'][i % 5];
    ctx.beginPath();ctx.ellipse(x, y, 6 + random() * 5, 3 + random() * 3, side * -.7, 0, Math.PI * 2);ctx.fill();
  }
  const texture = new THREE.CanvasTexture(canvas);texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;return texture;
}

function terrainHeight(x, z) {
  // Flat wheel/rail contact zone; broad, shallow undulations beyond the verge.
  const fade = THREE.MathUtils.smoothstep(Math.abs(x), 5, 35);
  return -.22 + fade * (.42 * Math.sin(x * .026 + z * .011) + .27 * Math.cos(z * .024 - x * .013));
}

function trackX(z) {
  const distance = Math.max(0, Math.abs(z) - 110);
  return Math.sign(z) * distance * distance * .0008;
}

function ribbon(width, length, segments, height, material) {
  const positions = [],uvs = [],indices = [];
  for (let i = 0; i <= segments; i++) {
    const z = -length / 2 + length * i / segments;
    positions.push(trackX(z) - width / 2, height, z, trackX(z) + width / 2, height, z);
    uvs.push(0, i / segments, 1, i / segments);
    if (i < segments) {const n = i * 2;indices.push(n, n + 2, n + 1, n + 1, n + 2, n + 3);}
  }
  const geometry = new THREE.BufferGeometry();geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));geometry.setIndex(indices);geometry.computeVertexNormals();
  const mesh = new THREE.Mesh(geometry, material);mesh.receiveShadow = true;return mesh;
}

function railGeometry(offset, length) {
  // Foot, web and polished head form an actual rail profile in close shots.
  const shape = new THREE.Shape();
  shape.moveTo(-.065, 0);shape.lineTo(.065, 0);shape.lineTo(.065, .018);shape.lineTo(.018, .027);
  shape.lineTo(.018, .065);shape.lineTo(.038, .078);shape.lineTo(.038, .105);
  shape.lineTo(-.038, .105);shape.lineTo(-.038, .078);shape.lineTo(-.018, .065);
  shape.lineTo(-.018, .027);shape.lineTo(-.065, .018);shape.closePath();
  const points = [];
  for (let i = 0; i <= 100; i++) {const z = -length / 2 + length * i / 100;points.push(new THREE.Vector3(trackX(z) + offset, .015, z));}
  return new THREE.ExtrudeGeometry(shape, {steps: 200, bevelEnabled: false, extrudePath: new THREE.CatmullRomCurve3(points)});
}

function grassGeometry() {
  const positions = [],colors = [];
  const random = seeded(361);
  for (let blade = 0; blade < 7; blade++) {
    const angle = random() * Math.PI * 2,w = .008 + random() * .008,h = .24 + random() * .34;
    const x = (random() - .5) * .24,z = (random() - .5) * .24;
    const dx = Math.cos(angle) * w,dz = Math.sin(angle) * w;
    const bendX = Math.sin(angle) * .09,bendZ = Math.cos(angle) * .09;
    positions.push(x - dx, 0, z - dz, x + dx, 0, z + dz, x + bendX, h, z + bendZ);
    colors.push(.38, .40, .18, .42, .43, .22, .86, .77, .43);
  }
  const geometry = new THREE.BufferGeometry();geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));geometry.computeVertexNormals();return geometry;
}

export function createRailEnvironment(scene, renderer) {
  const random = seeded(42139),transform = new THREE.Object3D();
  const group = new THREE.Group();group.name = 'rural-rail-environment';scene.add(group);
  const stats = {preset: 'rural-rail-v2',ballastStones: 0,grassTufts: 0,trees: 0,clouds: 0,utilityPoles: 0,buildings: 0};
  const material = (color, roughness = .88, extra = {}) => new THREE.MeshStandardMaterial({color,roughness,...extra});
  const add = (geometry, mat, position, parent = group) => {
    const mesh = new THREE.Mesh(geometry, mat);mesh.position.set(...position);mesh.receiveShadow = true;parent.add(mesh);return mesh;
  };
  const box = (size, position, mat, parent = group) => add(new THREE.BoxGeometry(...size), mat, position, parent);

  // Atmospheric sky has a pale horizon and a stronger blue overhead, not a flat clear colour.
  const sky = new THREE.Mesh(new THREE.SphereGeometry(900, 24, 16),new THREE.ShaderMaterial({
    side: THREE.BackSide,depthWrite: false,
    toneMapped: false,
    uniforms: {zenith: {value: new THREE.Color('#167ed0')},horizon: {value: new THREE.Color('#d8e4e6')}},
    vertexShader: 'varying vec3 vDirection; void main(){vDirection=position;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader: 'uniform vec3 zenith;uniform vec3 horizon;varying vec3 vDirection;void main(){float h=pow(max(normalize(vDirection).y,0.),.15);gl_FragColor=vec4(mix(horizon,zenith,h),1.);\n#include <colorspace_fragment>\n}'
  }));
  sky.frustumCulled = false;group.add(sky);
  scene.background = new THREE.Color('#a7c7d9');scene.fog = new THREE.FogExp2('#cbd4c7',.00125);

  const groundMap = surfaceTexture('grass');groundMap.repeat.set(110, 150);
  const groundMat = material('#e2d7b0', 1, {map: groundMap,bumpMap: groundMap,bumpScale: .045});
  const groundGeometry = new THREE.PlaneGeometry(1100, 1300, 90, 100);groundGeometry.rotateX(-Math.PI / 2);
  const groundPositions = groundGeometry.getAttribute('position');
  for (let i = 0; i < groundPositions.count; i++) groundPositions.setY(i, terrainHeight(groundPositions.getX(i), groundPositions.getZ(i)));
  groundGeometry.computeVertexNormals();add(groundGeometry, groundMat, [0, 0, 0]);

  // Agricultural plots extend to the horizon, with row texture and narrow earth lanes.
  const soilMap = surfaceTexture('soil');soilMap.repeat.set(16, 45);
  const fieldMap = surfaceTexture('grass');fieldMap.repeat.set(24, 60);
  const fieldColors = ['#c2b88c','#d6c69e','#bbc09a','#d4bd94','#a3b28a','#e0c8a0'];
  for (let side of [-1, 1]) for (let row = -3; row <= 3; row++) for (let column = 0; column < 3; column++) {
    const x = side * (57 + column * 101),z = row * 114 + (column % 2) * 23;
    const geometry = new THREE.PlaneGeometry(94, 106, 10, 12);geometry.rotateX(-Math.PI / 2);
    const vertices = geometry.getAttribute('position');
    for (let i = 0; i < vertices.count; i++) vertices.setY(i, terrainHeight(x + vertices.getX(i), z + vertices.getZ(i)) + .035);
    geometry.computeVertexNormals();
    add(geometry,material(fieldColors[(row + column + 6) % fieldColors.length], 1,
      {map: (row + column) % 3 ? fieldMap : soilMap}),[x, 0, z]);
  }

  const ballastMap = surfaceTexture('ballast');ballastMap.repeat.set(1.6, 260);
  const bed = ribbon(3.8, 680, 160, -.075, material('#b4b4a8', .98,{map: ballastMap,bumpMap: ballastMap,bumpScale: .065}));
  bed.name = 'ballast-bed';group.add(bed);
  for (const offset of [-2.04, 2.04]) {
    const shoulder = ribbon(.58, 680, 160, -.11, material('#918e76', 1,{map: ballastMap}));
    shoulder.position.x = offset;group.add(shoulder);
  }
  const stoneCount = 16500;
  const stones = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(1, 0), material('#a8a69c', .95), stoneCount);
  stones.name = 'individual-ballast-stones';stones.receiveShadow = true;
  const stoneColor = new THREE.Color();
  for (let i = 0; i < stoneCount; i++) {
    const x = (random() - .5) * 3.75,z = -55 + random() * 115,size = .025 + random() * .045;
    transform.position.set(x, -.07 + size * .4, z);
    transform.rotation.set(random() * 3, random() * 6, random() * 3);transform.scale.set(size * 1.35, size * .7, size);
    transform.updateMatrix();stones.setMatrixAt(i, transform.matrix);
    stoneColor.setHSL(.10 + random() * .05,.05 + random() * .12,.27 + random() * .32);stones.setColorAt(i, stoneColor);
  }
  group.add(stones);stats.ballastStones = stoneCount;

  const sleeperMap = surfaceTexture('soil');sleeperMap.repeat.set(1, 1);
  const sleeperMaterial = material('#71634e', .96,{map: sleeperMap,bumpMap: sleeperMap,bumpScale: .025});
  const sleeperCount = 1000;
  const sleepers = new THREE.InstancedMesh(new THREE.BoxGeometry(2.55, .12, .23), sleeperMaterial, sleeperCount);
  sleepers.name = 'timber-sleepers';sleepers.receiveShadow = true;
  const fasteners = new THREE.InstancedMesh(new THREE.BoxGeometry(.17, .035, .14), material('#494638', .65), sleeperCount * 4);
  for (let i = 0; i < sleeperCount; i++) {
    const z = -330 + i * .66,x = trackX(z),angle = Math.atan2(trackX(z + .1) - x, .1);
    transform.position.set(x, -.045, z);transform.rotation.set(0, angle, 0);transform.scale.set(1, 1, 1);
    transform.updateMatrix();sleepers.setMatrixAt(i, transform.matrix);
    for (let j = 0; j < 4; j++) {
      const side = j < 2 ? -1 : 1,offset = side * .7175 + (j % 2 ? .1 : -.1);
      transform.position.set(x + offset * Math.cos(angle), .015, z - offset * Math.sin(angle));
      transform.updateMatrix();fasteners.setMatrixAt(i * 4 + j, transform.matrix);
    }
  }
  group.add(sleepers, fasteners);
  for (const offset of [-.7175, .7175]) {
    const rail = add(railGeometry(offset, 680),material('#996f44', .68,{metalness: .65}),[0, 0, 0]);rail.name = 'steel-rail';
    const polished = ribbon(.06, 680, 200, .12,material('#c0c1b4', .28,{metalness: .8}));polished.position.x = offset;group.add(polished);
  }

  const wind = {value: 0};
  const grassMaterial = material('#c6bb7d', .95,{vertexColors: true,side: THREE.DoubleSide});
  grassMaterial.onBeforeCompile = shader => {
    shader.uniforms.environmentTime = wind;
    shader.vertexShader = 'uniform float environmentTime;\n' + shader.vertexShader;
    shader.vertexShader = shader.vertexShader.replace('#include <begin_vertex>',
      '#include <begin_vertex>\ntransformed.x += sin(environmentTime*1.3+instanceMatrix[3].z*.17+instanceMatrix[3].x*.29)*position.y*position.y*.18;');
  };
  grassMaterial.customProgramCacheKey = () => 'rural-grass-v2';
  const grassCount = 54000;
  const grass = new THREE.InstancedMesh(grassGeometry(), grassMaterial, grassCount);grass.name = 'verge-grass';grass.receiveShadow = true;
  const grassColor = new THREE.Color();
  for (let i = 0; i < grassCount; i++) {
    const side = i % 2 ? 1 : -1,x = side * (2.38 + Math.pow(random(), 1.8) * 13),z = -75 + random() * 175;
    transform.position.set(x, terrainHeight(x, z) + .03, z);transform.rotation.set(0, random() * 6.28, 0);
    const size = .55 + random() * .75;transform.scale.set(size, size * (.65 + random() * .6), size);transform.updateMatrix();grass.setMatrixAt(i, transform.matrix);
    grassColor.setHSL(.12 + random() * .08,.15 + random() * .22,.59 + random() * .2);grass.setColorAt(i, grassColor);
  }
  group.add(grass);stats.grassTufts = grassCount;

  // Branched broadleaf silhouettes with irregular crowns replace cone placeholders.
  const treeCount = 145,lobes = 16;
  const leafMap = leafTexture();
  const leaves = new THREE.InstancedMesh(canopyGeometry(),material('#eef0cc', .95,{map: leafMap,bumpMap: leafMap,bumpScale: .055}),treeCount * lobes);
  const spraysPerLobe = 18;
  const foliage = new THREE.InstancedMesh(new THREE.PlaneGeometry(2, 2),new THREE.MeshLambertMaterial(
    {color: '#fffde9',map: foliageTexture(),alphaTest: .45,side: THREE.DoubleSide,
      emissive: '#7c8c5c',emissiveIntensity: .22}),treeCount * lobes * spraysPerLobe);
  foliage.name = 'individual-leafy-branches';foliage.castShadow = true;
  const trunks = new THREE.InstancedMesh(new THREE.CylinderGeometry(.12, .20, 1, 7),material('#68553b'),treeCount * 4);
  leaves.name = 'broadleaf-canopies';trunks.name = 'tree-trunks-and-branches';
  leaves.castShadow = true;trunks.castShadow = true;
  const leafColor = new THREE.Color(),a = new THREE.Vector3(),b = new THREE.Vector3();
  for (let i = 0; i < treeCount; i++) {
    const side = i % 2 ? 1 : -1;
    // Keep the near foreground and the train's useful camera corridor clear.
    const x = side * (20 + random() * 95),z = -245 + random() * 505;
    const groundY = terrainHeight(x, z),height = 5.5 + random() * 5.5,radius = 1.9 + random() * 1.6;
    for (let branch = 0; branch < 4; branch++) {
      a.set(x, groundY + (branch ? height * .35 : 0), z);
      const angle = branch * 2.2;
      b.set(x + (branch ? Math.cos(angle) * radius * .6 : .1),groundY + height * (branch ? .72 : .58),z + (branch ? Math.sin(angle) * radius * .6 : .1));
      transform.position.copy(a).add(b).multiplyScalar(.5);transform.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0),b.clone().sub(a).normalize());
      transform.scale.set(branch ? .65 : 1, a.distanceTo(b), branch ? .65 : 1);transform.updateMatrix();trunks.setMatrixAt(i * 4 + branch, transform.matrix);
    }
    for (let lobe = 0; lobe < lobes; lobe++) {
      const angle = lobe * 2.4,r = radius * (.3 + random() * .6);
      const cx = x + Math.cos(angle) * r,cy = groundY + height * .68 + random() * radius * 1.1,cz = z + Math.sin(angle) * r;
      transform.position.set(cx, cy, cz);
      transform.rotation.set(random(), random() * 6.28, random());
      const size = radius * (.36 + random() * .27);transform.scale.set(size, size * (.75 + random() * .45), size);
      transform.scale.multiplyScalar(.55);transform.updateMatrix();leaves.setMatrixAt(i * lobes + lobe, transform.matrix);
      leafColor.setHSL(.21 + random() * .07,.25 + random() * .2,.40 + random() * .16);leaves.setColorAt(i * lobes + lobe, leafColor);
      // Alpha-tested sprays break the smooth crown silhouette with real leaf
      // shapes, without transparent sorting or camera-dependent billboards.
      for (let spray = 0; spray < spraysPerLobe; spray++) {
        const azimuth = random() * Math.PI * 2,vertical = random() * 2 - 1,radial = Math.sqrt(1 - vertical * vertical);
        transform.position.set(cx + Math.cos(azimuth) * radial * size,cy + vertical * size,cz + Math.sin(azimuth) * radial * size);
        transform.rotation.set(random() * Math.PI, random() * Math.PI * 2, random() * Math.PI);
        const scale = .65 + random() * .65;transform.scale.set(scale, scale, scale);transform.updateMatrix();
        const index = (i * lobes + lobe) * spraysPerLobe + spray;
        foliage.setMatrixAt(index, transform.matrix);foliage.setColorAt(index,leafColor);
      }
    }
  }
  group.add(leaves, foliage, trunks);stats.trees = treeCount;

  const cloudCount = 34,cloudLobes = 14;
  const cloudMaterial = new THREE.MeshLambertMaterial({color: '#f2f5f7',emissive: '#9eabb5',emissiveIntensity: .25});
  const clouds = new THREE.InstancedMesh(new THREE.SphereGeometry(1, 24, 16),cloudMaterial,cloudCount * cloudLobes);
  clouds.name = 'cumulus-clouds';clouds.frustumCulled = false;
  for (let i = 0; i < cloudCount; i++) {
    const angle = i * 2.4,distance = 230 + random() * 300;
    const x = Math.sin(angle) * distance,z = Math.cos(angle) * distance,y = 26 + random() * 46,size = 7 + random() * 12;
    for (let j = 0; j < cloudLobes; j++) {
      transform.position.set(x + (random() - .5) * size * 3,y + random() * size * .4,z + (random() - .5) * size);
      transform.rotation.set(0, random() * Math.PI, 0);transform.scale.set(size * (.25 + random() * .5),size * (.18 + random() * .4),size * (.3 + random() * .4));
      transform.updateMatrix();clouds.setMatrixAt(i * cloudLobes + j, transform.matrix);
    }
  }
  group.add(clouds);stats.clouds = cloudCount;

  const wood = material('#766044'),metal = material('#a5a6a0', .55,{metalness: .45});
  const wirePoints = [];
  for (let i = 0; i < 21; i++) {
    const z = -290 + i * 30,x = trackX(z) - 7.2,y = terrainHeight(x, z);
    const pole = add(new THREE.CylinderGeometry(.09, .16, 8.7, 9),wood,[x, y + 4.35, z]);pole.castShadow = Math.abs(z) < 55;
    box([2.1, .14, .16],[x, y + 8.0, z],wood);
    for (const offset of [-.85, 0, .85]) {
      add(new THREE.CylinderGeometry(.08, .08, .24, 8),material('#d8d2b8'),[x + offset, y + 8.16, z]);
      if (i < 20) {
        const nextZ = z + 30,nextX = trackX(nextZ) - 7.2,nextY = terrainHeight(nextX, nextZ);
        for (let segment = 0; segment < 12; segment++) for (const u of [segment / 12, (segment + 1) / 12]) {
          wirePoints.push(THREE.MathUtils.lerp(x, nextX, u) + offset,THREE.MathUtils.lerp(y, nextY, u) + 8.28 - Math.sin(u * Math.PI) * .65,THREE.MathUtils.lerp(z, nextZ, u));
        }
      }
    }
  }
  const wireGeometry = new THREE.BufferGeometry();wireGeometry.setAttribute('position', new THREE.Float32BufferAttribute(wirePoints, 3));
  group.add(new THREE.LineSegments(wireGeometry,new THREE.LineBasicMaterial({color: '#49483f',transparent: true,opacity: .8})));stats.utilityPoles = 21;
  const fencePoints = [];
  for (let side of [-1, 1]) for (let z = -160; z < 230; z += 5) {
    const x = trackX(z) + side * 4.5,y = terrainHeight(x, z);
    add(new THREE.CylinderGeometry(.038, .055, 1.1, 5),wood,[x, y + .55, z]);
    for (let h of [.50, .9]) fencePoints.push(x, y + h, z,trackX(z + 5) + side * 4.5,terrainHeight(trackX(z + 5) + side * 4.5, z + 5) + h, z + 5);
  }
  const fenceGeometry = new THREE.BufferGeometry();fenceGeometry.setAttribute('position', new THREE.Float32BufferAttribute(fencePoints, 3));
  group.add(new THREE.LineSegments(fenceGeometry,new THREE.LineBasicMaterial({color: '#81775d'})));

  function grainElevator(x, z, rotation) {
    const farm = new THREE.Group();farm.position.set(x, terrainHeight(x, z), z);farm.rotation.y = rotation;group.add(farm);
    const concrete = material('#c6bb98'),paint = material('#d6c9a4'),roofMat = material('#738a96', .55,{metalness: .45});
    const tower = box([7, 21, 7],[0, 10.5, 0],concrete,farm);tower.castShadow = true;
    box([8.3, 5, 8.3],[0, 23.5, 0],paint,farm).castShadow = true;
    box([8.7, .3, 8.7],[0, 26.15, 0],roofMat,farm);
    for (let row = 0; row < 3; row++) for (let column of [-1, 1]) for (let face of [-1, 1])
      box([.55, .8, .045],[column * 2, 22.4 + row, face * 4.18],material('#45565a'),farm);
    for (let i = 0; i < 3; i++) {
      const sx = -8 - i * 5.5;
      add(new THREE.CylinderGeometry(2.55, 2.55, 10, 28),metal,[sx, 5, 0],farm).castShadow = true;
      add(new THREE.ConeGeometry(2.7, 2.3, 28),roofMat,[sx, 11.15, 0],farm);
      for (let j = 0; j < 20; j++) add(new THREE.TorusGeometry(2.57, .025, 4, 28),metal,[sx, .4 + j * .48, 0],farm).rotation.x = Math.PI / 2;
    }
    box([15, 5, 11],[7, 2.5, -8],material('#9b7651'),farm);
    const roofMesh = box([16, .35, 7],[7, 5.8, -10.5],roofMat,farm);roofMesh.rotation.x = -.23;
    const frontRoof = box([16, .35, 7],[7, 5.8, -5.4],roofMat,farm);frontRoof.rotation.x = .23;
    // Cladding ribs, vertical chutes, a ladder and diagonal transfer conveyor.
    for (let i = 0; i < 16; i++) box([.055, 19, .07],[-3.3 + i * .44, 10, 3.54],paint,farm);
    for (let i = 0; i < 28; i++) box([.7, .055, .06],[3.6, 1 + i * .65, 3.6],metal,farm);
    for (let sx of [3.23, 3.97]) box([.065, 19, .065],[sx, 10, 3.6],metal,farm);
    const conveyor = box([.5, 20, .5],[7, 14, -3.5],metal,farm);conveyor.rotation.z = .4;
    stats.buildings++;
  }
  grainElevator(-60, -110, .2);grainElevator(-60, 185, -.4);
  const barn = box([20, 5, 13],[72, 2.3, 150],material('#915d44'));barn.castShadow = true;
  for (const [offset, angle] of [[-3.5, -.28],[3.5, .28]]) {const roof = box([22, .3, 7.5],[72, 5.7, 150 + offset],material('#767c79'));roof.rotation.x = angle;}
  stats.buildings++;

  const hemisphere = new THREE.HemisphereLight('#e5eff4','#9a906a',2.0);scene.add(hemisphere);
  const sun = new THREE.DirectionalLight('#fff8ee',3.0);sun.position.set(32, 46, 22);
  sun.castShadow = true;sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera,{left: -42,right: 42,top: 42,bottom: -42,near: 1,far: 150});
  sun.shadow.bias = -.00035;sun.shadow.normalBias = .045;sun.shadow.radius = 2;scene.add(sun,sun.target);
  const fill = new THREE.DirectionalLight('#c6deed',1.0);fill.position.set(-35, 18, -25);scene.add(fill);
  renderer.toneMappingExposure = 1.15;
  // Instancing keeps the additional geometry to a few draw calls per material.
  for (const mesh of [stones, sleepers, fasteners, grass, leaves, foliage, trunks, clouds]) mesh.computeBoundingSphere();
  return {stats,update(t, distance) {
    wind.value = t;
    sun.target.position.set(0, 1, distance);sun.position.set(32, 46, distance + 22);sun.target.updateMatrixWorld();
  }};
}
