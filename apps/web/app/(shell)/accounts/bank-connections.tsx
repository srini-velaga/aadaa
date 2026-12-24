"use client";

import {
  useCallback,
  useEffect,
  useEffectEvent,
  useRef,
  useState,
} from "react";
import { flushSync } from "react-dom";
import { Plus } from "lucide-react";
import { Loading, Retry } from "../../components/report";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { PRIMARY_BUTTON_CLASS } from "../../components/transactions/transactions.styles";
import { BankCard } from "./bank-card";
import { bankName, bankView, type BankView } from "./bank-status";
import { type Bank, isOver } from "./bank-state";
import type { BankSource } from "./banks";
import { ConnectBank } from "./connect-bank";
import { openPlaid } from "./plaid-link";
import { ignoreEnded } from "./plaid-steps";
import { ShareInvestments } from "./share-investments";

const SOONEST_MS = 4_000;
const LATEST_MS = 60_000;

const ENDED =
  "This access has ended for good. Archive the old accounts below, then connect the bank as new.";

type Task =
  | { kind: "connect" }
  | { kind: "repair"; id: string; step: "asking" | "plaid" }
  /** What the list said about its investments when the panel opened. */
  | { kind: "share"; id: string; was: Bank["holdings"] }
  | { kind: "disconnect"; id: string };

interface Message {
  id: string;
  text: string;
  /** What the bank's state is, if a change makes this message out of date. */
  was?: Bank["state"];
  /** Whether it is true whatever the list still says. */
  stays?: boolean;
}

/** Everything that shows up in the bank's accounts when it changes. */
function contents(banks: readonly Bank[] | null | undefined) {
  return JSON.stringify(
    banks?.map((bank) => [
      bank.id,
      bank.last_success_at,
      // An update can save balances and then fail.
      bank.last_update_failed,
      bank.next_attempt_at,
      bank.accounts.map(({ account_id, source_at }) => [account_id, source_at]),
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
  // Reads can overlap. One that began before what is shown is out of date.
  const reads = useRef({ begun: 0, shown: 0 });

  const show = useCallback(
    (next: readonly Bank[] | null, begun: number) => {
      if (next) reads.current.shown = begun;
      const before = shown.current;
      shown.current = next;
      setBanks(next && next.map(bankView));
      // The page reads the accounts and this list at the same time. An update can end in
      // between, so the first list has them read again.
      const changed = before
        ? contents(before) !== contents(next)
        : next?.some((bank) => !isOver(bank) && bank.accounts.length);
      if (next && changed) onNewContents();
    },
    [onNewContents],
  );

  const read = useCallback(async () => {
    const mine = ++reads.current.begun;
    const next = await source.list();
    // A failed refresh keeps what is already on screen.
    if (mine > reads.current.shown && (next || !shown.current))
      show(next, mine);
    return next !== null;
  }, [source, show]);

  useEffect(() => {
    read().catch(ignoreEnded);
  }, [read]);

  // After something without a clear answer, also from before this page opened.
  const [watching, setWatching] = useState(() => source.mayTurnUp());
  // Anything new is looked for soon, also while a bank that failed is waited for.
  const [news, setNews] = useState(0);
  const waiting =
    watching ||
    banks?.some(
      (bank) =>
        bank.updating ||
        bank.state === "disconnecting" ||
        // A failed update is tried again by itself.
        (bank.state === "active" &&
          (bank.last_update_failed || bank.holdings === "waiting")),
    );
  useEffect(() => {
    if (!waiting) return;
    let wait = SOONEST_MS;
    let timer: ReturnType<typeof setTimeout>;
    let current = true;
    const next = () => {
      timer = setTimeout(async () => {
        if (!document.hidden) {
          // Asked first, so that one more read follows whatever ends the wait.
          const more = source.mayTurnUp();
          const answered = await read().catch(ignoreEnded);
          if (!current) return;
          setWatching(more || source.mayTurnUp() || !answered);
        }
        wait = Math.min(wait * 1.5, LATEST_MS);
        next();
      }, wait);
    };
    next();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [waiting, news, read, source]);

  return {
    banks,
    read,
    current: (id: string) => shown.current?.find((bank) => bank.id === id),
    watch() {
      setWatching(true);
      setNews((n) => n + 1);
    },
    retry() {
      setBanks(undefined);
      read().catch(ignoreEnded);
    },
    put(bank: Bank) {
      setNews((n) => n + 1);
      const rows = shown.current ?? [];
      show(
        rows.some(({ id }) => id === bank.id)
          ? rows.map((row) => (row.id === bank.id ? bank : row))
          : [...rows, bank],
        ++reads.current.begun,
      );
    },
  };
}

export function BankConnections({
  source,
  accounts,
  state: { banks, read, current, watch, retry, put },
}: {
  source: BankSource;
  /** Undefined until they have loaded. */
  accounts: readonly ManualAccountRecord[] | undefined;
  state: ReturnType<typeof useBanks>;
}) {
  const [task, setTask] = useState<Task | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message | null>(null);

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
  const investments = new Set(
    accounts
      ?.filter((row) => !row.archivedAt && row.accountType === "investment")
      .map(({ id }) => id),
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
  function finishWith(text: string, focus = true) {
    flushSync(() => {
      begin(null);
      setDone(text);
    });
    if (focus) doneRef.current?.focus();
  }

  const resumed = (bank: Bank) =>
    `${bankName(bank)} is connected again, and an update is on its way.`;
  const left = (bank: Bank) =>
    `aadaa stopped reading ${bankName(bank)}, and its access is being ended. Your accounts and history stay.`;

  function agreed(bank: Bank) {
    if (bank.holdings === "unsupported")
      return `You agreed to share investments from ${bankName(bank)}, but its last update found none.`;
    const next = bank.state === "active" && bank.holdings === "waiting";
    return `Investments from ${bankName(bank)} are shared${next ? ", and an update is on its way" : ""}.`;
  }

  // Something that was cut off went through after all, or the bank changed since.
  const changed = banks?.find(
    (bank) =>
      (task?.kind === "disconnect" && bank.id === task.id && isOver(bank)) ||
      (task?.kind === "share" &&
        bank.id === task.id &&
        (isOver(bank) || bank.holdings !== task.was)) ||
      (bank.id === message?.id &&
        !message.stays &&
        (bank.state === "active" ||
          (message.was && bank.state !== message.was))),
  );
  const settle = useEffectEvent((bank: Bank) => {
    const heading = headings.current.get(bank.id);
    // Only from what is about to go, never from something else on the page.
    const focus = !!heading
      ?.closest("article")
      ?.contains(document.activeElement);
    if (task?.kind === "share" && !isOver(bank))
      return finishWith(agreed(bank), focus);
    if (bank.state === "active") return finishWith(resumed(bank), focus);
    if (bank.withdrawn_at) return finishWith(left(bank), focus);
    flushSync(() => begin(null));
    if (focus) heading?.focus();
  });
  useEffect(() => {
    if (!changed || busy) return;
    let current = true;
    queueMicrotask(() => {
      if (current) settle(changed);
    });
    return () => {
      current = false;
    };
  }, [changed, busy]);

  async function repair(id: string) {
    begin({ kind: "repair", id, step: "asking" });
    setBusy(true);
    const stop = new AbortController();
    stopRef.current = stop;
    const result = await source.repair(id, async (token) => {
      setTask({ kind: "repair", id, step: "plaid" });
      const signIn = await openPlaid(token, stop.signal);
      setTask({ kind: "repair", id, step: "asking" });
      return signIn;
    });
    setBusy(false);
    if (result.state === "resumed") {
      put(result.bank);
      return finishWith(resumed(result.bank));
    }
    const late = result.state === "stopped" && result.late;
    setTask(null);
    const mine: Message = {
      id,
      text: result.state === "ended" ? ENDED : result.message,
      stays: result.state === "ended",
    };
    setMessage(mine);
    if (late) watch();
    await read();
    if (late) {
      const was = current(id)?.state;
      setMessage((shown) => (shown === mine ? { ...mine, was } : shown));
    }
  }

  function sharePanel(bank: Bank) {
    return (
      <ShareInvestments
        source={source}
        bank={bank}
        onBusy={setBusy}
        onShared={(shared) => {
          put(shared);
          finishWith(agreed(shared));
        }}
        onStopped={() => {
          read().catch(ignoreEnded);
        }}
        onUnsure={watch}
        onEnded={(ended) => {
          if (ended) put(ended);
          setTask(null);
          setMessage({ id: bank.id, text: ENDED, stays: true });
          read().catch(ignoreEnded);
        }}
        onClose={() => {
          begin(null);
          headings.current.get(bank.id)?.focus();
          // They may be shared after all.
          read().catch(ignoreEnded);
        }}
      />
    );
  }

  async function disconnect(id: string, code: string) {
    setBusy(true);
    setRefusal(null);
    const result = await source.disconnect(id, code);
    setBusy(false);
    if (result.state === "refused") {
      if (result.late) watch();
      return setRefusal(result.problem);
    }
    put(result.bank);
    finishWith(left(result.bank));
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
          onDuplicate={read}
          onUnsure={watch}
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
                  holdsInvestments={bank.accounts.some(({ account_id }) =>
                    investments.has(account_id),
                  )}
                  headingRef={(heading) => {
                    if (heading) headings.current.set(bank.id, heading);
                    else headings.current.delete(bank.id);
                  }}
                  locked={busy}
                  repairing={mine && task.kind === "repair" ? task.step : null}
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
                  sharing={
                    mine && task.kind === "share" ? sharePanel(bank) : null
                  }
                  onRepair={() => {
                    repair(bank.id).catch(ignoreEnded);
                  }}
                  onShare={() =>
                    begin({ kind: "share", id: bank.id, was: bank.holdings })
                  }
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
            {source.mayConnect()
              ? "Your last bank sign-in may still finish. The bank then appears here by itself."
              : "No bank is connected. Connect one to see its accounts here with balances and transactions that update by themselves. You can also add accounts by hand below."}
          </p>
        )}
      </div>
    </section>
  );
}
