"""Validated GeoJSON map plans shared by screenplay and Motion Canvas."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import threading
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

from map_boundaries import BoundaryError, boundary_specs, trace_boundaries
from map_routes import (EDITORIAL_RULES, RouteError, add_route_warnings, editorial_errors, prepare_routes,
                        route_features, route_specs, route_view, timeline_errors)


ROOT = Path(__file__).resolve().parent
MAP_ROOT = ROOT / "maps"
MAP_PRESENTATION = "map_v1"
BASE_MAP_VERSION = "compact-v2"
MAX_BASE_ROADS = 1500
MAX_BASE_WATER = 250
# Keep enough geometry for close camera views.  The previous limits were tuned
# for a single overview frame and made roads and boundaries visibly angular
# when a map story zoomed in.
MAX_LINE_POINTS = 128
MAX_RING_POINTS = 1024
_OSM_LOCK = threading.Lock()
_LAST_OSM_REQUEST = 0.0


class MapDataError(ValueError):
    """A screenplay refers to unavailable or malformed map data."""


def _sample_points(points, limit):
    if len(points) <= limit:
        return points
    if limit < 2:
        return points[:limit]
    step = (len(points) - 1) / (limit - 1)
    chosen = [points[round(i * step)] for i in range(limit)]
    chosen[0], chosen[-1] = points[0], points[-1]
    return chosen


def _compact_geometry(geometry):
    if not isinstance(geometry, dict):
        return geometry
    kind, coordinates = geometry.get('type'), geometry.get('coordinates')
    if kind == 'LineString' and isinstance(coordinates, list):
        return {**geometry, 'coordinates': _sample_points(coordinates, MAX_LINE_POINTS)}
    if kind == 'MultiLineString' and isinstance(coordinates, list):
        return {**geometry, 'coordinates': [_sample_points(line, MAX_LINE_POINTS) for line in coordinates]}
    if kind == 'Polygon' and isinstance(coordinates, list):
        return {**geometry, 'coordinates': [_sample_points(ring, MAX_RING_POINTS) for ring in coordinates]}
    if kind == 'MultiPolygon' and isinstance(coordinates, list):
        return {**geometry, 'coordinates': [[_sample_points(ring, MAX_RING_POINTS) for ring in polygon]
                                             for polygon in coordinates]}
    return geometry


def is_map_presentation(context):
    return bool((context or {}).get("preset", {}).get("presentation") == MAP_PRESENTATION)


def planning_rules():
    return """
MAP PRESENTATION map_v1
- Nội dung bản đồ phải có trường map ở cấp screenplay với dataset, views và source.
- Mỗi feature hiển thị tham chiếu bằng feature_id. AI không viết tọa độ hoặc tự tạo
  polygon ranh giới. Chỉ dùng feature_id trong MAP DATA hoặc map.boundaries dưới đây.
- Ưu tiên vùng có sẵn đúng nguồn và phạm vi. Nếu chưa có polygon nhưng có nguyên văn
  danh sách đầy đủ các đường bao theo thứ tự, chọn dataset OSM mới với region cụ thể.
  Thêm map.boundaries: [{"feature_id":"zone_a","label":"Tên vùng","source":"input",
  "streets":"Phố A - Phố B - Phố C"}]. streets là trích đoạn nguyên văn liên tục chỉ
  chứa tên phố theo thứ tự khép kín, phân cách bằng dấu phẩy, chấm phẩy hoặc gạch ngang.
  source là input nếu trích từ đầu vào, hoặc đúng URL trong research.sources có claims
  chứa đoạn đó. Không dùng danh sách ví dụ, danh sách thiếu, tên địa danh hay tọa độ suy đoán.
  Tham chiếu ID mới trong phase.show. Chú thích sơ đồ theo tuyến phố OSM, không phải
  ranh pháp lý chính xác. Nếu chưa đủ chứng cứ, ghi cảnh báo và chỉ hiện bản đồ nền.
- Nền bản đồ và mọi lớp vùng, tuyến, sông, hồ dùng cùng view và cùng phép chiếu.
- MapBase vẽ roads, water và land. MapFeature vẽ feature_id được yêu cầu trong phase.
- Một phase dùng view city|center hoặc view đã có trong MAP DATA. Không thay bbox trong phase.
- Nếu dataset chưa có trong registry, điền region để server tự tìm bbox và lấy lớp nền từ OpenStreetMap.
- Đọc scope và source trước khi chọn dataset. Không dùng illustrative_ids cho
  ranh giới chính sách. Nếu chưa có dữ liệu,
  ghi warning và không vẽ ranh giới chính xác.
- Nhãn, số liệu, icon và cảnh báo là lớp Motion Canvas riêng, không nhúng vào GeoJSON.
""" + EDITORIAL_RULES


def catalog_prompt():
    rows = []
    for path in sorted(MAP_ROOT.glob("*.geojson")):
        try:
            data, features = load_dataset(path.stem)
        except MapDataError:
            continue
        rows.append({
            "dataset": path.stem,
            "scope": data.get("scope", ""),
            "source": data.get("source", ""),
            "illustrative_ids": sorted(fid for fid, feature in features.items()
                                       if feature["properties"].get("illustrative")),
            "feature_ids": sorted(features),
            "roles": sorted({feature.get("properties", {}).get("role", "") for feature in data["features"]}),
        })
    return json.dumps(rows, ensure_ascii=False)


def _finite(value):
    return isinstance(value, (int, float)) and math.isfinite(value)


def _coordinates(value):
    if not isinstance(value, list) or len(value) < 2 or not all(_finite(v) for v in value[:2]):
        raise MapDataError("Tọa độ GeoJSON phải là cặp số hữu hạn.")
    return [float(value[0]), float(value[1])]


def _walk_coordinates(value):
    if isinstance(value, list) and value and isinstance(value[0], (int, float)):
        yield _coordinates(value)
        return
    if not isinstance(value, list):
        raise MapDataError("coordinates GeoJSON không hợp lệ.")
    for item in value:
        yield from _walk_coordinates(item)


def _validate_geometry(geometry):
    if not isinstance(geometry, dict) or geometry.get("type") not in (
            "Point", "LineString", "Polygon", "MultiLineString", "MultiPolygon"):
        raise MapDataError("GeoJSON chỉ hỗ trợ Point, LineString, Polygon, MultiLineString hoặc MultiPolygon.")
    coords = geometry.get("coordinates")
    points = list(_walk_coordinates(coords))
    if geometry["type"] in ("LineString", "MultiLineString") and len(points) < 2:
        raise MapDataError("LineString cần ít nhất hai điểm.")
    if geometry["type"] in ("Polygon", "MultiPolygon"):
        rings = coords if geometry["type"] == "Polygon" else [ring for polygon in coords for ring in polygon]
        if any(not isinstance(ring, list) or len(ring) < 4 or ring[0][:2] != ring[-1][:2] for ring in rings):
            raise MapDataError("Polygon GeoJSON phải có vòng khép kín.")
    return points


def load_dataset(dataset, root=MAP_ROOT):
    if not isinstance(dataset, str) or not dataset or Path(dataset).name != dataset:
        raise MapDataError("dataset bản đồ không hợp lệ.")
    path = Path(root) / f"{dataset}.geojson"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise MapDataError(f"Không đọc được GeoJSON bản đồ {dataset!r}.") from error
    if data.get("type") != "FeatureCollection" or not isinstance(data.get("features"), list):
        raise MapDataError("GeoJSON bản đồ phải là FeatureCollection.")
    features = {}
    for feature in data["features"]:
        props = feature.get("properties") if isinstance(feature, dict) else None
        feature_id = props.get("feature_id") if isinstance(props, dict) else None
        if not isinstance(feature_id, str) or not feature_id.strip() or feature_id in features:
            raise MapDataError("Mỗi feature bản đồ cần feature_id duy nhất.")
        _validate_geometry(feature.get("geometry"))
        features[feature_id] = feature
    return data, features


def _script_dataset(script, root, *, original=None):
    plan = script['map']
    specs = boundary_specs(plan, script.get('research'), original)
    data, features = load_dataset(plan.get('dataset'), MAP_ROOT if root is None else root)
    if specs:
        derived = trace_boundaries(features, specs)
        features.update(derived)
        data['features'].extend(derived.values())
    routes = route_features(plan, script.get('research'), MAP_ROOT if root is None else root)
    add_route_warnings(script, routes)
    for feature in routes:
        fid = feature['properties']['feature_id']
        if fid in features:
            raise RouteError(f'{fid}: ID tuyến trùng feature bản đồ nền hoặc đường bao.')
        features[fid] = feature
        data['features'].append(feature)
    return data, features


def prepare_map_dataset(script, root, *, original=None):
    plan = script['map']
    route_specs(plan, script.get('research'), original)
    acquire_dataset(plan, root)
    routes = prepare_routes(plan, script.get('research'), root, _json_request, original=original)
    add_route_warnings(script, routes)


def validate_map_script(script, context=None, root=None, *, require_sourced=False, original=None, cache=None):
    if not is_map_presentation(context):
        return []
    plan = script.get("map")
    if not isinstance(plan, dict):
        return ["Map presentation cần trường map với dataset và views."]
    try:
        routes = route_specs(plan, script.get('research'), original)
        contract_errors = timeline_errors(script.get('phases', []), routes)
        contract_errors.extend(editorial_errors(plan, script.get('phases', [])))
        if contract_errors:
            return contract_errors
        # During planning, ground the street list before asking the renderer for code.
        # This lets the existing screenplay repair loop report missing or ambiguous streets.
        # A map can request only a background (no route or boundary overlay).
        # It still needs its region fetched into the task-owned cache before
        # _script_dataset tries to read the GeoJSON. Otherwise a generic dataset
        # such as "osm" fails immediately even though region is sufficient.
        if cache is not None and (plan.get('boundaries') or routes or plan.get('region')):
            boundary_specs(plan, script.get('research'), original)
            prepare_map_dataset(script, cache, original=original)
            root = cache
        if routes and root is None:
            # CLI planning may defer geocoding until the render worker. IDs and
            # evidence are still checked; no invented geometry enters the script.
            data, features = load_dataset(plan.get('dataset'))
        else:
            data, features = _script_dataset(script, root, original=original)
    except RouteError as error:
        return error.errors
    except BoundaryError as error:
        return [str(error)]
    except MapDataError as error:
        dataset = plan.get('dataset')
        if (not isinstance(dataset, str) or not dataset or Path(dataset).name != dataset
                or root is not None or cache is not None or (MAP_ROOT / f'{dataset}.geojson').exists()
                or not isinstance(plan.get("region"), str) or not plan["region"].strip()):
            return [str(error)]
        # The OSM ways arrive in the render worker. Only declared overlays are known now.
        specs = boundary_specs(plan, script.get('research'), original)
        data, features = None, {key: {'properties': {}} for key in specs}
    views = plan.get("views")
    if not isinstance(views, dict) or not views:
        return ["Map presentation cần ít nhất một view có bbox."]
    errors = []
    for name, bbox in views.items():
        if not isinstance(name, str) or not isinstance(bbox, list) or len(bbox) != 4 or not all(_finite(v) for v in bbox):
            errors.append(f"View bản đồ {name!r} cần bbox [west, south, east, north].")
        elif not bbox[0] < bbox[2] or not bbox[1] < bbox[3]:
            errors.append(f"View bản đồ {name!r} có bbox không tăng dần.")
    for index, phase in enumerate(script.get("phases", []), 1):
        view = phase.get("view", "city")
        if not isinstance(view, str) or (view not in views and not (routes and view in ('city', 'center'))):
            errors.append(f"Phase {index}: view bản đồ {view!r} chưa được khai báo.")
        if not isinstance(phase.get("show", []), list):
            errors.append(f'Phase {index}: show phải là danh sách.')
            continue
        for item in phase.get("show", []):
            feature_id = item.get("feature_id") if isinstance(item, dict) else None
            if not isinstance(feature_id, str) or not feature_id.strip():
                errors.append(f'Phase {index}: cần feature_id dạng chuỗi.')
            elif feature_id not in features and feature_id not in routes and (data or not feature_id.startswith('osm_way_')):
                errors.append(f"Phase {index}: feature_id {feature_id!r} không có trong dataset.")
            elif (require_sourced and feature_id in features and features[feature_id]['properties'].get('illustrative')
                  and features[feature_id]['properties'].get('method') != 'source_waypoint_schematic'):
                errors.append(f"Phase {index}: {feature_id} trong {plan['dataset']} là dữ liệu minh họa. "
                              "Chọn dataset có nguồn phù hợp với ranh giới được yêu cầu.")
            if not isinstance(item, dict) or not isinstance(item.get("effect", "show"), str):
                errors.append(f"Phase {index}: show cần effect dạng chuỗi.")
            if isinstance(item, dict) and 'at' in item:
                if not _finite(item['at']) or not 0 <= item['at'] <= phase.get('duration', math.inf):
                    errors.append(f"Phase {index}: thời điểm map show phải nằm trong thời lượng cảnh.")
    if data is None:
        return errors
    if not any(feature.get("properties", {}).get("role") == "roads" for feature in data["features"]):
        errors.append("Dataset bản đồ thiếu lớp roads.")
    if not data.get('metadata', {}).get('region') and not any(
            feature.get("properties", {}).get("role") == "water" for feature in data["features"]):
        errors.append("Dataset bản đồ thiếu lớp water.")
    return errors


def map_payload(script, phase, root=None):
    plan = script.get("map")
    if not isinstance(plan, dict):
        return None
    phase_index = next((index for index, row in enumerate(script.get('phases', []))
                        if row is phase or row.get('id') == phase.get('id')), 0)
    data, features = _script_dataset(script, root)
    view = phase.get("view", "city")
    selected = [item["feature_id"] for item in phase.get("show", []) if isinstance(item, dict)]
    routed = [row for row in data['features'] if row.get('properties', {}).get('method') == 'source_waypoint_schematic']
    retained, revealed = [], []
    views = dict(plan['views'])
    previous_view = views.get(view)
    if routed:
        previous_stage = -1
        previous_phase = None
        for index, row in enumerate(script['phases']):
            if row.get('id') == phase.get('id'):
                if index:
                    previous_phase = script['phases'][index - 1]
                    previous_stage = previous_phase.get('map_stage', -1)
                break
        stage = phase.get('map_stage', 0)
        for row in routed:
            props = row['properties']
            if props['year'] <= stage:
                (retained if props['year'] <= previous_stage else revealed).append(props['feature_id'])
        selected = list(dict.fromkeys([*selected, *retained, *revealed]))
        views['city'] = route_view(routed)
        views['center'] = route_view(routed, stage) or views['city']
        previous_name = previous_phase.get('view', 'city') if previous_phase else view
        previous_view = ((route_view(routed, previous_stage) or views['city']) if previous_name == 'center'
                         else views.get(previous_name)) if previous_phase else views.get(view)

    camera_timeline = []
    elapsed = 0.0
    previous_camera = None
    for current in script.get('phases', []):
        current_view = current.get('view', 'city')
        current_bbox = views.get(current_view)
        if routed:
            stage = current.get('map_stage', 0)
            if current_view == 'city':
                current_bbox = route_view(routed) or current_bbox
            elif current_view == 'center':
                current_bbox = route_view(routed, stage) or current_bbox
        if not current_bbox:
            continue
        duration = max(0.0, float(current.get('duration', 0) or 0))
        camera_timeline.append({
            'start': elapsed,
            'end': elapsed + duration,
            'from': previous_camera or current_bbox,
            'to': current_bbox,
            'hold': not bool(previous_camera),
        })
        previous_camera = current_bbox
        elapsed += duration
    selected_props = [features[fid]['properties'] for fid in selected if fid in features]
    payload = {
        "dataset": plan["dataset"],
        "views": views,
        "view": view,
        "features": data["features"],
        "selected": selected,
        "source": data.get("source") or data.get("metadata", {}).get("source") or plan.get("source", ""),
        "boundaries": [{k: v for k, v in props.items() if k != 'legs'} for props in selected_props
                       if props.get('method') == 'osm_street_loop'],
        "illustrative": any(props.get('illustrative') for props in selected_props),
        "route_notes": [props['partial_note'] for props in selected_props if props.get('partial_note')],
    }
    if routed or plan.get('layout') == 'editorial':
        if not routed:
            previous = []
            if plan.get('cumulative', True) is not False:
                for row in script['phases']:
                    if row.get('id') == phase.get('id'):
                        break
                    previous.extend(item['feature_id'] for item in row.get('show', []) if isinstance(item, dict))
            retained = list(dict.fromkeys(previous))
            revealed = [fid for fid in selected if fid not in retained]
            payload['selected'] = list(dict.fromkeys([*retained, *selected]))
            payload['illustrative'] = any(features[fid]['properties'].get('illustrative')
                                           for fid in payload['selected'] if fid in features)
        payload.update(layout=plan.get('layout', 'editorial'), header=plan.get('header', ''),
                       card=phase.get('map_card', {}), stage=phase.get('map_stage'),
                       retained=retained, revealed=revealed,
                       stages=sorted({row['properties']['year'] for row in routed}),
                       previous_view=previous_view,
                       route_labels=phase.get('map_labels', []),
                       global_start=sum(float(row.get('duration', 0) or 0)
                                        for row in script['phases'][:phase_index]),
                       camera_timeline=camera_timeline)
    return payload


def _json_request(url):
    global _LAST_OSM_REQUEST
    request = Request(url, headers={"User-Agent": "AI-Video-Studio/1.0 map-data"})
    # Public Nominatim allows at most one request per second. Route landmarks
    # share a persistent cache; rendering never geocodes a second time.
    if url.startswith('https://nominatim.openstreetmap.org/'):
        with _OSM_LOCK:
            delay = 1.05 - (time.monotonic() - _LAST_OSM_REQUEST)
            if delay > 0:
                time.sleep(delay)
            _LAST_OSM_REQUEST = time.monotonic()
            with urlopen(request, timeout=30) as response:
                return json.load(response)
    with urlopen(request, timeout=60) as response:
        return json.load(response)


def _select_region_result(results, region):
    """Prefer an administrative place over a similarly named road or tunnel."""
    if not isinstance(results, list):
        return None
    words = {word.casefold() for word in re.findall(r"[\wÀ-ỹ]+", region) if len(word) > 2}
    candidates = []
    for item in results:
        if not isinstance(item, dict) or not isinstance(item.get("boundingbox"), list):
            continue
        try:
            south, north, west, east = (float(value) for value in item["boundingbox"])
        except (TypeError, ValueError):
            continue
        area = max(0.0, north - south) * max(0.0, east - west)
        if area <= 0:
            continue
        cls = str(item.get("class", "")).casefold()
        kind = str(item.get("type", "")).casefold()
        display = str(item.get("display_name", "")).casefold()
        area_like = cls in {"boundary", "place", "landuse"} or kind in {
            "administrative", "suburb", "quarter", "neighbourhood", "city",
            "town", "village", "municipality", "district",
        }
        road_like = cls in {"highway", "railway", "amenity", "waterway"} or kind in {
            "road", "tunnel", "motorway", "trunk", "primary", "secondary",
        }
        score = (100 if area_like else 0) + 10 * sum(word in display for word in words)
        if road_like:
            score -= 100
        candidates.append((score, area, item))
    return max(candidates, key=lambda value: (value[0], value[1]))[2] if candidates else None


def acquire_dataset(plan, root):
    """Fetch a base map snapshot when the requested dataset is not bundled."""
    dataset = plan.get("dataset")
    if not isinstance(dataset, str) or not dataset or Path(dataset).name != dataset:
        raise MapDataError("dataset bản đồ không hợp lệ.")
    target = Path(root) / f"{dataset}.geojson"
    if target.is_file():
        if plan.get('region') and (plan.get('boundaries') or plan.get('routes')):
            snapshot, _ = load_dataset(dataset, root)
            cached_region = snapshot.get('metadata', {}).get('region')
            if cached_region and cached_region != plan['region'].strip():
                raise MapDataError('Dataset đã gắn với khu vực khác. Chọn tên dataset mới khi đổi region.')
            if plan.get('routes') and snapshot.get('metadata', {}).get('base_map_version') != BASE_MAP_VERSION:
                # Older snapshots can contain millions of OSM vertices and make
                # the browser bundle exceed Node's heap. Rebuild them compactly.
                target.unlink()
            else:
                return target
        else:
            return target
    bundled = MAP_ROOT / target.name
    if bundled.is_file():
        from image_asset_generator import atomic_write
        load_dataset(dataset)
        atomic_write(target, bundled.read_bytes())
        return target
    region = plan.get("region")
    if not isinstance(region, str) or not region.strip():
        raise MapDataError(f"Chưa có GeoJSON {dataset!r} và screenplay thiếu region để tìm bản đồ.")
    query = quote(region.strip())
    search = _json_request(f"https://nominatim.openstreetmap.org/search?format=jsonv2&limit=10&polygon_geojson=1&q={query}")
    place = _select_region_result(search, region)
    if place is None:
        raise MapDataError(f"Không tìm được bbox bản đồ cho khu vực {region!r}.")
    south, north, west, east = (float(value) for value in place["boundingbox"])
    views = plan.get("views")
    if not isinstance(views, dict) or not views or any(
            not isinstance(bbox, list) or len(bbox) != 4 or not all(_finite(v) for v in bbox)
            or bbox[0] >= bbox[2] or bbox[1] >= bbox[3] for bbox in views.values()):
        plan["views"] = {"city": [west, south, east, north]}
    bbox = f"{south},{west},{north},{east}"
    highways = 'highway~"^(motorway|trunk|primary|secondary)$"' if plan.get('routes') else 'highway'
    overpass = (
        "[out:json][timeout:60];("
        f"way[{highways}]({bbox});"
        f"way[waterway]({bbox});"
        f"way[natural=water]({bbox});"
        ");out geom;"
    )
    result = _json_request("https://overpass-api.de/api/interpreter?data=" + quote(overpass))
    outline = place.get('geojson')
    if not isinstance(outline, dict) or outline.get('type') not in ('Polygon', 'MultiPolygon'):
        outline = {"type": "Polygon", "coordinates": [[[west, south], [east, south], [east, north], [west, north], [west, south]]]}
    features = [{
        "type": "Feature",
        "properties": {"feature_id": "land_outline", "role": "land", "label": region, "source": "OpenStreetMap"},
        "geometry": _compact_geometry(outline)
    }]
    road_count = water_count = 0
    for element in result.get("elements", []):
        geometry = element.get("geometry") or []
        if len(geometry) < 2:
            continue
        coordinates = [[point.get("lon"), point.get("lat")] for point in geometry]
        tags = element.get("tags", {})
        role = "roads" if "highway" in tags else "water"
        if role == 'roads':
            if road_count >= MAX_BASE_ROADS:
                continue
            road_count += 1
        elif water_count >= MAX_BASE_WATER:
            continue
        else:
            water_count += 1
        is_polygon = tags.get("natural") == "water" and coordinates[0] == coordinates[-1] and len(coordinates) >= 4
        features.append({
            "type": "Feature",
            "properties": {"feature_id": f"osm_{element.get('type', 'way')}_{element.get('id')}",
                           "role": role, "label": tags.get("name", ""), "source": "OpenStreetMap",
                           **({"osm_nodes": element["nodes"]} if role == "roads" and element.get("nodes") else {})},
            "geometry": _compact_geometry({"type": "Polygon" if is_polygon else "LineString",
                                            "coordinates": [coordinates] if is_polygon else coordinates})
        })
    target.parent.mkdir(parents=True, exist_ok=True)
    from image_asset_generator import atomic_write
    atomic_write(target, json.dumps({"type": "FeatureCollection", "features": features,
                                  "metadata": {"region": region, "source": "OpenStreetMap",
                                               "base_map_version": BASE_MAP_VERSION,
                                               "retrieved_at": datetime.now(timezone.utc).isoformat()}},
                                 ensure_ascii=False).encode("utf-8"))
    return target
