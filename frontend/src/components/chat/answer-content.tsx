"use client";

import * as React from "react";

import { useSourceViewer } from "@/components/chat/source-viewer";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Citation } from "@/lib/types";
import { cn } from "@/lib/utils";

// Matches [S1], [S1, S2], [S1; S3] and similar citation markers.
const CITATION_RE = /\[((?:S\d+)(?:\s*[,;]\s*S\d+)*)\]/g;
const INLINE_RE = /(\*\*[^*]+\*\*|`[^`]+`)/g;

function CitationChip({ sourceId, citation }: { sourceId: string; citation: Citation | undefined }) {
  const { openSource } = useSourceViewer();
  const chip = (
    <button
      type="button"
      disabled={!citation}
      onClick={() => citation && openSource(citation)}
      aria-label={citation ? `Source ${sourceId}: ${citation.filename}${citation.page_number ? `, page ${citation.page_number}` : ""}` : `Source ${sourceId} (unavailable)`}
      className={cn(
        "mx-0.5 inline-flex h-5 items-center rounded-md border px-1.5 align-baseline text-[0.7rem] font-semibold transition-colors",
        citation
          ? "border-primary/30 bg-primary/10 text-primary hover:bg-primary/20 focus-visible:ring-ring/50 cursor-pointer focus-visible:ring-2 focus-visible:outline-none"
          : "text-muted-foreground border-dashed line-through",
      )}
    >
      {sourceId}
    </button>
  );
  if (!citation) return chip;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{chip}</TooltipTrigger>
      <TooltipContent>
        {citation.filename}
        {citation.page_number ? ` · p. ${citation.page_number}` : ""}
      </TooltipContent>
    </Tooltip>
  );
}

function renderInline(text: string, citations: Map<string, Citation>, keyPrefix: string): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  let last = 0;
  let i = 0;
  for (const m of text.matchAll(CITATION_RE)) {
    const idx = m.index ?? 0;
    if (idx > last) out.push(...renderFormatting(text.slice(last, idx), `${keyPrefix}-t${i}`));
    const ids = m[1].split(/\s*[,;]\s*/);
    ids.forEach((id, j) => {
      out.push(<CitationChip key={`${keyPrefix}-c${i}-${j}`} sourceId={id} citation={citations.get(id)} />);
    });
    last = idx + m[0].length;
    i++;
  }
  if (last < text.length) out.push(...renderFormatting(text.slice(last), `${keyPrefix}-tend`));
  return out;
}

function renderFormatting(text: string, keyPrefix: string): React.ReactNode[] {
  return text.split(INLINE_RE).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={`${keyPrefix}-${i}`}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={`${keyPrefix}-${i}`} className="bg-muted rounded px-1 py-0.5 font-mono text-[0.85em]">
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={`${keyPrefix}-${i}`}>{part}</React.Fragment>;
  });
}

type Block =
  | { type: "p"; text: string }
  | { type: "h"; text: string }
  | { type: "ul"; items: string[] }
  | { type: "ol"; items: string[] };

function parseBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let para: string[] = [];
  const flush = () => {
    if (para.length) blocks.push({ type: "p", text: para.join(" ") });
    para = [];
  };
  for (const raw of lines) {
    const line = raw.trimEnd();
    const ul = /^\s*[-*•]\s+(.*)$/.exec(line);
    const ol = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    const h = /^\s*#{1,6}\s+(.*)$/.exec(line);
    if (!line.trim()) {
      flush();
    } else if (h) {
      flush();
      blocks.push({ type: "h", text: h[1] });
    } else if (ul || ol) {
      flush();
      const type = ul ? "ul" : "ol";
      const item = ul ? ul[1] : ol ? ol[1] : "";
      const prev = blocks[blocks.length - 1];
      if (prev && prev.type === type) prev.items.push(item);
      else blocks.push({ type, items: [item] });
    } else {
      para.push(line.trim());
    }
  }
  flush();
  return blocks;
}

export function AnswerContent({
  text,
  citations,
  streaming = false,
}: {
  text: string;
  citations: Citation[];
  streaming?: boolean;
}) {
  const map = React.useMemo(() => new Map(citations.map((c) => [c.source_id, c])), [citations]);
  const blocks = React.useMemo(() => parseBlocks(text), [text]);

  return (
    <div className="space-y-3 text-sm leading-relaxed">
      {blocks.map((b, i) => {
        const key = `b${i}`;
        switch (b.type) {
          case "h":
            return (
              <p key={key} className="font-semibold">
                {renderInline(b.text, map, key)}
              </p>
            );
          case "ul":
            return (
              <ul key={key} className="list-disc space-y-1 pl-5">
                {b.items.map((it, j) => (
                  <li key={`${key}-${j}`}>{renderInline(it, map, `${key}-${j}`)}</li>
                ))}
              </ul>
            );
          case "ol":
            return (
              <ol key={key} className="list-decimal space-y-1 pl-5">
                {b.items.map((it, j) => (
                  <li key={`${key}-${j}`}>{renderInline(it, map, `${key}-${j}`)}</li>
                ))}
              </ol>
            );
          default:
            return <p key={key}>{renderInline(b.text, map, key)}</p>;
        }
      })}
      {streaming && <span className="bg-primary inline-block h-4 w-1.5 animate-pulse align-text-bottom" aria-hidden />}
    </div>
  );
}
