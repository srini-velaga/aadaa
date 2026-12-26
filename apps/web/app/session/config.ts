export interface SignInServer {
  /** The Supabase Auth address, the same value the API trusts. */
  issuer: string;
  /** Public by design. It identifies the project and grants nothing by itself. */
  publishableKey: string;
}

export interface SignInConfig extends SignInServer {
  /** Whether people can sign in with a passkey. Supabase has to have them on too. */
  passkeys: boolean;
}

const ISSUER =
  /^(https:\/\/[a-z0-9-]+\.supabase\.co|http:\/\/127\.0\.0\.1:\d+)\/auth\/v1$/;
const PUBLISHABLE_KEY = /^sb_publishable_[\w-]+$/;

/**
 * Null means sign-in is off, as on the public demo. A partial setup stops the
 * app, so that it can never pass for the demo. Server only: the values reach the
 * browser as props, never through NEXT_PUBLIC_ variables.
 */
export function signInConfig(): SignInConfig | null {
  const issuer = process.env.SUPABASE_ISSUER || "";
  const publishableKey = process.env.SUPABASE_PUBLISHABLE_KEY || "";
  if (!issuer && !publishableKey) return null;
  if (!ISSUER.test(issuer) || !PUBLISHABLE_KEY.test(publishableKey))
    throw new Error(
      "Set SUPABASE_ISSUER to https://PROJECT.supabase.co/auth/v1 and " +
        "SUPABASE_PUBLISHABLE_KEY to its publishable key, or leave both unset.",
    );
  return { issuer, publishableKey, passkeys: process.env.PASSKEYS === "on" };
}
