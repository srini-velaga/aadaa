import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { openPlaid as OpenPlaid } from "./plaid-link";

type Options = {
  token: string;
  onSuccess: (token: string | null, metadata: object) => void;
  onExit: (error: object | null, metadata: object) => void;
};

let openPlaid: typeof OpenPlaid;
let options: Options;
const handler = { open: vi.fn(), destroy: vi.fn() };
const scripts: { src: string; onload: () => void; onerror: () => void }[] = [];

beforeEach(async () => {
  vi.resetModules();
  vi.clearAllMocks();
  scripts.length = 0;
  vi.stubGlobal("window", {
    Plaid: {
      create: (given: Options) => {
        options = given;
        return handler;
      },
    },
  });
  vi.stubGlobal("document", {
    createElement: () => ({}),
    head: {
      append: (script: (typeof scripts)[number]) => scripts.push(script),
    },
  });
  ({ openPlaid } = await import("./plaid-link"));
});
afterEach(() => vi.unstubAllGlobals());

function start(stop = new AbortController()) {
  const result = openPlaid("link-sandbox-1", stop.signal);
  return { result, stop };
}

async function opened() {
  const started = start();
  scripts.at(-1)?.onload();
  await vi.waitFor(() => expect(handler.open).toHaveBeenCalled());
  return started;
}

it("hands over only what the API needs, and removes the window", async () => {
  const { result } = await opened();
  expect(options.token).toBe("link-sandbox-1");
  options.onSuccess("public-sandbox-1", {
    institution: { institution_id: "ins_1", name: "Synthetic Bank" },
    accounts: [{ id: "a", name: "Checking", mask: "0001", type: "depository" }],
  });
  expect(await result).toEqual({
    state: "finished",
    publicToken: "public-sandbox-1",
    institutionId: "ins_1",
    accounts: [{ name: "Checking", mask: "0001" }],
  });
  expect(handler.destroy).toHaveBeenCalledTimes(1);
});

it("gives up on a script that never arrives", async () => {
  vi.useFakeTimers();
  const { result } = start();
  await vi.advanceTimersByTimeAsync(20_000);
  expect(await result).toEqual({ state: "failed", reason: "load" });
  vi.useRealTimers();
});

it("sends null for what the bank left blank", async () => {
  const { result } = await opened();
  options.onSuccess("public-sandbox-1", {
    institution: null,
    accounts: [{ name: " ", mask: "" }],
  });
  expect(await result).toMatchObject({
    institutionId: null,
    accounts: [{ name: null, mask: null }],
  });
});

it.each([
  [null, "requires_credentials", { state: "closed", outside: false }],
  [null, "requires_oauth", { state: "closed", outside: true }],
  [["INVALID_INPUT", "INVALID_LINK_TOKEN"], "", "expired"],
  [["INSTITUTION_ERROR", "INSTITUTION_DOWN"], "", "outage"],
  [["ITEM_ERROR", "INVALID_CREDENTIALS"], "", "refused"],
] as const)("explains an exit: %j %s", async (error, status, expected) => {
  const { result } = await opened();
  options.onExit(error && { error_type: error[0], error_code: error[1] }, {
    status,
  });
  expect(await result).toEqual(
    typeof expected === "string"
      ? { state: "failed", reason: expected }
      : expected,
  );
});

it("loads Plaid's script again after it failed, but only once when it worked", async () => {
  const { result } = start();
  scripts[0].onerror();
  expect(await result).toEqual({ state: "failed", reason: "load" });
  await opened();
  expect(scripts).toHaveLength(2);
  void start();
  expect(scripts).toHaveLength(2);
});

it("can be stopped before and after the window opens", async () => {
  const early = start();
  early.stop.abort();
  // Without waiting for a script that may never arrive.
  expect(await early.result).toEqual({ state: "closed", outside: false });
  scripts[0].onload();
  await Promise.resolve();
  expect(handler.open).not.toHaveBeenCalled();
  const late = await opened();
  late.stop.abort();
  expect(await late.result).toEqual({ state: "closed", outside: false });
  expect(handler.destroy).toHaveBeenCalledTimes(1);
});
