"use client";

import * as React from "react";
import { Workflow } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  ApiRequestError,
  loadApplicationUser,
  processFlowApiUrl,
  signOut,
  type ApplicationUser,
} from "@/lib/process-flow-api";

type SessionState =
  | { status: "loading" }
  | { status: "signedOut" }
  | { status: "error" }
  | { status: "ready"; user: ApplicationUser };

const SessionContext = React.createContext<{ user: ApplicationUser; onSignedOut: () => void } | null>(null);

export function useApplicationUser() {
  return React.useContext(SessionContext)?.user;
}

export function ApplicationSession({ children }: { children: React.ReactNode }) {
  const [session, setSession] = React.useState<SessionState>({ status: "loading" });
  const [attempt, setAttempt] = React.useState(0);

  React.useEffect(() => {
    const controller = new AbortController();
    void loadApplicationUser(controller.signal).then((user) => {
      if (!controller.signal.aborted) setSession({ status: "ready", user });
    }).catch((error: unknown) => {
      if (controller.signal.aborted) return;
      if (error instanceof ApiRequestError && error.status === 401) {
        setSession({ status: "signedOut" });
      } else {
        setSession({ status: "error" });
      }
    });
    return () => controller.abort();
  }, [attempt]);

  if (session.status === "ready") {
    const value = { user: session.user, onSignedOut: () => setSession({ status: "signedOut" }) };
    return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
  }

  if (session.status === "loading") {
    return (
      <main className="grid min-h-screen place-items-center bg-background p-5 text-muted-foreground">
        <p role="status" className="text-sm">Loading Process Flow…</p>
      </main>
    );
  }

  return (
    <main className="grid min-h-screen place-items-center bg-background p-5 text-foreground">
      <section aria-labelledby="sign-in-heading" className="w-full max-w-sm rounded-md border bg-card p-6 shadow-sm">
        <div className="flex items-center gap-2">
          <Workflow aria-hidden="true" className="h-5 w-5 text-primary" />
          <h1 id="sign-in-heading" className="text-xl font-semibold">Process Flow</h1>
        </div>
        {session.status === "signedOut" ? (
          <Button asChild className="mt-4"><a href={loginUrl()}>Sign in</a></Button>
        ) : (
          <>
            <p role="alert" className="mt-4 text-sm text-destructive">Unable to check your sign-in status. Try again.</p>
            <Button className="mt-4" onClick={() => {
              setSession({ status: "loading" });
              setAttempt((current) => current + 1);
            }}>Retry</Button>
          </>
        )}
      </section>
    </main>
  );
}

function loginUrl() {
  const { pathname, search } = window.location;
  const query = new URLSearchParams({ returnTo: `${pathname}${search}` });
  return processFlowApiUrl(`/api/auth/login?${query}`);
}

export function ApplicationSessionControls() {
  const session = React.useContext(SessionContext);
  const [signingOut, setSigningOut] = React.useState(false);
  const [signOutFailed, setSignOutFailed] = React.useState(false);

  if (!session) return null;
  const { user, onSignedOut } = session;

  async function handleSignOut() {
    setSigningOut(true);
    setSignOutFailed(false);
    try {
      await signOut();
      onSignedOut();
    } catch (error) {
      if (error instanceof ApiRequestError && error.status === 401) {
        onSignedOut();
      } else {
        setSigningOut(false);
        setSignOutFailed(true);
      }
    }
  }

  return (
    <div className="flex max-w-full flex-wrap items-center gap-2">
      <span className="min-w-0 break-words text-sm text-muted-foreground">{user.displayName || user.userId}</span>
      {user.canSignOut && (
        <Button type="button" size="sm" variant="outline" disabled={signingOut} onClick={() => void handleSignOut()}>
          {signingOut ? "Signing out…" : "Sign out"}
        </Button>
      )}
      {signOutFailed && <p role="alert" className="text-sm text-destructive">Could not sign out. Try again.</p>}
    </div>
  );
}
