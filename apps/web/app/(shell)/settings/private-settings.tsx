"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { SessionStatus } from "../../session/session-status";
import { useSession } from "../../session/use-session";
import { lastDeletion, useDeletion } from "./deletion";
import { CategoryRules } from "./category-rules";
import { privacySource } from "./private";
import { YourData } from "./your-data";

function SignedInSettings({ session }: { session: Session }) {
  const router = useRouter();
  const deletion = useDeletion();
  const [source] = useState(() => privacySource(session));
  return (
    <>
      <CategoryRules session={session} />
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
    return <SignedInSettings key={snapshot.sessionId} session={session} />;
  return <SessionStatus error={snapshot.error} />;
}
