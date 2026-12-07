/** Trusted PNG skeleton. Generated scenes can only select verified rig IDs. */
import {Img, Node, NodeProps} from '@motion-canvas/2d';
import {ThreadGenerator, tween, Vector2} from '@motion-canvas/core';
import {definitions, images} from '@flip/rig-data';
import {Point, add, sub, mul, mix, length, rotate, smooth, solveTwoBone, bendSide, planWalk, footAt} from './rig-math';

interface Part {
  id: string; parent: string|null; start: string; end: string; pivot: Point; tip: Point; size: Point; z: number;
}
export interface RigDefinition {
  version: number; assetId: string; view: string; height: number; groundY: number;
  smoothing?: boolean;
  capabilities?: string[];
  joints: Record<string, Point>; parts: Record<string,Part>;
}
export function rig(id: string, view: string): RigDefinition {
  const value = definitions[id+'@'+view];
  if (!value) throw Error('Unknown verified character rig: '+id+'@'+view);
  return value as RigDefinition;
}
interface PoseOptions {seat?: Point; feet?: {L: Point; R: Point}}
interface RigProps extends NodeProps {rig: RigDefinition; height?: number}
interface State {pelvis: Point; bend: number; head: number; swing: number; feet: Record<string,Point>; hands: Record<string,Point|null>}
export class RiggedCharacter extends Node {
  private readonly definition: RigDefinition;
  private readonly unit: number;
  private readonly rest: Record<string,Point> = {};
  private readonly bones: Record<string,Node> = {};
  private state: State;
  private solved: Record<string,Point> = {};
  private contacts: Record<string,{stance:boolean; contact:number; point:Point}> = {};
  private bindings: {prop:Node; side:'L'|'R'; parent:Node|null; offset:Point; angle:number; rotation:number}[] = [];
  private mode = 'stand';
  private maxError = 0;

  constructor({rig:definition,height=320,...props}:RigProps) {
    if (!Object.values(definitions).includes(definition)) throw Error('RiggedCharacter requires a verified rig() definition');
    super({...props,key:props.key ?? 'subject:'+definition.assetId});
    this.definition=definition;
    this.unit=height/definition.height;
    if (!Number.isFinite(this.unit) || this.unit<=0) throw Error('Rig: height must be finite and positive');
    const origin:Point=[(definition.joints.ankle_L[0]+definition.joints.ankle_R[0])/2,definition.groundY];
    for (const [name,point] of Object.entries(definition.joints)) this.rest[name]=sub(point,origin);
    this.state={pelvis:[0,0],bend:0,head:0,swing:0,
      feet:{L:[...this.rest.ankle_L],R:[...this.rest.ankle_R]},hands:{L:null,R:null}};
    for (const [name,part] of Object.entries(definition.parts)) {
      const bone=new Node({key:this.key+':'+name,zIndex:part.z});
      bone.add(new Img({key:this.key+':'+name+':png',src:images[part.id],size:part.size,
        smoothing:definition.smoothing??true,
        position:[part.size[0]/2-part.pivot[0],part.size[1]/2-part.pivot[1]]}));
      this.bones[name]=bone;
      this.add(bone);
    }
    this.apply();
  }
  private toLocal(point:Point):Point {
    const p=new Vector2(point).transformAsPoint(this.localToParent().inverse());
    return [p.x/this.unit,p.y/this.unit];
  }
  private toParent(point:Point):Point {
    const p=new Vector2(mul(point,this.unit)).transformAsPoint(this.localToParent());
    return [p.x,p.y];
  }
  private boneLength(a:string,b:string) {return length(sub(this.rest[b],this.rest[a]));}
  private requireCapability(capability:string) {
    if (this.definition.version>=2 && !this.definition.capabilities?.includes(capability))
      throw Error('Rig: '+capability+' needs articulated image layers; add this action to the screenplay and rebuild the character');
  }
  private apply() {
    const r=this.rest,s=this.state,p:Record<string,Point>={};
    p.pelvis=add(r.pelvis,s.pelvis);
    p.waist=add(r.waist,s.pelvis);
    p.neck=add(p.waist,rotate(sub(r.neck,r.waist),s.bend));
    p.crown=add(p.neck,rotate(sub(r.crown,r.neck),s.bend+s.head));
    this.maxError=0;
    for (const side of ['L','R'] as const) {
      const hip='hip_'+side,knee='knee_'+side,ankle='ankle_'+side,toe='toe_'+side;
      p[hip]=add(r[hip],s.pelvis);
      // Tiny errors in a straight rest knee must not make one knee bend backwards
      // in a side/three-quarter walk. Both knees flex toward the facing direction.
      const restingLeg=this.definition.version>=2 && !this.definition.capabilities?.some(c=>['walk','bend','sit'].includes(c));
      const kneeSide=restingLeg?bendSide(r[hip],r[knee],r[ankle],side==='L'?1:-1):
        this.definition.view.includes('left')?1:this.definition.view.includes('right')?-1:
        bendSide(r[hip],r[knee],r[ankle],side==='L'?1:-1);
      const leg=solveTwoBone(p[hip],s.feet[side],this.boneLength(hip,knee),this.boneLength(knee,ankle),kneeSide);
      p[knee]=leg.joint;p[ankle]=leg.end;p[toe]=add(leg.end,sub(r[toe],r[ankle]));
      this.maxError=Math.max(this.maxError,leg.error*this.unit);
      const shoulder='shoulder_'+side,elbow='elbow_'+side,wrist='wrist_'+side,finger='finger_'+side;
      p[shoulder]=add(p.waist,rotate(sub(r[shoulder],r.waist),s.bend));
      const swing=s.swing*(side==='L'?1:-1);
      // Relaxed arms hang with gravity while the spine bends; rotating them as
      // part of the torso would sweep the hands backwards like a rigid cutout.
      const hand=s.hands[side] ?? add(p[shoulder],rotate(sub(r[wrist],r[shoulder]),swing));
      const arm=solveTwoBone(p[shoulder],hand,this.boneLength(shoulder,elbow),this.boneLength(elbow,wrist),
        bendSide(r[shoulder],r[elbow],r[wrist],side==='L'?1:-1));
      p[elbow]=arm.joint;p[wrist]=arm.end;
      const a=Math.atan2(arm.end[1]-arm.joint[1],arm.end[0]-arm.joint[0]);
      const b=Math.atan2(r[wrist][1]-r[elbow][1],r[wrist][0]-r[elbow][0]);
      p[finger]=add(p[wrist],rotate(sub(r[finger],r[wrist]),(a-b)*180/Math.PI));
      this.maxError=Math.max(this.maxError,arm.error*this.unit);
    }
    for (const [name,part] of Object.entries(this.definition.parts)) {
      const start=p[part.start],end=p[part.end],delta=sub(end,start),source=sub(part.tip,part.pivot);
      const bone=this.bones[name];
      bone.position(mul(start,this.unit));
      bone.rotation((Math.atan2(delta[1],delta[0])-Math.atan2(source[1],source[0]))*180/Math.PI);
      // Calibrated rest scale is fixed for the life of each bone; never stretch to fake reach.
      bone.scale(this.boneLength(part.start,part.end)/length(source)*this.unit);
    }
    this.solved=p;
    for (const binding of this.bindings) {
      const delta=this.handAngle(binding.side)-binding.angle;
      binding.prop.position(add(mul(p['wrist_'+binding.side],this.unit),rotate(binding.offset,delta)));
      binding.prop.rotation(binding.rotation+delta);
    }
  }
  public *walkTo(target:Point,duration:number):ThreadGenerator {
    this.requireCapability('walk');
    const start:Point=[this.position.x(),this.position.y()];
    const leg=(this.boneLength('hip_L','knee_L')+this.boneLength('knee_L','ankle_L'))*this.unit;
    const plan=planWalk(start,target,{L:this.toParent(this.state.feet.L),R:this.toParent(this.state.feet.R)},leg,duration);
    this.mode='walk';
    yield* tween(duration,t=>{
      const progress=smooth(t);
      this.position(mix(start,target,progress));
      const envelope=Math.min(1,progress*plan.steps*4,(1-progress)*plan.steps*4);
      this.state.pelvis=[0,(leg/this.unit)*.15*envelope];
      this.state.swing=Math.sin(progress*plan.steps*Math.PI)*18*envelope;
      this.contacts={};
      for (const side of ['L','R'] as const) {
        const foot=footAt(plan,side,progress);
        this.state.feet[side]=this.toLocal(foot.point);
        this.contacts[side]=foot;
      }
      this.apply();
    });
    this.position(target);this.state.pelvis=[0,0];this.state.swing=0;
    this.mode='stand';this.contacts={};this.apply();
  }
  public *poseTo(pose:'stand'|'sit'|'bend',duration:number,options:PoseOptions={}):ThreadGenerator {
    if(pose==='sit'||pose==='bend') this.requireCapability(pose);
    if (!Number.isFinite(duration)||duration<=0) throw Error('Rig pose: invalid duration');
    if (pose==='sit'&&!options.seat) throw Error('Rig sit requires an actual seat contact [x,y] in parent coordinates');
    const before=JSON.parse(JSON.stringify(this.state)) as State;
    const feet=options.feet ? {L:this.toLocal(options.feet.L),R:this.toLocal(options.feet.R)} : before.feet;
    let pelvis:Point=[0,0];
    if (pose==='sit') pelvis=sub(this.toLocal(options.seat!),this.rest.pelvis);
    if (pose==='bend') pelvis=[0,this.boneLength('hip_L','knee_L')*.15];
    const direction=this.definition.view.includes('left')?-1:1;
    const bend=pose==='bend'?direction*40:pose==='sit'?direction*5:0;
    this.mode=pose;
    yield* tween(duration,t=>{
      const u=smooth(t);
      this.state.pelvis=mix(before.pelvis,pelvis,u);
      this.state.bend=before.bend+(bend-before.bend)*u;
      this.contacts={};
      for (const side of ['L','R'] as const) {
        const moved=length(sub(before.feet[side],feet[side]))>.01;
        const step=Math.max(0,Math.min(1,(u-(side==='L'?0:.5))*2));
        const foot=mix(before.feet[side],feet[side],smooth(step));
        if (moved) foot[1]-=Math.sin(step*Math.PI)*this.boneLength('hip_'+side,'knee_'+side)*.15;
        this.state.feet[side]=foot;
        this.contacts[side]={stance:!moved || step===0 || step===1,
          contact:step===0?-1:step===1?-2:0,point:this.toParent(foot)};
      }
      for (const side of ['L','R'] as const) {
        if (before.hands[side]) {
          const waist=add(this.rest.waist,pelvis);
          const shoulder=add(waist,rotate(sub(this.rest['shoulder_'+side],this.rest.waist),bend));
          const neutral=add(shoulder,sub(this.rest['wrist_'+side],this.rest['shoulder_'+side]));
          this.state.hands[side]=mix(before.hands[side]!,neutral,u);
        }
      }
      this.apply();
    });
    this.state.hands={L:null,R:null};this.apply();
  }
  public *reachTo(side:'L'|'R',target:Point,duration:number):ThreadGenerator {
    this.requireCapability('reach');
    if (!Number.isFinite(duration)||duration<=0) throw Error('Rig reach: invalid duration');
    const end=this.toLocal(target),start=this.solved['wrist_'+side],shoulder=this.solved['shoulder_'+side];
    const maximum=this.boneLength('shoulder_'+side,'elbow_'+side)+this.boneLength('elbow_'+side,'wrist_'+side);
    if (length(sub(end,shoulder))>maximum+.01) throw Error('Rig reach: target is beyond the arm; correct staging, do not stretch the image');
    this.mode='reach';
    yield* tween(duration,t=>{this.state.hands[side]=mix(start,end,smooth(t));this.apply();});
  }
  public handPosition(side:'L'|'R'):Point {return this.toParent(this.solved['wrist_'+side]);}
  private handAngle(side:'L'|'R') {
    const delta=sub(this.solved['finger_'+side],this.solved['wrist_'+side]);
    return Math.atan2(delta[1],delta[0])*180/Math.PI;
  }
  public attach(prop:Node,side:'L'|'R') {
    if (this.bindings.some(b=>b.prop===prop)) throw Error('Prop already attached to this rig');
    const parent=prop.parent(),world=prop.absolutePosition(),rotation=prop.absoluteRotation(),scale=prop.absoluteScale();
    this.add(prop);prop.absolutePosition(world);prop.absoluteRotation(rotation);prop.absoluteScale(scale);
    const wrist=mul(this.solved['wrist_'+side],this.unit);
    this.bindings.push({prop,side,parent,offset:sub([prop.position.x(),prop.position.y()],wrist),
      angle:this.handAngle(side),rotation:prop.rotation()});
    this.apply();
  }
  public release(prop:Node) {
    const binding=this.bindings.find(b=>b.prop===prop);
    if (!binding) throw Error('Prop is not attached to this rig');
    const position=prop.absolutePosition(),rotation=prop.absoluteRotation(),scale=prop.absoluteScale();
    if (binding.parent) binding.parent.add(prop); else prop.remove();
    prop.absolutePosition(position);prop.absoluteRotation(rotation);prop.absoluteScale(scale);
    this.bindings=this.bindings.filter(b=>b!==binding);
  }
  public inspectRig() {
    const bones=Object.entries(this.definition.parts).map(([name,p])=>({name,
      expected:this.boneLength(p.start,p.end)*this.unit,
      actual:length(sub(this.solved[p.end],this.solved[p.start]))*this.unit}));
    const feet=Object.fromEntries((['L','R'] as const).map(side=>[side,{
      point:this.toParent(this.solved['ankle_'+side]),stance:this.contacts[side]?.stance??true,
      contact:this.contacts[side]?.contact??-1}]));
    const bindings=this.bindings.map(b=>({key:b.prop.key,
      error:length(sub([b.prop.position.x(),b.prop.position.y()],add(mul(this.solved['wrist_'+b.side],this.unit),
        rotate(b.offset,this.handAngle(b.side)-b.angle))))}));
    return {version:this.definition.version,assetId:this.definition.assetId,view:this.definition.view,
      mode:this.mode,bones,feet,bindings,reachError:this.maxError,
      images:Object.values(this.definition.parts).map(p=>p.id)};
  }
}
