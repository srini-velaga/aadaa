"use client";

import {
  useCallback,
  useEffect,
  useEffectEvent,
  useRef,
  useState,
  type RefObject,
} from "react";
import type { AccountsSheet } from "../../components/accounts/sheet-state";
import { flushSync } from "react-dom";
import { ManualAccountItem } from "../../components/manual-accounts/manual-account-item";
import {
  AccountLists,
  useArchiving,
} from "../../components/manual-accounts/manual-accounts-workspace";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { sendToForecast } from "../../components/cash-flow-view/return";
import { Loading, Retry } from "../../components/report";
import { TILE_CLASS } from "../../components/transactions/transactions.styles";
import { Rewards } from "../../components/card-rewards/rewards";
import { rewardsSource } from "./rewards";
import type { Session } from "../../session/session";
import { BankConnections, shownBanks, useBanks } from "./bank-connections";
import { isOver } from "./bank-state";
import { bankSource } from "./banks";
import { privateSource } from "./private";
import { waitingForBank, withBankAccounts } from "./with-bank-accounts";

/** Everything about the accounts and their banks, in the sheet on Overview. */
export default function SignedInAccounts({
  session,
  sheet,
  titleRef,
  onChanged,
}: {
  session: Session;
  sheet: AccountsSheet;
  titleRef: RefObject<HTMLElement | null>;
  /** After anything that the figures on Overview count can have changed. */
  onChanged: () => void;
}) {
  const { way, setWay } = sheet;
  const [accounts, setAccounts] = useState<ManualAccountRecord[] | null>();
  const [source] = useState(() =>
    privateSource(session, (change) =>
      setAccounts((rows) => rows && change(rows)),
    ),
  );
  const [rewards] = useState(() => rewardsSource(session));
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

  // The first list is the one that Overview has read itself.
  const known = useRef<typeof accounts>(undefined);
  const tell = useEffectEvent(onChanged);
  useEffect(() => {
    if (!accounts || known.current === accounts) return;
    if (known.current) tell();
    known.current = accounts;
  }, [accounts]);

  const { status, say, archive, restore } = useArchiving(source);
  const actions = {
    ...source,
    onArchiveAccount: archive,
    onRestoreAccount: restore,
    onOpenForecast: (id: string) =>
      sendToForecast({ sessionId: session.getSnapshot().sessionId }, id),
  };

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
    <Rewards source={rewards} cards={cards} quarter={sheet.target?.quarter}>
      <div className="relative grid grid-cols-1 gap-4">
        {accounts === undefined && <Loading name="Accounts" />}
        {accounts === null && (
          <Retry
            name="Accounts"
            retry={() => {
              setAccounts(undefined);
              setAttempt((n) => n + 1);
            }}
          />
        )}
        <BankConnections
          way={way}
          setWay={setWay}
          onLeave={() => {
            if (sheet.direct) return sheet.close();
            flushSync(() => setWay(null));
            titleRef.current?.focus();
          }}
          titleRef={titleRef}
          target={sheet.target}
          onConnecting={sheet.setConnecting}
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
        {accounts?.length === 0 && way === null && !banks.banks?.length && (
          <p className={`${TILE_CLASS} leading-7 text-muted`}>
            No accounts yet.
          </p>
        )}
        {rows && way === null && (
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
