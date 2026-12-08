"use client";

import { useMutation } from "@tanstack/react-query";

import { api } from "@/lib/api";
import type { SearchRequest } from "@/lib/types";

export function useRetrievalSearch() {
  return useMutation({
    mutationFn: (body: SearchRequest) => api.retrieval.search(body),
  });
}
