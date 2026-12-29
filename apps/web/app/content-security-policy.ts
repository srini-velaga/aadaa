import type { SignInServer } from "./session/config";

// Exactly what Plaid lists at https://plaid.com/docs/link/web/#csp-directives. The web
// app does not know which of its two environments the API uses, so it allows both.
const PLAID = "https://cdn.plaid.com/";
const PLAID_SCRIPT = `${PLAID}link/v2/stable/link-initialize.js`;
// https://developers.cloudflare.com/turnstile/reference/content-security-policy/. Its
// script answers with a redirect to the current version and loads more from there.
const TURNSTILE = "https://challenges.cloudflare.com";
const PLAID_API = "https://production.plaid.com/ https://sandbox.plaid.com/";

/**
 * What the browser may load, run and contact on our pages. Only what the server wrote
 * for this one answer carries the nonce. Without sign-in, as on the demo, everything
 * comes from our own address. See ADR 0035.
 */
export function contentSecurityPolicy(
  nonce: string,
  signIn: SignInServer | null,
  development = false,
) {
  const plaid = signIn ? ` ${PLAID}` : "";
  const turnstile = signIn?.turnstileSiteKey ? ` ${TURNSTILE}` : "";
  return [
    `default-src 'self'${plaid}`,
    // React explains errors with eval while developing, and never does in a build.
    `script-src 'self' 'nonce-${nonce}'${signIn ? ` ${PLAID_SCRIPT}` : ""}${turnstile}${development ? " 'unsafe-eval'" : ""}`,
    // Charts and Plaid's window set styles in the page.
    "style-src 'self' 'unsafe-inline'",
    // The authenticator's QR code is a data address.
    `img-src 'self' data:${plaid}`,
    `connect-src 'self'${signIn ? ` ${new URL(signIn.issuer).origin} ${PLAID_API}` : ""}`,
    `frame-src ${signIn ? `${PLAID}${turnstile}` : "'none'"}`,
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    // No other site may show this one inside itself, where it could steal a click.
    "frame-ancestors 'none'",
  ].join("; ");
}
