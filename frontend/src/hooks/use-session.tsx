"use client";

import * as React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api";
import {
  clearToken,
  getToken,
  getWorkspaceId,
  setToken as persistToken,
  setWorkspaceId as persistWorkspaceId,
  subscribeStorage,
} from "@/lib/storage";
import type { MeResponse, UserOut, WorkspaceOut, WorkspaceRole } from "@/lib/types";

interface SessionContextValue {
  /** False during SSR / before localStorage has been read. */
  hydrated: boolean;
  token: string | null;
  me: MeResponse | undefined;
  user: UserOut | undefined;
  isLoading: boolean;
  isError: boolean;
  error: unknown;
  workspaces: WorkspaceOut[];
  /** Selected workspace id; null until a valid workspace is selected and persisted. */
  workspaceId: string | null;
  workspace: WorkspaceOut | undefined;
  workspaceRole: WorkspaceRole | null;
  isAdmin: boolean;
  /** Workspace editors/owners can upload, delete, reindex and run evaluations. */
  canEdit: boolean;
  signIn: (token: string) => void;
  signOut: () => void;
  selectWorkspace: (id: string) => void;
  refetchMe: () => Promise<unknown>;
}

const SessionContext = React.createContext<SessionContextValue | null>(null);

const subscribeNoop = () => () => undefined;

export const meQueryKey = ["auth", "me"] as const;

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const hydrated = React.useSyncExternalStore(
    subscribeNoop,
    () => true,
    () => false,
  );
  const token = React.useSyncExternalStore(subscribeStorage, getToken, () => null);
  const storedWorkspaceId = React.useSyncExternalStore(subscribeStorage, getWorkspaceId, () => null);

  const meQuery = useQuery({
    queryKey: [...meQueryKey, token],
    queryFn: api.auth.me,
    enabled: !!token,
    staleTime: 60_000,
  });

  const workspaces = React.useMemo(() => meQuery.data?.workspaces ?? [], [meQuery.data]);

  const effectiveWorkspaceId = React.useMemo(() => {
    if (workspaces.length === 0) return null;
    if (storedWorkspaceId && workspaces.some((w) => w.id === storedWorkspaceId)) return storedWorkspaceId;
    return workspaces[0].id;
  }, [workspaces, storedWorkspaceId]);

  // Keep the persisted workspace (read by the API client for X-Workspace-ID) in sync.
  React.useEffect(() => {
    if (meQuery.data && effectiveWorkspaceId !== storedWorkspaceId) {
      persistWorkspaceId(effectiveWorkspaceId);
    }
  }, [meQuery.data, effectiveWorkspaceId, storedWorkspaceId]);

  const workspaceId = effectiveWorkspaceId && effectiveWorkspaceId === storedWorkspaceId ? effectiveWorkspaceId : null;
  const workspace = workspaces.find((w) => w.id === workspaceId);
  const workspaceRole = (workspace?.role ?? null) as WorkspaceRole | null;
  const user = meQuery.data?.user;
  const isAdmin = user?.role === "admin";
  // A null workspace role (not reported) is treated as editable; the API enforces permissions anyway.
  const canEdit = workspaceRole !== "viewer";

  const signIn = React.useCallback(
    (newToken: string) => {
      queryClient.clear();
      persistToken(newToken);
    },
    [queryClient],
  );

  const signOut = React.useCallback(() => {
    clearToken();
    queryClient.clear();
  }, [queryClient]);

  const selectWorkspace = React.useCallback((id: string) => {
    persistWorkspaceId(id);
  }, []);

  const value: SessionContextValue = {
    hydrated,
    token,
    me: meQuery.data,
    user,
    isLoading: !!token && meQuery.isPending,
    isError: meQuery.isError,
    error: meQuery.error,
    workspaces,
    workspaceId,
    workspace,
    workspaceRole,
    isAdmin,
    canEdit,
    signIn,
    signOut,
    selectWorkspace,
    refetchMe: meQuery.refetch,
  };

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const ctx = React.useContext(SessionContext);
  if (!ctx) throw new Error("useSession must be used within <SessionProvider>");
  return ctx;
}
