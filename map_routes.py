"""Source-grounded, geocoded route schematics and cumulative map timelines."""
import hashlib
import json
import math
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlencode


class RouteError(ValueError):
    def __init__(self, message, *, errors=None):
        super().__init__(message)
        self.errors = list(errors) if errors is not None else [message]


def normalized(value):
    return ' '.join(unicodedata.normalize('NFC', value).casefold().split())


def _border_description(name):
    return bool(re.match(r'^(?:(?:khu vực|vùng)\s+)?(?:giáp ranh|ranh giới)\b', normalized(name)))


def evidence_sources(research, original):
    sources = {'input': [original]} if original is not None else {}
    for source in (research or {}).get('sources', []):
        if isinstance(source, dict) and isinstance(source.get('url'), str):
            retrieved = source.get('retrieved_text')
            sources[source['url']] = ([retrieved] if isinstance(retrieved, str) else
                                      [v for v in source.get('claims', []) if isinstance(v, str)])
    return sources


def _route_spec(row, sources, original):
    fields = ('feature_id', 'route_id', 'label', 'color', 'source', 'path_quote', 'stage_quote')
    if (not isinstance(row, dict) or any(not isinstance(row.get(k), str) or not row[k].strip() for k in fields)
            or any(len(row[k]) > 12000 for k in fields)):
        raise RouteError('Mỗi đoạn tuyến cần feature_id, route_id, label, color, source, path_quote và stage_quote.')
    fid, rid = row['feature_id'], row['route_id']
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,99}', fid):
        raise RouteError('feature_id tuyến cần ID ASCII duy nhất, tối đa 100 ký tự.')
    if len(row['label']) > 100 or len(rid) > 40 or not re.fullmatch(r'#[0-9a-fA-F]{6}', row['color']):
        raise RouteError(f'{fid}: tên/mã tuyến quá dài hoặc color không phải #RRGGBB.')
    color = row['color'].lower()
    year = row.get('year')
    if type(year) is not int or not (year == 0 or 1900 <= year <= 2300):
        raise RouteError(f'{fid}: year là năm 1900–2300, hoặc 0 cho tuyến nền đang vận hành.')
    if row.get('status') not in ('operating', 'planned') or (year == 0 and row['status'] != 'operating'):
        raise RouteError(f'{fid}: status cần operating hoặc planned; year=0 chỉ cho tuyến đang vận hành.')
    source = row['source']
    if source != 'input' and source not in sources:
        raise RouteError(f'{fid}: nguồn tuyến chưa có trong research.sources.')
    if source != 'input' or original is not None:
        for key in ('path_quote', 'stage_quote'):
            if not any(normalized(row[key]) in normalized(text) for text in sources.get(source, [])):
                raise RouteError(f'{fid}: {key} phải trích nguyên văn từ cùng nguồn đã đọc.')
    if year and str(year) not in row['stage_quote']:
        raise RouteError(f'{fid}: stage_quote cần nêu đúng năm {year}; không tự gán giai đoạn.')
    points = row.get('waypoints')
    if not isinstance(points, list) or not 2 <= len(points) <= 32:
        raise RouteError(f'{fid}: cần 2–32 địa danh theo thứ tự hướng tuyến; không cần nhà ga.')
    cursor, names, queries = 0, [], []
    quote = normalized(row['path_quote'])
    for index, point in enumerate(points):
        name = point if isinstance(point, str) else point.get('name') if isinstance(point, dict) else None
        query = point.get('query', name) if isinstance(point, dict) else name
        if (not isinstance(name, str) or not name.strip() or len(name) > 150
                or not isinstance(query, str) or len(query) > 250 or normalized(name) not in normalized(query)):
            raise RouteError(f'{fid}: địa danh cần name ngắn và query chứa đúng name nếu có.')
        at = quote.find(normalized(name), cursor)
        if at < 0:
            detail = ('Tên này không xuất hiện trong trích đoạn; chọn trích đoạn nguyên văn đầy đủ '
                      'từ cùng nguồn, dùng đúng tên nguồn và đặt phần bổ sung để định vị vào query. '
                      'Không tự thêm địa danh vào quote.' if normalized(name) not in quote else
                      'Tên này xuất hiện trước địa danh trước đó; chọn trích đoạn đúng hướng '
                      'hoặc chỉ giữ hai đầu tuyến nếu nguồn nêu hai đầu trước các điểm đi qua.')
            raise RouteError(f'{fid}: địa danh {name!r} phải có trong path_quote theo đúng thứ tự. '
                             f'waypoints[{index}]: {detail}')
        cursor = at + len(normalized(name))
        names.append(name.strip())
        queries.append(query.strip())
    return {**row, 'color': color, 'waypoints': names, 'queries': queries}


def route_specs(plan, research=None, original=None):
    rows = plan.get('routes', [])
    if not isinstance(rows, list) or len(rows) > 100:
        raise RouteError('map.routes cần danh sách tối đa 100 đoạn tuyến.')
    sources = evidence_sources(research, original)
    result, colors, errors = {}, {}, []
    for row in rows:
        try:
            spec = _route_spec(row, sources, original)
            fid, rid, color = spec['feature_id'], spec['route_id'], spec['color']
            if fid in result:
                raise RouteError('feature_id tuyến cần ID ASCII duy nhất, tối đa 100 ký tự.')
            if rid in colors and colors[rid] != color:
                raise RouteError(f'{rid}: giữ cùng màu cho các đoạn mở rộng của một tuyến.')
            if rid not in colors and color in colors.values():
                raise RouteError(f'{rid}: mỗi tuyến cần màu riêng để phân biệt trên bản đồ.')
            colors[rid] = color
            result[fid] = spec
        except RouteError as error:
            errors.extend(error.errors)
    if errors:
        raise RouteError('; '.join(errors), errors=errors)
    return result


def route_signature(specs, plan):
    # Rebuild older snapshots that may have geocoded a border description as a
    # province centroid. Successful landmark lookups still reuse their cache.
    value = [specs, plan.get('region'), plan.get('dataset')]
    if any(_border_description(name) for row in specs.values() for name in row['waypoints']):
        value.insert(0, 'partial-border-tail-v1')
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def route_file(plan, root):
    return Path(root) / (plan['dataset'] + '.routes.json')


def route_features(plan, research, root):
    specs = route_specs(plan, research)
    if not specs:
        return []
    try:
        saved = json.loads(route_file(plan, root).read_text(encoding='utf-8'))
        if saved.get('signature') == route_signature(specs, plan):
            return saved['features']
    except (OSError, ValueError, KeyError):
        pass
    raise RouteError('Chưa chuẩn bị dữ liệu địa danh cho các tuyến hiện tại. Chạy bước chuẩn bị bản đồ trước khi dựng.')


def _route_landmarks(row):
    """A trailing border description supplies direction, not a geocodable point."""
    names = row['waypoints']
    descriptions = [_border_description(name) for name in names]
    end = len(names)
    while end and descriptions[end - 1]:
        end -= 1
    if any(descriptions[:end]):
        raise RouteError(f"{row['feature_id']}: mô tả giáp ranh nằm giữa các địa danh; "
                         'cần làm rõ hướng tuyến, không tự nối tắt qua phần chưa định vị.')
    if end < 2:
        raise RouteError(f"{row['feature_id']}: cần ít nhất 2 địa danh định vị được trước phần giáp ranh; "
                         'không tự đặt tọa độ.')
    return names[:end], row['queries'][:end], names[end:]


def add_route_warnings(script, features):
    notes = [feature['properties']['partial_note'] for feature in features
             if feature['properties'].get('partial_note')]
    if notes:
        warnings = script.setdefault('warnings', [])
        for note in notes:
            if note not in warnings:
                warnings.append(note)


def prepare_routes(plan, research, root, request_json, *, original=None):
    specs = route_specs(plan, research, original)
    if not specs:
        return []
    landmarks = {fid: _route_landmarks(row) for fid, row in specs.items()}
    target = route_file(plan, root)
    signature = route_signature(specs, plan)
    try:
        previous = json.loads(target.read_text(encoding='utf-8'))
        if previous.get('signature') == signature:
            return previous['features']
    except (OSError, ValueError, KeyError):
        pass
    cache_path = Path(root) / 'route-locations.json'
    try:
        cache = json.loads(cache_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        cache = {}
    region = plan.get('region', '')
    features = []
    from image_asset_generator import atomic_write
    for fid, row in specs.items():
        names, queries, unresolved = landmarks[fid]
        coordinates = []
        for name, query in zip(names, queries):
            # A fully qualified query supplied by the planner can name a neighbouring
            # province. Otherwise the base-map region supplies disambiguating context.
            query = query if query != name or not region else query + ', ' + region
            key = normalized(query)
            if key not in cache:
                params = {'q': query, 'format': 'jsonv2', 'limit': 1}
                matches = request_json('https://nominatim.openstreetmap.org/search?' + urlencode(params))
                if not isinstance(matches, list) or not matches:
                    raise RouteError(f'Không xác định được địa danh {name!r}. Làm rõ query; không tự đặt tọa độ.')
                match = matches[0]
                try:
                    lon, lat = float(match['lon']), float(match['lat'])
                except (TypeError, KeyError, ValueError) as error:
                    raise RouteError(f'Kết quả định vị {name!r} không hợp lệ.') from error
                if not math.isfinite(lon) or not math.isfinite(lat) or not -180 <= lon <= 180 or not -85 <= lat <= 85:
                    raise RouteError(f'Kết quả định vị {name!r} nằm ngoài phạm vi bản đồ.')
                cache[key] = {'coordinates': [lon, lat], 'query': query,
                              'display_name': match.get('display_name', name),
                              'source': 'OpenStreetMap Nominatim'}
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(cache_path, json.dumps(cache, ensure_ascii=False).encode())
            coordinates.append(cache[key]['coordinates'])
        if len({tuple(point) for point in coordinates}) < 2:
            raise RouteError(f'{fid}: các địa danh trùng vị trí; cần làm rõ khu vực kết nối.')
        partial = ({'partial': True, 'source_waypoints': row['waypoints'],
                    'unresolved_waypoints': unresolved,
                    'partial_note': f"{row['label']}: chỉ vẽ đến {names[-1]}; hướng {', '.join(unresolved)} "
                                    'chưa định vị. Điểm dừng nét vẽ chưa phải điểm cuối đã xác nhận.'}
                   if unresolved else {})
        features.append({'type': 'Feature', 'properties': {
            'feature_id': fid, 'route_id': row['route_id'], 'role': 'route',
            'label': row['label'], 'color': row['color'], 'year': row['year'], 'status': row['status'],
            'source': row['source'], 'path_quote': row['path_quote'], 'stage_quote': row['stage_quote'],
            'waypoints': names, 'illustrative': True, 'method': 'source_waypoint_schematic', **partial},
            'geometry': {'type': 'LineString', 'coordinates': coordinates}})
    atomic_write(target, json.dumps({'signature': signature, 'features': features}, ensure_ascii=False).encode())
    return features


def timeline_errors(phases, specs):
    if not specs:
        return []
    errors, previous = [], -1
    for index, phase in enumerate(phases, 1):
        labels = phase.get('map_labels', [])
        names = {name for route in specs.values() for name in route['waypoints']}
        if not isinstance(labels, list) or len(labels) > 10 or any(not isinstance(name, str) or name not in names for name in labels):
            errors.append(f'Phase {index}: map_labels cần tối đa 10 địa danh đã có trong waypoints.')
        year = phase.get('map_stage')
        if type(year) is not int or not (year == 0 or 1900 <= year <= 2300):
            errors.append(f'Phase {index}: map_stage cần năm hoặc 0 cho hiện trạng để chọn tuyến tích lũy.')
        elif year < previous:
            errors.append(f'Phase {index}: map_stage không được lùi; giữ các tuyến của giai đoạn trước.')
        else:
            previous = year
            for item in phase.get('show', []) if isinstance(phase.get('show', []), list) else []:
                fid = item.get('feature_id') if isinstance(item, dict) else None
                if fid in specs and specs[fid]['year'] > year:
                    errors.append(f'Phase {index}: {fid} chưa thuộc giai đoạn {year}.')
    return errors


def route_view(features, stage=None):
    points = [point for feature in features
              if stage is None or feature['properties']['year'] <= stage
              for point in feature['geometry']['coordinates']]
    if not points:
        return None
    west, east = min(p[0] for p in points), max(p[0] for p in points)
    south, north = min(p[1] for p in points), max(p[1] for p in points)
    dx, dy = max(east - west, .015) * .18, max(north - south, .015) * .18
    return [west - dx, max(-85, south - dy), east + dx, min(85, north + dy)]


EDITORIAL_RULES = '''
MAP EDITORIAL (kế thừa bản Hà Nội): Bảng tin navy #092843 chiếm 36% bên trái,
bản đồ nền sáng chiếm 64% bên phải; font trắng, số liệu lớn và một màu nhấn.
Bản đồ, tuyến và bảng tin dùng render_mode=code, không yêu cầu sinh ảnh nền bản đồ.
Một asset code chính đại diện toàn bộ bản đồ; action vẽ tuyến/đổi mốc dùng motion=presentation,
giữ vocabulary move/rotate/scale/fade/morph/loop, mô tả reveal theo path trong note.
Biểu tượng xe di chuyển là asset riêng khi cần kiểm tra chuyển động độc lập.
Với chủ đề có tuyến theo thời gian, thêm map.layout="editorial" và map.header
(tên khu vực ngắn), mỗi phase có map_stage (năm; 0=hiện trạng) và map_card:
{kicker,title,body,value,unit,footnote}. title tối đa 70 ký tự, body tối đa 140,
value tối đa 24, unit tối đa 60; tách value và unit. Mỗi cảnh một thông tin chính.
Chọn tối đa 10 địa danh cần ghi nhãn bằng map_labels, chép đúng tên từ waypoints.
Không dùng mặc định chủ đề Hà Nội; lấy toàn bộ chữ và số từ nội dung mới.
map.routes là các ĐOẠN tuyến, mỗi đoạn có feature_id duy nhất, route_id chung
cho cùng tuyến, label, color #RRGGBB, year, status operating|planned, source,
path_quote, stage_quote và waypoints. Hai trường quote là trích nguyên văn từ
cùng input hoặc research.sources. path_quote chứa địa danh theo đúng thứ tự;
stage_quote chứa năm áp dụng của đoạn đó. year=0 chỉ cho tuyến đang vận hành.
waypoints=["địa danh A","địa danh B",...] hoặc [{name,query},...] khi cần tên
tỉnh/khu vực để định vị. Không cần vị trí, số lượng hoặc tên nhà ga.
name phải chép đúng tên trong path_quote; query mới chứa tên tỉnh/thành phố bổ sung.
Ví dụ nguồn ghi "qua Khu Đông (Tỉnh A)" thì dùng {name:"Khu Đông",query:"Khu Đông, Tỉnh A"}.
Không đổi tên rút gọn trong nguồn thành tên đầy đủ ở name. Với câu "nối A với B,
qua C, D", thứ tự chữ không phải thứ tự hành trình: chỉ dùng waypoints=["A","B"]
hoặc tìm trích đoạn khác nêu rõ A qua C, D tới B; không nối A–B–C–D.
Nếu trích đoạn chỉ ghi "tuyến N đi B" thì chưa đủ hai đầu tuyến. Đọc rộng hơn
trong cùng nguồn để có A và B đúng thứ tự; thiếu căn cứ thì bỏ đoạn và ghi warning,
không thêm A vào quote hay suy đoán điểm đầu từ tuyến khác.
Khi bỏ đoạn hoặc đổi waypoints, cập nhật show và map_labels của các phase liên quan.
Đoạn mở rộng có feature_id mới, giữ route_id và màu; không vẽ lại phần cũ.
Chỉ gán năm khi nguồn có căn cứ; thiếu thì bỏ đoạn chưa xác định và ghi warning.
Python định vị địa danh, tạo GeoJSON sơ đồ và tích lũy tuyến theo map_stage.
Các cụm "giáp ranh ...", "ranh giới ..." ở cuối hướng tuyến chỉ
mô tả hướng tiếp giáp, không phải một điểm tọa độ. Giữ nguyên chúng trong nguồn;
Python chỉ vẽ đến địa danh định vị được cuối cùng nếu trước đó có ít nhất hai
địa danh, thêm cảnh báo phần cuối chưa định vị và chưa xác nhận điểm cuối tuyến.
Không đổi query thành tên tỉnh hay dùng tâm tỉnh làm điểm cuối. Không suy diễn
đường nối nếu phần chưa định vị nằm giữa các địa danh.
map.region là tên địa phương có thể tìm trên OpenStreetMap, ví dụ "Thành phố Hồ Chí Minh,
Việt Nam"; không thêm mô tả "theo địa giới mới", dấu chấm phẩy hoặc danh sách khu vực.
Phạm vi mạng lưới và các tỉnh lân cận được xác định qua waypoints/query của các tuyến.
Với tuyến đã định vị, view city bao trọn toàn mạng, center bao trọn phần mạng
đến giai đoạn hiện tại; Python tính bbox từ dữ liệu địa danh, không cắt tuyến.
AI không viết tọa độ. Sơ đồ nối địa danh là MINH HỌA, không khẳng định hình học
hướng tuyến chính xác. Không ép tuyến quy hoạch chạy theo đường ô tô hiện có.
Mỗi phase giữ các tuyến cũ, reveal các đoạn mới; cảnh kết thúc giữ toàn mạng.
Không lấy dữ liệu nhà ga hoặc dựng TOD khi người dùng chỉ yêu cầu tuyến.
'''


def editorial_errors(plan, phases):
    if plan.get('layout', 'editorial' if plan.get('routes') else None) != 'editorial':
        return []
    errors = []
    if not isinstance(plan.get('header'), str) or not 1 <= len(plan['header']) <= 40:
        errors.append('map.header cần tên khu vực 1–40 ký tự cho bảng tin.')
    for index, phase in enumerate(phases, 1):
        card = phase.get('map_card')
        if not isinstance(card, dict):
            errors.append(f'Phase {index}: cần map_card cho bố cục editorial.')
            continue
        for key, limit in {'kicker': 60, 'title': 70, 'body': 140, 'value': 24, 'unit': 60, 'footnote': 100}.items():
            value = card.get(key, '')
            if not isinstance(value, str) or len(value) > limit or (key == 'title' and not value.strip()):
                errors.append(f'Phase {index}: map_card.{key} cần chuỗi tối đa {limit} ký tự' +
                              (' có nội dung.' if key == 'title' else '.'))
    return errors
