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
  title,
  label = "6-digit code from the app",
  submit = "Confirm",
  pending,
  disabled,
  refusal,
  onSubmit,
}: {
  setup: AuthenticatorSetup;
  /** For a page that has a heading of its own for more than this. */
  title?: string;
  label?: string;
  submit?: string;
  pending?: string | null;
  disabled: boolean;
  refusal: string | null;
  onSubmit: (code: string) => void;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => headingRef.current?.focus(), []);

  return (
    <div className="mt-6">
      {title ? (
        <h3
          ref={headingRef}
          tabIndex={-1}
          className="w-fit rounded-lg text-sm font-semibold text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          {title}
        </h3>
      ) : null}
      {/* White also in the dark: a scanner needs a light edge around it. */}
      {/* eslint-disable-next-line @next/next/no-img-element -- made in memory */}
      <img
        src={setup.qrCode}
        alt="QR code for your authenticator app. The setup key below does the same."
        width={216}
        height={216}
        className="mx-auto mt-5 mb-2 size-[216px] max-w-full rounded-xl bg-paper object-contain p-2"
      />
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
        label={label}
        legend="Confirm your authenticator app"
        submit={submit}
        pending={pending}
        validate={validateAuthenticatorCode}
        disabled={disabled}
        refusal={refusal}
        onSubmit={onSubmit}
      />
    </div>
  );
}
