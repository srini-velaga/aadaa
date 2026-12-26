import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Session } from "./session";
import { describeError, watchErrors } from "./watch-errors";

const ORIGIN = "https://web.example.test";
const CHUNK = "0hc5zsreujg2c.js";
const at = (place: string, name = "s") =>
  `    at ${name} (${ORIGIN}/_next/static/chunks/${place})`;

/** Everything here must stay in the browser. */
const PRIVATE =
  /coffee|4\.50|1,234|alex|mercer|example|search|https?:|checking/i;

function thrown(stack: string, error: Error = new TypeError("Coffee 4.50")) {
  error.stack = stack;
  return error;
}

it("sends the page, the type and the place, but never the text", () => {
  const error = thrown(
    [
      "TypeError: Coffee 4.50 for alex.mercer@example.test",
      `  in Checking at ${ORIGIN}/transactions?search=coffee`,
      at(`${CHUNK}:1:2345`, "coffee"),
      at(`${CHUNK}?dpl=dpl_1234:1:99`),
      `    at ${ORIGIN}/_next/static/chunks/${CHUNK}:2:7`,
      "    at https://cdn.example.test/coffee.js:1:1",
      `    at ${ORIGIN}/transactions?search=coffee:1:1`,
    ].join("\n"),
    new TypeError("Coffee 4.50 for alex.mercer@example.test"),
  );
  const report = describeError(error, "/transactions", ORIGIN);
  expect(report).toEqual({
    page: "transactions",
    type: "TypeError",
    places: [`${CHUNK}:1:2345`, `${CHUNK}:1:99`, `${CHUNK}:2:7`],
  });
  expect(JSON.stringify(report)).not.toMatch(PRIVATE);
});

it("reads the stack of Safari and Firefox", () => {
  const error = thrown(
    `coffee@${ORIGIN}/_next/static/chunks/${CHUNK}:1:5\n@${ORIGIN}/_next/static/chunks/${CHUNK}:1:6`,
  );
  expect(describeError(error, "/", ORIGIN).places).toEqual([
    `${CHUNK}:1:5`,
    `${CHUNK}:1:6`,
  ]);
});

it("finds our code in the folder that Vercel serves it from", () => {
  const place = `${ORIGIN}/_next/static/immutable/chunks/${CHUNK}:1:5`;
  const error = thrown(`TypeError: Coffee 4.50\n    at s (${place})`);
  expect(describeError(error, "/", ORIGIN).places).toEqual([`${CHUNK}:1:5`]);
});

it.each(["1", "s", "https", "", "0hc5"])(
  "keeps the place when the text is only %j",
  (text) => {
    for (const start of [`Error: ${text}\n`, ""]) {
      const error = thrown(`${start}${at(`${CHUNK}:1:1`)}`, Error(text));
      const { places } = describeError(error, "/", ORIGIN);
      expect(places).toEqual([`${CHUNK}:1:1`]);
    }
  },
);

it("counts the part that loads our code", () => {
  const error = thrown(at(`turbopack-${CHUNK}:1:5`));
  expect(describeError(error, "/", ORIGIN).places).toEqual([
    `turbopack-${CHUNK}:1:5`,
  ]);
});

it("does not take a place from the error's own text", () => {
  const text = `Coffee\n${at("coffee-alex-m.js:4:50")}`;
  const error = thrown(`Error: ${text}\n${at(`${CHUNK}:1:1`)}`, Error(text));
  expect(describeError(error, "/", ORIGIN).places).toEqual([`${CHUNK}:1:1`]);
});

it.each([
  ["/overview", "overview"],
  ["/transactions/import", "import"],
  ["/transactions/import/", "import"],
  ["/coffee/4.50", "other"],
  ["/constructor", "other"],
])("names the page of %s", (address, page) => {
  expect(describeError(new Error(), address, ORIGIN).page).toBe(page);
});

it("names only errors that it knows, and survives anything thrown", () => {
  const named = new Error("4.50");
  named.name = "Coffee 4.50";
  const hostile = new Proxy(new Error(), {
    get() {
      throw new Error("Coffee");
    },
  });
  for (const value of [
    named,
    hostile,
    "Coffee 4.50",
    { name: "alex", stack: 4.5 },
    null,
    undefined,
  ])
    expect(describeError(value, "/accounts", ORIGIN)).toEqual({
      page: "accounts",
      type: "other",
      places: [],
    });
});

let handlers: Record<string, (event: object) => void>;

beforeEach(() => {
  handlers = {};
  vi.stubGlobal("window", {
    addEventListener: (name: string, handler: (event: object) => void) => {
      handlers[name] = handler;
    },
    location: { origin: ORIGIN, pathname: "/accounts" },
  });
});

afterEach(() => vi.unstubAllGlobals());

const known = (sessionId: string | null) => ({
  flow: { step: sessionId ? "authenticated" : "signed_out" } as object | null,
  sessionId,
});

function watched(sessionId: string | null = "session-1", loading = false) {
  const sent: unknown[] = [];
  const POST = vi.fn(async (_: string, options: { body: unknown }) => {
    sent.push(options.body);
    return { response: new Response(null, { status: 204 }) };
  });
  const call = vi.fn((send: (api: object, options: object) => unknown) =>
    send({ POST }, {}),
  );
  let snapshot = known(sessionId);
  let changed = () => {};
  const session = {
    getSnapshot: () => snapshot,
    subscribe: (listener: () => void) => (changed = listener),
    call,
  };
  const become = (next: typeof snapshot) => {
    snapshot = next;
    changed();
  };
  if (loading) snapshot = { flow: null, sessionId: null };
  const report = watchErrors(session as unknown as Session);
  return { report, sent, call, become };
}

const ours = (column: number) =>
  thrown(`TypeError: Coffee 4.50\n${at(`${CHUNK}:1:${column}`)}`);

it("reports what nothing caught, once for each error and five at most", () => {
  const { sent } = watched();
  handlers.error({ error: ours(1) });
  handlers.error({ error: ours(1) });
  handlers.unhandledrejection({ reason: ours(2) });
  expect(sent).toHaveLength(2);
  for (let column = 3; column < 1000; column += 1)
    handlers.error({ error: ours(column) });
  expect(sent).toHaveLength(5);
});

it("leaves out errors of extensions and of other sites", () => {
  const { report, sent } = watched();
  const foreign = thrown(
    "TypeError: x\n    at chrome-extension://abc/content.js:1:1",
  );
  handlers.error({ error: foreign });
  handlers.error({ error: null });
  handlers.unhandledrejection({ reason: "Coffee" });
  expect(sent).toEqual([]);
  // The person saw this one instead of the page, wherever it came from.
  report(foreign);
  expect(sent).toEqual([{ page: "accounts", type: "TypeError", places: [] }]);
});

it("names the page that an error happened on, also when told late", () => {
  const { report, sent } = watched();
  report(ours(1), "/transactions");
  report(ours(1));
  expect(sent).toMatchObject([{ page: "transactions" }, { page: "accounts" }]);
});

it("waits until it is known whether someone is signed in", () => {
  const { report, sent, become } = watched(null, true);
  report(ours(1));
  handlers.error({ error: ours(2) });
  expect(sent).toEqual([]);
  become(known("session-1"));
  expect(sent).toHaveLength(2);
  become(known("session-1"));
  expect(sent).toHaveLength(2);

  const other = watched(null, true);
  other.report(ours(1));
  other.become(known(null));
  // Whoever signs in later was not there when it happened.
  other.become(known("session-2"));
  expect(other.sent).toEqual([]);
});

it("sends nothing without a session, and hides its own trouble", async () => {
  const none = watched(null);
  none.report(ours(1));
  expect(none.call).not.toHaveBeenCalled();
  const { report, call } = watched();
  call.mockReturnValue(Promise.reject(new Error("Not signed in")));
  report(ours(1));
  await Promise.resolve();
  expect(call).toHaveBeenCalledOnce();
});
