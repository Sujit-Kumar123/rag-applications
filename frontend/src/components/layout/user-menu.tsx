"use client";

import { useRouter } from "next/navigation";
import { LogOut, ShieldCheck, User } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useSession } from "@/hooks/use-session";

export function UserMenu() {
  const { user, signOut, isAdmin } = useSession();
  const router = useRouter();
  const initials = (user?.full_name || user?.email || "?")
    .split(/[\s@.]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((s) => s[0]?.toUpperCase())
    .join("");

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" className="rounded-full" aria-label="User menu">
          <span className="bg-primary/10 text-primary grid size-8 place-items-center rounded-full text-xs font-semibold">
            {initials || <User className="size-4" />}
          </span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-60">
        <DropdownMenuLabel className="space-y-0.5">
          <div className="truncate">{user?.full_name || user?.email}</div>
          {user?.full_name && <div className="text-muted-foreground truncate text-xs font-normal">{user.email}</div>}
          {isAdmin && (
            <div className="text-primary flex items-center gap-1 pt-1 text-xs font-normal">
              <ShieldCheck className="size-3" /> Administrator
            </div>
          )}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          variant="destructive"
          onSelect={() => {
            signOut();
            router.replace("/login");
          }}
        >
          <LogOut /> Log out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
