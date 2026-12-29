import { expect, it, vi } from "vitest";
import { newBill } from "../../../components/bills/draft";
import type { Session } from "../../../session/session";
import { billSource } from "./bills";

const schedule = {
  payments: ["a"],
  not_payments: [],
  rhythm: "monthly" as const,
  next_on: "2027-01-12",
  varies: true,
  amount: null,
  stopped_on: null,
  month_day: null,
};
function setup(status = 200, body: object = { data: { payments: [] } }) {
  const answer = vi.fn(async () => ({
    ...body,
    response: new Response(null, { status }),
  }));
  const snapshot = { sessionId: "first" };
  const session = {
    getSnapshot: () => snapshot,
    call: (send: (...args: unknown[]) => unknown) =>
      send({ POST: answer, PUT: answer, DELETE: answer }, { headers: {} }),
  } as unknown as Session;
  return { snapshot, answer, ...billSource(session) };
}

it("sends a draft with its gaps, and a schedule under its own ID", async () => {
  const { answer, preview, save, remove } = setup();
  expect(await preview(newBill("a"))).toMatchObject({ ok: true });
  expect(answer).toHaveBeenLastCalledWith("/v1/bill-schedules/preview", {
    headers: {},
    body: {
      schedule_id: null,
      payments: ["a"],
      not_payments: [],
      rhythm: null,
      next_on: null,
      varies: null,
      amount: null,
      month_day: null,
    },
  });
  const list = { payments: [] };
  expect(await save({ id: "one", schedule })).toEqual({ ok: true, list });
  expect(answer).toHaveBeenLastCalledWith("/v1/bill-schedules/{schedule_id}", {
    headers: {},
    params: { path: { schedule_id: "one" } },
    body: schedule,
  });
  expect(await remove("one")).toEqual({ ok: true, list });
});

it("says why something was refused, and never that an unknown save failed", async () => {
  const detail = "A payment belongs to another schedule";
  const refused = setup(409, { error: { detail } });
  const reason = expect.stringContaining("already belongs to another");
  expect(await refused.save({ id: "one", schedule })).toEqual({
    ok: false,
    error: reason,
  });
  expect(await refused.preview(newBill("a"))).toEqual({
    ok: false,
    refused: true,
    error: reason,
  });
  const lost = await setup(503, {}).save({ id: "one", schedule });
  expect(lost).toEqual({
    ok: false,
    error: expect.stringContaining("could not confirm"),
  });
});

it("sends nothing for the next person", async () => {
  const { snapshot, answer, save, remove } = setup();
  snapshot.sessionId = "second";
  expect((await save({ id: "one", schedule })).ok).toBe(false);
  expect((await remove("one")).ok).toBe(false);
  expect(answer).not.toHaveBeenCalled();
});
