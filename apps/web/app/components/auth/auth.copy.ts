import type { AuthPendingAction } from "./auth.types";

interface AuthCopy {
  lastStep: string;
  pending: Record<Exclude<AuthPendingAction, null>, string>;
  signedOut: { title: string; detail: string; announcement: string };
  expired: { title: string; detail: string; announcement: string };
  inactive: { title: string; detail: string; announcement: string };
  noAccess: { title: string; detail: string; announcement: string };
  signIn: { intro: string; legend: string; label: string; submit: string };
  verify: { title: string; resend: string };
  mfa: { intro: (email: string) => string; label: string; invalid: string };
  signedIn: { title: string; intro: string };
  signOut: string;
}

export const PREVIEW_COPY: AuthCopy = {
  lastStep: "Preview active",
  pending: {
    signing_in: "Continuing to verification…",
    using_passkey: "Checking your passkey…",
    resending_verification: "Resending synthetic verification…",
    confirming_verification: "Checking verification status…",
    starting_setup: "Starting setup…",
    verifying_mfa: "Verifying code…",
    refreshing_challenge: "Requesting new synthetic code…",
    signing_out: "Signing out…",
  },
  signedOut: {
    title: "You have signed out",
    detail:
      "Your preview session has ended and in-memory demo state was cleared.",
    announcement: "You have signed out. Your preview session has ended.",
  },
  expired: {
    title: "Preview session expired",
    detail:
      "Start a new synthetic sign-in flow to preview verification and MFA again.",
    announcement: "Your preview session expired. Sign in again to continue.",
  },
  inactive: {
    title: "Preview session ended",
    detail: "The preview has no time limit of its own.",
    announcement: "Your preview session ended.",
  },
  noAccess: {
    title: "No access in this preview",
    detail: "The preview opens no accounts.",
    announcement: "No access in this preview. It opens no accounts.",
  },
  signIn: {
    intro:
      "Synthetic preview only. Do not enter real credentials or personal email addresses.",
    legend: "Synthetic sign-in details",
    label: "Email address (synthetic)",
    submit: "Continue to verification",
  },
  verify: { title: "Verify your identity", resend: "Resend verification" },
  mfa: {
    intro: (email) => `Enter the 6-digit synthetic code for ${email}.`,
    label: "6-digit authenticator code (synthetic)",
    invalid: "Check the synthetic demo code and try again.",
  },
  signedIn: {
    title: "Preview session active",
    intro:
      "All authentication UI steps completed in memory. No real session cookie, token, or database access is active.",
  },
  signOut:
    "This ends this preview session and clears all in-memory demo inputs. In the live app, signing out will revoke your session token.",
};

export const LIVE_COPY: AuthCopy = {
  lastStep: "Signed in",
  pending: {
    signing_in: "Sending a code…",
    using_passkey: "Waiting for your passkey…",
    resending_verification: "Sending a new code…",
    confirming_verification: "Checking the code…",
    starting_setup: "Making your setup code…",
    verifying_mfa: "Checking the code…",
    refreshing_challenge: "Starting again…",
    signing_out: "Signing out…",
  },
  signedOut: {
    title: "You have signed out",
    detail: "This browser no longer shows your private data.",
    announcement: "You have signed out.",
  },
  expired: {
    title: "Your session ended",
    detail: "Sign in again to continue.",
    announcement: "Your session ended. Sign in again to continue.",
  },
  inactive: {
    title: "You were signed out",
    detail: "aadaa was not used for 30 minutes. Sign in again to continue.",
    announcement:
      "You were signed out, because aadaa was not used for 30 minutes. Sign in again to continue.",
  },
  noAccess: {
    title: "You don't have access yet",
    detail: "Ask the person who invited you.",
    announcement: "You don't have access yet. Ask the person who invited you.",
  },
  signIn: {
    intro:
      "We email you a code, then ask for one from your authenticator app. Accounts are by invitation.",
    legend: "Sign-in details",
    label: "Email address",
    submit: "Email me a code",
  },
  verify: { title: "Check your email", resend: "Send a new code" },
  mfa: {
    intro: (email) =>
      `Enter the 6-digit code from your authenticator app for ${email}.`,
    label: "6-digit authenticator code",
    invalid: "Check your authenticator app and try again.",
  },
  signedIn: {
    title: "You are signed in",
    intro:
      "Every tab of this browser stays signed in until you sign out, or until aadaa is not used for 30 minutes.",
  },
  signOut:
    "This ends your session and clears your private data from every tab of this browser.",
};
