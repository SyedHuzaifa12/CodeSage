import { describe, expect, it } from "vitest";
import { parseAnswer, plainText } from "@/lib/answerFormat";
import type { Citation } from "@/lib/types/ai";

const evidence: Citation[] = [
  { file_path: "app/auth/routes.py", symbol_name: "login", symbol_type: "function", start_line: 10, end_line: 30, retrieval_score: 0.8, retrieval_sources: ["semantic"] },
];

describe("parseAnswer", () => {
  it("links only artifacts that match cited evidence", () => {
    const [block] = parseAnswer("See `app/auth/routes.py` and `other.py`, then login() on lines 10-30.", evidence);
    expect(block.kind).toBe("p");
    const arts = block.kind === "p" ? block.inlines.filter((i) => i.kind === "art") : [];
    expect(arts).toEqual([
      { kind: "art", text: "app/auth/routes.py", variant: "path", cite: 0 },
      { kind: "art", text: "other.py", variant: "path", cite: null },
      { kind: "art", text: "login()", variant: "sym", cite: 0 },
    ]);
    expect(block.kind === "p" && block.inlines.some((i) => i.kind === "lines")).toBe(true);
  });

  it("builds paragraphs and lists", () => {
    const blocks = parseAnswer("# Title\nIntro\n\n- one\n- two\n1. first", []);
    expect(blocks.map((b) => b.kind)).toEqual(["p", "ul", "ol"]);
    expect(blocks[0].kind === "p" && blocks[0].inlines[0].kind).toBe("strong");
  });

  it("strips markdown for the progressive reveal", () => {
    expect(plainText("## H\n**bold** `code`")).toBe("H\nbold code");
  });
});

describe("normalizeAnswer", () => {
  it("fixes LLM typography without changing content", async () => {
    const { normalizeAnswer } = await import("@/lib/answerFormat");
    expect(normalizeAnswer("See【 README.md, lines\u202f115\u2011122】.")).toBe("See (README.md, lines 115-122).");
  });
});

describe("parseAnswer - fenced code blocks (ASKAI_RESPONSE_UX_AUDIT S2)", () => {
  it("keeps a fenced code block as its own block, verbatim, instead of smushing it into a paragraph", () => {
    const text = [
      "Before the call:",
      "",
      "```python",
      "if not is_valid:",
      "    return f\"error: {error}\"",
      "```",
      "",
      "After the call.",
    ].join("\n");
    const blocks = parseAnswer(text, []);
    expect(blocks.map((b) => b.kind)).toEqual(["p", "code", "p"]);
    const code = blocks[1];
    expect(code.kind === "code" && code.lang).toBe("python");
    expect(code.kind === "code" && code.code).toBe("if not is_valid:\n    return f\"error: {error}\"");
  });

  it("preserves indentation and does not route code lines through citation linking", () => {
    const [code] = parseAnswer("```\nline one\n    line two\n```", evidence);
    expect(code.kind === "code" && code.code).toBe("line one\n    line two");
  });

  it("supports no language tag", () => {
    const [, code] = parseAnswer("text\n\n```\nraw\n```", []);
    expect(code.kind === "code" && code.lang).toBe("");
  });

  it("still renders an unterminated fence (e.g. a truncated/streaming answer) rather than dropping it", () => {
    const blocks = parseAnswer("```python\nx = 1", []);
    expect(blocks.map((b) => b.kind)).toEqual(["code"]);
    expect(blocks[0].kind === "code" && blocks[0].code).toBe("x = 1");
  });
});

describe("plainText - fenced code blocks", () => {
  it("strips fence markers but keeps the code content and newlines", () => {
    const out = plainText("See:\n\n```python\nif x:\n    y()\n```\n\nDone.");
    expect(out).toBe("See:\n\nif x:\n    y()\n\nDone.");
  });
});
