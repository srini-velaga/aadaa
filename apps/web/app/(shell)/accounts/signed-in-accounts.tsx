"use client";

import { Plus } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { CreateManualAccountForm } from "../../components/manual-accounts/create-manual-account-form";
import { ManualAccountItem } from "../../components/manual-accounts/manual-account-item";
import {
  AccountLists,
  useArchiving,
} from "../../components/manual-accounts/manual-accounts-workspace";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { Retry } from "../../components/report";
import { SECONDARY_BUTTON_CLASS } from "../../components/transactions/transactions.styles";
import type { Session } from "../../session/session";
import { privateSource as reportSource } from "../overview/private";
import { BankConnections, shownBanks, useBanks } from "./bank-connections";
import { isOver } from "./bank-state";
import { bankSource } from "./banks";
import { privateSource } from "./private";
import { SignedInTotals, useTotals } from "./signed-in-totals";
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

  const [{ loadOverview }] = useState(() => reportSource(session));
  const totals = useTotals(loadOverview, accounts);
  const { status, archive } = useArchiving(source.onArchiveAccount);
  const [adding, setAdding] = useState(false);
  // The form says what became of a save, so it stays open until then.
  const [saving, setSaving] = useState(false);
  const addRef = useRef<HTMLButtonElement>(null);
  const actions = { ...source, onArchiveAccount: archive };

  const over = new Set(
    banks.banks
      ?.filter(isOver)
      .flatMap((row) => row.accounts.map(({ account_id }) => account_id)),
  );
  const rows = accounts?.map((account) =>
    over.has(account.id) ? { ...account, archivable: true } : account,
  );
  const inTiles = new Set(
    shownBanks(banks.banks ?? [], rows).flatMap((bank) =>
      bank.accounts.map(({ account_id }) => account_id),
    ),
  );
  const fromBank = (row: ManualAccountRecord) =>
    row.readOnly && row.archivedAt === null;

  return (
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
        addAccount={
          accounts && (
            <button
              ref={addRef}
              type="button"
              aria-expanded={adding}
              aria-disabled={saving || undefined}
              onClick={() => !saving && setAdding(!adding)}
              className={SECONDARY_BUTTON_CLASS}
            >
              <Plus size={16} aria-hidden />
              Add account
            </button>
          )
        }
        addForm={
          accounts && (
            <CreateManualAccountForm
              open={adding}
              onCreateAccount={async (input) => {
                setSaving(true);
                try {
                  return await source.onCreateAccount(input);
                } finally {
                  setSaving(false);
                }
              }}
              onClose={() => {
                setAdding(false);
                addRef.current?.focus();
              }}
            />
          )
        }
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
  );
}
