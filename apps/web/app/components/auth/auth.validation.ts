import type { AuthFieldValidationResult } from "./auth.types";

const SIMPLE_EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export function validateSignInIdentifier(
  rawEmail: string,
): AuthFieldValidationResult {
  const trimmed = rawEmail.trim().toLowerCase();
  if (!trimmed) {
    return {
      ok: false,
      error: "Enter an email address to continue.",
    };
  }
  if (!SIMPLE_EMAIL_PATTERN.test(trimmed)) {
    return {
      ok: false,
      error: "Enter a full email address, such as name@example.com.",
    };
  }
  return { ok: true, value: trimmed };
}

export function validateAuthenticatorCode(
  rawCode: string,
): AuthFieldValidationResult {
  const value = rawCode.replace(/\s+/g, "");
  return /^\d{6}$/.test(value)
    ? { ok: true, value }
    : { ok: false, error: "Enter the 6 digits from your authenticator app." };
}

/** Supabase can send emailed codes of six to ten digits. */
export function validateEmailCode(rawCode: string): AuthFieldValidationResult {
  const value = rawCode.replace(/\s+/g, "");
  return /^\d{6,10}$/.test(value)
    ? { ok: true, value }
    : { ok: false, error: "Enter the digits from the email." };
}

export function maskEmailForDisplay(rawEmail: string): string {
  const trimmed = rawEmail.trim();
  const atIndex = trimmed.indexOf("@");
  if (atIndex <= 0 || atIndex === trimmed.length - 1) {
    return "•••";
  }
  const local = trimmed.slice(0, atIndex);
  const domain = trimmed.slice(atIndex + 1);
  return `${local.slice(0, 1)}•••@${domain}`;
}
