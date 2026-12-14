import { describe, expect, it } from "vitest";
import { characterMentions, mentionAt } from "./sourceMentions";

const names = ["xeko", "gấu", "gấu nâu", "image_1"];

describe("source character mentions", () => {
  it("highlights full Vietnamese names and prefers the longest library name", () => {
    const text = "@xeko chạy, @GẤU NÂU đuổi theo; (@gấu).";
    expect(characterMentions(text, names).map(match => match[0]))
      .toEqual(["@xeko", "@GẤU NÂU", "@gấu"]);
    expect(characterMentions("@gấux mail@xeko @@xeko @xeko-extra", names)).toEqual([]);
    expect(characterMentions(text, [])).toEqual([]);
  });

  it("recognizes decomposed Vietnamese input without changing highlight offsets", () => {
    const name = "gấu nâu".normalize("NFD");
    const text = `chú @${name} chạy`;
    const [match] = characterMentions(text, names);
    expect(match.index).toBe(4);
    expect(match[0]).toBe(`@${name}`);
    const query = `@${name.slice(0, -1)}`;
    expect(mentionAt(query, query.length, query.length, names)?.query).toBe("gấu nâ");
  });

  it("keeps suggestions open while typing a multiword name and closes for prose", () => {
    for (const query of ["@", "@gấu ", "@gấu n", "@gấu nâu"]) {
      expect(mentionAt(query, query.length, query.length, names)).not.toBeNull();
    }
    const prose = "@gấu nâu đuổi theo";
    expect(mentionAt(prose, prose.length, prose.length, names)).toBeNull();
    expect(mentionAt("@xeko", 2, 4, names)).toBeNull();
    expect(mentionAt("@image_", 7, 7, names)?.query).toBe("image_");
  });

  it("replaces the full existing name when selecting inside a multiword mention", () => {
    const text = "chú @gấu nâu chạy";
    const mention = mentionAt(text, 7, 7, names)!;
    expect(text.slice(mention.from, mention.to)).toBe("@gấu nâu");
    expect(text.slice(0, mention.from) + "@xeko" + text.slice(mention.to)).toBe("chú @xeko chạy");
  });

  it("escapes punctuation in names instead of treating it as a pattern", () => {
    expect(characterMentions("@gấu (nâu) chạy", ["gấu (nâu)"]).map(match => match[0]))
      .toEqual(["@gấu (nâu)"]);
  });
});
