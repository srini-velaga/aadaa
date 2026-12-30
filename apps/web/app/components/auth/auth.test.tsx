import fs from "node:fs";
import path from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { AuthPanel, type AuthPanelProps } from "./auth-panel";
import type { AuthErrorState, AuthFlowState } from "./auth.types";
import {
  maskEmailForDisplay,
  validateAuthenticatorCode,
  validateEmailCode,
  validateSignInIdentifier,
} from "./auth.validation";

const email = "alex.mercer@example.test";
const steps = {
  signedOut: { step: "signed_out" },
  signedOutByChoice: { step: "signed_out", reason: "user_signed_out" },
  signedOutElsewhere: { step: "signed_out", reason: "signed_out_elsewhere" },
  sessionExpired: { step: "signed_out", reason: "session_expired" },
  noAccess: { step: "signed_out", reason: "no_access" },
  code: {
    step: "verification_required",
    email,
    sentAt: 0,
    codeStatus: "active",
    resendCount: 0,
  },
  setupIntro: {
    step: "authenticator_setup",
    email,
    setup: null,
    codeStatus: "active",
  },
  setup: {
    step: "authenticator_setup",
    email,
    setup: {
      id: "factor-1",
      qrCode: "data:image/svg+xml,%3Csvg%2F%3E",
      secret: "JBSWY3DPEHPK3PXP",
      uri: "otpauth://totp/aadaa?secret=JBSWY3DPEHPK3PXP",
    },
    codeStatus: "invalid",
  },
  mfa: { step: "mfa_challenge", email, codeStatus: "active" },
  signedIn: { step: "authenticated", user: { email } },
} satisfies Record<string, AuthFlowState>;

const nothing = () => {};
const actions = {
  onSignIn: nothing,
  onCancelPasskey: nothing,
  onResendCode: nothing,
  onVerifyEmailCode: nothing,
  onStartSetup: nothing,
  onConfirmSetup: nothing,
  onVerifyMfa: nothing,
  onRetry: nothing,
  onBack: nothing,
  onSignOut: nothing,
};
const withPasskeys = { onUsePasskey: nothing };

const render = (state: AuthFlowState, props: Partial<AuthPanelProps> = {}) =>
  renderToStaticMarkup(<AuthPanel {...actions} state={state} {...props} />);

it.each(Object.entries(steps))("shows one heading: %s", (_, state) => {
  const html = render(state, withPasskeys);
  expect(html.match(/<h[1-6]/g)).toEqual(["<h1"]);
  expect(html).not.toMatch(/ name="/);
  expect(html).not.toContain("alex.mercer");
});

it("starts with a passkey only where one can be used", () => {
  const html = render(steps.signedOut, withPasskeys);
  expect(html).toContain("Sign in with a passkey");
  expect(html).toContain("Continue with email");
  expect(html).toContain('href="/privacy"');
  expect(html).not.toContain("<input");
  const without = render(steps.signedOut);
  expect(without).toContain("Sign in with email");
  expect(without).toContain('autoComplete="email"');
  expect(without).toContain('href="/privacy"');
  expect(without).not.toMatch(/passkey|>Back</);
});

it("lets the browser fill in both codes, and tells them apart", () => {
  const byEmail = render(steps.code);
  expect(byEmail).toMatch(/<label[^>]*>Email code<\/label>/);
  const byApp = render(steps.mfa);
  expect(byApp).toMatch(/<label[^>]*>Authenticator code<\/label>/);
  for (const html of [byEmail, byApp])
    expect(html).toContain('autoComplete="one-time-code"');
});

it("asks for the emailed code without saying whether the account exists", () => {
  const html = render(steps.code);
  expect(html).toContain("Check your email");
  expect(html).toContain("a•••@example.test");
  expect(html).not.toMatch(/we sent|was sent|New code requested/i);
  const again = render({ ...steps.code, resendCount: 1 });
  expect(again).toContain("New code requested.");
  const wrong = { ...steps.code, resendCount: 1, codeStatus: "invalid" };
  const refused = render(wrong as AuthFlowState);
  expect(refused).toContain("That code is wrong or has expired.");
  expect(refused).not.toContain("New code requested.");
});

it("offers only a new code or another address once the code is too old", () => {
  const html = render({ ...steps.code, codeStatus: "expired" });
  expect(html).toContain("This code expired");
  expect(html).toContain("Send a new code");
  expect(html).toContain("Change email");
  expect(html).not.toContain("<input");
});

it("shows the setup key only after the person asks for it", () => {
  const intro = render(steps.setupIntro);
  expect(intro).toContain("Show my QR code");
  expect(intro).not.toContain("<img");
  const html = render(steps.setup);
  expect(html).toContain('src="data:image/svg+xml,%3Csvg%2F%3E"');
  expect(html).toContain('href="otpauth://totp/aadaa?secret=');
  // Copying the key must not pick up spaces.
  expect(html.replace(/<[^>]*>/g, "")).toContain("JBSWY3DPEHPK3PXP");
  expect(html).toContain("did not match");
});

it("says how to get back in without an authenticator", () => {
  const html = render(steps.mfa);
  expect(html).toContain("Can’t access your app?");
  expect(html).toContain("contact the person who invited you");
});

it("says that a sign-out worked only after it did", () => {
  const done = "You’re signed out.";
  const html = render(steps.signedOutByChoice, withPasskeys);
  const [, notice] = html.match(/<span id="([^"]+)"[^>]*>.*?signed out\./)!;
  expect(html).toMatch(
    new RegExp(`<h1[^>]*aria-describedby="${notice}"[^>]*>Sign in</h1>`),
  );
  expect(render(steps.signedOut)).not.toContain(done);
  const leaving = render(steps.signedOut, { pendingAction: "signing_out" });
  expect(leaving).toMatch(/<p role="status"[^>]*>Signing out…<\/p>$/);
  expect(leaving).not.toContain("<button");
});

it("offers Retry only where no other button does the same", () => {
  const error = (during?: AuthErrorState["during"]): AuthErrorState => ({
    kind: "transient",
    message: "Not ended.",
    canRetry: true,
    during,
  });
  const failed = render(steps.signedOutByChoice, {
    error: error("signing_out"),
  });
  expect(failed).not.toContain("You’re signed out.");
  expect(failed).toContain(">Retry<");
  expect(render(steps.signedOut, { error: error() })).toContain(">Retry<");
  const sending = render(steps.signedOut, { error: error("signing_in") });
  expect(sending).toContain("Not ended.");
  expect(sending).not.toContain(">Retry<");
});

it("offers the passkey again after a canceled one", () => {
  const error: AuthErrorState = {
    kind: "canceled",
    message: "Passkey sign-in was canceled.",
    canRetry: true,
    during: "using_passkey",
  };
  const html = render(steps.signedOut, { ...withPasskeys, error });
  expect(html).toContain(error.message);
  expect(html).toContain("Try passkey again");
  expect(html).toContain("Continue with email");
  expect(html).not.toContain(">Retry<");
});

it("says why a session ended, and what to do", () => {
  expect(render(steps.signedOutElsewhere)).toContain(
    "You signed out in another tab",
  );
  expect(render(steps.sessionExpired)).toContain("Your session ended");
  const html = render(steps.noAccess);
  expect(html).toContain("You don&#x27;t have access yet");
  expect(html).toContain("Ask the person who invited you.");
});

it("ends a first setup with a way on, and offers what can be added", () => {
  const html = render(steps.signedIn, withPasskeys);
  expect(html).toContain("You’re ready");
  expect(html).toContain('href="/overview"');
  expect(html).toContain('href="/settings#sign-in-methods"');
  expect(html).toContain("passkey");
  expect(html).toContain(">Sign out<");
  expect(render(steps.signedIn)).not.toContain("passkey");
});

it("locks the form and says so while something runs", () => {
  const html = render(steps.mfa, { pendingAction: "verifying_mfa" });
  expect(html).toContain('<fieldset disabled=""');
  expect(html).toContain('aria-busy="true"');
  expect(html).toMatch(/<p role="status"[^>]*>Checking the code…<\/p>/);
  // A question that waits for the person is not hidden behind it.
  const asked = render(steps.signedOut, {
    pendingAction: "signing_in",
    statusMessage: "Confirm that you are not a robot to go on.",
  });
  expect(asked).not.toContain("aria-busy");
  expect(asked).toMatch(/role="status"[^>]*>Confirm that you/);
});

it("checks what was typed before anything is sent", () => {
  expect(validateSignInIdentifier("  ALEX@EXAMPLE.TEST  ")).toEqual({
    ok: true,
    value: "alex@example.test",
  });
  for (const bad of ["", "   ", "not-an-email", "missing@domain", "@a.test"])
    expect(validateSignInIdentifier(bad).ok).toBe(false);
  expect(validateAuthenticatorCode("246 810")).toEqual({
    ok: true,
    value: "246810",
  });
  for (const bad of ["", "12345", "12345a", "2468109", " 246 810 99 "])
    expect(validateAuthenticatorCode(bad).ok).toBe(false);
  expect(validateEmailCode(" 246 810 ")).toEqual({ ok: true, value: "246810" });
  expect(validateEmailCode("2468101214").ok).toBe(true);
  for (const bad of ["", "12345", "12345a", "12345678901"])
    expect(validateEmailCode(bad).ok).toBe(false);
});

it("masks an address", () => {
  expect(maskEmailForDisplay(email)).toBe("a•••@example.test");
  expect(maskEmailForDisplay("a@example.test")).toBe("a•••@example.test");
  expect(maskEmailForDisplay("invalid")).toBe("•••");
});

it("leaves servers and storage to the session", () => {
  const folders = [".", "../../preview/auth"];
  for (const folder of folders) {
    const place = path.resolve(import.meta.dirname, folder);
    for (const name of fs.readdirSync(place)) {
      if (!/\.tsx?$/.test(name) || name.includes(".test.")) continue;
      expect(fs.readFileSync(path.join(place, name), "utf8"), name).not.toMatch(
        /\bfetch\s*\(|XMLHttpRequest|(local|session)Storage|document\.cookie|indexedDB|\bconsole\.|@supabase\/|@finance\/api-client/,
      );
    }
  }
});
