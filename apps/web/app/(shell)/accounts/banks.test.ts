import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Session } from "../../session/session";
import { type Bank, isUpdating } from "./bank-state";
import { bankSource } from "./banks";
import type { PlaidResult } from "./plaid-link";

const LINK_TOKEN = "link-sandbox-1";
const signedIn: PlaidResult = {
  state: "finished",
  publicToken: "public-sandbox-1",
  institutionId: "ins_1",
  accounts: [{ name: "Everyday Checking", mask: "0001" }],
};
const bank: Bank = {
  id: "bank-1",
  institution_name: "Synthetic Harbor Bank",
  state: "active",
  action: null,
  last_update_failed: false,
  last_success_at: "2026-12-20T12:00:00Z",
  next_attempt_at: "2026-12-21T00:00:00Z",
  withdrawn_at: null,
  revocation: null,
  holdings: "not_shared",
  holdings_updated_at: null,
  accounts: [],
  possible_copies: [],
  answered_copies: [],
};
const ok = (data: unknown) => ({ data, response: new Response() });
const no = (status: number, error: object = {}) => ({
  error,
  response: new Response(null, { status }),
});
const started = ok({ consent_id: "consent-1", link_token: LINK_TOKEN });
const working = no(409, {
  detail: "This bank is still being linked.",
  connection_id: null,
  start_again: false,
});

const COPY = {
  id: "copy-1",
  name: "Checking",
  mask: "0001",
  kind: "checking" as const,
  currency: "USD",
  may_be: ["old"],
};

function source(sessionId = "first") {
  const snapshot = { sessionId };
  const api = {
    GET: vi.fn(async (): Promise<unknown> => ok([bank])),
    POST: vi.fn(async (): Promise<unknown> => ok(bank)),
    PUT: vi.fn(async (): Promise<unknown> => ok(bank)),
    DELETE: vi.fn(async (): Promise<unknown> => ok(bank)),
  };
  const check = vi.fn(async (): Promise<object> => ({ value: true }));
  const session = {
    getSnapshot: () => snapshot,
    call: (send: (...args: unknown[]) => unknown) => send(api, {}),
    authenticators: { check },
  } as unknown as Session;
  const plaid = vi.fn(async (): Promise<PlaidResult> => signedIn);
  const posts = () =>
    api.POST.mock.calls.map((call) => (call as unknown[])[0] as string);
  const body = (index: number) =>
    (api.POST.mock.calls[index] as unknown as [string, { body: object }])[1]
      .body;
  return {
    ...api,
    ...bankSource(session),
    snapshot,
    check,
    plaid,
    posts,
    body,
  };
}

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

it("stores the consent, opens Plaid and hands the sign-in over once", async () => {
  const s = source();
  s.POST.mockResolvedValueOnce(started);
  expect(await s.connect("v1", null, s.plaid)).toEqual({
    state: "connected",
    bank,
  });
  expect(s.plaid).toHaveBeenCalledWith(LINK_TOKEN);
  expect(s.posts()).toEqual(["/v1/connections/link-token", "/v1/connections"]);
  expect(s.body(0)).toEqual({ consent_version: "v1" });
  expect(s.body(1)).toEqual({
    consent_id: "consent-1",
    public_token: "public-sandbox-1",
    institution_id: "ins_1",
    accounts: [{ name: "Everyday Checking", mask: "0001" }],
    link_duplicate: false,
  });
});

it.each([
  [{ state: "closed", outside: false }, /closed.*nothing was connected/i],
  [{ state: "closed", outside: true }, /pop-ups.*Safari or Chrome/],
  [{ state: "failed", reason: "load" }, /could not open/],
  [{ state: "failed", reason: "outage" }, /later/],
  [{ state: "failed", reason: "expired" }, /expired/],
  [{ state: "failed", reason: "refused" }, /did not finish/],
  [{ ...signedIn, publicToken: null }, /did not finish/],
] as [PlaidResult, RegExp][])(
  "leaves a next step and stores nothing after %j",
  async (result, words) => {
    const s = source();
    s.POST.mockResolvedValueOnce(started);
    s.plaid.mockResolvedValueOnce(result);
    expect(await s.connect("v1", null, s.plaid)).toEqual({
      state: "stopped",
      message: expect.stringMatching(words),
    });
    expect(s.posts()).toEqual(["/v1/connections/link-token"]);
  },
);

it("never opens Plaid when the start fails, and asks to read changed terms", async () => {
  const s = source();
  s.POST.mockResolvedValueOnce(no(503));
  expect(await s.connect("v1", null, s.plaid)).toMatchObject({
    state: "stopped",
  });
  s.POST.mockResolvedValueOnce(no(422));
  expect(await s.connect("v1", null, s.plaid)).toEqual({ state: "terms" });
  expect(s.plaid).not.toHaveBeenCalled();
});

it("repeats the same request until it knows, so nothing is linked twice", async () => {
  const s = source();
  s.POST.mockResolvedValueOnce(started)
    .mockRejectedValueOnce(new Error("lost"))
    .mockResolvedValueOnce(no(503))
    .mockResolvedValueOnce(working);
  const connecting = s.connect("v1", null, s.plaid);
  await vi.runAllTimersAsync();
  expect(await connecting).toEqual({ state: "connected", bank });
  expect(s.posts()).toHaveLength(5);
  for (const index of [2, 3, 4]) expect(s.body(index)).toEqual(s.body(1));
  expect(s.plaid).toHaveBeenCalledTimes(1);
});

it("says that it does not know, and can ask again with the same sign-in", async () => {
  const s = source();
  s.POST.mockResolvedValue(working).mockResolvedValueOnce(started);
  const connecting = s.connect("v1", null, s.plaid);
  await vi.runAllTimersAsync();
  const result = await connecting;
  if (result.state !== "unsure") throw new Error(result.state);
  // It may turn up for this owner, also after the page was left, but not for ever.
  expect(s.mayTurnUp()).toBe(true);
  expect(source().mayTurnUp()).toBe(true);
  expect(source("second").mayTurnUp()).toBe(false);
  vi.advanceTimersByTime(5 * 60_000);
  expect(s.mayTurnUp()).toBe(false);
  s.POST.mockResolvedValue(ok(bank));
  expect(await s.finish(result.request)).toEqual({ state: "connected", bank });
  expect(s.mayTurnUp()).toBe(false);
  expect(s.body(s.posts().length - 1)).toEqual(s.body(1));
});

it.each([
  [no(422), /expired.*start again/i],
  [no(409, { start_again: true, connection_id: null }), /wait a few minutes/i],
  [no(404), /wait a few minutes/i],
])("asks for a new sign-in when this one is used up", async (reply, words) => {
  const s = source();
  s.POST.mockResolvedValueOnce(started).mockResolvedValueOnce(reply);
  expect(await s.connect("v1", null, s.plaid)).toEqual({
    state: "stopped",
    message: expect.stringMatching(words),
  });
});

it("links a possible duplicate only after a separate choice", async () => {
  const s = source();
  const duplicate = {
    detail: "Seems to be linked already.",
    connection_id: "bank-1",
    start_again: false,
  };
  s.POST.mockResolvedValueOnce(started).mockResolvedValueOnce(
    no(409, duplicate),
  );
  const result = await s.connect("v1", null, s.plaid);
  expect(result).toMatchObject({ state: "duplicate", existing: "bank-1" });
  expect(s.posts()).toHaveLength(2);
  if (result.state !== "duplicate" || !result.request) throw new Error();
  expect(await s.finish(result.request)).toMatchObject({ state: "connected" });
  expect(s.body(2)).toEqual({ ...s.body(1), link_duplicate: true });

  // Found only after the exchange: that sign-in is gone, so there is none to reuse.
  s.POST.mockResolvedValueOnce(started).mockResolvedValueOnce(
    no(409, { ...duplicate, start_again: true }),
  );
  expect(await s.connect("v1", null, s.plaid)).toEqual({
    state: "duplicate",
    existing: "bank-1",
    institution: "ins_1",
    detail: "Seems to be linked already.",
    request: null,
  });
  s.POST.mockResolvedValueOnce(started);
  await s.connect("v1", "ins_1", s.plaid);
  expect(s.body(s.posts().length - 1)).toMatchObject({ link_duplicate: true });

  // That choice was about one bank, so another one gets its own warning.
  s.POST.mockResolvedValueOnce(started);
  s.plaid.mockResolvedValueOnce({ ...signedIn, institutionId: "ins_2" });
  await s.connect("v1", "ins_1", s.plaid);
  expect(s.body(s.posts().length - 1)).toMatchObject({ link_duplicate: false });
});

it("never sends a sign-in under another session", async () => {
  const s = source();
  s.POST.mockResolvedValueOnce(started);
  s.plaid.mockImplementationOnce(async () => {
    s.snapshot.sessionId = "second";
    return signedIn;
  });
  await expect(s.connect("v1", null, s.plaid)).rejects.toMatchObject({
    name: "AbortError",
  });
  expect(s.posts()).toEqual(["/v1/connections/link-token"]);
});

it("resumes first, and opens the same connection's sign-in only if refused", async () => {
  const s = source();
  expect(await s.repair("bank-1", s.plaid)).toEqual({ state: "resumed", bank });
  expect(s.plaid).not.toHaveBeenCalled();

  s.POST.mockResolvedValueOnce(no(409)).mockResolvedValueOnce(
    ok({ link_token: LINK_TOKEN }),
  );
  expect(await s.repair("bank-1", s.plaid)).toEqual({ state: "resumed", bank });
  expect(s.posts().slice(1)).toEqual([
    "/v1/connections/{connection_id}/resume",
    "/v1/connections/{connection_id}/link-token",
    "/v1/connections/{connection_id}/resume",
  ]);
  expect(s.POST).toHaveBeenLastCalledWith(
    "/v1/connections/{connection_id}/resume",
    { params: { path: { connection_id: "bank-1" } } },
  );
});

it("explains a repair that stopped", async () => {
  const s = source();
  const stopped = (words: RegExp) => ({
    state: "stopped",
    message: expect.stringMatching(words),
  });
  s.POST.mockResolvedValueOnce(no(503));
  expect(await s.repair("b", s.plaid)).toEqual(stopped(/could not be reached/));
  s.POST.mockResolvedValueOnce(no(409)).mockResolvedValueOnce(no(409));
  expect(await s.repair("b", s.plaid)).toEqual({ state: "ended" });
  const opened = () =>
    s.POST.mockResolvedValueOnce(no(409)).mockResolvedValueOnce(
      ok({ link_token: LINK_TOKEN }),
    );
  opened();
  s.plaid.mockResolvedValueOnce({ state: "closed", outside: false });
  expect(await s.repair("b", s.plaid)).toEqual(stopped(/nothing changed/i));
  opened().mockResolvedValueOnce(no(409));
  expect(await s.repair("b", s.plaid)).toEqual(stopped(/still asks/));
  opened().mockResolvedValueOnce(no(409));
  s.GET.mockResolvedValueOnce(
    ok([{ ...bank, id: "b", state: "disconnected" }]),
  );
  expect(await s.repair("b", s.plaid)).toEqual({ state: "ended" });
  opened().mockRejectedValueOnce(new Error("lost"));
  expect(await s.repair("b", s.plaid)).toEqual({
    ...stopped(/signed in, but/),
    late: false,
  });
});

it("finds out what became of a repair whose answer was cut off", async () => {
  const s = source();
  const paused = { ...bank, state: "paused" };
  s.POST.mockImplementation(async () => {
    vi.setSystemTime(Date.now() + 10_000);
    return no(503);
  });
  s.GET.mockResolvedValueOnce(ok([paused])).mockResolvedValueOnce(ok([bank]));
  const worked = s.repair("bank-1", s.plaid);
  await vi.runAllTimersAsync();
  expect(await worked).toEqual({ state: "resumed", bank });
  expect(s.plaid).not.toHaveBeenCalled();
  s.GET.mockResolvedValue(ok([paused]));
  const failed = s.repair("bank-1", s.plaid);
  await vi.runAllTimersAsync();
  expect(await failed).toEqual({
    state: "stopped",
    late: true,
    message: expect.stringMatching(/may still work/),
  });
  expect(s.mayTurnUp()).toBe(true);
  expect(s.mayConnect()).toBe(false);
});

it("keeps looking for a sign-in while an earlier one gets its answer", async () => {
  const s = source();
  let answer: (value: unknown) => void = () => {};
  s.POST.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
  const request = {
    consent_id: "consent-1",
    public_token: "public-sandbox-1",
    institution_id: "ins_1",
    accounts: [{ name: null, mask: null }],
    link_duplicate: false,
  };
  const earlier = s.finish(request);
  s.POST.mockResolvedValue(no(503));
  const later = s.finish(request);
  await vi.runAllTimersAsync();
  expect((await later).state).toBe("unsure");
  answer(ok(bank));
  expect((await earlier).state).toBe("connected");
  expect(s.mayTurnUp()).toBe(true);
});

it("shares the investments of the same connection", async () => {
  const s = source();
  const shared = { ...bank, holdings: "waiting" };
  s.POST.mockResolvedValueOnce(started)
    .mockResolvedValueOnce(no(503))
    .mockResolvedValueOnce(ok(shared));
  const result = s.share("bank-1", "v1-investments", s.plaid);
  await vi.runAllTimersAsync();
  expect(await result).toEqual({ state: "shared", bank: shared });
  expect(s.plaid).toHaveBeenCalledWith(LINK_TOKEN);
  // The lost answer is asked for again with the same consent.
  const finish = "/v1/connections/{connection_id}/investments";
  expect(s.posts()).toEqual([`${finish}/link-token`, finish, finish]);
  expect(s.body(0)).toEqual({ consent_version: "v1-investments" });
  expect(s.body(1)).toEqual({ consent_id: "consent-1" });
  expect(s.body(2)).toEqual(s.body(1));
});

it("explains why investments were not shared", async () => {
  const s = source();
  const share = async () => {
    const result = s.share("bank-1", "v1", s.plaid);
    await vi.runAllTimersAsync();
    return result;
  };
  const stopped = (words: RegExp) => ({
    state: "stopped",
    message: expect.stringMatching(words),
  });
  s.POST.mockResolvedValueOnce(no(422));
  expect(await share()).toEqual({ state: "terms" });
  s.POST.mockResolvedValueOnce(no(503));
  expect(await share()).toEqual(stopped(/not available.*not affected/));
  s.POST.mockResolvedValueOnce(no(409));
  s.GET.mockResolvedValueOnce(ok([{ ...bank, state: "disconnected" }]));
  expect(await share()).toEqual({ state: "ended" });
  s.POST.mockResolvedValueOnce(started);
  s.plaid.mockResolvedValueOnce({ state: "closed", outside: false });
  expect(await share()).toEqual(stopped(/You closed.*not affected/));
  s.POST.mockResolvedValueOnce(started).mockResolvedValueOnce(no(409));
  expect(await share()).toEqual(stopped(/did not accept.*not affected/));
  // The first answer is repeated for a consent, whatever became of the bank since.
  const over = { ...bank, state: "disconnecting", holdings: "waiting" };
  s.POST.mockResolvedValueOnce(started).mockResolvedValueOnce(ok(over));
  expect(await share()).toEqual({ state: "ended", bank: over });
  s.POST.mockResolvedValueOnce(started).mockResolvedValue(no(503));
  expect(await share()).toEqual({ state: "unsure", consent: "consent-1" });
});

it.each([
  { state: "closed", outside: false },
  { state: "closed", outside: true },
  { state: "failed", reason: "load" },
  { state: "failed", reason: "outage" },
  { state: "failed", reason: "expired" },
  { state: "failed", reason: "refused" },
] as const)("sends no consent after Plaid reports %j", async (signIn) => {
  // Plaid may hand out holdings that nobody approved, so only this holds aadaa back.
  const s = source();
  s.POST.mockResolvedValueOnce(started);
  s.plaid.mockResolvedValueOnce(signIn);
  expect((await s.share("bank-1", "v1", s.plaid)).state).toBe("stopped");
  expect(s.posts()).toEqual([
    "/v1/connections/{connection_id}/investments/link-token",
  ]);
});

it("shares nothing for whoever signed in since", async () => {
  const s = source();
  s.POST.mockResolvedValueOnce(started);
  s.plaid.mockImplementationOnce(async () => {
    s.snapshot.sessionId = "second";
    return signedIn;
  });
  await expect(s.share("bank-1", "v1", s.plaid)).rejects.toThrow("Session");
  expect(s.posts()).toHaveLength(1);
});

it("sends an answer about a possible copy, then looks for the update", async () => {
  const s = source("answers");
  expect(s.mayTurnUp()).toBe(false);
  expect(await s.answerCopy("bank-1", COPY, "old")).toEqual({
    state: "answered",
    bank,
  });
  expect(s.POST).toHaveBeenCalledWith(
    "/v1/connections/{connection_id}/possible-copies/{copy_id}",
    {
      params: { path: { connection_id: "bank-1", copy_id: "copy-1" } },
      body: { same_as: "old" },
    },
  );
  expect(s.mayTurnUp()).toBe(true);
  s.POST.mockResolvedValueOnce(no(404));
  s.GET.mockResolvedValueOnce(ok([bank]));
  expect(await s.answerCopy("bank-1", COPY, null)).toEqual({
    state: "settled",
  });
  // The API finds no question either once the access is over.
  s.POST.mockResolvedValueOnce(no(404));
  s.GET.mockResolvedValueOnce(ok([{ ...bank, state: "disconnected" }]));
  expect(await s.answerCopy("bank-1", COPY, null)).toEqual({ state: "ended" });
  s.POST.mockResolvedValueOnce(no(422));
  expect(await s.answerCopy("bank-1", COPY, "old")).toEqual({
    state: "stopped",
    message: expect.stringMatching(/no longer one of the choices/),
  });
  expect(s.GET).toHaveBeenCalledTimes(2);
  expect(s.body(1)).toEqual({ same_as: null });
});

it("finds out what became of an answer that was lost", async () => {
  const s = source();
  const open = { ...bank, possible_copies: [{ id: "copy-1" }] };
  const says = (same_as: string | null) => ({
    ...bank,
    answered_copies: [{ id: "copy-1", same_as }],
  });
  const answer = (same_as: string | null, ...banks: unknown[]) => {
    s.POST.mockRejectedValueOnce(new Error("lost"));
    s.GET.mockResolvedValueOnce(ok(banks));
    return s.answerCopy("bank-1", COPY, same_as);
  };
  const settled = { state: "settled", bank };
  for (const one of [null, "old"])
    expect(await answer(one, says(one))).toEqual({
      state: "answered",
      bank: says(one),
    });
  // The bank no longer lists the account.
  expect(await answer("old", bank)).toEqual(settled);
  expect(await answer(null, bank)).toEqual(settled);
  // Another tab gave another answer, or the access is over.
  for (const other of [null, "other"])
    expect(await answer("old", says(other))).toEqual({
      state: "settled",
      bank: says(other),
    });
  const over = { ...bank, state: "disconnected" };
  expect(await answer("old", over)).toEqual({ state: "ended" });
  expect(await answer("old")).toEqual({ state: "ended" });
  const unclear = {
    state: "stopped",
    late: true,
    message: expect.stringMatching(/could not confirm.*answer again/),
  };
  expect(await answer("old", open)).toEqual(unclear);
  expect(s.mayTurnUp()).toBe(true);
  s.POST.mockResolvedValueOnce(no(503));
  s.GET.mockResolvedValueOnce(no(503));
  expect(await s.answerCopy("bank-1", COPY, null)).toEqual(unclear);
});

it("waits for an answer that was cut off and may still be saved", async () => {
  const s = source();
  const open = { ...bank, possible_copies: [{ id: "copy-1" }] };
  s.POST.mockImplementationOnce(async () => {
    vi.setSystemTime(Date.now() + 10_000);
    return no(503);
  });
  s.GET.mockResolvedValueOnce(ok([open])).mockResolvedValueOnce(ok([bank]));
  const answer = s.answerCopy("bank-1", COPY, "old");
  await vi.runAllTimersAsync();
  expect(await answer).toEqual({ state: "settled", bank });
  expect(s.POST).toHaveBeenCalledTimes(1);
});

it("changes an answer, also when the reply is lost", async () => {
  const s = source("changes");
  const says = (same_as: string | null, changing = true) => ({
    ...bank,
    answered_copies: [{ id: "copy-1", same_as, changing }],
  });
  const change = (same_as: string | null) =>
    s.changeAnswer("bank-1", COPY, same_as);
  s.PUT.mockResolvedValueOnce(ok(says("old")));
  expect(await change("old")).toEqual({
    state: "answered",
    bank: says("old"),
  });
  expect(s.PUT).toHaveBeenCalledWith(
    "/v1/connections/{connection_id}/possible-copies/{copy_id}",
    {
      params: { path: { connection_id: "bank-1", copy_id: "copy-1" } },
      body: { same_as: "old" },
    },
  );
  expect(s.POST).not.toHaveBeenCalled();
  s.PUT.mockResolvedValueOnce(no(404));
  expect(await change(null)).toEqual({ state: "settled" });

  const lost = (same_as: string | null, ...banks: unknown[]) => {
    s.PUT.mockRejectedValueOnce(new Error("lost"));
    s.GET.mockResolvedValueOnce(ok(banks));
    return change(same_as);
  };
  expect(await lost(null, says(null, false))).toEqual({
    state: "answered",
    bank: says(null, false),
  });
  // It was given before, and the worker failed to carry it out.
  const [answer] = says("old").answered_copies;
  const late = {
    ...bank,
    answered_copies: [{ ...answer, change_is_late: true }],
  };
  expect(await lost("old", late)).toMatchObject({ state: "stopped" });
  expect(await lost("old", bank)).toEqual({ state: "settled", bank });
  expect(await lost("old")).toEqual({ state: "ended" });
  expect(await lost("old", says(null, false))).toEqual({
    state: "stopped",
    late: true,
    message: expect.stringMatching(/could not confirm/),
  });
});

it("disconnects one bank with a new code", async () => {
  const s = source();
  const leaving = { ...bank, state: "disconnecting", withdrawn_at: "now" };
  s.POST.mockResolvedValueOnce(ok({ id: "confirmation-1" }));
  s.DELETE.mockResolvedValueOnce(ok(leaving));
  expect(await s.disconnect("bank-1", "135791")).toEqual({
    state: "disconnected",
    bank: leaving,
  });
  expect(s.body(0)).toEqual({ action: "disconnect", connection_id: "bank-1" });
  expect(s.check).toHaveBeenCalledWith("135791");
  expect(s.DELETE).toHaveBeenCalledWith("/v1/connections/{connection_id}", {
    params: {
      path: { connection_id: "bank-1" },
      query: { confirmation_id: "confirmation-1" },
    },
  });
});

it("tells a refused disconnect from an unknown one", async () => {
  const s = source();
  s.POST.mockResolvedValue(ok({ id: "confirmation-1" }));
  s.check.mockResolvedValueOnce({ problem: "That code did not match." });
  expect(await s.disconnect("bank-1", "000000")).toEqual({
    state: "refused",
    problem: "That code did not match.",
  });
  expect(s.DELETE).not.toHaveBeenCalled();
  s.DELETE.mockResolvedValueOnce(no(403));
  expect(await s.disconnect("bank-1", "135791")).toMatchObject({
    state: "refused",
  });

  // The answer is lost, so what the API says now decides.
  s.DELETE.mockRejectedValue(new Error("lost"));
  const leaving = { ...bank, state: "disconnecting", withdrawn_at: "now" };
  s.GET.mockResolvedValueOnce(ok([leaving]));
  expect(await s.disconnect("bank-1", "135791")).toEqual({
    state: "disconnected",
    bank: leaving,
  });
  expect(await s.disconnect("bank-1", "135791")).toEqual({
    state: "refused",
    late: false,
    problem: expect.stringMatching(/could not confirm.*still connected/i),
  });
  s.GET.mockResolvedValueOnce(no(503));
  expect(await s.disconnect("bank-1", "135791")).toEqual({
    state: "refused",
    late: false,
    problem: expect.stringMatching(/could not confirm.*may/i),
  });
});

it("waits for a disconnect that was cut off", async () => {
  const s = source("cut off");
  const leaving = { ...bank, state: "disconnecting", withdrawn_at: "now" };
  s.POST.mockResolvedValue(ok({ id: "confirmation-1" }));
  s.DELETE.mockImplementation(async () => {
    vi.setSystemTime(Date.now() + 10_000);
    return no(503);
  });
  s.GET.mockResolvedValueOnce(ok([bank])).mockResolvedValueOnce(ok([leaving]));
  const worked = s.disconnect("bank-1", "135791");
  await vi.runAllTimersAsync();
  expect(await worked).toEqual({ state: "disconnected", bank: leaving });
  expect(s.mayTurnUp()).toBe(false);
  const unknown = s.disconnect("bank-1", "135791");
  await vi.runAllTimersAsync();
  expect(await unknown).toEqual({
    state: "refused",
    late: true,
    problem: expect.stringMatching(/may still be disconnected/),
  });
  expect(s.mayTurnUp()).toBe(true);
});

it("knows when an update is on its way", () => {
  const now = Date.parse("2026-12-20T18:00:00Z");
  expect(isUpdating(bank, now)).toBe(false);
  expect(isUpdating({ ...bank, last_success_at: null }, now)).toBe(true);
  const due = { ...bank, next_attempt_at: "2026-12-20T18:00:20Z" };
  expect(isUpdating(due, now)).toBe(true);
  expect(isUpdating({ ...due, state: "disconnecting" }, now)).toBe(false);
  const failed = { ...bank, last_success_at: null, last_update_failed: true };
  expect(isUpdating(failed, now)).toBe(false);
});

const over = {
  detail: "Every free bank link is used",
  connection_id: null,
  start_again: false,
  limit_reached: true,
};

it("does not open Plaid once every bank link is used", async () => {
  const s = source();
  s.POST.mockResolvedValueOnce(no(409, over));
  expect(await s.connect("v1", null, s.plaid)).toEqual({ state: "limit" });
  expect(s.plaid).not.toHaveBeenCalled();
});

it("does not open Plaid after too many sign-ins without a link", async () => {
  const s = source();
  s.POST.mockResolvedValueOnce(no(409, { ...over, limit_reached: false }));
  expect(await s.connect("v1", null, s.plaid)).toEqual({
    state: "stopped",
    message: expect.stringContaining("Too many of your bank sign-ins"),
  });
  expect(s.plaid).not.toHaveBeenCalled();
});

it("says so if another sign-in took the last bank link meanwhile", async () => {
  const s = source();
  s.POST.mockResolvedValueOnce(started).mockResolvedValueOnce(
    no(409, { ...over, start_again: true }),
  );
  expect(await s.connect("v1", null, s.plaid)).toEqual({ state: "limit" });
  expect(s.posts()).toHaveLength(2);
});

it("reads how many bank links are used", async () => {
  const s = source();
  s.GET.mockResolvedValueOnce(ok({ used: 1, limit: 3 }));
  expect(await s.links()).toEqual({ used: 1, limit: 3 });
  s.GET.mockResolvedValueOnce(no(503));
  expect(await s.links()).toBeNull();
});
