import { expect, it, vi } from "vitest";
import type { Session } from "../../session/session";
import { ownCategoryUse } from "./own-categories";

const pets = {
  id: "p",
  name: "Pets",
  counts_as: "spending",
  transactions: 4,
  rules: 1,
} as const;
const renamed = { name: "Animals", countsAs: "income" } as const;

function source(response: Response, error?: unknown) {
  const send = vi.fn(async () => ({ error, response }));
  const session = {
    call: (request: (...args: unknown[]) => unknown) =>
      request({ PUT: send, DELETE: send }, {}),
  } as unknown as Session;
  return { send, ...ownCategoryUse(session) };
}

it("changes only what the person saw", async () => {
  const { send, change, remove } = source(new Response());
  expect(await change(pets, renamed)).toEqual({ ok: true });
  expect(send).toHaveBeenLastCalledWith("/v1/categories/{category_id}", {
    params: { path: { category_id: "p" } },
    body: { name: "Animals", counts_as: "income", agreed_changes: 4 },
  });
  expect(await remove(pets)).toEqual({ ok: true });
  expect(send).toHaveBeenLastCalledWith("/v1/categories/{category_id}", {
    params: { path: { category_id: "p" }, query: { agreed_changes: 4 } },
  });
});

it("explains what was not saved", async () => {
  const taken = { detail: [{ type: "name_taken", msg: "", loc: [] }] };
  for (const [status, text, error] of [
    [404, "removed"],
    [409, "new number"],
    [422, "already a category", taken],
    [503, "not saved"],
  ] as const)
    expect(
      await source(new Response(null, { status }), error).change(pets, renamed),
    ).toMatchObject({ ok: false, error: expect.stringContaining(text) });
  for (const [status, text] of [
    [409, "new number"],
    [503, "not removed"],
  ] as const)
    expect(
      await source(new Response(null, { status })).remove(pets),
    ).toMatchObject({ ok: false, error: expect.stringContaining(text) });
  const offline = ownCategoryUse({
    call: () => Promise.reject(new Error("offline")),
  } as unknown as Session);
  for (const work of [offline.change(pets, renamed), offline.remove(pets)])
    expect(await work).toMatchObject({
      ok: false,
      error: expect.stringContaining("could not confirm"),
    });
});
