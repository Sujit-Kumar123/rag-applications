"use client";

import * as React from "react";
import { Building2, Check, ChevronsUpDown, Loader2, Plus, UserPlus } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAddMember, useCreateWorkspace } from "@/hooks/use-auth";
import { useSession } from "@/hooks/use-session";
import { errorMessage } from "@/lib/api";
import type { WorkspaceRole } from "@/lib/types";

export function CreateWorkspaceForm({ onDone }: { onDone?: () => void }) {
  const [name, setName] = React.useState("");
  const create = useCreateWorkspace();
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!name.trim()) return;
        create.mutate(
          { name: name.trim() },
          {
            onSuccess: (ws) => {
              toast.success(`Workspace "${ws.name}" created`);
              setName("");
              onDone?.();
            },
            onError: (err) => toast.error(errorMessage(err)),
          },
        );
      }}
    >
      <div className="space-y-2">
        <Label htmlFor="ws-name">Workspace name</Label>
        <Input
          id="ws-name"
          value={name}
          maxLength={200}
          required
          onChange={(e) => setName(e.target.value)}
          placeholder="e.g. Legal, HR policies"
        />
      </div>
      <Button type="submit" disabled={create.isPending || !name.trim()} className="w-full sm:w-auto">
        {create.isPending && <Loader2 className="animate-spin" />}
        Create workspace
      </Button>
    </form>
  );
}

function InviteMemberDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { workspace } = useSession();
  const addMember = useAddMember();
  const [email, setEmail] = React.useState("");
  const [role, setRole] = React.useState<WorkspaceRole>("viewer");

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add member</DialogTitle>
          <DialogDescription>Give an existing user access to “{workspace?.name}”.</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (!workspace) return;
            addMember.mutate(
              { workspaceId: workspace.id, body: { email: email.trim(), role } },
              {
                onSuccess: () => {
                  toast.success(`${email} added as ${role}`);
                  setEmail("");
                  onOpenChange(false);
                },
                onError: (err) => toast.error(errorMessage(err)),
              },
            );
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="member-email">Email</Label>
            <Input id="member-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="member-role">Role</Label>
            <Select value={role} onValueChange={(v) => setRole(v as WorkspaceRole)}>
              <SelectTrigger id="member-role" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="viewer">Viewer — read & chat</SelectItem>
                <SelectItem value="editor">Editor — manage documents</SelectItem>
                <SelectItem value="owner">Owner — full control</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <DialogFooter>
            <Button type="submit" disabled={addMember.isPending}>
              {addMember.isPending && <Loader2 className="animate-spin" />}
              Add member
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function WorkspaceSwitcher() {
  const { workspaces, workspace, selectWorkspace, workspaceRole } = useSession();
  const [createOpen, setCreateOpen] = React.useState(false);
  const [inviteOpen, setInviteOpen] = React.useState(false);

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm" className="max-w-[14rem] justify-between gap-2" aria-label="Switch workspace">
            <Building2 className="text-muted-foreground" />
            <span className="truncate">{workspace?.name ?? "Select workspace"}</span>
            <ChevronsUpDown className="text-muted-foreground" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-64">
          <DropdownMenuLabel className="text-muted-foreground text-xs">Workspaces</DropdownMenuLabel>
          {workspaces.map((w) => (
            <DropdownMenuItem key={w.id} onSelect={() => selectWorkspace(w.id)} className="justify-between">
              <span className="flex min-w-0 items-center gap-2">
                <Check className={w.id === workspace?.id ? "opacity-100" : "opacity-0"} />
                <span className="truncate">{w.name}</span>
              </span>
              {w.role && (
                <Badge variant="muted" className="capitalize">
                  {w.role}
                </Badge>
              )}
            </DropdownMenuItem>
          ))}
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setCreateOpen(true)}>
            <Plus /> New workspace
          </DropdownMenuItem>
          {workspaceRole === "owner" && (
            <DropdownMenuItem onSelect={() => setInviteOpen(true)}>
              <UserPlus /> Add member…
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>New workspace</DialogTitle>
            <DialogDescription>Workspaces isolate documents, conversations and evaluations.</DialogDescription>
          </DialogHeader>
          <CreateWorkspaceForm onDone={() => setCreateOpen(false)} />
        </DialogContent>
      </Dialog>
      <InviteMemberDialog open={inviteOpen} onOpenChange={setInviteOpen} />
    </>
  );
}
