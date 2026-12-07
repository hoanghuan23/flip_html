/** Pure deterministic kinematics; no renderer, clocks or mutable global state. */
export type Point = [number, number];
export const add = (a: Point, b: Point): Point => [a[0]+b[0], a[1]+b[1]];
export const sub = (a: Point, b: Point): Point => [a[0]-b[0], a[1]-b[1]];
export const mul = (a: Point, n: number): Point => [a[0]*n, a[1]*n];
export const length = (a: Point): number => Math.hypot(a[0], a[1]);
export const mix = (a: Point, b: Point, t: number): Point => add(a, mul(sub(b,a),t));
export const smooth = (t: number): number => t*t*(3-2*t);
export function rotate(p: Point, degrees: number): Point {
  const angle = degrees*Math.PI/180, c = Math.cos(angle), s = Math.sin(angle);
  return [p[0]*c-p[1]*s,p[0]*s+p[1]*c];
}
export function bendSide(a: Point, joint: Point, end: Point, fallback = 1): number {
  const v = sub(end,a), j = sub(joint,a), cross = v[0]*j[1]-v[1]*j[0];
  return Math.abs(cross) < 1e-5 ? fallback : Math.sign(cross);
}
export function solveTwoBone(start: Point, target: Point, upper: number, lower: number, bend = 1) {
  if (![...start,...target,upper,lower,bend].every(Number.isFinite) || upper <= 0 || lower <= 0) {
    throw Error('Rig IK: finite coordinates and positive bone lengths are required');
  }
  const delta = sub(target,start), raw = length(delta);
  const d = Math.max(Math.abs(upper-lower)+1e-6, Math.min(upper+lower-1e-6, raw));
  const direction: Point = raw > 1e-9 ? mul(delta,1/raw) : [0,1];
  const along = (upper*upper-lower*lower+d*d)/(2*d);
  const perpendicular = Math.sqrt(Math.max(0,upper*upper-along*along));
  const joint = add(start,add(mul(direction,along),mul([-direction[1],direction[0]],perpendicular*bend)));
  return {joint, end: add(start,mul(direction,d)), error: Math.abs(raw-d)};
}
export interface WalkPlan {
  start: Point; end: Point; feet: Record<string, Point>; steps: number; lift: number;
}
export function planWalk(start: Point, end: Point, feet: Record<string,Point>, legLength: number, duration: number): WalkPlan {
  const travel = length(sub(end,start));
  if (![...start,...end,legLength,duration].every(Number.isFinite) || duration <= 0 || legLength <= 0) {
    throw Error('Rig walk: invalid distance, bone length or duration');
  }
  let steps = Math.max(2,Math.ceil(travel/(legLength*.30)));
  if (steps%2) steps++;
  if (travel > .1 && steps/duration > 3.5) {
    throw Error('Rig walk: travel is too far for the supplied duration. Shorten the staged path; preserve narration timing.');
  }
  return {start,end,feet,steps,lift:legLength*.10};
}
export function footAt(plan: WalkPlan, side: 'L'|'R', progress: number) {
  let from = plan.feet[side];
  const offset = sub(from,plan.start);
  for (let i = side === 'L' ? 0 : 1; i < plan.steps; i += 2) {
    const begin = i/plan.steps, end = (i+1)/plan.steps;
    const destination = add(mix(plan.start,plan.end,i >= plan.steps-2 ? 1 : Math.min(1,(i+1.5)/plan.steps)),offset);
    if (progress < begin) return {point: from, stance: true, contact: i-2};
    if (progress < end) {
      const t = (progress-begin)/(end-begin), point = mix(from,destination,smooth(t));
      point[1] -= Math.sin(t*Math.PI)*plan.lift;
      return {point,stance:false,contact:i};
    }
    from = destination;
  }
  return {point:from,stance:true,contact:plan.steps+ (side === 'L' ? 0 : 1)};
}
