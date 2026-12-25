"use client";

import { useEffect, useRef } from "react";
import type { AuthenticatorSetup } from "./auth.types";
import { validateAuthenticatorCode } from "./auth.validation";
import { CodeForm } from "./code-form";

/**
 * Shows the QR code and key of a new authenticator, then asks for its first
 * code. Give it the setup's id as its React key, so that a new one starts empty.
 */
export function AuthenticatorSetupForm({
  setup,
  disabled,
  refusal,
  onSubmit,
}: {
  setup: AuthenticatorSetup;
  disabled: boolean;
  refusal: string | null;
  onSubmit: (code: string) => void;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => headingRef.current?.focus(), []);

  return (
    <div className="mt-6">
      <h3
        ref={headingRef}
        tabIndex={-1}
        className="w-fit rounded-lg text-sm font-semibold text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        Scan this with your authenticator app
      </h3>
      <div className="mt-3 rounded-2xl bg-page p-4">
        {/* eslint-disable-next-line @next/next/no-img-element -- made in memory */}
        <img
          src={setup.qrCode}
          alt="QR code for your authenticator app. The setup key below does the same."
          width={200}
          height={200}
          className="mx-auto box-content size-50 rounded-xl bg-white p-3"
        />
      </div>
      <a
        href={setup.uri}
        className="mt-3 inline-flex min-h-11 items-center text-sm font-medium text-ink underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        Open an authenticator app on this device
      </a>
      <p className="mt-1 text-sm leading-6 text-muted">
        Or type this key into the app:
      </p>
      <p className="mt-1 rounded-xl bg-page px-4 py-3 font-mono text-sm break-words text-ink select-all">
        {(setup.secret.match(/.{1,4}/g) ?? []).map((group, index) => (
          // Spaced with margins, so a copied key has no spaces in it.
          <span key={index} className="mr-2 inline-block">
            {group}
          </span>
        ))}
      </p>
      <p className="mt-3 text-sm leading-6 text-muted">
        Don’t share the QR code or the key. Anyone who has them can make your
        codes.
      </p>
      <CodeForm
        label="6-digit code from the app"
        legend="Confirm your authenticator app"
        submit="Confirm"
        validate={validateAuthenticatorCode}
        disabled={disabled}
        refusal={refusal}
        onSubmit={onSubmit}
      />
    </div>
  );
}
