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
const allowed = new Set(['@motion-canvas/core', '@motion-canvas/2d']);
const banned = new Set(['window','document','globalThis','global','self','parent','top','frames','location',
  'navigator','localStorage','sessionStorage','indexedDB','fetch','XMLHttpRequest','WebSocket','EventSource',
  'Worker','SharedWorker','ServiceWorker','importScripts','eval','Function','Reflect','Proxy','constructor',
  '__proto__','prototype','require','process','Buffer','Deno','Bun','Date','performance','crypto',
  'setTimeout','setInterval','requestAnimationFrame','queueMicrotask','setImmediate','Audio','Image',
  'Img','Video','ShaderNode','Code','CodeBlock','Latex','useScene','usePlayback','useLogger',
  'console','Promise','URL','Blob','File','FileReader']);
export function validateSource(code) {
  if (typeof code !== 'string' || !code.trim() || code.length > 200000) throw Error('Scene code must contain 1–200000 characters');
  const source = ts.createSourceFile('scene.tsx', code, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TSX);
  if (source.parseDiagnostics.length) throw Error(formatDiagnostics(source.parseDiagnostics));
  let exports = 0;
  for (const statement of source.statements) {
    if (ts.isImportDeclaration(statement)) {
      if (!allowed.has(statement.moduleSpecifier.text) || !statement.importClause?.namedBindings ||
          !ts.isNamedImports(statement.importClause.namedBindings) || statement.importClause.name) {
        throw Error('Only named imports from @motion-canvas/core and @motion-canvas/2d are supported');
      }
      for (const spec of statement.importClause.namedBindings.elements) {
        if (banned.has((spec.propertyName ?? spec.name).text)) throw Error('Unsupported import: ' + spec.getText(source));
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
  function visit(node) {
    if (ts.isIdentifier(node) && banned.has(node.text)) throw Error('Unsupported scene API: ' + node.text);
    if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) throw Error('Dynamic imports are not supported');
    if (ts.isPropertyAccessExpression(node) && ['random','constructor','__proto__','prototype'].includes(node.name.text)) throw Error('Use seeded Motion Canvas random helpers, not reflection or Math.random');
    if (ts.isElementAccessExpression(node) && !ts.isNumericLiteral(node.argumentExpression) &&
        !ts.isIdentifier(node.argumentExpression) && !ts.isBinaryExpression(node.argumentExpression)) throw Error('Computed property access must use a numeric index');
    if (ts.isStringLiteralLike(node) && /(?:https?:|data:|javascript:|<\s*(?:image|foreignObject|script|iframe)\b|\bon\w+\s*=|\b(?:href|src)\s*=|url\s*\()/i.test(node.text.replaceAll('http://www.w3.org/2000/svg', ''))) {
      throw Error('Scene strings cannot load images, scripts or external resources');
    }
    if (ts.isJsxAttribute(node) && /^(?:src|href|on[A-Z])/.test(node.name.getText(source))) throw Error('External resources and event handlers are not supported');
    ts.forEachChild(node, visit);
  }
  visit(source);
}
function formatDiagnostics(errors) {
  return ts.formatDiagnostics(errors, {getCanonicalFileName: f => f, getCurrentDirectory: () => here, getNewLine: () => '\n'});
}
export async function compileScene({code, duration, output}) {
  validateSource(code);
  if (!Number.isFinite(duration) || duration <= 0 || duration > 120) throw Error('Invalid phase duration');
  const work = await fs.mkdtemp(path.join(here, '.work/scene-'));
  try {
    const scenePath = path.join(work, 'scene.tsx');
    await fs.writeFile(scenePath, code);
    const program = ts.createProgram([scenePath], {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
      moduleResolution: ts.ModuleResolutionKind.Bundler, jsx: ts.JsxEmit.ReactJSX, jsxImportSource: '@motion-canvas/2d/lib',
      strict: true, skipLibCheck: true, noEmit: true, allowSyntheticDefaultImports: true});
    const diagnostics = ts.getPreEmitDiagnostics(program);
    if (diagnostics.length) throw Error(formatDiagnostics(diagnostics));
    await fs.writeFile(path.join(work, 'project.ts'), "import {makeProject} from '@motion-canvas/core';\nimport scene from './scene?scene';\nexport default makeProject({scenes:[scene]});\n");
    const runtime = await fs.readFile(path.join(here, '../runtime/adapter.js'), 'utf8');
    await fs.writeFile(path.join(work, 'entry.js'), "import project from './project?project';\n" + runtime.replaceAll('__PHASE_DURATION__', String(duration)));
    const result = await build({configFile: false, root: work, logLevel: 'error',
      plugins: [motionCanvas({project: path.join(work, 'project.ts')}), {name: 'flip-html-entry', enforce: 'post',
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
