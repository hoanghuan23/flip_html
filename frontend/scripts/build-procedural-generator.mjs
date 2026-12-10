/** Build a standalone, offline research prototype. Run from any directory. */
import fs from 'node:fs/promises';
import path from 'node:path';
import {build} from 'esbuild';
import * as THREE from 'three';
import {GLTFExporter} from 'three/addons/exporters/GLTFExporter.js';

const root=path.resolve(import.meta.dirname,'../..');
const source=path.join(root,'experiments/procedural-generator');
const output=path.resolve(process.argv[2]??path.join(root,'storage/previews/procedural-generator'));
const nodePaths=[path.join(root,'frontend/node_modules')];
await fs.mkdir(output,{recursive:true});
const browser=await build({entryPoints:[path.join(source,'viewer.js')],nodePaths,bundle:true,write:false,
  format:'iife',platform:'browser',target:'chrome110',minify:true,logLevel:'silent'});
const html=(await fs.readFile(path.join(source,'index.html'),'utf8')).replace('<!-- BUNDLE -->',
  ()=>'<script>'+browser.outputFiles[0].text.replace(/<\/script/gi,'<\\/script')+'</script>');
await fs.writeFile(path.join(output,'index.html'),html);
// Compile the same geometry builder for Node; keep one Three.js instance.
const assemblyBuild=await build({entryPoints:[path.join(source,'assembly.js')],nodePaths,bundle:true,write:false,
  format:'esm',platform:'node',external:['three'],logLevel:'silent'});
const nodeSource=assemblyBuild.outputFiles[0].text.replaceAll('from "three"',
  `from ${JSON.stringify(new URL('../node_modules/three/build/three.module.js',import.meta.url).href)}`);
const {buildAssembly}=await import('data:text/javascript;base64,'+Buffer.from(nodeSource).toString('base64'));
const blueprint=JSON.parse(await fs.readFile(path.join(source,'blueprint.json'),'utf8'));
const assembly=buildAssembly(blueprint);
globalThis.FileReader=class{
  async readAsArrayBuffer(blob){this.result=await blob.arrayBuffer();this.onloadend?.();}
  async readAsDataURL(blob){this.result=`data:${blob.type};base64,${Buffer.from(await blob.arrayBuffer()).toString('base64')}`;this.onloadend?.();}
};
const glb=await new GLTFExporter().parseAsync(assembly.root,{binary:true});
await fs.writeFile(path.join(output,'generator.glb'),Buffer.from(glb));
for(const name of ['blueprint.json','research.json'])await fs.copyFile(path.join(source,name),path.join(output,name));
let triangles=0;assembly.root.traverse(n=>{if(n.isMesh)triangles+=(n.geometry.index?.count??n.geometry.attributes.position.count)/3;});
const bounds=new THREE.Box3().setFromObject(assembly.root);
const report={parts:blueprint.parts.length,meshes:assembly.meshList.length,triangles,
  bounds:{min:bounds.min.toArray(),max:bounds.max.toArray()},htmlBytes:Buffer.byteLength(html),glbBytes:glb.byteLength,
  externalModelDownloads:0,output};
await fs.writeFile(path.join(output,'build-report.json'),JSON.stringify(report,null,2)+'\n');
console.log(JSON.stringify(report));
