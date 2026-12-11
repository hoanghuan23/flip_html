/** Supplied sprite parts with the calibrated run/jump gait from run_kit_demo.html. */
import {Img, Line, Node, NodeProps, Rect} from '@motion-canvas/2d';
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
  // The hoodie covers both hip joints, including the near leg's shorts.
  // Keep the whole upper-body group above the leg siblings; child zIndex
  // values only order the arms, suit and head within this group.
  private readonly upper = new Node({zIndex: 3});
  private readonly slots: Record<string, {node: Node; image: Img; clip?: Rect}> = {};
  private readonly upperSleeves: Record<string, {outline: Line; fill: Line}> = {};
  private readonly transitionForearms: Record<string, {outline: Line; fill: Line}> = {};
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
    for (const side of ['L', 'R']) {
      const outline = new Line({stroke:'#171313', lineWidth:31, lineCap:'round', zIndex:0});
      const fill = new Line({stroke:'#ff1826', lineWidth:24, lineCap:'round', zIndex:0});
      this.upper.add(outline);this.upper.add(fill);
      this.upperSleeves[side] = {outline, fill};
      const forearmOutline = new Line({stroke:'#171313', lineWidth:31, lineCap:'round', zIndex:2, opacity:0});
      const forearmFill = new Line({stroke:'#ff1826', lineWidth:24, lineCap:'round', zIndex:2, opacity:0});
      this.upper.add(forearmOutline);this.upper.add(forearmFill);
      this.transitionForearms[side] = {outline:forearmOutline, fill:forearmFill};
    }
    for (const [name, z] of [['leg_L', 0], ['legs_pair', 1], ['leg_R', 2],
                           ['transition_hand_L', 2], ['transition_hand_R', 2],
                           ['arm_L', 0], ['suit', 1], ['arm_R', 2], ['head', 3]] as const) {
      const node = new Node({key: this.key + ':' + name, zIndex: z});
      const image = new Img({key: this.key + ':' + name + ':png'});
      const clip = name.startsWith('transition_hand') ? new Rect({clip:true}) : undefined;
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
    this.hideArmTransition();
    for(const {outline,fill} of Object.values(this.upperSleeves)) {outline.opacity(0);fill.opacity(0);}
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
    this.hideArmTransition();
    const legs=parts.legs_pair as string,size=this.definition.images[legs].size;
    this.paint('legs_pair',{id:legs,pivot:[size[0]/2,8],scale:100/(size[1]-8)},[0,0]);
    this.paint('suit',this.suit(parts.suit as string,front),[0,front?10:0]);
    this.paint('head',this.head(parts.head as string),[front?0:7,-112]);
    for(const side of ['L','R'] as const) {
      const id=parts['arm_'+side] as string, info=this.definition.images[id];
      const source=info.source, size=info.size;
      const up=source.includes('/up_')||source.includes('/diagonal_up_');
      const shoulder:Point=this.poseShoulder(side,front);
      this.slots['arm_'+side].node.zIndex(front?2:side==='L'?0:2);
      if(up) {
        const pivot:Point=[size[0]*(side==='L'?.60:.43),size[1]*.79];
        const socket:Point=front?[(side==='L'?-1:1)*88,-116]:[side==='L'?-35:35,-125];
        this.paint('arm_'+side,{id,pivot,scale:front?.95:.8},socket,front?0:side==='L'?-.85:.85);
      } else if(front) {
        const curled=source.includes('/curl_front_');
        const pivot:Point=curled?[size[0]*(side==='L'?.57:.38),size[1]*.20]:
          [size[0]*(side==='L'?.78:.22),size[1]*.17];
        this.paint('arm_'+side,{id,pivot,scale:.72},shoulder);
      } else if(source.includes('/down_')) {
        // These sprites contain the forearm and hand, with a flat elbow cut.
        // Attach that cut to an elbow below the shoulder; do not rotate a
        // bent running sprite into a hanging arm or move its shoulder sideways.
        const elbow:Point=side==='L'?[44,-51]:[24,-43];
        this.paint('arm_'+side,{id,pivot:[size[0]/2,4],scale:.72},elbow,side==='L'?-.15:.08);
      } else {
        const pivot:Point=[size[0]*(side==='L'?.78:.22),size[1]*.17];
        this.paint('arm_'+side,{id,pivot,scale:.72},shoulder);
      }
    }
    this.connectPoseArms();
  }
  private poseShoulder(side:string,front:boolean):Point {
    // In this right-facing torso the far shoulder projects toward the chest,
    // behind the near arm. It is not a socket on the back/bag silhouette.
    return front?[side==='L'?-40:40,-85]:[side==='L'?22:14,-86];
  }
  private connectPoseArms() {
    // Follow the animated elbow every frame. Interpolating two independent
    // sprite positions leaves a gap while cheer changes into the laugh pose.
    const pose=this.definition.presets[this.preset],front=pose.view==='front';
    for(const side of ['L','R']) {
      const shoulder:Point=this.poseShoulder(side,front);
      const elbow=this.slots['arm_'+side].node.position();
      const visible=Math.hypot(elbow.x-shoulder[0],elbow.y-shoulder[1])>1;
      for(const line of Object.values(this.upperSleeves[side])) {
        line.points([shoulder,[elbow.x,elbow.y]]);line.opacity(visible?1:0);
        line.zIndex(front||side==='R'?2:0);
      }
      this.upperSleeves[side].outline.lineWidth(31);this.upperSleeves[side].fill.lineWidth(24);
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
    const from=this.definition.presets[this.preset].parts,to=this.definition.presets[preset].parts;
    if(view==='side_right'&&this.preset==='side_stand_right'&&
       ['HAND/up_R.png','HAND/07_ARM/up_R.png'].includes(this.definition.images[to.arm_R as string].source)) {
      yield* this.raiseSideArm(preset,duration);
      return;
    }
    if(view==='front'&&['L','R'].every(side=>
      this.definition.images[from['arm_'+side] as string].source.includes('/up_')&&
      this.definition.images[to['arm_'+side] as string].source.includes('/curl_front_'))) {
      yield* this.lowerFrontArms(preset,duration);
      return;
    }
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
      this.connectPoseArms();
    });
    // Commit the complete target, including sprite sources and visibility.
    // Transform interpolation alone cannot restore parts overwritten by an
    // earlier gait thread while this transition was running.
    this.applyPose(preset);
  }
  private *lowerFrontArms(preset:string,duration:number):ThreadGenerator {
    const from=this.definition.presets[this.preset].parts,to=this.definition.presets[preset].parts;
    const arms=(['L','R'] as const).map(side=>{
      const sourceId=from['arm_'+side] as string,targetId=to['arm_'+side] as string;
      const size=this.definition.images[sourceId].size,targetSize=this.definition.images[targetId].size;
      const shoulder:Point=[side==='L'?-40:40,-85];
      const targetPivot:Point=[targetSize[0]*(side==='L'?.57:.38),targetSize[1]*.20];
      // Landmarks on the supplied curled artwork: elbow outside the body,
      // fist in front of the chest. Match these before handing over the PNG.
      const landmark=(x:number,y:number):Point=>[
        shoulder[0]+.72*(targetSize[0]*x-targetPivot[0]),
        shoulder[1]+.72*(targetSize[1]*y-targetPivot[1])];
      const endElbow=landmark(side==='L'?.28:.70,.64);
      const endWrist=landmark(side==='L'?.65:.30,.72);
      const pivot:Point=[size[0]*(side==='L'?.60:.43),size[1]*.79];
      const wrist:Point=[size[0]*(side==='L'?.43:.59),size[1]*.21];
      const node=this.slots['arm_'+side].node,start=node.position();
      const startAngle=Math.atan2(start.y-shoulder[1],start.x-shoulder[0]);
      const endAngle=Math.atan2(endElbow[1]-shoulder[1],endElbow[0]-shoulder[0]);
      const delta=Math.atan2(Math.sin(endAngle-startAngle),Math.cos(endAngle-startAngle));
      const dx=endWrist[0]-endElbow[0],dy=endWrist[1]-endElbow[1];
      const forearmAngle=Math.atan2(dy,dx)-Math.atan2(wrist[1]-pivot[1],wrist[0]-pivot[0]);
      const turn=Math.atan2(Math.sin(forearmAngle),Math.cos(forearmAngle));
      // Keep the original fist at its own scale. Shortening the forearm must
      // not shrink the fingers, nor reveal the complete curled arm too soon.
      const hand=this.slots['transition_hand_'+side],cutHeight=46;
      hand.clip!.size([size[0],cutHeight]);
      hand.clip!.position([size[0]/2-wrist[0],cutHeight/2-wrist[1]]);
      hand.image.src(images[sourceId]);hand.image.size(size);
      hand.image.position([0,size[1]/2-cutHeight/2]);hand.node.opacity(1);
      node.opacity(0);
      return {side,node,shoulder,startAngle,delta,startRotation:node.rotation(),turn:degrees(turn),
        startLength:Math.hypot(start.x-shoulder[0],start.y-shoulder[1]),
        endLength:Math.hypot(endElbow[0]-shoulder[0],endElbow[1]-shoulder[1]),
        hand:hand.node,startScale:node.scale.x(),
        wristAngle:Math.atan2(wrist[1]-pivot[1],wrist[0]-pivot[0]),
        startForearm:Math.hypot(wrist[0]-pivot[0],wrist[1]-pivot[1])*node.scale.x(),
        endForearm:Math.hypot(dx,dy)};
    });
    this.preset=preset;this.mode='pose';
    yield* tween(duration,t=>{
      const u=smooth(t);
      for(const arm of arms) {
        const angle=arm.startAngle+arm.delta*u,length=mix(arm.startLength,arm.endLength,u);
        const elbow:Point=[arm.shoulder[0]+Math.cos(angle)*length,arm.shoulder[1]+Math.sin(angle)*length];
        const rotation=mix(arm.startRotation,arm.turn,u);
        const forearmAngle=arm.wristAngle+rotation*Math.PI/180,forearmLength=mix(arm.startForearm,arm.endForearm,u);
        const wrist:Point=[elbow[0]+Math.cos(forearmAngle)*forearmLength,elbow[1]+Math.sin(forearmAngle)*forearmLength];
        arm.node.position(elbow);
        arm.hand.position(wrist);arm.hand.rotation(rotation);arm.hand.scale(mix(arm.startScale,.72,u));
        const sleeve=this.transitionForearms[arm.side];
        for(const line of Object.values(sleeve)) {line.points([elbow,wrist]);line.opacity(1);}
        sleeve.outline.lineWidth(mix(31,23,u));sleeve.fill.lineWidth(mix(24,17,u));
      }
      this.connectPoseArms();
      for(const {outline,fill} of Object.values(this.upperSleeves)) {
        outline.lineWidth(mix(31,23,u));fill.lineWidth(mix(24,17,u));
      }
      if(t>=.4) this.paint('head',this.head(to.head as string),[0,-112]);
    });
    this.applyPose(preset);
  }
  private *raiseSideArm(preset:string,duration:number):ThreadGenerator {
    const from=this.definition.presets[this.preset].parts,to=this.definition.presets[preset].parts,arm=this.slots.arm_R.node;
    const shoulder=this.poseShoulder('R',false),start=arm.position(),angle=arm.rotation()*Math.PI/180,scale=arm.scale.x();
    const startSize=this.definition.images[from.arm_R as string].size;
    const dx=0,dy=(startSize[1]*.78-4)*scale;
    const startWrist:Point=[start.x+dx*Math.cos(angle)-dy*Math.sin(angle),start.y+dx*Math.sin(angle)+dy*Math.cos(angle)];
    const startElbow:Point=[start.x,start.y];
    const endElbow:Point=[35,-125];
    const id=to.arm_R as string,size=this.definition.images[id].size;
    const pivot:Point=[size[0]*.43,size[1]*.79],wrist:Point=[size[0]*.59,size[1]*.21];
    const endScale=.8,endRotation=.85;
    const endDx=(wrist[0]-pivot[0])*endScale,endDy=(wrist[1]-pivot[1])*endScale;
    const endWrist:Point=[endElbow[0]+endDx*Math.cos(endRotation)-endDy*Math.sin(endRotation),
      endElbow[1]+endDx*Math.sin(endRotation)+endDy*Math.cos(endRotation)];
    const startUpperAngle=Math.atan2(startElbow[1]-shoulder[1],startElbow[0]-shoulder[0]);
    const endUpperAngle=Math.atan2(endElbow[1]-shoulder[1],endElbow[0]-shoulder[0]);
    const startLowerAngle=Math.atan2(startWrist[1]-startElbow[1],startWrist[0]-startElbow[0]);
    const endLowerAngle=Math.atan2(endWrist[1]-endElbow[1],endWrist[0]-endElbow[0]);
    const upperLength=(point:Point)=>Math.hypot(point[0]-shoulder[0],point[1]-shoulder[1]);
    const startLowerLength=Math.hypot(startWrist[0]-startElbow[0],startWrist[1]-startElbow[1]);
    const endLowerLength=Math.hypot(endWrist[0]-endElbow[0],endWrist[1]-endElbow[1]);
    const hand=this.slots.transition_hand_R,cutHeight=46;
    hand.clip!.size([size[0],cutHeight]);
    hand.clip!.position([size[0]/2-wrist[0],cutHeight/2-wrist[1]]);
    hand.image.src(images[id]);hand.image.size(size);hand.image.position([0,size[1]/2-cutHeight/2]);
    hand.node.opacity(1);arm.opacity(0);this.preset=preset;this.mode='pose';
    // The shoulder remains fixed. The elbow follows its upper-arm arc, then
    // the forearm and original hand follow the elbow throughout the lift.
    yield* tween(duration,t=>{
      const u=smooth(t),upperAngle=mix(startUpperAngle,endUpperAngle,u);
      const length=mix(upperLength(startElbow),upperLength(endElbow),u);
      const elbow:Point=[shoulder[0]+Math.cos(upperAngle)*length,shoulder[1]+Math.sin(upperAngle)*length];
      const lowerAngle=mix(startLowerAngle,endLowerAngle,u),forearmLength=mix(startLowerLength,endLowerLength,u);
      const handPoint:Point=[elbow[0]+Math.cos(lowerAngle)*forearmLength,elbow[1]+Math.sin(lowerAngle)*forearmLength];
      arm.position(elbow);
      // The raised sprite points from elbow to wrist upwards. Rotate it to
      // follow the forearm arc, preserving the fist's orientation and size.
      hand.node.position(handPoint);hand.node.rotation(degrees(lowerAngle-endLowerAngle+endRotation));hand.node.scale(mix(scale,endScale,u));
      this.connectPoseArms();
      const sleeve=this.transitionForearms.R;
      for(const line of Object.values(sleeve)) {line.points([elbow,handPoint]);line.opacity(1);}
      sleeve.outline.lineWidth(31);sleeve.fill.lineWidth(24);
      if(t>=.35) this.paint('head',this.head(to.head as string),[7,-112]);
    });
    this.applyPose(preset);
  }
  private hideArmTransition() {
    for(const side of ['L','R']) {
      this.slots['transition_hand_'+side].node.opacity(0);
      for(const line of Object.values(this.transitionForearms[side])) line.opacity(0);
    }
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
