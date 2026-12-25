import { expect, it } from "vitest";
import { EMPTY_TRANSACTION_FILTERS } from "../../components/transactions/transactions.filters";
import type { Session } from "../../session/session";
import { dropHandOver, handOver, takeOver } from "./handover";

const sessionOf = (sessionId: string | null) =>
  ({ getSnapshot: () => ({ sessionId }) }) as unknown as Session;
const filters = { ...EMPTY_TRANSACTION_FILTERS, categoryId: "dining" };

it("hands filters to the next page once", () => {
  handOver(sessionOf("a"), filters);
  expect(takeOver(sessionOf("a"))).toBe(filters);
  expect(takeOver(sessionOf("a"))).toBe(EMPTY_TRANSACTION_FILTERS);
});

it("forgets them when another page opens instead", () => {
  handOver(sessionOf("a"), filters);
  dropHandOver();
  expect(takeOver(sessionOf("a"))).toBe(EMPTY_TRANSACTION_FILTERS);
});

it("never hands them to another session", () => {
  handOver(sessionOf("a"), filters);
  expect(takeOver(sessionOf("b"))).toBe(EMPTY_TRANSACTION_FILTERS);
  expect(takeOver(sessionOf("a"))).toBe(EMPTY_TRANSACTION_FILTERS);
});
