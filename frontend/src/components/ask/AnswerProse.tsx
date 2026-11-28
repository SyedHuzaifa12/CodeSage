"use client";

import { Check, Copy } from "lucide-react";
import { Fragment, useMemo, useRef, useState } from "react";
import { parseAnswer, type Inline } from "@/lib/answerFormat";
import type { Citation } from "@/lib/types/ai";
import { cn } from "@/lib/utils";

/**
 * Copy affordance scoped to a single fenced code block (ASKAI_RESPONSE_UX_AUDIT §7, rec. 1) — separate from
 * AskTurnView's whole-answer copy button so a reader can grab just the snippet they care about.
 */
function CodeCopyButton({ code }: { code: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard API unavailable (older browser, http) — silently no-op; the whole-answer copy button
      // in AskTurnView already has a document.execCommand fallback for that case.
    }
  };
  return (
    <button type="button" className="cs-code-copy" onClick={copy} aria-label={copied ? "Copied" : "Copy code"}>
      {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

/**
 * Renders an Ask answer with every cited file path / `symbol()` that
 * matches retrieved evidence as a button that opens that evidence.
 * Hover state is shared with the evidence rail so a claim and its source
 * light up together (the Evidence Trail made interactive).
 */
export function AnswerProse({
  text,
  evidence,
  hovered,
  onHover,
  onCite,
  muted,
}: {
  text: string;
  evidence: Citation[];
  hovered?: number | null;
  onHover?: (i: number | null) => void;
  onCite?: (i: number) => void;
  muted?: boolean;
}) {
  const blocks = useMemo(() => parseAnswer(text, evidence), [text, evidence]);
  const renderInline = (nodes: Inline[]) =>
    nodes.map((n, i) => {
      if (n.kind === "text") return <Fragment key={i}>{n.text}</Fragment>;
      if (n.kind === "strong") return <strong key={i}>{renderInline(n.children)}</strong>;
      if (n.kind === "lines") return <span key={i} className="cs-lines">{n.text}</span>;
      const cls = cn("cs-art", n.variant === "path" && "cs-art-path", n.variant === "sym" && "cs-art-sym");
      if (n.cite === null) return <span key={i} className={cls}>{n.text}</span>;
      const cite = n.cite;
      const ev = evidence[cite];
      return (
        <button
          key={i}
          type="button"
          className={cls}
          data-hl={hovered === cite}
          onMouseEnter={() => onHover?.(cite)}
          onMouseLeave={() => onHover?.(null)}
          onFocus={() => onHover?.(cite)}
          onBlur={() => onHover?.(null)}
          onClick={() => onCite?.(cite)}
          aria-label={`${n.text} — inspect evidence ${cite + 1}: ${ev.file_path}${ev.start_line ? ` lines ${ev.start_line}–${ev.end_line}` : ""}`}
        >
          {n.text}
        </button>
      );
    });

  return (
    <div className={cn("cs-prose", muted && "cs-prose-muted")}>
      {blocks.map((b, i) =>
        b.kind === "code" ? (
          <div key={i} className="cs-code">
            <div className="cs-code-bar">
              <span className="cs-code-lang">{b.lang || "code"}</span>
              <CodeCopyButton code={b.code} />
            </div>
            <pre>
              <code>{b.code}</code>
            </pre>
          </div>
        ) : b.kind === "p" ? (
          <p key={i}>{renderInline(b.inlines)}</p>
        ) : b.kind === "ul" ? (
          <ul key={i}>{b.items.map((it, j) => <li key={j}>{renderInline(it)}</li>)}</ul>
        ) : (
          <ol key={i}>{b.items.map((it, j) => <li key={j}>{renderInline(it)}</li>)}</ol>
        ),
      )}
    </div>
  );
}
