import {Circle, Gradient, Line, Node, Rect, Txt, makeScene2D} from '@motion-canvas/2d';
import {createSignal, tween} from '@motion-canvas/core';

export default makeScene2D(function* (view) {
  type Point = [number,number];
  const t = createSignal(0);
  const paper = new Gradient({from:[-850,-530],to:[850,530],stops:[
    {offset:0,color:'#f8ead1'},{offset:.66,color:'#e9d6b2'},{offset:1,color:'#d1bf9e'},
  ]});
  view.add(<Rect size={[1920,1080]} fill={paper}/>);
  const map = <Node x={()=>410-45*t()} y={()=>3+52*t()} scale={()=>.91+.17*t()}/>;
  view.add(map);
  map.add(<Rect size={[869,862]} rotation={-10} radius={9} fill="#2e475e42" x={17} y={19}
    shadowColor="#24344686" shadowBlur={30}/>);
  map.add(<Rect size={[875,860]} radius={8} rotation={-10} fill="#e3d4b3" stroke="#8b7f6c" lineWidth={2}/>);
  const plate = <Node rotation={-10}/>;
  map.add(plate);
  plate.add(<Rect size={[835,820]} fill={new Gradient({from:[-400,-350],to:[390,370],stops:[
    {offset:0,color:'#557a84'},{offset:.42,color:'#88aeb1'},{offset:1,color:'#527f88'},
  ]})}/>);
  for(let i=0;i<13;i++) {
    const x=-411+i*68;
    plate.add(<Line points={[[x,-410],[x,410]]} stroke="#c3dcce55" lineWidth={1}/>);
    if(i<12) plate.add(<Line points={[[-417,-402+i*72],[417,-402+i*72]]} stroke="#b1d2ca65" lineWidth={1}/>);
  }
  const bank:Point[]=[[-416,-410],[-119,-410],[-92,-355],[-12,-325],[13,-289],[86,-268],[137,-233],
    [177,-184],[207,-118],[203,-80],[253,-25],[283,14],[268,50],[311,72],[314,94],[282,106],
    [265,130],[240,147],[211,149],[203,179],[172,201],[145,220],[125,262],[66,284],
    [23,320],[-26,358],[-96,364],[-129,337],[-125,267],[-163,222],[-213,196],[-263,197],
    [-289,181],[-324,145],[-367,149],[-416,134]];
  plate.add(<Line points={bank.map(([x,y]):Point=>[x+4,y+13])} closed fill="#31546787" radius={5}/>);
  for(let layer=0;layer<7;layer++) {
    plate.add(<Line points={bank.map(([x,y]):Point=>[x-layer*(x+417)*.006,y-layer*(y+410)*.005])} closed
      fill={['#57746d','#6d8574','#85947b','#a1a383','#b9b28d','#ccbf98','#ded2ad'][layer]}
      stroke={layer%2===0?'#71837088':'#94825d70'} lineWidth={2} radius={6}/>);
  }
  for(let i=0;i<28;i++) {
    const offset=i*8;
    const points:Point[]=[];
    for(let j=0;j<34;j++){
      const x=-393+j*(14+i*.025);
      const y=-365+offset+(18+i*.28)*Math.sin(j*.35+i*.15)+14*Math.sin(j*.17+i*.41);
      if(x < 69 && y < 38)points.push([x,y]);
    }
    if(points.length>2)plate.add(<Line points={points} stroke={i%5===0?'#656d5073':'#686b5c38'}
      lineWidth={i%5===0?2:1} radius={8}/>);
  }
  for(let i=0;i<395;i++) {
    const x=-394+(i*233)%481, y=-395+(i*151)%465;
    plate.add(<Circle x={x} y={y} size={1.5+(i%5)*.79} opacity={.22+(i%7)*.035} fill="#59684d"/>);
  }
  for(let i=0;i<99;i++) {
    const x=63+(i*139)%218,y=69+(i*93)%250;
    if(x+y<400 && x-y<104)plate.add(<Rect x={x} y={y} width={3+(i%7)} height={2+(i%5)} rotation={-25}
      fill={i%4?'#827d5a93':'#6f855b9b'}/>);
  }
  const river:Point[]=[[-237,-399],[-223,-343],[-176,-280],[-182,-217],[-118,-167],
    [-76,-114],[-63,-49],[-31,-13],[-57,19],[-29,54],[11,85],[61,109],[103,125],[157,142],[225,148]];
  const branches:Point[][]=[
    [[11,85],[16,147],[45,183],[86,198],[121,222]],
    [[61,109],[55,153],[101,179],[140,178],[190,181]],
    [[103,125],[125,139],[153,150],[193,163],[233,152]],
  ];
  plate.add(<Line points={river} stroke="#4d7284" lineWidth={17} radius={15} lineCap="round"/>);
  for(const branch of branches)plate.add(<Line points={branch} stroke="#4a748a" lineWidth={8} radius={11} lineCap="round"/>);
  plate.add(<Line points={river} key="subject:river" stroke="#ffd74c" lineWidth={8} radius={15} lineCap="round"
    end={()=>.12+.88*t()}/>);
  for(const branch of branches)plate.add(<Line points={branch} stroke="#ffd24b" lineWidth={5} radius={10}
    end={()=>Math.min(1,Math.max(0,(t()-.58)*2.65))}/>);
  plate.add(<Circle x={103} y={124} size={() => 16+19*t()} stroke="#ffe5a0" lineWidth={5}/>);
  plate.add(<Txt x={235} y={-228} text="Biển" fill="#d9ece4" fontFamily="Georgia" fontStyle="italic" fontSize={50}/>);
  plate.add(<Line points={[[336,295],[336,234],[314,261],[336,234],[358,261]]} stroke="#e6ead9" lineWidth={3}/>);
  plate.add(<Txt x={336} y={211} text="BẮC" fill="#e6ead9" fontFamily="Inter" fontSize={17} fontWeight={730}/>);

  view.add(<Rect x={-550} y={-105} size={[576,550]} fill="#f1e3c9" shadowColor="#48382b50" shadowBlur={32}/>);
  view.add(<Rect x={-659} y={-325} size={[248,45]} fill="#222422"/>);
  view.add(<Txt x={-658} y={-325} text="BẢN ĐỒ ĐỊA HÌNH" fontFamily="Inter" fontWeight={750} fill="#fff8e6" fontSize={23}/>);
  view.add(<Txt x={-560} y={-211} text="Lưu vực sông" fill="#242725" fontFamily="Georgia" fontSize={69}
    fontStyle="italic" fontWeight={700}/>);
  view.add(<Txt x={-612} y={-129} text="Cửu Long" fill="#242725" fontFamily="Georgia" fontSize={75} fontWeight={730}/>);
  view.add(<Rect x={-563} y={-12} size={[444,54]} fill="#ffd743"/>);
  view.add(<Txt x={-562} y={-12} text="Từ dòng chính đến cửa biển" fill="#20241e" fontFamily="Inter"
    fontSize={29} fontWeight={740}/>);
  view.add(<Line points={[[-773,61],[-370,61]]} stroke="#8e816c" lineWidth={2}/>);
  view.add(<Txt x={-563} y={104} text="Địa hình và dòng chảy giản lược" fill="#424b42" fontFamily="Inter" fontSize={23}/>);
  view.add(<Line points={()=>[[-329,-12],[-97,-12],[494-28*t(),109+80*t()]]} stroke="#252e28" lineWidth={2.5}/>);
  view.add(<Circle x={()=>494-28*t()} y={()=>109+80*t()} size={11} fill="#fbcf42" stroke="#48504a" lineWidth={2}/>);
  yield* tween(2.5, a=>t(a));
});
