const escapePattern = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
export const mentionName = (value: string) => value.normalize("NFC").toLocaleLowerCase("vi");

export function characterMentions(value: string, names: string[]) {
  const alternatives = [...new Set(names.flatMap(name => [name.normalize("NFC"), name.normalize("NFD")]))]
    .filter(Boolean).sort((a, b) => b.length - a.length)
    .map(name => name.split(/[ \t]+/).map(escapePattern).join("[ \\t]+"));
  if (!alternatives.length) return [];
  const pattern = new RegExp(`(?<![\\p{L}\\p{M}\\p{N}_@])@(${alternatives.join("|")})(?![\\p{L}\\p{M}\\p{N}_-])`, "giu");
  return [...value.matchAll(pattern)];
}

export function mentionAt(value: string, start: number, end: number, names: string[]) {
  if (start !== end) return null;
  const match = /(?:^|[\s([{])@([\p{L}\p{M}\p{N}_-]*(?:[ \t]+[\p{L}\p{M}\p{N}_-]*)*)$/u.exec(value.slice(0, start));
  if (!match) return null;
  const query = mentionName(match[1]);
  // Once ordinary prose follows a completed name, close the suggestions.
  if (/[ \t]/.test(query) && !names.some(name => mentionName(name).startsWith(query))) return null;
  const from = start - match[1].length - 1;
  const suffix = /^[\p{L}\p{M}\p{N}_-]*/u.exec(value.slice(start))![0];
  const existing = characterMentions(value, names).find(item => item.index === from && item.index + item[0].length >= start);
  return { from, to: Math.max(start + suffix.length, existing ? existing.index + existing[0].length : start), query };
}
