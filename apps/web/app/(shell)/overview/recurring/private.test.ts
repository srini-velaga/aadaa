import { it, expect, vi } from "vitest";
import type { Session } from "../../../session/session";
import { payment } from "../../accounts/handover";
import { recurringSource } from "./private";

function setup() {
  const data = { payments: [] };
  const GET = vi.fn(async () => ({ data, response: new Response() }));
  const PUT = vi.fn(GET.getMockImplementation()!);
  const options = { headers: { Authorization: "Bearer synthetic" } };
  const getSnapshot = vi.fn(() => ({ sessionId: "first" }));
  const session = {
    getSnapshot,
    call: (send: (...args: unknown[]) => unknown) =>
      send({ GET, PUT }, options),
  } as unknown as Session;
  return {
    session,
    getSnapshot,
    data,
    GET,
    PUT,
    options,
    ...recurringSource(session),
  };
}
it("reads the list and sends only the choice, taking totals from the reply", async () => {
  const { GET, PUT, options, data, load, save } = setup();
  expect(await load()).toBe(data);
  expect(GET).toHaveBeenCalledWith("/v1/recurring-payments", options);
  for (const dropped of [true, false]) {
    expect(await save({ id: "stream", dropped })).toBe(data);
    expect(PUT).toHaveBeenLastCalledWith(
      "/v1/recurring-payments/{payment_id}",
      {
        ...options,
        params: { path: { payment_id: "stream" } },
        body: { dropped },
      },
    );
  }
});
it("never sends a queued choice from a previous session", async () => {
  const { PUT, getSnapshot, save } = setup();
  const first = save({ id: "first", dropped: true });
  const next = save({ id: "second", dropped: true });
  await Promise.resolve();
  expect(PUT).toHaveBeenCalledTimes(1);
  getSnapshot.mockReturnValue({ sessionId: "second" });
  await first;
  expect(await next).toBeNull();
  expect(PUT).toHaveBeenCalledTimes(1);
});
it("passes a payment once, within the same session", () => {
  const { session, getSnapshot } = setup();
  payment.send(session, "stream");
  expect(payment.take(session)).toBe("stream");
  expect(payment.take(session)).toBeUndefined();
  payment.send(session, "rent");
  getSnapshot.mockReturnValue({ sessionId: "other" });
  expect(payment.take(session)).toBeUndefined();
});
