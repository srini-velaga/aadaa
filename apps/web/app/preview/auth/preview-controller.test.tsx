import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DEMO_EMAIL, DEMO_MFA_CODE } from "../../components/auth";
import {
  SIMULATED_DELAY_MS,
  createAuthPreviewController,
} from "./preview-controller";

describe("auth preview controller async reset and scenario races", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("cancels slow sign-in when Reset preview runs before the delay resolves", async () => {
    const controller = createAuthPreviewController();
    controller.setSimulateDelay(true);

    const pending = controller.signIn({ email: DEMO_EMAIL });
    expect(controller.getSnapshot().pendingAction).toBe("signing_in");

    controller.reset();
    await vi.advanceTimersByTimeAsync(SIMULATED_DELAY_MS);
    await pending;

    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("signed_out");
    expect(snap.pendingAction).toBeNull();
    expect(snap.statusMessage).toBeNull();
    expect(snap.activeScenario).toBe("signed_out");
    expect(snap.simulateDelay).toBe(false);
  });

  it("cancels slow sign-in when switching scenarios before completion", async () => {
    const controller = createAuthPreviewController();
    controller.setSimulateDelay(true);

    const pending = controller.signIn({ email: DEMO_EMAIL });
    controller.applyScenario("mfa_active");

    await vi.advanceTimersByTimeAsync(SIMULATED_DELAY_MS);
    await pending;

    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("mfa_challenge");
    expect(snap.activeScenario).toBe("mfa_active");
    expect(snap.pendingAction).toBeNull();
    expect(snap.statusMessage).toBeNull();
  });

  it("cancels slow resend verification when Reset preview or scenario switch runs", async () => {
    const controller = createAuthPreviewController();
    controller.applyScenario("verification_required");
    controller.setSimulateDelay(true);

    const pending = controller.resendVerification();
    expect(controller.getSnapshot().pendingAction).toBe(
      "resending_verification",
    );

    controller.applyScenario("verification_required");
    await vi.advanceTimersByTimeAsync(SIMULATED_DELAY_MS);
    await pending;

    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("verification_required");
    if (snap.flowState.step === "verification_required") {
      expect(snap.flowState.resendCount).toBe(0);
    }
    expect(snap.pendingAction).toBeNull();
    expect(snap.statusMessage).toBeNull();
  });

  it("cancels slow confirm verification when switching to signed in", async () => {
    const controller = createAuthPreviewController();
    controller.applyScenario("verification_required");
    controller.setSimulateDelay(true);

    const pending = controller.confirmVerification();
    controller.applyScenario("authenticated");

    await vi.advanceTimersByTimeAsync(SIMULATED_DELAY_MS);
    await pending;

    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("authenticated");
    expect(snap.activeScenario).toBe("authenticated");
    expect(snap.statusMessage).toBeNull();
  });

  it("cancels slow MFA verify when Reset preview runs", async () => {
    const controller = createAuthPreviewController();
    controller.applyScenario("mfa_active");
    controller.setSimulateDelay(true);

    const pending = controller.verifyMfa({
      code: DEMO_MFA_CODE,
      method: "authenticator",
    });
    expect(controller.getSnapshot().pendingAction).toBe("verifying_mfa");

    controller.reset();
    await vi.advanceTimersByTimeAsync(SIMULATED_DELAY_MS);
    await pending;

    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("signed_out");
    expect(snap.activeScenario).toBe("signed_out");
    expect(snap.pendingAction).toBeNull();
    expect(snap.statusMessage).toBeNull();
  });

  it("cancels slow requestNewChallenge when switching to signed out", async () => {
    const controller = createAuthPreviewController();
    controller.applyScenario("mfa_expired");
    controller.setSimulateDelay(true);

    const pending = controller.requestNewChallenge();
    controller.applyScenario("signed_out");

    await vi.advanceTimersByTimeAsync(SIMULATED_DELAY_MS);
    await pending;

    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("signed_out");
    expect(snap.activeScenario).toBe("signed_out");
    expect(snap.statusMessage).toBeNull();
  });

  it("cancels slow sign-out when switching to verification", async () => {
    const controller = createAuthPreviewController();
    controller.applyScenario("sign_out_dialog");
    controller.setSimulateDelay(true);

    const pending = controller.signOut();
    expect(controller.getSnapshot().pendingAction).toBe("signing_out");

    controller.applyScenario("verification_required");
    await vi.advanceTimersByTimeAsync(SIMULATED_DELAY_MS);
    await pending;

    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("verification_required");
    expect(snap.activeScenario).toBe("verification_required");
    expect(snap.statusMessage).toBeNull();
  });

  it("cancels slow sign-in when backToSignIn runs", async () => {
    const controller = createAuthPreviewController();
    controller.setSimulateDelay(true);

    const pending = controller.signIn({ email: DEMO_EMAIL });
    controller.backToSignIn();

    await vi.advanceTimersByTimeAsync(SIMULATED_DELAY_MS);
    await pending;

    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("signed_out");
    expect(snap.pendingAction).toBeNull();
    expect(snap.statusMessage).toBeNull();
  });

  it("does not emit a stale error when Reset preview interrupts a failing slow sign-in", async () => {
    const controller = createAuthPreviewController();
    controller.setSimulateDelay(true);
    controller.setSimulateNextError(true);

    const pending = controller.signIn({ email: DEMO_EMAIL });
    controller.reset();

    await vi.advanceTimersByTimeAsync(SIMULATED_DELAY_MS);
    await pending;

    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("signed_out");
    expect(snap.error).toBeNull();
    expect(snap.simulateNextError).toBe(false);
    expect(snap.simulateDelay).toBe(false);
  });

  it("applies toggle updates and reset synchronously with no effect lag", async () => {
    const controller = createAuthPreviewController();
    controller.setSimulateNextError(true);
    await controller.signIn({ email: DEMO_EMAIL });
    expect(controller.getSnapshot().error).not.toBeNull();
    expect(controller.getSnapshot().simulateNextError).toBe(false);

    // Retry immediately after error clears toggle succeeds synchronously.
    await controller.retry();
    expect(controller.getSnapshot().flowState.step).toBe(
      "verification_required",
    );

    // Reset clears simulateDelay synchronously so next action completes without waiting.
    controller.setSimulateDelay(true);
    controller.reset();
    await controller.signIn({ email: DEMO_EMAIL });
    expect(controller.getSnapshot().flowState.step).toBe(
      "verification_required",
    );
    expect(controller.getSnapshot().pendingAction).toBeNull();
  });

  it("clears the pending sign-in retry action and error when the email is edited", async () => {
    const controller = createAuthPreviewController();
    controller.setSimulateNextError(true);

    await controller.signIn({ email: "first@example.test" });
    expect(controller.getSnapshot().flowState.step).toBe("signed_out");
    expect(controller.getSnapshot().error).not.toBeNull();

    controller.invalidateSignInRetry();
    expect(controller.getSnapshot().error).toBeNull();

    // Retrying after editing must NOT replay first@example.test.
    await controller.retry();
    expect(controller.getSnapshot().flowState.step).toBe("signed_out");

    await controller.signIn({ email: "second@example.test" });
    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("verification_required");
    if (snap.flowState.step === "verification_required") {
      expect(snap.flowState.email).toBe("second@example.test");
    }
  });

  it("clears the pending sign-out retry action and error when sign-out is canceled", async () => {
    const controller = createAuthPreviewController();
    controller.applyScenario("sign_out_dialog");
    controller.setSimulateNextError(true);

    await controller.signOut();
    expect(controller.getSnapshot().flowState.step).toBe("authenticated");
    expect(controller.getSnapshot().error).not.toBeNull();

    controller.cancelSignOut();
    expect(controller.getSnapshot().error).toBeNull();

    // Retrying after cancel must NOT sign the user out.
    await controller.retry();
    expect(controller.getSnapshot().flowState.step).toBe("authenticated");
    expect(controller.getSnapshot().activeScenario).toBe("sign_out_dialog");
  });

  it("clears the pending MFA retry action and error when the code is edited", async () => {
    const controller = createAuthPreviewController();
    controller.applyScenario("mfa_active");
    controller.setSimulateNextError(true);

    await controller.verifyMfa({
      code: DEMO_MFA_CODE,
      method: "authenticator",
    });
    expect(controller.getSnapshot().flowState.step).toBe("mfa_challenge");
    expect(controller.getSnapshot().error).not.toBeNull();

    controller.invalidateMfaRetry();
    expect(controller.getSnapshot().error).toBeNull();

    // Retrying after editing must NOT replay the previous code.
    await controller.retry();
    expect(controller.getSnapshot().flowState.step).toBe("mfa_challenge");
    expect(controller.getSnapshot().activeScenario).toBe("mfa_active");
  });

  it("clears the pending MFA retry action when switching MFA methods", async () => {
    const controller = createAuthPreviewController();
    controller.applyScenario("mfa_active");
    controller.setSimulateNextError(true);

    await controller.verifyMfa({
      code: DEMO_MFA_CODE,
      method: "authenticator",
    });
    expect(controller.getSnapshot().error).not.toBeNull();

    controller.switchMfaMethod("recovery_code");
    expect(controller.getSnapshot().error).toBeNull();

    await controller.retry();
    const snap = controller.getSnapshot();
    expect(snap.flowState.step).toBe("mfa_challenge");
    if (snap.flowState.step === "mfa_challenge") {
      expect(snap.flowState.method).toBe("recovery_code");
    }
  });
});
