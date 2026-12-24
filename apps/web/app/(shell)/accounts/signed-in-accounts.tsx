"use client";

import { useCallback, useEffect, useState } from "react";
import { ManualAccountsWorkspace } from "../../components/manual-accounts/manual-accounts-workspace";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { Loading, Retry } from "../../components/report";
import type { Session } from "../../session/session";
import { BankConnections, useBanks } from "./bank-connections";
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
  useEffect(() => {
    let current = true;
    void source
      .loadAccounts()
      .catch(() => null)
      .then((rows) => {
        if (current) setAccounts(rows);
      });
    return () => {
      current = false;
    };
  }, [source, attempt]);

  const readBankAccounts = useCallback(async () => {
    const found = await source.loadAccounts().catch(() => null);
    setOutdated(!found);
    if (found)
      setAccounts((rows) => (rows ? withBankAccounts(rows, found) : found));
  }, [source]);
  const banks = useBanks(bank, readBankAccounts);

  const over = new Set(
    banks.banks
      ?.filter(({ state }) => /^disconnect/.test(state))
      .flatMap((row) => row.accounts.map(({ account_id }) => account_id)),
  );
  return (
    <>
      <BankConnections
        source={bank}
        accounts={accounts ?? undefined}
        state={banks}
      />
      {outdated ? (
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
