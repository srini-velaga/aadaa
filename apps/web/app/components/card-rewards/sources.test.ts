import { it, expect, vi } from "vitest";
import { loadRewards } from "../../accounts";
import { quarter } from "../../(shell)/accounts/handover";
import { rewardsSource } from "../../(shell)/accounts/rewards";
import { privateSource } from "../../(shell)/overview/private";
import type { Session } from "../../session/session";
import { alert } from "../../preview/card-rewards/fixtures";
import { quarterLink, readQuarter, type Entry } from "./model";

const options = { headers: { Authorization: "Bearer synthetic" } };
const data = { account_id: "one" };
const ok = { data, response: new Response() };
const entry: Entry = {
  rate: "5",
  categories: ["gas"],
  starts_on: null,
  ends_on: "2027-03-31",
};
function setup() {
  const api = {
    GET: vi.fn().mockResolvedValue(ok),
    PUT: vi.fn().mockResolvedValue(ok),
    POST: vi.fn().mockResolvedValue(ok),
    DELETE: vi
      .fn()
      .mockResolvedValue({ response: new Response(null, { status: 204 }) }),
  };
  const snapshot = { sessionId: "first" };
  const session = {
    getSnapshot: () => snapshot,
    call: (send: (...args: unknown[]) => unknown) => send(api, options),
  } as unknown as Session;
  return { ...api, session, snapshot, ...rewardsSource(session) };
}
it("reads only the demo endpoint without a session", async () => {
  const fetch = vi
    .fn<(request: Request) => Promise<Response>>()
    .mockResolvedValue(Response.json({ cards: [] }));
  vi.stubGlobal("fetch", fetch);
  try {
    expect(await loadRewards()).toEqual({ cards: [] });
    const [[request]] = fetch.mock.calls;
    expect(new URL(request.url).pathname).toBe("/v1/demo/card-rewards");
    expect(request.method).toBe("GET");
    expect(request.cache).toBe("no-store");
  } finally {
    vi.unstubAllGlobals();
  }
});
it("loads rewards and products separately and reads again after deleting", async () => {
  const { GET, PUT, DELETE, load, products, pick, remove } = setup();
  await load();
  expect(GET).toHaveBeenCalledExactlyOnceWith("/v1/card-rewards", options);
  await products();
  expect(GET).toHaveBeenLastCalledWith("/v1/card-products", options);
  expect(await pick("one", "sky")).toBe(data);
  expect(PUT).toHaveBeenCalledWith("/v1/accounts/{account_id}/card", {
    ...options,
    params: { path: { account_id: "one" } },
    body: { card_id: "sky" },
  });
  await remove("one", "a");
  expect(DELETE).toHaveBeenCalledWith(
    "/v1/accounts/{account_id}/card/rates/{rate_id}",
    { ...options, params: { path: { account_id: "one", rate_id: "a" } } },
  );
  expect(GET).toHaveBeenLastCalledWith("/v1/card-rewards", options);
  expect(GET.mock.invocationCallOrder[2]).toBeGreaterThan(
    DELETE.mock.invocationCallOrder[0],
  );
});
it("reuses the ID for the same unconfirmed addition only", async () => {
  const { POST, add } = setup();
  POST.mockRejectedValueOnce(new Error()).mockResolvedValueOnce({
    response: new Response(null, { status: 503 }),
  });
  await expect(add("one", entry)).rejects.toThrow();
  const id = POST.mock.calls[0][1].body.request_id;
  expect(id).toBeTruthy();
  expect(POST).toHaveBeenCalledWith("/v1/accounts/{account_id}/card/rates", {
    ...options,
    params: { path: { account_id: "one" } },
    body: { ...entry, request_id: id },
  });
  expect(await add("one", { ...entry })).toBe("Could not be saved. Try again.");
  expect(POST.mock.calls[1]).toEqual(POST.mock.calls[0]);
  const changed = { ...entry, rate: "6" };
  expect(await add("one", changed)).toBe(data);
  await add("one", changed);
  expect(
    new Set(POST.mock.calls.map(([, options]) => options.body.request_id)).size,
  ).toBe(3);
});
it("keeps the API's limit and distinguishes a changed card", async () => {
  const { POST, PUT, add, pick } = setup();
  POST.mockResolvedValueOnce({
    response: new Response(null, { status: 422 }),
    error: { detail: [{ type: "limit_reached", msg: "At most 200" }] },
  });
  expect(await add("one", entry)).toBe("At most 200.");
  for (const status of [409, 404]) {
    PUT.mockResolvedValueOnce({ response: new Response(null, { status }) });
    expect(await pick("one", "sky")).toBe(
      "This card has changed. Reload the page.",
    );
  }
});
it("never sends a queued save from an earlier session", async () => {
  const {
    PUT,
    POST,
    GET,
    DELETE,
    snapshot,
    pick,
    add,
    remove,
    load,
    products,
  } = setup();
  const requests = [pick("one", "sky"), add("one", entry), remove("one", "a")];
  await Promise.resolve();
  expect(PUT).toHaveBeenCalledOnce();
  snapshot.sessionId = "other";
  await Promise.all([...requests, load(), products()]);
  for (const call of [POST, GET, DELETE]) expect(call).not.toHaveBeenCalled();
});
it("passes the private quarter once to the same session", () => {
  const { session, snapshot } = setup();
  const send = privateSource(session).openQuarter!;
  expect(quarterLink(alert, true)).toBe("/accounts");
  send(alert);
  expect(quarter.take(session)).toEqual(alert);
  expect(quarter.take(session)).toBeUndefined();
  send(alert);
  quarter.drop();
  expect(quarter.take(session)).toBeUndefined();
  send(alert);
  snapshot.sessionId = "other";
  expect(quarter.take(session)).toBeUndefined();
  send(alert);
  expect(quarter.take(session)).toBeUndefined();
});
it("checks the whole demo address before opening a form", () => {
  const card = "00000000-0000-0000-0000-000000000067";
  const href = quarterLink({ ...alert, account_id: card }, false);
  expect(href).toBe(
    "/accounts?card=" + card + "&rate=5&from=2027-01-01&until=2027-03-31",
  );
  const params = new URLSearchParams(href.split("?")[1]);
  expect(readQuarter(params)).toEqual({
    account_id: card,
    rate: "5",
    starts_on: "2027-01-01",
    ends_on: "2027-03-31",
  });
  for (const [key, value] of [
    ["card", "abc"],
    ["rate", "0"],
    ["rate", "5e2"],
    ["from", "2027-02-29"],
    ["until", "2026-12-31"],
    ["until", ""],
  ]) {
    const invalid = new URLSearchParams(params);
    invalid.set(key, value);
    expect(readQuarter(invalid)).toBeUndefined();
  }
});
