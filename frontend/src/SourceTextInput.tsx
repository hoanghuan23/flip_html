import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { numberReferenceImages, type ReferenceImage } from "./referenceImages";
import { api } from "./services";
import s from "./Studio.module.css";

type Character = { id: string; name: string };
type Suggestion = { id: string; name: string; kind: "character" | "image"; imageUrl?: string };

function mentionAt(value: string, start: number, end: number) {
  if (start !== end) return null;
  const match = /(?:^|[\s([{])@([\p{L}\p{N}_-]*)$/u.exec(value.slice(0, start));
  if (!match) return null;
  const from = start - match[1].length - 1;
  const suffix = /^[\p{L}\p{N}_-]*/u.exec(value.slice(start))![0];
  return { from, to: start + suffix.length, query: match[1].toLowerCase() };
}

export default function SourceTextInput({ value, images, styleId, disabled, onChange }: {
  value: string;
  images: ReferenceImage[];
  styleId: string;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const highlights = useRef<HTMLDivElement>(null);
  const option = useRef<HTMLButtonElement>(null);
  const pendingCaret = useRef<number | null>(null);
  const [selection, setSelection] = useState({ start: 0, end: 0 });
  const [focused, setFocused] = useState(false);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const [reload, setReload] = useState(0);
  const [characterResult, setCharacterResult] = useState<{
    styleId: string; characters: Character[]; loading?: boolean; error?: string;
  }>();
  const characters = characterResult?.styleId === styleId ? characterResult.characters : [];
  const loading = !!styleId && (characterResult?.styleId !== styleId || !!characterResult.loading);
  const error = characterResult?.styleId === styleId ? characterResult.error : undefined;
  const mention = mentionAt(value, selection.start, selection.end);
  const context = `${selection.start}:${selection.end}:${value}`;
  const suggestions: Suggestion[] = [
    ...characters.map((character) => ({ id: `character-${character.id}`, name: character.name, kind: "character" as const })),
    ...numberReferenceImages(images).map((image) => ({ id: `image-${image.id}`, name: image.name, kind: "image" as const, imageUrl: image.dataUrl })),
  ];
  const open = focused && !disabled && !!mention && dismissed !== context;
  const matches = mention ? suggestions.filter((item) => item.name.toLocaleLowerCase("vi").startsWith(mention.query)) : [];
  const selected = Math.min(active, Math.max(0, matches.length - 1));
  const mentionLabel = ["nhân vật", images.length && "ảnh tham khảo"].filter(Boolean).join(" hoặc ");
  const characterNames = new Set(characters.map(character => character.name.toLocaleLowerCase("vi")));
  const highlightedText: ReactNode[] = [];
  let highlightedUntil = 0;
  for (const match of value.matchAll(/(?<![\p{L}\p{M}\p{N}_@])@([\p{L}\p{M}\p{N}_-]+)/gu)) {
    if (!characterNames.has(match[1].toLocaleLowerCase("vi"))) continue;
    highlightedText.push(value.slice(highlightedUntil, match.index),
      <span key={match.index} className={s.sourceCharacterMention}>{match[0]}</span>);
    highlightedUntil = match.index + match[0].length;
  }
  highlightedText.push(value.slice(highlightedUntil), "\u200b");

  function syncHighlights() {
    if (!input.current || !highlights.current) return;
    highlights.current.style.width = `${input.current.clientWidth}px`;
    highlights.current.style.height = `${input.current.clientHeight}px`;
    highlights.current.scrollTop = input.current.scrollTop;
    highlights.current.scrollLeft = input.current.scrollLeft;
  }

  useLayoutEffect(() => { syncHighlights(); });
  useEffect(() => {
    if (!input.current) return;
    const observer = new ResizeObserver(syncHighlights);
    observer.observe(input.current);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!styleId) return;
    let current = true;
    setCharacterResult(previous => ({
      styleId, characters: previous?.styleId === styleId ? previous.characters : [], loading: true,
    }));
    api<{ characters: Character[] }>(`/api/styles/${encodeURIComponent(styleId)}/characters`)
      .then(({ characters }) => {
        if (!Array.isArray(characters)) throw new Error("Máy chủ trả về danh sách nhân vật không hợp lệ.");
        if (current) setCharacterResult({ styleId, characters });
      })
      .catch((error: unknown) => {
        if (current) setCharacterResult({ styleId, characters: [],
          error: error instanceof Error ? error.message : "Hãy thử lại." });
      });
    return () => { current = false; };
  }, [styleId, focused, reload]);

  useLayoutEffect(() => {
    if (pendingCaret.current === null || !input.current) return;
    const caret = pendingCaret.current;
    pendingCaret.current = null;
    input.current.focus();
    input.current.setSelectionRange(caret, caret);
    setSelection({ start: caret, end: caret });
  });

  useLayoutEffect(() => {
    if (open) option.current?.scrollIntoView({ block: "nearest" });
  }, [open, selected]);

  function select(item: Suggestion) {
    if (!mention) return;
    const after = value.slice(mention.to);
    const text = `@${item.name}${!after ? " " : ""}`;
    pendingCaret.current = mention.from + text.length;
    setDismissed(context);
    onChange(value.slice(0, mention.from) + text + after);
  }

  return <div className={s.sourceEditor}>
    <div ref={highlights} className={s.sourceHighlights} aria-hidden="true">{highlightedText}</div>
    <textarea
      ref={input}
      id="source-text"
      disabled={disabled}
      value={value}
      onScroll={syncHighlights}
      aria-describedby="source-mention-help"
      aria-autocomplete="list"
      aria-controls={open ? "source-mention-options" : undefined}
      aria-activedescendant={open && matches.length ? `source-mention-option-${matches[selected].id}` : undefined}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      onSelect={(event) => {
        const { selectionStart: start, selectionEnd: end } = event.currentTarget;
        setSelection({ start, end });
      }}
      onChange={(event) => {
        const { value: next, selectionStart: start, selectionEnd: end } = event.currentTarget;
        setSelection({ start, end });
        setActive(0);
        setDismissed(null);
        onChange(next);
      }}
      onKeyDown={(event) => {
        if (!open || event.nativeEvent.isComposing) return;
        if (event.key === "Escape") {
          event.preventDefault();
          setDismissed(context);
        } else if (matches.length && ["ArrowDown", "ArrowUp"].includes(event.key)) {
          event.preventDefault();
          setActive((selected + (event.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length);
        } else if (matches.length && ["Enter", "Tab"].includes(event.key)) {
          event.preventDefault();
          select(matches[selected]);
        }
      }}
      placeholder={'Mưa đá hình thành như thế nào?\n\nHoặc nhập kịch bản chi tiết:\nPhase 1: Giới thiệu\nHoạt ảnh: Bối cảnh, đối tượng và chuyển động…\nAudio: Lời đọc nguyên văn cho phase này.'}
    />
    <small id="source-mention-help" className={s.imageMentionHelp}>Gõ @ để chọn {mentionLabel} trong phong cách đang chọn.</small>
    {open && <div className={s.imageMentionPopover}>
      <div className={s.imageMentionHeading}>Chọn {mentionLabel}</div>
      <div id="source-mention-options" role="listbox" aria-label={mentionLabel} className={s.imageMentionOptions}>
        {matches.map((item, index) => <button
          ref={index === selected ? option : undefined}
          key={item.id}
          id={`source-mention-option-${item.id}`}
          type="button"
          role="option"
          aria-selected={index === selected}
          tabIndex={-1}
          className={s.imageMentionOption}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => select(item)}
        >
          {item.imageUrl ? <img src={item.imageUrl} alt="" /> : <span className={s.characterMentionIcon}>@</span>}
          <span>{item.name}</span>
          <small className={s.mentionKind}>{item.kind === "character" ? "Nhân vật" : "Ảnh"}</small>
        </button>)}
      </div>
      {loading && <p className={s.imageMentionEmpty} role="status">Đang tải nhân vật…</p>}
      {error && <div className={s.imageMentionEmpty} role="status">
        Không tải được danh sách nhân vật. {error}{" "}
        <button type="button" onMouseDown={event => event.preventDefault()} onClick={() => setReload(value => value + 1)}>Thử lại</button>
      </div>}
      {!loading && !error && !matches.length && <p className={s.imageMentionEmpty} role="status">
        {suggestions.length ? "Không tìm thấy mục phù hợp." : "Chưa có nhân vật trong phong cách này. Hãy tạo nhân vật trong “Kit do AI tạo” hoặc chọn phong cách có nhân vật."}
      </p>}
      {!!matches.length && <small className={s.imageMentionHelp}>↑ ↓ để chọn · Enter để chèn · Esc để đóng</small>}
    </div>}
  </div>;
}
