import { afterEach, beforeEach, expect, it, vi } from "vitest";

const CONFIG = {
  issuer: "https://auth.example.test",
  publishableKey: "sb_publishable_synthetic",
};
const session = { name: "the session" };
const createSession = vi.fn(() => session);

beforeEach(() => {
  vi.resetModules();
  createSession.mockClear();
  vi.doMock("./session", () => ({ createSession }));
  vi.stubGlobal("window", { location: { origin: "https://web.example.test" } });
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

  // Kept until it can be reported.
  const error = new Error("Coffee 4.50");
  reportError(error);
  const report = vi.fn();
  const watchErrors = vi.fn(() => report);
  arrive({ watchErrors });
  await vi.waitFor(() => expect(report).toHaveBeenCalledOnce());
  expect(watchErrors).toHaveBeenCalledWith(session);
  expect(report.mock.calls[0][0]).toBe(error);
});

it("opens the session when the error reports can't be loaded", async () => {
  vi.doMock("./watch-errors", () => Promise.reject(new Error("offline")));
  const { endStoredSession, reportError } = await import("./use-session");
  endStoredSession(CONFIG);
  await vi.waitFor(() => expect(createSession).toHaveBeenCalledOnce());
  expect(() => reportError(new Error())).not.toThrow();
});
