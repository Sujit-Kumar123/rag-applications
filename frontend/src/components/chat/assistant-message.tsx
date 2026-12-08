"use client";

import * as React from "react";
import {
  AlertTriangle,
  BookOpen,
  ChevronDown,
  CircleHelp,
  Database,
  FileText,
  GitCompareArrows,
  ListChecks,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Timer,
  XCircle,
  Zap,
} from "lucide-react";

import { AnswerContent } from "@/components/chat/answer-content";
import { FeedbackControls } from "@/components/chat/feedback-controls";
import { useSourceViewer } from "@/components/chat/source-viewer";
import {
  ClaimStatusBadge,
  ConfidenceBadge,
  VerificationBadge,
  faithfulnessColor,
} from "@/components/chat/verification-badge";
import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Progress } from "@/components/ui/progress";
import type { RAGResponse, VerifiedClaim } from "@/lib/types";
import { cn, formatMs, formatPercent, humanize } from "@/lib/utils";

function Panel({
  icon: Icon,
  title,
  count,
  defaultOpen = false,
  tone = "default",
  children,
}: {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  count?: number;
  defaultOpen?: boolean;
  tone?: "default" | "warning" | "danger";
  children: React.ReactNode;
}) {
  return (
    <Collapsible defaultOpen={defaultOpen} className="group/panel rounded-lg border">
      <CollapsibleTrigger
        className={cn(
          "hover:bg-muted/50 focus-visible:ring-ring/50 flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm font-medium focus-visible:ring-2 focus-visible:outline-none",
          tone === "warning" && "text-amber-700 dark:text-amber-300",
          tone === "danger" && "text-orange-700 dark:text-orange-300",
        )}
      >
        <Icon className="size-4 shrink-0" />
        <span>{title}</span>
        {count !== undefined && (
          <Badge variant="muted" className="ml-1">
            {count}
          </Badge>
        )}
        <ChevronDown className="text-muted-foreground ml-auto size-4 transition-transform group-data-[state=open]/panel:rotate-180" />
      </CollapsibleTrigger>
      <CollapsibleContent className="border-t px-3 py-3">{children}</CollapsibleContent>
    </Collapsible>
  );
}

function ClaimItem({ claim }: { claim: VerifiedClaim }) {
  const { openSource } = useSourceViewer();
  return (
    <li className="space-y-2 rounded-md border p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="min-w-0 flex-1 text-sm">{claim.claim}</p>
        <div className="flex items-center gap-1">
          <ClaimStatusBadge status={claim.status} />
          {!claim.citation_valid && (
            <Badge variant="danger" title="The answer cited a source that does not support this claim">
              Invalid citation
            </Badge>
          )}
        </div>
      </div>
      {claim.reasoning && <p className="text-muted-foreground text-xs">{claim.reasoning}</p>}
      {claim.evidence.length > 0 && (
        <ul className="space-y-2">
          {claim.evidence.map((ev, i) => (
            <li key={`${ev.chunk_id}-${i}`} className="bg-muted/40 rounded-md p-2 text-xs">
              <blockquote
                className={cn(
                  "border-l-2 pl-2 italic",
                  ev.relation === "contradicts" ? "border-red-500" : "border-emerald-500",
                )}
              >
                “{ev.evidence}”
              </blockquote>
              <div className="text-muted-foreground mt-1.5 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() =>
                    openSource({
                      source_id: ev.source_id,
                      document_id: ev.document_id,
                      chunk_id: ev.chunk_id,
                      filename: ev.filename,
                      page_number: ev.page_number,
                      snippet: ev.evidence,
                    })
                  }
                  className="text-primary inline-flex items-center gap-1 font-medium hover:underline"
                >
                  <FileText className="size-3" />
                  {ev.source_id} · {ev.filename}
                  {ev.page_number ? `, p. ${ev.page_number}` : ""}
                </button>
                <span className="capitalize">{humanize(ev.relation)}</span>
                {ev.quote_verified ? (
                  <span className="inline-flex items-center gap-0.5 text-emerald-600 dark:text-emerald-400">
                    <ShieldCheck className="size-3" /> quote verified
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-0.5 text-amber-600 dark:text-amber-400">
                    <ShieldAlert className="size-3" /> quote not found verbatim
                  </span>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {claim.evidence.length === 0 && claim.cited_sources.length > 0 && (
        <p className="text-muted-foreground text-xs">Cited: {claim.cited_sources.join(", ")}</p>
      )}
    </li>
  );
}

export function AssistantMessageBody({
  response,
  messageId,
}: {
  response: RAGResponse;
  messageId: string | null;
}) {
  const { openSource } = useSourceViewer();
  const r = response;
  const faith = Math.max(0, Math.min(1, r.faithfulness_score ?? 0));
  const supported = r.claims.filter((c) => c.status === "supported").length;
  const totalMs = r.timings_ms.total ?? Object.values(r.timings_ms).reduce((a, b) => a + b, 0);
  const abstained = r.verification_status === "insufficient_evidence" || r.verification_status === "rejected";

  return (
    <div className="space-y-3">
      {/* Verification summary */}
      <div className="flex flex-wrap items-center gap-2">
        <VerificationBadge status={r.verification_status} />
        <ConfidenceBadge level={r.confidence} />
        <div className="flex items-center gap-2" title="Share of the answer supported by retrieved evidence">
          <span className="text-muted-foreground text-xs">Faithfulness</span>
          <Progress
            value={faith * 100}
            className="h-1.5 w-20"
            indicatorClassName={faithfulnessColor(faith)}
            aria-label={`Faithfulness ${formatPercent(faith)}`}
          />
          <span className="text-xs font-medium tabular-nums">{formatPercent(faith)}</span>
        </div>
        {r.cached && (
          <Badge variant="outline" title="Served from the semantic cache">
            <Zap /> Cached
          </Badge>
        )}
      </div>

      {r.needs_human_review && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm text-amber-800 dark:text-amber-200"
        >
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">Flagged for human review</p>
            <p className="text-xs opacity-90">
              The verifier could not fully ground this answer. Treat it with caution until a reviewer confirms it.
            </p>
          </div>
        </div>
      )}

      {r.verification_status === "rejected" && (
        <div className="flex items-start gap-2 rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-800 dark:text-red-200">
          <XCircle className="mt-0.5 size-4 shrink-0" />
          <p>The generated answer failed verification and was withheld or replaced.</p>
        </div>
      )}

      <div className={cn(abstained && "text-muted-foreground")}>
        <AnswerContent text={r.answer} citations={r.citations} />
      </div>

      {r.clarification_question && (
        <div className="border-primary/30 bg-primary/5 flex items-start gap-2 rounded-lg border p-3 text-sm">
          <CircleHelp className="text-primary mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">Clarification needed</p>
            <p>{r.clarification_question}</p>
          </div>
        </div>
      )}

      {r.missing_information.length > 0 && (
        <div className="bg-muted/40 rounded-lg border p-3 text-sm">
          <p className="mb-1 font-medium">Missing information</p>
          <ul className="text-muted-foreground list-disc space-y-0.5 pl-5">
            {r.missing_information.map((m, i) => (
              <li key={i}>{m}</li>
            ))}
          </ul>
        </div>
      )}

      {r.conflicts.length > 0 && (
        <Panel icon={GitCompareArrows} title="Conflicting sources" count={r.conflicts.length} defaultOpen tone="danger">
          <ul className="space-y-3">
            {r.conflicts.map((c, i) => (
              <li key={i} className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm font-medium">{c.topic}</p>
                  {c.resolved ? <Badge variant="success">Resolved</Badge> : <Badge variant="orange">Unresolved</Badge>}
                </div>
                <p className="text-muted-foreground text-xs">{c.explanation}</p>
                <div className="grid gap-2 sm:grid-cols-2">
                  {c.sides.map((s, j) => (
                    <div key={j} className="rounded-md border border-orange-500/30 bg-orange-500/5 p-2 text-xs">
                      <p className="mb-1.5">“{s.statement}”</p>
                      <button
                        type="button"
                        className="text-primary inline-flex items-center gap-1 font-medium hover:underline"
                        onClick={() =>
                          openSource({
                            source_id: s.source_id,
                            document_id: s.document_id,
                            chunk_id: r.citations.find((ct) => ct.source_id === s.source_id)?.chunk_id ?? null,
                            filename: s.filename,
                            page_number: s.page_number,
                            snippet: s.statement,
                          })
                        }
                      >
                        <FileText className="size-3" />
                        {s.source_id} · {s.filename}
                        {s.page_number ? `, p. ${s.page_number}` : ""}
                      </button>
                    </div>
                  ))}
                </div>
                {c.resolution && (
                  <p className="text-xs">
                    <span className="font-medium">Resolution: </span>
                    {c.resolution}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </Panel>
      )}

      {r.claims.length > 0 && (
        <Panel
          icon={ListChecks}
          title={`Claims · ${supported}/${r.claims.length} supported`}
          tone={supported < r.claims.length ? "warning" : "default"}
        >
          <ul className="space-y-2">
            {r.claims.map((c, i) => (
              <ClaimItem key={i} claim={c} />
            ))}
          </ul>
        </Panel>
      )}

      {r.citations.length > 0 && (
        <Panel icon={BookOpen} title="Sources" count={r.citations.length}>
          <ul className="space-y-2">
            {r.citations.map((c) => (
              <li key={`${c.source_id}-${c.chunk_id}`}>
                <button
                  type="button"
                  onClick={() => openSource(c)}
                  className="hover:bg-muted/60 focus-visible:ring-ring/50 w-full rounded-md border p-2 text-left focus-visible:ring-2 focus-visible:outline-none"
                >
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <Badge variant="info">{c.source_id}</Badge>
                    <span className="font-medium">{c.filename}</span>
                    {c.page_number !== null && <span className="text-muted-foreground">Page {c.page_number}</span>}
                    {c.section_title && <span className="text-muted-foreground truncate">· {c.section_title}</span>}
                  </div>
                  <p className="text-muted-foreground mt-1 line-clamp-2 text-xs">{c.snippet}</p>
                </button>
              </li>
            ))}
          </ul>
        </Panel>
      )}

      <div className="text-muted-foreground flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
        {totalMs > 0 && (
          <span className="inline-flex items-center gap-1" title={Object.entries(r.timings_ms).map(([k, v]) => `${k}: ${v} ms`).join("\n")}>
            <Timer className="size-3" /> {formatMs(totalMs)}
          </span>
        )}
        {r.regenerations > 0 && (
          <span className="inline-flex items-center gap-1">
            <RotateCcw className="size-3" /> {r.regenerations} regeneration{r.regenerations > 1 ? "s" : ""}
          </span>
        )}
        {r.transformed_queries.length > 0 && (
          <span className="inline-flex items-center gap-1" title={r.transformed_queries.join("\n")}>
            <Database className="size-3" /> {r.transformed_queries.length} search quer{r.transformed_queries.length > 1 ? "ies" : "y"}
          </span>
        )}
        {messageId && (
          <div className="ml-auto">
            <FeedbackControls messageId={messageId} />
          </div>
        )}
      </div>
    </div>
  );
}
