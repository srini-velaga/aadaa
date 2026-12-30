import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { AuthPanel } from "./auth-panel";
import type { AuthFlowState } from "./auth.types";
import { validateEmailCode } from "./auth.validation";

const email = "alex.mercer@example.test";
const steps: Record<string, AuthFlowState> = {
  signedOut: { step: "signed_out" },
  signedOutByChoice: { step: "signed_out", reason: "user_signed_out" },
  signedOutElsewhere: { step: "signed_out", reason: "signed_out_elsewhere" },
  expired: { step: "signed_out", reason: "session_expired" },
  noAccess: { step: "signed_out", reason: "no_access" },
  verify: {
    step: "verification_required",
    email,
    sentAtLabel: "9:15 AM",
    resendCount: 1,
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
  mfa: {
    step: "mfa_challenge",
    email,
    method: "authenticator",
    challengeStatus: "active",
  },
  mfaInvalid: {
    step: "mfa_challenge",
    email,
    method: "authenticator",
    challengeStatus: "invalid",
  },
  signedIn: { step: "authenticated", user: { email } },
};

function render(state: AuthFlowState, props = {}) {
  return renderToStaticMarkup(<AuthPanel live state={state} {...props} />);
}

it.each(Object.entries(steps))("shows no preview wording: %s", (_, state) => {
  const html = render(state);
  expect(html).not.toMatch(/synthetic|preview|demo|simulat|in-memory/i);
  expect(html).not.toMatch(/recovery code|No password|No real/i);
});

it("lets the browser fill in the address and both codes", () => {
  expect(render(steps.signedOut)).toContain('autoComplete="email"');
  for (const step of [steps.verify, steps.mfa])
    expect(render(step)).toContain('autoComplete="one-time-code"');
});

it("asks for the emailed code without saying whether the account exists", () => {
  const html = render(steps.verify);
  expect(html).toContain("Check your email");
  expect(html).toContain("If this address has an account");
  expect(html).toContain("If none comes, try again in a few minutes.");
  expect(html).not.toMatch(/>\s*Sent /);
  expect(html).toContain("al••••@example.test");
  expect(html).toContain("Send a new code");
  const again = render({ ...steps.verify, resendCount: 1 } as AuthFlowState);
  expect(again).toMatch(/Requested again .*1.* time/);
  expect(html).toMatch(/<label[^>]*>Code from the email<\/label>/);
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
  expect(html).toContain("6-digit code from the app");
});

it("says how to get back in without an authenticator", () => {
  const html = render(steps.mfa);
  expect(html).toContain("Lost your authenticator?");
  expect(html).toContain("contact the person who invited you");
});

it("says that a sign-out worked only after it did", () => {
  const done = "You’re signed out.";
  const html = render(steps.signedOutByChoice);
  const notice = html.match(/<span id="([^"]+)">You’re signed out\.<\/span>/)!;
  expect(html).toMatch(
    new RegExp(`<h2[^>]*aria-describedby="${notice[1]}"[^>]*>Sign in`),
  );
  expect(render(steps.signedOut)).not.toContain(done);
  const leaving = render(steps.signedOut, { pendingAction: "signing_out" });
  expect(leaving).toMatch(/^<p role="status"[^>]*>Signing out…<\/p>$/);
  const error = { kind: "transient", message: "Not ended.", canRetry: true };
  const failed = render(steps.signedOutByChoice, { error, onRetry: () => {} });
  expect(failed).not.toContain(done);
  expect(failed).toContain(">Retry<");
});

it("says that another tab signed out", () => {
  expect(render(steps.signedOutElsewhere)).toContain(
    "You signed out in another tab",
  );
});

it("says what to do without access", () => {
  const html = render(steps.noAccess);
  expect(html).toContain("You don&#x27;t have access yet");
  expect(html).toContain("Ask the person who invited you.");
});

it("accepts emailed codes of six to ten digits", () => {
  expect(validateEmailCode(" 246 810 ")).toEqual({ ok: true, value: "246810" });
  expect(validateEmailCode("2468101214").ok).toBe(true);
  for (const code of ["", "12345", "12345a", "12345678901"])
    expect(validateEmailCode(code).ok).toBe(false);
});

it("gives the way back from the code a full-size target", () => {
  const [button] = render(steps.mfa).match(
    /<button[^>]*>(?:(?!<\/button>).)*Back to sign in<\/button>/,
  )!;
  expect(button).toMatch(/\bmin-h-11\b/);
});
