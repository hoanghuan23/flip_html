/** Supplied sprite parts with the calibrated run/jump gait from run_kit_demo.html. */
import {Img, Node, NodeProps, Rect} from '@motion-canvas/2d';
import {ThreadGenerator, tween} from '@motion-canvas/core';
import {definitions, images} from '@flip/kit-data';

type Point = [number, number];
interface Pose {view: string; parts: Record<string, string | string[]>}
export interface CharacterDefinition {
  version: number; templateId: string; assetId: string; defaultPreset: string;
  presets: Record<string, Pose>; kits: Record<string, Pose>;
  images: Record<string, {size: Point; sha256: string; source: string; visible_bbox: [number,number,number,number]}>;
}
export function character(id: string): CharacterDefinition {
  const value = definitions[id];
  if (!value) throw Error('Unknown supplied character: ' + id);
  return value as CharacterDefinition;
}
interface Props extends NodeProps {character: CharacterDefinition; preset?: string; height?: number}
interface Part {id: string; pivot: Point; scale: number; mirror?: boolean; size?: Point; sole?: Point[]}
interface Limb {part: Part; angle: number; contact?: boolean}
const TAU = Math.PI * 2;
const fract = (t: number) => ((t % 1) + 1) % 1;
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
const smooth = (t: number) => t * t * (3 - 2 * t);
const degrees = (t: number) => t * 180 / Math.PI;

export class KitCharacter extends Node {
  private readonly definition: CharacterDefinition;
  private readonly body = new Node({});
  private readonly upper = new Node({});
  private readonly slots: Record<string, {node: Node; image: Img; clip?: Rect}> = {};
  private preset: string;
  private phase = 0;
  private unit: number;
  private mode = 'pose';
  private jumpProgress = 0;
  private jumpHeight = 0;
  private lean = .075;

  constructor({character: definition, preset, height = 340, ...props}: Props) {
    if (!Object.values(definitions).includes(definition)) throw Error('Use a verified character() definition');
    super({...props, key: props.key ?? 'subject:' + definition.assetId});
    this.definition = definition;
    this.preset = preset ?? definition.defaultPreset;
    this.requirePreset(this.preset);
    if (!Number.isFinite(height) || height <= 0) throw Error('Character height must be positive');
    this.unit = height / 350;
    this.add(this.body);
    this.body.scale(this.unit);
    this.body.add(this.upper);
    for (const [name, z] of [['leg_L', 0], ['legs_pair', 1], ['leg_R', 2],
                           ['upper_arm_L', 0], ['upper_arm_R', 2],
                           ['arm_L', 0], ['suit', 1], ['arm_R', 2], ['head', 3]] as const) {
      const node = new Node({key: this.key + ':' + name, zIndex: z});
      const image = new Img({key: this.key + ':' + name + ':png'});
      const clip = name.startsWith('upper_arm') ? new Rect({clip:true}) : undefined;
      if(clip) {clip.add(image);node.add(clip);} else node.add(image);
      (name.startsWith('leg') ? this.body : this.upper).add(node);
      this.slots[name] = {node, image, clip};
    }
    this.applyPose(this.preset);
  }
  private requirePreset(preset: string) {
    if (!this.definition.presets[preset]) throw Error('Preset was not planned for this character: ' + preset);
  }
  private kit(kind: 'run' | 'jump') {
    const view = this.definition.presets[this.preset].view;
    const key = 'side_' + kind + (view === 'side_left' ? '_left' : '_right');
    const kit = this.definition.kits[key];
    if (!kit || view === 'front') throw Error('No supplied ' + kind + ' kit for ' + view);
    return kit;
  }
  private paint(slot: string, part: Part, socket: Point, angle = 0) {
    const item = this.slots[slot], info = this.definition.images[part.id];
    if (!info || !images[part.id]) throw Error('Missing verified character part: ' + part.id);
    item.node.opacity(1);
    item.node.position(socket);
    item.node.rotation(degrees(angle));
    item.node.scale([part.scale * (part.mirror ? -1 : 1), part.scale]);
    item.image.src(images[part.id]);
    const size = part.size ?? info.size;
    item.image.size(size);
    item.image.position([size[0] / 2 - part.pivot[0], size[1] / 2 - part.pivot[1]]);
  }
  private head(id: string): Part {
    const size = this.definition.images[id].size;
    const width = 178, height = width * size[1] / size[0];
    return {id, pivot: [width * .5, height * .94], scale: .84, size: [width, height]};
  }
  private suit(id: string, front: boolean): Part {
    const info = this.definition.images[id], size = info.size;
    if(front) {
      // Front artwork has large transparent margins. Anchor the actual painted
      // hem/collar, preserving the raw PNG and its aspect ratio.
      const [left,,right,bottom] = info.visible_bbox;
      return {id, pivot:[(left+right)/2,bottom], scale:110/(right-left)};
    }
    const width = 170, height = width * size[1] / size[0];
    return {id, pivot: [width * .482, height * .906], scale: .66, size: [width, height]};
  }
  private leg(phase: number, side: 'L' | 'R'): Limb {
    const frames = [
      {pivot: [35, 19], foot: [88, 121], sole: [[74,111],[88,121],[99,112],[114,82]]},
      {pivot: [45, 19], foot: [62, 120], mirror: true, sole: [[51,105],[62,120],[77,108],[96,64]]},
      {pivot: [36, 19], foot: [87, 119], sole: [[73,108],[87,119],[112,100],[137,80]]},
      {pivot: [34, 19], foot: [98, 113], sole: [[73,86],[98,113],[109,98],[121,63]]},
    ];
    const keys = [{at:0,frame:2,angle:-.20},{at:.36,frame:2,angle:.72},
      {at:.52,frame:0,angle:1.70,swapAt:.75},{at:.69,frame:1,angle:.90},
      {at:.84,frame:2,angle:-.45},{at:1,frame:2,angle:-.20}];
    const p = fract(phase);
    let i = 0;
    while (i < keys.length - 2 && p >= keys[i+1].at) i++;
    const a = keys[i], b = keys[i+1], u = (p-a.at)/(b.at-a.at);
    const index = u < (a.swapAt ?? .5) ? a.frame : b.frame;
    const frame = frames[index];
    const dx = (frame.foot[0]-frame.pivot[0]) * (frame.mirror ? -1 : 1), dy = frame.foot[1]-frame.pivot[1];
    const kit = this.kit('run');
    const part: Part = {id: (kit.parts['leg_'+side+'_poses'] as string[])[index],
      pivot: frame.pivot as Point, mirror: frame.mirror, sole: frame.sole as Point[],
      scale: Math.hypot(51,100)*.79/Math.hypot(dx,dy)};
    return {part, angle: mix(a.angle,b.angle,smooth(u)) + Math.atan2(100,51)-Math.atan2(dy,dx), contact:p<.36};
  }
  private arm(phase: number): Limb {
    const wave = Math.cos(TAU*phase), index = wave>.45 ? 0 : wave>-.2 ? 3 : wave>-.75 ? 1 : 2;
    const frames = [{pivot:[24,99],wrist:[113,39],scale:.64}, {pivot:[27,29],wrist:[120,64],scale:.64},
      {pivot:[51,24],wrist:[45,106],scale:.72}, {pivot:[29,29],wrist:[132,60],scale:.64}];
    const frame = frames[index];
    return {part:{id:(this.kit('run').parts.arm_poses as string[])[index],pivot:frame.pivot as Point,scale:frame.scale},
      angle:Math.PI/2-(.4+1.2*wave)-Math.atan2(frame.wrist[1]-frame.pivot[1],frame.wrist[0]-frame.pivot[0])};
  }
  private floor(limb: Limb, socket: Point) {
    const part=limb.part, c=Math.cos(limb.angle),s=Math.sin(limb.angle);
    return Math.max(...part.sole!.map(([x,y])=>socket[1]+part.scale*((x-part.pivot[0])*(part.mirror?-1:1)*s+(y-part.pivot[1])*c)));
  }
  private applyRun() {
    const view=this.definition.presets[this.preset].view, left=view==='side_left';
    this.body.scale([this.unit*(left?-1:1),this.unit]);
    this.slots.legs_pair.node.opacity(0);
    this.slots.upper_arm_L.node.opacity(0);this.slots.upper_arm_R.node.opacity(0);
    this.slots.arm_L.node.zIndex(0);this.slots.arm_R.node.zIndex(2);
    let near=this.leg(this.phase,'R'), far=this.leg(this.phase+.5,'L');
    const jumping=this.mode==='jump';
    if(jumping) {
      const kit=this.kit('jump');
      const part=(side:string):Part=>({id:(kit.parts['leg_'+side+'_poses'] as string[])[0],pivot:[40,18],scale:.78,
        sole:[[62,105],[90,111],[112,91]]});
      near={part:part('R'),angle:-.12+.08*Math.sin(this.jumpProgress*Math.PI)};
      far={part:part('L'),angle:mix(.32,.16,this.jumpProgress)};
    }
    const nearArm=this.arm(jumping ? .15+this.jumpProgress*.18 : this.phase+.5);
    const farArm=this.arm(jumping ? .65+this.jumpProgress*.18 : this.phase);
    const floor=Math.max(this.floor(near,[7,0]),this.floor(far,[-7,-2]));
    const flight=!near.contact&&!far.contact;
    const lift=jumping?this.jumpHeight*Math.sin(Math.PI*this.jumpProgress):
      flight?Math.max(0,7*Math.sin(Math.PI*((fract(this.phase*2)-.72)/.28))):0;
    this.body.y(-(floor+lift)*this.unit);
    this.upper.rotation(degrees(this.lean));
    this.paint('leg_L',far.part,[-7,-2],far.angle);
    this.paint('leg_R',near.part,[7,0],near.angle);
    this.paint('arm_L',farArm.part,[-2,-86],farArm.angle);
    this.paint('arm_R',nearArm.part,[14,-84],nearArm.angle);
    const kit=this.kit('run');
    this.paint('suit',this.suit(kit.parts.suit as string,false),[0,0]);
    this.paint('head',this.head(kit.parts.head as string),[7,-112],-.035+.018*Math.sin(this.phase*TAU*2));
    // Left-facing originals are mirrored into the calibrated right-facing space
    // before the complete assembly is mirrored back into its requested view.
    for(const {image} of Object.values(this.slots)) {
      image.scale.x(left?-1:1);
      if(left) image.position.x(-image.position.x());
    }
  }
  private applyPose(preset:string) {
    const pose=this.definition.presets[preset],parts=pose.parts,front=pose.view==='front';
    this.body.scale(this.unit);
    this.body.y(-100*this.unit);
    this.upper.rotation(0);
    for(const {image} of Object.values(this.slots)) image.scale.x(1);
    this.slots.leg_L.node.opacity(0);this.slots.leg_R.node.opacity(0);
    this.slots.upper_arm_L.node.opacity(0);this.slots.upper_arm_R.node.opacity(0);
    const legs=parts.legs_pair as string,size=this.definition.images[legs].size;
    this.paint('legs_pair',{id:legs,pivot:[size[0]/2,8],scale:100/(size[1]-8)},[0,0]);
    this.paint('suit',this.suit(parts.suit as string,front),[0,front?10:0]);
    this.paint('head',this.head(parts.head as string),[front?0:7,-112]);
    for(const side of ['L','R'] as const) {
      const id=parts['arm_'+side] as string, info=this.definition.images[id];
      const source=info.source, size=info.size;
      const up=source.includes('/up_')||source.includes('/diagonal_up_');
      const pivot:Point=[size[0]*(side==='L'?.78:.22),up?size[1]*.88:size[1]*.17];
      let socket:Point = [front?(side==='L'?-43:43):(side==='L'?-2:14),-86];
      if(up) {
        // The raised-hand sprite supplies the forearm. Reuse its painted sleeve
        // for the upper arm, clipping away the hand without editing the PNG.
        // Both segments stay attached to the shoulder/elbow, even beside a large head.
        const item=this.slots['upper_arm_'+side], angle=side==='L'?-.8:.8;
        const length=size[1]*.42*1.2;
        item.node.opacity(1);item.node.position(socket);item.node.rotation(degrees(angle));item.node.scale(1.2);
        item.clip!.size([size[0]*.8,size[1]*.49]);
        item.clip!.position([0,-size[1]*.175]);
        item.image.src(images[id]);item.image.size(size);item.image.position([0,-size[1]*.205]);
        socket=[socket[0]+length*Math.sin(angle),socket[1]-length*Math.cos(angle)];
      }
      this.slots['arm_'+side].node.zIndex(side==='L'?0:2);
      this.paint('arm_'+side,{id,pivot,scale:up ? .95 : .72},socket);
    }
  }
  public *run(duration:number,options:{cadence?:number;endCadence?:number;lean?:number}={}):ThreadGenerator {
    this.checkDuration(duration);this.kit('run');
    const cadence=options.cadence??2.5,end=options.endCadence??cadence;
    if(![cadence,end].every(n=>Number.isFinite(n)&&n>=0&&n<=8)||cadence+end<=0) throw Error('Run cadence must be 0–8 cycles/s');
    const start=this.phase;this.mode='run';this.lean=options.lean??.075;
    yield* tween(duration,t=>{this.phase=start+duration*(cadence*t+(end-cadence)*t*t/2);this.applyRun();});
  }
  public *jump(duration:number,options:{height?:number}={}):ThreadGenerator {
    this.checkDuration(duration);this.kit('jump');
    const height=options.height??140;
    if(!Number.isFinite(height)||height<0||height>600) throw Error('Invalid jump height');
    this.mode='jump';this.jumpHeight=height/this.unit;
    const start=this.phase;
    yield* tween(duration,t=>{this.jumpProgress=t;this.phase=start+t;this.applyRun();});
    this.mode='run';this.applyRun();
  }
  public *poseTo(preset:string,duration:number):ThreadGenerator {
    this.checkDuration(duration);this.requirePreset(preset);
    const view=this.definition.presets[preset].view, oldView=this.definition.presets[this.preset].view;
    if(view!==oldView) throw Error('Change camera/view with a scene cut and a new KitCharacter preset');
    const before=Object.fromEntries(Object.entries(this.slots).map(([name,{node}])=>[name,{position:node.position(),rotation:node.rotation()}]));
    const bodyY=this.body.y(),upperAngle=this.upper.rotation();
    this.preset=preset;this.mode='pose';this.applyPose(preset);
    const after=Object.fromEntries(Object.entries(this.slots).map(([name,{node}])=>[name,{position:node.position(),rotation:node.rotation()}]));
    yield* tween(duration,t=>{
      const u=smooth(t);this.body.y(mix(bodyY,-100*this.unit,u));this.upper.rotation(mix(upperAngle,0,u));
      for(const [name,{node}] of Object.entries(this.slots)) {
        node.position(before[name].position.lerp(after[name].position,u));
        const swing=name==='arm_L'?-20:name==='arm_R'?20:0;
        node.rotation(mix(before[name].rotation,after[name].rotation,u)+swing*Math.sin(Math.PI*t));
      }
    });
  }
  public *laugh(duration:number):ThreadGenerator {
    this.checkDuration(duration);
    const pose=this.definition.presets[this.preset];
    if(pose.view!=='front') throw Error('Laugh requires a planned front preset');
    const start=this.upper.y();
    yield* tween(duration,t=>{this.upper.y(start-2.5*Math.sin(t*duration*TAU*4));
      this.slots.head.node.rotation(1.5*Math.sin(t*duration*TAU*4));});
    this.upper.y(start);this.slots.head.node.rotation(0);
  }
  private checkDuration(duration:number) {
    if(!Number.isFinite(duration)||duration<=0||duration>120) throw Error('Character action duration must be 0–120 seconds');
  }
  public inspectKit() {return {assetId:this.definition.assetId,preset:this.preset,mode:this.mode,phase:this.phase};}
}
