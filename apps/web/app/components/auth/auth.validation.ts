import type { AuthFieldValidationResult, MfaMethod } from "./auth.types";

const SIMPLE_EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const SIX_DIGIT_PATTERN = /^\d{6}$/;
const RECOVERY_CODE_PATTERN = /^[A-Z0-9]+(?:-[A-Z0-9]+){1,4}$/;

/**
 * Pure format validation, shared by the preview and live sign-in.
 * Does not perform authentication decisions or touch external services.
 */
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

export function normalizeMfaInput(rawCode: string, method: MfaMethod): string {
  if (method === "authenticator") {
    return rawCode.replace(/\s+/g, "");
  }
  return rawCode.trim().toUpperCase();
}

export function validateMfaCode(
  rawCode: string,
  method: MfaMethod,
): AuthFieldValidationResult {
  const normalized = normalizeMfaInput(rawCode, method);
  if (!normalized) {
    return {
      ok: false,
      error:
        method === "authenticator"
          ? "Enter the 6-digit verification code."
          : "Enter a synthetic recovery code.",
    };
  }

  if (method === "authenticator") {
    if (!SIX_DIGIT_PATTERN.test(normalized)) {
      return {
        ok: false,
        error: "Verification code must be exactly 6 digits (0–9).",
      };
    }
    return { ok: true, value: normalized };
  }

  if (normalized.length < 8 || !RECOVERY_CODE_PATTERN.test(normalized)) {
    return {
      ok: false,
      error:
        "Enter a recovery code matching the synthetic format (e.g. DEMOX-2468-1097).",
    };
  }
  return { ok: true, value: normalized };
}

export const validateAuthenticatorCode = (rawCode: string) =>
  validateMfaCode(rawCode, "authenticator");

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
    return "••••";
  }
  const local = trimmed.slice(0, atIndex);
  const domain = trimmed.slice(atIndex + 1);
  const visiblePrefix = local.length <= 1 ? local : local.slice(0, 2);
  return `${visiblePrefix}••••@${domain}`;
}
