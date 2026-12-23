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
      <circle cx="480" cy="84" r="56" fill="#ffbd76" />
      <path fill="#b0c8ac" d="M0 220Q160 115 290 130T560 90T720 110V240H0" />
      <path fill="#719d82" d="M0 220Q140 100 350 155T670 118V240H0" />
      <path fill="#346957" d="M80 240Q310 175 450 148T690 158V240" />
      <path fill="#173f37" d="M260 240Q430 210 560 175T700 168V240" />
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
      <div className="flex flex-col gap-3 rounded-3xl border border-[#163e34]/12 bg-white p-4 lg:flex-row lg:items-center lg:justify-between lg:gap-6 lg:px-6">
        <div className="flex min-w-0 items-start gap-2.5 text-sm text-[#38544b]">
          <TriangleAlert
            size={18}
            className="mt-0.5 shrink-0 text-[#8a4b10]"
            aria-hidden="true"
          />
          <p className="leading-6">
            In-memory preview with synthetic data and mock callbacks only. No
            real credentials, network calls, storage, or sessions are created.
          </p>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2.5 lg:flex-nowrap">
          <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-full border border-[#163e34]/20 bg-[#fafaf7] px-3.5 py-1.5 text-xs font-medium text-[#163e34] has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-[#163e34]">
            <input
              type="checkbox"
              checked={snapshot.simulateDelay}
              onChange={(event) =>
                controller.setSimulateDelay(event.target.checked)
              }
              className="h-4 w-4 accent-[#163e34]"
            />
            Simulate slow response
          </label>

          <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-full border border-[#163e34]/20 bg-[#fafaf7] px-3.5 py-1.5 text-xs font-medium text-[#163e34] has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-[#163e34]">
            <input
              type="checkbox"
              checked={snapshot.simulateNextError}
              onChange={(event) =>
                controller.setSimulateNextError(event.target.checked)
              }
              className="h-4 w-4 accent-[#8a4b10]"
            />
            Simulate next error
          </label>

          <button
            type="button"
            onClick={() => controller.reset()}
            className="inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-full border border-[#163e34]/20 bg-white px-3.5 py-1.5 text-xs font-medium text-[#163e34] transition-colors hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34]"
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
              className={`min-h-9 cursor-pointer rounded-full border px-3.5 py-1 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] ${
                selected
                  ? "border-[#163e34] bg-[#163e34] text-[#fafaf7]"
                  : "border-[#163e34]/15 bg-white text-[#38544b] hover:bg-[#e6eee4] hover:text-[#163e34]"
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
          className="overflow-hidden rounded-3xl border border-[#163e34]/10 bg-[#e7eee3]"
        >
          <div className="space-y-4 p-6 sm:p-7">
            <div className="flex items-start gap-2.5">
              <ShieldAlert
                size={18}
                aria-hidden="true"
                className="mt-0.5 shrink-0 text-[#163e34]"
              />
              <div>
                <h2 className="font-serif text-2xl tracking-tight text-[#163e34]">
                  Boundary notes
                </h2>
                <p className="mt-1 text-sm leading-6 text-[#38544b]">
                  This standalone preview covers RKI-30 UI states only. Backend
                  session verification, owner isolation, and RLS policies remain
                  in RKI-5.
                </p>
              </div>
            </div>

            <dl className="space-y-2.5 rounded-2xl border border-[#163e34]/10 bg-white/80 p-4 text-xs leading-5 text-[#38544b]">
              <div className="flex flex-wrap justify-between gap-2">
                <dt className="font-medium text-[#163e34]">Demo email</dt>
                <dd className="font-mono [overflow-wrap:anywhere]">
                  {DEMO_EMAIL}
                </dd>
              </div>
              <div className="flex flex-wrap justify-between gap-2 border-t border-[#163e34]/10 pt-2">
                <dt className="font-medium text-[#163e34]">
                  Authenticator code
                </dt>
                <dd className="font-mono">{DEMO_MFA_CODE}</dd>
              </div>
              <div className="flex flex-wrap justify-between gap-2 border-t border-[#163e34]/10 pt-2">
                <dt className="font-medium text-[#163e34]">Recovery code</dt>
                <dd className="font-mono">{DEMO_RECOVERY_CODE}</dd>
              </div>
            </dl>

            <p className="text-xs leading-5 text-[#496359]">
              Tip: Toggle{" "}
              <strong className="text-[#163e34]">Simulate slow response</strong>{" "}
              to inspect pending controls, or{" "}
              <strong className="text-[#163e34]">Simulate next error</strong> to
              test recoverable Retry without losing your synthetic draft.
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
