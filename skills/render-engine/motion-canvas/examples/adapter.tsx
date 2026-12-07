import {makeScene2D, Rect, Circle, Txt, Line} from '@motion-canvas/2d';
import {all, createRef, waitFor} from '@motion-canvas/core';
export default makeScene2D(function* (view) {
  const dot = createRef<Circle>();
  const bar = createRef<Rect>();
  view.fill('#0f172a');
  view.add(<>
    <Txt text={'Đồ họa bằng code · Việt Nam'} fontFamily={'Inter'} fontSize={64} fill={'#f8fafc'} y={-350}/>
    <Line points={[[-600,250],[600,250]]} stroke={'#94a3b8'} lineWidth={4}/>
    <Rect ref={bar} width={170} height={40} x={-330} y={230} fill={'#38bdf8'} radius={12}/>
    <Rect width={170} height={240} x={0} y={130} fill={'#818cf8'} radius={12}/>
    <Rect width={170} height={400} x={330} y={50} fill={'#2dd4bf'} radius={12}/>
    <Circle key={'subject:CLOUD'} ref={dot} size={80} x={-550} y={-140} fill={'#fb923c'}/>
  </>);
  yield* all(dot().position.x(550, 0.5), bar().height(350, 0.5), bar().position.y(75, 0.5));
  yield* waitFor(0.5);
});
