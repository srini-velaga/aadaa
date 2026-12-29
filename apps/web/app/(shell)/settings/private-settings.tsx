"use client";

import { useRouter } from "next/navigation";
import { lazy, Suspense, useState } from "react";
import { Retry } from "../../components/report";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { SessionStatus } from "../../session/session-status";
import { useSession } from "../../session/use-session";
import { supportsPasskeys } from "../../session/device";
import { lastDeletion, useDeletion } from "./deletion";
import { Categories } from "./categories";
import { privacySource } from "./private";
import { YourData } from "./your-data";

function NotLoaded() {
  return (
    <Retry name="Sign-in methods" retry={() => window.location.reload()} />
  );
}
// Loaded only where people sign in, so the demo never gets these forms.
const SignInMethods = lazy(() =>
  import("./sign-in-methods").catch(() => ({ default: NotLoaded })),
);

function SignedInSettings({
  session,
  passkeys,
}: {
  session: Session;
  passkeys: boolean;
}) {
  const router = useRouter();
  const deletion = useDeletion();
  const [source] = useState(() => privacySource(session));
  return (
    <>
      <Suspense>
        <SignInMethods
          session={session}
          passkeys={passkeys}
          supported={passkeys && supportsPasskeys()}
        />
      </Suspense>
      <Categories session={session} />
      <YourData
        source={source}
        deletion={deletion}
        onDeleted={() => {
          // From any other page, also one without the app around it, which would not
          // say so. By now, someone else may have signed in.
          if (lastDeletion()) router.push("/settings");
        }}
      />
    </>
  );
}

export function PrivateSettings({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  if (session && snapshot.sessionId)
    return (
      <SignedInSettings
        key={snapshot.sessionId}
        session={session}
        passkeys={!!config.passkeys}
      />
    );
  return <SessionStatus error={snapshot.error} />;
}
