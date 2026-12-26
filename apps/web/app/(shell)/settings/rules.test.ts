import { expect, it, vi } from "vitest";
import type { Session } from "../../session/session";
import { ruleSource } from "./rules";

const rule = {
  id: "r",
  merchant: "Synthetic cafe",
  category: "dining",
  transactions: 4,
};

function source(response: Response, data?: unknown) {
  const send = vi.fn(async () => ({ data, response }));
  const api = { GET: send, PUT: send, DELETE: send };
  const session = {
    call: (request: (...args: unknown[]) => unknown) => request(api, {}),
  } as unknown as Session;
  return { send, ...ruleSource(session) };
}

it("tells a failed list from an empty one", async () => {
  expect(await source(new Response(), []).list()).toEqual([]);
  expect(await source(new Response(null, { status: 503 })).list()).toBeNull();
});

it("changes only what the person saw", async () => {
  const { send, change, remove } = source(new Response());
  expect(await change(rule, "travel")).toEqual({ ok: true });
  expect(send).toHaveBeenLastCalledWith("/v1/category-rules/{rule_id}", {
    params: { path: { rule_id: "r" } },
    body: { category: "travel", agreed_changes: 4 },
  });
  expect(await remove(rule)).toEqual({ ok: true });
  expect(send).toHaveBeenLastCalledWith("/v1/category-rules/{rule_id}", {
    params: { path: { rule_id: "r" }, query: { agreed_changes: 4 } },
  });
});

it("explains what was not saved", async () => {
  for (const [status, text] of [
    [404, "removed"],
    [409, "new number"],
    [503, "not saved"],
  ] as const)
    expect(
      await source(new Response(null, { status })).change(rule, "travel"),
    ).toMatchObject({ ok: false, error: expect.stringContaining(text) });
  for (const [status, text] of [
    [409, "new number"],
    [503, "not removed"],
  ] as const)
    expect(
      await source(new Response(null, { status })).remove(rule),
    ).toMatchObject({ ok: false, error: expect.stringContaining(text) });
  const session = {
    call: () => Promise.reject(new Error("offline")),
  } as unknown as Session;
  for (const work of [
    ruleSource(session).change(rule, "travel"),
    ruleSource(session).remove(rule),
  ])
    expect(await work).toMatchObject({
      ok: false,
      error: expect.stringContaining("could not confirm"),
    });
});
