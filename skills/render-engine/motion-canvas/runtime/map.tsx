import {Layout, Line, Node, Path, Rect, Txt, type NodeProps} from '@motion-canvas/2d';
import {type SignalValue, useTime} from '@motion-canvas/core';
import {mapData} from './map-data';

export {mapData};

type Point = [number, number];
type Geometry = {type: string; coordinates: any};
type Feature = {type: 'Feature'; properties?: Record<string, any>; geometry: Geometry};
type MapData = {views: Record<string, readonly [number, number, number, number]>; view: string; features: readonly Feature[]; selected?: readonly string[]; illustrative?: boolean;
  layout?: string; header?: string; card?: Record<string, string>; stage?: number;
  retained?: readonly string[]; revealed?: readonly string[]; route_labels?: readonly string[]; stages?: readonly number[];
  route_notes?: readonly string[];
  previous_view?: readonly [number, number, number, number];
  global_start?: number;
  camera_timeline?: readonly {start: number; end: number; from: readonly [number, number, number, number];
    to: readonly [number, number, number, number]; hold?: boolean}[]};

export function projector([west, south, east, north]: readonly [number, number, number, number], width = 1920, height = 1080) {
  const latitudeScale = Math.cos(((south + north) / 2) * Math.PI / 180);
  const scale = Math.min(width / ((east - west) * latitudeScale), height / (north - south));
  return ([longitude, latitude]: Point): Point => [
    (longitude - (west + east) / 2) * latitudeScale * scale,
    ((south + north) / 2 - latitude) * scale,
  ];
}

/** Project distance along the actual street, including bends and split OSM ways. */
export function streetPoint(data: MapData, featureId: string, streetIndex: number, progress: number): Point {
  const feature = data.features.find(row => row.properties?.feature_id === featureId);
  const leg: Point[] = feature?.properties?.legs?.[streetIndex];
  if (!leg || leg.length < 2 || !Number.isFinite(progress)) {
    throw new Error(`Invalid map street progress: ${featureId} / ${streetIndex}`);
  }
  const {project} = viewData(data);
  const path = leg.map(project);
  const lengths = path.slice(1).map(([x, y], i) => Math.hypot(x - path[i][0], y - path[i][1]));
  let offset = Math.min(1, Math.max(0, progress)) * lengths.reduce((a, b) => a + b, 0);
  for (const [i, length] of lengths.entries()) {
    if (length > 0 && offset <= length) {
      const [x, y] = path[i], [u, v] = path[i + 1];
      return [x + (u - x) * offset / length, y + (v - y) * offset / length];
    }
    offset -= length;
  }
  return path[path.length - 1];
}

function pathData(geometry: Geometry, project: (point: Point) => Point) {
  const line = (points: Point[], close = false) => points.map((point, index) => {
    const [x, y] = project(point);
    return `${index ? 'L' : 'M'} ${x} ${y}`;
  }).join(' ') + (close ? ' Z' : '');
  const type = geometry.type;
  if (type === 'Point') return line([geometry.coordinates]);
  if (type === 'LineString') return line(geometry.coordinates);
  if (type === 'MultiLineString') return geometry.coordinates.map((points: Point[]) => line(points)).join(' ');
  if (type === 'Polygon') return geometry.coordinates.map((ring: Point[]) => line(ring, true)).join(' ');
  if (type === 'MultiPolygon') return geometry.coordinates.flatMap((polygon: Point[][]) => polygon.map(ring => line(ring, true))).join(' ');
  throw new Error(`Unsupported map geometry ${type}`);
}

function viewData(data: MapData, width = 1920, height = 1080) {
  const bbox = data.views[data.view];
  if (!bbox) throw new Error(`Unknown map view ${data.view}`);
  return {bbox, project: projector(bbox, width, height)};
}

export function mapPoint(data: MapData, point: Point, cameraProgress = 1): Point {
  const current = data.views[data.view], from = data.previous_view ?? current;
  const amount = ease(Math.min(1, Math.max(0, cameraProgress)));
  const bbox = current.map((value, i) => from[i] + (value - from[i]) * amount) as [number, number, number, number];
  return projector(bbox, data.layout === 'editorial' ? 1130 : 1920, data.layout === 'editorial' ? 920 : 1080)(point);
}

function ease(value: number) {
  const t = Math.min(1, Math.max(0, value));
  return 0.5 - 0.5 * Math.cos(Math.PI * t);
}

function cameraAt(data: MapData, absoluteTime: number) {
  const timeline = data.camera_timeline;
  if (!timeline?.length) return data.views[data.view] ?? data.previous_view;
  const last = timeline[timeline.length - 1];
  const segment = timeline.find(row => absoluteTime <= row.end) ?? last;
  const duration = Math.max(0.0001, segment.end - segment.start);
  const amount = segment.hold ? 0 : ease((absoluteTime - segment.start) / duration);
  const from = segment.from, to = segment.to;
  const fromCenter = [(from[0] + from[2]) / 2, (from[1] + from[3]) / 2];
  const toCenter = [(to[0] + to[2]) / 2, (to[1] + to[3]) / 2];
  const fromWidth = Math.max(1e-9, from[2] - from[0]);
  const fromHeight = Math.max(1e-9, from[3] - from[1]);
  const toWidth = Math.max(1e-9, to[2] - to[0]);
  const toHeight = Math.max(1e-9, to[3] - to[1]);
  const width = fromWidth * Math.pow(toWidth / fromWidth, amount);
  const height = fromHeight * Math.pow(toHeight / fromHeight, amount);
  const centerX = fromCenter[0] + (toCenter[0] - fromCenter[0]) * amount;
  const centerY = fromCenter[1] + (toCenter[1] - fromCenter[1]) * amount;
  return [centerX - width / 2, centerY - height / 2,
    centerX + width / 2, centerY + height / 2] as [number, number, number, number];
}

function timelineProject(data: MapData, point: Point, absoluteTime: number): Point {
  const bbox = cameraAt(data, absoluteTime);
  return projector(bbox, data.layout === 'editorial' ? 1130 : 1920,
    data.layout === 'editorial' ? 920 : 1080)(point);
}

function routePointAt(data: MapData, featureId: string, progress: number, absoluteTime: number): Point {
  const feature = data.features.find(row => row.properties?.feature_id === featureId);
  if (!feature || feature.geometry.type !== 'LineString') throw Error(`Unknown linear route ${featureId}`);
  const path: Point[] = feature.geometry.coordinates.map((point: Point) => timelineProject(data, point, absoluteTime));
  const lengths = path.slice(1).map(([x, y]: Point, i: number) => Math.hypot(x - path[i][0], y - path[i][1]));
  let distance = Math.min(1, Math.max(0, progress)) * lengths.reduce((a, b) => a + b, 0);
  for (const [i, length] of lengths.entries()) {
    if (length > 0 && distance <= length) {
      return [path[i][0] + (path[i + 1][0] - path[i][0]) * distance / length,
              path[i][1] + (path[i + 1][1] - path[i][1]) * distance / length];
    }
    distance -= length;
  }
  return path[path.length - 1];
}

/** Use inside MapStory children so a vehicle and its route share every transform. */
export function routePoint(data: MapData, featureId: string, progress: number, cameraProgress = 1): Point {
  const feature = data.features.find(row => row.properties?.feature_id === featureId);
  if (!feature || feature.geometry.type !== 'LineString') throw Error(`Unknown linear route ${featureId}`);
  const path: Point[] = feature.geometry.coordinates.map((point: Point) => data.camera_timeline?.length
    ? timelineProject(data, point, (data.global_start ?? 0) + useTime())
    : mapPoint(data, point, cameraProgress));
  const lengths = path.slice(1).map(([x, y], i) => Math.hypot(x - path[i][0], y - path[i][1]));
  let distance = Math.min(1, Math.max(0, progress)) * lengths.reduce((a, b) => a + b, 0);
  for (const [i, length] of lengths.entries()) {
    if (length > 0 && distance <= length) {
      return [path[i][0] + (path[i + 1][0] - path[i][0]) * distance / length,
              path[i][1] + (path[i + 1][1] - path[i][1]) * distance / length];
    }
    distance -= length;
  }
  return path[path.length - 1];
}

function geometryPath(feature: Feature, project: (point: Point) => Point, props: Record<string, any>, progress: SignalValue<number> = 1) {
  const role = props.role;
  const line = props.color ?? (role === 'land' ? null : role === 'water' ? '#9bc9c8' :
    role === 'roads' ? '#b8cec8' : role === 'route' ? '#159b89' : '#7650a8');
  const polygon = feature.geometry.type.includes('Polygon');
  const fill = role === 'land' ? '#e4efec' : role === 'water' && polygon ? '#9bc9c8' : role === 'zone' ? '#7650a833' : null;
  return <Path key={`map:${props.feature_id}`} data={() => pathData(feature.geometry, project)} fill={fill}
    stroke={line} lineWidth={role === 'roads' ? 2 : role === 'route' ? 7 : 3}
    lineJoin="round" lineCap="round" end={progress} lineDash={props.status === 'planned' ? [15, 8] : []}/ >;
}

export function MapBase({data, background = '#f4f7f5'}: {data: MapData; background?: string}) {
  const {project} = viewData(data);
  const base = data.features.filter(feature => ['land', 'roads', 'water'].includes(feature.properties?.role));
  return <Rect key="map:base" width={1920} height={1080} fill={background}>
    {base.map(feature => geometryPath(feature, project, feature.properties ?? {}))}
    {data.illustrative && <Txt key="map:disclaimer" text="MINH HỌA · KHÔNG THEO TỶ LỆ"
      x={-900} y={500} fill="#e63b26" fontFamily="Inter" fontSize={18} fontWeight={700}/ >}
  </Rect>;
}

export function MapFeature({data, featureId, opacity = 1}: {data: MapData; featureId: string; opacity?: number}) {
  const {project} = viewData(data);
  const feature = data.features.find(row => row.properties?.feature_id === featureId);
  if (!feature) throw new Error(`Unknown map feature ${featureId}`);
  return <Layout key={`map-feature:${featureId}`} opacity={opacity}>
    {geometryPath(feature, project, feature.properties ?? {})}
  </Layout>;
}

export function MapLegend({text}: {text: string}) {
  return <Rect key="map:illustrative-label" fill="#ffffffdd" radius={8} padding={12}>
    <MapLabel text={text}/>
  </Rect>;
}

function MapLabel({text}: {text: string}) {
  return <Layout layout direction="row"><Txt text={text} fill="#29343a" fontFamily="Inter" fontSize={24}/></Layout>;
}

/** Editorial layout shared by all topics: geographic layers never move independently. */
export function MapStory({data, progress = 1, zoom = 1, pan = [0, 0], children, ...props}: NodeProps & {
  data: MapData; progress?: SignalValue<number>; zoom?: SignalValue<number>; pan?: SignalValue<Point>;
}) {
  const width = 1230, height = 1080;
  const finalView = data.views[data.view];
  const finalProject = projector(finalView, width - 100, height - 160);
  const project = (point: Point): Point => timelineProject(data, point,
    (data.global_start ?? 0) + useTime());
  const card = data.card ?? {};
  const routeNotes = data.route_notes ?? [];
  const partialNote = routeNotes.length === 1 ? routeNotes[0]
    : `${routeNotes.length} đoạn tuyến chỉ vẽ phần đã định vị. Điểm dừng nét vẽ chưa phải điểm cuối đã xác nhận. Chi tiết trong cảnh báo kịch bản.`;
  const selected = new Set(data.selected ?? []), newly = new Set(data.revealed ?? []);
  const visible = data.features.filter(feature => ['land', 'roads', 'water'].includes(feature.properties?.role)
    || selected.has(feature.properties?.feature_id));
  const routes = visible.filter(feature => feature.properties?.method === 'source_waypoint_schematic');
  const routeColor: string = routes.at(-1)?.properties?.color ?? '#7650a8';
  const accent = '#' + (routeColor.match(/[a-f\d]{2}/gi) ?? ['76', '50', 'a8'])
    .map(channel => Math.round(parseInt(channel, 16) * .55 + 255 * .45).toString(16).padStart(2, '0')).join('');
  const title = card.title ?? '', body = card.body ?? '';
  const stages = data.stages ?? [];
  const labels = new Map<string, Point>();
  const badges: {feature: Feature; ratio: number}[] = [];
  const placed: Point[] = [];
  const routeIds = new Set<string>();
  for (const route of routes) {
    const names: string[] = route.properties?.waypoints ?? [];
    const coords: Point[] = route.geometry.coordinates;
    for (let i = 0; i < names.length; i++) {
      if (data.route_labels?.includes(names[i])) labels.set(names[i], coords[i]);
    }
    const id: string = route.properties?.route_id ?? '';
    if (id.length <= 8 && !routeIds.has(id)) {
      routeIds.add(id);
      const options = [.35, .65, .2, .8].map(ratio => ({ratio,
        point: routePoint(data, route.properties!.feature_id, ratio)}));
      const best = options.sort((a, b) => {
        const distance = (p: Point) => Math.min(9999, ...placed.map(q => Math.hypot(p[0] - q[0], p[1] - q[1])));
        return distance(b.point) - distance(a.point);
      })[0];
      if (Math.abs(best.point[0]) < width / 2 - 70 && Math.abs(best.point[1]) < height / 2 - 90) {
        badges.push({feature: route, ratio: best.ratio});
        placed.push(best.point);
      }
    }
  }
  // Labels are optional annotations. Keep only labels that fit in the visible
  // map pane and do not collide with an earlier label; the route itself remains
  // visible when a label would be clipped or crowded.
  const safeLabels: Array<[string, number]> = [];
  for (const [name, point] of labels.entries()) {
    const [x, y] = finalProject(point);
    const halfWidth = Math.min(250, Math.max(30, name.length * 6.5 + 10));
    const labelY = y - 22;
    if (x - halfWidth < -565 || x + halfWidth > 565 || labelY < -430 || labelY > 430) continue;
    if (safeLabels.some(([previousName, previousHalf]) => {
      const [previousX, previousY] = finalProject(labels.get(previousName)!);
      return Math.abs(x - previousX) < halfWidth + previousHalf && Math.abs(labelY - (previousY - 22)) < 34;
    })) continue;
    safeLabels.push([name, halfWidth]);
    if (safeLabels.length >= 10) break;
  }
  return <Node key="map:story" {...props}>
    <Rect key="map:viewport" x={345} width={width} height={height} fill="#f3f0e8" clip>
      <Node key="map:world" scale={zoom} position={pan}>
        {visible.map(feature => geometryPath(feature, project, feature.properties ?? {},
          newly.has(feature.properties?.feature_id) ? progress : 1))}
        {badges.map(({feature, ratio}) => <Rect key={`map:route-id:${feature.properties!.route_id}`}
          position={() => routePointAt(data, feature.properties!.feature_id, ratio,
            (data.global_start ?? 0) + useTime())}
          opacity={() => newly.has(feature.properties!.feature_id)
            ? Math.min(1, Math.max(0, (typeof progress === 'function' ? progress() : progress) * 3 - .4)) : 1}
          width={Math.max(36, String(feature.properties!.route_id).length * 14 + 12)} height={30} radius={6}
          fill={feature.properties!.color} stroke="#ffffff" lineWidth={2}>
          <Txt text={String(feature.properties!.route_id)} fontFamily="Inter" fontSize={20} fontWeight={700} fill="#ffffff"/>
        </Rect>)}
        {safeLabels.map(([name, halfWidth], i) =>
          <Txt key={`map:label:${i}`} position={() => {
            const [x, y] = project(labels.get(name)!);
            return [Math.max(-565 + halfWidth, Math.min(565 - halfWidth, x)),
              Math.max(-430, Math.min(430, y - 22))];
          }} text={name} fontFamily="Inter" fontSize={20}
          fontWeight={700} fill="#19384a" stroke="#ffffff" lineWidth={6} strokeFirst/>)}
        {children}
      </Node>
      {routeNotes.length > 0 && <Rect key="map:partial-route-note" y={398} width={width - 52} height={104}
        fill="#fff6df" radius={8}>
        <Txt text={partialNote} width={width - 84} textWrap fontFamily="Inter" fontSize={21}
          fill="#714b13" textAlign="center"/>
      </Rect>}
      <Rect key="map:source-note" y={483} width={width - 52} height={54} fill="#ffffffed">
        <Txt text={data.illustrative ? 'Sơ đồ hướng tuyến minh họa theo nguồn quy hoạch · © OpenStreetMap' : 'Dữ liệu bản đồ · © OpenStreetMap'}
          width={width - 84} textWrap fontFamily="Inter" fontSize={20} fill="#405568" textAlign="center"/>
      </Rect>
      {routes.length > 0 && <Rect key="map:route-legend" y={-475} x={255} width={620} height={48} fill="#ffffffed" radius={8}>
        <Line points={[[-285, 0], [-225, 0]]} stroke="#159b89" lineWidth={6}/>
        <Txt x={-130} text="Đang vận hành" fontFamily="Inter" fontSize={22} fill="#29343a"/>
        <Line points={[[0, 0], [60, 0]]} stroke="#7650a8" lineWidth={6} lineDash={[12, 6]}/>
        <Txt x={170} text="Quy hoạch" fontFamily="Inter" fontSize={22} fill="#29343a"/>
      </Rect>}
    </Rect>
    <Rect key="map:panel" x={-615} width={690} height={1080} fill="#092843">
      <Line points={[[-265, -398], [265, -398]]} stroke="#476679" lineWidth={2}/>
      <Rect x={-260} y={-437} width={9} height={30} fill="#62f1da"/>
      <Rect x={-244} y={-437} width={9} height={30} fill="#8188fc"/>
      <Rect x={-228} y={-437} width={9} height={30} fill="#6abbfd"/>
      <Txt key="map:header" x={-204} y={-437} offset={[-1, 0]} text={data.header ?? ''} width={465}
        fontFamily="Inter" fontSize={27} fontWeight={700} fill="#ffffff"/>
      <Line points={[[-265, -365], [-205, -365]]} stroke={accent} lineWidth={7}/>
      <Txt key="map:kicker" x={-265} y={-323} offset={[-1, 0]} text={card.kicker ?? ''}
        width={540} textWrap fontFamily="Inter" fontSize={25} fontWeight={700} fill={accent}/>
      <Txt key="map:title" x={-265} y={-173} offset={[-1, 0]} text={title} width={540} textWrap
        fontFamily="Inter" fontSize={title.length > 45 ? 50 : 64} fontWeight={700} fill="#ffffff"/>
      <Txt key="map:body" x={-265} y={58} offset={[-1, 0]} text={body} width={540} textWrap
        fontFamily="Inter" fontSize={body.length > 110 ? 30 : 34} fill="#d4e4ef"/>
      <Txt key="map:value" x={-265} y={267} offset={[-1, 0]} text={card.value ?? ''} width={540}
        fontFamily="Inter" fontSize={Math.min(96, 850 / Math.max(1, (card.value ?? '').length))} fontWeight={800} fill={accent}/>
      <Txt key="map:unit" x={-265} y={350} offset={[-1, 0]} text={card.unit ?? ''} width={540} textWrap
        fontFamily="Inter" fontSize={30} fontWeight={700} fill="#ffffff"/>
      <Txt key="map:footnote" x={-265} y={435} offset={[-1, 0]} text={card.footnote ?? ''} width={540} textWrap
        fontFamily="Inter" fontSize={21} fill="#b8d1df"/>
      {stages.slice(0, 8).map((stage, i) => <Line key={`map:stage:${i}`}
        points={[[-265 + i * 530 / Math.min(8, stages.length), 494], [-265 + (i + .82) * 530 / Math.min(8, stages.length), 494]]}
        stroke={stage === data.stage ? accent : '#50778b'} lineWidth={6}/>)}
    </Rect>
  </Node>;
}
