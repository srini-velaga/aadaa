import { expect, it } from "vitest";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { bankStatus, type BankView } from "./bank-status";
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
  accounts: [],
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
    expect(bankStatus({ ...bank, ...change })).toMatchObject({
      label,
      text: expect.stringMatching(text),
    });
  },
);

it("updates the bank's accounts and leaves newer changes to others alone", () => {
  const row = (id: string, name: string, more = {}) =>
    ({ id, name, archivedAt: null, ...more }) as ManualAccountRecord;
  const shown = [
    row("manual", "Renamed since"),
    row("linked", "Old", { readOnly: true }),
    row("archived", "Archived since", { readOnly: true, archivedAt: "now" }),
  ];
  const found = [
    row("manual", "Before"),
    row("linked", "New", { readOnly: true }),
    row("archived", "Before", { readOnly: true }),
    row("added", "Added", { readOnly: true }),
  ];
  expect(withBankAccounts(shown, found).map((r) => [r.id, r.name])).toEqual([
    ["added", "Added"],
    ["manual", "Renamed since"],
    ["linked", "New"],
    ["archived", "Archived since"],
  ]);
});
