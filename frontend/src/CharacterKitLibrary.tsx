import { useId, useState, type ReactNode } from 'react';
import { ChevronDown, ChevronUp, Search } from 'lucide-react';
import type { KitImage } from './characterKitApi';
import k from './CharacterKitPanel.module.css';
import s from './CharacterKitLibrary.module.css';

// Frame poses before applying search filters so the same pose never changes size.
export function framePoses(outputs: KitImage[]) {
  const sizes = new Map<string, [number, number]>();
  for (const {framing: f, format, animation} of outputs) {
    if (!f || format !== 'png' || animation) continue;
    const key = f.width + 'x' + f.height;
    const [w, h] = sizes.get(key) ?? [0, 0];
    sizes.set(key, [Math.max(w, f.bounds[2]), Math.max(h, f.bounds[3])]);
  }
  return outputs.map(output => {
    const f = output.framing;
    if (!f || output.format !== 'png' || output.animation) return output;
    const [x, y, w, h] = f.bounds;
    const [width, height] = sizes.get(f.width + 'x' + f.height)!;
    const bounds: typeof f.bounds = [x + (w - width) / 2, y + h - height, width, height];
    return {...output, framing: {...f, bounds}};
  });
}

const searchable = (value: string) => value.toLocaleLowerCase('vi').normalize('NFD')
  .replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd');
const types = [{ id: 'all', name: 'Tất cả' }, { id: 'pose', name: 'Tư thế PNG' },
  { id: 'motion', name: 'Chuyển động' }] as const;

export default function CharacterKitLibrary({ characters, loading, failed, renderCard }: {
  characters: KitImage[]; loading: boolean; failed: boolean; renderCard: (kit: KitImage) => ReactNode;
}) {
  const contentId = useId();
  const [collapsed, setCollapsed] = useState(true);
  const [query, setQuery] = useState('');
  const [character, setCharacter] = useState('all');
  const [type, setType] = useState<(typeof types)[number]['id']>('all');
  const groups = characters.map(kit => ({ kit, outputs: framePoses(kit.outputs ?? [kit]) }))
    .filter(group => group.outputs.length);
  const count = groups.reduce((total, group) => total + group.outputs.length, 0);
  const selected = groups.some(group => group.kit.id === character) ? character : 'all';
  const terms = searchable(query).trim().split(/\s+/).filter(Boolean);
  const visible = groups.filter(group => selected === 'all' || group.kit.id === selected)
    .map(group => ({ ...group, outputs: group.outputs.filter(output =>
      (type === 'all' || (output.animation ? 'motion' : 'pose') === type)
      && terms.every(term => searchable(`${group.kit.name} ${output.name}`).includes(term))) }))
    .filter(group => group.outputs.length);

  return <section className={s.library} aria-label="Thư viện kit nhân vật">
    <div className={s.heading}>
      <h4>Thư viện kit nhân vật</h4>
      <div className={s.headingActions}>
        <span>{count} kit</span>
        <button type="button" className={s.collapseButton} aria-expanded={!collapsed} aria-controls={contentId}
          aria-label={collapsed ? 'Mở rộng thư viện kit' : 'Thu gọn thư viện kit'}
          title={collapsed ? 'Mở rộng thư viện kit' : 'Thu gọn thư viện kit'}
          onClick={() => setCollapsed(value => !value)}>
          {collapsed ? <ChevronDown size={16} aria-hidden="true" /> : <ChevronUp size={16} aria-hidden="true" />}
        </button>
      </div>
    </div>
    <div id={contentId} className={s.content} hidden={collapsed}>
    <label className={s.search}>
      <Search size={17} aria-hidden="true" />
      <input type="search" aria-label="Tìm kit nhân vật" placeholder="Tìm tên kit, hành động, cảm xúc…"
        value={query} onChange={event => setQuery(event.target.value)} />
    </label>
    <div className={s.characters} role="group" aria-label="Lọc theo nhân vật">
      <button type="button" aria-pressed={selected === 'all'} onClick={() => setCharacter('all')}>Tất cả ({count})</button>
      {groups.map(group => <button key={group.kit.id} type="button" aria-pressed={selected === group.kit.id}
        onClick={() => setCharacter(group.kit.id)}>{group.kit.name} ({group.outputs.length})</button>)}
    </div>
    <div className={s.types} role="group" aria-label="Lọc loại kit">
      {types.map(item => <button key={item.id} type="button" aria-pressed={type === item.id}
        onClick={() => setType(item.id)}>{item.name}</button>)}
    </div>
    {visible.map(group => <section key={group.kit.id} className={s.character} data-character-id={group.kit.id}
      aria-label={`Kit nhân vật ${group.kit.name}`}>
      <div className={s.characterHeading}>
        <img src={(group.outputs.find(output => !output.animation) || group.outputs[0]).imageUrl}
          alt="" aria-hidden="true" loading="lazy" />
        <div><h5>{group.kit.name}</h5><p>{group.outputs.length} kit</p></div>
      </div>
      {types.filter(item => item.id !== 'all').map(item => {
        const outputs = group.outputs.filter(output => (output.animation ? 'motion' : 'pose') === item.id);
        return outputs.length > 0 && <section key={item.id} className={s.outputType} data-kit-type={item.id}
          aria-label={`${item.name} của ${group.kit.name}`}>
          <h6>{item.name} <span>{outputs.length}</span></h6>
          <div className={k.grid}>{outputs.map(renderCard)}</div>
        </section>;
      })}
    </section>)}
    {!loading && !failed && !count && <p className={s.empty}>Chưa có ảnh trong thư viện kit. Tải ảnh nhân vật lên để bắt đầu.</p>}
    {!loading && !failed && count > 0 && !visible.length && <div className={s.empty}>
      <p>Không có kit phù hợp với bộ lọc.</p>
      <button type="button" onClick={() => { setQuery(''); setCharacter('all'); setType('all'); }}>Xóa bộ lọc</button>
    </div>}
    </div>
  </section>;
}
