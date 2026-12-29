import { afterEach, expect, it, vi } from "vitest";
import { signInConfig } from "./config";

afterEach(() => vi.unstubAllEnvs());

function configure(issuer?: string, key?: string) {
  vi.stubEnv("SUPABASE_ISSUER", issuer);
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", key);
  return signInConfig();
}

it("is off unless the environment sets it up", () => {
  expect(configure()).toBeNull();
  expect(configure("", "")).toBeNull();
});

it.each([
  "https://synthetic.supabase.co/auth/v1",
  "http://127.0.0.1:54321/auth/v1",
])("accepts %s", (issuer) => {
  expect(configure(issuer, "sb_publishable_synthetic")).toEqual({
    issuer,
    publishableKey: "sb_publishable_synthetic",
    passkeys: false,
  });
});

it("has passkeys only where they are turned on", () => {
  const key = "sb_publishable_synthetic";
  for (const [value, on] of [
    ["on", true],
    ["off", false],
    ["", false],
  ] as const) {
    vi.stubEnv("PASSKEYS", value);
    expect(
      configure("https://synthetic.supabase.co/auth/v1", key)?.passkeys,
    ).toBe(on);
  }
  // Not a way to turn on sign-in itself.
  vi.stubEnv("PASSKEYS", "on");
  expect(configure()).toBeNull();
});

it.each([
  ["https://synthetic.supabase.co/auth/v1", undefined],
  [undefined, "sb_publishable_synthetic"],
  ["https://synthetic.supabase.co", "sb_publishable_synthetic"],
  ["http://synthetic.supabase.co/auth/v1", "sb_publishable_synthetic"],
  ["https://supabase.co.example.test/auth/v1", "sb_publishable_synthetic"],
  ["https://synthetic.supabase.co/auth/v1", "sb_secret_synthetic"],
])("stops on a partial or unsafe setup without repeating it", (issuer, key) => {
  expect(() => configure(issuer, key)).toThrow(/^Set SUPABASE_ISSUER/);
  try {
    configure(issuer, key);
  } catch (error) {
    if (key) expect(String(error)).not.toContain(key);
  }
});

it("takes the site key of the robot check, and never its secret key", () => {
  const issuer = "https://synthetic.supabase.co/auth/v1";
  const key = "sb_publishable_synthetic";
  vi.stubEnv("TURNSTILE_SITE_KEY", "1x00000000000000000000AA");
  expect(configure(issuer, key)).toEqual({
    issuer,
    publishableKey: key,
    passkeys: false,
    turnstileSiteKey: "1x00000000000000000000AA",
  });
  // On the demo it changes nothing.
  expect(configure()).toBeNull();
  const secret = "1x0000000000000000000000000000000AA";
  vi.stubEnv("TURNSTILE_SITE_KEY", secret);
  expect(() => configure(issuer, key)).toThrow(/^Set TURNSTILE_SITE_KEY/);
  try {
    configure(issuer, key);
  } catch (error) {
    expect(String(error)).not.toContain(secret);
  }
});
