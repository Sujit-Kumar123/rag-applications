"use client";

import * as React from "react";
import {
  CheckCircle2,
  ExternalLink,
  Eye,
  FileText,
  Loader2,
  MoreHorizontal,
  RefreshCw,
  Trash2,
  UploadCloud,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { EmptyState, ErrorState } from "@/components/shared/error-state";
import { PageHeader } from "@/components/shared/page-header";
import { DocumentStatusBadge } from "@/components/shared/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  useDeleteDocument,
  useDocument,
  useDocuments,
  useReindexDocument,
  useUploadDocument,
} from "@/hooks/use-documents";
import { useSession } from "@/hooks/use-session";
import { errorMessage, openDocumentFile } from "@/lib/api";
import type { DocumentOut, DocumentStatus } from "@/lib/types";
import { cn, formatBytes, formatDate, pageLabel } from "@/lib/utils";

const ACCEPT = [".pdf", ".docx", ".txt", ".csv", ".md"];
const MAX_BYTES = 50 * 1024 * 1024;
const PAGE_SIZE = 20;

interface UploadItem {
  id: string;
  name: string;
  size: number;
  state: "uploading" | "done" | "duplicate" | "error";
  message?: string;
}

function validateFile(file: File): string | null {
  const ext = `.${file.name.split(".").pop()?.toLowerCase() ?? ""}`;
  if (!ACCEPT.includes(ext)) return `Unsupported file type (${ext}). Allowed: ${ACCEPT.join(", ")}`;
  if (file.size > MAX_BYTES) return `File is ${formatBytes(file.size)}; the limit is 50 MB.`;
  if (file.size === 0) return "File is empty.";
  return null;
}

function UploadPanel() {
  const upload = useUploadDocument();
  const inputRef = React.useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = React.useState(false);
  const [priority, setPriority] = React.useState("");
  const [versionLabel, setVersionLabel] = React.useState("");
  const [items, setItems] = React.useState<UploadItem[]>([]);

  const patch = (id: string, p: Partial<UploadItem>) =>
    setItems((prev) => prev.map((it) => (it.id === id ? { ...it, ...p } : it)));

  const handleFiles = async (fileList: FileList | File[]) => {
    const files = Array.from(fileList);
    for (const file of files) {
      const id = `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`;
      const invalid = validateFile(file);
      setItems((prev) => [
        { id, name: file.name, size: file.size, state: invalid ? "error" : "uploading", message: invalid ?? undefined },
        ...prev,
      ]);
      if (invalid) {
        toast.error(`${file.name}: ${invalid}`);
        continue;
      }
      try {
        const res = await upload.mutateAsync({
          file,
          priority: priority.trim() ? Number.parseInt(priority, 10) : undefined,
          versionLabel: versionLabel.trim() || undefined,
        });
        if (res.duplicate) {
          patch(id, { state: "duplicate", message: "Identical content already exists — reused existing document." });
          toast.info(`${file.name} is a duplicate of an existing document`);
        } else {
          patch(id, { state: "done", message: "Queued for indexing" });
        }
      } catch (e) {
        patch(id, { state: "error", message: errorMessage(e) });
        toast.error(`${file.name}: ${errorMessage(e)}`);
      }
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Upload documents</CardTitle>
        <CardDescription>PDF, DOCX, TXT, CSV or Markdown · up to 50 MB each.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div
          role="button"
          tabIndex={0}
          aria-label="Upload files: drop files here or press Enter to browse"
          onClick={() => inputRef.current?.click()}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              inputRef.current?.click();
            }
          }}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (e.dataTransfer.files.length) void handleFiles(e.dataTransfer.files);
          }}
          className={cn(
            "focus-visible:ring-ring/50 flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed p-8 text-center transition-colors focus-visible:ring-[3px] focus-visible:outline-none",
            dragging ? "border-primary bg-primary/5" : "hover:bg-muted/50",
          )}
        >
          <UploadCloud className={cn("size-8", dragging ? "text-primary" : "text-muted-foreground")} />
          <p className="text-sm font-medium">Drag & drop files here, or click to browse</p>
          <p className="text-muted-foreground text-xs">{ACCEPT.join(" ")}</p>
          <input
            ref={inputRef}
            type="file"
            multiple
            accept={ACCEPT.join(",")}
            className="hidden"
            onChange={(e) => {
              if (e.target.files?.length) void handleFiles(e.target.files);
              e.target.value = "";
            }}
          />
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="priority">Priority (optional)</Label>
            <Input
              id="priority"
              type="number"
              inputMode="numeric"
              value={priority}
              onChange={(e) => setPriority(e.target.value)}
              placeholder="e.g. 10 — higher wins conflicts"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="version">Version label (optional)</Label>
            <Input id="version" value={versionLabel} onChange={(e) => setVersionLabel(e.target.value)} placeholder="e.g. 2025-Q1" />
          </div>
        </div>
        {items.length > 0 && (
          <ul className="space-y-1.5" aria-live="polite">
            {items.slice(0, 8).map((it) => (
              <li key={it.id} className="flex items-center gap-2 rounded-md border px-3 py-2 text-sm">
                {it.state === "uploading" && <Loader2 className="text-primary size-4 animate-spin" />}
                {it.state === "done" && <CheckCircle2 className="size-4 text-emerald-600" />}
                {it.state === "duplicate" && <CheckCircle2 className="size-4 text-amber-500" />}
                {it.state === "error" && <XCircle className="text-destructive size-4" />}
                <span className="min-w-0 flex-1 truncate">{it.name}</span>
                <span className="text-muted-foreground hidden text-xs sm:inline">{formatBytes(it.size)}</span>
                {it.message && (
                  <span
                    className={cn("max-w-[50%] truncate text-xs", it.state === "error" ? "text-destructive" : "text-muted-foreground")}
                    title={it.message}
                  >
                    {it.message}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function DocumentDetailSheet({ id, onOpenChange }: { id: string | null; onOpenChange: (open: boolean) => void }) {
  const doc = useDocument(id);
  const d = doc.data;
  const [opening, setOpening] = React.useState(false);

  return (
    <Sheet open={!!id} onOpenChange={onOpenChange}>
      <SheetContent className="w-full gap-0 sm:max-w-2xl">
        <SheetHeader className="border-b pr-12">
          <SheetTitle className="truncate">{d?.filename ?? "Document"}</SheetTitle>
          <SheetDescription>Metadata and a preview of the indexed chunks.</SheetDescription>
        </SheetHeader>
        <ScrollArea className="min-h-0 flex-1">
          <div className="space-y-5 p-4">
            {doc.isPending && <Skeleton className="h-40 w-full" />}
            {doc.isError && <ErrorState error={doc.error} onRetry={() => doc.refetch()} />}
            {d && (
              <>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-3">
                  {[
                    ["Status", <DocumentStatusBadge key="s" status={d.status} />],
                    ["Type", d.mime_type],
                    ["Size", formatBytes(d.file_size)],
                    ["Pages", d.page_count ?? "—"],
                    ["Chunks", d.chunk_count],
                    ["Priority", d.priority],
                    ["Version", `${d.version_label ?? "—"} (v${d.current_version})`],
                    ["Uploaded", formatDate(d.created_at)],
                    ["Indexed", formatDate(d.indexed_at)],
                  ].map(([k, v]) => (
                    <div key={String(k)}>
                      <dt className="text-muted-foreground text-xs">{k}</dt>
                      <dd className="font-medium">{v}</dd>
                    </div>
                  ))}
                </dl>
                <p className="text-muted-foreground font-mono text-[0.7rem] break-all">sha256: {d.content_hash}</p>
                {d.error_message && (
                  <div className="border-destructive/30 bg-destructive/5 text-destructive rounded-md border p-3 text-sm">
                    {d.error_message}
                  </div>
                )}
                <Button
                  size="sm"
                  variant="outline"
                  disabled={opening}
                  onClick={async () => {
                    setOpening(true);
                    try {
                      await openDocumentFile(d.id);
                    } catch (e) {
                      toast.error(errorMessage(e));
                    } finally {
                      setOpening(false);
                    }
                  }}
                >
                  {opening ? <Loader2 className="animate-spin" /> : <ExternalLink />} Open original
                </Button>
                <div className="space-y-2">
                  <h3 className="text-sm font-semibold">Chunk preview</h3>
                  {d.chunks_preview.length === 0 && <p className="text-muted-foreground text-sm">No chunks yet.</p>}
                  <ul className="space-y-2">
                    {d.chunks_preview.map((c) => (
                      <li key={c.id} className="rounded-md border p-3">
                        <div className="text-muted-foreground mb-1.5 flex flex-wrap items-center gap-2 text-xs">
                          <Badge variant="outline">#{c.chunk_index}</Badge>
                          {pageLabel(c.page_start, c.page_end) && <span>{pageLabel(c.page_start, c.page_end)}</span>}
                          {c.section_title && <span className="truncate">· {c.section_title}</span>}
                          <span className="ml-auto">{c.token_count} tokens</span>
                        </div>
                        <p className="line-clamp-6 text-sm whitespace-pre-wrap">{c.content}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              </>
            )}
          </div>
        </ScrollArea>
      </SheetContent>
    </Sheet>
  );
}

export default function DocumentsPage() {
  const { canEdit, workspace } = useSession();
  const [page, setPage] = React.useState(1);
  const [status, setStatus] = React.useState<DocumentStatus | "all">("all");
  const docs = useDocuments({ page, page_size: PAGE_SIZE, status: status === "all" ? undefined : status });
  const reindex = useReindexDocument();
  const del = useDeleteDocument();
  const [detailId, setDetailId] = React.useState<string | null>(null);
  const [toDelete, setToDelete] = React.useState<DocumentOut | null>(null);

  const total = docs.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-4 md:p-6">
      <PageHeader
        title="Documents"
        description={`Knowledge base for ${workspace?.name ?? "this workspace"}. Status refreshes automatically while indexing.`}
      />

      {canEdit ? (
        <UploadPanel />
      ) : (
        <div className="bg-muted/40 text-muted-foreground rounded-lg border p-3 text-sm">
          You have viewer access to this workspace. Ask an owner or editor to upload or remove documents.
        </div>
      )}

      <Card className="gap-0 py-0">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b p-4">
          <div className="flex items-center gap-2">
            <h2 className="font-semibold">All documents</h2>
            <Badge variant="muted">{total}</Badge>
          </div>
          <Select
            value={status}
            onValueChange={(v) => {
              setStatus(v as DocumentStatus | "all");
              setPage(1);
            }}
          >
            <SelectTrigger size="sm" className="w-40" aria-label="Filter by status">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All statuses</SelectItem>
              <SelectItem value="pending">Pending</SelectItem>
              <SelectItem value="processing">Processing</SelectItem>
              <SelectItem value="indexed">Indexed</SelectItem>
              <SelectItem value="failed">Failed</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div className="p-2">
          {docs.isPending ? (
            <div className="space-y-2 p-2">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-10 w-full" />
              ))}
            </div>
          ) : docs.isError ? (
            <div className="p-4">
              <ErrorState error={docs.error} onRetry={() => docs.refetch()} />
            </div>
          ) : docs.data.items.length === 0 ? (
            <div className="p-4">
              <EmptyState icon={FileText} title="No documents" description="Upload documents to start asking grounded questions." />
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Pages</TableHead>
                  <TableHead className="text-right">Chunks</TableHead>
                  <TableHead>Version</TableHead>
                  <TableHead className="hidden lg:table-cell">Updated</TableHead>
                  <TableHead className="w-10">
                    <span className="sr-only">Actions</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {docs.data.items.map((d) => (
                  <TableRow key={d.id}>
                    <TableCell className="max-w-[18rem]">
                      <button
                        type="button"
                        className="flex min-w-0 items-center gap-2 text-left hover:underline"
                        onClick={() => setDetailId(d.id)}
                      >
                        <FileText className="text-muted-foreground size-4 shrink-0" />
                        <span className="truncate font-medium">{d.filename}</span>
                      </button>
                      <span className="text-muted-foreground pl-6 text-xs">{formatBytes(d.file_size)}</span>
                    </TableCell>
                    <TableCell>
                      <div className="flex flex-col gap-1">
                        <DocumentStatusBadge status={d.status} />
                        {d.status === "failed" && d.error_message && (
                          <span className="text-destructive max-w-[14rem] truncate text-xs" title={d.error_message}>
                            {d.error_message}
                          </span>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{d.page_count ?? "—"}</TableCell>
                    <TableCell className="text-right tabular-nums">{d.chunk_count}</TableCell>
                    <TableCell className="text-sm">
                      {d.version_label ?? "—"} <span className="text-muted-foreground text-xs">v{d.current_version}</span>
                    </TableCell>
                    <TableCell className="text-muted-foreground hidden text-xs lg:table-cell">{formatDate(d.updated_at)}</TableCell>
                    <TableCell>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button variant="ghost" size="icon-sm" aria-label={`Actions for ${d.filename}`}>
                            <MoreHorizontal />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onSelect={() => setDetailId(d.id)}>
                            <Eye /> View details
                          </DropdownMenuItem>
                          {canEdit && (
                            <>
                              <DropdownMenuItem
                                disabled={d.status === "processing" || d.status === "deleting"}
                                onSelect={() =>
                                  reindex.mutate(d.id, {
                                    onSuccess: () => toast.success(`Re-indexing ${d.filename}`),
                                    onError: (e) => toast.error(errorMessage(e)),
                                  })
                                }
                              >
                                <RefreshCw /> Reindex
                              </DropdownMenuItem>
                              <DropdownMenuSeparator />
                              <DropdownMenuItem variant="destructive" onSelect={() => setToDelete(d)}>
                                <Trash2 /> Delete
                              </DropdownMenuItem>
                            </>
                          )}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </div>
        {pages > 1 && (
          <div className="flex items-center justify-end gap-2 border-t p-3 text-sm">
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
      </Card>

      <DocumentDetailSheet id={detailId} onOpenChange={(o) => !o && setDetailId(null)} />
      <ConfirmDialog
        open={!!toDelete}
        onOpenChange={(o) => !o && setToDelete(null)}
        title="Delete document?"
        description={
          <>
            <span className="font-medium">{toDelete?.filename}</span> and all its chunks will be removed from the knowledge
            base. Existing answers that cite it will keep their stored citations.
          </>
        }
        confirmLabel="Delete"
        destructive
        pending={del.isPending}
        onConfirm={() => {
          if (!toDelete) return;
          del.mutate(toDelete.id, {
            onSuccess: () => {
              toast.success(`${toDelete.filename} deleted`);
              setToDelete(null);
            },
            onError: (e) => toast.error(errorMessage(e)),
          });
        }}
      />
      <span className="sr-only" aria-live="polite">
        {docs.isFetching ? "Refreshing documents" : ""}
      </span>
    </div>
  );
}
