import {Circle, Gradient, Line, Node, Rect, Txt, makeScene2D} from '@motion-canvas/2d';
import {createSignal, tween} from '@motion-canvas/core';

export default makeScene2D(function* (view) {
  type Point = [number,number];
  const t = createSignal(0);
  const tau = 2*Math.PI;
  const linear = (colors:string[],h:number) => new Gradient({
    from:[0,-h*.5],to:[0,h*.5],stops:colors.map((color,i)=>({color,offset:i/(colors.length-1)})),
  });
  const halo = (color:string,radius:number) => new Gradient({
    type:'radial',from:[0,0],to:[0,0],fromRadius:10,toRadius:radius,
    stops:[{offset:0,color},{offset:1,color:'#04062600'}],
  });
  view.add(<Rect size={[1920,1080]} fill={linear(['#101032','#172e61','#264d6b'],1080)}/>);
  view.add(<Circle x={441} y={-107} size={1290} fill={halo('#704bb085',645)}/>);
  view.add(<Circle x={-520} y={-48} size={760} fill={halo('#f38aa273',380)}/>);
  for(let i=0;i<135;i++) {
    const x=(i*229)%1900-950, y=(i*137)%890-515;
    view.add(<Circle x={x} y={y} size={2+i%5} fill={i%3===0?'#7bd9ef':'#f5d5ee'}
      opacity={() => .28+.26*(1+Math.sin(i+t()*tau))*.5}/>);
    if(i%17===0) view.add(<Line points={[[x-10,y],[x+10,y],[x,y],[x,y-10],[x,y+10]]}
      stroke="#d4efff" lineWidth={3} opacity={.37}/>);
  }
  const solar = <Node x={-603} y={-33}/>;
  view.add(solar);
  solar.add(<Circle size={389} fill={halo('#ffc265bf',195)}/>);
  solar.add(<Circle size={218} fill={linear(['#fff3a7','#ffb35a','#f77653'],218)}/>);
  for(let i=0;i<17;i++) solar.add(<Line
    x={0} y={0} rotation={i*360/17} points={[[0,122],[0,130+i%4*5]]} stroke="#ffbf70" lineWidth={4}/>);
  solar.add(<Line points={[[-69,45],[-5,32],[24,51],[68,44]]} stroke="#ffdf8db0" lineWidth={7} radius={10}/>);
  const world = <Node x={168} y={-2}/>;
  view.add(world);
  const orbit = ():Point => [338*Math.cos(tau*t()),211*Math.sin(tau*t())];
  world.add(<Circle width={676} height={422} stroke="#abd8f26e" lineWidth={4} lineDash={[9,11]}/>);
  world.add(<Circle size={278} stroke="#8cf1ff76" lineWidth={12}/>);
  world.add(<Circle size={272} fill={linear(['#6ce1ed','#2886d1','#243c93'],270)} clip>
    <Line points={[[-136,-85],[-104,-52],[-47,-53],[-39,-76],[11,-62],[42,-34],[33,-10],
      [2,6],[-14,46],[-55,62],[-80,17],[-111,19]]} closed fill="#62caba"/>
    <Line points={[[47,-121],[117,-96],[136,-56],[101,-43],[85,-12],[58,-13],[56,-50],[35,-63]]}
      closed fill="#9ad9a0"/>
    <Line points={[[39,77],[88,46],[127,53],[93,107],[65,109]]} closed fill="#65b8ae"/>
    <Line points={[[-137,13],[-98,30],[-33,27],[-17,33],[19,26],[71,32],[119,26],[134,19]]}
      stroke="#c9f8f179" lineWidth={10} radius={14}/>
    <Line points={[[11,-100],[32,-103],[74,-89],[116,-91]]} stroke="#d7faff90" lineWidth={7} radius={12}/>
    <Circle x={115} size={242} fill={halo('#11255890',121)}/>
  </Circle>);
  world.add(<Line points={()=>[[0,0],orbit()]} stroke="#ffbbdb81" lineWidth={2} lineDash={[7,8]}/>);
  const moon = <Node key="subject:moon" position={orbit}/>;
  world.add(moon);
  moon.add(<Circle size={124} fill={halo('#b9d9ffa0',62)}/>);
  moon.add(<Circle size={72} fill="#9c9fc6" clip>
    <Circle x={-24} size={73} fill={linear(['#fce4dc','#b7c3e8'],73)}/>
    <Circle x={-21} y={-6} size={14} fill="#8c92b9a0"/>
    <Circle x={1} y={17} size={12} fill="#778bb08c"/>
  </Circle>);
  const phase = (r:number):Point[] => {
    const side=t()<.5?1:-1, lit=Math.cos(tau*t());
    const edge=Array.from({length:55},(_,i):Point=>[side*r*Math.sin(i*Math.PI/54),-r*Math.cos(i*Math.PI/54)]);
    return [...edge,...edge.slice().reverse().map(([x,y]):Point=>[-x*lit,y])];
  };
  const inset = <Node x={710} y={101}/>;
  view.add(inset);
  inset.add(<Circle size={281} fill={halo('#b8d9ff9e',140)}/>);
  inset.add(<Circle size={196} stroke="#e1dbff64" lineWidth={2}/>);
  inset.add(<Circle size={176} fill="#495680" clip>
    <Line points={()=>phase(87)} closed fill={linear(['#fff4e4','#c3d1ec'],176)}/>
    <Circle x={-24} y={-15} width={37} height={21} fill="#4553784a" rotation={-15}/>
    <Circle x={34} y={29} size={22} fill="#53608344"/>
    <Circle x={-59} y={41} size={18} fill="#5360834b"/>
  </Circle>);
  inset.add(<Txt y={145} text="PHA NHÌN THẤY" fill="#e4daff" fontFamily="Inter" fontSize={26} fontWeight={740}/>);
  view.add(<Line closed points={[[-960,421],[-756,306],[-624,355],[-350,272],[-111,383],
    [155,342],[396,422],[661,304],[960,421],[960,540],[-960,540]]} fill="#294265"/>);
  view.add(<Line closed points={[[-960,438],[-763,388],[-574,465],[-316,370],[-107,444],
    [171,406],[398,460],[752,410],[960,434],[960,540],[-960,540]]} fill="#162845"/>);
  const station = <Node x={-660} y={366}/>;
  view.add(station);
  station.add(<Circle x={2} y={72} width={341} height={26} fill="#0a1c35a0"/>);
  station.add(<Line points={[[-32,69],[2,-26],[47,69]]} stroke="#8394bb" lineWidth={12} lineCap="round"/>);
  station.add(<Rect x={9} y={-15} size={[196,44]} rotation={() => -23-12*t()} radius={11}
    fill={linear(['#b4cced','#5564a1','#3e426b'],44)} stroke="#b8bbdb" lineWidth={2}/>);
  station.add(<Circle x={93} y={() => -48-18*t()} width={20} height={41} rotation={-27}
    fill={linear(['#92e8ef','#4f7cc9','#372850'],41)}/>);
  station.add(<Rect x={-131} y={42} width={55} height={77} radius={22} rotation={-14} fill="#a05ac4"/>);
  station.add(<Line points={[[-142,54],[-153,79],[-178,74]]} stroke="#c689dc" lineWidth={13} lineCap="round"/>);
  station.add(<Circle x={-151} y={-20} size={70} fill="#edeaf1"/>);
  station.add(<Circle x={-139} y={-22} width={51} height={45} fill={linear(['#bdeaf6','#6694c6','#56528b'],45)}/>);
  station.add(<Line x={-136} y={-28} points={[[-9,0],[13,-7]]} stroke="#fbf6ffb0" lineWidth={4} lineCap="round"/>);
  station.add(<Line points={[[-113,39],[-102,20],[-86,8]]} stroke="#d69bdf" lineWidth={12} lineCap="round"/>);
  view.add(<Txt x={-537} y={-393} text="Các pha của Mặt Trăng" fontFamily="Inter" fontSize={65}
    fill="#fbf2fc" fontWeight={780}/>);
  view.add(<Txt x={-584} y={-324} text="Một bề mặt sáng, nhiều góc nhìn" fontFamily="Inter" fontSize={29} fill="#c6d2f2"/>);
  view.add(<Txt x={502} y={452} text="Sơ đồ quỹ đạo · không theo tỷ lệ" fontFamily="Inter" fontSize={26} fill="#a9c5e3"/>);
  yield* tween(2.5, a => t(a));
});
