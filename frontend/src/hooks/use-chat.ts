"use client";

import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useSession } from "@/hooks/use-session";
import { api, errorMessage } from "@/lib/api";
import type {
  ConversationDetail,
  FeedbackRequest,
  MessageOut,
  RAGResponse,
  SearchFilters,
  StageEvent,
} from "@/lib/types";

export const chatKeys = {
  conversations: (ws: string | null) => ["chat", ws, "conversations"] as const,
  conversation: (ws: string | null, id: string) => ["chat", ws, "conversation", id] as const,
};

export function useConversations() {
  const { workspaceId } = useSession();
  return useQuery({
    queryKey: chatKeys.conversations(workspaceId),
    queryFn: () => api.chat.conversations(1, 100),
    enabled: !!workspaceId,
  });
}

export function useConversation(id: string | null) {
  const { workspaceId } = useSession();
  return useQuery({
    queryKey: chatKeys.conversation(workspaceId, id ?? ""),
    queryFn: () => api.chat.conversation(id as string),
    enabled: !!workspaceId && !!id,
  });
}

export function useDeleteConversation() {
  const qc = useQueryClient();
  const { workspaceId } = useSession();
  return useMutation({
    mutationFn: (id: string) => api.chat.deleteConversation(id),
    onSuccess: (_d, id) => {
      qc.removeQueries({ queryKey: chatKeys.conversation(workspaceId, id) });
      qc.invalidateQueries({ queryKey: chatKeys.conversations(workspaceId) });
    },
  });
}

export function useFeedback() {
  return useMutation({
    mutationFn: ({ messageId, body }: { messageId: string; body: FeedbackRequest }) =>
      api.chat.feedback(messageId, body),
  });
}

// ------------------------------------------------------------------ helpers

/** Fill defaults for a (possibly partial) assistant payload so the UI can rely on the full RAGResponse shape. */
export function normalizeRagResponse(
  payload: Partial<RAGResponse> | null | undefined,
  fallback?: Pick<MessageOut, "content" | "confidence" | "verification_status" | "faithfulness_score" | "id">,
): RAGResponse | null {
  if (!payload && !fallback) return null;
  const p = payload ?? {};
  const verification = p.verification_status ?? fallback?.verification_status;
  if (!verification) return null;
  return {
    answer: p.answer ?? fallback?.content ?? "",
    confidence: p.confidence ?? fallback?.confidence ?? "none",
    verification_status: verification,
    faithfulness_score: p.faithfulness_score ?? fallback?.faithfulness_score ?? 0,
    is_grounded: p.is_grounded ?? false,
    claims: p.claims ?? [],
    citations: p.citations ?? [],
    conflicts: p.conflicts ?? [],
    missing_information: p.missing_information ?? [],
    clarification_question: p.clarification_question ?? null,
    needs_human_review: p.needs_human_review ?? false,
    regenerations: p.regenerations ?? 0,
    transformed_queries: p.transformed_queries ?? [],
    verification_id: p.verification_id ?? null,
    conversation_id: p.conversation_id ?? null,
    message_id: p.message_id ?? fallback?.id ?? null,
    cached: p.cached ?? false,
    timings_ms: p.timings_ms ?? {},
    usage: p.usage ?? {},
  };
}

export interface DisplayMessage {
  key: string;
  role: "user" | "assistant";
  content: string;
  /** Persisted message id (used for feedback). */
  messageId: string | null;
  response: RAGResponse | null;
}

export function toDisplayMessage(m: MessageOut): DisplayMessage {
  return {
    key: m.id,
    role: m.role,
    content: m.content,
    messageId: m.id,
    response: m.role === "assistant" ? normalizeRagResponse(m.payload, m) : null,
  };
}

// ------------------------------------------------------------------ streaming

export interface StreamingTurn {
  id: string;
  question: string;
  stages: StageEvent[];
  answer: string;
  final: RAGResponse | null;
  error: string | null;
  status: "streaming" | "done" | "error";
}

interface SendOptions {
  question: string;
  conversationId: string | null;
  filters?: SearchFilters | null;
  useCache?: boolean;
}

/**
 * Drives POST /chat/stream. Live state lives in `turn`; on `final` the completed
 * exchange is written into the React Query cache for the conversation, so the
 * persisted conversation becomes the single source of truth.
 */
export function useChatStream(onConversationResolved: (conversationId: string) => void) {
  const qc = useQueryClient();
  const { workspaceId } = useSession();
  const [turn, setTurn] = React.useState<StreamingTurn | null>(null);
  const abortRef = React.useRef<AbortController | null>(null);

  const cancel = React.useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setTurn(null);
  }, []);

  React.useEffect(() => () => abortRef.current?.abort(), []);

  const send = React.useCallback(
    async ({ question, conversationId, filters, useCache = true }: SendOptions) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      const id = `turn-${Date.now()}`;
      setTurn({ id, question, stages: [], answer: "", final: null, error: null, status: "streaming" });
      const update = (fn: (t: StreamingTurn) => StreamingTurn) =>
        setTurn((t) => (t && t.id === id ? fn(t) : t));

      let final: RAGResponse | null = null;
      try {
        for await (const ev of api.chat.stream(
          {
            question,
            conversation_id: conversationId,
            filters: filters && (filters.document_ids?.length ?? 0) > 0 ? filters : null,
            use_cache: useCache,
          },
          controller.signal,
        )) {
          if (controller.signal.aborted) return;
          switch (ev.event) {
            case "stage":
              update((t) => ({
                ...t,
                stages: [...t.stages, ev.data],
                // A regeneration discards any previously streamed draft.
                answer: ev.data.stage === "regenerating" ? "" : t.answer,
              }));
              break;
            case "token":
              update((t) => ({ ...t, answer: t.answer + ev.data.text }));
              break;
            case "final":
              final = ev.data;
              update((t) => ({ ...t, final: ev.data, answer: ev.data.answer }));
              break;
            case "error":
              throw new Error(ev.data.detail || "The assistant failed to answer.");
          }
        }
        if (!final) throw new Error("The stream ended before a final answer was received.");
      } catch (err) {
        if (controller.signal.aborted) return;
        update((t) => ({ ...t, status: "error", error: errorMessage(err) }));
        qc.invalidateQueries({ queryKey: chatKeys.conversations(workspaceId) });
        return;
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
      }

      const resolvedId = final.conversation_id ?? conversationId;
      if (resolvedId) {
        const now = new Date().toISOString();
        const userMsg: MessageOut = {
          id: `${id}-user`,
          role: "user",
          content: question,
          confidence: null,
          verification_status: null,
          faithfulness_score: null,
          payload: {},
          created_at: now,
        };
        const assistantMsg: MessageOut = {
          id: final.message_id ?? `${id}-assistant`,
          role: "assistant",
          content: final.answer,
          confidence: final.confidence,
          verification_status: final.verification_status,
          faithfulness_score: final.faithfulness_score,
          payload: { ...final },
          created_at: now,
        };
        const key = chatKeys.conversation(workspaceId, resolvedId);
        qc.setQueryData<ConversationDetail>(key, (prev) =>
          prev
            ? { ...prev, updated_at: now, messages: [...prev.messages, userMsg, assistantMsg] }
            : { id: resolvedId, title: question.slice(0, 80), created_at: now, updated_at: now, messages: [userMsg, assistantMsg] },
        );
        setTurn(null);
        onConversationResolved(resolvedId);
        qc.invalidateQueries({ queryKey: key });
      } else {
        update((t) => ({ ...t, status: "done" }));
      }
      qc.invalidateQueries({ queryKey: chatKeys.conversations(workspaceId) });
    },
    [qc, workspaceId, onConversationResolved],
  );

  return { turn, send, cancel, dismiss: () => setTurn(null) };
}
