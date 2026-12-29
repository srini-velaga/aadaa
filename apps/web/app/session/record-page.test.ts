import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { recordPage } from "./record-page";
import type { Session } from "./session";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

function signedIn(post = vi.fn(async () => ({}))) {
  const call = vi.fn(async (send: (api: object, options: object) => unknown) =>
    send({ POST: post }, { headers: { Authorization: "Bearer made-up" } }),
  );
  return { session: { call } as unknown as Session, call, post };
}

it.each([
  ["/overview", "overview"],
  ["/trends", "trends"],
  ["/transactions/", "transactions"],
  ["/transactions/import", "import"],
])("sends only the name of %s", (pathname, page) => {
  const { session, post } = signedIn();
  recordPage(session, pathname);
  expect(post).not.toHaveBeenCalled();
  vi.advanceTimersByTime(1000);
  expect(post).toHaveBeenCalledExactlyOnceWith("/v1/page-openings", {
    headers: { Authorization: "Bearer made-up" },
    body: { page },
  });
});

it.each(["/", "/sign-in", "/preview/overview", "/coffee"])(
  "sends nothing for %s",
  (pathname) => {
    const { session, call } = signedIn();
    recordPage(session, pathname);
    vi.runAllTimers();
    expect(call).not.toHaveBeenCalled();
  },
);

it("fails without a word", async () => {
  const { session, post } = signedIn(vi.fn().mockRejectedValue(Error("Down")));
  recordPage(session, "/trends");
  await vi.runAllTimersAsync();
  expect(post).toHaveBeenCalled();
  // An unhandled rejection would fail this test run.
});

it("does not count a page that is left at once", () => {
  const { session, call } = signedIn();
  recordPage(session, "/settings")?.();
  vi.runAllTimers();
  expect(call).not.toHaveBeenCalled();
});
