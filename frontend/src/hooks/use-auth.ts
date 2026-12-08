"use client";

import { useMutation } from "@tanstack/react-query";

import { useSession } from "@/hooks/use-session";
import { api } from "@/lib/api";
import type { LoginRequest, MemberAdd, RegisterRequest, WorkspaceCreate } from "@/lib/types";

export function useLogin() {
  const { signIn } = useSession();
  return useMutation({
    mutationFn: (body: LoginRequest) => api.auth.login(body),
    onSuccess: (res) => signIn(res.access_token),
  });
}

export function useRegister() {
  const { signIn } = useSession();
  return useMutation({
    mutationFn: (body: RegisterRequest) => api.auth.register(body),
    onSuccess: (res) => signIn(res.access_token),
  });
}

export function useCreateWorkspace() {
  const { refetchMe, selectWorkspace } = useSession();
  return useMutation({
    mutationFn: (body: WorkspaceCreate) => api.auth.createWorkspace(body),
    onSuccess: async (ws) => {
      await refetchMe();
      selectWorkspace(ws.id);
    },
  });
}

export function useAddMember() {
  return useMutation({
    mutationFn: ({ workspaceId, body }: { workspaceId: string; body: MemberAdd }) =>
      api.auth.addMember(workspaceId, body),
  });
}
