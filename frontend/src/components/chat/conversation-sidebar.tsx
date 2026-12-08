"use client";

import * as React from "react";
import { Loader2, MessageSquare, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { useConversations, useDeleteConversation } from "@/hooks/use-chat";
import { errorMessage } from "@/lib/api";
import type { ConversationOut } from "@/lib/types";
import { cn } from "@/lib/utils";

function groupLabel(iso: string): string {
  const d = new Date(iso);
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const t = d.getTime();
  if (t >= startOfToday) return "Today";
  if (t >= startOfToday - 86_400_000) return "Yesterday";
  if (t >= startOfToday - 7 * 86_400_000) return "Previous 7 days";
  return d.toLocaleDateString(undefined, { month: "long", year: "numeric" });
}

export function ConversationSidebar({
  selectedId,
  onSelect,
  onNew,
  className,
}: {
  selectedId: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  className?: string;
}) {
  const conversations = useConversations();
  const del = useDeleteConversation();
  const [toDelete, setToDelete] = React.useState<ConversationOut | null>(null);

  const groups = React.useMemo(() => {
    const out: { label: string; items: ConversationOut[] }[] = [];
    for (const c of conversations.data?.items ?? []) {
      const label = groupLabel(c.updated_at);
      const g = out.find((x) => x.label === label);
      if (g) g.items.push(c);
      else out.push({ label, items: [c] });
    }
    return out;
  }, [conversations.data]);

  return (
    <aside className={cn("bg-muted/30 flex min-h-0 flex-col border-r", className)} aria-label="Conversation history">
      <div className="p-3">
        <Button onClick={onNew} className="w-full justify-start" variant="outline">
          <Plus /> New chat
        </Button>
      </div>
      <ScrollArea className="min-h-0 flex-1">
        <div className="space-y-4 px-2 pb-4">
          {conversations.isPending &&
            Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="mx-1 h-8" />)}
          {conversations.isError && (
            <p className="text-destructive px-2 text-xs">{errorMessage(conversations.error)}</p>
          )}
          {conversations.data && conversations.data.items.length === 0 && (
            <p className="text-muted-foreground px-2 text-xs">No conversations yet.</p>
          )}
          {groups.map((g) => (
            <div key={g.label}>
              <p className="text-muted-foreground px-2 pb-1 text-[0.7rem] font-medium tracking-wide uppercase">{g.label}</p>
              <ul className="space-y-0.5">
                {g.items.map((c) => (
                  <li key={c.id} className="group relative">
                    <button
                      type="button"
                      onClick={() => onSelect(c.id)}
                      aria-current={c.id === selectedId ? "true" : undefined}
                      className={cn(
                        "hover:bg-accent focus-visible:ring-ring/50 flex w-full items-center gap-2 rounded-md px-2 py-1.5 pr-8 text-left text-sm focus-visible:ring-2 focus-visible:outline-none",
                        c.id === selectedId && "bg-accent font-medium",
                      )}
                    >
                      <MessageSquare className="text-muted-foreground size-3.5 shrink-0" />
                      <span className="truncate">{c.title || "Untitled"}</span>
                    </button>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label={`Delete conversation ${c.title}`}
                      className="text-muted-foreground hover:text-destructive absolute top-1/2 right-0.5 size-7 -translate-y-1/2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
                      onClick={() => setToDelete(c)}
                    >
                      {del.isPending && del.variables === c.id ? <Loader2 className="animate-spin" /> : <Trash2 />}
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </ScrollArea>
      <ConfirmDialog
        open={!!toDelete}
        onOpenChange={(o) => !o && setToDelete(null)}
        title="Delete conversation?"
        description={`“${toDelete?.title ?? ""}” and all of its messages will be permanently deleted.`}
        confirmLabel="Delete"
        destructive
        pending={del.isPending}
        onConfirm={() => {
          if (!toDelete) return;
          const id = toDelete.id;
          del.mutate(id, {
            onSuccess: () => {
              toast.success("Conversation deleted");
              setToDelete(null);
              if (id === selectedId) onNew();
            },
            onError: (e) => toast.error(errorMessage(e)),
          });
        }}
      />
    </aside>
  );
}
