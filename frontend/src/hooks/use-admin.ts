"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useSession } from "@/hooks/use-session";
import { api } from "@/lib/api";
import type { UserRoleUpdate } from "@/lib/types";

export const adminKeys = {
  stats: ["admin", "stats"] as const,
  users: ["admin", "users"] as const,
  audit: (page: number) => ["admin", "audit", page] as const,
  reviews: ["admin", "reviews"] as const,
};

export function useAdminStats() {
  const { isAdmin } = useSession();
  return useQuery({ queryKey: adminKeys.stats, queryFn: api.admin.stats, enabled: isAdmin });
}

export function useAdminUsers() {
  const { isAdmin } = useSession();
  return useQuery({ queryKey: adminKeys.users, queryFn: api.admin.users, enabled: isAdmin });
}

export function useAuditLogs(page: number) {
  const { isAdmin } = useSession();
  return useQuery({
    queryKey: adminKeys.audit(page),
    queryFn: () => api.admin.auditLogs(page, 25),
    enabled: isAdmin,
    placeholderData: (prev) => prev,
  });
}

export function useReviewQueue() {
  const { isAdmin } = useSession();
  return useQuery({ queryKey: adminKeys.reviews, queryFn: api.admin.reviews, enabled: isAdmin });
}

export function useUpdateUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: UserRoleUpdate }) => api.admin.updateUser(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: adminKeys.users }),
  });
}
