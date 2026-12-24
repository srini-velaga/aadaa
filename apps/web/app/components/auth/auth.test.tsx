import fs from "node:fs";
import path from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AuthPanel } from "./auth-panel";
import {
  DEMO_MFA_CODE,
  DEMO_RECOVERY_CODE,
  syntheticAuthenticatedState,
  syntheticMfaActiveState,
  syntheticMfaExpiredState,
  syntheticMfaInvalidState,
  syntheticSignedOutAfterSignOutState,
  syntheticSignedOutState,
  syntheticTransientError,
  syntheticVerificationRequiredState,
} from "./auth.fixtures";
import {
  maskEmailForDisplay,
  normalizeMfaInput,
  validateMfaCode,
  validateSignInIdentifier,
} from "./auth.validation";
import AuthPreviewPage from "../../preview/auth/page";

describe("authentication UI validation helpers", () => {
  it("validates synthetic email addresses cleanly without accepting blanks or malformed inputs", () => {
    expect(validateSignInIdentifier("alex.mercer@example.test")).toEqual({
      ok: true,
      value: "alex.mercer@example.test",
    });
    expect(validateSignInIdentifier("  ALEX@EXAMPLE.TEST  ")).toEqual({
      ok: true,
      value: "alex@example.test",
    });

    expect(validateSignInIdentifier("").ok).toBe(false);
    expect(validateSignInIdentifier("   ").ok).toBe(false);
    expect(validateSignInIdentifier("not-an-email").ok).toBe(false);
    expect(validateSignInIdentifier("missing@domain").ok).toBe(false);
    expect(validateSignInIdentifier("@example.test").ok).toBe(false);
  });

  it("validates 6-digit authenticator codes and recovery codes distinctly", () => {
    expect(validateMfaCode(DEMO_MFA_CODE, "authenticator")).toEqual({
      ok: true,
      value: DEMO_MFA_CODE,
    });
    expect(validateMfaCode("246 810", "authenticator")).toEqual({
      ok: true,
      value: "246810",
    });
    expect(normalizeMfaInput("246 810", "authenticator")).toBe("246810");
    expect(normalizeMfaInput("2468109", "authenticator")).toBe("2468109");
    expect(normalizeMfaInput(" 246 810 99 ", "authenticator")).toBe("24681099");
    expect(validateMfaCode("2468109", "authenticator").ok).toBe(false);
    expect(validateMfaCode(" 246 810 99 ", "authenticator").ok).toBe(false);
    expect(validateMfaCode("12345", "authenticator").ok).toBe(false);
    expect(validateMfaCode("12345a", "authenticator").ok).toBe(false);
    expect(validateMfaCode("", "authenticator").ok).toBe(false);

    expect(validateMfaCode(DEMO_RECOVERY_CODE, "recovery_code")).toEqual({
      ok: true,
      value: DEMO_RECOVERY_CODE,
    });
    expect(validateMfaCode("  demox-2468-1097 ", "recovery_code")).toEqual({
      ok: true,
      value: "DEMOX-2468-1097",
    });
    expect(validateMfaCode("", "recovery_code").ok).toBe(false);
    expect(validateMfaCode("bad", "recovery_code").ok).toBe(false);
  });

  it("masks synthetic email addresses for display while preserving domain clarity", () => {
    expect(maskEmailForDisplay("alex.mercer@example.test")).toBe(
      "al••••@example.test",
    );
    expect(maskEmailForDisplay("a@example.test")).toBe("a••••@example.test");
    expect(maskEmailForDisplay("invalid")).toBe("••••");
  });
});

describe("authentication UI state coverage and accessibility", () => {
  it("renders the signed-out view with synthetic notice, explicit labels, and no real credential collection", () => {
    const html = renderToStaticMarkup(
      <AuthPanel
        state={syntheticSignedOutState}
        initialEmail="alex.mercer@example.test"
      />,
    );

    expect(html).toContain("Sign in to aadaa");
    expect(html).toContain("Synthetic preview only");
    expect(html).toContain("Do not enter real credentials");
    expect(html).toContain('autoComplete="off"');
    expect(html).toContain('value="alex.mercer@example.test"');
    expect(html).toContain('aria-current="step"');
    expect(html).toMatch(/<label[^>]*for="[^"]+"[^>]*>.*Email/s);
    expect(html).toContain('role="status"');
    expect(html).toContain('aria-live="polite"');
    expect(html).toContain('aria-atomic="true"');
  });

  it("renders signed-out-after-sign-out confirmation clearly", () => {
    const html = renderToStaticMarkup(
      <AuthPanel state={syntheticSignedOutAfterSignOutState} />,
    );

    expect(html).toContain("You have signed out");
    expect(html).toContain("preview session has ended");
    expect(html).toContain("Sign in to aadaa");
    expect(html).toContain('role="status"');
  });

  it("renders the identity verification required view with masked email and actions", () => {
    const html = renderToStaticMarkup(
      <AuthPanel state={syntheticVerificationRequiredState} />,
    );

    expect(html).toContain("Verify your identity");
    expect(html).toContain("al••••@example.test");
    expect(html).toContain("Resend verification");
    expect(html).toContain("Simulate verified");
    expect(html).toContain("Use a different email");
    expect(html).toContain('aria-current="step"');
  });

  it("renders the MFA challenge view for both authenticator and recovery code modes", () => {
    const totpHtml = renderToStaticMarkup(
      <AuthPanel state={syntheticMfaActiveState} />,
    );
    expect(totpHtml).toContain("Multi-factor verification");
    expect(totpHtml).toContain('inputMode="numeric"');
    const totpInputMatch = totpHtml.match(
      /<input[^>]*inputMode="numeric"[^>]*>/,
    );
    expect(totpInputMatch).not.toBeNull();
    expect(totpInputMatch?.[0]).not.toMatch(/\bmaxlength\s*=/i);
    expect(totpHtml).toContain(DEMO_MFA_CODE);
    expect(totpHtml).toContain("Use a recovery code instead");
    expect(totpHtml).toContain("Verify code");

    const recoveryHtml = renderToStaticMarkup(
      <AuthPanel
        state={{ ...syntheticMfaActiveState, method: "recovery_code" }}
      />,
    );
    expect(recoveryHtml).toContain("Recovery code");
    const recoveryInputMatch = recoveryHtml.match(
      /<input[^>]*autoCapitalize="characters"[^>]*>/,
    );
    expect(recoveryInputMatch).not.toBeNull();
    expect(recoveryInputMatch?.[0]).toContain('maxLength="24"');
    expect(recoveryHtml).toContain(DEMO_RECOVERY_CODE);
    expect(recoveryHtml).toContain("Use authenticator code instead");
  });

  it("keeps sign-in and MFA forms inert before hydration with no named inputs or enabled submit buttons", () => {
    const signedOutHtml = renderToStaticMarkup(
      <AuthPanel state={syntheticSignedOutState} />,
    );
    const emailInputMatch = signedOutHtml.match(
      /<input[^>]*type="email"[^>]*>/,
    );
    expect(emailInputMatch).not.toBeNull();
    expect(emailInputMatch?.[0]).not.toMatch(/\bname\s*=/i);
    const signInSubmitMatch = signedOutHtml.match(
      /<button[^>]*type="submit"[^>]*>.*?Continue to verification.*?<\/button>/s,
    );
    expect(signInSubmitMatch).not.toBeNull();
    expect(signInSubmitMatch?.[0]).toMatch(/\bdisabled(?:="")?(?=[\s>])/i);

    const mfaHtml = renderToStaticMarkup(
      <AuthPanel state={syntheticMfaActiveState} />,
    );
    const mfaInputMatch = mfaHtml.match(/<input[^>]*inputMode="numeric"[^>]*>/);
    expect(mfaInputMatch).not.toBeNull();
    expect(mfaInputMatch?.[0]).not.toMatch(/\bname\s*=/i);
    const mfaSubmitMatch = mfaHtml.match(
      /<button[^>]*type="submit"[^>]*>.*?Verify code.*?<\/button>/s,
    );
    expect(mfaSubmitMatch).not.toBeNull();
    expect(mfaSubmitMatch?.[0]).toMatch(/\bdisabled(?:="")?(?=[\s>])/i);

    const recoveryHtml = renderToStaticMarkup(
      <AuthPanel
        state={{ ...syntheticMfaActiveState, method: "recovery_code" }}
      />,
    );
    const recoveryInputMatch = recoveryHtml.match(
      /<input[^>]*autoCapitalize="characters"[^>]*>/,
    );
    expect(recoveryInputMatch).not.toBeNull();
    expect(recoveryInputMatch?.[0]).not.toMatch(/\bname\s*=/i);
    const recoverySubmitMatch = recoveryHtml.match(
      /<button[^>]*type="submit"[^>]*>.*?Verify code.*?<\/button>/s,
    );
    expect(recoverySubmitMatch).not.toBeNull();
    expect(recoverySubmitMatch?.[0]).toMatch(/\bdisabled(?:="")?(?=[\s>])/i);
  });

  it("renders invalid MFA code and expired challenge states distinctly with accessible alerts", () => {
    const invalidHtml = renderToStaticMarkup(
      <AuthPanel state={syntheticMfaInvalidState} initialCode="111111" />,
    );
    expect(invalidHtml).toContain('role="alert"');
    expect(invalidHtml).toContain('aria-invalid="true"');
    expect(invalidHtml).toContain("aria-describedby=");
    expect(invalidHtml).toContain("That code did not match");
    expect(invalidHtml).toContain("2 attempts remaining");
    expect(invalidHtml).toContain('value="111111"');

    const expiredHtml = renderToStaticMarkup(
      <AuthPanel state={syntheticMfaExpiredState} />,
    );
    expect(expiredHtml).toContain('role="alert"');
    expect(expiredHtml).toContain("challenge expired");
    expect(expiredHtml).toContain("Request new code");
  });

  it("renders recoverable error and retry states while preserving draft input", () => {
    const html = renderToStaticMarkup(
      <AuthPanel
        state={syntheticSignedOutState}
        initialEmail="alex.mercer@example.test"
        error={syntheticTransientError}
        onRetry={() => {}}
      />,
    );

    expect(html).toContain('role="alert"');
    expect(html).toContain(syntheticTransientError.message);
    expect(html).toContain("Retry");
    expect(html).toContain('value="alex.mercer@example.test"');

    const nonRetryableHtml = renderToStaticMarkup(
      <AuthPanel
        state={syntheticSignedOutState}
        error={{ ...syntheticTransientError, canRetry: false }}
        onRetry={() => {}}
      />,
    );
    expect(nonRetryableHtml).not.toContain(">Retry<");
  });

  it("disables controls and announces status during pending async states", () => {
    const signingInHtml = renderToStaticMarkup(
      <AuthPanel
        state={syntheticSignedOutState}
        initialEmail="alex.mercer@example.test"
        pendingAction="signing_in"
      />,
    );
    expect(signingInHtml).toContain('<fieldset disabled=""');
    expect(signingInHtml).toContain('aria-busy="true"');
    expect(signingInHtml).toContain("Continuing to verification…");

    const verifyingMfaHtml = renderToStaticMarkup(
      <AuthPanel
        state={syntheticMfaActiveState}
        initialCode={DEMO_MFA_CODE}
        pendingAction="verifying_mfa"
      />,
    );
    expect(verifyingMfaHtml).toContain('<fieldset disabled=""');
    expect(verifyingMfaHtml).toContain('aria-busy="true"');
    expect(verifyingMfaHtml).toContain("Verifying code…");

    const signingOutHtml = renderToStaticMarkup(
      <AuthPanel
        state={syntheticAuthenticatedState}
        initialSignOutDialogOpen={true}
        pendingAction="signing_out"
      />,
    );
    expect(signingOutHtml).toContain('aria-busy="true"');
    expect(signingOutHtml).toContain("Signing out…");
  });

  it("renders authenticated preview state and accessible sign-out confirmation dialog", () => {
    const signedInHtml = renderToStaticMarkup(
      <AuthPanel state={syntheticAuthenticatedState} />,
    );
    expect(signedInHtml).toContain("Preview session active");
    expect(signedInHtml).toContain("Alex Mercer");
    expect(signedInHtml).toContain("Identity verified");
    expect(signedInHtml).toContain("MFA verified");
    expect(signedInHtml).toContain("No real session cookie");
    expect(signedInHtml).toContain("Sign out");

    const dialogHtml = renderToStaticMarkup(
      <AuthPanel
        state={syntheticAuthenticatedState}
        initialSignOutDialogOpen={true}
      />,
    );
    expect(dialogHtml).toContain('role="alertdialog"');
    expect(dialogHtml).toContain("Confirm sign out");
    expect(dialogHtml).toContain("Cancel");
    expect(dialogHtml).toContain("ends this preview session");
  });

  it("renders the standalone aadaa preview page with synthetic banner and controls", () => {
    const html = renderToStaticMarkup(<AuthPreviewPage />);
    expect(html).toContain("aadaa");
    expect(html).toContain("Synthetic preview");
    expect(html).toContain("Authentication");
    expect(html).toContain("Simulate slow response");
    expect(html).toContain("Simulate next error");
    expect(html).toContain("Reset preview");
    expect(html).toContain("[overflow-wrap:anywhere]");
  });
});

describe("RKI-30 security and file ownership boundaries", () => {
  it("contains no network calls, storage, cookies, console logs, auth SDKs, or API client imports", () => {
    const dirs = [
      path.resolve(import.meta.dirname),
      path.resolve(import.meta.dirname, "../../preview/auth"),
    ];
    for (const dir of dirs) {
      if (!fs.existsSync(dir)) continue;
      for (const entry of fs.readdirSync(dir)) {
        if (!entry.endsWith(".ts") && !entry.endsWith(".tsx")) continue;
        if (entry.endsWith(".test.tsx")) continue;
        const source = fs.readFileSync(path.join(dir, entry), "utf8");
        expect(source).not.toMatch(/\bfetch\s*\(/);
        expect(source).not.toMatch(/\bXMLHttpRequest\b/);
        expect(source).not.toMatch(/\blocalStorage\b/);
        expect(source).not.toMatch(/\bsessionStorage\b/);
        expect(source).not.toMatch(/\bdocument\.cookie\b/);
        expect(source).not.toMatch(/\bindexedDB\b/);
        expect(source).not.toMatch(/\bconsole\.(log|info|warn|error|debug)\b/);
        expect(source).not.toMatch(/@supabase\//);
        expect(source).not.toMatch(/@finance\/api-client/);
      }
    }
  });

  it("uses only reserved .test email domains in synthetic fixtures", () => {
    const fixturesPath = path.resolve(import.meta.dirname, "auth.fixtures.ts");
    const source = fs.readFileSync(fixturesPath, "utf8");
    const emails =
      source.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g) ?? [];
    expect(emails.length).toBeGreaterThan(0);
    for (const email of emails) {
      expect(email.endsWith(".test")).toBe(true);
    }
  });
});
