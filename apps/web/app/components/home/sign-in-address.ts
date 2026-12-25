/**
 * The private site's sign-in page, from the server's settings. The demo and the
 * private site share nothing else (ADR 0023). Null hides every sign-in link.
 */
export function signInAddress(): string | null {
  const address = process.env.SIGN_IN_URL ?? "";
  return /^https:\/\/[a-z0-9.-]+\/sign-in$/.test(address) ? address : null;
}
