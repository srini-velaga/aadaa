"use client";

import { lazy, Suspense } from "react";
import { Loading, Retry } from "../../../components/report";
import type { SignInConfig } from "../../../session/config";
import { SessionStatus } from "../../../session/session-status";
import { useSession } from "../../../session/use-session";

// Loaded only for someone who is signed in, so the demo never gets the upload.
const SignedInImport = lazy(() =>
  import("./signed-in-import").catch(() => ({ default: NotLoaded })),
);

function NotLoaded() {
  return <Retry name="The import" retry={() => window.location.reload()} />;
}

export function PrivateImport({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  // The key drops the file and everything else on screen when the session changes.
  if (session && snapshot.sessionId)
    return (
      <Suspense fallback={<Loading name="Accounts" announce={false} />}>
        <SignedInImport key={snapshot.sessionId} session={session} />
      </Suspense>
    );
  return <SessionStatus error={snapshot.error} />;
}
