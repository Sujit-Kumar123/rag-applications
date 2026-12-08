"use client";

import * as React from "react";
import { BookOpen, ExternalLink, FileText, Hash, Loader2 } from "lucide-react";
import { toast } from "sonner";

import { HighlightedText, findSnippetRange } from "@/components/chat/highlight";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useChunk } from "@/hooks/use-documents";
import { errorMessage, openDocumentFile } from "@/lib/api";
import { pageLabel } from "@/lib/utils";

export interface SourceRef {
  source_id?: string | null;
  document_id: string;
  chunk_id?: string | null;
  filename: string;
  page_number?: number | null;
  section_title?: string | null;
  snippet?: string | null;
}

interface SourceViewerContextValue {
  openSource: (ref: SourceRef) => void;
}

const SourceViewerContext = React.createContext<SourceViewerContextValue | null>(null);

export function useSourceViewer(): SourceViewerContextValue {
  const ctx = React.useContext(SourceViewerContext);
  if (!ctx) throw new Error("useSourceViewer must be used within <SourceViewerProvider>");
  return ctx;
}

export function SourceViewerProvider({ children }: { children: React.ReactNode }) {
  const [source, setSource] = React.useState<SourceRef | null>(null);
  const [open, setOpen] = React.useState(false);
  const value = React.useMemo<SourceViewerContextValue>(
    () => ({
      openSource: (ref) => {
        setSource(ref);
        setOpen(true);
      },
    }),
    [],
  );
  return (
    <SourceViewerContext.Provider value={value}>
      {children}
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent className="w-full gap-0 sm:max-w-xl">{source && <SourcePanel source={source} />}</SheetContent>
      </Sheet>
    </SourceViewerContext.Provider>
  );
}

function SourcePanel({ source }: { source: SourceRef }) {
  const chunk = useChunk(source.document_id, source.chunk_id ?? null);
  const [opening, setOpening] = React.useState(false);
  const markRef = React.useRef<HTMLDivElement>(null);

  const page = source.page_number ?? chunk.data?.page_start ?? null;
  const section = source.section_title ?? chunk.data?.section_title ?? null;
  const content = chunk.data?.content;
  const matched = content ? findSnippetRange(content, source.snippet) !== null : false;

  React.useEffect(() => {
    if (!content) return;
    const el = markRef.current?.querySelector("[data-highlight]");
    el?.scrollIntoView({ block: "center" });
  }, [content]);

  const openOriginal = async () => {
    setOpening(true);
    try {
      await openDocumentFile(source.document_id, page);
    } catch (e) {
      toast.error(`Could not open file: ${errorMessage(e)}`);
    } finally {
      setOpening(false);
    }
  };

  return (
    <>
      <SheetHeader className="border-b pr-12">
        <div className="flex items-center gap-2">
          {source.source_id && <Badge variant="info">{source.source_id}</Badge>}
          <SheetTitle className="truncate">{source.filename}</SheetTitle>
        </div>
        <SheetDescription asChild>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
            {page !== null && (
              <span className="inline-flex items-center gap-1">
                <BookOpen className="size-3" /> Page {page}
                {chunk.data?.page_end && chunk.data.page_end !== chunk.data.page_start
                  ? ` (chunk spans ${pageLabel(chunk.data.page_start, chunk.data.page_end)})`
                  : null}
              </span>
            )}
            {section && (
              <span className="inline-flex items-center gap-1">
                <Hash className="size-3" /> {section}
              </span>
            )}
            {chunk.data && <span>Chunk #{chunk.data.chunk_index} · {chunk.data.token_count} tokens</span>}
          </div>
        </SheetDescription>
        <div className="pt-2">
          <Button size="sm" variant="outline" onClick={openOriginal} disabled={opening}>
            {opening ? <Loader2 className="animate-spin" /> : <ExternalLink />}
            {page !== null ? `Open original at page ${page}` : "Open original file"}
          </Button>
        </div>
      </SheetHeader>
      <ScrollArea className="min-h-0 flex-1">
        <div className="space-y-4 p-4">
          {source.snippet && (!content || !matched) && (
            <div>
              <h3 className="text-muted-foreground mb-1 text-xs font-medium tracking-wide uppercase">Cited snippet</h3>
              <blockquote className="border-primary/40 bg-muted/40 rounded-r border-l-4 px-3 py-2 text-sm italic">
                {source.snippet}
              </blockquote>
            </div>
          )}
          {source.chunk_id ? (
            <div>
              <h3 className="text-muted-foreground mb-1 flex items-center gap-1 text-xs font-medium tracking-wide uppercase">
                <FileText className="size-3" /> Source passage
              </h3>
              {chunk.isPending ? (
                <div className="space-y-2">
                  <Skeleton className="h-4 w-full" />
                  <Skeleton className="h-4 w-11/12" />
                  <Skeleton className="h-4 w-4/5" />
                </div>
              ) : chunk.isError ? (
                <p className="text-destructive text-sm">Could not load passage: {errorMessage(chunk.error)}</p>
              ) : (
                <div ref={markRef} className="text-sm leading-relaxed whitespace-pre-wrap">
                  <HighlightedText content={content ?? ""} snippet={source.snippet} />
                </div>
              )}
            </div>
          ) : (
            <p className="text-muted-foreground text-sm">No passage reference available for this source.</p>
          )}
          <Separator />
          <p className="text-muted-foreground text-xs">
            Highlighted text is the exact evidence the verifier matched. Always confirm critical facts in the original.
          </p>
        </div>
      </ScrollArea>
    </>
  );
}
