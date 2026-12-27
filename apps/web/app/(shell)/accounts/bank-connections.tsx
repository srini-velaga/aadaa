"use client";

import {
  useCallback,
  useEffect,
  useEffectEvent,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { flushSync } from "react-dom";
import { Plus } from "lucide-react";
import { Loading, Retry } from "../../components/report";
import type {
  ManualAccountCallbacks,
  ManualAccountRecord,
} from "../../components/manual-accounts/manual-accounts.types";
import {
  PRIMARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";
import { AddByHand, AddChoice, BackToWays, type Way } from "./add-account";
import { BankCard } from "./bank-card";
import { bankName, bankView, canShare, type BankView } from "./bank-status";
import { type Bank, type Copy, isOver, settledBy } from "./bank-state";
import { type BankSource, type Links, type Settled, whatBecame } from "./banks";
import { ConnectBank } from "./connect-bank";
import { connectAsNew, linksUsed, NONE_LEFT, noneLeft } from "./free-links";
import { answerText, copyName, CopyQuestion, nameAmong } from "./copy-question";
import { openPlaid } from "./plaid-link";
import { ignoreEnded } from "./plaid-steps";
import { OfferInvestments, ShareInvestments } from "./share-investments";

const SOONEST_MS = 4_000;
const LATEST_MS = 60_000;

/** For one, two, and more banks. */
const columns = ["", "lg:grid-cols-2", "md:grid-cols-2 xl:grid-cols-3"];

const NO_CHANGE =
  "That answer can’t change any more. Your accounts below show how things are.";

type Task =
  | { kind: "repair"; id: string; step: "asking" | "plaid" }
  /** What the list said about its investments when the panel opened. */
  | { kind: "share"; id: string; was: Bank["holdings"] }
  /** An answer to change. The new one is in `sent` while it may still get through. */
  | { kind: "answer"; id: string; copy: string; sent?: string | null }
  | { kind: "disconnect"; id: string };

interface Message {
  id: string;
  text: string;
  /** What the bank's state is, if a change makes this message out of date. */
  was?: Bank["state"];
  /** Whether it is true whatever the list still says. */
  stays?: boolean;
}

/** An answer about a possible copy, from when it is sent until its outcome is known. */
interface Asked {
  /** As it was when the owner answered. */
  bank: Bank;
  copy: Copy;
  sameAs: ManualAccountRecord | null;
  /** Questions at other banks that this settles too, about one that was typed in. */
  elsewhere: readonly Copy[];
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
      bank.answered_copies.map((copy) => [
        copy.id,
        copy.same_as,
        copy.changing,
      ]),
    ]),
  );
}

/**
 * The connections, kept current while the background worker still has something to do.
 * Undefined while they load, and null if they could not be loaded.
 */
export function useBanks(source: BankSource, onNewContents: () => void) {
  const [banks, setBanks] = useState<BankView[] | null>();
  /** Null until they are known. The API refuses a bank too many by itself. */
  const [links, setLinks] = useState<Links | null>(null);
  const shown = useRef<readonly Bank[] | null>(undefined);
  const [failed, setFailed] = useState(false);
  // Reads can overlap. One that began before what is shown is out of date.
  const reads = useRef({ begun: 0, shown: 0 });

  const show = useCallback(
    (
      next: readonly Bank[] | null,
      begun: number,
      count: Links | null = null,
    ) => {
      if (count) setLinks(count);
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
    const [next, count] = await Promise.all([source.list(), source.links()]);
    // A failed refresh keeps what is already on screen.
    if (mine > reads.current.shown && (next || !shown.current))
      show(next, mine, count);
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
        bank.answered_copies.some(
          ({ changing, change_is_late }) => changing && !change_is_late,
        ) ||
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
    links,
    /** Whether they are read again after they could not be loaded. */
    failed,
    read,
    current: (id: string) => shown.current?.find((bank) => bank.id === id),
    watch() {
      setWatching(true);
      setNews((n) => n + 1);
    },
    retry() {
      setFailed(true);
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

/** The open accounts of a bank, by name. */
function accountsOf(
  bank: Bank,
  accounts: readonly ManualAccountRecord[] | undefined,
) {
  const mine = new Set(bank.accounts.map(({ account_id }) => account_id));
  return (accounts ?? [])
    .filter(({ id, archivedAt }) => !archivedAt && mine.has(id))
    .toSorted((a, b) => a.name.localeCompare(b.name));
}

const isInvestment = ({ accountType }: ManualAccountRecord) =>
  accountType === "investment";

/** The banks that have a tile. One that is over and holds nothing has nothing to say. */
export function shownBanks(
  banks: readonly BankView[],
  accounts: readonly ManualAccountRecord[] | undefined,
) {
  return banks.filter(
    (bank) =>
      bank.state !== "disconnected" ||
      bank.revocation === "unconfirmed" ||
      (accounts ? accountsOf(bank, accounts) : bank.accounts).length,
  );
}

export function BankConnections({
  takeBank,
  source,
  accounts,
  renderAccount,
  onCreateAccount,
  onSaved,
  state: { banks, links, failed, read, current, watch, retry, put },
}: {
  source: BankSource;
  takeBank?: () => string | undefined;
  /** Undefined until they have loaded. */
  accounts: readonly ManualAccountRecord[] | undefined;
  renderAccount: (account: ManualAccountRecord) => ReactNode;
  onCreateAccount: ManualAccountCallbacks["onCreateAccount"];
  /** Tells what became of an account that was typed in. */
  onSaved: (message: string) => void;
  state: ReturnType<typeof useBanks>;
}) {
  const [task, setTask] = useState<Task | null>(null);
  /** The way to add an account that is open, or the question which one. */
  const [way, setWay] = useState<Way | "ask" | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message | null>(null);
  const [asked, setAsked] = useState<readonly Asked[]>([]);
  const questionRefs = useRef(new Map<string, HTMLElement>());

  const [refusal, setRefusal] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  /**
   * The banks without a question about their investments. Null until a sign-in may have
   * connected one. A bank that turns up after that is new, however late it is.
   * Leaving the page forgets this. The bank's card goes on offering to share them.
   */
  const [known, setKnown] = useState<readonly string[] | null>(null);
  const expectBank = () =>
    setKnown((ids) => ids ?? (banks ?? []).map(({ id }) => id));
  const settleNew = (id: string) => setKnown((ids) => ids && [...ids, id]);
  const headings = useRef(new Map<string, HTMLHeadingElement>());
  useEffect(() => {
    if (!banks) return;
    const id = takeBank?.();
    if (id) headings.current.get(id)?.focus();
  }, [banks, takeBank]);
  const addRef = useRef<HTMLButtonElement>(null);
  const askRef = useRef<HTMLHeadingElement>(null);
  const doneRef = useRef<HTMLParagraphElement>(null);
  const stopRef = useRef<AbortController | null>(null);
  useEffect(() => () => stopRef.current?.abort(), []);

  const answers = (bank: Bank) =>
    bank.answered_copies.map((copy) => {
      const same = accounts?.find(({ id }) => id === copy.same_as);
      const text = answerText(copy, same && nameAmong(same, accounts ?? []));
      const waits = copy.change_is_late
        ? " aadaa could not change it yet. Give the answer again to try once more."
        : copy.changing
          ? " aadaa is changing it now."
          : "";
      return { id: copy.id, name: copyName(copy), text: `${text}.${waits}` };
    });
  const reopened =
    task?.kind === "answer"
      ? banks?.flatMap((bank) =>
          bank.answered_copies
            .filter(({ id }) => id === task.copy)
            .map((copy) => ({ bank, copy })),
        )[0]
      : undefined;
  const visible = banks && shownBanks(banks, accounts);

  function begin(next: Task | null) {
    setTask(next);
    // Something about a bank takes the place of connecting one, not of a form.
    setWay((open) => (open === "bank" ? null : open));
    setMessage(null);
    setRefusal(null);
    setDone(null);
  }

  /** Opens a way to add an account, or the question, or neither. */
  function show(next: Way | "ask" | null) {
    flushSync(() => {
      if (next === "bank") begin(null);
      // Asked for, so the question stays if a bank turns up after all.
      setWay(next === null && first ? "ask" : next);
    });
    // A way that opens takes the focus itself.
    if (next === "ask") askRef.current?.focus();
    if (next === null) (addRef.current ?? askRef.current)?.focus();
  }

  /** Leaves the connecting of a bank. It may have been connected after all. */
  function leaveConnect(next: "ask" | null) {
    flushSync(() => begin(null));
    show(next);
    read().catch(ignoreEnded);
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
    // Only from what is about to go, never from something else, such as an account of
    // this bank, which is an article of its own.
    const focus =
      !!heading &&
      document.activeElement?.closest("article") === heading.closest("article");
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
      text: result.state === "ended" ? ended : result.message,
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

  const ended = `This access has ended for good. ${connectAsNew(links)}`;

  function share(bank: Bank) {
    begin({ kind: "share", id: bank.id, was: bank.holdings });
    settleNew(bank.id);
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
        onEnded={(bankNow) => {
          if (bankNow) put(bankNow);
          setTask(null);
          setMessage({ id: bank.id, text: ended, stays: true });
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

  const alsoAdded = (others: readonly Copy[]) =>
    others.length
      ? ` Also added as a different account: ${others.map(copyName).join(", ")}.`
      : "";

  /** Says what became of an answer, wherever that was learned. */
  function answered({ bank, copy, sameAs, elsewhere }: Asked, result: Settled) {
    const from = bankName(bank);
    const name = copyName(copy);
    if (result.state === "ended")
      return `aadaa’s access to ${from} has ended, and the question about ${name} with it. If your answer was not saved before, its money is not in your totals.`;
    const ids = result.bank?.accounts.map(({ account_id }) => account_id);
    // Those that had only this account left, not those that had an answer of their own.
    const others = settledBy(bank.possible_copies, copy, sameAs?.id).filter(
      ({ id }) => ids?.includes(id),
    );
    if (result.state === "answered") others.push(...elsewhere);
    const also = alsoAdded(others);
    if (result.state === "settled")
      return `The question about ${name} is no longer open. Check your accounts below to see how it was settled.${also}`;
    const active = result.bank.state === "active";
    if (sameAs && !sameAs.readOnly)
      return `Added ${name}, which takes over from ${nameAmong(sameAs, accounts ?? [])}. The one you typed in is archived now, and its history stays. Your bank’s balance arrives ${
        active ? "with the next update" : "once the bank below works again"
      }.${also}`;
    return sameAs
      ? `${nameAmong(sameAs, accounts ?? [])} goes on with the new updates from ${from}. ${
          active
            ? "The next one is on its way."
            : "They start once the bank below works again."
        }${also}`
      : `Added ${name} as a different account. Its history arrives ${
          active ? "with the next update" : "once the bank below works again"
        }.`;
  }

  const open = (banks ?? []).flatMap((bank) => bank.possible_copies);

  const forget = (copy: Copy) =>
    setAsked((rows) => rows.filter((row) => row.copy.id !== copy.id));

  async function answerCopy(mine: Asked) {
    const { bank, copy, sameAs } = mine;
    begin(null);
    forget(copy);
    setAsked((rows) => [...rows, mine]);
    setBusy(true);
    const result = await source.answerCopy(bank.id, copy, sameAs?.id ?? null);
    setBusy(false);
    if (source.mayTurnUp()) watch();
    if (result.state === "stopped") {
      // Only one that may still get through is waited for.
      if (!result.late) forget(copy);
      setMessage({ id: copy.id, text: result.message });
    } else {
      if (result.state === "answered") put(result.bank);
      forget(copy);
      finishWith(answered(mine, result));
      // Questions of other banks may be settled too.
      if (result.state === "answered" && !mine.elsewhere.length) return;
    }
    read().catch(ignoreEnded);
  }

  const changedAnswer = (copy: Copy, changing: boolean) =>
    `Your answer about ${copyName(copy)} is changed. Your accounts and totals follow it ${changing ? "in a few minutes" : "now"}.`;

  /** The question stays on screen until the new answer is saved. */
  async function changeAnswer(
    bank: Bank,
    copy: Copy,
    sameAs: ManualAccountRecord | null,
  ) {
    begin({ kind: "answer", id: bank.id, copy: copy.id });
    setBusy(true);
    const result = await source.changeAnswer(bank.id, copy, sameAs?.id ?? null);
    setBusy(false);
    if (source.mayTurnUp()) watch();
    if (result.state === "answered") {
      put(result.bank);
      const now = result.bank.answered_copies.find(({ id }) => id === copy.id);
      // Those are settled with it, unless the worker still has to carry it out.
      const others = now?.changing ? [] : settledBy(open, copy, sameAs?.id);
      finishWith(
        changedAnswer(copy, now?.changing ?? false) + alsoAdded(others),
      );
      if (!others.length) return;
    } else if (result.state === "stopped") {
      if (result.late)
        setTask({
          kind: "answer",
          id: bank.id,
          copy: copy.id,
          sent: sameAs?.id ?? null,
        });
      setMessage({ id: copy.id, text: result.message });
    } else finishWith(NO_CHANGE);
    read().catch(ignoreEnded);
  }

  // The new answer got through late, or the bank settled it while the question was open.
  const settled =
    task?.kind === "answer" &&
    !busy &&
    banks &&
    (!reopened ||
      (reopened.copy.same_as === task.sent && !reopened.copy.change_is_late));
  const settleChange = useEffectEvent(() => {
    // A question that is gone has taken the focus with it.
    const focus = reopened
      ? !!questionRefs.current
          .get(reopened.copy.id)
          ?.contains(document.activeElement)
      : document.activeElement === document.body;
    finishWith(
      reopened
        ? changedAnswer(reopened.copy, reopened.copy.changing)
        : NO_CHANGE,
      focus,
    );
  });
  useEffect(() => {
    if (!settled) return;
    const timer = setTimeout(() => settleChange());
    return () => clearTimeout(timer);
  }, [settled]);

  // An answer that got through late takes its question away. Whatever the owner does
  // meanwhile comes first.
  const late =
    busy || task || way === "bank" || !banks
      ? undefined
      : asked.find(({ bank, copy, sameAs }) =>
          whatBecame(banks, bank.id, copy, sameAs?.id ?? null),
        );
  const settleAnswer = useEffectEvent((mine: Asked) => {
    const { bank, copy, sameAs } = mine;
    const result = whatBecame(banks ?? [], bank.id, copy, sameAs?.id ?? null);
    if (!result) return;
    const focus = !!questionRefs.current
      .get(copy.id)
      ?.contains(document.activeElement);
    const text = answered(mine, result);
    flushSync(() => {
      forget(copy);
      setMessage((shown) => (shown?.id === copy.id ? null : shown));
      // What was said about another answer just before stays.
      setDone((said) => (said ? `${said} ${text}` : text));
    });
    if (focus) doneRef.current?.focus();
  });
  useEffect(() => {
    if (!late) return;
    let current = true;
    queueMicrotask(() => {
      if (current) settleAnswer(late);
    });
    return () => {
      current = false;
    };
  }, [late]);

  // One that was answered stays on screen until its outcome is known.
  const questions = (banks ?? []).flatMap((bank) => {
    const open = bank.possible_copies;
    const waiting = asked
      .filter((row) => row.bank.id === bank.id)
      .map(({ copy }) => copy)
      .filter(({ id }) => !open.some((copy) => copy.id === id));
    return [...open, ...waiting]
      .toSorted((a, b) => (a.id < b.id ? -1 : 1))
      .map((copy) => ({ bank, copy }));
  });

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

  const none = accounts && !accounts.some(({ archivedAt }) => !archivedAt);
  // With nothing on the page yet, the question is what it shows.
  const first = none && visible?.length === 0;
  const asking = way === "ask" || (way === null && first);
  // While the banks load at first, the page may still turn out to be empty.
  const canAdd = accounts && !(none && banks === undefined && !failed);
  const fromBanks = (accounts ?? []).filter(
    ({ readOnly, archivedAt }) => readOnly && !archivedAt,
  );
  // The panel that connects a bank tells about its own sign-in.
  const mayConnect = way !== "bank" && source.mayConnect();
  const noBanks = visible
    ? !visible.length && !done && !questions.length && !reopened && !mayConnect
    : // Without a sign of a bank, the first load doesn't announce any.
      banks === undefined && !failed && !none && !fromBanks.length;

  // An account can wait for the answer to a question, which comes first.
  const [offer] =
    task || way === "bank" || questions.length
      ? []
      : (visible ?? [])
          .filter(({ id }) => known && !known.includes(id))
          .map((bank) => ({
            bank,
            holding: accountsOf(bank, accounts).filter(isInvestment),
          }))
          .filter(({ bank, holding }) => canShare(bank, holding.length > 0));

  const count = links ? (
    <p className="mt-1 px-2 text-sm leading-6 text-muted sm:px-0">
      {linksUsed(links)}
      {noneLeft(links)
        ? ". You can still add accounts by hand or from a file."
        : ""}
    </p>
  ) : null;

  return (
    <>
      {canAdd && way === null && !first ? (
        // Beside the page's title, and below the scene on phones.
        <div className="flex *:grow sm:absolute sm:right-0 sm:bottom-full sm:pb-5 sm:*:grow-0">
          <button
            ref={addRef}
            type="button"
            onClick={() => show("ask")}
            className={PRIMARY_BUTTON_CLASS}
          >
            <Plus size={16} aria-hidden />
            Add account
          </button>
        </div>
      ) : null}
      {asking ? (
        <AddChoice
          headingRef={askRef}
          notBank={
            !banks
              ? banks === null
                ? "Not possible, because your banks could not be loaded. Try that again below first."
                : "Not possible until your banks have loaded."
              : busy
                ? "Not possible until the change to your bank is done."
                : links && noneLeft(links)
                  ? NONE_LEFT
                  : null
          }
          onFocus={() => setWay((open) => open ?? "ask")}
          onPick={show}
          onCancel={first ? undefined : () => show(null)}
        />
      ) : null}
      {accounts ? (
        <AddByHand
          way={way === "file" || way === "type" ? way : null}
          accounts={accounts.filter((row) => !row.readOnly && !row.archivedAt)}
          // Only accounts of a bank that is over can be archived.
          bankAccounts={{
            read: fromBanks.some(({ archivable }) => !archivable),
            ended: fromBanks.some(({ archivable }) => archivable),
          }}
          onCreateAccount={onCreateAccount}
          onSaved={(message) => {
            setWay(null);
            onSaved(message);
          }}
          onBack={() => show("ask")}
          onClose={() => show(null)}
        />
      ) : null}
      {way === "bank" && banks ? (
        <ConnectBank
          source={source}
          banks={banks}
          back={<BackToWays locked={busy} onBack={() => leaveConnect("ask")} />}
          onBusy={setBusy}
          onDuplicate={read}
          onUnsure={() => {
            expectBank();
            watch();
          }}
          onConnected={(bank) => {
            expectBank();
            put(bank);
            finishWith(`${bankName(bank)} is connected.`);
            // One more link is used.
            read().catch(ignoreEnded);
          }}
          onNoneLeft={() => {
            read().catch(ignoreEnded);
          }}
          onRepair={(id) => {
            repair(id).catch(ignoreEnded);
          }}
          onClose={() => leaveConnect(null)}
        />
      ) : null}
      {/* Banks that are over have no tile, but their links stay used. */}
      {noBanks && links?.used ? count : null}
      <section
        hidden={noBanks}
        aria-labelledby="banks-heading"
        className="min-w-0"
      >
        <h2
          id="banks-heading"
          className="mt-2 px-2 text-2xl font-extrabold tracking-tight sm:mt-4 sm:px-0"
        >
          Your banks
        </h2>
        {noBanks ? null : count}

        <p
          ref={doneRef}
          role="status"
          tabIndex={-1}
          className={
            done
              ? "mt-3 rounded-2xl border border-action bg-white px-4 py-3 text-sm leading-6 text-ink wrap-anywhere focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
              : "sr-only"
          }
        >
          {done}
        </p>

        {offer ? (
          <OfferInvestments
            key={offer.bank.id}
            bank={offer.bank}
            accounts={offer.holding.map(({ name }) => name)}
            locked={busy}
            onShare={() => share(offer.bank)}
            onClose={() => {
              settleNew(offer.bank.id);
              headings.current.get(offer.bank.id)?.focus();
            }}
          />
        ) : null}

        {questions.length ? (
          <div className="mt-5 space-y-4">
            {questions.map(({ bank, copy }) => (
              <CopyQuestion
                key={copy.id}
                bank={bank}
                copy={copy}
                open={open}
                accounts={accounts}
                locked={busy}
                problem={message?.id === copy.id ? message.text : null}
                articleRef={(article) => {
                  if (article) questionRefs.current.set(copy.id, article);
                  else questionRefs.current.delete(copy.id);
                }}
                onAnswer={(sameAs) =>
                  answerCopy({
                    bank,
                    copy,
                    sameAs,
                    elsewhere: settledBy(open, copy, sameAs?.id).filter(
                      (other) => !bank.possible_copies.includes(other),
                    ),
                  }).catch(ignoreEnded)
                }
              />
            ))}
          </div>
        ) : null}

        {reopened ? (
          <div className="mt-5">
            <CopyQuestion
              key={reopened.copy.id}
              bank={reopened.bank}
              copy={reopened.copy}
              open={open}
              before={reopened.copy}
              articleRef={(article) => {
                const { id } = reopened.copy;
                if (article) questionRefs.current.set(id, article);
                else questionRefs.current.delete(id);
              }}
              accounts={accounts}
              locked={busy}
              problem={message?.id === reopened.copy.id ? message.text : null}
              onAnswer={(sameAs) =>
                changeAnswer(reopened.bank, reopened.copy, sameAs).catch(
                  ignoreEnded,
                )
              }
              onClose={() => {
                begin(null);
                headings.current.get(reopened.bank.id)?.focus();
              }}
            />
          </div>
        ) : null}

        <div className="mt-5">
          {banks === undefined ? (
            <Loading name="Banks" />
          ) : !visible ? (
            <Retry name="Your banks" retry={retry} />
          ) : visible.length ? (
            <div
              className={`grid grid-cols-1 gap-4 has-[article_article_[aria-expanded=true]]:items-start ${columns[Math.min(visible.length, 3) - 1]} ${task && "id" in task && task.kind !== "answer" ? "items-start" : ""}`}
            >
              {visible.map((bank) => {
                const mine = accountsOf(bank, accounts);
                const at = task && "id" in task && task.id === bank.id;
                return (
                  <BankCard
                    key={bank.id}
                    bank={bank}
                    links={links}
                    accounts={mine}
                    renderAccount={renderAccount}
                    holdsInvestments={mine.some(isInvestment)}
                    headingRef={(heading) => {
                      if (heading) headings.current.set(bank.id, heading);
                      else headings.current.delete(bank.id);
                    }}
                    locked={busy}
                    repairing={at && task.kind === "repair" ? task.step : null}
                    message={message?.id === bank.id ? message.text : null}
                    answers={answers(bank)}
                    disconnect={
                      at && task.kind === "disconnect"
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
                      at && task.kind === "share" ? sharePanel(bank) : null
                    }
                    onRepair={() => {
                      repair(bank.id).catch(ignoreEnded);
                    }}
                    onShare={() => share(bank)}
                    onChangeAnswer={(copy) =>
                      begin({ kind: "answer", id: bank.id, copy })
                    }
                    onStopRepair={() => stopRef.current?.abort()}
                    onDisconnect={() =>
                      begin({ kind: "disconnect", id: bank.id })
                    }
                  />
                );
              })}
            </div>
          ) : mayConnect ? (
            <p className={`${TILE_CLASS} leading-7 text-muted`}>
              Your last bank sign-in may still finish. The bank then appears
              here by itself.
            </p>
          ) : null}
        </div>
      </section>
    </>
  );
}
