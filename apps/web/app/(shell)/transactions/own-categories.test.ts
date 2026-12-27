import { expect, it, vi } from "vitest";
import type { Session } from "../../session/session";
import { ownCategorySource, withNames } from "./own-categories";

const pets = { id: "p", name: "Pets", counts_as: "spending" };

function source(response: Response, data?: unknown, error?: unknown) {
  const send = vi.fn(async () => ({ data, error, response }));
  const session = {
    call: (request: (...args: unknown[]) => unknown) =>
      request({ GET: send, POST: send }, {}),
  } as unknown as Session;
  return { send, ...ownCategorySource(session) };
}

it("adds a category", async () => {
  const { add, send } = source(new Response(null, { status: 201 }), pets);
  expect(await add({ name: "Pets", countsAs: "spending" })).toEqual({
    ok: true,
    added: pets,
  });
  expect(send).toHaveBeenCalledWith("/v1/categories", {
    body: { name: "Pets", counts_as: "spending" },
  });
});

it("says why a category was not added", async () => {
  const input = { name: "Pets", countsAs: "income" } as const;
  for (const [status, type, text] of [
    [422, "name_taken", "already a category"],
    [422, "limit_reached", "You can have 100."],
    [503, "", "not added"],
  ] as const) {
    const error = { detail: [{ type, msg: "You can have 100", loc: [] }] };
    const { add } = source(new Response(null, { status }), undefined, error);
    expect(await add(input)).toMatchObject({
      ok: false,
      error: expect.stringContaining(text),
    });
  }
  const offline = {
    call: () => Promise.reject(new Error("offline")),
  } as unknown as Session;
  expect(await ownCategorySource(offline).add(input)).toMatchObject({
    ok: false,
    error: expect.stringContaining("could not confirm"),
  });
});

it("holds figures back until their categories have names", async () => {
  let arrive = () => {};
  const names = new Promise<void>((resolve) => (arrive = resolve));
  const shown = vi.fn();
  const figures = withNames(Promise.resolve(1), names).then(shown);
  await Promise.resolve();
  expect(shown).not.toHaveBeenCalled();
  arrive();
  await figures;
  expect(shown).toHaveBeenCalledWith(1);
});
