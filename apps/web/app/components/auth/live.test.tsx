import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { AuthPanel } from "./auth-panel";
import type { AuthFlowState } from "./auth.types";
import { validateEmailCode } from "./auth.validation";

const email = "alex.mercer@example.test";
const steps: Record<string, AuthFlowState> = {
  signedOut: { step: "signed_out" },
  signedOutByChoice: { step: "signed_out", reason: "user_signed_out" },
  expired: { step: "signed_out", reason: "session_expired" },
  verify: {
    step: "verification_required",
    email,
    sentAtLabel: "9:15 AM",
    resendCount: 1,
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
  const html = render(state, { initialSignOutDialogOpen: true });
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
  expect(html).toContain("al••••@example.test");
  expect(html).toContain("Send a new code");
  expect(html).toMatch(/<label[^>]*>Code from the email<\/label>/);
});

it("prefers a message from the server's answer after signing out", () => {
  expect(render(steps.signedOutByChoice)).toContain("You have signed out");
  expect(
    render(steps.signedOutByChoice, { statusMessage: "Already ended." }),
  ).toContain("Already ended.");
});

it("accepts emailed codes of six to ten digits", () => {
  expect(validateEmailCode(" 246 810 ")).toEqual({ ok: true, value: "246810" });
  expect(validateEmailCode("2468101214").ok).toBe(true);
  for (const code of ["", "12345", "12345a", "12345678901"])
    expect(validateEmailCode(code).ok).toBe(false);
});
