import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {createRequire} from 'node:module';

const dir = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(path.resolve(dir, '../../../frontend/package.json'));
const {build} = require('esbuild');
const ts = require('typescript');
const frontendModules = path.resolve(dir, '../../../frontend/node_modules');
const motionModules = path.resolve(dir, '../motion-canvas/toolchain/node_modules');
const imagePattern = /^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/]+=*$/;
const models = {impeller: 'impeller.glb'};
const imports = new Set(('AmbientLight BoxGeometry BufferAttribute BufferGeometry CatmullRomCurve3 ' +
  'CircleGeometry Color ConeGeometry Curve CylinderGeometry DirectionalLight DoubleSide EdgesGeometry ' +
  'Euler ExtrudeGeometry Fog Group HemisphereLight IcosahedronGeometry InstancedMesh LatheGeometry Line LineLoop ' +
  'LineBasicMaterial LineSegments MathUtils Matrix4 Mesh MeshBasicMaterial MeshPhongMaterial ' +
  'MeshPhysicalMaterial MeshStandardMaterial Object3D OrthographicCamera PerspectiveCamera Plane ' +
  'PlaneGeometry PointLight Points PointsMaterial Quaternion RingGeometry Shape ShapeGeometry SphereGeometry SpotLight TorusGeometry ' +
  'TubeGeometry Vector2 Vector3').split(' '));
const restricted = new Set(('window document globalThis global self parent top frames location navigator ' +
  'localStorage sessionStorage indexedDB fetch XMLHttpRequest WebSocket EventSource Worker SharedWorker ' +
  'ServiceWorker importScripts eval Function Reflect Proxy constructor __proto__ prototype require process ' +
  'Buffer Deno Bun Date performance crypto random setTimeout setInterval requestAnimationFrame queueMicrotask ' +
  'Audio Image URL Blob File FileReader renderer async dispatchEvent').split(' '));

function inspectCode(code, assets, media) {
  if (typeof code !== 'string' || !code.trim() || code.length > 200000) throw Error('Scene length must be 1–200000 characters');
  const source = ts.createSourceFile('scene.js', code, ts.ScriptTarget.ES2022, true, ts.ScriptKind.JS);
  if (source.parseDiagnostics.length) throw Error(ts.flattenDiagnosticMessageText(source.parseDiagnostics[0].messageText, '\n'));
  const used = {image: new Set(), model: new Set(), kit: new Set()};
  let factory;
  for (const statement of source.statements) {
    if (ts.isImportDeclaration(statement)) {
      const bindings = statement.importClause?.namedBindings;
      if (statement.moduleSpecifier.text !== 'three' || statement.importClause?.name ||
          !bindings || !ts.isNamedImports(bindings) ||
          bindings.elements.some(entry => !imports.has((entry.propertyName ?? entry.name).text))) {
        throw Error('Use only approved named imports from three');
      }
    } else if (ts.isExportAssignment(statement) && !statement.isExportEquals && !factory) {
      const fn = statement.expression;
      if ((!ts.isFunctionExpression(fn) && !ts.isArrowFunction(fn)) || fn.asteriskToken ||
          fn.modifiers?.length || fn.parameters.length !== 1 || !ts.isIdentifier(fn.parameters[0].name)) {
        throw Error('Use export default (stage) => { ...; return (t) => { ... }; }');
      }
      factory = fn.parameters[0].name.text;
    } else throw Error('Module scope allows imports and one default setup function');
  }
  if (!factory) throw Error('Missing default setup function');

  function visit(node) {
    if (ts.isIdentifier(node) && restricted.has(node.text)) throw Error('Unsupported scene API: ' + node.text);
    if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) throw Error('Dynamic import is unavailable');
    if (ts.isElementAccessExpression(node) && (!node.argumentExpression ||
        ts.isStringLiteralLike(node.argumentExpression) || ts.isTemplateExpression(node.argumentExpression))) {
      throw Error('Use indexed access only for arrays');
    }
    if (ts.isStringLiteralLike(node) && /(?:https?:|data:|javascript:|<\s*(?:svg|script|iframe)\b|url\s*\()/i.test(node.text)) {
      throw Error('Use the local asset registry for images and models');
    }
    if (ts.isPropertyAccessExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === factory &&
        Object.hasOwn(used, node.name.text)) {
      const method = node.name.text;
      const arg = node.parent.arguments?.[0];
      const registry = {image: assets, model: models, kit: media}[method];
      if (!arg || !ts.isStringLiteral(arg) || !Object.hasOwn(registry, arg.text)) {
        throw Error('stage.' + method + ' requires an exact local manifest ID');
      }
      used[method].add(arg.text);
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
  return used;
}

async function compile({code, duration, output, assets = {}, overlays = [], media = {}, codeOnly}) {
  if (!Number.isFinite(duration) || duration <= 0 || duration > 120) throw Error('Invalid phase duration');
  const used = inspectCode(code, assets, media);
  const selectedMedia = Object.fromEntries([...used.kit].map(id => [id, media[id]]));
  for (const definition of Object.values(selectedMedia)) {
    for (const cue of Object.values(definition.cues)) {
      if (!Array.isArray(cue.frames) || !cue.frames.length || !Array.isArray(cue.durations)
          || cue.frames.length !== cue.durations.length || cue.durations.some(ms => !Number.isFinite(ms) || ms <= 0)) {
        throw Error('Invalid character media frames');
      }
      for (const image of cue.frames) {
        const src = assets[image];
        if (typeof src !== 'string' || !src.startsWith('data:image/png;base64,')) throw Error('Missing trusted character frame');
        used.image.add(image);
      }
    }
  }
  const selectedImages = Object.fromEntries([...used.image].map(id => [id, assets[id]]));
  if (codeOnly && (used.image.size || overlays.length)) throw Error('This phase has no planned image assets');
  for (const image of [...Object.values(selectedImages), ...overlays.filter(row => row.src).map(row => row.src)]) {
    if (typeof image !== 'string' || !imagePattern.test(image)) throw Error('Invalid local image');
  }
  const selectedModels = Object.fromEntries(await Promise.all([...used.model].map(async id =>
    [id, (await fs.readFile(path.join(dir, 'models', models[id]))).toString('base64')])));
  const config = JSON.stringify({duration, assets: selectedImages, models: selectedModels, overlays, media: selectedMedia});
  const result = await build({
    stdin: {contents: 'import setup from "flip-scene"; import {mount} from "./runtime.js"; mount(setup,' + config + ');',
      resolveDir: dir, sourcefile: 'entry.js'},
    bundle: true, write: false, format: 'iife', target: 'es2022', minify: true, legalComments: 'inline',
    nodePaths: [frontendModules, motionModules],
    plugins: [{name: 'flip-scene', setup(plugin) {
      plugin.onResolve({filter: /^flip-scene$/}, () => ({path: 'scene.js', namespace: 'flip-scene'}));
      plugin.onLoad({filter: /.*/, namespace: 'flip-scene'}, () => ({contents: code, resolveDir: dir}));
    }}],
  });
  const bytes = result.outputFiles[0].contents;
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  const filename = 'three-js-' + sha256.slice(0, 24) + '.js';
  await fs.mkdir(output, {recursive: true});
  try {
    await fs.writeFile(path.join(output, filename), bytes, {flag: 'wx'});
  } catch (error) {
    if (error.code !== 'EEXIST' ||
        createHash('sha256').update(await fs.readFile(path.join(output, filename))).digest('hex') !== sha256) throw error;
  }
  return {bundle: 'assets/' + filename, sha256};
}

try {
  let input = '';
  for await (const chunk of process.stdin) input += chunk;
  process.stdout.write(JSON.stringify(await compile(JSON.parse(input))));
} catch (error) {
  process.stderr.write(String(error.stack ?? error));
  process.exitCode = 1;
}
