import { expect, it } from "vitest";
import type { Session } from "../../session/session";
import { investment } from "./handover";
const session = (sessionId: string) =>
  ({ getSnapshot: () => ({ sessionId }) }) as unknown as Session;
it("passes an account only once to the same signed-in session", () => {
  const owner = session("one");
  investment.send(owner, "fund");
  expect(investment.take(owner)).toBe("fund");
  expect(investment.take(owner)).toBeUndefined();
  investment.send(owner, "fund");
  expect(investment.take(session("two"))).toBeUndefined();
  expect(investment.take(owner)).toBeUndefined();
  investment.send(owner, "fund");
  investment.drop();
  expect(investment.take(owner)).toBeUndefined();
});
