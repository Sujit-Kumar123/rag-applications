"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, Loader2 } from "lucide-react";

import { AppHeader } from "@/components/layout/app-header";
import { Logo } from "@/components/layout/logo";
import { CreateWorkspaceForm } from "@/components/layout/workspace-switcher";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useSession } from "@/hooks/use-session";
import { errorMessage } from "@/lib/api";

function FullScreenMessage({ children }: { children: React.ReactNode }) {
  return <div className="flex min-h-screen flex-col items-center justify-center gap-4 p-6">{children}</div>;
}

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { hydrated, token, me, isLoading, isError, error, workspaces, workspaceId, refetchMe, signOut } = useSession();

  React.useEffect(() => {
    if (hydrated && !token) router.replace("/login");
  }, [hydrated, token, router]);

  if (!hydrated || !token || isLoading) {
    return (
      <FullScreenMessage>
        <Logo />
        <Loader2 className="text-muted-foreground size-5 animate-spin" aria-label="Loading" />
      </FullScreenMessage>
    );
  }

  if (isError || !me) {
    return (
      <FullScreenMessage>
        <AlertTriangle className="text-destructive size-8" />
        <p className="text-muted-foreground max-w-md text-center text-sm">
          Could not load your session: {errorMessage(error)}
        </p>
        <div className="flex gap-2">
          <Button onClick={() => refetchMe()}>Retry</Button>
          <Button
            variant="outline"
            onClick={() => {
              signOut();
              router.replace("/login");
            }}
          >
            Sign out
          </Button>
        </div>
      </FullScreenMessage>
    );
  }

  if (workspaces.length === 0) {
    return (
      <div className="flex min-h-screen flex-col">
        <AppHeader />
        <main className="flex flex-1 items-center justify-center p-6">
          <Card className="w-full max-w-md">
            <CardHeader>
              <CardTitle>Create your first workspace</CardTitle>
              <CardDescription>
                Documents, conversations and evaluations live inside a workspace. You can invite teammates later.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <CreateWorkspaceForm />
            </CardContent>
          </Card>
        </main>
      </div>
    );
  }

  return (
    <div className="flex h-screen flex-col">
      <AppHeader />
      <main className="min-h-0 flex-1 overflow-auto">
        {workspaceId ? (
          // Remount page state when switching workspaces so nothing leaks across tenants.
          <React.Fragment key={workspaceId}>{children}</React.Fragment>
        ) : (
          <div className="flex h-full items-center justify-center">
            <Loader2 className="text-muted-foreground size-5 animate-spin" aria-label="Loading workspace" />
          </div>
        )}
      </main>
    </div>
  );
}
