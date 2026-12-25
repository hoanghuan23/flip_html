"""Match a quoted street perimeter to named OSM ways. Never synthesize connecting edges."""
from collections import defaultdict
import re
import unicodedata


class BoundaryError(ValueError):
    pass


def _normalized(text):
    return ' '.join(unicodedata.normalize('NFC', text).casefold().split())


def _street(text):
    return re.sub(r'^(?:đường|phố)\s+', '', _normalized(text))


def boundary_specs(plan, research, original=None):
    """Only accept street lists copied from a single input passage or research claim."""
    rows = plan.get('boundaries', [])
    if not isinstance(rows, list):
        raise BoundaryError('map.boundaries phải là danh sách.')
    sources = {}
    if isinstance(research, dict) and isinstance(research.get('sources'), list):
        for item in research['sources']:
            if isinstance(item, dict) and isinstance(item.get('url'), str) and isinstance(item.get('claims'), list):
                sources[item['url']] = [claim for claim in item['claims'] if isinstance(claim, str)]
    specs = {}
    for row in rows:
        if not isinstance(row, dict) or any(not isinstance(row.get(key), str) or not row[key].strip()
                                            for key in ('feature_id', 'streets', 'source')):
            raise BoundaryError('Mỗi ranh giới cần feature_id, streets và source dạng chuỗi.')
        fid, quote, source = row['feature_id'], row['streets'], row['source']
        if fid in specs:
            raise BoundaryError(f'{fid}: trùng ID ranh giới.')
        if source == 'input':
            # The original text is only available when accepting the screenplay.
            evidence = [original] if original is not None else []
        elif source in sources:
            evidence = sources[source]
        else:
            raise BoundaryError(f'{fid}: nguồn ranh giới chưa có trong research.sources.')
        if (source != 'input' or original is not None) and not any(
                _normalized(quote) in _normalized(line) for line in evidence):
            raise BoundaryError(f'{fid}: cần trích đúng thứ tự các tuyến phố từ cùng một nguồn.')
        names = [_street(name) for name in re.split(r'[,;–—→]|\s+-\s+', quote)]
        if names[0] == names[-1]:
            names.pop()
        if not 3 <= len(names) <= 64 or len(set(names)) != len(names) or any(
                not name or len(name) > 120 for name in names):
            raise BoundaryError(f'{fid}: cần 3–64 tuyến phố khác nhau theo thứ tự đường bao.')
        specs[fid] = (row, names)
    return specs


def _segment(graph, start, end, name):
    """Follow a street across split or reversed OSM ways, excluding dead-end branches."""
    parent = {start: None}
    queue = [start]
    for point in queue:
        for neighbor in graph[point]:
            if neighbor not in parent:
                parent[neighbor] = point
                queue.append(neighbor)
    if end not in parent:
        raise BoundaryError(f'{name}: đứt đoạn giữa hai giao lộ.')
    # Every edge of the chosen path must be a bridge. A reachable cycle elsewhere
    # on the same street should not invalidate the requested segment.
    path = [end]
    while path[-1] != start:
        path.append(parent[path[-1]])
    path.reverse()
    positions = {node: i for i, node in enumerate(path)}
    visited = set(path)
    for i, node in enumerate(path):
        pending = list(graph[node] - set(path[max(0, i-1):i+2]))
        while pending:
            point = pending.pop()
            if point in positions and point != node:
                raise BoundaryError(f'{name}: có nhiều hướng nối giữa hai giao lộ.')
            if point not in visited:
                visited.add(point)
                pending.extend(graph[point])
    return path


def _check_ring(points):
    if len(points) < 4 or points[0] != points[-1] or len(set(points[:-1])) != len(points)-1:
        raise BoundaryError('Đường bao không khép kín hoặc đi qua một điểm nhiều lần.')

    def side(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])

    # Skip edges with disjoint bounding boxes, including all earlier spans to the west.
    active = []
    edges = sorted((min(a[0], b[0]), max(a[0], b[0]), a, b) for a, b in zip(points, points[1:]))
    for left, right, a, b in edges:
        active = [edge for edge in active if edge[0] >= left]
        for _, c, d in active:
            if a in (c, d) or b in (c, d):
                continue
            if max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1]):
                continue
            if side(a, b, c)*side(a, b, d) <= 0 and side(c, d, a)*side(c, d, b) <= 0:
                raise BoundaryError('Các đoạn đường bao tự giao nhau.')
        active.append((right, a, b))
    area = sum((b[0]-a[0])*(b[1]+a[1]) for a, b in zip(points, points[1:]))
    if not area:
        raise BoundaryError('Đường bao không có diện tích.')
    if area > 0:
        points.reverse()


def trace_boundaries(features, specs):
    """Return new polygons plus provenance. Junctions must be shared OSM nodes."""
    graphs = {name: defaultdict(set) for _, names in specs.values() for name in names}
    points = {}
    for feature in features.values():
        props = feature['properties']
        name = _street(props.get('label') or '')
        if props.get('role') != 'roads' or name not in graphs:
            continue
        nodes = props.get('osm_nodes')
        coords = feature['geometry']['coordinates']
        if not nodes or len(nodes) != len(coords) or feature['geometry']['type'] != 'LineString':
            raise BoundaryError(f'{name}: cần dữ liệu nút đường phố OSM để kiểm tra giao lộ.')
        for node, xy in zip(nodes, coords):
            if type(node) is not int or points.setdefault(node, xy) != xy:
                raise BoundaryError(f'{name}: dữ liệu nút OSM không nhất quán.')
        for a, b in zip(nodes, nodes[1:]):
            if a != b:
                graphs[name][a].add(b)
                graphs[name][b].add(a)

    result = {}
    for fid, (spec, names) in specs.items():
        if fid in features:
            raise BoundaryError(f'{fid}: ID trùng dữ liệu có sẵn, không ghi đè ranh giới.')
        missing = [name for name in names if not graphs[name]]
        if missing:
            raise BoundaryError(f'{fid}: không tìm thấy phố trong dữ liệu OSM: ' + ', '.join(missing))
        corners = []
        for i, name in enumerate(names):
            prior = names[i-1]
            junctions = graphs[prior].keys() & graphs[name].keys()
            if len(junctions) != 1:
                issue = 'nhiều giao lộ' if junctions else 'không có nút giao chung'
                raise BoundaryError(f'{fid}: {prior} và {name} {issue}.')
            corners.append(next(iter(junctions)))
        ring = []
        legs = []
        for i, name in enumerate(names):
            arc = _segment(graphs[name], corners[i], corners[(i+1) % len(names)], name)
            legs.append([points[node] for node in arc])
            ring.extend(tuple(points[node]) for node in arc[:-1])
        if not ring:
            raise BoundaryError(f'{fid}: các phố cùng giao tại một điểm.')
        ring.append(ring[0])
        _check_ring(ring)
        result[fid] = {
            'type': 'Feature',
            'properties': {'feature_id': fid, 'role': 'zone', 'label': spec.get('label') or fid,
                           'source': spec['source'], 'streets': spec['streets'], 'legs': legs,
                           'method': 'osm_street_loop', 'attribution': '© OpenStreetMap contributors, ODbL'},
            'geometry': {'type': 'Polygon', 'coordinates': [[list(point) for point in ring]]},
        }
    return result

