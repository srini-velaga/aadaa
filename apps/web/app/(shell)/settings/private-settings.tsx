"use client";

import { CloudDownload, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { lazy, Suspense, useState } from "react";
import { Retry } from "../../components/report";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { SessionStatus } from "../../session/session-status";
import { useSession } from "../../session/use-session";
import { supportsPasskeys } from "../../session/device";
import { AppearanceChoice } from "./appearance-choice";
import { isUnsure, lastDeletion, useDeletion } from "./deletion";
import { Categories } from "./categories";
import { PrivacyPolicy } from "./privacy-policy";
import { privacySource } from "./private";
import { Section, SectionTile } from "./section";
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

function AccountSettings({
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
    <SectionTile>
      <Section
        id="sign-in-methods"
        title="Sign-in methods"
        note={
          passkeys ? "Passkeys and authenticator apps" : "Authenticator apps"
        }
        icon={<ShieldCheck size={20} />}
        lazy
      >
        <Suspense fallback={<p role="status">Loading…</p>}>
          <SignInMethods
            session={session}
            passkeys={passkeys}
            supported={passkeys && supportsPasskeys()}
          />
        </Suspense>
      </Section>
      <Section
        id="privacy"
        title="Privacy & data"
        note={
          isUnsure(deletion)
            ? "We could not confirm your deletion"
            : deletion?.state === "refused"
              ? "Your last deletion did not go through"
              : "Privacy policy, download and deletion"
        }
        icon={<CloudDownload size={20} />}
      >
        <PrivacyPolicy />
        <YourData
          source={source}
          deletion={deletion}
          onDeleted={() => {
            // From any other page, also one without the app around it, which would not
            // say so. By now, someone else may have signed in.
            if (lastDeletion()) router.push("/settings");
          }}
        />
      </Section>
    </SectionTile>
  );
}

export function PrivateSettings({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  const { sessionId } = snapshot;
  return (
    <>
      <SectionTile>
        <AppearanceChoice />
        {session && sessionId ? (
          <Categories key={sessionId} session={session} />
        ) : null}
      </SectionTile>
      {session && sessionId ? (
        <AccountSettings
          key={sessionId}
          session={session}
          passkeys={!!config.passkeys}
        />
      ) : (
        <div className="mt-4">
          <SessionStatus error={snapshot.error} />
        </div>
      )}
    </>
  );
}
