"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ManualAccountItem } from "../../components/manual-accounts/manual-account-item";
import {
  AccountLists,
  useArchiving,
} from "../../components/manual-accounts/manual-accounts-workspace";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { Retry } from "../../components/report";
import { Rewards } from "../../components/card-rewards/rewards";
import { rewardsSource } from "./rewards";
import { takeBank, quarter } from "./handover";
import type { Session } from "../../session/session";
import { privateSource as reportSource } from "../overview/private";
import { BankConnections, shownBanks, useBanks } from "./bank-connections";
import { isOver } from "./bank-state";
import { bankSource } from "./banks";
import { privateSource } from "./private";
import { SignedInTotals, useTotals } from "./signed-in-totals";
import { waitingForBank, withBankAccounts } from "./with-bank-accounts";

export default function SignedInAccounts({ session }: { session: Session }) {
  const [accounts, setAccounts] = useState<ManualAccountRecord[] | null>();
  const [source] = useState(() =>
    privateSource(session, (change) =>
      setAccounts((rows) => rows && change(rows)),
    ),
  );
  const [rewards] = useState(() => rewardsSource(session));
  const takeQuarter = useCallback(() => quarter.take(session), [session]);
  const cards =
    accounts
      ?.filter((a) => a.accountType === "credit_card" && !a.archivedAt)
      .map((a) => a.id)
      .sort()
      .join(",") ?? "";
  const [bank] = useState(() => bankSource(session));
  const [outdated, setOutdated] = useState(false);
  const [attempt, setAttempt] = useState(0);
  // Reads can overlap. One that began before the last one shown is out of date.
  const reads = useRef({ begun: 0, shown: 0, failed: 0 });
  const readAccounts = useCallback(async () => {
    const mine = ++reads.current.begun;
    const rows = await source.loadAccounts().catch(() => null);
    if (mine < reads.current.shown) return null;
    reads.current[rows ? "shown" : "failed"] = mine;
    setOutdated(reads.current.failed > reads.current.shown);
    return { rows };
  }, [source]);
  useEffect(() => {
    let current = true;
    void readAccounts().then((read) => {
      if (current && read) setAccounts(read.rows);
    });
    return () => {
      current = false;
    };
  }, [readAccounts, attempt]);

  const readBankAccounts = useCallback(async () => {
    const read = await readAccounts();
    if (!read) return;
    const found = read.rows;
    if (found)
      setAccounts((rows) => (rows ? withBankAccounts(rows, found) : found));
  }, [readAccounts]);
  const banks = useBanks(bank, readBankAccounts);

  const [{ loadOverview }] = useState(() => reportSource(session));
  const totals = useTotals(loadOverview, accounts);
  const { status, say, archive } = useArchiving(source.onArchiveAccount);
  const actions = { ...source, onArchiveAccount: archive };

  const over = new Set(
    banks.banks
      ?.filter(isOver)
      .flatMap((row) => row.accounts.map(({ account_id }) => account_id)),
  );
  const waiting = waitingForBank(accounts ?? []);
  const rows = accounts?.map((account) =>
    over.has(account.id)
      ? { ...account, archivable: true }
      : waiting.has(account.id)
        ? { ...account, stillCounts: true }
        : account,
  );
  const inTiles = new Set(
    shownBanks(banks.banks ?? [], rows).flatMap((bank) =>
      bank.accounts.map(({ account_id }) => account_id),
    ),
  );
  const fromBank = (row: ManualAccountRecord) =>
    row.readOnly && row.archivedAt === null;

  return (
    <Rewards source={rewards} cards={cards} take={takeQuarter}>
      <div className="relative grid grid-cols-1 gap-4">
        {accounts === null ? (
          <Retry
            name="Accounts"
            retry={() => {
              setAccounts(undefined);
              setAttempt((n) => n + 1);
            }}
          />
        ) : (
          <SignedInTotals accounts={rows} totals={totals} />
        )}
        <BankConnections
          takeBank={() => takeBank(session)}
          source={bank}
          accounts={rows}
          renderAccount={(account) => (
            <ManualAccountItem
              key={account.id}
              account={account}
              inBank
              {...actions}
            />
          )}
          onCreateAccount={(input) => {
            say(null);
            return source.onCreateAccount(input);
          }}
          onSaved={say}
          state={banks}
        />
        {outdated && accounts ? (
          <Retry
            name="The latest accounts from your bank"
            retry={() => void readBankAccounts()}
          />
        ) : null}
        {status}
        {rows && (
          <AccountLists
            canImport
            accounts={rows.filter((row) => !fromBank(row))}
            // While the banks load at first, their accounts may still get a tile.
            fromBanks={
              banks.banks === undefined && !banks.failed
                ? []
                : rows.filter((row) => fromBank(row) && !inTiles.has(row.id))
            }
            {...actions}
          />
        )}
      </div>
    </Rewards>
  );
}
