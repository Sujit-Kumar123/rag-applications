"use client";

import * as React from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Building2,
  FileText,
  Layers,
  MessageSquare,
  ShieldAlert,
  ThumbsDown,
  ThumbsUp,
  Users,
} from "lucide-react";
import { toast } from "sonner";

import { VERIFICATION_META } from "@/components/chat/verification-badge";
import { EmptyState, ErrorState } from "@/components/shared/error-state";
import { PageHeader } from "@/components/shared/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAdminStats, useAdminUsers, useAuditLogs, useReviewQueue, useUpdateUser } from "@/hooks/use-admin";
import { useSession } from "@/hooks/use-session";
import { errorMessage } from "@/lib/api";
import type { AdminStats, UserRole, VerificationStatus } from "@/lib/types";
import { formatDate, formatNumber, formatPercent, humanize } from "@/lib/utils";

function StatCard({
  label,
  value,
  icon: Icon,
  sub,
}: {
  label: string;
  value: React.ReactNode;
  icon: React.ComponentType<{ className?: string }>;
  sub?: React.ReactNode;
}) {
  return (
    <Card className="gap-2 py-4">
      <CardContent className="px-4">
        <div className="text-muted-foreground flex items-center justify-between text-sm">
          {label}
          <Icon className="size-4" />
        </div>
        <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
        {sub && <div className="text-muted-foreground mt-1 text-xs">{sub}</div>}
      </CardContent>
    </Card>
  );
}

function Distribution({ title, data, labels }: { title: string; data: Record<string, number>; labels?: (k: string) => string }) {
  const total = Object.values(data).reduce((a, b) => a + b, 0);
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1]);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{title}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {entries.length === 0 && <p className="text-muted-foreground text-sm">No data yet.</p>}
        {entries.map(([k, v]) => (
          <div key={k} className="space-y-1">
            <div className="flex justify-between text-sm">
              <span>{labels ? labels(k) : humanize(k)}</span>
              <span className="text-muted-foreground tabular-nums">
                {v} · {total ? formatPercent(v / total) : "—"}
              </span>
            </div>
            <div className="bg-muted h-1.5 overflow-hidden rounded-full">
              <div className="bg-primary h-full rounded-full" style={{ width: `${total ? (v / total) * 100 : 0}%` }} />
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function StatsSection({ stats }: { stats: AdminStats }) {
  const fbTotal = stats.feedback_positive + stats.feedback_negative;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <StatCard label="Users" value={formatNumber(stats.users)} icon={Users} />
        <StatCard label="Workspaces" value={formatNumber(stats.workspaces)} icon={Building2} />
        <StatCard label="Documents" value={formatNumber(stats.documents)} icon={FileText} sub={`${formatNumber(stats.chunks)} chunks`} />
        <StatCard
          label="Conversations"
          value={formatNumber(stats.conversations)}
          icon={MessageSquare}
          sub={`${formatNumber(stats.messages)} messages`}
        />
        <StatCard label="Avg faithfulness" value={formatPercent(stats.avg_faithfulness, 1)} icon={Layers} />
        <StatCard label="Abstention rate" value={formatPercent(stats.abstention_rate, 1)} icon={ShieldAlert} />
        <StatCard label="Needs review" value={formatNumber(stats.needs_review)} icon={AlertTriangle} />
        <StatCard
          label="Feedback"
          value={
            <span className="flex items-center gap-3 text-xl">
              <span className="inline-flex items-center gap-1 text-emerald-600">
                <ThumbsUp className="size-4" /> {stats.feedback_positive}
              </span>
              <span className="inline-flex items-center gap-1 text-red-600">
                <ThumbsDown className="size-4" /> {stats.feedback_negative}
              </span>
            </span>
          }
          icon={ThumbsUp}
          sub={fbTotal ? `${formatPercent(stats.feedback_positive / fbTotal)} positive` : "No feedback yet"}
        />
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <Distribution
          title="Answers by verification status"
          data={stats.verification_by_status}
          labels={(k) => VERIFICATION_META[k as VerificationStatus]?.label ?? humanize(k)}
        />
        <Distribution title="Documents by status" data={stats.documents_by_status} />
      </div>
    </div>
  );
}

function UsersTable() {
  const users = useAdminUsers();
  const update = useUpdateUser();
  const { user: me } = useSession();

  if (users.isPending) return <Skeleton className="h-40 w-full" />;
  if (users.isError) return <ErrorState error={users.error} onRetry={() => users.refetch()} />;

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>User</TableHead>
          <TableHead>Role</TableHead>
          <TableHead>Active</TableHead>
          <TableHead className="hidden md:table-cell">Joined</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {users.data.map((u) => {
          const self = u.id === me?.id;
          const busy = update.isPending && update.variables?.id === u.id;
          return (
            <TableRow key={u.id}>
              <TableCell>
                <div className="font-medium">{u.full_name || u.email}</div>
                {u.full_name && <div className="text-muted-foreground text-xs">{u.email}</div>}
              </TableCell>
              <TableCell>
                <Select
                  value={u.role}
                  disabled={self || busy}
                  onValueChange={(role) =>
                    update.mutate(
                      { id: u.id, body: { role: role as UserRole } },
                      {
                        onSuccess: () => toast.success(`${u.email} is now ${role}`),
                        onError: (e) => toast.error(errorMessage(e)),
                      },
                    )
                  }
                >
                  <SelectTrigger size="sm" className="w-28" aria-label={`Role for ${u.email}`}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="user">User</SelectItem>
                    <SelectItem value="admin">Admin</SelectItem>
                  </SelectContent>
                </Select>
              </TableCell>
              <TableCell>
                <Switch
                  checked={u.is_active}
                  disabled={self || busy}
                  aria-label={`${u.is_active ? "Deactivate" : "Activate"} ${u.email}`}
                  onCheckedChange={(active) =>
                    update.mutate(
                      { id: u.id, body: { role: u.role, is_active: active } },
                      {
                        onSuccess: () => toast.success(`${u.email} ${active ? "activated" : "deactivated"}`),
                        onError: (e) => toast.error(errorMessage(e)),
                      },
                    )
                  }
                />
              </TableCell>
              <TableCell className="text-muted-foreground hidden text-xs md:table-cell">{formatDate(u.created_at)}</TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

function ReviewQueue() {
  const reviews = useReviewQueue();
  if (reviews.isPending) return <Skeleton className="h-40 w-full" />;
  if (reviews.isError) return <ErrorState error={reviews.error} onRetry={() => reviews.refetch()} />;
  if (reviews.data.length === 0)
    return <EmptyState icon={ShieldAlert} title="Review queue is empty" description="No answers are currently flagged for human review." />;
  return (
    <ul className="space-y-3">
      {reviews.data.map((r) => {
        const meta = VERIFICATION_META[r.status as VerificationStatus];
        return (
          <li key={r.id} className="space-y-2 rounded-lg border p-4">
            <div className="flex flex-wrap items-center gap-2">
              {meta ? <Badge variant={meta.variant}>{meta.label}</Badge> : <Badge variant="muted">{humanize(r.status)}</Badge>}
              {r.confidence && <Badge variant="outline">{humanize(String(r.confidence))} confidence</Badge>}
              <span className="text-muted-foreground text-xs">Faithfulness {formatPercent(r.faithfulness_score)}</span>
              <span className="text-muted-foreground ml-auto text-xs">{formatDate(r.created_at)}</span>
            </div>
            <p className="text-sm font-medium">{r.question}</p>
            <p className="text-muted-foreground line-clamp-4 text-sm whitespace-pre-wrap">{r.answer}</p>
          </li>
        );
      })}
    </ul>
  );
}

function AuditLog() {
  const [page, setPage] = React.useState(1);
  const logs = useAuditLogs(page);
  if (logs.isPending) return <Skeleton className="h-40 w-full" />;
  if (logs.isError) return <ErrorState error={logs.error} onRetry={() => logs.refetch()} />;
  const pages = Math.max(1, Math.ceil(logs.data.total / logs.data.page_size));
  return (
    <div className="space-y-2">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Time</TableHead>
            <TableHead>Action</TableHead>
            <TableHead>Resource</TableHead>
            <TableHead className="hidden md:table-cell">User</TableHead>
            <TableHead className="hidden lg:table-cell">IP</TableHead>
            <TableHead className="hidden xl:table-cell">Details</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {logs.data.items.length === 0 && (
            <TableRow>
              <TableCell colSpan={6} className="text-muted-foreground py-6 text-center">
                No audit events.
              </TableCell>
            </TableRow>
          )}
          {logs.data.items.map((l) => (
            <TableRow key={l.id}>
              <TableCell className="text-xs whitespace-nowrap">{formatDate(l.created_at)}</TableCell>
              <TableCell>
                <Badge variant="outline" className="font-mono">
                  {l.action}
                </Badge>
              </TableCell>
              <TableCell className="text-xs">
                {l.resource_type ?? "—"}
                {l.resource_id && <span className="text-muted-foreground block font-mono text-[0.7rem]">{l.resource_id}</span>}
              </TableCell>
              <TableCell className="text-muted-foreground hidden font-mono text-[0.7rem] md:table-cell">{l.user_id ?? "system"}</TableCell>
              <TableCell className="text-muted-foreground hidden text-xs lg:table-cell">{l.ip_address ?? "—"}</TableCell>
              <TableCell className="text-muted-foreground hidden max-w-xs truncate font-mono text-[0.7rem] xl:table-cell" title={JSON.stringify(l.details, null, 2)}>
                {Object.keys(l.details ?? {}).length ? JSON.stringify(l.details) : "—"}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <div className="flex items-center justify-end gap-2 text-sm">
        <span className="text-muted-foreground">
          Page {page} of {pages}
        </span>
        <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
          Previous
        </Button>
        <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
          Next
        </Button>
      </div>
    </div>
  );
}

export default function AdminPage() {
  const { isAdmin } = useSession();
  const stats = useAdminStats();

  if (!isAdmin) {
    return (
      <div className="mx-auto max-w-lg p-6">
        <EmptyState icon={ShieldAlert} title="Administrators only" description="You do not have permission to view this page.">
          <Button asChild variant="outline" size="sm" className="mt-2">
            <Link href="/chat">Back to chat</Link>
          </Button>
        </EmptyState>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-4 md:p-6">
      <PageHeader title="Administration" description="Platform-wide health, users, review queue and audit trail." />
      {stats.isPending ? (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      ) : stats.isError ? (
        <ErrorState error={stats.error} onRetry={() => stats.refetch()} />
      ) : (
        <StatsSection stats={stats.data} />
      )}

      <Tabs defaultValue="reviews">
        <TabsList>
          <TabsTrigger value="reviews">
            Review queue
            {stats.data && stats.data.needs_review > 0 && <Badge variant="warning">{stats.data.needs_review}</Badge>}
          </TabsTrigger>
          <TabsTrigger value="users">Users</TabsTrigger>
          <TabsTrigger value="audit">Audit log</TabsTrigger>
        </TabsList>
        <TabsContent value="reviews">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Answers needing human review</CardTitle>
              <CardDescription>Low-faithfulness or conflicting answers flagged by the verifier.</CardDescription>
            </CardHeader>
            <CardContent>
              <ReviewQueue />
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="users">
          <Card className="py-2">
            <CardContent className="px-2">
              <UsersTable />
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="audit">
          <Card className="py-2">
            <CardContent className="px-2">
              <AuditLog />
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}
