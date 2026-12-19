"""Sinh ERD.drawio từ schema.sql của Agent video. Sửa schema xong chạy lại: python make_erd.py

Hai trang quan hệ theo chức năng (chỉ cột khóa), một trang đủ cột. Đường nối đi theo làn dọc tự xếp, không cắt qua bảng.
"""
from pathlib import Path
import re
import sys
from xml.sax.saxutils import escape

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
from backend.database import LEDGER, migration_files

SQL = '-- Sinh từ backend/migrations/video. Chạy python docs/database/make_erd.py để cập nhật.\n'
SQL += LEDGER + '\n' + '\n'.join(path.read_text(encoding='utf-8') for path in migration_files())
TABLE = re.compile(r'CREATE TABLE (?:IF NOT EXISTS )?(\w+) \((.*?)\n\);', re.S)
DROPPED_TABLES = set(re.findall(r'^DROP TABLE (\w+);', SQL, re.M))
TABLES = {name: body for name, body in TABLE.findall(SQL) if name not in DROPPED_TABLES}
KEYWORDS = {'PRIMARY', 'UNIQUE', 'FOREIGN', 'CHECK', 'REFERENCES'}
HEAD, ROW = 30, 22

SCHEMA_DESCRIPTIONS = {
    'agent_migrations': 'Ghi lại các migration đã áp dụng và mã kiểm tra của từng file.',
    'projects': 'Lưu dự án video hoặc bộ nhân vật của từng người dùng.',
    'provider_configs': 'Lưu cấu hình nhà cung cấp, model, endpoint và khóa API đã mã hóa.',
    'jobs': 'Lưu yêu cầu, trạng thái, tiến độ và liên kết của từng video đến các tác vụ con.',
    'job_attempts': 'Ghi thời gian, cấu hình và kết quả của mỗi lần chạy tác vụ.',
    'job_events': 'Ghi theo thứ tự các thay đổi trạng thái và tiến độ của tác vụ.',
    'job_links': 'Bảng liên kết của schema ban đầu, được gộp vào jobs ở migration kế tiếp.',
    'messages': 'Lưu hội thoại giữa người dùng và trợ lý theo tác vụ hoặc theo cảnh.',
    'versions': 'Lưu các phiên bản kết quả của từng bước hoặc từng phần trong dự án.',
    'version_inputs': 'Ghi các phiên bản đầu vào dùng để tạo một phiên bản kết quả.',
    'selections': 'Lưu phiên bản đang chọn và thời điểm duyệt nếu có.',
    'project_images': 'Lưu thông tin ảnh tham chiếu và ảnh minh họa đã tải lên dự án.',
    'artifacts': 'Lưu vị trí và thông tin các tệp đầu ra của từng phiên bản.',
    'usage_calls': 'Ghi kết quả, số token và chi phí của từng lượt gọi trong một lần chạy tác vụ.',
    'token_usage': 'Tổng hợp lượt gọi, số token và chi phí theo ngày UTC.',
}

GROUPS = {
    'config': ('#dae8fc', '#6c8ebf', 'Cấu hình và migration'),
    'project': ('#ffe6cc', '#d79b00', 'Dự án và phiên bản'),
    'work': ('#d5e8d4', '#82b366', 'Job, hội thoại và usage'),
}
GROUP_OF = {
    'agent_migrations': 'config', 'provider_configs': 'config',
    'projects': 'project', 'project_images': 'project', 'versions': 'project',
    'version_inputs': 'project', 'selections': 'project', 'artifacts': 'project',
    'jobs': 'work', 'job_attempts': 'work', 'job_events': 'work',
    'messages': 'work', 'usage_calls': 'work',
}
A, B, C, W = 60, 590, 1180, 285
GAP, STEP = 40, 13
PAGES = [
    ('project', 'Dự án và phiên bản',
     {A: ['projects', 'project_images', 'jobs', 'job_attempts'], B: ['versions'],
      C: ['version_inputs', 'selections', 'artifacts']}, {'jobs', 'job_attempts'}),
    ('work', 'Tác vụ, hội thoại và usage',
     {A: ['projects', 'provider_configs'], B: ['jobs', 'job_attempts'],
      C: ['messages', 'job_events', 'usage_calls']}, {'projects'}),
]
LABELS = {('versions', 'parent_id'): 'bản cha', ('selections', 'version_id'): 'đang chọn',
          ('version_inputs', 'input_version_id'): 'đầu vào', ('jobs', 'script_job_id'): 'kịch bản',
          ('jobs', 'graphics_job_id'): 'đồ họa', ('jobs', 'export_job_id'): 'xuất MP4'}
ONE = set()
NOTED = set()


def foreign_keys():
    """Mọi khóa ngoại trong schema: (bảng, [cột], bảng đích, [cột đích])."""
    primary = {}
    for name, body in TABLES.items():
        inline = re.search(r'^ {4}(\w+)\s[^\n]*PRIMARY KEY', body, re.M)
        primary[name] = [inline.group(1)] if inline else [
            part.strip() for part in re.search(r'PRIMARY KEY \(([^)]*)\)', body).group(1).split(',')]
    result = []

    def add(table, columns, target, targets):
        columns = [part.strip() for part in columns.split(',')]
        targets = [part.strip() for part in targets.split(',')] if targets else primary[target]
        result.append((table, columns, target, targets))

    for name, body in TABLES.items():
        for line in re.sub(r'\n\s+REFERENCES', ' REFERENCES', body).splitlines():
            match = re.match(r'\s*FOREIGN KEY \(([^)]*)\) REFERENCES (\w+)(?:\s*\(([^)]*)\))?', line)
            if match:
                add(name, *match.groups())
                continue
            match = re.match(r' {4}(\w+)\s.*REFERENCES (\w+)', line)
            if match:
                add(name, match.group(1), match.group(2), None)
    for match in re.finditer(r'ALTER TABLE (\w+) ADD FOREIGN KEY \(([^)]*)\) REFERENCES (\w+)(?: \(([^)]*)\))?', SQL):
        add(*match.groups())
    return result


def tables():
    result = {}
    for name, body in TABLES.items():
        columns, keys = [], set()
        for line in body.splitlines():
            match = re.match(r'^ {4}(\w+)\s+(.*)$', line)
            if not match or match.group(1) in KEYWORDS:
                if line.strip().startswith('PRIMARY KEY'):
                    keys |= {part.strip() for part in re.search(r'\((.*?)\)', line).group(1).split(',')}
                continue
            column, rest = match.groups()
            sqltype = re.match(r'\w+(?:\([\d,]+\))?', rest).group(0)
            if 'PRIMARY KEY' in rest:
                keys.add(column)
            columns.append((column, sqltype, 'NOT NULL' not in rest and 'PRIMARY KEY' not in rest))
        result[name] = (columns, keys)
    for name, column, sqltype, constraints in re.findall(r'^ALTER TABLE (\w+) ADD COLUMN (\w+) (\w+)([^;]*);', SQL, re.M):
        if name in result:
            result[name][0].append((column, sqltype, 'NOT NULL' not in constraints))
    return result


class Page:
    def __init__(self):
        self.cells, self.boxes = [], {}

    def add(self, xml):
        self.cells.append(xml)

    def table(self, name, rows, x, y, width, more=0):
        """rows: (đánh dấu khóa, tên cột, kiểu, in đậm). Trả về vị trí từng cột để nối đường."""
        fill, stroke, _ = GROUPS[GROUP_OF[name]]
        count = len(rows) + (1 if more else 0)
        height = HEAD + ROW * count
        tid = f't_{name}'
        self.add(f'<mxCell id="{tid}" value="{name}" style="shape=table;startSize={HEAD};container=1;collapsible=0;'
                 f'childLayout=tableLayout;fixedRows=1;rowLines=0;fontStyle=1;align=center;resizeLast=1;html=1;fillColor={fill};'
                 f'strokeColor={stroke};fontSize=13;swimlaneFillColor=#ffffff;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" '
                 f'width="{width}" height="{height}" as="geometry"/></mxCell>')
        widths = (44, width - 44 - 80, 80)
        rows = list(rows) + ([('', f'+ {more} cột khác', '', False)] if more else [])
        offsets = {}
        for index, (mark, column, sqltype, bold) in enumerate(rows):
            rid = f'{tid}_{index}'
            self.add(f'<mxCell id="{rid}" value="" style="shape=tableRow;horizontal=0;startSize=0;swimlaneHead=0;swimlaneBody=0;'
                     'fillColor=none;collapsible=0;dropTarget=0;points=[[0,0.5],[1,0.5]];portConstraint=eastwest;top=0;left=0;'
                     f'right=0;bottom=0;html=1;" vertex="1" parent="{tid}"><mxGeometry y="{HEAD + ROW * index}" width="{width}" '
                     f'height="{ROW}" as="geometry"/></mxCell>')
            styles = ('fontStyle=1;fontColor=#9a3412;', 'align=left;spacingLeft=6;' + ('fontStyle=5;' if bold else '')
                      + ('fontStyle=2;fontColor=#888888;' if not mark and column.startswith('+ ') else ''),
                      'align=left;spacingLeft=6;fontColor=#666666;')
            left = 0
            for part, (text, cell_width, style) in enumerate(zip((mark, column, sqltype), widths, styles)):
                self.add(f'<mxCell id="{rid}_{part}" value="{escape(text)}" style="shape=partialRectangle;connectable=0;'
                         'fillColor=none;top=0;left=0;bottom=0;right=0;overflow=hidden;html=1;whiteSpace=wrap;fontSize=12;'
                         f'{style}" vertex="1" parent="{rid}"><mxGeometry x="{left}" width="{cell_width}" height="{ROW}" '
                         f'as="geometry"><mxRectangle width="{cell_width}" height="{ROW}" as="alternateBounds"/></mxGeometry></mxCell>')
                left += cell_width
            offsets[column.rstrip('?')] = HEAD + ROW * index + ROW / 2
        self.boxes[name] = (x, y, width, height, offsets)

    def link(self, number, source, column, target, target_column, lane, label, one, many):
        sx, sy, sw, sh, srow = self.boxes[source]
        tx, ty, tw, th, trow = self.boxes[target]
        s_right, t_right = lane > sx + sw / 2, lane > tx + tw / 2
        start_y, end_y = sy + srow[column], ty + trow[target_column]
        style = (f'edgeStyle=none;rounded=0;html=1;endArrow={one};startArrow={many};endFill=0;startFill=0;strokeColor=#555555;'
                 f'exitX={int(s_right)};exitY={srow[column] / sh:.4f};exitPerimeter=0;entryX={int(t_right)};'
                 f'entryY={trow[target_column] / th:.4f};entryPerimeter=0;fontSize=11;fontColor=#555555;labelBackgroundColor=#ffffff;')
        self.add(f'<mxCell id="e{number}" value="{escape(label)}" style="{style}" edge="1" parent="1" source="t_{source}" '
                 f'target="t_{target}"><mxGeometry relative="1" as="geometry"><Array as="points"><mxPoint x="{lane}" y="{start_y}"/>'
                 f'<mxPoint x="{lane}" y="{end_y}"/></Array></mxGeometry></mxCell>')

    def note(self, cid, html, x, y, width, height, style=''):
        self.add(f'<mxCell id="{cid}" value="{escape(html)}" style="text;html=1;align=left;verticalAlign=top;whiteSpace=wrap;'
                 f'fontSize=12;{style}" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{width}" height="{height}" '
                 'as="geometry"/></mxCell>')

    def header(self, title):
        self.note('title', f'<b>{title}</b>', A, 10, 1100, 34, 'fontSize=20;')
        for number, (group, (fill, stroke, label)) in enumerate(GROUPS.items()):
            self.add(f'<mxCell id="g_{group}" value="{escape(label)}" style="rounded=1;html=1;fillColor={fill};strokeColor={stroke};'
                     f'fontStyle=1;fontSize=12;" vertex="1" parent="1"><mxGeometry x="{A + 200 * number}" y="48" width="180" '
                     'height="28" as="geometry"/></mxCell>')

    def xml(self, page_id, name):
        return (f'<diagram id="{page_id}" name="{name}"><mxGraphModel dx="1400" dy="1000" grid="1" gridSize="10" guides="1" '
                'tooltips="1" connect="1" arrows="1" fold="1" page="0" pageScale="1" math="0" shadow="0"><root><mxCell id="0"/>'
                '<mxCell id="1" parent="0"/>' + ''.join(self.cells) + '</root></mxGraphModel></diagram>')



def mark(table, column, keys, foreign):
    return '/'.join(label for label, on in (('PK', column in keys), ('FK', (table, column) in foreign)) if on)


def main_column(columns, targets):
    """Cột để nối đường của một khóa ngoại (kép thì bỏ qua id, user_id, project_id)."""
    for skip in ({'id', 'user_id', 'project_id'}, {'id', 'user_id'}, set()):
        for column, target in zip(columns, targets):
            if column not in skip:
                return column, target


def overview(number, title, columns, context, schema, keys, foreign, drawn):
    page = Page()
    page.header(f'Agent video {number}/2: {title}')
    targets = {(target, target_column) for _, cols, target, tcols in keys for target_column in tcols}
    for x, names in columns.items():
        y = 100
        for name in names:
            cols, pk = schema[name]
            shown = [(mark(name, c, pk, foreign), c + ('?' if nullable and c not in pk else ''), t, c in pk)
                     for c, t, nullable in cols if c in pk or (name, c) in foreign or (name, c) in targets]
            page.table(name, shown, x, y, W, len(cols) - len(shown))
            y += HEAD + ROW * (len(shown) + (len(cols) > len(shown))) + GAP
    column_of = {name: x for x, names in columns.items() for name in names}
    edges = []
    for table, cols, target, tcols in keys:
        column, target_column = main_column(cols, tcols)
        if table in column_of and target in column_of and table not in context and (table, column) not in NOTED:
            edges.append((table, column, target, target_column))
            drawn.add((table, column))
    used = {}

    def lane(corridor):
        used[corridor] = used.get(corridor, 0) + 1
        start = {'left': 50, 'ab': A + W + 25, 'bc': B + W + 25, 'right': C + W + 25}[corridor]
        return start - STEP * (used[corridor] - 1) if corridor == 'left' else start + STEP * (used[corridor] - 1)

    order = sorted(edges, key=lambda e: page.boxes[e[0]][1] + page.boxes[e[0]][4][e[1]])
    for index, (table, column, target, target_column) in enumerate(order):
        sx, tx = column_of[table], column_of[target]
        if sx == tx:
            corridor = {A: 'left', B: 'bc', C: 'right'}[sx]
        else:
            corridor = 'ab' if A in (sx, tx) else 'bc'
        nullable = next(item[2] for item in schema[table][0] if item[0] == column)
        page.link(index, table, column, target, target_column, lane(corridor), LABELS.get((table, column), ''),
                  'ERzeroToOne' if nullable else 'ERmandOne', 'ERzeroToOne' if (table, column) in ONE else 'ERzeroToMany')
    bottom = max(y + h for _, y, _, h, _ in page.boxes.values()) + 40
    legend = ('<b>Cách đọc</b><br>'
              '• PK: khóa chính. FK: khóa ngoại. Cột có <b>?</b>: được để trống. Trang <b>Chi tiết cột</b> có đủ mọi cột và mọi khóa ngoại.<br>'
              '• Phía bảng cha: gạch kép = bắt buộc đúng một; vòng tròn + gạch = có thể trống. Phía bảng con: chạc ba = không hoặc nhiều dòng.<br>'
              '• Khóa kép (kèm user_id hoặc project_id) vẽ từ cột chính. Nhờ đó không trỏ được sang key, dự án, kịch bản của user hoặc dự án khác.<br>')
    legend += '• Trang chi tiết liệt kê đầy đủ các cột của khóa ngoại ghép.'
    page.note('legend', legend, A, bottom, C + W - A, 110, 'spacing=10;fillColor=#f5f5f5;strokeColor=#999999;')
    return page


def details(schema, keys, foreign):
    page = Page()
    page.header('Agent video: đủ cột từng bảng')
    y, width, gap = 100, 330, 30
    for group in GROUPS:
        x, heights = A, []
        for name in [n for n, g in GROUP_OF.items() if g == group]:
            cols, pk = schema[name]
            rows = [(mark(name, c, pk, foreign), c + ('?' if nullable and c not in pk else ''), t, c in pk) for c, t, nullable in cols]
            page.table(name, rows, x, y, width)
            heights.append(HEAD + ROW * len(rows))
            x += width + gap
        y += max(heights) + 60
    lines = ['<b>Khóa ngoại</b> (cột bên trái trỏ tới cột bên phải)'] + [
        escape(f'{table} ({", ".join(cols)}) → {target} ({", ".join(tcols)})') for table, cols, target, tcols in keys]
    page.note('fk_list', '<br>'.join(lines), A, y, 900, 30 + 18 * len(lines), 'spacing=10;fillColor=#f5f5f5;strokeColor=#999999;')
    return page


def main():
    documented_sql = re.sub(
        r'^CREATE (?:TABLE|VIEW) (?:IF NOT EXISTS )?(\w+).*$',
        lambda match: f'-- {SCHEMA_DESCRIPTIONS[match[1]]}\n{match[0]}'
        if match[1] in SCHEMA_DESCRIPTIONS else match[0],
        SQL, flags=re.M,
    )
    (HERE / 'schema.sql').write_text(documented_sql, encoding='utf-8')
    schema = tables()
    assert set(schema) == set(GROUP_OF), set(schema) ^ set(GROUP_OF)
    keys = foreign_keys()
    foreign = {(table, column) for table, cols, *_ in keys for column in cols}
    drawn, pages = set(), []
    for number, (page_id, title, columns, context) in enumerate(PAGES, 1):
        pages.append(overview(number, title, columns, context, schema, keys, foreign, drawn).xml(page_id, f'{number}. {title.split(",")[0]}'))
    missing = {(t, main_column(c, tc)[0]) for t, c, _, tc in keys} - drawn - NOTED
    assert not missing, ('Khóa ngoại chưa vẽ', missing)
    xml = '<mxfile host="drawio">' + ''.join(pages) + details(schema, keys, foreign).xml('details', '3. Chi tiết cột') + '</mxfile>'
    (HERE / 'ERD.drawio').write_text(xml.replace('><', '>\n<') + '\n', encoding='utf-8')
    print(len(schema), 'bảng,', len(keys), 'khóa ngoại,', len(drawn), 'đường nối')


if __name__ == '__main__':
    main()
