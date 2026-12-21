import {Circle, Gradient, Line, Node, Rect, Txt, makeScene2D} from '@motion-canvas/2d';
import {createSignal, tween} from '@motion-canvas/core';

export default makeScene2D(function* (view) {
  type Point = [number, number];
  const time = createSignal(0);
  const unit = (u: number) => Math.min(1, Math.max(0, u));
  const ease = (a: number,b: number,t: number) => {
    const u = unit((t-a)/(b-a));
    return u*u*(3-2*u);
  };
  const gradient = (first: string,last: string,height: number) =>
    new Gradient({from:[0,-height/2],to:[0,height/2],stops:[{offset:0,color:first},{offset:1,color:last}]});
  view.add(<Rect size={[1920,1080]} fill={gradient('#201e48','#dc8d75',1080)}/>);
  for (let i=0;i<49;i++) view.add(<Circle x={(i*179)%1880-940} y={-512+(i*113)%460}
    size={2+i%4} opacity={.44} fill="#fee7db"/>);
  view.add(<Circle x={688} y={-92} size={390} opacity={.73} fill={gradient('#faac8c','#fb687e',390)}/>);
  view.add(<Line closed points={[[-960,303],[-789,67],[-548,230],[-378,90],[-114,302],[202,84],[572,279],
    [801,137],[960,232],[960,540],[-960,540]]} fill="#554169"/>);
  view.add(<Line closed points={[[-960,352],[-685,204],[-405,365],[-134,224],[65,378],[332,232],
    [523,381],[750,248],[960,349],[960,540],[-960,540]]} fill="#292a49"/>);
  view.add(<Line closed points={[[-960,465],[-760,346],[-472,399],[-160,336],[143,402],[461,343],
    [742,431],[960,376],[960,540],[-960,540]]} fill="#191e36"/>);
  const cameraMove = () => ease(.12,.78,time());
  const editor = <Node x={() => -50-35*cameraMove()} y={11} scale={() => .94+.07*cameraMove()}/>;
  view.add(editor);
  editor.add(<Rect size={[1520,786]} radius={33} y={18} fill="#0c0e2286" shadowBlur={60} shadowColor="#111124cd"/>);
  editor.add(<Rect size={[1496,777]} radius={30} stroke="#697b9c" lineWidth={3} fill="#202d46"/>);
  editor.add(<Rect size={[1478,714]} y={24} radius={12} fill={gradient('#10192c','#151f34',714)}/>);
  const title = (text:string,x:number,y:number,size:number,fill='#bbcbdf') =>
    <Txt text={text} x={x} y={y} fill={fill} fontFamily="Inter" fontSize={size} fontWeight={650}/>;
  editor.add(title('BÀN DỰNG',-554,-352,31,'#dbe7f4'));
  editor.add(title('Timeline',-608,304,24,'#849bb8'));
  for (let i=0;i<3;i++) editor.add(<Circle x={599+i*38} y={-352} size={14}
    fill={['#5c86a7','#77bdb9','#e89a76'][i]}/>);
  editor.add(<Rect x={460} y={-4} size={[424,570]} radius={18} fill="#242f49" stroke="#3c5979" lineWidth={2}/>);
  editor.add(title('Các lớp',377,-245,32,'#d5e8f2'));
  for(let i=0;i<4;i++) {
    editor.add(<Rect x={458} y={-165+i*82} size={[350,65]} radius={10} fill={i===0?'#2c4866':'#2b384f'}/>);
    editor.add(<Circle x={318} y={-165+i*82} size={13} fill={i===0?'#57e3d0':'#5c6f8b'}/>);
  }
  for(let i=0;i<14;i++) {
    editor.add(<Line points={[[-672,-250+i*35],[234,-250+i*35]]} stroke="#3f59774d" lineWidth={1}/>);
    editor.add(<Line points={[[-672+i*65,-252],[-672+i*65,257]]} stroke="#3f597737" lineWidth={1}/>);
  }
  ['layers[0].visible = true','layer.select("Minh họa")','target = column(1)','layer.move(target)'].forEach((line,i) =>
    editor.add(<Txt x={-399} y={-234+i*53} text={line} fontSize={23} fontFamily="monospace"
      fill={i===3?'#5fb0cb':'#73a6bd'} opacity={i===3?.58:.36}/>));
  editor.add(<Line points={[[-679,270],[699,270]]} stroke="#5d8192" lineWidth={2}/>);
  for(let i=0;i<97;i++) editor.add(<Line points={[[-666+i*14,338],[-666+i*14,338-(i%8===0?24:12)]]}
    stroke={i%8===0?'#6da8be':'#486882'} lineWidth={i%8===0?3:2}/>);
  editor.add(<Rect y={352} x={-170} width={890} height={5} radius={3} fill="#334560"/>);
  editor.add(<Rect y={352} x={() => -611+time()*445} width={() => 890*time()} height={5} radius={3} fill="#4cdaca"/>);
  const drag = () => ease(.23,.83,time());
  const card = (): Point => [-49+555*drag(), 29-194*drag()-47*Math.sin(Math.PI*drag())];
  const hand = (): Point => [card()[0]-119,card()[1]+15];
  const hip = (): Point => [-337+511*drag(),108-29*Math.sin(Math.PI*drag())];
  const shoulder = (): Point => [hip()[0]+15+32*Math.sin(Math.PI*drag()),hip()[1]-129];
  const head = (): Point => [shoulder()[0]+9,shoulder()[1]-68];
  const bend = (joint:Point,end:Point,length:number,sign:number):Point => {
    const dx=end[0]-joint[0],dy=end[1]-joint[1],distance=Math.max(1,Math.hypot(dx,dy));
    const offset=Math.sqrt(Math.max(0,length*length-distance*distance/4))*sign;
    return [(joint[0]+end[0])/2-dy/distance*offset,(joint[1]+end[1])/2+dx/distance*offset];
  };
  const ankle = (phase:number):Point => {
    const u=drag(), cycle=u*2.4+phase, step=Math.floor(cycle), part=cycle-step;
    const rest=ease(.9,1,u), swing=unit((part-.58)/.42);
    const planted=-337+(step-phase+swing*swing*(3-2*swing))*511/2.4+59;
    return [planted*(1-rest)+(hip()[0]+(phase===0?49:-52))*rest,
      259-46*Math.sin(Math.PI*swing)*(1-rest)];
  };
  editor.add(<Circle x={() => hip()[0]} y={259} width={223} height={22} fill="#050c1a9c"/>);
  const actor = <Node key="subject:operator"/>;
  editor.add(actor);
  for(const p of [0,.5]) actor.add(<Line points={() => [hip(),bend(hip(),ankle(p),110,-1),ankle(p)]}
    stroke={p===0?'#ed732f':'#ffa442'} lineWidth={22} lineCap="round" lineJoin="round"/>);
  actor.add(<Line points={() => [hip(),shoulder()]} stroke="#ff9850" lineWidth={26} lineCap="round"/>);
  actor.add(<Line points={() => [shoulder(),[shoulder()[0]-53,shoulder()[1]+46],
    [shoulder()[0]-77,shoulder()[1]+97]]} stroke="#df6e39" lineWidth={17} lineCap="round" lineJoin="round"/>);
  actor.add(<Line points={() => [shoulder(),bend(shoulder(),hand(),109,1),hand()]}
    stroke="#ffad65" lineWidth={19} lineCap="round" lineJoin="round"/>);
  actor.add(<Circle position={head} size={88} fill={gradient('#ffcd73','#f57838',88)} stroke="#ffcd82" lineWidth={3}/>);
  actor.add(<Line points={() => [[shoulder()[0]+15,shoulder()[1]-12],[shoulder()[0]-28,shoulder()[1]-13],
    [shoulder()[0]-103,shoulder()[1]+5+28*Math.sin(13*time())],
    [shoulder()[0]-146,shoulder()[1]+25+20*Math.sin(13*time()-1)]]}
    stroke="#54d6c9" lineWidth={14} radius={12} lineCap="round"/>);
  editor.add(<Rect key="subject:layer" position={card} size={[239,69]} radius={11}
    fill="#254f75" stroke="#61d3f2" lineWidth={3} shadowBlur={19} shadowColor="#41dcff70">
    {title('Minh họa',0,0,30,'#dbf7fb')}
  </Rect>);
  for (const [dx,dy] of [[-125,-41],[125,-41],[-125,41],[125,41]]) editor.add(
    <Rect x={() => card()[0]+dx} y={() => card()[1]+dy} size={11} fill="#b8f3ff"/>);
  editor.add(<Circle position={hand} size={22} fill="#ffca84"/>);
  editor.add(<Circle x={() => card()[0]+118} y={() => card()[1]} size={() => 28+104*ease(.82,.99,time())}
    stroke="#7af7dc" lineWidth={3} opacity={() => ease(.82,.89,time())*(1-ease(.89,1,time()))}/>);
  editor.add(<Line points={[[0,0],[53,44],[36,49],[45,75],[32,80],[20,54],[5,72]]} closed
    x={()=>615-51*ease(.74,.98,time())} y={()=>141-154*ease(.74,.98,time())}
    fill="#edf8ff" stroke="#72bad5" lineWidth={2} radius={3}/>);
  yield* tween(2.5, t => time(t));
});
