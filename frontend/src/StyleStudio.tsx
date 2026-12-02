import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { ArrowUp, ImagePlus, MessageCircle, Paperclip, RefreshCw, Save, Sparkles, X } from "lucide-react";
import { getStyle } from "./styleCatalog";
import s from "./Studio.module.css";

export interface DemoStyle {
  name: string;
  previewUrl: string;
  filter: string;
}

const palettes = [
  ["#eee9d8", "#b6ab91", "#706f61", "#a63f34", "#b7c5c2"],
  ["#f0e6d7", "#bcaa94", "#626f65", "#b27960", "#c1cbd0"],
  ["#f0e9de", "#b8b4a3", "#67675e", "#9c6254", "#b6c7ba"],
];
const filters = ["sepia(.4) saturate(.8)", "sepia(.2) saturate(.65)", "sepia(.55) saturate(.6)"];
const initialMessages = [
  { role: "assistant", text: "Xin chào! Bạn muốn tạo phong cách đồ họa như thế nào? Hãy mô tả ý tưởng hoặc gửi cho tôi một hình ảnh tham khảo." },
  { role: "user", text: "Tôi muốn phong cách Nhật Bản cổ, nét vẽ mảnh, màu kem, nhân vật nhỏ và chuyển động nhẹ nhàng." },
  { role: "assistant", text: "Tôi đã xây dựng bản nháp phong cách dựa trên mô tả của bạn. Bạn có thể xem trước và yêu cầu tôi thay đổi màu sắc, nhân vật hoặc bối cảnh." },
];

export default function StyleStudio({ initialStyle, onClose, onSave }: {
  initialStyle?: DemoStyle;
  onClose: () => void;
  onSave: (style: DemoStyle) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const conversation = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const nameId = useId();
  const [name, setName] = useState(initialStyle?.name ?? "Nhật Bản hoài cổ");
  const [previewUrl, setPreviewUrl] = useState(initialStyle?.previewUrl ?? getStyle("art-svg").previewUrl ?? "");
  const [variation, setVariation] = useState(Math.max(0, filters.indexOf(initialStyle?.filter ?? filters[0])));
  const [messages, setMessages] = useState(initialMessages);
  const [input, setInput] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => {
    const element = dialog.current!;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    element.showModal();
    return () => { element.close(); document.body.style.overflow = previousOverflow; };
  }, []);
  useEffect(() => {
    if (messages.length > initialMessages.length && conversation.current)
      conversation.current.scrollTop = conversation.current.scrollHeight;
  }, [messages]);

  function send(event: FormEvent) {
    event.preventDefault();
    if (!input.trim()) return;
    setMessages((previous) => [...previous,
      { role: "user", text: input.trim() },
      { role: "assistant", text: "Tôi đã cập nhật bản xem trước minh họa. Bạn có thể tiếp tục chỉnh sửa tên phong cách, bảng màu hoặc gửi thêm hình ảnh tham khảo." },
    ]);
    setVariation((previous) => (previous + 1) % palettes.length);
    setInput("");
    setNotice("");
  }

  return <dialog ref={dialog} className={s.styleStudioModal} aria-labelledby={titleId}
    onCancel={(event) => { event.preventDefault(); onClose(); }}
    onClick={(event) => {
      if (event.target !== event.currentTarget) return;
      const rect = event.currentTarget.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) onClose();
    }}>
    <header className={s.studioHeader}>
      <span className={s.studioMark}><Sparkles size={22} strokeWidth={1.6} /></span>
      <div><h2 id={titleId}>AI Style Studio</h2><p>Thiết kế phong cách đồ họa của riêng bạn</p></div>
      <button type="button" className={s.studioIconButton} aria-label="Đóng AI Style Studio" onClick={onClose}><X size={18} /></button>
    </header>
    <div className={s.studioColumns}>
      <section className={s.studioChat} aria-label="Trò chuyện với AI">
        <h3><MessageCircle size={16} strokeWidth={1.6} />Trò chuyện với AI</h3>
        <div ref={conversation} className={s.studioMessages} role="log" aria-live="polite" aria-label="Hội thoại thiết kế phong cách">
          {messages.map((message, index) => <p key={index}
            className={message.role === "user" ? s.studioUserMessage : s.studioAssistantMessage}>{message.text}</p>)}
        </div>
        {notice && <p className={s.studioNotice} role="status">{notice}</p>}
        <form className={s.studioComposer} onSubmit={send}>
          <textarea aria-label="Yêu cầu chỉnh sửa phong cách" placeholder="Nhập yêu cầu chỉnh sửa..."
            maxLength={2000} value={input} onChange={(event) => setInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); send(event); }
            }} />
          <div className={s.studioComposerTools}>
            <button type="button" className={s.studioIconButton} aria-label="Thêm hình ảnh tham khảo" onClick={() => fileInput.current?.click()}><ImagePlus size={17} /></button>
            <button type="button" className={s.studioIconButton} aria-label="Đính kèm hình ảnh" onClick={() => fileInput.current?.click()}><Paperclip size={16} /></button>
            <button type="submit" className={s.studioSend} aria-label="Gửi yêu cầu chỉnh sửa" disabled={!input.trim()}><ArrowUp size={18} /></button>
          </div>
          <input type="file" hidden accept="image/*" ref={fileInput} onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (!file) return;
            if (!file.type.startsWith("image/") || file.size > 8 * 1024 * 1024) {
              setNotice("Chọn hình ảnh có dung lượng tối đa 8 MB."); return;
            }
            const reader = new FileReader();
            reader.onload = () => {
              setPreviewUrl(String(reader.result));
              setMessages((previous) => [...previous, { role: "user", text: `Hình ảnh tham khảo: ${file.name}` }]);
              setNotice("Đã cập nhật hình ảnh xem trước.");
            };
            reader.onerror = () => setNotice("Không đọc được hình ảnh. Hãy chọn lại.");
            reader.readAsDataURL(file);
          }} />
        </form>
      </section>
      <section className={s.studioDesign} aria-label="Phong cách của bạn">
        <div className={s.studioDesignHeading}><h3>Phong cách của bạn</h3><span>Bản nháp</span></div>
        <label htmlFor={nameId}>Tên phong cách</label>
        <input id={nameId} className={s.studioName} maxLength={80} value={name} onChange={(event) => setName(event.target.value)} />
        <img className={s.studioPreviewImage} src={previewUrl} alt="Hình ảnh xem trước phong cách Nhật Bản hoài cổ" style={{ filter: filters[variation] }} />
        <div className={s.studioPreviewCaption}><span>Hình ảnh xem trước</span>
          <button type="button" onClick={() => setVariation((previous) => (previous + 1) % palettes.length)}><RefreshCw size={13} />Tạo lại</button>
        </div>
        <div className={s.studioPalette}>
          <h4>Bảng màu</h4>
          <div aria-label="Bảng màu phong cách">{palettes[variation].map((color) => <span key={color} style={{ backgroundColor: color }} title={color} aria-label={color} />)}</div>
        </div>
        <div className={s.studioTraits}>
          <h4>Đặc điểm phong cách</h4>
          <dl>{[["Nét vẽ", "Mảnh, tinh tế"], ["Bối cảnh", "Nhật Bản cổ"], ["Nhân vật", "Nhỏ, đơn giản"], ["Màu sắc", "Trầm, hoài cổ"], ["Chuyển động", "Nhẹ nhàng"]].map(([label, value]) =>
            <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        </div>
      </section>
    </div>
    <footer className={s.studioFooter}>
      <div><button type="button" className={s.studioCancel} onClick={onClose}>Hủy</button>
        <button type="button" className={s.studioSave} disabled={!name.trim()}
          onClick={() => onSave({ name: name.trim(), previewUrl, filter: filters[variation] })}><Save size={15} />Lưu phong cách</button></div>
    </footer>
  </dialog>;
}
