import { expect, it, vi } from "vitest";
import type { Session } from "../../session/session";
import { isUnsure, lastDeletion } from "./deletion";
import { privacySource } from "./private";

const ASKED = { data: { id: "confirmation-1" }, response: new Response() };
const NEW_CODE = "Enter a new authenticator code for this action";
const SIGN_IN_AGAIN =
  "This authenticator was added after signing in. Sign in again first";
// An empty archive is only the record that every ZIP file ends with.
const ZIP = new Blob(["PK\x05\x06", new Uint8Array(18)]);
const answer = (status: number, detail?: string) => ({
  error: detail && { detail },
  response: new Response(null, { status }),
});

type Send = (path: string, init?: RequestInit) => Promise<unknown>;

function source() {
  const steps: string[] = [];
  const api = {
    POST: vi.fn<Send>(async (path) => {
      steps.push(path);
      return path.endsWith("/export")
        ? { data: ZIP, response: new Response() }
        : ASKED;
    }),
    DELETE: vi.fn(async (path: string): Promise<unknown> => {
      steps.push(path);
      return answer(202);
    }),
  };
  const check = vi.fn(async (code: string): Promise<object> => {
    steps.push(code);
    return { value: true };
  });
  const SIGNED_OUT = { sessionId: null, flow: { step: "signed_out" } };
  let snapshot: object = {
    sessionId: "first",
    flow: { step: "authenticated" },
  };
  const listeners = new Set<() => void>();
  function show(next: object) {
    snapshot = next;
    for (const listener of listeners) listener();
  }
  const signOut = vi.fn(async () => show(SIGNED_OUT));
  const session = {
    // Like the real one, it drops an answer if the session changed meanwhile.
    call: async (send: (...args: unknown[]) => unknown) => {
      const mine = snapshot;
      const answer = await send(api, {});
      if (mine !== snapshot) throw new Error("Session changed");
      return answer;
    },
    authenticators: { check },
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    signOut,
  } as unknown as Session;
  return {
    ...{ ...api, ...privacySource(session), check, signOut, steps, listeners },
    signedOut: () => show(SIGNED_OUT),
    asksForCode: () => show({ ...SIGNED_OUT, pendingAction: "signing_in" }),
    /** Someone gives an email code in this tab, and could be anyone. */
    nextPerson: () =>
      show({ sessionId: null, flow: { step: "mfa_challenge" } }),
  };
}

const shown = () => lastDeletion()?.state;

it("asks first, then enters the code, then acts", async () => {
  const s = source();
  expect(await s.download("135791")).toEqual({ value: expect.any(Blob) });
  expect(await s.deleteEverything("246802")).toEqual({ state: "started" });
  expect(s.steps).toEqual([
    ...["/v1/me/confirmations", "135791", "/v1/me/export"],
    ...["/v1/me/confirmations", "246802", "/v1/me"],
  ]);
  expect(s.POST.mock.calls).toMatchObject([
    [expect.anything(), { body: { action: "export" } }],
    [expect.anything(), { body: { confirmation_id: "confirmation-1" } }],
    [expect.anything(), { body: { action: "delete" } }],
  ]);
  expect(s.DELETE).toHaveBeenCalledWith("/v1/me", {
    params: { query: { confirmation_id: "confirmation-1" } },
  });
});

it("gives the export more time than other requests", async () => {
  const limit = vi.spyOn(AbortSignal, "timeout");
  const s = source();
  await s.download("135791");
  expect(limit.mock.calls).toEqual([[35_000]]);
  expect(s.POST.mock.lastCall![1]!.signal).toBe(limit.mock.results[0].value);
});

it("never hands over a file that was cut off", async () => {
  const s = source();
  for (const part of [ZIP.slice(0, -1), new Blob(["PK"]), new Blob([])]) {
    s.POST.mockResolvedValueOnce(ASKED).mockResolvedValueOnce({
      data: part,
      response: new Response(),
    });
    expect(await s.download("135791")).toEqual({
      problem: expect.stringContaining("could not be made"),
    });
  }
});

it("does nothing without an accepted code", async () => {
  const s = source();
  const problem = "That code did not match.";
  s.check.mockResolvedValue({ problem });
  expect(await s.download("000000")).toEqual({ problem });
  expect(await s.deleteEverything("000000")).toEqual({
    state: "refused",
    problem,
  });
  s.POST.mockResolvedValue(answer(503));
  s.check.mockClear();
  expect(await s.deleteEverything("135791")).toMatchObject({
    state: "refused",
  });
  expect(s.check).not.toHaveBeenCalled();
  expect(s.DELETE).not.toHaveBeenCalled();
});

it.each([
  [NEW_CODE, "next one"],
  [SIGN_IN_AGAIN, "sign in again"],
])("explains a refused code: %s", async (detail, words) => {
  const s = source();
  const problem = expect.stringContaining(words);
  s.POST.mockResolvedValueOnce(ASKED).mockResolvedValueOnce(
    answer(403, detail),
  );
  expect(await s.download("135791")).toEqual({ problem });
  s.DELETE.mockResolvedValueOnce(answer(403, detail));
  expect(await s.deleteEverything("135791")).toEqual({
    state: "refused",
    problem,
  });
});

it("tracks a request from the moment the code is entered", async () => {
  const s = source();
  s.check.mockImplementationOnce(async () => {
    expect(shown()).toBe("checking");
    return { problem: "That code did not match." };
  });
  await s.deleteEverything("000000");
  expect(shown()).toBe("refused");
  s.DELETE.mockResolvedValueOnce(answer(403, NEW_CODE));
  await s.deleteEverything("135791");
  expect(shown()).toBe("refused");
  s.nextPerson();
});

it("signs out once the account is closed", async () => {
  const s = source();
  s.DELETE.mockImplementationOnce(async () => {
    expect(shown()).toBe("waiting");
    return answer(202);
  });
  await s.deleteEverything("135791");
  expect(s.signOut).toHaveBeenCalledOnce();
  expect(shown()).toBe("started");
  // Whoever signs in next asked for nothing.
  s.nextPerson();
  expect(shown()).toBeUndefined();
});

it("never calls a deletion refused when its answer is lost", async () => {
  const s = source();
  s.DELETE.mockResolvedValueOnce(answer(503));
  expect(await s.deleteEverything("135791")).toEqual({ state: "unsure" });
  expect(isUnsure(lastDeletion())).toBe(true);
  // Neither problem with the next try says what happened to the first one.
  s.POST.mockResolvedValueOnce(answer(503));
  await s.deleteEverything("135791");
  expect(isUnsure(lastDeletion())).toBe(true);
  s.DELETE.mockResolvedValueOnce(answer(403, NEW_CODE));
  await s.deleteEverything("135791");
  expect(isUnsure(lastDeletion())).toBe(true);
  expect(s.listeners.size).toBe(1);
  expect(s.signOut).not.toHaveBeenCalled();
  s.nextPerson();
});

it("keeps the outcome when the session ends before the answer", async () => {
  for (const [status, state] of [
    [202, "started"],
    [401, "unsure"],
  ] as const) {
    const s = source();
    s.DELETE.mockImplementationOnce(async () => {
      s.signedOut();
      return answer(status);
    });
    expect(await s.deleteEverything("135791")).toEqual({ state });
    expect(shown()).toBe(state);
    expect(s.signOut).not.toHaveBeenCalled();
    s.nextPerson();
  }
});

it("leaves the next person alone when an old answer arrives", async () => {
  for (const signsIn of ["asksForCode", "nextPerson"] as const) {
    const s = source();
    s.DELETE.mockImplementationOnce(async () => {
      s.signedOut();
      s[signsIn]();
      return answer(202);
    });
    await s.deleteEverything("135791");
    expect(shown()).toBeUndefined();
    expect(s.signOut).not.toHaveBeenCalled();
  }
});

it("says so when the file could not be made", async () => {
  const s = source();
  const problem = expect.stringContaining("could not be made");
  s.POST.mockResolvedValueOnce(ASKED).mockResolvedValueOnce(answer(503));
  expect(await s.download("135791")).toEqual({ problem });
  s.POST.mockResolvedValueOnce(ASKED).mockRejectedValueOnce(new Error("lost"));
  expect(await s.download("135791")).toEqual({ problem });
});
