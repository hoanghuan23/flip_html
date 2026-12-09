import { useId, useState } from "react";
import { BriefcaseMedical, Pencil, PersonStanding, Plus } from "lucide-react";
import s from "./Studio.module.css";
import k from "./CharacterKitPanel.module.css";

const filters = ["Tất cả", "Nhân vật", "Đồ vật"] as const;
// Illustrative UI content; these kits are not connected to project assets.
const sampleKits = [
  { name: "Bác sĩ", category: "Nhân vật", detail: "6 tư thế", preview: "doctor" },
  { name: "Bệnh nhân", category: "Nhân vật", detail: "4 tư thế", preview: "patients" },
  { name: "Dụng cụ y tế", category: "Đồ vật", detail: "12 món", preview: "medical" },
] as const;

export default function CharacterKitPanel() {
  const headingId = useId();
  const [filter, setFilter] = useState<(typeof filters)[number]>("Tất cả");
  const [kits, setKits] = useState(() => sampleKits.map(kit => ({ ...kit, name: String(kit.name) })));
  const [editingKit, setEditingKit] = useState<string>();
  function renameKit(id: string, value: string) {
    const name = value.trim();
    if (name) setKits(current => current.map(kit => kit.preview === id ? { ...kit, name } : kit));
    setEditingKit(undefined);
  }
  return (
    <section className={k.panel} aria-labelledby={headingId}>
      <div className={s.headingLeft}>
        <span className={s.stepNumber}>2b</span>
        <div>
          <h3 id={headingId}>Bộ kit nhân vật &amp; đồ vật</h3>
          <p>Tài sản dùng lại trong video, được vẽ theo phong cách bạn chọn ở trên.</p>
        </div>
      </div>
      <div className={k.filters} role="group" aria-label="Lọc bộ kit">
        {filters.map(item => (
          <button key={item} type="button" aria-pressed={filter === item}
            className={`${s.categoryButton} ${filter === item ? s.activeCategory : ""}`}
            onClick={() => setFilter(item)}>{item}</button>
        ))}
      </div>
      <div className={k.grid}>
        {kits.filter(kit => filter === "Tất cả" || kit.category === filter).map(kit => (
          <article key={kit.preview} className={k.card} aria-label={kit.name}>
            <div className={`${k.preview} ${k[kit.preview]}`} aria-hidden="true">
              {kit.preview === "medical" ? <BriefcaseMedical size={52} strokeWidth={1.6} /> : <>
                <PersonStanding size={64} strokeWidth={1.6} />
                {kit.preview === "patients" && <PersonStanding size={64} strokeWidth={1.6} />}
              </>}
            </div>
            <div className={k.nameRow}>
              {editingKit === kit.preview ? <input className={k.nameInput} autoFocus maxLength={80}
                aria-label={`Tên kit ${kit.name}`} defaultValue={kit.name}
                onFocus={event => event.currentTarget.select()}
                onBlur={event => renameKit(kit.preview, event.currentTarget.value)}
                onKeyDown={event => {
                  if (event.nativeEvent.isComposing) return;
                  if (event.key === "Enter" || event.key === "Escape") {
                    event.preventDefault();
                    if (event.key === "Escape") event.currentTarget.value = kit.name;
                    event.currentTarget.blur();
                  }
                }} /> : <>
                <h4>{kit.name}</h4>
                <button type="button" className={k.renameButton} aria-label={`Đổi tên kit ${kit.name}`}
                  title="Đổi tên kit" onClick={() => setEditingKit(kit.preview)}>
                  <Pencil size={13} strokeWidth={1.7} aria-hidden="true" />
                </button>
              </>}
            </div>
            <p>{kit.category} · {kit.detail}</p>
          </article>
        ))}
        <button type="button" className={k.createCard} disabled title="Tính năng tạo bộ kit sẽ được bổ sung sau">
          <Plus size={22} strokeWidth={1.7} aria-hidden="true" />
          <span>Tạo bộ kit mới</span>
          <p>Nhân vật hoặc đồ vật, tạo cùng AI</p>
        </button>
      </div>
    </section>
  );
}
