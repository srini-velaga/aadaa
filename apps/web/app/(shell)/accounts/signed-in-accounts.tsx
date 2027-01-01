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
import type { components } from "@finance/api-client";
import type { OnChanged } from "../../components/overview/reports";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { sendToForecast } from "../../components/cash-flow-view/return";
import { Loading, Retry } from "../../components/report";
import { TILE_CLASS } from "../../components/transactions/transactions.styles";
import { Rewards } from "../../components/card-rewards/rewards";
import { rewardsSource } from "./rewards";
import type { Session } from "../../session/session";
import {
  BankConnections,
  shownBanks,
  useBanks,
  whyNoBank,
} from "./bank-connections";
import { isOver } from "./bank-state";
import { bankSource } from "./banks";
import { ignoreEnded } from "./plaid-steps";
import { privateSource } from "./private";
import { waitingForBank, withBankAccounts } from "./with-bank-accounts";

type Schema = components["schemas"];

/** Everything about the accounts and their banks, in the sheet on Overview. */
export default function SignedInAccounts({
  session,
  sheet,
  titleRef,
  onOverview,
  onChanged,
}: {
  session: Session;
  sheet: AccountsSheet;
  titleRef: RefObject<HTMLElement | null>;
  /** The accounts that Overview shows, unless they are not known. */
  onOverview: readonly Schema["DemoAccount"][] | null;
  /** After anything that Overview shows can have changed. */
  onChanged: OnChanged;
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

  // A bank has something new, such as transactions, until the accounts are read again.
  const news = useRef({ expected: false, arrived: false });
  const readBankAccounts = useCallback(
    async (since: boolean) => {
      news.current.expected ||= since;
      const read = await readAccounts();
      const found = read?.rows;
      if (!found) return;
      news.current = { expected: false, arrived: news.current.expected };
      setAccounts((rows) => (rows ? withBankAccounts(rows, found) : found));
    },
    [readAccounts],
  );
  const banks = useBanks(bank, readBankAccounts);

  // Overview may have read the first list itself, unless a bank had something new since.
  // Reading the same again changes nothing.
  const known = useRef<string | null>(undefined);
  const tell = useEffectEvent(onChanged);
  const compare = useEffectEvent((rows: readonly ManualAccountRecord[]) => {
    const balances = onOverview?.map(({ id, archived_at, balance }) =>
      [id, archived_at, balance?.amount, balance?.as_of].join(),
    );
    const now = rows.map(({ id, archivedAt, currentBalance }) =>
      [id, archivedAt, currentBalance?.amount, currentBalance?.asOfDate].join(),
    );
    if (balances && balances.sort().join() !== now.sort().join())
      onChanged("balances");
  });
  useEffect(() => {
    if (accounts === undefined) return;
    const now = accounts && JSON.stringify(accounts);
    const { arrived } = news.current;
    if (
      now &&
      (arrived || (known.current !== undefined && now !== known.current))
    )
      tell("figures");
    else if (accounts && known.current === undefined) compare(accounts);
    if (now) news.current.arrived = false;
    known.current = now;
  }, [accounts]);

  // Which banks need a sign-in is said on Overview too.
  const states = banks.banks
    ?.map(({ id, state }) => `${id} ${state}`)
    .join(" ");
  const knownStates = useRef<string>(undefined);
  useEffect(() => {
    if (states === undefined || states === knownStates.current) return;
    if (knownStates.current !== undefined) tell("banks");
    knownStates.current = states;
  }, [states]);

  // Before the first balance Overview tells what the banks are doing.
  const { setBanks } = sheet;
  const list = banks.banks;
  const refusal = whyNoBank(banks);
  // It also ends without anything new in the list, when a sign-in was refused.
  const [, setEnded] = useState(0);
  const { setConnecting } = sheet;
  const connecting = useCallback(
    (on: boolean) => {
      setConnecting(on);
      setEnded((n) => n + 1);
    },
    [setConnecting],
  );
  const expected = bank.mayConnect();
  useEffect(() => {
    setBanks({ list, refusal, expected });
  }, [setBanks, list, refusal, expected]);

  const { status, say, archive, restore } = useArchiving({
    ...source,
    async onRestoreAccount(input) {
      const result = await source.onRestoreAccount!(input);
      // An account of a disconnected bank gets its place there back.
      if (result.ok) banks.read().catch(ignoreEnded);
      return result;
    },
  });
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
  // The banks that are read now. An account of an earlier connection to one of them can
  // be there a second time.
  const read = new Set(
    accounts
      ?.filter((row) => row.readOnly && !row.archivedAt && !over.has(row.id))
      .map((row) => row.institutionName),
  );
  const rows = accounts?.map((account) =>
    over.has(account.id)
      ? { ...account, archivable: true }
      : waiting.has(account.id)
        ? { ...account, stillCounts: true }
        : account.archivedAt &&
            account.readOnly &&
            account.institutionName &&
            read.has(account.institutionName)
          ? { ...account, mayBeTwice: true }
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
          onConnecting={connecting}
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
            retry={() => void readBankAccounts(true)}
          />
        ) : null}
        {status}
        {accounts?.length === 0 && way === null && !banks.banks?.length && (
          <p className={`${TILE_CLASS} leading-7 text-muted`}>
            No accounts yet.
          </p>
        )}
        {rows && (
          // What is typed or saved there is not lost while an account is added.
          <div hidden={way !== null} className="grid grid-cols-1 gap-4">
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
          </div>
        )}
      </div>
    </Rewards>
  );
}
