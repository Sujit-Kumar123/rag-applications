"use client";

import { Check, Loader2, RotateCcw } from "lucide-react";

import type { StageEvent } from "@/lib/types";
import { cn, humanize } from "@/lib/utils";

const PIPELINE = ["analyzing", "retrieving", "reranking", "validating", "generating", "verifying", "finalizing"] as const;

const LABELS: Record<string, string> = {
  analyzing: "Analyzing question",
  retrieving: "Retrieving passages",
  reranking: "Reranking evidence",
  validating: "Validating context",
  generating: "Drafting answer",
  verifying: "Verifying claims",
  regenerating: "Regenerating answer",
  finalizing: "Finalizing",
};

export function StageProgress({ stages, done }: { stages: StageEvent[]; done: boolean }) {
  const current = stages[stages.length - 1];
  const seen = new Set(stages.map((s) => s.stage));
  const regenerations = stages.filter((s) => s.stage === "regenerating").length;
  const currentIdx = current ? PIPELINE.indexOf(current.stage as (typeof PIPELINE)[number]) : -1;

  return (
    <div className="space-y-2" aria-live="polite">
      <ol className="flex flex-wrap items-center gap-1.5" aria-label="Pipeline progress">
        {PIPELINE.map((stage, i) => {
          const isCurrent = !done && current?.stage === stage;
          const isDone = done || (seen.has(stage) && !isCurrent) || (currentIdx > i && currentIdx !== -1);
          return (
            <li
              key={stage}
              className={cn(
                "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[0.7rem] transition-colors",
                isCurrent && "border-primary bg-primary/10 text-primary font-medium",
                isDone && !isCurrent && "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
                !isCurrent && !isDone && "text-muted-foreground",
              )}
            >
              {isCurrent ? <Loader2 className="size-3 animate-spin" /> : isDone ? <Check className="size-3" /> : null}
              {humanize(stage)}
            </li>
          );
        })}
        {regenerations > 0 && (
          <li className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[0.7rem] text-amber-700 dark:text-amber-300">
            <RotateCcw className="size-3" /> Regenerated ×{regenerations}
          </li>
        )}
      </ol>
      {!done && current && (
        <p className="text-muted-foreground text-xs">
          {LABELS[current.stage] ?? humanize(current.stage)}
          {current.message ? ` — ${current.message}` : "…"}
        </p>
      )}
    </div>
  );
}
