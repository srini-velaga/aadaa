import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { addPasskey, listPasskeys, removePasskey, wasAsked } from "./passkeys";
import type { Session } from "./session";

const KEPT = { id: "one", name: "Phone", addedAt: "2026-12-26T00:00:00Z" };
const steps: string[] = [];
let answer: () => { response: { status: number }; data?: unknown };
const session = {
  passkeys: {
    list: vi.fn(),
    create: vi.fn(),
    remove: vi.fn(async (id: string) => {
      steps.push(`remove ${id} at Supabase`);
      return { value: true as const };
    }),
  },
  authenticators: { check: vi.fn() },
  hasJustSetUp: vi.fn(),
  call: async (send: (api: object, options: object) => Promise<unknown>) => {
    const request = (method: string) => async (path: string) => {
      steps.push(`${method} ${path}`);
      return answer();
    };
    return send(
      { GET: request("GET"), POST: request("POST"), DELETE: request("DELETE") },
      {},
    );
  },
};
const mine = session as unknown as Session;

beforeEach(() => {
  steps.length = 0;
  session.passkeys.list.mockResolvedValue({
    value: [KEPT, { ...KEPT, id: "two" }],
  });
  session.passkeys.create.mockResolvedValue({ value: "new" });
  session.hasJustSetUp.mockReturnValue(false);
  session.authenticators.check.mockResolvedValue({ value: true });
  const items = new Map<string, string>();
  vi.stubGlobal("window", {
    localStorage: {
      getItem: (key: string) => items.get(key) ?? null,
      setItem: (key: string, value: string) => void items.set(key, value),
    },
  });
});
afterEach(() => vi.unstubAllGlobals());

it("lists which passkeys can sign in", async () => {
  answer = () => ({ response: { status: 200 }, data: [{ id: "two" }] });
  const { value } = await listPasskeys(mine);
  expect(value?.map(({ id, allowed }) => [id, allowed])).toEqual([
    ["one", false],
    ["two", true],
  ]);
  answer = () => ({ response: { status: 503 } });
  expect((await listPasskeys(mine)).problem).toBeDefined();
});

it("asks our API nothing during a first setup", async () => {
  // Before they have access, its refusal would end their first sign-in.
  session.passkeys.list.mockResolvedValue({ value: [] });
  session.hasJustSetUp.mockReturnValue(true);
  expect(await listPasskeys(mine)).toEqual({ value: [] });
  expect(steps).toEqual([]);
});

it("hears that a session is over once its passkey is removed", async () => {
  session.passkeys.list.mockResolvedValue({ value: [] });
  answer = () => ({ response: { status: 200 }, data: [] });
  expect(await listPasskeys(mine)).toEqual({ value: [] });
  expect(steps).toEqual(["GET /v1/me/passkeys"]);
});

it("lets a new passkey in", async () => {
  answer = () => ({ response: { status: 204 } });
  expect(await addPasskey(mine, "code")).toEqual({ value: true });
  expect(steps).toEqual(["POST /v1/me/passkeys"]);
  expect(wasAsked()).toBe(true);
});

it("needs no new code when the device made none", async () => {
  session.passkeys.create.mockResolvedValue({
    problem: "No passkey was made.",
  });
  const result = await addPasskey(mine, "code");
  expect(result).toEqual({ problem: "No passkey was made." });
  expect(steps).toEqual([]);
});

it.each([403, 503])(
  "removes a new passkey again when our API answers %i",
  async (status) => {
    answer = () => ({ response: { status } });
    const result = await addPasskey(mine, "code");
    expect(result.needsCode).toBe(true);
    expect(result.problem).toBeDefined();
    expect(steps).toEqual(["POST /v1/me/passkeys", "remove new at Supabase"]);
    expect(wasAsked()).toBe(false);
  },
);

it("ends what a passkey opened before it removes it", async () => {
  for (const status of [204, 404]) {
    steps.length = 0;
    answer = () => ({ response: { status } });
    expect(await removePasskey(mine, "one", "123456")).toEqual({ value: true });
    expect(steps).toEqual([
      "DELETE /v1/me/passkeys/{passkey_id}",
      "remove one at Supabase",
    ]);
  }
});

it("removes nothing without a right code or an answer from our API", async () => {
  answer = () => ({ response: { status: 503 } });
  expect((await removePasskey(mine, "one", "1")).problem).toBeDefined();
  expect(steps).toEqual(["DELETE /v1/me/passkeys/{passkey_id}"]);
  steps.length = 0;
  session.authenticators.check.mockResolvedValue({ problem: "Wrong code." });
  expect(await removePasskey(mine, "one", "1")).toEqual({
    problem: "Wrong code.",
  });
  expect(steps).toEqual([]);
});
