"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Plus } from "lucide-react";
import { Loading, Retry } from "../../components/report";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { PRIMARY_BUTTON_CLASS } from "../../components/transactions/transactions.styles";
import { BankCard } from "./bank-card";
import { bankName, bankView, type BankView } from "./bank-status";
import type { Bank, BankSource } from "./banks";
import { ConnectBank, ignoreEnded } from "./connect-bank";
import { openPlaid } from "./plaid-link";

const SOONEST_MS = 4_000;
const LATEST_MS = 60_000;

type Task =
  | { kind: "connect" }
  | { kind: "repair"; id: string }
  | { kind: "disconnect"; id: string };

/** Everything that shows up in the bank's accounts when it changes. */
function contents(banks: readonly Bank[] | null | undefined) {
  return JSON.stringify(
    banks?.map(({ id, last_success_at, accounts }) => [
      id,
      last_success_at,
      accounts.map(({ account_id }) => account_id),
    ]),
  );
}

/**
 * The connections, kept current while the background worker still has something to do.
 * Undefined while they load, and null if they could not be loaded.
 */
export function useBanks(source: BankSource, onNewContents: () => void) {
  const [banks, setBanks] = useState<BankView[] | null>();
  const shown = useRef<readonly Bank[] | null>(undefined);
  // Rises with every answer, so that a slow read can't undo a newer change.
  const answers = useRef(0);

  const show = useCallback(
    (next: readonly Bank[] | null) => {
      answers.current += 1;
      const before = shown.current;
      shown.current = next;
      setBanks(next && next.map(bankView));
      if (before && next && contents(before) !== contents(next))
        onNewContents();
    },
    [onNewContents],
  );

  const read = useCallback(async () => {
    const seen = answers.current;
    const next = await source.list();
    // A failed refresh keeps what is already on screen.
    if (seen === answers.current && (next || !shown.current)) show(next);
  }, [source, show]);

  useEffect(() => {
    read().catch(ignoreEnded);
  }, [read]);

  const waiting = banks?.some(
    (bank) => bank.updating || bank.state === "disconnecting",
  );
  useEffect(() => {
    if (!waiting) return;
    let wait = SOONEST_MS;
    let timer: ReturnType<typeof setTimeout>;
    let current = true;
    const next = () => {
      timer = setTimeout(async () => {
        if (!document.hidden) await read().catch(ignoreEnded);
        wait = Math.min(wait * 1.5, LATEST_MS);
        if (current) next();
      }, wait);
    };
    next();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [waiting, read]);

  return {
    banks,
    read,
    retry() {
      setBanks(undefined);
      read().catch(ignoreEnded);
    },
    put(bank: Bank) {
      const rows = shown.current ?? [];
      show(
        rows.some(({ id }) => id === bank.id)
          ? rows.map((row) => (row.id === bank.id ? bank : row))
          : [...rows, bank],
      );
    },
  };
}

export function BankConnections({
  source,
  accounts,
  state: { banks, read, retry, put },
}: {
  source: BankSource;
  /** Undefined until they have loaded. */
  accounts: readonly ManualAccountRecord[] | undefined;
  state: ReturnType<typeof useBanks>;
}) {
  const [task, setTask] = useState<Task | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ id: string; text: string } | null>(
    null,
  );
  const [refusal, setRefusal] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const headings = useRef(new Map<string, HTMLHeadingElement>());
  const connectRef = useRef<HTMLButtonElement>(null);
  const doneRef = useRef<HTMLParagraphElement>(null);
  const stopRef = useRef<AbortController | null>(null);
  useEffect(() => () => stopRef.current?.abort(), []);

  const names = new Map(
    accounts
      ?.filter((account) => !account.archivedAt)
      .map((account) => [account.id, account.name]),
  );
  const accountNames = (bank: Bank) =>
    bank.accounts
      .flatMap(({ account_id }) => names.get(account_id) ?? [])
      .toSorted((a, b) => a.localeCompare(b));
  // One that is over and holds nothing has nothing left to say.
  const visible = banks?.filter(
    (bank) =>
      bank.state !== "disconnected" ||
      bank.revocation === "unconfirmed" ||
      (accounts ? accountNames(bank) : bank.accounts).length,
  );

  function begin(next: Task | null) {
    setTask(next);
    setMessage(null);
    setRefusal(null);
    setDone(null);
  }

  /** Says what was done, where the focus goes too. What was pressed is gone. */
  function finishWith(text: string) {
    flushSync(() => {
      begin(null);
      setDone(text);
    });
    doneRef.current?.focus();
  }

  async function repair(id: string) {
    begin({ kind: "repair", id });
    setBusy(true);
    const stop = new AbortController();
    stopRef.current = stop;
    const result = await source.repair(id, (token) =>
      openPlaid(token, stop.signal),
    );
    setBusy(false);
    if (result.state === "resumed") {
      put(result.bank);
      return finishWith(
        `${bankName(result.bank)} is connected again, and an update is on its way.`,
      );
    }
    setTask(null);
    setMessage({
      id,
      text:
        result.state === "ended"
          ? "This access has ended for good. Archive the old accounts below, then connect the bank as new."
          : result.message,
    });
    if (result.state === "ended") await read();
  }

  async function disconnect(id: string, code: string) {
    setBusy(true);
    setRefusal(null);
    const result = await source.disconnect(id, code);
    setBusy(false);
    if (result.state === "refused") return setRefusal(result.problem);
    put(result.bank);
    finishWith(
      `${bankName(result.bank)} is disconnected. aadaa no longer reads it. Your accounts and history stay.`,
    );
  }

  return (
    <section aria-labelledby="banks-heading" className="mb-10 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2
          id="banks-heading"
          className="text-2xl font-semibold tracking-tight text-ink sm:text-3xl"
        >
          Your banks
        </h2>
        {visible && task?.kind !== "connect" ? (
          <button
            ref={connectRef}
            type="button"
            aria-disabled={busy || undefined}
            onClick={() => !busy && begin({ kind: "connect" })}
            className={PRIMARY_BUTTON_CLASS}
          >
            <Plus size={16} aria-hidden />
            Connect a bank
          </button>
        ) : null}
      </div>

      <p
        ref={doneRef}
        role="status"
        tabIndex={-1}
        className={
          done
            ? "mt-4 rounded-2xl border border-action bg-white px-4 py-3 text-sm leading-6 text-ink wrap-anywhere focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
            : "sr-only"
        }
      >
        {done}
      </p>

      {task?.kind === "connect" && banks ? (
        <ConnectBank
          source={source}
          banks={banks}
          onBusy={setBusy}
          onConnected={(bank) => {
            put(bank);
            finishWith(`${bankName(bank)} is connected.`);
          }}
          onRepair={(id) => {
            repair(id).catch(ignoreEnded);
          }}
          onClose={() => {
            flushSync(() => begin(null));
            connectRef.current?.focus();
            // It may have been connected after all.
            read().catch(ignoreEnded);
          }}
        />
      ) : null}

      <div className="mt-5">
        {banks === undefined ? (
          <Loading name="Banks" />
        ) : !visible ? (
          <Retry name="Your banks" retry={retry} />
        ) : visible.length ? (
          <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
            {visible.map((bank) => {
              const mine = task && "id" in task && task.id === bank.id;
              return (
                <BankCard
                  key={bank.id}
                  bank={bank}
                  accountNames={accountNames(bank)}
                  headingRef={(heading) => {
                    if (heading) headings.current.set(bank.id, heading);
                    else headings.current.delete(bank.id);
                  }}
                  locked={busy}
                  repairing={
                    mine && task.kind === "repair"
                      ? "Asking your bank. If Plaid’s window opens, sign in there. If your bank opens its own page or app, finish there, then come back to this page."
                      : null
                  }
                  message={message?.id === bank.id ? message.text : null}
                  disconnect={
                    mine && task.kind === "disconnect"
                      ? {
                          busy,
                          refusal,
                          onSubmit: (code) => {
                            disconnect(bank.id, code).catch(ignoreEnded);
                          },
                          onCancel: () => {
                            begin(null);
                            headings.current.get(bank.id)?.focus();
                          },
                        }
                      : null
                  }
                  onRepair={() => {
                    repair(bank.id).catch(ignoreEnded);
                  }}
                  onStopRepair={() => stopRef.current?.abort()}
                  onDisconnect={() =>
                    begin({ kind: "disconnect", id: bank.id })
                  }
                />
              );
            })}
          </div>
        ) : task?.kind === "connect" ? null : (
          <p className="max-w-prose rounded-3xl border border-ink/10 bg-soft p-5 leading-7 text-muted sm:p-6">
            No bank is connected. Connect one to see its accounts here with
            balances and transactions that update by themselves. You can also
            add accounts by hand below.
          </p>
        )}
      </div>
    </section>
  );
}
