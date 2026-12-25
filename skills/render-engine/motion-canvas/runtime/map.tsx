import {Layout, Path, Rect, Txt} from '@motion-canvas/2d';
import {mapData} from './map-data';

export {mapData};

type Point = [number, number];
type Geometry = {type: string; coordinates: any};
type Feature = {type: 'Feature'; properties?: Record<string, any>; geometry: Geometry};
type MapData = {views: Record<string, readonly [number, number, number, number]>; view: string; features: readonly Feature[]; selected?: readonly string[]; illustrative?: boolean};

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

function viewData(data: MapData) {
  const bbox = data.views[data.view];
  if (!bbox) throw new Error(`Unknown map view ${data.view}`);
  return {bbox, project: projector(bbox)};
}

function geometryPath(feature: Feature, project: (point: Point) => Point, props: Record<string, any>) {
  const role = props.role;
  const line = role === 'roads' ? '#b8cec8' : role === 'route' ? '#159b89' : '#7650a8';
  const fill = role === 'land' ? '#e4efec' : role === 'water' ? '#9bc9c8' : role === 'zone' ? '#7650a833' : null;
  return <Path key={`map:${props.feature_id}`} data={pathData(feature.geometry, project)} fill={fill}
    stroke={line} lineWidth={role === 'roads' ? 2 : role === 'route' ? 7 : 3}
    lineJoin="round" lineCap="round"/ >;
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
