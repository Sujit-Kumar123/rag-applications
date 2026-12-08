"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useSession } from "@/hooks/use-session";
import { api } from "@/lib/api";
import type { DocumentListParams, DocumentOut } from "@/lib/types";

const ACTIVE_STATUSES = new Set<DocumentOut["status"]>(["pending", "processing", "deleting"]);

export const documentKeys = {
  all: (ws: string | null) => ["documents", ws] as const,
  list: (ws: string | null, params: DocumentListParams) => ["documents", ws, "list", params] as const,
  detail: (ws: string | null, id: string) => ["documents", ws, "detail", id] as const,
  chunk: (ws: string | null, id: string, chunkId: string) => ["documents", ws, "chunk", id, chunkId] as const,
};

/** Paginated document list; polls every 3s while any document is pending/processing. */
export function useDocuments(params: DocumentListParams = {}) {
  const { workspaceId } = useSession();
  return useQuery({
    queryKey: documentKeys.list(workspaceId, params),
    queryFn: () => api.documents.list(params),
    enabled: !!workspaceId,
    refetchInterval: (query) =>
      query.state.data?.items.some((d) => ACTIVE_STATUSES.has(d.status)) ? 3000 : false,
  });
}

/** All indexed documents (used for chat / search filters). */
export function useIndexedDocuments() {
  return useDocuments({ status: "indexed", page: 1, page_size: 100 });
}

export function useDocument(id: string | null) {
  const { workspaceId } = useSession();
  return useQuery({
    queryKey: documentKeys.detail(workspaceId, id ?? ""),
    queryFn: () => api.documents.get(id as string),
    enabled: !!workspaceId && !!id,
  });
}

export function useChunk(documentId: string | null, chunkId: string | null) {
  const { workspaceId } = useSession();
  return useQuery({
    queryKey: documentKeys.chunk(workspaceId, documentId ?? "", chunkId ?? ""),
    queryFn: () => api.documents.chunk(documentId as string, chunkId as string),
    enabled: !!workspaceId && !!documentId && !!chunkId,
    staleTime: 5 * 60_000,
  });
}

export function useUploadDocument() {
  const qc = useQueryClient();
  const { workspaceId } = useSession();
  return useMutation({
    mutationFn: ({ file, priority, versionLabel }: { file: File; priority?: number; versionLabel?: string }) =>
      api.documents.upload(file, { priority, version_label: versionLabel }),
    onSettled: () => qc.invalidateQueries({ queryKey: documentKeys.all(workspaceId) }),
  });
}

export function useDeleteDocument() {
  const qc = useQueryClient();
  const { workspaceId } = useSession();
  return useMutation({
    mutationFn: (id: string) => api.documents.remove(id),
    onSettled: () => qc.invalidateQueries({ queryKey: documentKeys.all(workspaceId) }),
  });
}

export function useReindexDocument() {
  const qc = useQueryClient();
  const { workspaceId } = useSession();
  return useMutation({
    mutationFn: (id: string) => api.documents.reindex(id),
    onSettled: () => qc.invalidateQueries({ queryKey: documentKeys.all(workspaceId) }),
  });
}
