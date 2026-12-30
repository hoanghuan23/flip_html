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
const allowed = new Set(['@motion-canvas/core', '@motion-canvas/2d', '@flip/assets', '@flip/media', '@flip/map']);
const cartoonExports = new Set(['CartoonText', 'CartoonCard', 'CartoonArrow', 'CartoonIcon']);
const banned = new Set(['window','document','globalThis','global','self','parent','top','frames','location',
  'navigator','localStorage','sessionStorage','indexedDB','fetch','XMLHttpRequest','WebSocket','EventSource',
  'Worker','SharedWorker','ServiceWorker','importScripts','eval','Function','Reflect','Proxy','constructor',
  '__proto__','prototype','require','process','Buffer','Deno','Bun','Date','performance','crypto',
  'setTimeout','setInterval','requestAnimationFrame','queueMicrotask','setImmediate','Audio','Image',
  'SVG','Video','ShaderNode','Code','CodeBlock','Latex','useScene','usePlayback','useLogger',
  'console','Promise','URL','Blob','File','FileReader']);
export function validateSource(code, assets = {}, codeOnly = false, media = {}, cartoon = false, editorial = false) {
  if (typeof code !== 'string' || !code.trim() || code.length > 200000) throw Error('Scene code must contain 1–200000 characters');
  const source = ts.createSourceFile('scene.tsx', code, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TSX);
  if (source.parseDiagnostics.length) throw Error(formatDiagnostics(source.parseDiagnostics));
  let exports = 0;
  const assetNames = new Set();
  const usedAssets = new Set();
  const emptyPaint = [];
  const mediaNames = new Set(), usedMedia = new Set();
  const subjectComponents = new Set(), nodeKeys = new Set();
  const mapStories = new Set(), mapDataNames = new Set();
  let storyCount = 0;
  const gatedObjects = new Set(Object.values(media).flatMap(definition =>
    Object.values(definition.cues ?? {}).flatMap(cue =>
      (cue.composition?.interactions ?? []).filter(row => row.owner !== 'scene').map(row => row.assetId))));
  for (const statement of source.statements) {
    if (ts.isImportDeclaration(statement)) {
      const module = statement.moduleSpecifier.text;
      if (!(allowed.has(module) || (cartoon && module === '@flip/cartoon')) || !statement.importClause?.namedBindings ||
          !ts.isNamedImports(statement.importClause.namedBindings) || statement.importClause.name) {
        throw Error('Only named imports from @motion-canvas/core and @motion-canvas/2d are supported');
      }
      for (const spec of statement.importClause.namedBindings.elements) {
        if (module === '@flip/map') {
          if ((spec.propertyName ?? spec.name).text === 'MapStory') mapStories.add(spec.name.text);
          if ((spec.propertyName ?? spec.name).text === 'mapData') mapDataNames.add(spec.name.text);
        }
        if (module === '@flip/cartoon' && !cartoonExports.has((spec.propertyName ?? spec.name).text)) {
          throw Error('Unknown Cartoon component: ' + spec.getText(source));
        }
        if (codeOnly && (['@flip/assets','@flip/media'].includes(statement.moduleSpecifier.text) ||
            (spec.propertyName ?? spec.name).text === 'Img')) {
          throw Error('This style requires native Motion Canvas geometry and text only; images are not allowed');
        }
        if (banned.has((spec.propertyName ?? spec.name).text)) throw Error('Unsupported import: ' + spec.getText(source));
        if (statement.moduleSpecifier.text === '@flip/assets') {
          if ((spec.propertyName ?? spec.name).text !== 'asset') throw Error('Only asset may be imported from @flip/assets');
          assetNames.add(spec.name.text);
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
      if (editorial && mapStories.has(node.tagName.getText(source))) {
        const input = attributes.find(attr => attr.name.getText(source) === 'data')?.initializer;
        const expression = input && ts.isJsxExpression(input) && input.expression;
        if (!expression || !ts.isIdentifier(expression) || !mapDataNames.has(expression.text)) {
          throw Error('MapStory must receive the trusted mapData directly');
        }
        storyCount++;
      }
      const explicitKey = attributes.find(attr => attr.name.getText(source) === 'key');
      let key = literalText(explicitKey?.initializer);
      if (!explicitKey && subjectComponents.has(node.tagName.getText(source))) {
        const definition = attributes.find(attr => attr.name.getText(source) === 'media')?.initializer;
        const call = definition && ts.isJsxExpression(definition) && definition.expression;
        if (call && ts.isCallExpression(call) && ts.isIdentifier(call.expression) &&
            mediaNames.has(call.expression.text)) {
          const id = literalText(call.arguments[0]);
          if (id !== undefined) key = 'subject:' + id;
        }
      }
      if (key !== undefined) {
        if (key.startsWith('subject:') && gatedObjects.has(key.slice(8))) {
          const id = key.slice(8);
          const opacity = attributes.find(attr => attr.name.getText(source) === 'opacity')?.initializer;
          let gated = false;
          function findGate(expression) {
            if (ts.isCallExpression(expression) && ts.isPropertyAccessExpression(expression.expression) &&
                expression.expression.name.text === 'sceneOpacity' && literalText(expression.arguments[0]) === id) gated = true;
            ts.forEachChild(expression, findGate);
          }
          if (opacity) findGate(opacity);
          if (!gated) throw Error('Object ' + id + ' is included/stored in character frames. ' +
            'Remove its duplicate scene drawing or gate this root opacity with actor().sceneOpacity("' + id + '").');
        }
        if (nodeKeys.has(key)) throw Error('Duplicated node key: "' + key + '". ' +
          'KitMedia defaults to key="subject:ASSET_ID" and already is the subject root. ' +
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
      if ((name === 'fill' || name === 'stroke') && literalText(node.initializer) === 'none') {
        emptyPaint.push(node.initializer);
      }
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
  if (editorial && storyCount !== 1) throw Error('Editorial map scenes require exactly one <MapStory data={mapData}/> from @flip/map');
  usedAssets.media = usedMedia;
  // SVG uses "none" for absent paint. Motion Canvas expects null.
  if (emptyPaint.length) {
    const parts = [];
    let start = 0;
    for (const value of emptyPaint) {
      parts.push(code.slice(start, value.getStart(source)), '{null}');
      start = value.end;
    }
    usedAssets.normalizedCode = parts.join('') + code.slice(start);
  }
  return usedAssets;
}
function formatDiagnostics(errors) {
  return ts.formatDiagnostics(errors, {getCanonicalFileName: f => f, getCurrentDirectory: () => here, getNewLine: () => '\n'});
}
export async function compileScene({code, duration, output, assets = {}, overlays = [], codeOnly = false, media = {}, cartoon = false, presentation = null, mapData = null}) {
  if (codeOnly && (Object.keys(assets).length || overlays.length || Object.keys(media).length)) throw Error('Images and overlays are not allowed for this style');
  const used = validateSource(code, assets, codeOnly, media, cartoon, mapData?.layout === 'editorial');
  if (presentation) {
    const {background, actor, cue} = presentation;
    if (used.has(background) || used.media.has(actor)) throw Error('Only draw the lesson inside the whiteboard');
    if (!Object.hasOwn(assets, background) || !media[actor]?.cues?.[cue]) throw Error('Missing whiteboard resources');
    used.add(background);
    used.media.add(actor);
  }
  const selectedMedia = Object.fromEntries([...used.media].map(id=>[id,media[id]]));
  for (const [key, definition] of Object.entries(selectedMedia)) {
    if (key !== definition.assetId || (!definition.kitId && definition.kind !== 'png_speaker') ||
        !definition.cues) throw Error('Invalid character media definition');
    for (const cue of Object.values(definition.cues)) {
      if (!['pose','motion'].includes(cue.kind) || !Array.isArray(cue.durations) || !cue.durations.length ||
          cue.durations.some(ms=>!Number.isFinite(ms)||ms<=0)) throw Error('Invalid character media cue');
      if (!Array.isArray(cue.frames) || !cue.frames.length || cue.frames.length !== cue.durations.length)
        throw Error('Invalid character media frames');
      const speech = cue.speech;
      if (speech && (typeof speech.states !== 'string' || !/^[012]{1,3601}$/.test(speech.states) ||
          !Number.isFinite(speech.audioEnd) || speech.audioEnd <= 0 || speech.audioEnd > duration + .01 ||
          typeof speech.smile !== 'boolean' || !Array.isArray(cue.size) || cue.size.length !== 2 ||
          !Array.isArray(speech.patches) || speech.patches.length !== cue.frames.length ||
          !speech.patches.some(Boolean) || speech.patches.some(patch => patch !== null && (
            !Array.isArray(patch.rect) || patch.rect.length !== 4 ||
            patch.rect.some((value, i) => !Number.isInteger(value) || value < (i < 2 ? 0 : 1)) ||
            patch.rect[0] + patch.rect[2] > cue.size[0] || patch.rect[1] + patch.rect[3] > cue.size[1] ||
            !Array.isArray(patch.images) || patch.images.length !== 3)))) {
        throw Error('Invalid character speech frames');
      }
      for (const id of [...cue.frames, ...(speech?.patches.flatMap(patch => patch?.images ?? []) ?? [])]) {
        if (typeof assets[id] !== 'string' || !/^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(assets[id])) throw Error('Missing trusted character frame');
        used.add(id);
      }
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
    const mediaPath = path.join(work, 'media.tsx');
    const mediaDataPath = path.join(work, 'media-data.ts');
    const mapPath = path.join(work, 'map.tsx');
    const mapDataPath = path.join(work, 'map-data.ts');
    const cartoonPath = path.join(work, 'cartoon.tsx');
    const aliases = {'@flip/assets': assetPath, '@flip/media': mediaPath, '@flip/media-data': mediaDataPath};
    const safeJSON = value => JSON.stringify(value).replaceAll('<', '\\u003c');
    if (mapData) {
      await fs.copyFile(path.join(here, '../runtime/map.tsx'), mapPath);
      await fs.writeFile(mapDataPath, 'export const mapData = ' + safeJSON(mapData) + ' as const;\n');
      aliases['@flip/map'] = mapPath;
    }
    if (cartoon) {
      await fs.copyFile(path.join(here, '../runtime/cartoon.tsx'), cartoonPath);
      aliases['@flip/cartoon'] = cartoonPath;
    }
    await fs.writeFile(assetPath, 'export const decoded = new Map<string, HTMLImageElement>();\n'
      + 'export const images: Record<string,string> = ' + safeJSON(images) + ';\n'
      + 'export function asset(id: string): string {if (!Object.hasOwn(images,id)) throw Error("Unknown PNG: " + id); return images[id];}\n');
    await fs.copyFile(path.join(here,'../runtime/media.tsx'), mediaPath);
    await fs.writeFile(mediaDataPath, 'export {images, decoded} from "./assets";\n'
      + 'export const definitions: Record<string,any> = '+safeJSON(selectedMedia)+';\n'
      + 'function freeze(value:any):any {if(value && typeof value === "object") {Object.values(value).forEach(freeze);Object.freeze(value);}return value;}\nfreeze(definitions);\n');
    await fs.writeFile(scenePath, used.normalizedCode ?? code);
    const program = ts.createProgram([scenePath], {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
      moduleResolution: ts.ModuleResolutionKind.Bundler, jsx: ts.JsxEmit.ReactJSX, jsxImportSource: '@motion-canvas/2d/lib',
      strict: true, skipLibCheck: true, noEmit: true, allowSyntheticDefaultImports: true,
      baseUrl: work, paths: Object.fromEntries(Object.entries(aliases).map(([name, file]) => [name, [file]]))});
    const diagnostics = ts.getPreEmitDiagnostics(program);
    if (diagnostics.length) throw Error(formatDiagnostics(diagnostics));
    await fs.writeFile(path.join(work, 'project.ts'), "import {makeProject} from '@motion-canvas/core';\nimport scene from './scene?scene';\nexport default makeProject({scenes:[scene]});\n");
    const runtime = await fs.readFile(path.join(here, '../runtime/adapter.js'), 'utf8');
    const hostSource = presentation ? "import {definitions as trustedDefinitions} from './media-data';\n" : '';
    const stageSource = 'const presentation = ' + safeJSON(presentation) + ';\n';
    const overlaySource = 'const trustedOverlays = ' + safeJSON(overlays) + ';\n';
    const mediaInspection=used.media.size ? "import {KitMedia as TrustedKitMedia} from './media';\n" : 'const TrustedKitMedia = null;\n';
    await fs.writeFile(path.join(work, 'entry.js'), "import project from './project?project';\nimport {images as trustedImages, decoded} from './assets';\n"
      + mediaInspection + hostSource + stageSource + overlaySource + runtime.replaceAll('__PHASE_DURATION__', String(duration)));
    const result = await build({configFile: false, root: work, logLevel: 'error',
      resolve: {alias: aliases},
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
    return {bundle: 'assets/' + filename, sha256: createHash('sha256').update(chunk.code).digest('hex'),
      normalizedCode: used.normalizedCode};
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
