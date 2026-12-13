/** Trusted compiler. Generated modules are parsed/typechecked/bundled, never imported in Node. */
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import ts from 'typescript';
import {build} from 'vite';
import motionCanvasModule from '@motion-canvas/vite-plugin';
const here = path.dirname(fileURLToPath(import.meta.url));
const motionCanvas = motionCanvasModule.default ?? motionCanvasModule;
const allowed = new Set(['@motion-canvas/core', '@motion-canvas/2d', '@flip/assets', '@flip/rig', '@flip/kit', '@flip/media']);
const banned = new Set(['window','document','globalThis','global','self','parent','top','frames','location',
  'navigator','localStorage','sessionStorage','indexedDB','fetch','XMLHttpRequest','WebSocket','EventSource',
  'Worker','SharedWorker','ServiceWorker','importScripts','eval','Function','Reflect','Proxy','constructor',
  '__proto__','prototype','require','process','Buffer','Deno','Bun','Date','performance','crypto',
  'setTimeout','setInterval','requestAnimationFrame','queueMicrotask','setImmediate','Audio','Image',
  'SVG','Video','ShaderNode','Code','CodeBlock','Latex','useScene','usePlayback','useLogger',
  'console','Promise','URL','Blob','File','FileReader']);
export function validateSource(code, assets = {}, codeOnly = false, rigs = {}, characters = {}, media = {}) {
  if (typeof code !== 'string' || !code.trim() || code.length > 200000) throw Error('Scene code must contain 1–200000 characters');
  const source = ts.createSourceFile('scene.tsx', code, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TSX);
  if (source.parseDiagnostics.length) throw Error(formatDiagnostics(source.parseDiagnostics));
  let exports = 0;
  const assetNames = new Set();
  const usedAssets = new Set();
  const rigNames = new Set();
  const usedRigs = new Set();
  const characterNames = new Set(), usedCharacters = new Set();
  const mediaNames = new Set(), usedMedia = new Set();
  const subjectComponents = new Set(), nodeKeys = new Set();
  for (const statement of source.statements) {
    if (ts.isImportDeclaration(statement)) {
      if (!allowed.has(statement.moduleSpecifier.text) || !statement.importClause?.namedBindings ||
          !ts.isNamedImports(statement.importClause.namedBindings) || statement.importClause.name) {
        throw Error('Only named imports from @motion-canvas/core and @motion-canvas/2d are supported');
      }
      for (const spec of statement.importClause.namedBindings.elements) {
        if (codeOnly && (['@flip/assets','@flip/rig','@flip/kit','@flip/media'].includes(statement.moduleSpecifier.text) ||
            (spec.propertyName ?? spec.name).text === 'Img')) {
          throw Error('This style requires native Motion Canvas geometry and text only; images are not allowed');
        }
        if (banned.has((spec.propertyName ?? spec.name).text)) throw Error('Unsupported import: ' + spec.getText(source));
        if (statement.moduleSpecifier.text === '@flip/assets') {
          if ((spec.propertyName ?? spec.name).text !== 'asset') throw Error('Only asset may be imported from @flip/assets');
          assetNames.add(spec.name.text);
        }
        if (statement.moduleSpecifier.text === '@flip/rig') {
          const name = (spec.propertyName ?? spec.name).text;
          if (!['RiggedCharacter','rig'].includes(name)) throw Error('Only RiggedCharacter and rig may be imported from @flip/rig');
          if (name === 'rig') rigNames.add(spec.name.text);
          if (name === 'RiggedCharacter') subjectComponents.add(spec.name.text);
        }
        if (statement.moduleSpecifier.text === '@flip/kit') {
          const name = (spec.propertyName ?? spec.name).text;
          if (!['KitCharacter', 'character'].includes(name)) throw Error('Only KitCharacter and character may be imported from @flip/kit');
          if (name === 'character') characterNames.add(spec.name.text);
          if (name === 'KitCharacter') subjectComponents.add(spec.name.text);
        }
        if (statement.moduleSpecifier.text === '@flip/media') {
          const name = (spec.propertyName ?? spec.name).text;
          if (!['KitMedia', 'characterMedia'].includes(name)) throw Error('Only KitMedia and characterMedia may be imported from @flip/media');
          if (name === 'characterMedia') mediaNames.add(spec.name.text);
          if (name === 'KitMedia') subjectComponents.add(spec.name.text);
        }
      }
    } else if (ts.isExportAssignment(statement) && !statement.isExportEquals) {
      exports++;
      const call = statement.expression;
      const binding = source.statements.filter(ts.isImportDeclaration).flatMap(s => s.importClause.namedBindings.elements)
        .find(s => (s.propertyName ?? s.name).text === 'makeScene2D');
      if (!binding || !ts.isCallExpression(call) || !ts.isIdentifier(call.expression) ||
          call.expression.text !== binding.name.text || call.arguments.length !== 1 ||
          !ts.isFunctionExpression(call.arguments[0]) || !call.arguments[0].asteriskToken) {
        throw Error('Default export must be makeScene2D(function* (view) { ... })');
      }
    } else throw Error('Module scope allows only imports and the default scene export; declare state inside the generator');
  }
  if (exports !== 1) throw Error('Exactly one default scene export is required');
  function literalText(node) {
    if (node && ts.isJsxExpression(node)) node = node.expression;
    return node && ts.isStringLiteralLike(node) ? node.text : undefined;
  }
  function visit(node) {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const attributes = node.attributes.properties.filter(ts.isJsxAttribute);
      const explicitKey = attributes.find(attr => attr.name.getText(source) === 'key');
      let key = literalText(explicitKey?.initializer);
      if (!explicitKey && subjectComponents.has(node.tagName.getText(source))) {
        const definition = attributes.find(attr => ['character','rig','media'].includes(attr.name.getText(source)))?.initializer;
        const call = definition && ts.isJsxExpression(definition) && definition.expression;
        if (call && ts.isCallExpression(call) && ts.isIdentifier(call.expression) &&
            (characterNames.has(call.expression.text) || rigNames.has(call.expression.text) || mediaNames.has(call.expression.text))) {
          const id = literalText(call.arguments[0]);
          if (id !== undefined) key = 'subject:' + id;
        }
      }
      if (key !== undefined) {
        if (nodeKeys.has(key)) throw Error('Duplicated node key: "' + key + '". ' +
          'KitCharacter and RiggedCharacter default to key="subject:ASSET_ID" and already are the subject root. ' +
          'Remove a wrapper with the same key; give each additional instance a unique explicit key.');
        nodeKeys.add(key);
      }
    }
    if (ts.isIdentifier(node) && banned.has(node.text)) throw Error('Unsupported scene API: ' + node.text);
    if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) throw Error('Dynamic imports are not supported');
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && assetNames.has(node.expression.text)) {
      const arg = node.arguments[0];
      if (node.arguments.length !== 1 || !ts.isStringLiteral(arg) || !Object.hasOwn(assets, arg.text)) {
        throw Error('asset() requires one exact PNG id from the supplied manifest');
      }
      usedAssets.add(arg.text);
    }
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && rigNames.has(node.expression.text)) {
      if (node.arguments.length !== 2 || !node.arguments.every(ts.isStringLiteral)) {
        throw Error('rig() requires exact character id and view string literals');
      }
      const key = node.arguments[0].text+'@'+node.arguments[1].text;
      if (!Object.hasOwn(rigs,key)) throw Error('Unknown verified rig: '+key);
      usedRigs.add(key);
    }
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && characterNames.has(node.expression.text)) {
      const arg = node.arguments[0];
      if (node.arguments.length !== 1 || !ts.isStringLiteral(arg) || !Object.hasOwn(characters,arg.text)) {
        throw Error('character() requires one exact supplied character id');
      }
      usedCharacters.add(arg.text);
    }
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && mediaNames.has(node.expression.text)) {
      const arg = node.arguments[0];
      if (node.arguments.length !== 1 || !ts.isStringLiteral(arg) || !Object.hasOwn(media,arg.text)) {
        throw Error('characterMedia() requires one exact supplied asset id');
      }
      usedMedia.add(arg.text);
    }
    if ((ts.isPropertyAccessExpression(node) && node.name.text === 'src') ||
        ((ts.isPropertyAssignment(node) || ts.isShorthandPropertyAssignment(node)) && node.name.getText(source) === 'src')) {
      throw Error('Set image sources only with <Img src={asset("ID")}/>');
    }
    if (ts.isPropertyAccessExpression(node) && ['random','constructor','__proto__','prototype'].includes(node.name.text)) throw Error('Use seeded Motion Canvas random helpers, not reflection or Math.random');
    if (ts.isElementAccessExpression(node) && !ts.isNumericLiteral(node.argumentExpression) &&
        !ts.isIdentifier(node.argumentExpression) && !ts.isBinaryExpression(node.argumentExpression)) throw Error('Computed property access must use a numeric index');
    if (ts.isStringLiteralLike(node) && /(?:https?:|data:|javascript:|<\s*(?:svg|image|foreignObject|script|iframe)\b|\bon\w+\s*=|\b(?:href|src)\s*=|url\s*\()/i.test(node.text)) {
      throw Error('Scene strings cannot load images, scripts or external resources');
    }
    if (ts.isJsxAttribute(node)) {
      const name = node.name.getText(source);
      if (name === 'src') {
        const value = node.initializer;
        const expr = value && ts.isJsxExpression(value) && value.expression;
        if (!expr || !ts.isCallExpression(expr) || !ts.isIdentifier(expr.expression) || !assetNames.has(expr.expression.text)) {
          throw Error('Image src must be asset("EXACT_ID") from @flip/assets');
        }
      } else if (/^(?:href|on[A-Z])/.test(name)) throw Error('External resources and event handlers are not supported');
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
  usedAssets.rigs = usedRigs;
  usedAssets.characters = usedCharacters;
  usedAssets.media = usedMedia;
  return usedAssets;
}
function formatDiagnostics(errors) {
  return ts.formatDiagnostics(errors, {getCanonicalFileName: f => f, getCurrentDirectory: () => here, getNewLine: () => '\n'});
}
function validateRigLayers(rig) {
  const topology = {
    pelvis:[null,'pelvis','waist'],torso:['pelvis','waist','neck'],head:['torso','neck','crown'],
  };
  for (const side of ['L','R']) {
    for (const [name,parent,start,end] of [
      ['upper_arm','torso','shoulder','elbow'],['forearm','upper_arm','elbow','wrist'],
      ['hand','forearm','wrist','finger'],['thigh','pelvis','hip','knee'],
      ['shin','thigh','knee','ankle'],['foot','shin','ankle','toe'],
    ]) topology[name+'_'+side]=[parent==='torso'||parent==='pelvis'?parent:parent+'_'+side,start+'_'+side,end+'_'+side];
  }
  const parts=rig.parts;
  if (!parts || ![1,2].includes(rig.version)) throw Error('Invalid trusted rig descriptor');
  let groups;
  if (rig.version===1) groups=Object.fromEntries(Object.keys(topology).map(n=>[n,[n]]));
  else {
    const caps=rig.capabilities;
    if (!Array.isArray(caps) || caps.some(c=>!['walk','bend','sit','reach'].includes(c)) || new Set(caps).size!==caps.length)
      throw Error('Invalid trusted rig capabilities');
    if (!caps.length) groups={torso:Object.keys(topology)};
    else {
      const spine=caps.includes('bend')||caps.includes('sit');
      const legs=spine||caps.includes('walk'),arms=caps.includes('reach');
      groups={torso:['torso','head',...(spine?[]:['pelvis'])]};
      if(spine)groups.pelvis=['pelvis'];
      for(const side of ['L','R']) {
        const [upper,forearm,hand,thigh,shin,foot]=['upper_arm','forearm','hand','thigh','shin','foot'].map(n=>n+'_'+side);
        groups[upper]=arms?[upper]:[upper,forearm,hand];
        if(arms)groups[forearm]=[forearm,hand];
        groups[thigh]=legs?[thigh]:[thigh,shin,foot];
        if(legs){groups[shin]=[shin];groups[foot]=[foot];}
      }
    }
  }
  if (Object.keys(parts).length!==Object.keys(groups).length || Object.keys(groups).some(n=>!Object.hasOwn(parts,n)))
    throw Error('Invalid trusted rig layer plan');
  const owners=Object.fromEntries(Object.entries(groups).flatMap(([n,members])=>members.map(m=>[m,n])));
  for(const [name,members] of Object.entries(groups)) {
    const part=parts[name], [parent,start,end]=topology[name];
    const owner=parent?owners[parent]:null;
    if(part.parent!==(owner===name?null:owner) || part.start!==start || part.end!==end ||
       (rig.version===2 && (!Array.isArray(part.members)||part.members.length!==members.length||members.some(m=>!part.members.includes(m)))))
      throw Error('Invalid trusted rig layer: '+name);
  }
}
export async function compileScene({code, duration, output, assets = {}, overlays = [], codeOnly = false, rigs = {}, characters = {}, media = {}}) {
  if (codeOnly && (Object.keys(assets).length || overlays.length || Object.keys(rigs).length || Object.keys(characters).length || Object.keys(media).length)) throw Error('Images and overlays are not allowed for this style');
  const used = validateSource(code, assets, codeOnly, rigs, characters, media);
  const selectedMedia = Object.fromEntries([...used.media].map(id=>[id,media[id]]));
  for (const [key, definition] of Object.entries(selectedMedia)) {
    if (key !== definition.assetId || !definition.kitId || !definition.cues) throw Error('Invalid character media definition');
    for (const cue of Object.values(definition.cues)) {
      if (!['pose','motion'].includes(cue.kind) || !Array.isArray(cue.frames) || !cue.frames.length ||
          !Array.isArray(cue.durations) || cue.frames.length !== cue.durations.length ||
          cue.durations.some(ms=>!Number.isFinite(ms)||ms<=0)) throw Error('Invalid character media cue');
      for (const id of cue.frames) {
        if (typeof assets[id] !== 'string' || !/^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(assets[id])) throw Error('Missing trusted character frame');
        used.add(id);
      }
    }
  }
  const selectedCharacters = Object.fromEntries([...used.characters].map(id=>[id,characters[id]]));
  for (const [key, definition] of Object.entries(selectedCharacters)) {
    if (definition.version !== 1 || definition.templateId !== 'xeko' || definition.assetId !== key ||
        !definition.presets?.[definition.defaultPreset]) throw Error('Invalid supplied character definition');
    for (const [id, part] of Object.entries(definition.images)) {
      const data = assets[id];
      if (typeof data !== 'string' || !/^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(data) ||
          createHash('sha256').update(Buffer.from(data.split(',')[1],'base64')).digest('hex') !== part.sha256 ||
          !Array.isArray(part.size) || part.size.length !== 2 || !part.size.every(n=>Number.isFinite(n)&&n>0)) {
        throw Error('Supplied character PNG hash/size mismatch: '+id);
      }
      used.add(id);
    }
    for (const pose of [...Object.values(definition.presets), ...Object.values(definition.kits)]) {
      for (const values of Object.values(pose.parts)) {
        for (const id of Array.isArray(values) ? values : [values]) {
          if (!Object.hasOwn(definition.images,id)) throw Error('Missing supplied character part: '+id);
        }
      }
    }
  }
  const selectedRigs = Object.fromEntries([...used.rigs].map(id=>[id,rigs[id]]));
  for (const [key,rig] of Object.entries(selectedRigs)) {
    if (key !== rig.assetId+'@'+rig.view || !Number.isFinite(rig.height) || rig.height <= 0) throw Error('Invalid trusted rig descriptor');
    validateRigLayers(rig);
    for (const part of Object.values(rig.parts)) {
      if (!Object.hasOwn(assets,part.id)) throw Error('Missing trusted rig image: '+part.id);
      const data = assets[part.id];
      if (typeof data !== 'string' || !/^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(data) ||
          createHash('sha256').update(Buffer.from(data.split(',')[1],'base64')).digest('hex') !== part.sha256) {
        throw Error('Rig PNG hash mismatch: '+part.id);
      }
      used.add(part.id);
    }
  }
  const images = Object.fromEntries([...used].map(id => [id, assets[id]]));
  for (const src of [...Object.values(images), ...overlays.filter(o => o.src).map(o => o.src)]) {
    if (typeof src !== 'string' || !/^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/]+=*$/.test(src)) throw Error('Invalid trusted image');
  }
  if (!Number.isFinite(duration) || duration <= 0 || duration > 120) throw Error('Invalid phase duration');
  const work = await fs.mkdtemp(path.join(here, '.work/scene-'));
  try {
    const scenePath = path.join(work, 'scene.tsx');
    const assetPath = path.join(work, 'assets.ts');
    const rigPath = path.join(work, 'rig.tsx');
    const rigDataPath = path.join(work, 'rig-data.ts');
    const kitPath = path.join(work, 'kit.tsx');
    const kitDataPath = path.join(work, 'kit-data.ts');
    const mediaPath = path.join(work, 'media.tsx');
    const mediaDataPath = path.join(work, 'media-data.ts');
    const safeJSON = value => JSON.stringify(value).replaceAll('<', '\\u003c');
    await fs.writeFile(assetPath, 'export const images: Record<string,string> = ' + safeJSON(images) + ';\n'
      + 'export function asset(id: string): string {if (!Object.hasOwn(images,id)) throw Error("Unknown PNG: " + id); return images[id];}\n');
    await fs.copyFile(path.join(here,'../runtime/rig.tsx'),rigPath);
    await fs.copyFile(path.join(here,'../runtime/rig-math.ts'),path.join(work,'rig-math.ts'));
    await fs.writeFile(rigDataPath, 'import {images} from "./assets"; export {images};\n'
      + 'export const definitions: Record<string,any> = '+safeJSON(selectedRigs)+';\n'
      + 'function freeze(value:any):any {if(value && typeof value === "object") {Object.values(value).forEach(freeze);Object.freeze(value);}return value;}\nfreeze(definitions);\n');
    await fs.copyFile(path.join(here,'../runtime/kit.tsx'), kitPath);
    await fs.copyFile(path.join(here,'../runtime/media.tsx'), mediaPath);
    await fs.writeFile(mediaDataPath, 'import {images} from "./assets"; export {images};\n'
      + 'export const definitions: Record<string,any> = '+safeJSON(selectedMedia)+';\n'
      + 'function freeze(value:any):any {if(value && typeof value === "object") {Object.values(value).forEach(freeze);Object.freeze(value);}return value;}\nfreeze(definitions);\n');
    await fs.writeFile(kitDataPath, 'import {images} from "./assets"; export {images};\n'
      + 'export const definitions: Record<string,any> = '+safeJSON(selectedCharacters)+';\n'
      + 'function freeze(value:any):any {if(value && typeof value === "object") {Object.values(value).forEach(freeze);Object.freeze(value);}return value;}\nfreeze(definitions);\n');
    await fs.writeFile(scenePath, code);
    const program = ts.createProgram([scenePath], {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
      moduleResolution: ts.ModuleResolutionKind.Bundler, jsx: ts.JsxEmit.ReactJSX, jsxImportSource: '@motion-canvas/2d/lib',
      strict: true, skipLibCheck: true, noEmit: true, allowSyntheticDefaultImports: true,
      baseUrl: work, paths: {'@flip/assets': [assetPath], '@flip/rig':[rigPath], '@flip/rig-data':[rigDataPath],
        '@flip/kit':[kitPath], '@flip/kit-data':[kitDataPath], '@flip/media':[mediaPath], '@flip/media-data':[mediaDataPath]}});
    const diagnostics = ts.getPreEmitDiagnostics(program);
    if (diagnostics.length) throw Error(formatDiagnostics(diagnostics));
    await fs.writeFile(path.join(work, 'project.ts'), "import {makeProject} from '@motion-canvas/core';\nimport scene from './scene?scene';\nexport default makeProject({scenes:[scene]});\n");
    const runtime = await fs.readFile(path.join(here, '../runtime/adapter.js'), 'utf8');
    const overlaySource = 'const trustedOverlays = ' + safeJSON(overlays) + ';\n';
    const rigInspection=used.rigs.size ? "import {RiggedCharacter as TrustedCharacterRig} from './rig';\n" : 'const TrustedCharacterRig = null;\n';
    const kitInspection=used.characters.size ? "import {KitCharacter as TrustedKitCharacter} from './kit';\n" : 'const TrustedKitCharacter = null;\n';
    const mediaInspection=used.media.size ? "import {KitMedia as TrustedKitMedia} from './media';\n" : 'const TrustedKitMedia = null;\n';
    await fs.writeFile(path.join(work, 'entry.js'), "import project from './project?project';\nimport {images as trustedImages} from './assets';\n"+rigInspection
      + kitInspection + mediaInspection + overlaySource + runtime.replaceAll('__PHASE_DURATION__', String(duration)));
    const result = await build({configFile: false, root: work, logLevel: 'error',
      resolve: {alias: {'@flip/assets': assetPath,'@flip/rig':rigPath,'@flip/rig-data':rigDataPath,
        '@flip/kit':kitPath,'@flip/kit-data':kitDataPath,'@flip/media':mediaPath,'@flip/media-data':mediaDataPath}},
      plugins: [{name: 'flip-html-opaque-images', enforce: 'pre', transform(source, id) {
        if (!id.replaceAll('\\', '/').endsWith('/components/Img.js')) return;
        // srcdoc has an opaque origin. Native Img must not resolve data URIs
        // against "null", or append an asset-hash query to their base64 bytes.
        return source.replace('new URL(key, window.location.origin)', "new URL(key, 'https://motion-canvas.invalid')")
          .replace('if (url.origin === window.location.origin)', "if (url.protocol !== 'data:' && url.origin === window.location.origin)");
      }}, motionCanvas({project: path.join(work, 'project.ts')}), {name: 'flip-html-entry', enforce: 'post',
        config() {return {build: {rollupOptions: {input: path.join(work, 'entry.js')}}};}}],
      build: {write: false, minify: true, target: 'es2022', lib: {entry: path.join(work, 'entry.js'), name: 'MotionScene', formats: ['iife']},
        rollupOptions: {output: {inlineDynamicImports: true}}}});
    const outputs = (Array.isArray(result) ? result : [result]).flatMap(item => item.output);
    const chunk = outputs.find(item => item.type === 'chunk' && item.isEntry);
    if (!chunk || outputs.some(item => item.type === 'asset' || (item.type === 'chunk' && item !== chunk))) throw Error('Scene must compile to one self-contained script');
    const filename = 'motion-canvas-' + createHash('sha256').update(chunk.code).digest('hex').slice(0, 24) + '.js';
    await fs.mkdir(output, {recursive: true});
    await fs.writeFile(path.join(output, filename), chunk.code);
    return {bundle: 'assets/' + filename, sha256: createHash('sha256').update(chunk.code).digest('hex')};
  } finally {await fs.rm(work, {recursive: true, force: true});}
}
if (process.argv[1] === fileURLToPath(import.meta.url)) {
  try {
    if (process.argv.includes('--check')) {
      await fs.mkdir(path.join(here, '.work'), {recursive: true});
      process.stdout.write(JSON.stringify({ready: true, version: '3.17.2'}));
    } else {
      await fs.mkdir(path.join(here, '.work'), {recursive: true});
      let inputText = '';
      for await (const chunk of process.stdin) inputText += chunk;
      const input = JSON.parse(inputText);
      const result = await compileScene(input);
      process.stdout.write(JSON.stringify(result));
    }
  } catch (error) {process.stderr.write(String(error.stack ?? error)); process.exitCode = 1;}
}
