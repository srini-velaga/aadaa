"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ManualAccountsWorkspace } from "../../components/manual-accounts/manual-accounts-workspace";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { Loading, Retry } from "../../components/report";
import type { Session } from "../../session/session";
import { BankConnections, useBanks } from "./bank-connections";
import { isOver } from "./bank-state";
import { bankSource } from "./banks";
import { privateSource } from "./private";
import { withBankAccounts } from "./with-bank-accounts";

export default function SignedInAccounts({ session }: { session: Session }) {
  const [accounts, setAccounts] = useState<ManualAccountRecord[] | null>();
  const [source] = useState(() =>
    privateSource(session, (change) =>
      setAccounts((rows) => rows && change(rows)),
    ),
  );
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

  const over = new Set(
    banks.banks
      ?.filter(isOver)
      .flatMap((row) => row.accounts.map(({ account_id }) => account_id)),
  );
  return (
    <>
      <BankConnections
        source={bank}
        accounts={accounts ?? undefined}
        state={banks}
      />
      {outdated && accounts ? (
        <div className="mb-6">
          <Retry
            name="The latest accounts from your bank"
            retry={() => void readBankAccounts()}
          />
        </div>
      ) : null}
      {accounts === undefined ? (
        <Loading name="Accounts" />
      ) : accounts === null ? (
        <Retry
          name="Accounts"
          retry={() => {
            setAccounts(undefined);
            setAttempt((n) => n + 1);
          }}
        />
      ) : (
        <ManualAccountsWorkspace
          accounts={accounts.map((account) =>
            over.has(account.id) ? { ...account, archivable: true } : account,
          )}
          {...source}
        />
      )}
    </>
  );
}
