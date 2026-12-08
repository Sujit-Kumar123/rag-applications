"use client";

import * as React from "react";
import { Loader2, ThumbsDown, ThumbsUp } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover";
import { Textarea } from "@/components/ui/textarea";
import { useFeedback } from "@/hooks/use-chat";
import { errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";

export function FeedbackControls({ messageId }: { messageId: string }) {
  const feedback = useFeedback();
  const [rating, setRating] = React.useState<-1 | 1 | null>(null);
  const [open, setOpen] = React.useState(false);
  const [comment, setComment] = React.useState("");
  const [pendingRating, setPendingRating] = React.useState<-1 | 1>(1);

  const submit = (value: -1 | 1, text?: string) => {
    feedback.mutate(
      { messageId, body: { rating: value, comment: text?.trim() || null } },
      {
        onSuccess: () => {
          setRating(value);
          setOpen(false);
          setComment("");
          toast.success("Thanks for the feedback");
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  };

  const button = (value: -1 | 1) => {
    const Icon = value === 1 ? ThumbsUp : ThumbsDown;
    return (
      <Button
          variant="ghost"
          size="icon-sm"
          aria-label={value === 1 ? "Helpful" : "Not helpful"}
          aria-pressed={rating === value}
          onClick={() => {
            setPendingRating(value);
            setOpen(true);
          }}
          className={cn(
            rating === value && value === 1 && "text-emerald-600",
            rating === value && value === -1 && "text-red-600",
          )}
        >
          <Icon className={cn(rating === value && "fill-current")} />
        </Button>
    );
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverAnchor asChild>
        <div className="flex items-center">
          {button(1)}
          {button(-1)}
        </div>
      </PopoverAnchor>
      <PopoverContent align="start" className="w-80 space-y-3">
        <p className="text-sm font-medium">{pendingRating === 1 ? "What was helpful?" : "What went wrong?"}</p>
        <Textarea
          value={comment}
          maxLength={2000}
          onChange={(e) => setComment(e.target.value)}
          placeholder="Optional comment"
          aria-label="Feedback comment"
          className="min-h-20"
        />
        <div className="flex justify-end gap-2">
          <Button variant="ghost" size="sm" onClick={() => submit(pendingRating)} disabled={feedback.isPending}>
            Skip comment
          </Button>
          <Button size="sm" onClick={() => submit(pendingRating, comment)} disabled={feedback.isPending}>
            {feedback.isPending && <Loader2 className="animate-spin" />}
            Send
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
