"use client";

import * as React from "react";
import { FileText, Loader2, Search as SearchIcon, Timer } from "lucide-react";

import { DocumentFilter } from "@/components/chat/document-filter";
import { SourceViewerProvider, useSourceViewer } from "@/components/chat/source-viewer";
import { EmptyState, ErrorState } from "@/components/shared/error-state";
import { PageHeader } from "@/components/shared/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useRetrievalSearch } from "@/hooks/use-search";
import type { RetrievedChunk, SearchMode } from "@/lib/types";
import { formatMs, pageLabel } from "@/lib/utils";

function Score({ label, value, highlight = false }: { label: string; value: number | null; highlight?: boolean }) {
  return (
    <div className={highlight ? "text-foreground" : "text-muted-foreground"}>
      <span className="text-[0.65rem] tracking-wide uppercase">{label}</span>
      <div className="font-mono text-sm tabular-nums">{value === null || value === undefined ? "—" : value.toFixed(4)}</div>
    </div>
  );
}

function ResultCard({ r, rank }: { r: RetrievedChunk; rank: number }) {
  const { openSource } = useSourceViewer();
  const best = r.rerank_score !== null ? "rerank" : "fused";
  return (
    <Card className="gap-3 py-4">
      <CardContent className="space-y-3 px-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="outline" className="tabular-nums">
            #{rank}
          </Badge>
          <button
            type="button"
            className="text-primary inline-flex min-w-0 items-center gap-1 text-sm font-medium hover:underline"
            onClick={() =>
              openSource({
                document_id: r.document_id,
                chunk_id: r.chunk_id,
                filename: r.filename,
                page_number: r.page_start,
                section_title: r.section_title,
              })
            }
          >
            <FileText className="size-4 shrink-0" />
            <span className="truncate">{r.filename}</span>
          </button>
          {pageLabel(r.page_start, r.page_end) && <span className="text-muted-foreground text-xs">{pageLabel(r.page_start, r.page_end)}</span>}
          {r.section_title && <span className="text-muted-foreground truncate text-xs">· {r.section_title}</span>}
        </div>
        <p className="line-clamp-5 text-sm whitespace-pre-wrap">{r.compressed_content || r.content}</p>
        <div className="bg-muted/40 grid grid-cols-2 gap-3 rounded-md p-2 sm:grid-cols-4">
          <Score label="Vector" value={r.vector_score} />
          <Score label="Keyword" value={r.keyword_score} />
          <Score label="Fused (RRF)" value={r.fused_score} highlight={best === "fused"} />
          <Score label="Rerank" value={r.rerank_score} highlight={best === "rerank"} />
        </div>
      </CardContent>
    </Card>
  );
}

function SearchPlayground() {
  const search = useRetrievalSearch();
  const [query, setQuery] = React.useState("");
  const [mode, setMode] = React.useState<SearchMode>("hybrid");
  const [rerank, setRerank] = React.useState(true);
  const [topK, setTopK] = React.useState(10);
  const [documentIds, setDocumentIds] = React.useState<string[]>([]);

  const run = (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!query.trim()) return;
    search.mutate({
      query: query.trim(),
      top_k: topK,
      mode,
      rerank,
      filters: documentIds.length ? { document_ids: documentIds } : null,
    });
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-4 md:p-6">
      <PageHeader title="Retrieval playground" description="Inspect what the retriever returns before generation — and why." />
      <Card>
        <CardContent>
          <form onSubmit={run} className="space-y-4">
            <div className="flex gap-2">
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Enter a search query…"
                aria-label="Search query"
                maxLength={4000}
              />
              <Button type="submit" disabled={!query.trim() || search.isPending}>
                {search.isPending ? <Loader2 className="animate-spin" /> : <SearchIcon />}
                Search
              </Button>
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <Tabs value={mode} onValueChange={(v) => setMode(v as SearchMode)}>
                <TabsList aria-label="Retrieval mode">
                  <TabsTrigger value="hybrid">Hybrid</TabsTrigger>
                  <TabsTrigger value="vector">Vector</TabsTrigger>
                  <TabsTrigger value="keyword">Keyword</TabsTrigger>
                </TabsList>
              </Tabs>
              <div className="flex items-center gap-2">
                <Switch id="rerank" checked={rerank} onCheckedChange={setRerank} />
                <Label htmlFor="rerank">Cross-encoder rerank</Label>
              </div>
              <div className="flex items-center gap-2">
                <Label htmlFor="topk">Top K</Label>
                <Select value={String(topK)} onValueChange={(v) => setTopK(Number(v))}>
                  <SelectTrigger id="topk" size="sm" className="w-20">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {[5, 10, 20, 30, 50].map((k) => (
                      <SelectItem key={k} value={String(k)}>
                        {k}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <DocumentFilter value={documentIds} onChange={setDocumentIds} />
            </div>
          </form>
        </CardContent>
      </Card>

      {search.isError && <ErrorState error={search.error} onRetry={() => run()} />}
      {search.data && (
        <div className="space-y-3">
          <div className="text-muted-foreground flex items-center gap-3 text-sm">
            <span>
              {search.data.results.length} result{search.data.results.length === 1 ? "" : "s"} for “{search.data.query}”
            </span>
            <span className="inline-flex items-center gap-1">
              <Timer className="size-3.5" /> {formatMs(search.data.latency_ms)}
            </span>
          </div>
          {search.data.results.length === 0 ? (
            <EmptyState icon={SearchIcon} title="No matching chunks" description="Try another mode or broaden your query." />
          ) : (
            search.data.results.map((r, i) => <ResultCard key={r.chunk_id} r={r} rank={i + 1} />)
          )}
        </div>
      )}
      {!search.data && !search.isError && !search.isPending && (
        <EmptyState
          icon={SearchIcon}
          title="Run a query"
          description="Compare hybrid, vector and keyword retrieval and see how reranking reorders results."
        />
      )}
    </div>
  );
}

export default function SearchPage() {
  return (
    <SourceViewerProvider>
      <SearchPlayground />
    </SourceViewerProvider>
  );
}
