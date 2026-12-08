import {
  AlertOctagon,
  AlertTriangle,
  CheckCircle2,
  CircleHelp,
  CircleSlash,
  GitCompareArrows,
  type LucideIcon,
  XCircle,
} from "lucide-react";

import { Badge, type BadgeVariant } from "@/components/ui/badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { ClaimStatus, ConfidenceLevel, VerificationStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

interface StatusMeta {
  label: string;
  variant: BadgeVariant;
  icon: LucideIcon;
  description: string;
}

export const VERIFICATION_META: Record<VerificationStatus, StatusMeta> = {
  verified: {
    label: "Verified",
    variant: "success",
    icon: CheckCircle2,
    description: "Every claim in the answer is supported by the cited sources.",
  },
  partially_supported: {
    label: "Partially supported",
    variant: "warning",
    icon: AlertTriangle,
    description: "Some claims are only partially supported by the sources. Review the claims panel.",
  },
  insufficient_evidence: {
    label: "Insufficient evidence",
    variant: "muted",
    icon: CircleHelp,
    description: "The knowledge base does not contain enough evidence to answer confidently.",
  },
  conflicting_sources: {
    label: "Conflicting sources",
    variant: "orange",
    icon: GitCompareArrows,
    description: "Sources disagree on this question. See the conflicts panel for both sides.",
  },
  rejected: {
    label: "Rejected",
    variant: "danger",
    icon: XCircle,
    description: "The draft answer failed verification and was rejected.",
  },
};

export function VerificationBadge({ status, className }: { status: VerificationStatus; className?: string }) {
  const meta = VERIFICATION_META[status] ?? VERIFICATION_META.insufficient_evidence;
  const Icon = meta.icon;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant={meta.variant} className={cn("cursor-help text-xs", className)} tabIndex={0}>
          <Icon aria-hidden />
          {meta.label}
        </Badge>
      </TooltipTrigger>
      <TooltipContent>{meta.description}</TooltipContent>
    </Tooltip>
  );
}

const CONFIDENCE_META: Record<ConfidenceLevel, { label: string; variant: BadgeVariant }> = {
  high: { label: "High confidence", variant: "info" },
  low: { label: "Low confidence", variant: "warning" },
  none: { label: "No confidence", variant: "muted" },
};

export function ConfidenceBadge({ level }: { level: ConfidenceLevel }) {
  const meta = CONFIDENCE_META[level] ?? CONFIDENCE_META.none;
  return <Badge variant={meta.variant}>{meta.label}</Badge>;
}

export const CLAIM_META: Record<ClaimStatus, StatusMeta> = {
  supported: { label: "Supported", variant: "success", icon: CheckCircle2, description: "Backed by evidence." },
  partially_supported: {
    label: "Partially supported",
    variant: "warning",
    icon: AlertTriangle,
    description: "Evidence covers only part of the claim.",
  },
  unsupported: { label: "Unsupported", variant: "muted", icon: CircleSlash, description: "No supporting evidence." },
  contradicted: { label: "Contradicted", variant: "danger", icon: AlertOctagon, description: "Evidence contradicts this claim." },
};

export function ClaimStatusBadge({ status }: { status: ClaimStatus }) {
  const meta = CLAIM_META[status] ?? CLAIM_META.unsupported;
  const Icon = meta.icon;
  return (
    <Badge variant={meta.variant}>
      <Icon aria-hidden />
      {meta.label}
    </Badge>
  );
}

export function faithfulnessColor(score: number): string {
  if (score >= 0.85) return "bg-emerald-500";
  if (score >= 0.6) return "bg-amber-500";
  return "bg-red-500";
}
