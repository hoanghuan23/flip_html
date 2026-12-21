import {
  AdditiveBlending, BoxGeometry, CanvasTexture, ClampToEdgeWrapping, Color, Group, Mesh, MeshBasicMaterial,
  MeshStandardMaterial, PerspectiveCamera, Plane, PlaneGeometry, PMREMGenerator, Raycaster, Scene,
  ShaderMaterial, SphereGeometry, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
} from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {gifAnimation} from '../motion-canvas/runtime/gif.ts';
import land from './data/land-path.js';

const width = 1920;
const height = 1080;
const TAU = Math.PI * 2;
const unit = value => Math.min(1, Math.max(0, value));
const smooth = (a, b, t) => {
  const u = unit((t - a) / (b - a));
  return u * u * (3 - 2 * u);
};

function surface(w, h) {
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  return canvas;
}

function loadImage(src) {
  const image = new Image();
  image.src = src;
  return image.decode().then(() => image);
}

function rasterTexture(element) {
  const texture = new CanvasTexture(element);
  texture.colorSpace = SRGBColorSpace;
  texture.wrapS = ClampToEdgeWrapping;
  return texture;
}

function globePoint(lon, lat, r = 1) {
  const a = lon * Math.PI / 180;
  const b = lat * Math.PI / 180;
  return new Vector3(-r * Math.cos(a + Math.PI) * Math.cos(b), r * Math.sin(b),
    r * Math.sin(a + Math.PI) * Math.cos(b));
}

function globeArc(lonA, latA, lonB, latB, radius, lift = 0, segments = 48) {
  const a = globePoint(lonA, latA), b = globePoint(lonB, latB);
  const angle = a.angleTo(b);
  const axis = a.clone().cross(b);
  if (axis.lengthSq() < 1e-12) axis.crossVectors(a, Math.abs(a.y) < .9 ? new Vector3(0, 1, 0) : new Vector3(1, 0, 0));
  axis.normalize();
  return Array.from({length: segments + 1}, (_, i) => {
    const u = i / segments;
    return a.clone().applyAxisAngle(axis, u * angle).multiplyScalar(radius + Math.sin(Math.PI * u) * lift);
  });
}

function globe(radius, {water = '#112d47', ground = '#648c92', shore = '#355d69', grid = '#ffffff23',
  appearance = 'plain'} = {}) {
  const plate = surface(2048, 1024);
  const paint = plate.getContext('2d');
  paint.fillStyle = water;
  paint.fillRect(0, 0, plate.width, plate.height);
  paint.scale(plate.width / 7200, plate.height / 3600);
  const coast = new Path2D(land);
  paint.strokeStyle = shore;
  paint.lineWidth = 28;
  paint.stroke(coast);
  paint.fillStyle = ground;
  paint.fill(coast, 'evenodd');
  if (appearance !== 'plain') {
    const noise = surface(256, 128);
    const brush = noise.getContext('2d');
    let n = 2083;
    const image = brush.createImageData(noise.width, noise.height);
    for (let i = 0; i < image.data.length; i += 4) {
      n = (Math.imul(n, 1664525) + 1013904223) >>> 0;
      image.data[i] = image.data[i+1] = image.data[i+2] = n >>> 24;
      image.data[i+3] = 255;
    }
    brush.putImageData(image, 0, 0);
    const orbital = appearance === 'orbital';
    paint.save();
    paint.clip(coast, 'evenodd');
    const latitude = paint.createLinearGradient(0, 0, 0, 3600);
    latitude.addColorStop(0, orbital ? '#e5f5ff' : '#f4dfb8');
    latitude.addColorStop(.25, orbital ? '#8ebabe87' : '#d6b38260');
    latitude.addColorStop(.51, orbital ? '#6ca28b62' : '#b88e5142');
    latitude.addColorStop(.81, orbital ? '#b0c9b94f' : '#edd3a47d');
    latitude.addColorStop(1, '#e8e3cc');
    paint.fillStyle = latitude;
    paint.fillRect(0, 0, 7200, 3600);
    paint.globalAlpha = .68;
    paint.globalCompositeOperation = 'soft-light';
    paint.drawImage(noise, 0, 0, 7200, 3600);
    paint.globalAlpha = .35;
    paint.drawImage(noise, 0, 0, 3600, 1800);
    paint.drawImage(noise, 3600, 0, 3600, 1800);
    paint.drawImage(noise, 0, 1800, 3600, 1800);
    paint.drawImage(noise, 3600, 1800, 3600, 1800);
    paint.restore();
  }
  paint.strokeStyle = grid;
  paint.lineWidth = 4;
  paint.beginPath();
  for (let x = 0; x <= 7200; x += 300) { paint.moveTo(x, 0); paint.lineTo(x, 3600); }
  for (let y = 300; y < 3600; y += 300) { paint.moveTo(0, y); paint.lineTo(7200, y); }
  paint.stroke();
  const texture = rasterTexture(plate);
  texture.anisotropy = 4;
  const planet = new Mesh(new SphereGeometry(radius, 96, 64), new MeshStandardMaterial({
    color: 0xffffff, map: texture, bumpMap: appearance === 'relief' ? texture : null,
    bumpScale: radius * .012, roughness: appearance === 'orbital' ? .64 : .87,
  }));
  if (appearance === 'orbital') {
    // This limb glow uses view angle and light direction so it stays attached during camera moves.
    const rim = new Mesh(new SphereGeometry(radius * 1.019, 64, 48), new ShaderMaterial({
      transparent: true, depthWrite: false, blending: AdditiveBlending,
      uniforms: {color: {value: new Color('#59b8ff')}},
      vertexShader: `
        varying vec3 viewNormal;
        varying vec3 viewPosition;
        void main() {
          vec4 point = modelViewMatrix * vec4(position, 1.0);
          viewNormal = normalize(normalMatrix * normal);
          viewPosition = -point.xyz;
          gl_Position = projectionMatrix * point;
        }`,
      fragmentShader: `
        uniform vec3 color;
        varying vec3 viewNormal;
        varying vec3 viewPosition;
        void main() {
          float f = pow(1.0 - clamp(dot(normalize(viewNormal), normalize(viewPosition)), 0.0, 1.0), 3.4);
          gl_FragColor = vec4(color, f * .9);
          #include <colorspace_fragment>
        }`,
    }));
    planet.add(rim);
  }
  return planet;
}

function frameNumber(durations, elapsed, length, loop) {
  const total = durations.reduce((sum, ms) => sum + ms, 0);
  let progress = length > 0 ? Math.min(1, Math.max(0, elapsed / length)) : 0;
  let clock = loop ? (progress * length * 1000) % total : Math.min(progress * total, total - 1);
  for (let i = 0; i < durations.length; i++) {
    if (clock < durations[i]) return i;
    clock -= durations[i];
  }
  return durations.length - 1;
}

export function mount(setup, config) {
  const stage = document.querySelector('#stage');
  const screen = document.createElement('div');
  Object.assign(stage.style, {display: 'grid', placeItems: 'center'});
  Object.assign(screen.style, {position: 'relative', aspectRatio: '16 / 9', width: 'min(100vw,177.7778vh)'});
  stage.append(screen);
  const layer = surface(width, height);
  const background = surface(width, height);
  const paint = layer.getContext('2d', {willReadFrequently: true});
  const bottom = background.getContext('2d');
  for (const canvas of [background, layer]) {
    Object.assign(canvas.style, {position: 'absolute', inset: '0', width: '100%', height: '100%'});
    screen.append(canvas);
  }
  const scene = new Scene();
  let studioTarget;
  const camera = new PerspectiveCamera(37, width / height, .03, 300);
  camera.position.set(0, 2, 8);
  camera.lookAt(0, 0, 0);
  const subjects = new Map();
  const assets = new Map();
  const kits = new Map();
  const imagePlanes = new Map();
  const kitMasks = [];
  const modelAssets = new Map();
  const overlays = new Map();
  const texts = [];
  let update;
  let renderer;

  const project = point => {
    camera.updateMatrixWorld();
    const result = point.clone().project(camera);
    return {x: (result.x + 1) * width / 2, y: (1 - result.y) * height / 2, visible: Math.abs(result.z) <= 1};
  };
  const label = (text, x, y, {size = 42, color = '#f7f9ff', align = 'left', alpha = 1, weight = 650} = {}) => {
    if (!alpha || !text.trim()) return;
    paint.save();
    paint.font = `${weight} ${size}px Inter, sans-serif`;
    paint.fillStyle = color;
    paint.textAlign = align;
    paint.globalAlpha = unit(alpha);
    for (const [index, line] of text.split('\n').entries()) {
      const baseline = y + index * size * 1.2;
      const m = paint.measureText(line);
      paint.fillText(line, x, baseline);
      const bounds = [x - m.actualBoundingBoxLeft - width / 2, baseline - m.actualBoundingBoxAscent - height / 2,
        x + m.actualBoundingBoxRight - width / 2, baseline + m.actualBoundingBoxDescent - height / 2];
      texts.push({text: line, bounds, opacity: alpha});
    }
    paint.restore();
  };
  const line = (points, {color = '#ffffff', size = 2, alpha = 1} = {}) => {
    if (!points.length) return;
    paint.save();
    paint.globalAlpha = unit(alpha);
    paint.strokeStyle = color;
    paint.lineWidth = size;
    paint.beginPath();
    points.forEach(([x, y], i) => i ? paint.lineTo(x, y) : paint.moveTo(x, y));
    paint.stroke();
    paint.restore();
  };
  const image = (id, w, h = null) => {
    const bitmap = assets.get(id);
    if (!bitmap) throw Error('Không có ảnh đã duyệt: ' + id);
    const imageHeight = h ?? w * bitmap.height / bitmap.width;
    const plane = new Mesh(new PlaneGeometry(w, imageHeight), new MeshBasicMaterial({
      map: rasterTexture(bitmap), transparent: true, alphaTest: .02, depthWrite: false,
    }));
    imagePlanes.set(id, [...(imagePlanes.get(id) ?? []), {plane, width: w, height: imageHeight}]);
    return plane;
  };
  const kit = (id, w) => {
    const loaded = config.media[id];
    if (!loaded) throw Error('Không có bộ nhân vật: ' + id);
    const root = new Group();
    const canvas = surface(1, 1);
    const texture = rasterTexture(canvas);
    const mesh = new Mesh(new PlaneGeometry(1, 1), new MeshBasicMaterial({
      map: texture, transparent: true, alphaTest: .02, depthWrite: false,
    }));
    root.add(mesh);
    const state = {assetId: id, frame: -1};
    const masks = [];
    let pixels;
    kits.set(root, state);
    function show(cueID, elapsed = 0, length = 0) {
      const cue = loaded.cues[cueID];
      if (!cue) throw Error('Không có động tác đã duyệt: ' + cueID);
      const animated = cue.gif && gifAnimation(config.assets[cue.gif]);
      const durations = animated ? animated.durations : cue.durations;
      const index = frameNumber(durations, elapsed, length, cue.loop);
      if (state.frame === index && state.cue === cueID) return;
      pixels = animated ? animated.frames[index] : assets.get(cue.frames[index]);
      canvas.width = pixels.width;
      canvas.height = pixels.height;
      canvas.getContext('2d').drawImage(pixels, 0, 0);
      texture.needsUpdate = true;
      mesh.scale.set(w, w * pixels.height / pixels.width, 1);
      Object.assign(state, {cue: cueID, frame: index, count: durations.length});
    }
    function occlude(cue, imageID, polygon) {
      if (!loaded.cues[cue] || !assets.has(imageID) || polygon.length < 3 || polygon.length > 64 ||
          polygon.some(point => point.length !== 2 || point.some(value => !Number.isFinite(value) || value < 0 || value > 1000))) {
        throw Error('Đường che nhân vật không hợp lệ.');
      }
      masks.push({cue, imageID, polygon});
    }
    kitMasks.push(() => {
      if (!masks.length || !pixels) return;
      const p = canvas.getContext('2d');
      p.clearRect(0, 0, canvas.width, canvas.height);
      p.drawImage(pixels, 0, 0);
      const occluders = [];
      const ray = new Raycaster();
      const plane = new Plane().setFromCoplanarPoints(
        mesh.localToWorld(new Vector3(0,0,0)), mesh.localToWorld(new Vector3(1,0,0)),
        mesh.localToWorld(new Vector3(0,1,0)));
      for (const mask of masks.filter(row => row.cue === state.cue)) {
        const items = imagePlanes.get(mask.imageID)?.filter(row => row.plane.parent && row.plane.visible);
        if (items?.length !== 1) throw Error('Cần đúng một lớp ảnh che: ' + mask.imageID);
        const item = items[0];
        const points = mask.polygon.map(([x,y]) => {
          const world = item.plane.localToWorld(new Vector3((x/1000-.5)*item.width, (.5-y/1000)*item.height, 0));
          world.project(camera);
          ray.setFromCamera(new Vector2(world.x, world.y), camera);
          const hit = ray.ray.intersectPlane(plane, new Vector3());
          if (!hit) throw Error('Mặt phẳng che nằm ngoài góc nhìn.');
          const local = mesh.worldToLocal(hit);
          return [(local.x+.5)*canvas.width, (.5-local.y)*canvas.height];
        });
        p.save();
        p.globalCompositeOperation = 'destination-out';
        p.beginPath();
        points.forEach(([x,y], index) => index ? p.lineTo(x,y) : p.moveTo(x,y));
        p.closePath();
        p.fill();
        p.restore();
        occluders.push(mask.imageID);
      }
      state.occluders = occluders;
      texture.needsUpdate = true;
    });
    return {root, show, occlude, sceneOpacity(assetID) {
      const cue = loaded.cues[state.cue];
      const fraction = state.count < 2 ? 0 : state.frame / (cue.loop ? state.count : state.count - 1);
      const owned = cue?.composition?.interactions?.find(row => row.assetId === assetID &&
        fraction >= row.start && (fraction < row.end || (fraction === 1 && row.end === 1)));
      return owned && owned.owner !== 'scene' ? 0 : 1;
    }};
  };
  const api = Object.freeze({
    scene, camera, width, height, duration: config.duration, smooth, unit, tau: TAU,
    rng(initialSeed) {
      let next = initialSeed >>> 0;
      return () => { next = (Math.imul(next, 1664525) + 1013904223) >>> 0; return next / 4294967296; };
    },
    label, line, project, globe, globePoint, globeArc, image, kit,
    studio(intensity = .84) {
      if (!studioTarget) {
        const cards = new Scene();
        cards.background = new Color('#17202b');
        for (const [x,y,z,w,h,shade,gain] of [
          [-3,4,1,5,2,'#fff3df',3.8], [4,1,0,2,4,'#abddff',2.4], [0,1,-4,5,1,'#fff1ca',2.7],
        ]) {
          const panel = new Mesh(new BoxGeometry(w, h, .05),
            new MeshBasicMaterial({color: new Color(shade).multiplyScalar(gain), toneMapped: false}));
          panel.position.set(x,y,z);
          panel.lookAt(0,0,0);
          cards.add(panel);
        }
        const generator = new PMREMGenerator(renderer);
        studioTarget = generator.fromScene(cards, .07);
        generator.dispose();
        cards.children.forEach(panel => { panel.geometry.dispose(); panel.material.dispose(); });
      }
      scene.environment = studioTarget.texture;
      scene.environmentIntensity = intensity;
    },
    model(id) {
      if (!modelAssets.has(id)) throw Error('Không có mô hình đã duyệt: ' + id);
      return modelAssets.get(id).clone(true);
    },
    subject(id, object) {
      const key = 'subject:' + id;
      if (subjects.has(key)) throw Error('Đối tượng trùng ID: ' + id);
      subjects.set(key, object);
      return object;
    },
  });

  const ready = async () => {
    await Promise.all([
      document.fonts.load('650 42px Inter'), document.fonts.load('650 42px Inter', 'ăếộĐ'),
      ...Object.entries(config.assets).filter(([, src]) => !src.startsWith('data:image/gif;'))
        .map(async ([id, src]) => assets.set(id, await loadImage(src))),
      ...config.overlays.filter(row => row.src).map(async row => overlays.set(row.src, await loadImage(row.src))),
      ...Object.entries(config.models).map(async ([id, contents]) => {
        const bytes = Uint8Array.from(atob(contents), char => char.charCodeAt(0));
        modelAssets.set(id, (await new GLTFLoader().parseAsync(bytes.buffer, '')).scene);
      }),
    ]);
    const draw = surface(width, height);
    const context = draw.getContext('webgl2', {alpha: true, antialias: true, powerPreference: 'low-power'});
    if (!context) throw Error('Trình duyệt chưa hỗ trợ WebGL 2.');
    renderer = new WebGLRenderer({canvas: draw, context, alpha: true, antialias: true});
    renderer.setPixelRatio(1);
    renderer.setSize(width, height, false);
    renderer.setClearColor(0, 0);
    renderer.localClippingEnabled = true;
    update = setup(api);
    if (typeof update !== 'function') throw Error('Scene must return a function of time in seconds');
    draw.addEventListener('webglcontextlost', event => {
      if (!renderer) return;
      event.preventDefault();
      sendError(Error('Three.js mất WebGL context.'));
    });
    Object.assign(draw.style, {position: 'absolute', inset: '0', width: '100%', height: '100%'});
    screen.insertBefore(draw, layer);
  };
  const illustration = t => {
    let active;
    for (const row of config.overlays) {
      if (row.time > t) break;
      active = row.operation === 'hide' ? undefined : row;
    }
    if (!active) return;
    const img = overlays.get(active.src);
    const [x, y, w, h] = active.bounds ?? [1340, 76, 500, 640];
    const available = h - (active.caption ? 48 : 0);
    const scale = Math.min(w / img.width, available / img.height);
    if (!active.bounds) {
      paint.fillStyle = '#ffffff';
      paint.fillRect(x - 12, y - 12, w + 24, h + 24);
    }
    paint.drawImage(img, x + (w - img.width * scale) / 2, y + (available - img.height * scale) / 2,
      img.width * scale, img.height * scale);
    if (active.caption) label(active.caption, x, y + available + 32, {size: 28, color: '#222222', weight: 600});
  };
  function render(t) {
    if (renderer.getContext().isContextLost()) throw Error('Three.js mất WebGL context.');
    t = unit(t / config.duration) * config.duration;
    texts.length = 0;
    paint.clearRect(0, 0, width, height);
    update(t);
    scene.updateMatrixWorld(true);
    camera.updateMatrixWorld();
    kitMasks.forEach(apply => apply());
    renderer.render(scene, camera);
    illustration(t);
    if (renderer.info.render.triangles > 2200000 || renderer.info.render.calls > 800 ||
        renderer.info.memory.textures > 96) throw Error('Cảnh Three.js vượt ngân sách dựng hình.');
  }

  function inspect(targets = []) {
    const thumbnail = surface(320, 180);
    const composite = thumbnail.getContext('2d');
    for (const source of [background, renderer.domElement, layer]) composite.drawImage(source, 0, 0, 320, 180);
    const pixels = composite.getImageData(0, 0, 320, 180).data;
    let hash = 2166136261;
    let different = 0;
    for (let i = 0; i < pixels.length; i += 4) {
      for (let channel = 0; channel < 3; channel++) hash = Math.imul(hash ^ pixels[i + channel], 16777619);
      if (Math.abs(pixels[i] - pixels[0]) + Math.abs(pixels[i + 1] - pixels[1]) +
          Math.abs(pixels[i + 2] - pixels[2]) > 12) different++;
    }
    const nodes = {}, media = {};
    const origin = new Vector3();
    const serialize = values => JSON.stringify(values.map(x => Math.round(x * 1000) / 1000));
    for (const key of targets) {
      const root = subjects.get(key);
      if (!root) continue;
      if (kits.has(root)) media[key] = kits.get(root);
      const inverse = root.matrixWorld.clone().invert();
      nodes[key] = [];
      root.traverseVisible(object => {
        if (object !== root && !(object.isMesh || object.isLine)) return;
        const anchor = project(object.getWorldPosition(origin));
        const onStage = anchor.visible && anchor.x >= -80 && anchor.x <= width + 80 &&
          anchor.y >= -80 && anchor.y <= height + 80;
        const opacity = onStage ? (object.material?.opacity ?? 1) : 0;
        const position = object.geometry?.attributes?.position?.array;
        const shape = position ? [position[0], position[Math.floor(position.length / 2)], position.at(-1)] : [];
        const geometry = serialize([...object.matrixWorld.elements, ...shape, object.geometry?.drawRange?.count ?? 0]);
        const pose = object === root ? null : serialize(inverse.clone().multiply(object.matrixWorld).elements);
        nodes[key].push({key: object.uuid, root: object === root, opacity, geometry, pose, anchor: key,
          appearance: object.material?.map?.uuid});
      });
    }
    return {hash: (hash >>> 0).toString(16), different, subjects: nodes, media,
      texts: texts.filter(row => row.opacity >= .8), visibleTexts: texts};
  }
  const send = data => parent.postMessage(data, '*');
  const sendError = error => send({type: 'preview-error', message: String(error.message ?? error)});
  bottom.fillStyle = '#101828';
  bottom.fillRect(0, 0, width, height);
  window.previewReady = ready().then(() => { render(0); return true; });
  window.renderAt = async t => { await window.previewReady; render(t); };
  window.configureRender = () => window.previewReady;
  window.previewReady.then(() => send({type: 'preview-ready'})).catch(sendError);
  window.addEventListener('message', async event => {
    if (event.source !== parent || !event.data || typeof event.data !== 'object') return;
    const message = event.data;
    try {
      await window.previewReady;
      if (message.type === 'preview-probe') send({type: 'preview-ready'});
      else if (Number.isFinite(message.t)) {
        render(message.t);
        if (message.type === 'motion-render') {
          send({type: 'motion-rendered', id: message.id, ...(message.inspect ? inspect(message.motionTargets) : {})});
        }
      }
    } catch (error) {
      if (message.type === 'motion-render') send({type: 'motion-rendered', id: message.id, error: String(error.message ?? error)});
      sendError(error);
    }
  });
  window.addEventListener('pagehide', () => {
    if (!renderer) return;
    const dispose = new Set();
    scene.traverse(object => {
      if (object.geometry) dispose.add(object.geometry);
      for (const material of [object.material].flat().filter(Boolean)) {
        dispose.add(material);
        for (const value of Object.values(material)) if (value?.isTexture) dispose.add(value);
      }
    });
    dispose.forEach(target => target.dispose());
    studioTarget?.dispose();
    const old = renderer;
    renderer = undefined;
    old.dispose();
    old.forceContextLoss();
  }, {once: true});
}
