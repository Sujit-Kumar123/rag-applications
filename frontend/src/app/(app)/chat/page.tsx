"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertTriangle, ArrowUp, History, Loader2, ShieldCheck, Square, User } from "lucide-react";

import { AnswerContent } from "@/components/chat/answer-content";
import { AssistantMessageBody } from "@/components/chat/assistant-message";
import { ConversationSidebar } from "@/components/chat/conversation-sidebar";
import { DocumentFilter } from "@/components/chat/document-filter";
import { SourceViewerProvider } from "@/components/chat/source-viewer";
import { StageProgress } from "@/components/chat/stage-progress";
import { ErrorState } from "@/components/shared/error-state";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { type DisplayMessage, toDisplayMessage, useChatStream, useConversation } from "@/hooks/use-chat";
import type { RAGResponse } from "@/lib/types";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function UserBubble({ content }: { content: string }) {
  return (
    <div className="flex justify-end gap-3">
      <div className="bg-primary text-primary-foreground max-w-[85%] rounded-2xl rounded-tr-sm px-4 py-2.5 text-sm whitespace-pre-wrap">
        {content}
      </div>
      <div className="bg-muted grid size-8 shrink-0 place-items-center rounded-full" aria-hidden>
        <User className="size-4" />
      </div>
    </div>
  );
}

function AssistantShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex gap-3">
      <div className="bg-primary/10 text-primary grid size-8 shrink-0 place-items-center rounded-full" aria-hidden>
        <ShieldCheck className="size-4" />
      </div>
      <div className="bg-card min-w-0 flex-1 rounded-2xl rounded-tl-sm border p-4 shadow-xs">{children}</div>
    </div>
  );
}

function AssistantMessage({ message }: { message: DisplayMessage }) {
  return (
    <AssistantShell>
      {message.response ? (
        <AssistantMessageBody
          response={message.response}
          messageId={message.messageId && UUID_RE.test(message.messageId) ? message.messageId : null}
        />
      ) : (
        <AnswerContent text={message.content} citations={[]} />
      )}
    </AssistantShell>
  );
}

function EmptyChat() {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 py-16 text-center">
      <div className="bg-primary/10 text-primary grid size-12 place-items-center rounded-full">
        <ShieldCheck className="size-6" />
      </div>
      <h2 className="text-lg font-semibold">Ask your documents anything</h2>
      <p className="text-muted-foreground text-sm">
        Every answer is checked claim-by-claim against the retrieved sources. You will see what is verified, what is
        uncertain, and exactly where each fact came from.
      </p>
    </div>
  );
}

function ChatView() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const selectedId = searchParams.get("c");

  const [input, setInput] = React.useState("");
  const [documentIds, setDocumentIds] = React.useState<string[]>([]);
  const [useCache, setUseCache] = React.useState(true);
  const [historyOpen, setHistoryOpen] = React.useState(false);
  const scrollRef = React.useRef<HTMLDivElement>(null);
  const textareaRef = React.useRef<HTMLTextAreaElement>(null);

  const onResolved = React.useCallback(
    (id: string) => {
      if (id !== new URLSearchParams(window.location.search).get("c")) router.replace(`/chat?c=${id}`);
    },
    [router],
  );
  const { turn, send, cancel, dismiss } = useChatStream(onResolved);
  const conversation = useConversation(selectedId);

  const messages = React.useMemo(
    () => (selectedId ? (conversation.data?.messages ?? []).map(toDisplayMessage) : []),
    [selectedId, conversation.data],
  );
  const streaming = turn?.status === "streaming";

  // Keep the newest content in view.
  React.useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [messages.length, turn?.answer, turn?.stages.length, turn?.status]);

  const selectConversation = (id: string | null) => {
    cancel();
    setHistoryOpen(false);
    router.replace(id ? `/chat?c=${id}` : "/chat");
    textareaRef.current?.focus();
  };

  const submit = (question?: string) => {
    const q = (question ?? input).trim();
    if (!q || streaming) return;
    setInput("");
    void send({
      question: q,
      conversationId: selectedId,
      filters: documentIds.length ? { document_ids: documentIds } : null,
      useCache,
    });
  };

  const sidebar = (
    <ConversationSidebar
      selectedId={selectedId}
      onSelect={(id) => selectConversation(id)}
      onNew={() => selectConversation(null)}
      className="h-full"
    />
  );

  const finalWithoutConversation: RAGResponse | null = turn?.status === "done" ? turn.final : null;

  return (
    <SourceViewerProvider>
      <div className="flex h-full min-h-0">
        <div className="hidden w-72 shrink-0 md:block">{sidebar}</div>
        <Sheet open={historyOpen} onOpenChange={setHistoryOpen}>
          <SheetContent side="left" className="w-80 p-0">
            <SheetTitle className="sr-only">Conversation history</SheetTitle>
            {sidebar}
          </SheetContent>
        </Sheet>

        <section className="flex min-w-0 flex-1 flex-col" aria-label="Chat">
          <div className="flex items-center gap-2 border-b px-4 py-2">
            <Button variant="ghost" size="icon-sm" className="md:hidden" onClick={() => setHistoryOpen(true)} aria-label="Show history">
              <History />
            </Button>
            <h1 className="min-w-0 flex-1 truncate text-sm font-medium">
              {selectedId ? (conversation.data?.title ?? "Conversation") : "New conversation"}
            </h1>
            <DocumentFilter value={documentIds} onChange={setDocumentIds} />
          </div>

          <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto">
            <div className="mx-auto max-w-3xl space-y-6 px-4 py-6">
              {selectedId && conversation.isPending && !turn && (
                <div className="space-y-4">
                  <Skeleton className="ml-auto h-10 w-2/3" />
                  <Skeleton className="h-32 w-full" />
                </div>
              )}
              {selectedId && conversation.isError && (
                <ErrorState error={conversation.error} onRetry={() => conversation.refetch()} />
              )}
              {!selectedId && !turn && <EmptyChat />}

              {messages.map((m) =>
                m.role === "user" ? <UserBubble key={m.key} content={m.content} /> : <AssistantMessage key={m.key} message={m} />,
              )}

              {turn && (
                <>
                  <UserBubble content={turn.question} />
                  <AssistantShell>
                    {finalWithoutConversation ? (
                      <AssistantMessageBody
                        response={finalWithoutConversation}
                        messageId={
                          finalWithoutConversation.message_id && UUID_RE.test(finalWithoutConversation.message_id)
                            ? finalWithoutConversation.message_id
                            : null
                        }
                      />
                    ) : (
                      <div className="space-y-3">
                        <StageProgress stages={turn.stages} done={turn.status !== "streaming"} />
                        {turn.answer && (
                          <AnswerContent text={turn.answer} citations={turn.final?.citations ?? []} streaming={streaming} />
                        )}
                        {streaming && !turn.answer && (
                          <p className="text-muted-foreground flex items-center gap-2 text-xs">
                            <Loader2 className="size-3 animate-spin" /> The answer is shown only after it passes verification.
                          </p>
                        )}
                        {turn.status === "error" && (
                          <div role="alert" className="border-destructive/30 bg-destructive/5 flex flex-wrap items-center gap-2 rounded-md border p-3 text-sm">
                            <AlertTriangle className="text-destructive size-4" />
                            <span className="flex-1">{turn.error}</span>
                            <Button size="sm" variant="outline" onClick={() => { const q = turn.question; dismiss(); submit(q); }}>
                              Retry
                            </Button>
                            <Button size="sm" variant="ghost" onClick={dismiss}>
                              Dismiss
                            </Button>
                          </div>
                        )}
                      </div>
                    )}
                  </AssistantShell>
                </>
              )}
            </div>
          </div>

          <div className="border-t p-3">
            <form
              className="mx-auto max-w-3xl"
              onSubmit={(e) => {
                e.preventDefault();
                submit();
              }}
            >
              <div className="bg-background focus-within:ring-ring/50 focus-within:border-ring rounded-xl border shadow-xs focus-within:ring-[3px]">
                <Textarea
                  ref={textareaRef}
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      submit();
                    }
                  }}
                  maxLength={4000}
                  rows={1}
                  placeholder="Ask a question about your documents…"
                  aria-label="Question"
                  className="max-h-48 min-h-12 resize-none border-0 shadow-none focus-visible:ring-0 dark:bg-transparent"
                />
                <div className="flex items-center justify-between gap-2 px-3 pb-2">
                  <div className="flex items-center gap-2">
                    <Switch id="use-cache" checked={useCache} onCheckedChange={setUseCache} />
                    <Label htmlFor="use-cache" className="text-muted-foreground text-xs font-normal">
                      Use answer cache
                    </Label>
                  </div>
                  {streaming ? (
                    <Button type="button" size="sm" variant="outline" onClick={cancel}>
                      <Square className="fill-current" /> Stop
                    </Button>
                  ) : (
                    <Button type="submit" size="icon-sm" disabled={!input.trim()} aria-label="Send">
                      <ArrowUp />
                    </Button>
                  )}
                </div>
              </div>
              <p className="text-muted-foreground mt-1.5 text-center text-[0.7rem]">
                Answers are generated from your workspace documents and verified against them. Enter to send, Shift+Enter for a new line.
              </p>
            </form>
          </div>
        </section>
      </div>
    </SourceViewerProvider>
  );
}

export default function ChatPage() {
  return (
    <React.Suspense
      fallback={
        <div className="flex h-full items-center justify-center">
          <Loader2 className="text-muted-foreground size-5 animate-spin" />
        </div>
      }
    >
      <ChatView />
    </React.Suspense>
  );
}
