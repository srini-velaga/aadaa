import { expect, it } from "vitest";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import {
  bankStatus,
  canShare,
  investmentsText,
  type BankView,
} from "./bank-status";
import { nameAmong } from "./copy-question";
import { withBankAccounts } from "./with-bank-accounts";

const bank: BankView = {
  id: "bank-1",
  institution_name: null,
  state: "active",
  action: null,
  last_update_failed: false,
  last_success_at: "2026-12-20T12:00:00Z",
  next_attempt_at: null,
  withdrawn_at: null,
  revocation: null,
  holdings: "not_shared",
  holdings_updated_at: null,
  accounts: [],
  possible_copies: [],
  answered_copies: [],
  updating: false,
};

it.each([
  [{}, "Connected", /Last updated Dec 20, 2026/],
  [{ updating: true }, "Update in progress", /Last updated/],
  [{ updating: true, last_success_at: null }, "First update in progress", /./],
  [{ last_update_failed: true }, "Last update failed", /tries again/],
  [{ state: "reauth_required" }, "Sign-in needed", /balances stay/],
  [{ state: "paused", last_success_at: null }, "Updates paused", /not been/],
  [{ state: "disconnecting" }, "Disconnecting", /no longer reads/],
  [
    { state: "disconnected", revocation: "confirmed" },
    "Disconnected",
    /has ended.*history/,
  ],
  [
    { state: "disconnected", revocation: "unconfirmed" },
    "Disconnected",
    /never confirmed.*Remove aadaa/,
  ],
  // The bank ended it, not the owner.
  [{ state: "disconnected" }, "Access ended", /connect the bank as new/],
] as [Partial<BankView>, string, RegExp][])(
  "describes %j",
  (change, label, text) => {
    expect(bankStatus({ ...bank, ...change }, null)).toMatchObject({
      label,
      text: expect.stringMatching(text),
    });
  },
);

it.each([
  [{}, true, /not shared/],
  [{ holdings: "unsupported" }, true, /found no investments/],
  [{ holdings: "waiting" }, false, /on the way.*next update/],
  [
    { holdings: "updated", holdings_updated_at: "2026-12-20T12:00:00Z" },
    false,
    /last updated Dec 20, 2026/,
  ],
  [
    { holdings: "failed", holdings_updated_at: "2026-12-20T12:00:00Z" },
    false,
    /tries again.*last updated Dec 20/,
  ],
  // A repair comes first.
  [{ state: "reauth_required" }, false, null],
  [{ state: "disconnecting" }, false, null],
] as [Partial<BankView>, boolean, RegExp | null][])(
  "offers investments and says how they are for %j",
  (change, offered, text) => {
    const now = { ...bank, ...change };
    expect(canShare(now, true)).toBe(offered);
    if (text) expect(investmentsText(now, true)).toMatch(text);
    else expect(investmentsText(now, true)).toBeNull();
  },
);

it("does not mention investments for a bank without such an account", () => {
  expect(canShare(bank, false)).toBe(false);
  expect(investmentsText(bank, false)).toBeNull();
});

it("updates the bank's accounts and leaves newer changes to others alone", () => {
  const row = (id: string, name: string, more = {}) =>
    ({ id, name, archivedAt: null, ...more }) as ManualAccountRecord;
  const shown = [
    row("manual", "Renamed since"),
    row("linked", "Old", { readOnly: true }),
    row("copy", "The same as another one after all", { readOnly: true }),
    row("archived", "Archived since", { readOnly: true, archivedAt: "now" }),
    row("same", "Is the bank's"),
    row("other", "Is not after all", { archivedAt: "before" }),
  ];
  const found = [
    row("manual", "Before"),
    row("linked", "New", { readOnly: true }),
    row("archived", "Before", { readOnly: true }),
    row("added", "Added", { readOnly: true }),
    row("same", "Is the bank's", { archivedAt: "now", continuedBy: "linked" }),
    row("other", "Is not after all"),
    row("elsewhere", "Typed in in another tab"),
  ];
  expect(
    withBankAccounts(shown, found).map((r) => [r.id, r.name, r.archivedAt]),
  ).toEqual([
    ["added", "Added", null],
    ["elsewhere", "Typed in in another tab", null],
    ["manual", "Renamed since", null],
    ["linked", "New", null],
    ["archived", "Archived since", "now"],
    // An answer about the bank's account archives a typed-in one, or opens it again.
    ["same", "Is the bank's", "now"],
    ["other", "Is not after all", null],
  ]);
  const same = withBankAccounts(shown, found).find((r) => r.id === "same");
  expect(same?.continuedBy).toBe("linked");
});

it("keeps the last known balance when only its history could not be read", () => {
  const row = (more: object) =>
    ({ id: "a", readOnly: true, archivedAt: null, ...more }) as never;
  const known = { currentBalance: { amount: "10.50" }, balanceHistory: [1] };
  const none = { currentBalance: null, balanceHistory: [] };
  const failed = { name: "New", ...none, historyFailed: true };
  expect(withBankAccounts([row(known)], [row(failed)])).toEqual([
    row({ ...failed, ...known }),
  ]);
  const emptied = row({ ...none, historyFailed: false });
  expect(withBankAccounts([row(known)], [emptied])).toEqual([emptied]);
});

it("tells accounts with one name apart by their digits, else by balance", () => {
  const row = (id: string, name: string, mask?: string) =>
    ({
      id,
      name,
      mask,
      accountType: "checking",
      currentBalance: { amount: "5", currency: "USD", asOfDate: "2026-01-01" },
    }) as unknown as ManualAccountRecord;
  const one = row("1", "Checking", "0001");
  const name = (...others: ManualAccountRecord[]) =>
    nameAmong(one, [one, ...others]);
  expect(name(row("2", "Savings", "0001"))).toBe("Checking");
  expect(name(row("2", "Checking", "0002"))).toBe("Checking (ends in 0001)");
  // Some banks give all accounts of a member the same digits.
  expect(name(row("2", "Checking", "0001"))).toBe(
    "Checking (last balance $5.00 as of Jan 1, 2026)",
  );
  expect(nameAmong(row("2", "Checking"), [one])).toBe(
    "Checking (last balance $5.00 as of Jan 1, 2026)",
  );
});
