import { Loader2 } from "lucide-react";

import { Badge, type BadgeVariant } from "@/components/ui/badge";
import type { DocumentStatus, EvalRunStatus } from "@/lib/types";

const DOC_STATUS: Record<DocumentStatus, { label: string; variant: BadgeVariant; spin?: boolean }> = {
  pending: { label: "Pending", variant: "muted", spin: true },
  processing: { label: "Processing", variant: "info", spin: true },
  indexed: { label: "Indexed", variant: "success" },
  failed: { label: "Failed", variant: "danger" },
  deleting: { label: "Deleting", variant: "orange", spin: true },
};

export function DocumentStatusBadge({ status }: { status: DocumentStatus }) {
  const meta = DOC_STATUS[status] ?? { label: status, variant: "muted" as const };
  return (
    <Badge variant={meta.variant}>
      {meta.spin && <Loader2 className="animate-spin" aria-hidden />}
      {meta.label}
    </Badge>
  );
}

const RUN_STATUS: Record<EvalRunStatus, { label: string; variant: BadgeVariant; spin?: boolean }> = {
  pending: { label: "Pending", variant: "muted", spin: true },
  running: { label: "Running", variant: "info", spin: true },
  completed: { label: "Completed", variant: "success" },
  failed: { label: "Failed", variant: "danger" },
};

export function RunStatusBadge({ status }: { status: EvalRunStatus }) {
  const meta = RUN_STATUS[status] ?? { label: status, variant: "muted" as const };
  return (
    <Badge variant={meta.variant}>
      {meta.spin && <Loader2 className="animate-spin" aria-hidden />}
      {meta.label}
    </Badge>
  );
}
