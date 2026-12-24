"use client";

import { useState, useSyncExternalStore } from "react";
import { RotateCcw, ShieldAlert, TriangleAlert } from "lucide-react";
import {
  AuthPanel,
  DEMO_EMAIL,
  DEMO_MFA_CODE,
  DEMO_RECOVERY_CODE,
} from "../../components/auth";
import {
  SCENARIO_PRESETS,
  createAuthPreviewController,
} from "./preview-controller";

function AuthLandscapeBackdrop() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 660 220"
      className="pointer-events-none h-auto w-full select-none"
      preserveAspectRatio="xMidYMax slice"
    >
      <circle cx="480" cy="84" r="56" className="fill-series-secondary" />
      <path
        className="fill-mint"
        d="M0 220Q160 115 290 130T560 90T720 110V240H0"
      />
      <path
        className="fill-action/50"
        d="M0 220Q140 100 350 155T670 118V240H0"
      />
      <path className="fill-action" d="M80 240Q310 175 450 148T690 158V240" />
      <path className="fill-ink" d="M260 240Q430 210 560 175T700 168V240" />
    </svg>
  );
}

export function AuthPreviewClient() {
  const [controller] = useState(() => createAuthPreviewController());
  const snapshot = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot,
    controller.getSnapshot,
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 rounded-3xl border border-ink/12 bg-white p-4 lg:flex-row lg:items-center lg:justify-between lg:gap-6 lg:px-6">
        <div className="flex min-w-0 items-start gap-2.5 text-sm text-muted">
          <TriangleAlert
            size={18}
            className="mt-0.5 shrink-0 text-warning"
            aria-hidden="true"
          />
          <p className="leading-6">
            In-memory preview with synthetic data and mock callbacks only. No
            real credentials, network calls, storage, or sessions are created.
          </p>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2.5 lg:flex-nowrap">
          <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-full border border-muted bg-ivory px-3.5 py-1.5 text-xs font-medium text-ink has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ink">
            <input
              type="checkbox"
              checked={snapshot.simulateDelay}
              onChange={(event) =>
                controller.setSimulateDelay(event.target.checked)
              }
              className="h-4 w-4 accent-ink"
            />
            Simulate slow response
          </label>

          <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-full border border-muted bg-ivory px-3.5 py-1.5 text-xs font-medium text-ink has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ink">
            <input
              type="checkbox"
              checked={snapshot.simulateNextError}
              onChange={(event) =>
                controller.setSimulateNextError(event.target.checked)
              }
              className="h-4 w-4 accent-warning"
            />
            Simulate next error
          </label>

          <button
            type="button"
            onClick={() => controller.reset()}
            className="inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-full border border-muted bg-white px-3.5 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            <RotateCcw size={14} aria-hidden="true" />
            Reset preview
          </button>
        </div>
      </div>

      <div
        role="group"
        aria-label="Preview authentication states"
        className="flex flex-wrap gap-2"
      >
        {SCENARIO_PRESETS.map((preset) => {
          const selected = snapshot.activeScenario === preset.id;
          return (
            <button
              key={preset.id}
              type="button"
              aria-pressed={selected}
              onClick={() => controller.applyScenario(preset.id)}
              className={`min-h-9 cursor-pointer rounded-full border px-3.5 py-1 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink ${
                selected
                  ? "border-ink bg-action text-ivory"
                  : "border-muted bg-white text-muted hover:bg-soft hover:text-ink"
              }`}
            >
              {preset.label}
            </button>
          );
        })}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,560px)_1fr] lg:items-start">
        <AuthPanel
          key={snapshot.panelKey}
          state={snapshot.flowState}
          pendingAction={snapshot.pendingAction}
          error={snapshot.error}
          statusMessage={snapshot.statusMessage}
          initialEmail={snapshot.initialEmail}
          initialCode={snapshot.initialCode}
          initialSignOutDialogOpen={snapshot.initialSignOutDialogOpen}
          onSignIn={(input) => controller.signIn(input)}
          onEmailChange={() => controller.invalidateSignInRetry()}
          onResendVerification={() => controller.resendVerification()}
          onConfirmVerification={() => controller.confirmVerification()}
          onVerifyMfa={(input) => controller.verifyMfa(input)}
          onMfaCodeChange={() => controller.invalidateMfaRetry()}
          onSwitchMfaMethod={(method) => controller.switchMfaMethod(method)}
          onRequestNewChallenge={() => controller.requestNewChallenge()}
          onRetry={() => controller.retry()}
          onBackToSignIn={() => controller.backToSignIn()}
          onSignOut={() => controller.signOut()}
          onCancelSignOut={() => controller.cancelSignOut()}
        />

        <aside
          aria-label="Synthetic preview notes"
          className="overflow-hidden rounded-3xl border border-ink/10 bg-soft"
        >
          <div className="space-y-4 p-6 sm:p-7">
            <div className="flex items-start gap-2.5">
              <ShieldAlert
                size={18}
                aria-hidden="true"
                className="mt-0.5 shrink-0 text-ink"
              />
              <div>
                <h2 className="font-semibold text-2xl tracking-tight text-ink">
                  Boundary notes
                </h2>
                <p className="mt-1 text-sm leading-6 text-muted">
                  This standalone preview covers RKI-30 UI states only. Backend
                  session verification, owner isolation, and RLS policies remain
                  in RKI-5.
                </p>
              </div>
            </div>

            <dl className="space-y-2.5 rounded-2xl border border-ink/10 bg-white p-4 text-xs leading-5 text-muted">
              <div className="flex flex-wrap justify-between gap-2">
                <dt className="font-medium text-ink">Demo email</dt>
                <dd className="font-mono [overflow-wrap:anywhere]">
                  {DEMO_EMAIL}
                </dd>
              </div>
              <div className="flex flex-wrap justify-between gap-2 border-t border-ink/10 pt-2">
                <dt className="font-medium text-ink">Authenticator code</dt>
                <dd className="font-mono">{DEMO_MFA_CODE}</dd>
              </div>
              <div className="flex flex-wrap justify-between gap-2 border-t border-ink/10 pt-2">
                <dt className="font-medium text-ink">Recovery code</dt>
                <dd className="font-mono">{DEMO_RECOVERY_CODE}</dd>
              </div>
            </dl>

            <p className="text-xs leading-5 text-muted">
              Tip: Toggle{" "}
              <strong className="text-ink">Simulate slow response</strong> to
              inspect pending controls, or{" "}
              <strong className="text-ink">Simulate next error</strong> to test
              recoverable Retry without losing your synthetic draft.
            </p>
          </div>

          <div className="hidden lg:block">
            <AuthLandscapeBackdrop />
          </div>
        </aside>
      </div>
    </div>
  );
}
