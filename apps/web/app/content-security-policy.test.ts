import { describe, expect, it } from "vitest";
import { contentSecurityPolicy } from "./content-security-policy";

const SIGN_IN = {
  issuer: "https://synthetic.supabase.co/auth/v1",
  publishableKey: "sb_publishable_synthetic",
};

function directives(policy: string) {
  return Object.fromEntries(
    policy.split("; ").map((directive) => {
      const [name, ...sources] = directive.split(" ");
      return [name, sources];
    }),
  );
}

describe("content security policy", () => {
  it("lets the demo load and contact only its own address", () => {
    const policy = contentSecurityPolicy("abc", null);
    expect(policy).not.toContain("https:");
    expect(directives(policy)).toMatchObject({
      "default-src": ["'self'"],
      "script-src": ["'self'", "'nonce-abc'"],
      "connect-src": ["'self'"],
      "frame-src": ["'none'"],
    });
  });

  it("adds this project's sign-in and what Plaid lists, and no other host", () => {
    const found = directives(contentSecurityPolicy("abc", SIGN_IN));
    expect(found["script-src"]).toEqual([
      "'self'",
      "'nonce-abc'",
      "https://cdn.plaid.com/link/v2/stable/link-initialize.js",
    ]);
    expect(found["connect-src"]).toEqual([
      "'self'",
      "https://synthetic.supabase.co",
      "https://production.plaid.com/",
      "https://sandbox.plaid.com/",
    ]);
    expect(found["img-src"]).toEqual([
      "'self'",
      "data:",
      "https://cdn.plaid.com/",
    ]);
    expect(found["default-src"]).toEqual(["'self'", "https://cdn.plaid.com/"]);
    expect(found["frame-src"]).toEqual(["https://cdn.plaid.com/"]);
  });

  it("adds Cloudflare's check for robots only where it is set up", () => {
    const TURNSTILE = "https://challenges.cloudflare.com";
    const off = directives(contentSecurityPolicy("abc", SIGN_IN));
    const on = directives(
      contentSecurityPolicy("abc", {
        ...SIGN_IN,
        turnstileSiteKey: "1x00000000000000000000AA",
      }),
    );
    expect(on).toEqual({
      ...off,
      "script-src": [...off["script-src"], TURNSTILE],
      "frame-src": [...off["frame-src"], TURNSTILE],
    });
  });

  it.each([null, SIGN_IN])("never allows eval or unknown inline code", (on) => {
    const { "script-src": scripts } = directives(
      contentSecurityPolicy("abc", on),
    );
    expect(scripts.join()).not.toContain("unsafe");
    expect(
      directives(contentSecurityPolicy("abc", on, true))["script-src"],
    ).toEqual([...scripts, "'unsafe-eval'"]);
  });
});
