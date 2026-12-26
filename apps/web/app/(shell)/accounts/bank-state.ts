import type { components } from "@finance/api-client";

// Apart from banks.ts, because pages of the demo use this too.
export type Bank = components["schemas"]["BankConnection"];
export type Copy = Bank["possible_copies"][number];
export type AnsweredCopy = Bank["answered_copies"][number];

// So that a clock which is a little off does not hide an update that is due.
const CLOCK_MS = 60_000;

/** The other questions that an answer settles, because each had only this account. */
export function settledBy(
  copies: readonly Copy[],
  answered: Copy,
  sameAs: string | undefined,
) {
  return copies.filter(
    ({ id, may_be }) =>
      sameAs !== undefined &&
      id !== answered.id &&
      may_be.length > 0 &&
      may_be.every((one) => one === sameAs),
  );
}

/** Whether it is never read again, so that the bank must be connected as new. */
export function isOver({ state }: Pick<Bank, "state">) {
  return state === "disconnecting" || state === "disconnected";
}

/** Whether the API plans to read this bank now, or never has. */
export function isUpdating(bank: Bank, now: number) {
  if (bank.state !== "active") return false;
  const due =
    bank.next_attempt_at !== null &&
    Date.parse(bank.next_attempt_at) <= now + CLOCK_MS;
  return due || (bank.last_success_at === null && !bank.last_update_failed);
}
