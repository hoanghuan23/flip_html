"""Map data tools for the Agent: geocoding, real road geometry and a baked basemap.

The Agent's sandbox has no network, so these run in the backend against public
OpenStreetMap services, cache every answer on disk and write results into the
Agent workspace. Requests carry a generic application name only. The satellite
basemap uses Esri World Imagery.
"""
import hashlib
import heapq
import json
import math
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import threading
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

USER_AGENT = 'FlipHTML-Studio/1.0 (map tools)'
NOMINATIM = 'https://nominatim.openstreetmap.org/search'
OVERPASS = ('https://overpass-api.de/api/interpreter',
            'https://overpass.private.coffee/api/interpreter',
            'https://maps.mail.ru/osm/tools/overpass/api/interpreter')
ATTRIBUTION = '© OpenStreetMap contributors · OpenMapTiles · OpenFreeMap'
MAX_PLACES = 12
MAX_ROADS = 12
MAX_BBOX_DEGREES = 1.0
MAX_WAYPOINTS = 10
MAX_ROUTE_DEGREES = 0.12  # every highway in the box is downloaded: keep the request small
SNAP_METERS = 300
REPO = Path(__file__).resolve().parents[2]
_nominatim_lock = threading.Lock()
_last_nominatim = [0.0]

TOOL_SPECS = [
    {'type': 'function', 'name': 'geocode_places',
     'description': 'Find OpenStreetMap coordinates for named places. Returns lon/lat and bbox per name; '
                    'add near (city/district) to disambiguate. Never invent coordinates.',
     'inputSchema': {'type': 'object', 'properties': {
         'names': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': MAX_PLACES},
         'near': {'type': 'string'}, 'basemap': {'type': 'string', 'description': 'Optional basemap PNG path; adds pixel x/y.'}},
         'required': ['names'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'fetch_roads',
     'description': 'Fetch the real OpenStreetMap geometry of named roads inside bbox [west,south,east,north]. '
                    'Writes a GeoJSON file in maps/ and returns a per-road summary. With basemap, each line also '
                    'gets pixel coordinates on that basemap image.',
     'inputSchema': {'type': 'object', 'properties': {
         'names': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': MAX_ROADS},
         'bbox': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 4, 'maxItems': 4},
         'basemap': {'type': 'string'}},
         'required': ['names', 'bbox'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'route_path',
     'description': 'Shortest real route along OpenStreetMap roads and paths through waypoints [[lon,lat],...] in '
                    'order (from geocode_places). mode foot (default: footpaths, bridges, pedestrian streets) or '
                    'drive (car roads, one-way respected). Writes GeoJSON in maps/ and returns length_km, the '
                    'streets passed with a mid point for labels and, with basemap, pixels and pixel bounds. Use it '
                    'for every drawn route instead of joining landmarks with straight lines.',
     'inputSchema': {'type': 'object', 'properties': {
         'waypoints': {'type': 'array', 'minItems': 2, 'maxItems': MAX_WAYPOINTS,
                       'items': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 2, 'maxItems': 2}},
         'mode': {'enum': ['foot', 'drive']}, 'basemap': {'type': 'string'}},
         'required': ['waypoints'], 'additionalProperties': False}},
    {'type': 'function', 'name': 'bake_basemap',
     'description': 'Render a label-free vector basemap PNG (3840x2160, twice the 1920x1080 frame, for camera '
                    'pan/zoom) of bbox [west,south,east,north] into maps/. theme dark (default), light, or satellite '
                    '(Esri World Imagery) only when the brief asks for it. Returns '
                    'the image path and its Web Mercator projection for placing routes, nodes and labels.',
     'inputSchema': {'type': 'object', 'properties': {
         'bbox': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 4, 'maxItems': 4},
         'theme': {'enum': ['dark', 'light', 'satellite']}, 'name': {'type': 'string'}},
         'required': ['bbox'], 'additionalProperties': False}},
]
TOOL_NAMES = {spec['name'] for spec in TOOL_SPECS}


def tls_context():
    # Windows certificate stores can hold an expired root that breaks verification;
    # certifi (installed with httpx) gives a current bundle. Verification stays on.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def http_json(url, *, data=None, timeout=60):
    request = Request(url, data=data, headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'})
    with urlopen(request, timeout=timeout, context=tls_context()) as response:
        return json.loads(response.read(32 * 1024 * 1024 + 1).decode('utf-8'))


def overpass(query):
    """Try public Overpass mirrors in turn; one failing server must not block the video."""
    errors = []
    for endpoint in OVERPASS:
        try:
            return http_json(endpoint, data=urlencode({'data': query}).encode(), timeout=90)
        except (URLError, OSError, ValueError) as error:
            errors.append(f'{endpoint.split("/")[2]}: {getattr(error, "reason", error)}')
    raise ValueError('Không lấy được dữ liệu đường từ Overpass: ' + '; '.join(errors)[:600])


def cached(cache, key, produce):
    path = cache / (hashlib.sha256(key.encode('utf-8')).hexdigest() + '.json')
    if path.is_file():
        return json.loads(path.read_text(encoding='utf-8'))
    value = produce()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, path)
    return value


def valid_bbox(value):
    if (not isinstance(value, list) or len(value) != 4
            or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in value)):
        raise ValueError('bbox phải là [west, south, east, north].')
    west, south, east, north = value
    if not (-180 <= west < east <= 180 and -85 < south < north < 85):
        raise ValueError('bbox phải là [west, south, east, north] với west < east, south < north.')
    if east - west > MAX_BBOX_DEGREES or north - south > MAX_BBOX_DEGREES:
        raise ValueError(f'bbox tối đa {MAX_BBOX_DEGREES} độ mỗi chiều; thu hẹp vùng bản đồ.')
    return [float(v) for v in value]


def names_list(value, limit):
    if not isinstance(value, list) or not value or len(value) > limit:
        raise ValueError(f'names cần 1–{limit} tên.')
    names = [str(v).strip() for v in value]
    if any(not name or len(name) > 120 for name in names):
        raise ValueError('Mỗi tên dài 1–120 ký tự.')
    return names


def mercator(lon, lat):
    s = math.sin(math.radians(lat))
    return (lon + 180) / 360, .5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)


def projector(meta):
    world, (ox, oy) = meta['projection']['worldSize'], meta['projection']['origin']

    def project(lon, lat):
        x, y = mercator(lon, lat)
        return round(x * world - ox, 1), round(y * world - oy, 1)
    return project


SKIPPED_HIGHWAYS = {'service', 'footway', 'path', 'cycleway', 'steps', 'pedestrian', 'track',
                    'corridor', 'bridleway', 'elevator', 'platform', 'proposed', 'abandoned'}


def road_key(name):
    """Compare names without the optional 'Đường'/'Phố' prefix, case or extra spaces."""
    key = ' '.join(str(name).split()).casefold()
    for prefix in ('đường ', 'phố '):
        if key.startswith(prefix):
            key = key[len(prefix):]
    return key


def chain_ways(ways):
    """Join ways sharing endpoints. One-way ways are only joined head to tail in their own
    direction, so the two carriageways of a divided road stay separate lines."""
    lines = [(list(coords), bool(oneway)) for coords, oneway in ways if len(coords) >= 2]
    merged = []
    while lines:
        line, rigid = lines.pop()
        changed = True
        while changed:
            changed = False
            for index, (other, other_rigid) in enumerate(lines):
                free = not rigid and not other_rigid
                closes_loop = {tuple(other[0]), tuple(other[-1])} == {tuple(line[0]), tuple(line[-1])}
                if closes_loop:
                    continue  # e.g. the opposite carriageway of a divided road
                if other[0] == line[-1]:
                    line = line + other[1:]
                elif other[-1] == line[0]:
                    line = other[:-1] + line
                elif free and other[-1] == line[-1]:
                    line = line + other[-2::-1]
                elif free and other[0] == line[0]:
                    line = other[:0:-1] + line
                else:
                    continue
                rigid = rigid or other_rigid
                lines.pop(index)
                changed = True
                break
        merged.append(line)
    return sorted(merged, key=len, reverse=True)


def length_km(line):
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(line, line[1:]):
        p1, p2 = math.radians(lat1), math.radians(lat2)
        a = (math.sin((p2 - p1) / 2) ** 2
             + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
        total += 12742 * math.asin(math.sqrt(a))
    return total


NO_FOOT = {'motorway', 'motorway_link', 'construction', 'proposed', 'abandoned', 'raceway', 'bus_guideway',
           'platform', 'elevator', 'escape', 'razed'}
DRIVE = {'motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'unclassified', 'residential', 'living_street',
         'service', 'road', 'motorway_link', 'trunk_link', 'primary_link', 'secondary_link', 'tertiary_link'}


def meters(a, b):
    """Equirectangular distance in metres between two [lon, lat] points: exact enough within a city."""
    x = math.radians(b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    return 6371000 * math.hypot(x, math.radians(b[1] - a[1]))


def route_graph(elements, mode):
    """Adjacency {node: [(next, metres, way index)]} and node coordinates from Overpass ways."""
    graph, points, ways = {}, {}, []
    for element in elements:
        tags = element.get('tags', {})
        highway, nodes, geometry = tags.get('highway', ''), element.get('nodes') or [], element.get('geometry') or []
        if len(nodes) < 2 or len(nodes) != len(geometry) or tags.get('access') in ('no', 'private'):
            continue
        if mode == 'foot':
            if highway in NO_FOOT or tags.get('foot') in ('no', 'private'):
                continue
            forward = backward = True
        else:
            if highway not in DRIVE or tags.get('motor_vehicle') in ('no', 'private') or tags.get('motorcar') == 'no':
                continue
            oneway = tags.get('oneway', 'yes' if tags.get('junction') in ('roundabout', 'circular') else 'no')
            forward, backward = oneway != '-1', oneway not in ('yes', '1', 'true', '-1')
        ways.append(tags.get('name') or '')
        index = len(ways) - 1
        coords = [[p['lon'], p['lat']] for p in geometry]
        for node, coord in zip(nodes, coords):
            points[node] = coord
        for a, b, ca, cb in zip(nodes, nodes[1:], coords, coords[1:]):
            length = meters(ca, cb)
            if forward:
                graph.setdefault(a, []).append((b, length, index))
            if backward:
                graph.setdefault(b, []).append((a, length, index))
    return graph, points, ways


def shortest_path(graph, start, goal):
    """Dijkstra; returns [(node, way index used to reach it)] from start to goal, or None."""
    best, previous, queue = {start: 0.0}, {}, [(0.0, start)]
    while queue:
        cost, node = heapq.heappop(queue)
        if node == goal:
            path = [(goal, previous.get(goal, (None, None))[1])]
            while node != start:
                node = previous[node][0]
                path.append((node, previous.get(node, (None, None))[1]))
            return path[::-1]
        if cost > best[node]:
            continue
        for following, length, way in graph.get(node, ()):
            total = cost + length
            if total < best.get(following, math.inf):
                best[following] = total
                previous[following] = (node, way)
                heapq.heappush(queue, (total, following))
    return None


def chrome_path():
    configured = os.environ.get('CHROME_PATH') or os.environ.get('PUPPETEER_EXECUTABLE_PATH')
    if configured:
        return configured
    for name in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome', 'msedge'):
        if found := shutil.which(name):
            return found
    for variable in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
        directory = os.environ.get(variable)
        for vendor, product, executable in (('Google', 'Chrome', 'chrome.exe'), ('Microsoft', 'Edge', 'msedge.exe')):
            if directory and (candidate := Path(directory) / vendor / product / 'Application' / executable).is_file():
                return str(candidate)
    raise ValueError('Không tìm thấy Chrome để dựng bản đồ nền. Đặt CHROME_PATH.')


class MapTools:
    def __init__(self, workspace, cache):
        self.workspace = Path(workspace).resolve()
        self.cache = Path(cache).resolve()

    def call(self, name, args):
        if name == 'geocode_places':
            return self.geocode(args)
        if name == 'fetch_roads':
            return self.roads(args)
        if name == 'bake_basemap':
            return self.bake(args)
        if name == 'route_path':
            return self.route(args)
        raise ValueError('Công cụ bản đồ không hợp lệ: ' + str(name))

    def workspace_file(self, value):
        path = (self.workspace / str(value)).resolve()
        if not path.is_relative_to(self.workspace):
            raise ValueError('Đường dẫn phải nằm trong workspace Agent.')
        return path

    def basemap(self, value):
        if not value:
            return None
        meta = self.workspace_file(str(value) + ('' if str(value).endswith('.json') else '.json'))
        if not meta.is_file():
            raise ValueError('Không tìm thấy thông số basemap; gọi bake_basemap trước.')
        return json.loads(meta.read_text(encoding='utf-8'))

    def geocode(self, args):
        names = names_list(args.get('names'), MAX_PLACES)
        near = str(args.get('near') or '').strip()[:120]
        project = (lambda m: m and projector(m))(self.basemap(args.get('basemap')))
        places = []
        for name in names:
            query = f'{name}, {near}' if near else name

            def lookup():
                with _nominatim_lock:  # Nominatim policy: at most one request per second
                    wait = _last_nominatim[0] + 1.1 - time.monotonic()
                    if wait > 0:
                        time.sleep(wait)
                    try:
                        return http_json(NOMINATIM + '?' + urlencode(
                            {'q': query, 'format': 'jsonv2', 'limit': 1, 'accept-language': 'vi'}), timeout=30)
                    except (URLError, OSError) as error:
                        raise ValueError(f'Không tra được toạ độ "{name}": {getattr(error, "reason", error)}') from error
                    finally:
                        _last_nominatim[0] = time.monotonic()
            rows = cached(self.cache / 'geocode', query, lookup)
            if not rows:
                places.append({'name': name, 'found': False})
                continue
            row = rows[0]
            if ((row.get('category') == 'boundary' or row.get('type') == 'administrative')
                    and road_key(row.get('name', '')) != road_key(name)):
                # "Nhà thờ Lớn Hà Nội" falls back to the city itself: never hand that point out as the place.
                places.append({'name': name, 'found': False, 'matched_only': row.get('display_name', '')[:200],
                               'hint': 'Chỉ khớp tới vùng hành chính. Bỏ tên thành phố/quận khỏi name, đặt vào near.'})
                continue
            south, north, west, east = (float(v) for v in row['boundingbox'])
            place = {'name': name, 'found': True, 'lon': float(row['lon']), 'lat': float(row['lat']),
                     'bbox': [west, south, east, north], 'osm_name': row.get('display_name', '')[:300],
                     'type': row.get('type')}
            if project:
                place['x'], place['y'] = project(place['lon'], place['lat'])
            places.append(place)
        return {'places': places, 'attribution': '© OpenStreetMap contributors'}

    def roads(self, args):
        names = names_list(args.get('names'), MAX_ROADS)
        west, south, east, north = valid_bbox(args.get('bbox'))
        meta = self.basemap(args.get('basemap'))
        pattern = '|'.join(re.sub(r'([.^$*+?()\[\]{}|\\"])', r'\\\1', road_key(name)) for name in names)
        query = (f'[out:json][timeout:60];way["highway"]["name"~"({pattern})",i]'
                 f'({south},{west},{north},{east});out geom;')
        data = cached(self.cache / 'roads', query, lambda: overpass(query))
        grouped = {name: {'open': [], 'construction': []} for name in names}
        keys = {road_key(name): name for name in names}
        for element in data.get('elements', []):
            tags = element.get('tags', {})
            highway = tags.get('highway', '')
            name = keys.get(road_key(tags.get('name', '')))
            if not name or highway in SKIPPED_HIGHWAYS or highway.endswith('_link'):
                continue
            geometry = [[round(p['lon'], 7), round(p['lat'], 7)] for p in element.get('geometry', [])]
            status = 'construction' if highway == 'construction' else 'open'
            grouped[name][status].append((geometry, tags.get('oneway') in ('yes', '1', '-1')))
        project = projector(meta) if meta else None
        features, summary = [], []
        for name in names:
            parts = [(status, line) for status in ('open', 'construction')
                     for line in chain_ways(grouped[name][status])]
            parts.sort(key=lambda part: length_km(part[1]), reverse=True)
            for index, (status, line) in enumerate(parts):
                properties = {'name': name, 'part': index, 'status': status, 'length_km': round(length_km(line), 3)}
                if project:
                    properties['pixels'] = [list(project(lon, lat)) for lon, lat in line]
                features.append({'type': 'Feature', 'properties': properties,
                                 'geometry': {'type': 'LineString', 'coordinates': line}})
            summary.append({'name': name, 'found': bool(parts), 'parts': len(parts),
                            'longest_km': round(length_km(parts[0][1]), 2) if parts else 0,
                            'construction_parts': sum(status == 'construction' for status, _ in parts),
                            'longest_parts': [{'part': index, 'status': status, 'length_km': round(length_km(line), 2),
                                               'start': line[0], 'end': line[-1]}
                                              for index, (status, line) in enumerate(parts[:6])]})
        digest = hashlib.sha256(query.encode('utf-8') + json.dumps(meta and meta['projection']).encode()).hexdigest()[:10]
        target = self.workspace / 'maps' / f'roads-{digest}.geojson'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({'type': 'FeatureCollection', 'features': features}, ensure_ascii=False),
                          encoding='utf-8')
        return {'path': target.relative_to(self.workspace).as_posix(), 'roads': summary,
                'attribution': '© OpenStreetMap contributors',
                'note': ('Features are ordered longest first per road. A divided road has one line per carriageway: '
                         'draw one of them with a thick stroke, trimmed to the stretch the script describes. '
                         'status construction marks roads not yet open.')}

    def route(self, args):
        waypoints = args.get('waypoints')
        if (not isinstance(waypoints, list) or not 2 <= len(waypoints) <= MAX_WAYPOINTS
                or not all(isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float))
                           and math.isfinite(v) for v in p) for p in waypoints)):
            raise ValueError(f'waypoints cần 2–{MAX_WAYPOINTS} điểm [lon, lat] lấy từ geocode_places.')
        mode = args.get('mode') or 'foot'
        if mode not in ('foot', 'drive'):
            raise ValueError('mode phải là foot hoặc drive.')
        meta = self.basemap(args.get('basemap'))
        lons, lats = [p[0] for p in waypoints], [p[1] for p in waypoints]
        # Room for detours around water or blocks: 30% of the span, at least about 500 m.
        pad_lon, pad_lat = max(.3 * (max(lons) - min(lons)), .005), max(.3 * (max(lats) - min(lats)), .005)
        west, south, east, north = valid_bbox([round(min(lons) - pad_lon, 4), round(min(lats) - pad_lat, 4),
                                               round(max(lons) + pad_lon, 4), round(max(lats) + pad_lat, 4)])
        if east - west > MAX_ROUTE_DEGREES or north - south > MAX_ROUTE_DEGREES:
            raise ValueError('Các điểm cách nhau quá xa để tìm đường; chia thành nhiều chặng ngắn hơn.')
        query = f'[out:json][timeout:90];way["highway"]({south},{west},{north},{east});out geom;'
        data = cached(self.cache / 'route_ways', query, lambda: overpass(query))
        graph, points, ways = route_graph(data.get('elements', []), mode)
        if not graph:
            raise ValueError('Không có đường nào trong vùng các điểm.')
        snapped = []
        for point in waypoints:
            node = min(graph, key=lambda n: meters(points[n], point))
            distance = meters(points[node], point)
            if distance > SNAP_METERS:
                raise ValueError(f'Điểm {point} cách đường gần nhất {distance:.0f} m; kiểm tra lại toạ độ.')
            snapped.append((node, round(distance)))
        steps = []  # (node, way index)
        for (start, _), (goal, _) in zip(snapped, snapped[1:]):
            leg = shortest_path(graph, start, goal)
            if leg is None:
                raise ValueError(f'Không tìm được đường {mode} giữa {points[start]} và {points[goal]}.')
            steps.extend(leg if not steps else leg[1:])
        line = [points[node] for node, _ in steps]
        project = projector(meta) if meta else None
        streets = []  # consecutive stretches of one named way
        for (a, _), (b, way) in zip(steps, steps[1:]):
            name = ways[way] if way is not None else ''
            if streets and streets[-1]['name'] == name:
                streets[-1]['coords'].append(points[b])
            else:
                streets.append({'name': name, 'coords': [points[a], points[b]]})
        summary = []
        for street in streets:
            coords = street.pop('coords')
            length = sum(meters(p, q) for p, q in zip(coords, coords[1:]))
            if not street['name'] or length < 40:
                continue
            walked, middle = 0.0, coords[0]
            for p, q in zip(coords, coords[1:]):
                walked += meters(p, q)
                if walked >= length / 2:
                    middle = q
                    break
            row = {'name': street['name'], 'length_m': round(length), 'mid': [round(v, 7) for v in middle]}
            if project:
                row['mid_pixel'] = list(project(*middle))
            summary.append(row)
        properties = {'mode': mode, 'length_km': round(length_km(line), 3)}
        result = {'mode': mode, 'length_km': properties['length_km'], 'streets': summary,
                  'snapped_m': [d for _, d in snapped], 'attribution': '© OpenStreetMap contributors'}
        if project:
            pixels = [list(project(*p)) for p in line]
            properties['pixels'] = pixels
            xs, ys = [p[0] for p in pixels], [p[1] for p in pixels]
            result['pixel_bounds'] = [min(xs), min(ys), max(xs), max(ys)]
            result['waypoint_pixels'] = [list(project(*points[node])) for node, _ in snapped]
        digest = hashlib.sha256(json.dumps([waypoints, mode, meta and meta['projection']]).encode()).hexdigest()[:10]
        target = self.workspace / 'maps' / f'route-{digest}.geojson'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({'type': 'FeatureCollection', 'features': [{
            'type': 'Feature', 'properties': properties,
            'geometry': {'type': 'LineString', 'coordinates': line}}]}, ensure_ascii=False), encoding='utf-8')
        result['path'] = target.relative_to(self.workspace).as_posix()
        result['note'] = ('Draw the route from properties.pixels of the GeoJSON. Place nodes at waypoint_pixels '
                          'and street labels at mid_pixel. Fit the camera to pixel_bounds so the whole route stays '
                          'clear of the title and caption areas.')
        return result

    def bake(self, args):
        bbox = valid_bbox(args.get('bbox'))
        theme = args.get('theme') or 'dark'
        if theme not in ('dark', 'light', 'satellite'):
            raise ValueError('theme phải là dark, light hoặc satellite.')
        name = re.sub(r'[^a-z0-9-]+', '-', str(args.get('name') or 'basemap').lower()).strip('-')[:40] or 'basemap'
        target = self.workspace / 'maps' / f'{name}-{theme}.png'
        script = REPO / 'scripts' / 'bake_basemap.mjs'
        # The script bytes are part of the key: a palette change re-renders cached basemaps.
        key = hashlib.sha256(json.dumps([bbox, theme], sort_keys=True).encode()
                             + script.read_bytes()).hexdigest()
        stored = self.cache / 'basemaps' / f'{key}.png'
        if not (stored.is_file() and stored.with_suffix('.png.json').is_file()):
            stored.parent.mkdir(parents=True, exist_ok=True)
            request = stored.with_suffix('.request.json')
            request.write_text(json.dumps({'bbox': bbox, 'theme': theme, 'width': 3840, 'height': 2160,
                                           'output': str(stored), 'cache': str(self.cache / 'tiles'),
                                           'chrome': chrome_path()}), encoding='utf-8')
            node = shutil.which('node')
            if not node:
                raise ValueError('Thiếu Node.js để dựng bản đồ nền.')
            try:
                subprocess.run([node, str(script), str(request)], check=True,
                               capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)
            except subprocess.CalledProcessError as error:
                raise ValueError('Dựng bản đồ nền thất bại: ' + (error.stderr or error.stdout or '')[-600:]) from error
            except subprocess.TimeoutExpired as error:
                raise ValueError('Dựng bản đồ nền quá 5 phút.') from error
            finally:
                request.unlink(missing_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(stored, target)
        meta = json.loads(stored.with_suffix('.png.json').read_text(encoding='utf-8'))
        meta = {**meta, 'image': target.name}
        for key_name in ('fetched', 'bytes'):
            meta.pop(key_name, None)
        Path(str(target) + '.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
        return {'path': target.relative_to(self.workspace).as_posix(), **meta,
                'usage': 'Publish it with publish_asset kind=background. Show the 1920x1080 frame as a crop of this '
                         '3840x2160 image: scale 0.5 shows it all; pan/zoom by moving and scaling the image. '
                         'Project lon/lat with projection.formula, or pass basemap=<path> to geocode_places/fetch_roads.'}
