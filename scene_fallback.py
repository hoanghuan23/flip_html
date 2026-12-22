"""Build a reference shot from verified local images and screenplay text."""
import json
import re
import textwrap


def _lines(value, width, count):
    # Scene compilers prohibit resource-like strings, even inside text nodes.
    value = re.sub(r'<[^>]*>|\b\S*(?:https?:|data:|javascript:|url\s*\()\S*|'
                   r'\b(?:on\w+|href|src)\s*=', ' ', value, flags=re.I)
    return textwrap.wrap(' '.join(value.split()), width=width, max_lines=count, placeholder='…')


def storyboard(phase, assets, version):
    # Manifest order puts base images before pose variants. Use one reference
    # per subject so separate variants do not suggest multiple physical copies.
    pictures = {}
    for row in assets:
        if row.get('phase_ids') and phase['id'] not in row['phase_ids']:
            continue
        if (row.get('role') not in (None, 'kit_media_frame') or not re.fullmatch(r'[\w.-]+', row['id'])
                or not (row.get('size') or row.get('display_size'))):
            continue
        pictures.setdefault(row.get('assetId', row['id']), row)
    rows = sorted(pictures.values(), key=lambda row: not row.get('transparent', True))[:4]
    labels = []
    title = _lines(phase['name'], 22, 2) or ['Cảnh minh họa']
    labels.extend((line, 72, (218 if rows else 380) + 82 * i) for i, line in enumerate(title))
    description = phase.get('description') or phase.get('narration') or phase.get('caption') or ''
    labels.extend((line, 36, (315 if rows else 495) + 82 * (len(title) - 1) + 47 * i)
                  for i, line in enumerate(_lines(description, 38, 3 if rows else 6)))

    images = []
    slot = 1040 / max(1, len(rows))
    for i, row in enumerate(rows):
        w, h = row.get('size') or row['display_size']
        scale = min((slot - 30) / w, 350 / h)
        images.append((json.dumps(row['id']), round(w * scale), round(h * scale), round(600 + (i + .5) * slot)))

    if version == 'three-js-v1':
        setup = ['import {Color} from "three";', 'export default (stage) => {',
                 '  stage.scene.background = new Color("#172334");',
                 '  stage.camera.fov = 90;', '  stage.camera.position.set(0, 0, 10);',
                 '  stage.camera.lookAt(0, 0, 0);', '  stage.camera.updateProjectionMatrix();']
        for i, (aid, w, h, x) in enumerate(images):
            setup.extend((f'  const picture{i} = stage.image({aid}, {w}/54, {h}/54);',
                          f'  picture{i}.position.set(({x}-960)/54, -185/54, 0);',
                          f'  stage.scene.add(picture{i});'))
        return '\n'.join([*setup, '  return () => {',
                          *(f'    stage.label({json.dumps(line)}, 108, {y}, {{size: {size}}});'
                            for line, size, y in labels), '  };', '};'])

    nodes = [f'<Txt text={{{json.dumps(line)}}} x={{-852}} y={{{y-540-size//3}}} offsetX={{-1}} '
             f'fontFamily="Inter" fontSize={{{size}}} fill="#f7f9ff" />' for line, size, y in labels]
    nodes.extend(f'<Img src={{asset({aid})}} width={{{w}}} height={{{h}}} x={{{x-960}}} y={{185}} />'
                 for aid, w, h, x in images)
    return '\n'.join([
        'import {makeScene2D, Txt' + (', Img' if images else '') + '} from "@motion-canvas/2d";',
        'import {waitFor} from "@motion-canvas/core";',
        *(['import {asset} from "@flip/assets";'] if images else []),
        'export default makeScene2D(function* (view) {', '  view.fill("#172334");', '  view.add(<>',
        *('    ' + node for node in nodes), '  </>);', f'  yield* waitFor({phase["duration"]});', '});',
    ])
