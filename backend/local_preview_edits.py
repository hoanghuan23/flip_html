"""Job-local preview edits reapplied whenever cached phases are published."""
import html
import json
import math
import re


def phase_edits(output, index, revision=None):
    path = output / 'preview_edits.json'
    if not path.exists():
        return {}
    edits = json.loads(path.read_text(encoding='utf-8'))
    if edits.get('version') != 1 or not isinstance(edits.get('phases'), dict):
        raise ValueError('Cấu hình sửa preview không hợp lệ.')
    if revision is not None and edits.get('revision') != revision:
        return {}
    phase = edits['phases'].get(str(index), {})
    if not isinstance(phase, dict):
        raise ValueError('Cấu hình sửa phase không hợp lệ.')
    return phase


def illustration_fragment(output, index, svg, references, duration):
    match = re.search(r'data-fingerprint="([a-f0-9]{64})"', svg)
    if not match:
        return ''
    edits = phase_edits(output, index, match[1])
    overlays = edits.get('illustrations', [])
    if not overlays:
        return ''
    rows = []
    for overlay in overlays:
        number = overlay['number']
        start, end = overlay['start'], overlay['end']
        bounds = overlay['bounds']
        fade = overlay.get('fade', .4)
        values = [start, end, fade, *bounds]
        if (len(bounds) != 4 or any(type(v) not in (int, float) or not math.isfinite(v) for v in values)
                or not 0 <= start < end <= duration or not 0 < fade <= (end - start) / 2
                or not 0 <= bounds[0] < bounds[0] + bounds[2] <= 1920
                or not 0 <= bounds[1] < bounds[1] + bounds[3] <= 1080
                or type(number) is not int or number not in references):
            raise ValueError('Ảnh minh họa sửa preview không hợp lệ.')
        rows.append({**overlay, 'fade': fade, 'src': references[number]})
    markup = []
    for row in rows:
        x, y, width, height = row['bounds']
        markup.append(f'<img alt="@image_{row["number"]}" style="position:absolute;'
                      f'left:{x / 1920 * 100}%;top:{y / 1080 * 100}%;'
                      f'width:{width / 1920 * 100}%;height:{height / 1080 * 100}%;'
                      f'object-fit:contain;opacity:0" src="{html.escape(row["src"], quote=True)}">')
    payload = json.dumps([{k: v for k, v in row.items() if k != 'src'} for row in rows]).replace('<', '\\u003c')
    return ('<div id="preview-edit-illustrations" style="position:absolute;inset:0;pointer-events:none">'
            + ''.join(markup) + '</div><script>(function(){const rows=' + payload + ';'
            'const images=Array.from(document.querySelectorAll("#preview-edit-illustrations img"));'
            'function draw(t){rows.forEach((r,i)=>{const p=Math.max(0,Math.min(1,(t-r.start)/r.fade,(r.end-t)/r.fade));'
            'images[i].style.opacity=p;images[i].style.transform="scale("+(.94+.06*Math.max(0,Math.min(1,(t-r.start)/.55)))+")"})}'
            'addEventListener("preview-seek",e=>draw(e.detail));'
            'const ready=images.map(img=>img.decode());'
            'window.previewReady=Promise.all([window.previewReady,...ready]);draw(0)})();</script>')
