import {makeScene2D, Line, Node, Rect, Txt} from '@motion-canvas/2d';
import {all, createRef, createSignal, easeInOutCubic, waitFor} from '@motion-canvas/core';

// Eight-second illustration of the supplied reference, not a universal dataset.
export default makeScene2D(function* (view) {
  const colors = {bg: '#141824', blue: '#2860E8', teal: '#2ACDB5', white: '#F8FAFC', muted: '#94A3B8', grid: '#334155'};
  const values = [10, 18, 32, 50, 80];
  const years = ['2021', '2022', '2023', '2024', '2025'];
  // Example narration cues only; replace with the actual measured voice cues.
  const cues = [0.6, 1.7, 2.8, 3.9, 5.0];
  const bottom = 310;
  const plotTop = -290;
  const maximum = 100;
  const y = (value: number) => bottom - value / maximum * (bottom - plotTop);
  const x = (index: number) => -580 + index * 300;
  const chrome = createRef<Node>();
  const conclusion = createRef<Txt>();
  const progress = values.map(() => createSignal(0));
  const visible = values.map(() => createSignal(0));
  view.fill(colors.bg);
  view.add(
    <Node ref={chrome} opacity={0}>
      <Txt text={'TĂNG TRƯỞNG DOANH THU'} x={-840} y={-415} offset={[-1, 0]}
        fontFamily={'Inter'} fontSize={30} fill={colors.muted}/>
      <Txt text={'Hành trình tăng trưởng'} x={-840} y={-350} offset={[-1, 0]}
        fontFamily={'Inter'} fontSize={64} fontWeight={700} fill={colors.white}/>
      {[0, 20, 40, 60, 80, 100].map(tick => <Node>
        <Line points={[[-740, y(tick)], [820, y(tick)]]} stroke={colors.grid}
          lineWidth={3} lineDash={[14, 18]}/>
        <Txt text={String(tick)} x={-785} y={y(tick)} offset={[1, 0]}
          fontFamily={'Inter'} fontSize={36} fill={colors.muted}/>
      </Node>)}
      {years.map((year, index) => <Txt text={year} x={x(index)} y={370}
        fontFamily={'Inter'} fontSize={38} fill={colors.muted}/>)}
      <Txt text={'Đơn vị: tỷ đồng'} x={-840} y={425} offset={[-1, 0]}
        fontFamily={'Inter'} fontSize={28} fill={colors.muted}/>
    </Node>,
  );
  values.forEach((value, index) => {
    const current = progress[index];
    const opacity = visible[index];
    view.add(<Node opacity={() => opacity()}>
      <Rect x={x(index)} y={() => (bottom + y(current())) / 2}
        width={160} height={() => bottom - y(current())}
        radius={() => Math.min(20, (bottom - y(current())) / 2)}
        fill={index === values.length - 1 ? colors.teal : colors.blue}/>
      <Txt text={() => String(Math.round(current()))} x={x(index)} y={() => y(current()) - 46}
        fontFamily={'Inter'} fontSize={52} fontWeight={700} fill={colors.white}/>
    </Node>);
  });
  view.add(<Txt ref={conclusion} text={'Gấp 8 lần · +700% so với 2021'} x={820} y={425}
    offset={[1, 0]} opacity={0} fontFamily={'Inter'} fontSize={32}
    fontWeight={600} fill={colors.teal}/>);

  yield* chrome().opacity(1, 0.4);
  let elapsed = 0.4;
  for (let index = 0; index < values.length; index++) {
    yield* waitFor(Math.max(0, cues[index] - elapsed));
    yield* all(visible[index](1, 0.15), progress[index](values[index], 0.8, easeInOutCubic));
    elapsed = cues[index] + 0.8;
  }
  yield* waitFor(0.4);
  yield* conclusion().opacity(1, 0.3);
  yield* waitFor(1.5);
});
