"use client";

import * as React from "react";
import { ChevronDown, ChevronRight, FlaskConical, Loader2, Play } from "lucide-react";
import { toast } from "sonner";

import { ConfidenceBadge, VerificationBadge } from "@/components/chat/verification-badge";
import { EmptyState, ErrorState } from "@/components/shared/error-state";
import { RunStatusBadge } from "@/components/shared/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useEvalDatasets, useEvalRun, useEvalRuns, useRunEvaluation } from "@/hooks/use-evaluation";
import { errorMessage } from "@/lib/api";
import type { EvalDatasetOut, EvalFramework, EvalResultItem } from "@/lib/types";
import { formatDate, formatMs, formatNumber, formatPercent, humanize } from "@/lib/utils";

const FRAMEWORKS: { id: EvalFramework; label: string; description: string }[] = [
  { id: "native", label: "Native", description: "Built-in retrieval, faithfulness & abstention metrics" },
  { id: "ragas", label: "RAGAS", description: "Context precision/recall, answer relevancy (LLM-judged)" },
  { id: "deepeval", label: "DeepEval", description: "Hallucination & contextual relevancy (LLM-judged)" },
];

/** Find a numeric metric by key anywhere (one level deep) inside a metrics object. */
function pickMetric(metrics: Record<string, unknown> | undefined, key: string): number | null {
  if (!metrics) return null;
  const direct = metrics[key];
  if (typeof direct === "number") return direct;
  for (const v of Object.values(metrics)) {
    if (v && typeof v === "object" && !Array.isArray(v)) {
      const nested = (v as Record<string, unknown>)[key];
      if (typeof nested === "number") return nested;
    }
  }
  return null;
}

export function RunDialog({
  dataset,
  onOpenChange,
}: {
  dataset: EvalDatasetOut | null;
  onOpenChange: (open: boolean) => void;
}) {
  const run = useRunEvaluation();
  const [frameworks, setFrameworks] = React.useState<EvalFramework[]>(["native"]);
  const [runAsync, setRunAsync] = React.useState(true);

  return (
    <Dialog open={!!dataset} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Run evaluation</DialogTitle>
          <DialogDescription>
            {dataset?.name} · {dataset?.items.length ?? 0} questions
          </DialogDescription>
        </DialogHeader>
        <fieldset className="space-y-3">
          <legend className="mb-2 text-sm font-medium">Frameworks</legend>
          {FRAMEWORKS.map((f) => (
            <label key={f.id} className="hover:bg-muted/50 flex cursor-pointer items-start gap-3 rounded-md border p-3">
              <Checkbox
                checked={frameworks.includes(f.id)}
                onCheckedChange={(c) =>
                  setFrameworks((prev) => (c === true ? [...new Set([...prev, f.id])] : prev.filter((x) => x !== f.id)))
                }
                className="mt-0.5"
              />
              <span>
                <span className="block text-sm font-medium">{f.label}</span>
                <span className="text-muted-foreground block text-xs">{f.description}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <div className="flex items-center gap-2">
          <Switch id="run-async" checked={runAsync} onCheckedChange={setRunAsync} />
          <Label htmlFor="run-async">Run in background (recommended)</Label>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            disabled={!dataset || frameworks.length === 0 || run.isPending}
            onClick={() => {
              if (!dataset) return;
              run.mutate(
                { dataset_id: dataset.id, frameworks, run_async: runAsync },
                {
                  onSuccess: (r) => {
                    toast.success(`Evaluation ${r.status === "completed" ? "completed" : "started"}`);
                    onOpenChange(false);
                  },
                  onError: (e) => toast.error(errorMessage(e)),
                },
              );
            }}
          >
            {run.isPending ? <Loader2 className="animate-spin" /> : <Play />}
            Start run
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function DatasetsTable({ onRun, canRun }: { onRun: (ds: EvalDatasetOut) => void; canRun: boolean }) {
  const datasets = useEvalDatasets();
  if (datasets.isPending) return <Skeleton className="h-32 w-full" />;
  if (datasets.isError) return <ErrorState error={datasets.error} onRetry={() => datasets.refetch()} />;
  if (datasets.data.length === 0)
    return <EmptyState icon={FlaskConical} title="No datasets yet" description="Create a dataset of questions to benchmark the pipeline." />;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Name</TableHead>
          <TableHead className="text-right">Items</TableHead>
          <TableHead className="hidden md:table-cell">Created</TableHead>
          <TableHead className="w-28">
            <span className="sr-only">Actions</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {datasets.data.map((ds) => (
          <TableRow key={ds.id}>
            <TableCell>
              <div className="font-medium">{ds.name}</div>
              {ds.description && <div className="text-muted-foreground text-xs">{ds.description}</div>}
            </TableCell>
            <TableCell className="text-right tabular-nums">{ds.items.length}</TableCell>
            <TableCell className="text-muted-foreground hidden text-xs md:table-cell">{formatDate(ds.created_at)}</TableCell>
            <TableCell>
              <Button size="sm" variant="outline" onClick={() => onRun(ds)} disabled={!canRun}>
                <Play /> Run
              </Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export function RunsTable({ onOpen }: { onOpen: (id: string) => void }) {
  const [page, setPage] = React.useState(1);
  const runs = useEvalRuns(page);
  const datasets = useEvalDatasets();
  const nameOf = (id: string) => datasets.data?.find((d) => d.id === id)?.name ?? id.slice(0, 8);

  if (runs.isPending) return <Skeleton className="h-32 w-full" />;
  if (runs.isError) return <ErrorState error={runs.error} onRetry={() => runs.refetch()} />;
  if (runs.data.items.length === 0)
    return <EmptyState icon={Play} title="No runs yet" description="Run an evaluation on a dataset to see results here." />;
  const pages = Math.max(1, Math.ceil(runs.data.total / runs.data.page_size));

  return (
    <div className="space-y-2">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Dataset</TableHead>
            <TableHead>Status</TableHead>
            <TableHead>Frameworks</TableHead>
            <TableHead className="text-right">Faithfulness</TableHead>
            <TableHead className="text-right">Hit rate</TableHead>
            <TableHead className="hidden md:table-cell">Started</TableHead>
            <TableHead className="hidden lg:table-cell">Completed</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {runs.data.items.map((r) => (
            <TableRow
              key={r.id}
              className="cursor-pointer"
              tabIndex={0}
              onClick={() => onOpen(r.id)}
              onKeyDown={(e) => e.key === "Enter" && onOpen(r.id)}
            >
              <TableCell className="font-medium">{nameOf(r.dataset_id)}</TableCell>
              <TableCell>
                <RunStatusBadge status={r.status} />
              </TableCell>
              <TableCell>
                <div className="flex flex-wrap gap-1">
                  {r.frameworks.map((f) => (
                    <Badge key={f} variant="outline">
                      {f}
                    </Badge>
                  ))}
                </div>
              </TableCell>
              <TableCell className="text-right tabular-nums">{formatPercent(pickMetric(r.metrics, "faithfulness"), 1)}</TableCell>
              <TableCell className="text-right tabular-nums">{formatPercent(pickMetric(r.metrics, "hit_rate"), 1)}</TableCell>
              <TableCell className="text-muted-foreground hidden text-xs md:table-cell">{formatDate(r.created_at)}</TableCell>
              <TableCell className="text-muted-foreground hidden text-xs lg:table-cell">{formatDate(r.completed_at)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 text-sm">
          <span className="text-muted-foreground">
            Page {page} of {pages}
          </span>
          <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
            Previous
          </Button>
          <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
            Next
          </Button>
        </div>
      )}
    </div>
  );
}

function ResultRow({ item, index }: { item: EvalResultItem; index: number }) {
  const [open, setOpen] = React.useState(false);
  const expected = new Set(item.expected_sources ?? []);
  const metrics = Object.entries(item.metrics ?? {});
  return (
    <>
      <TableRow className="cursor-pointer" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <TableCell className="w-6 align-top">
          {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
        </TableCell>
        <TableCell className="max-w-[22rem] align-top">
          <span className="text-muted-foreground mr-1 text-xs">{index + 1}.</span>
          {item.question}
        </TableCell>
        <TableCell className="align-top">
          {item.verification_status ? <VerificationBadge status={item.verification_status} /> : "—"}
        </TableCell>
        <TableCell className="text-right align-top tabular-nums">{formatPercent(item.faithfulness_score, 0)}</TableCell>
        <TableCell className="align-top">{item.confidence ? <ConfidenceBadge level={item.confidence} /> : "—"}</TableCell>
        <TableCell className="text-right align-top tabular-nums">{formatMs(item.latency_ms)}</TableCell>
      </TableRow>
      {open && (
        <TableRow className="hover:bg-transparent">
          <TableCell />
          <TableCell colSpan={5} className="space-y-3 pb-4 text-sm whitespace-normal">
            <div>
              <p className="text-muted-foreground text-xs font-medium uppercase">Answer</p>
              <p className="whitespace-pre-wrap">{item.answer || "—"}</p>
            </div>
            {item.ground_truth && (
              <div>
                <p className="text-muted-foreground text-xs font-medium uppercase">Ground truth</p>
                <p className="whitespace-pre-wrap">{item.ground_truth}</p>
              </div>
            )}
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <p className="text-muted-foreground text-xs font-medium uppercase">Expected sources</p>
                <div className="flex flex-wrap gap-1 pt-1">
                  {(item.expected_sources ?? []).length === 0 && <span className="text-muted-foreground text-xs">—</span>}
                  {(item.expected_sources ?? []).map((s) => (
                    <Badge key={s} variant="outline">
                      {s}
                    </Badge>
                  ))}
                </div>
              </div>
              <div>
                <p className="text-muted-foreground text-xs font-medium uppercase">Retrieved sources</p>
                <div className="flex flex-wrap gap-1 pt-1">
                  {(item.retrieved_sources ?? []).length === 0 && <span className="text-muted-foreground text-xs">—</span>}
                  {(item.retrieved_sources ?? []).map((s, i) => (
                    <Badge key={`${s}-${i}`} variant={expected.has(s) ? "success" : "muted"}>
                      {s}
                    </Badge>
                  ))}
                </div>
              </div>
            </div>
            {metrics.length > 0 && (
              <div>
                <p className="text-muted-foreground text-xs font-medium uppercase">Metrics</p>
                <div className="grid grid-cols-2 gap-2 pt-1 sm:grid-cols-4">
                  {metrics.map(([k, v]) => (
                    <div key={k} className="rounded border px-2 py-1">
                      <div className="text-muted-foreground text-[0.7rem]">{humanize(k)}</div>
                      <div className="font-mono text-xs">{typeof v === "number" ? formatNumber(v, 3) : String(v ?? "—")}</div>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {(item.retrieved_context ?? []).length > 0 && (
              <details>
                <summary className="text-muted-foreground cursor-pointer text-xs font-medium uppercase">
                  Retrieved context ({item.retrieved_context.length})
                </summary>
                <ol className="mt-2 list-decimal space-y-2 pl-5 text-xs">
                  {item.retrieved_context.map((c, i) => (
                    <li key={i} className="line-clamp-4 whitespace-pre-wrap">
                      {c}
                    </li>
                  ))}
                </ol>
              </details>
            )}
          </TableCell>
        </TableRow>
      )}
    </>
  );
}

export function RunDetailSheet({ runId, onOpenChange }: { runId: string | null; onOpenChange: (open: boolean) => void }) {
  const run = useEvalRun(runId);
  const r = run.data;
  const summary = r
    ? Object.entries(r.metrics).flatMap(([k, v]): [string, number][] =>
        typeof v === "number"
          ? [[k, v]]
          : v && typeof v === "object" && !Array.isArray(v)
            ? Object.entries(v as Record<string, unknown>)
                .filter((e): e is [string, number] => typeof e[1] === "number")
                .map(([k2, v2]): [string, number] => [`${k}.${k2}`, v2])
            : [],
      )
    : [];

  return (
    <Sheet open={!!runId} onOpenChange={onOpenChange}>
      <SheetContent className="w-full gap-0 sm:max-w-5xl">
        <SheetHeader className="border-b pr-12">
          <SheetTitle className="flex items-center gap-2">
            Evaluation run {r && <RunStatusBadge status={r.status} />}
          </SheetTitle>
          <SheetDescription>
            {r ? `Started ${formatDate(r.started_at ?? r.created_at)} · ${r.frameworks.join(", ")}` : "Loading…"}
          </SheetDescription>
        </SheetHeader>
        <ScrollArea className="min-h-0 flex-1">
          <div className="space-y-4 p-4">
            {run.isPending && <Skeleton className="h-48 w-full" />}
            {run.isError && <ErrorState error={run.error} onRetry={() => run.refetch()} />}
            {r?.error_message && (
              <div className="border-destructive/30 bg-destructive/5 text-destructive rounded-md border p-3 text-sm">{r.error_message}</div>
            )}
            {r && (r.status === "pending" || r.status === "running") && (
              <p className="text-muted-foreground flex items-center gap-2 text-sm">
                <Loader2 className="size-4 animate-spin" /> Run in progress — results refresh automatically.
              </p>
            )}
            {summary.length > 0 && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {summary.map(([k, v]) => (
                  <div key={k} className="rounded-md border p-2">
                    <div className="text-muted-foreground truncate text-xs" title={k}>
                      {humanize(k)}
                    </div>
                    <div className="font-semibold tabular-nums">
                      {k.includes("latency") || k.endsWith("_ms") ? formatMs(v) : v >= 0 && v <= 1 ? formatPercent(v, 1) : formatNumber(v)}
                    </div>
                  </div>
                ))}
              </div>
            )}
            {r && r.results.length > 0 && (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-6" />
                    <TableHead>Question</TableHead>
                    <TableHead>Verification</TableHead>
                    <TableHead className="text-right">Faithfulness</TableHead>
                    <TableHead>Confidence</TableHead>
                    <TableHead className="text-right">Latency</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {r.results.map((item, i) => (
                    <ResultRow key={i} item={item} index={i} />
                  ))}
                </TableBody>
              </Table>
            )}
            {r && r.status === "completed" && r.results.length === 0 && (
              <p className="text-muted-foreground text-sm">This run produced no per-item results.</p>
            )}
          </div>
        </ScrollArea>
      </SheetContent>
    </Sheet>
  );
}
