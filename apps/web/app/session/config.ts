export interface SignInServer {
  /** The Supabase Auth address, the same value the API trusts. */
  issuer: string;
  /** Public by design. It identifies the project and grants nothing by itself. */
  publishableKey: string;
  /** Turns on Cloudflare's check for robots. Public too. See ADR 0053. */
  turnstileSiteKey?: string;
}

export interface SignInConfig extends SignInServer {
  /** Whether people can sign in with a passkey. Supabase has to have them on too. */
  passkeys: boolean;
}

const ISSUER =
  /^(https:\/\/[a-z0-9-]+\.supabase\.co|http:\/\/127\.0\.0\.1:\d+)\/auth\/v1$/;
const PUBLISHABLE_KEY = /^sb_publishable_[\w-]+$/;
// Its secret key looks the same but is longer, and must never be sent to a browser.
const SITE_KEY = /^\dx[\w-]{20,26}$/;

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
  const passkeys = process.env.PASSKEYS === "on";
  const turnstileSiteKey = process.env.TURNSTILE_SITE_KEY;
  if (!turnstileSiteKey) return { issuer, publishableKey, passkeys };
  if (!SITE_KEY.test(turnstileSiteKey))
    throw new Error(
      "Set TURNSTILE_SITE_KEY to the widget's site key, not its secret key, or " +
        "leave it unset.",
    );
  return { issuer, publishableKey, passkeys, turnstileSiteKey };
}
