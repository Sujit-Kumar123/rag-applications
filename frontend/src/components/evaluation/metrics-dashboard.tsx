"use client";

import { Activity, Gauge, Search } from "lucide-react";

import { ErrorState } from "@/components/shared/error-state";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { useEvalMetrics } from "@/hooks/use-evaluation";
import { cn, formatMs, formatNumber, formatPercent, formatUsd, humanize } from "@/lib/utils";

type Kind = "ratio" | "ratio-inverse" | "ms" | "usd" | "count";

interface MetricDef {
  key: string;
  label: string;
  kind: Kind;
  hint?: string;
}

const RETRIEVAL: MetricDef[] = [
  { key: "context_precision", label: "Context precision", kind: "ratio" },
  { key: "context_recall", label: "Context recall", kind: "ratio" },
  { key: "hit_rate", label: "Hit rate", kind: "ratio" },
  { key: "mrr", label: "MRR", kind: "ratio" },
  { key: "retrieval_relevance", label: "Retrieval relevance", kind: "ratio" },
];

const GENERATION: MetricDef[] = [
  { key: "faithfulness", label: "Faithfulness", kind: "ratio" },
  { key: "answer_relevancy", label: "Answer relevancy", kind: "ratio" },
  { key: "answer_correctness", label: "Answer correctness", kind: "ratio" },
  { key: "contextual_relevancy", label: "Contextual relevancy", kind: "ratio" },
  { key: "hallucination_rate", label: "Hallucination rate", kind: "ratio-inverse", hint: "lower is better" },
];

const OPERATIONAL: MetricDef[] = [
  { key: "avg_retrieval_latency_ms", label: "Avg retrieval latency", kind: "ms" },
  { key: "avg_llm_latency_ms", label: "Avg LLM latency", kind: "ms" },
  { key: "avg_total_latency_ms", label: "Avg total latency", kind: "ms" },
  { key: "avg_tokens_per_query", label: "Avg tokens / query", kind: "count" },
  { key: "avg_cost_per_query_usd", label: "Avg cost / query", kind: "usd" },
  { key: "verification_failure_rate", label: "Verification failure rate", kind: "ratio-inverse" },
  { key: "abstention_rate", label: "Abstention rate", kind: "ratio" },
  { key: "queries", label: "Queries", kind: "count" },
];

function formatValue(v: number | null | undefined, kind: Kind): string {
  switch (kind) {
    case "ratio":
    case "ratio-inverse":
      return formatPercent(v, 1);
    case "ms":
      return formatMs(v);
    case "usd":
      return formatUsd(v);
    default:
      return formatNumber(v, 0);
  }
}

function barColor(v: number, inverse: boolean): string {
  const good = inverse ? 1 - v : v;
  if (good >= 0.8) return "bg-emerald-500";
  if (good >= 0.6) return "bg-amber-500";
  return "bg-red-500";
}

function MetricRow({ def, value }: { def: MetricDef; value: number | null | undefined }) {
  const isRatio = def.kind === "ratio" || def.kind === "ratio-inverse";
  const v = typeof value === "number" ? value : null;
  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span className="text-muted-foreground">
          {def.label}
          {def.hint && <span className="ml-1 text-[0.65rem]">({def.hint})</span>}
        </span>
        <span className="font-semibold tabular-nums">{formatValue(v, def.kind)}</span>
      </div>
      {isRatio && v !== null && (
        <Progress
          value={Math.max(0, Math.min(1, v)) * 100}
          className="bg-muted h-1"
          indicatorClassName={barColor(v, def.kind === "ratio-inverse")}
          aria-label={`${def.label} ${formatPercent(v, 1)}`}
        />
      )}
    </div>
  );
}

function MetricCard({
  title,
  description,
  icon: Icon,
  defs,
  values,
}: {
  title: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
  defs: MetricDef[];
  values: Record<string, number | null | undefined> | null | undefined;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Icon className="text-primary size-4" /> {title}
        </CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {defs.map((d) => (
          <MetricRow key={d.key} def={d} value={values?.[d.key]} />
        ))}
      </CardContent>
    </Card>
  );
}

export function MetricsDashboard() {
  const metrics = useEvalMetrics();

  if (metrics.isPending) {
    return (
      <div className="grid gap-4 md:grid-cols-3">
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-72" />
        ))}
      </div>
    );
  }
  if (metrics.isError) return <ErrorState error={metrics.error} onRetry={() => metrics.refetch()} />;

  const m = metrics.data;
  const frameworks = Object.entries(m.frameworks ?? {}).filter(
    (e): e is [string, Record<string, number | null>] => !!e[1] && Object.keys(e[1]).length > 0,
  );

  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-3">
        <MetricCard title="Retrieval" description="Are the right passages found?" icon={Search} defs={RETRIEVAL} values={m.retrieval} />
        <MetricCard title="Generation" description="Is the answer grounded and correct?" icon={Gauge} defs={GENERATION} values={m.generation} />
        <MetricCard title="Operational" description="Latency, cost and safety behaviour." icon={Activity} defs={OPERATIONAL} values={m.operational} />
      </div>
      {frameworks.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2">
          {frameworks.map(([name, values]) => (
            <Card key={name}>
              <CardHeader>
                <CardTitle className="text-base">{name === "ragas" ? "RAGAS" : name === "deepeval" ? "DeepEval" : humanize(name)}</CardTitle>
                <CardDescription>Framework-reported scores from the latest run.</CardDescription>
              </CardHeader>
              <CardContent className="grid grid-cols-2 gap-3">
                {Object.entries(values).map(([k, v]) => (
                  <div key={k} className={cn("rounded-md border p-2")}>
                    <div className="text-muted-foreground text-xs">{humanize(k)}</div>
                    <div className="font-semibold tabular-nums">
                      {typeof v === "number" ? (v <= 1 && v >= 0 ? formatPercent(v, 1) : formatNumber(v)) : "—"}
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
