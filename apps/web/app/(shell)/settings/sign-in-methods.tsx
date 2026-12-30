"use client";

import { Authenticators } from "../../components/auth/authenticators";
import { Passkeys } from "../../components/auth/passkeys";
import type { Session } from "../../session/session";

export default function SignInMethods({
  session,
  passkeys,
  supported,
}: {
  session: Session;
  passkeys: boolean;
  supported: boolean;
}) {
  return (
    <div className="space-y-8">
      {passkeys && <Passkeys part session={session} supported={supported} />}
      <Authenticators part actions={session.authenticators} />
    </div>
  );
}
