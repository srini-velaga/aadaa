import { expect, it } from "vitest";
import type { Session } from "../../session/session";
import { handOverBank, takeBank, dropBank } from "./handover";
const session = (sessionId: string) =>
  ({ getSnapshot: () => ({ sessionId }) }) as unknown as Session;
it("passes a bank only once to the same signed-in session", () => {
  const owner = session("one");
  handOverBank(owner, "bank");
  expect(takeBank(owner)).toBe("bank");
  expect(takeBank(owner)).toBeUndefined();
  handOverBank(owner, "bank");
  expect(takeBank(session("two"))).toBeUndefined();
  expect(takeBank(owner)).toBeUndefined();
  handOverBank(owner, "bank");
  dropBank();
  expect(takeBank(owner)).toBeUndefined();
});
