import { expect, it, vi } from "vitest";
import type { Session } from "../../session/session";
import { listRequests, UNCONFIRMED } from "./answers";

type Answer = { data?: number[]; error?: unknown; response: Response };

function requests(answer: () => Promise<Answer>) {
  const snapshot = { sessionId: "first" };
  const session = {
    getSnapshot: () => snapshot,
    call: vi.fn(answer),
  } as unknown as Session;
  const source = listRequests<number[]>(session, {
    missing: "It is gone.",
    reasons: { "Too many": "Remove one first." },
  });
  return { snapshot, session, ...source };
}
const call = vi.fn();
const refused = (status: number, detail?: string) => async () => ({
  error: { detail },
  response: new Response(null, { status }),
});

it("tells an older server from one that did not answer", async () => {
  expect(
    await requests(async () => ({ data: [1], response: new Response() })).load(
      call,
    ),
  ).toEqual([1]);
  expect(await requests(refused(404)).load(call)).toBe("none");
  expect(await requests(refused(503)).load(call)).toBeNull();
  expect(
    await requests(() => Promise.reject(new Error("offline"))).load(call),
  ).toBeNull();
});

it("says why a change was refused, and when nobody knows", async () => {
  const error = async (answer: () => Promise<Answer>) => {
    const result = await requests(answer).change(call);
    return result.ok ? null : result.error;
  };
  expect(await error(refused(409, "Too many"))).toBe("Remove one first.");
  expect(await error(refused(409, "Something new"))).toContain("not saved");
  expect(await error(refused(404))).toBe("It is gone.");
  expect(await error(refused(500))).toBe(UNCONFIRMED);
  expect(await error(() => Promise.reject(new Error("offline")))).toBe(
    UNCONFIRMED,
  );
});

it("sends nothing for someone who signed out", async () => {
  const { snapshot, session, load, change } = requests(refused(500));
  snapshot.sessionId = "second";
  expect(await load(call)).toBeNull();
  expect(await change(call)).toEqual({ ok: false, error: UNCONFIRMED });
  expect(session.call).not.toHaveBeenCalled();
});
