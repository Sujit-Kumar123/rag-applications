"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useSession } from "@/hooks/use-session";
import { api } from "@/lib/api";
import type { EvalDatasetCreate, EvalRunRequest, EvalRunStatus } from "@/lib/types";

const ACTIVE: EvalRunStatus[] = ["pending", "running"];

export const evalKeys = {
  all: (ws: string | null) => ["evaluation", ws] as const,
  datasets: (ws: string | null) => ["evaluation", ws, "datasets"] as const,
  runs: (ws: string | null, page: number) => ["evaluation", ws, "runs", page] as const,
  run: (ws: string | null, id: string) => ["evaluation", ws, "run", id] as const,
  metrics: (ws: string | null) => ["evaluation", ws, "metrics"] as const,
};

export function useEvalDatasets() {
  const { workspaceId } = useSession();
  return useQuery({
    queryKey: evalKeys.datasets(workspaceId),
    queryFn: api.evaluation.datasets,
    enabled: !!workspaceId,
  });
}

export function useEvalRuns(page = 1) {
  const { workspaceId } = useSession();
  const qc = useQueryClient();
  return useQuery({
    queryKey: evalKeys.runs(workspaceId, page),
    queryFn: async () => {
      const res = await api.evaluation.results(page, 20);
      // When runs finish, the aggregated metrics may have changed.
      qc.invalidateQueries({ queryKey: evalKeys.metrics(workspaceId) });
      return res;
    },
    enabled: !!workspaceId,
    refetchInterval: (query) =>
      query.state.data?.items.some((r) => ACTIVE.includes(r.status)) ? 4000 : false,
  });
}

export function useEvalRun(id: string | null) {
  const { workspaceId } = useSession();
  return useQuery({
    queryKey: evalKeys.run(workspaceId, id ?? ""),
    queryFn: () => api.evaluation.result(id as string),
    enabled: !!workspaceId && !!id,
    refetchInterval: (query) => (query.state.data && ACTIVE.includes(query.state.data.status) ? 4000 : false),
  });
}

export function useEvalMetrics() {
  const { workspaceId } = useSession();
  return useQuery({
    queryKey: evalKeys.metrics(workspaceId),
    queryFn: api.evaluation.metrics,
    enabled: !!workspaceId,
  });
}

export function useCreateDataset() {
  const qc = useQueryClient();
  const { workspaceId } = useSession();
  return useMutation({
    mutationFn: (body: EvalDatasetCreate) => api.evaluation.createDataset(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: evalKeys.datasets(workspaceId) }),
  });
}

export function useRunEvaluation() {
  const qc = useQueryClient();
  const { workspaceId } = useSession();
  return useMutation({
    mutationFn: (body: EvalRunRequest) => api.evaluation.run(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: evalKeys.all(workspaceId) }),
  });
}
