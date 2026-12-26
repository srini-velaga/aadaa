import { afterEach, beforeEach, expect, it, vi } from "vitest";

const CONFIG = {
  issuer: "https://auth.example.test",
  publishableKey: "sb_publishable_synthetic",
};
const UNKNOWN = { flow: null, sessionId: null };
let snapshot: { flow: object | null; sessionId: string | null };
let changed = () => {};
const session = {
  getSnapshot: () => snapshot,
  subscribe: (listener: () => void) => (changed = listener),
};
const createSession = vi.fn(() => session);

beforeEach(() => {
  vi.resetModules();
  snapshot = UNKNOWN;
  createSession.mockClear();
  vi.doMock("./session", () => ({ createSession }));
  vi.stubGlobal("window", {
    location: { origin: "https://web.example.test", pathname: "/transactions" },
  });
});

afterEach(() => {
  vi.doUnmock("./session");
  vi.doUnmock("./watch-errors");
  vi.unstubAllGlobals();
});

it("opens the session while the error reports are still loading", async () => {
  let arrive: (module: object) => void = () => {};
  const loading = new Promise<object>((resolve) => (arrive = resolve));
  vi.doMock("./watch-errors", () => loading);
  const { endStoredSession, reportError } = await import("./use-session");
  endStoredSession(CONFIG);
  await vi.waitFor(() => expect(createSession).toHaveBeenCalledOnce());

  // Nobody was signed in, so neither is kept for whoever signs in next.
  reportError(new Error("not known yet"));
  snapshot = { flow: { step: "signed_out" }, sessionId: null };
  changed();
  reportError(new Error("signed out"));
  // Kept until it can be reported, with the page that it happened on.
  snapshot = { flow: { step: "authenticated" }, sessionId: "session-1" };
  const error = new Error("Coffee 4.50");
  reportError(error);
  window.location.pathname = "/overview";
  const report = vi.fn();
  const watchErrors = vi.fn(() => report);
  arrive({ watchErrors });
  await vi.waitFor(() => expect(report).toHaveBeenCalledOnce());
  expect(watchErrors).toHaveBeenCalledWith(session);
  expect(report).toHaveBeenCalledWith(error, "/transactions");
});

it("forgets an error when the session turns out to have ended", async () => {
  let arrive: (module: object) => void = () => {};
  const loading = new Promise<object>((resolve) => (arrive = resolve));
  vi.doMock("./watch-errors", () => loading);
  const { endStoredSession, reportError } = await import("./use-session");
  endStoredSession(CONFIG);
  reportError(new Error("not known yet"));
  // Known at once when nobody used the session for too long.
  snapshot = { flow: { step: "signed_out" }, sessionId: null };
  await vi.waitFor(() => expect(createSession).toHaveBeenCalledOnce());

  snapshot = { flow: { step: "authenticated" }, sessionId: "session-2" };
  const report = vi.fn();
  const watchErrors = vi.fn(() => report);
  arrive({ watchErrors });
  await vi.waitFor(() => expect(watchErrors).toHaveBeenCalledOnce());
  expect(report).not.toHaveBeenCalled();
});

it("opens the session when the error reports can't be loaded", async () => {
  vi.doMock("./watch-errors", () => Promise.reject(new Error("offline")));
  const { endStoredSession, reportError } = await import("./use-session");
  endStoredSession(CONFIG);
  await vi.waitFor(() => expect(createSession).toHaveBeenCalledOnce());
  expect(() => reportError(new Error())).not.toThrow();
});
