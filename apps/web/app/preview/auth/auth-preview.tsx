"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { AuthPanel } from "../../components/auth/auth-panel";
import type {
  AuthErrorState,
  AuthFlowState,
  AuthPendingAction,
} from "../../components/auth/auth.types";
import { TILE_CLASS } from "../../components/transactions/transactions.styles";

/** What the address picks, such as `/preview/auth?scene=expired`. */
const SCENES = {
  returning: "Returning",
  first: "First sign-in",
  "no-passkey": "No passkeys",
  "signed-out": "After signing out",
  expired: "Expired code",
  canceled: "Passkey canceled",
  offline: "Failed request",
};

type Scene = keyof typeof SCENES;

const EMAIL = "alex@example.test";
/** The only code that the preview accepts, for both steps. */
const CODE = "246810";

const SETUP = {
  id: "preview",
  qrCode: `data:image/svg+xml,${encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><path d="M1 1h3v3h-3zM5 1h3v3h-3zM1 5h3v3h-3zM6 6h1v1h-1z"/></svg>',
  )}`,
  secret: "JBSWY3DPEHPK3PXP",
  uri: "otpauth://totp/aadaa?secret=JBSWY3DPEHPK3PXP",
};

const CANCELED: AuthErrorState = {
  kind: "canceled",
  message: "Passkey sign-in was canceled.",
  canRetry: true,
  during: "using_passkey",
};

const emailed = (
  email: string,
  resendCount: number,
  codeStatus: "active" | "invalid" | "expired" = "active",
): AuthFlowState => ({
  step: "verification_required",
  email,
  sentAt: 0,
  codeStatus,
  resendCount,
});

function beginning(scene: Scene): AuthFlowState {
  if (scene === "expired") return emailed(EMAIL, 0, "expired");
  if (scene === "signed-out")
    return { step: "signed_out", reason: "user_signed_out" };
  return { step: "signed_out" };
}

export function PickedScene() {
  const scene = useSearchParams().get("scene") ?? "";
  const shown = Object.hasOwn(SCENES, scene) ? (scene as Scene) : "returning";
  return <AuthPreview key={shown} scene={shown} />;
}

/** The real screens with made-up answers. Nothing is sent, and nothing is stored. */
export function AuthPreview({ scene }: { scene: Scene }) {
  const [state, setState] = useState(() => beginning(scene));
  const [pending, setPending] = useState<AuthPendingAction>(null);
  const [error, setError] = useState(scene === "canceled" ? CANCELED : null);
  const [failing, setFailing] = useState(scene === "offline");

  function show(next: AuthFlowState) {
    setError(null);
    setState(next);
  }

  return (
    <>
      {state.step === "authenticated" && scene !== "first" ? (
        <p role="status" className={TILE_CLASS}>
          Overview opens here.
        </p>
      ) : (
        <AuthPanel
          state={state}
          pendingAction={pending}
          error={error}
          onSignIn={({ email }) => {
            if (!failing) return show(emailed(email, 0));
            setFailing(false);
            setError({
              kind: "transient",
              message:
                "Sign-in is not available right now. Try again in a moment.",
              canRetry: true,
              during: "signing_in",
            });
          }}
          onUsePasskey={
            scene === "no-passkey" || scene === "offline"
              ? undefined
              : () => {
                  setError(null);
                  setPending("using_passkey");
                }
          }
          onCancelPasskey={() => {
            setPending(null);
            setError({ ...CANCELED });
          }}
          onResendCode={() => {
            if (state.step === "verification_required")
              show(emailed(state.email, state.resendCount + 1));
          }}
          onVerifyEmailCode={(code) => {
            if (state.step !== "verification_required") return;
            const { email, resendCount } = state;
            if (code !== CODE)
              return show(emailed(email, resendCount, "invalid"));
            show(
              scene === "first"
                ? {
                    step: "authenticator_setup",
                    email,
                    setup: null,
                    codeStatus: "active",
                  }
                : { step: "mfa_challenge", email, codeStatus: "active" },
            );
          }}
          onStartSetup={() => {
            if (state.step === "authenticator_setup")
              show({ ...state, setup: SETUP });
          }}
          onConfirmSetup={(code) => {
            if (state.step !== "authenticator_setup") return;
            show(
              code === CODE
                ? { step: "authenticated", user: { email: state.email } }
                : { ...state, codeStatus: "invalid" },
            );
          }}
          onVerifyMfa={(code) => {
            if (state.step !== "mfa_challenge") return;
            show(
              code === CODE
                ? { step: "authenticated", user: { email: state.email } }
                : { ...state, codeStatus: "invalid" },
            );
          }}
          onRetry={() => setError(null)}
          onBack={() => show({ step: "signed_out" })}
          onSignOut={() => {
            // As for real: the page is cleared first, and the answer comes later.
            show({ step: "signed_out" });
            setPending("signing_out");
            setTimeout(() => {
              show({ step: "signed_out", reason: "user_signed_out" });
              setPending(null);
            }, 300);
          }}
        />
      )}
      <nav
        aria-label="Preview"
        className={`${TILE_CLASS} mt-4 text-center text-sm`}
      >
        <p>Made-up answers only. The code is {CODE}.</p>
        <ul className="mt-1 flex flex-wrap justify-center gap-x-4">
          {Object.entries(SCENES).map(([id, name]) => (
            <li key={id}>
              <Link
                href={`/preview/auth?scene=${id}`}
                aria-current={id === scene ? "page" : undefined}
                className="inline-flex min-h-11 items-center underline aria-[current]:font-semibold focus-visible:outline-2 focus-visible:outline-ink"
              >
                {name}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
    </>
  );
}
