"use client";

import { ChevronLeft, ChevronRight, Maximize2, X } from "lucide-react";
import {
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { palette } from "../../palette";
import { wentOnFrom } from "../focus";
import { useCategories } from "../category-list";
import { usualMonth, type Alert } from "../overview/alert-model";
import type { AccountNames } from "../overview/coverage";
import { money } from "../overview/format";
import { ledgerLink } from "../overview/period";
import { BigAmount } from "../overview/tile";
import { MonthRecap } from "../recap/recap";
import { Retry } from "../report";
import { amountDirection } from "../transactions/transactions.format";
import { PeriodSummary, SpendingByPeriod } from "../spending/history";
import { TopMerchants } from "../spending/merchants";
import { RankedSpending } from "./ranked";
import { Compare, Flow } from "./charts";
import {
  categoryLine,
  comparison,
  flow,
  goesOn,
  incomeBefore,
  intervalOf,
  magnitude,
  opening,
  standing,
  totals,
  type Interval,
  type Recap,
  type Recaps,
  type Target,
  periodName,
  suffix,
  type Line,
  type Period,
} from "./model";
import { rememberSelection, returningSelection } from "./return";
import { Panel, type Watch } from "./panel";
import { Choices, PeriodBar } from "./period-bar";
import { Pending, useAnswers, type Source } from "./requests";
import { Changes, Headline, Lists, Ribbons } from "./statement";
export type { Source } from "./requests";

/** Undefined while they load, and null when they could not be loaded. */
type KnownRecaps = {
  answer?: Recaps | null;
  of?: number;
  last?: { value: Recaps | null; of: number };
  behind?: boolean;
  retry?: () => void;
};

type Breakdown = Awaited<ReturnType<Source["loadBreakdown"]>>;
/** While only one of the two was read again, both as they were before. */
function together(
  read: Pick<
    ReturnType<typeof useAnswers<Breakdown>>,
    "answer" | "of" | "last" | "behind"
  >,
  recaps?: KnownRecaps,
) {
  const { answer, of, last } = read;
  const now = { answer, of, recaps };
  if (!recaps?.answer || recaps.of === undefined || !answer) return now;
  if (of > recaps.of && !recaps.behind && last?.value && last.of === recaps.of)
    return { ...now, answer: last.value, of: last.of };
  const before = recaps.last;
  if (recaps.of > of && !read.behind && before?.value && before.of === of)
    return { ...now, recaps: { ...recaps, answer: before.value, of } };
  return now;
}

const round =
  "grid size-[44px] shrink-0 place-items-center rounded-full bg-on-ink-control";
export function useCashFlow(
  source: Source,
  {
    alerts = [],
    returnTo = "Overview",
    accounts = null,
    recaps,
    version,
  }: {
    alerts?: Alert[];
    returnTo?: string;
    accounts?: AccountNames;
    recaps?: KnownRecaps;
    /** A new one reads the figures again. */
    version?: number;
  } = {},
) {
  const [target, setTarget] = useState<Target>();
  const returnFocus = useRef<() => void>(() => button.current?.focus());
  const button = useRef<HTMLButtonElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(
    () =>
      typeof window !== "undefined" &&
      !!history.state?.cashFlow &&
      !!returningSelection(source),
  );
  const closing = useRef(false);
  useLayoutEffect(() => {
    if (open) {
      dialog.current?.showModal();
      dialog.current?.scrollTo(0, 0);
    }
  }, [open]);
  useEffect(() => {
    function restore(event: PopStateEvent) {
      if (event.state?.cashFlow) {
        closing.current = false;
        setOpen(true);
        return;
      }
      if (!dialog.current?.open && !closing.current) return;
      dialog.current?.close();
      setOpen(false);
      closing.current = false;
      returnFocus.current();
    }
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, []);
  function show(next?: Target, focus = () => button.current?.focus()) {
    setTarget(next);
    returnFocus.current = focus;
    // Omitting the URL lets Next copy its router state without starting a navigation.
    if (!history.state?.cashFlow) history.pushState({ cashFlow: true }, "");
    setOpen(true);
  }
  function close() {
    if (closing.current) return;
    closing.current = true;
    history.back();
  }
  return {
    show,
    expand: (
      <button
        ref={button}
        className={
          round +
          " -my-2 self-center focus-visible:outline-2 focus-visible:outline-offset-2"
        }
        aria-label="Expand cash flow"
        aria-haspopup="dialog"
        onClick={() => show()}
      >
        <Maximize2 size={19} />
      </button>
    ),
    dialog: (
      <dialog
        aria-label="Cash flow"
        ref={dialog}
        className="m-0 h-dvh max-h-none w-full max-w-none overflow-y-auto overscroll-contain p-0"
        style={{
          background: palette.ink,
          padding:
            "env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)",
        }}
        onCancel={(e) => {
          e.preventDefault();
          close();
        }}
        onClose={() => {
          // Late, after it was opened again.
          if (dialog.current?.open) return;
          // Browsers can close it without asking, when Escape is pressed twice.
          setOpen(false);
          if (history.state?.cashFlow) close();
        }}
      >
        {open && (
          <View
            source={source}
            close={close}
            returnTo={returnTo}
            target={target}
            alerts={alerts}
            accounts={accounts}
            recaps={recaps}
            version={version}
          />
        )}
      </dialog>
    ),
  };
}

/** The figure of the full screen view, where Compare is about spending. */
function FullHeadline({ p, compare }: { p?: Period; compare: boolean }) {
  const before = p && comparison(p);
  if (compare && !before) return <p>Nothing earlier to compare with.</p>;
  if (!p || p.net === null) return <p>No transactions</p>;
  const change = compare ? p.before?.change : null;
  const amount = change ?? p.net;
  const direction = amountDirection(amount);
  const description = compare
    ? (direction === "none"
        ? "the same as "
        : direction === "out"
          ? "less spent than "
          : "more spent than ") + before?.name
    : direction === "out"
      ? "more out than in"
      : "kept";
  return (
    <>
      <BigAmount
        amount={magnitude(amount)}
        className="text-[clamp(2.75rem,5vw,4rem)] [animation:none]!"
      />
      <p className="mt-1 text-[1.0625rem] text-muted">{description}</p>
    </>
  );
}

/** Two that were asked for together are not further apart, in milliseconds. */
const SAME_TIME = 30_000;
const intervals = ["month", "quarter", "year"] as const;
const tile = "min-w-0 rounded-[1.75rem] bg-white p-5 sm:p-7";

export function View({
  coverage,
  returnTo,
  section,
  source,
  close,
  target,
  alerts,
  watch,
  accounts = null,
  recaps: readRecaps,
  latestRecap = false,
  show,
  version,
  now,
}: {
  target?: Target;
  alerts: Alert[];
  /** Left out where nothing can be saved. */
  watch?: Watch;
  source: Source;
  close?: () => void;
  returnTo?: string;
  section?: "Spending" | "Cash flow";
  accounts?: AccountNames;
  /** Left out where nobody asks for them. */
  recaps?: KnownRecaps;
  /** Opens on the newest finished month instead of the newest one. */
  latestRecap?: boolean;
  /** Opens a period full screen. */
  show?: (target: Target, focus: () => void) => void;
  /** A new one reads the figures again, with the old ones on screen until then. */
  version?: number;
  /** Below the figures. Without a period there are no transactions yet. */
  coverage?: (period: Period | undefined, asOf?: string) => ReactNode;
  /** Spending of this month only, without a choice of period. */
  now?: {
    /** Undefined while it loads, and null where it could not be loaded. */
    month?: string | null;
    /** When the scene was worked out. */
    asOf?: string;
    /** The amount in the scene. */
    known?: string | null;
    scene: (period?: Period) => ReactNode;
  };
}) {
  const [saved] = useState(() => {
    const value = returningSelection(source);
    return value?.section === section && !target ? value : undefined;
  });
  const [chosenInterval, setIntervalName] = useState<Interval>(
    saved?.interval ?? (target ? intervalOf(target.period) : "month"),
  );
  // Periods are kept by name, because an import can add earlier and later ones.
  const [cursor, setCursor] = useState<string>();
  const [picked, setPicked] = useState(saved?.now?.picked);
  const [previous, setPrevious] = useState<{
    periods: Period[];
    period: Period;
    asOf: string;
    interval: Interval;
    recap?: Recap;
    missing: string[];
    empty: string[];
    known: boolean;
    unchecked: boolean;
    held?: { compare: boolean; waiting: boolean };
  }>();
  const [comparing, setCompare] = useState(target?.compare ?? false);
  const [opened, setPanel] = useState<Line>();
  const spending = section === "Spending";
  const paged = section === "Cash flow";
  const [toRecap, setToRecap] = useState(latestRecap);
  const interval = now ? "month" : chosenInterval;
  const shownIn = section + (now ? " now" : "");
  const [lastShown, setLastShown] = useState(shownIn);
  if (lastShown !== shownIn) {
    setLastShown(shownIn);
    setToRecap(false);
    setPanel(undefined);
  }
  const categories = useCategories();
  const root = useRef<HTMLDivElement>(null);
  const select = useRef<HTMLSelectElement>(null);
  const read = useAnswers(
    interval,
    () => source.loadBreakdown(interval),
    version,
  );
  const { behind, reading, again, retry } = read;
  const { answer, of, recaps } = together(read, readRecaps);
  const periods: Period[] = answer?.periods ?? [];
  const [initial, setInitial] = useState(target ?? saved);
  const newest = recaps?.answer?.months[0];
  if (toRecap && recaps?.answer) {
    setToRecap(false);
    if (newest) {
      setIntervalName("month");
      setInitial({ period: newest.month, compare: false });
    }
  }
  if (
    saved &&
    initial === saved &&
    (section !== saved.section || !now !== !saved.now)
  ) {
    // Someone went on to another view before it was there. History keeps its period.
    setInitial(undefined);
    if (now) setPicked(saved.period);
  }
  // What a link asked for waits while this month is shown, which has no other period.
  else if (initial && answer && (!now || initial === saved)) {
    const start = opening(periods, initial, categories);
    setInitial(undefined);
    if (!now) setPicked(periods[start.index]?.period);
    setCompare(start.compare);
    setPanel(start.panel);
    setCursor(
      start.cursor === undefined ? undefined : periods[start.cursor].period,
    );
  }
  const placeOf = (label?: string) =>
    label ? periods.findIndex(({ period }) => period === label) : -1;
  const chosen = placeOf(picked);
  const at = now
    ? placeOf(now.month ?? answer?.as_of.slice(0, 7))
    : chosen < 0
      ? periods.length - 1
      : chosen;
  const p = periods[at];
  // Both are read again when someone comes back. If only one arrives, or the month
  // has changed since, they can be about different transactions. Two old ones still
  // belong together.
  const apart =
    ((behind || recaps?.behind) && of !== recaps?.of) ||
    (!!recaps?.answer &&
      !!answer &&
      recaps.answer.as_of.slice(0, 7) < answer.as_of.slice(0, 7));
  // One of them is still on its way, so nothing can be said with the other one yet.
  const coming =
    !!recaps?.answer &&
    recaps.of !== undefined &&
    of !== recaps.of &&
    !behind &&
    !recaps.behind;
  const recapped = !recaps?.answer
    ? recaps?.answer
    : apart
      ? null
      : coming
        ? undefined
        : recaps.answer;
  const stood = p
    ? standing(p, recapped)
    : {
        recap: undefined,
        before: undefined,
        missing: [],
        empty: [],
        known: false,
        comparable: false,
      };
  const { recap, before, missing, empty } = stood;
  /** Whether finished months are in it, which can have gaps that only a recap knows. */
  const reviewed = !!p && (interval !== "month" || !goesOn(p, answer!.as_of));
  const unchecked = reviewed && recapped === null;
  const known = stood.known && !unchecked;
  const asking = !!recaps && (coming || recaps.answer === undefined);
  // Without the recaps nobody knows whether the month before has a gap.
  const comparable = stood.comparable && recapped !== null;
  // Keep the last named result above the loading status until the new one arrives.
  const result = answer
    ? {
        periods,
        period: p,
        asOf: answer.as_of,
        interval,
        recap,
        missing,
        empty,
        known,
        unchecked,
      }
    : now
      ? undefined
      : previous;
  // The full screen view says itself that there is nothing to compare with.
  const canCompare =
    comparable || (!paged && (!p || (known && comparison(p) === null)));
  const compare = !spending && comparing && canCompare;
  const waiting =
    !spending && asking && !!p && (reviewed || toRecap || comparing);
  // What is kept on screen stays as it was, also what it did not say.
  const held = answer ? { compare, waiting } : previous?.held;
  const sides =
    p && !compare && !spending ? flow(p, categories) : { left: [], right: [] };
  // The rows of a group can have changed since it was opened.
  const panel = opened?.items
    ? [...sides.left, ...sides.right].find(({ key }) => key === opened.key)
    : opened;
  const unreviewed =
    (!spending || panel || (!now && unchecked)) && p && recapped === null
      ? () => {
          if (behind) again();
          recaps?.retry?.();
        }
      : undefined;
  // Once, when what was open or asked for is on screen.
  const focused = useRef(false);
  const loading = waiting || (!!now && now.month === undefined);
  useLayoutEffect(() => {
    if (
      focused.current ||
      initial ||
      loading ||
      (!saved && !(target && window.matchMedia("(width < 700px)").matches))
    )
      return;
    focused.current = true;
    const back = root.current?.querySelector<HTMLButtonElement>("[data-back]");
    // The dialog itself takes focus on opening. On the page, leave anyone
    // who moved to a calendar control while the breakdown loaded there.
    if (back && !wentOnFrom(section ? back : root.current)) back.focus();
  }, [initial, loading, target, saved, section]);
  const key = panel?.category;
  const moved = placeOf(cursor);
  const detailIndex = key && moved >= 0 ? moved : at;
  const detail = periods[detailIndex];
  const vendors = useAnswers(
    key && detail?.spending != null ? detail.period + ":" + key : undefined,
    () => source.loadVendors(detail.period, key!),
    version,
  );
  const paid = useAnswers(
    spending && p && p.spending !== null ? p.period : undefined,
    async () => (await source.loadMerchants?.(p.period)) ?? null,
    version,
  );
  // Older ones would not add up with the spending beside them.
  const merchants =
    !paid.answer || paid.of === of
      ? paid
      : paid.last?.value && paid.last.of === of
        ? { ...paid, answer: paid.last.value }
        : {
            // One of the two could not be read again, or is still on its way.
            answer: behind || paid.behind ? null : undefined,
            retry() {
              if (behind) again();
              paid.retry();
            },
          };
  // The scene can be read again by itself, and then this is from before.
  const outrun =
    !!now?.asOf &&
    !!answer &&
    Date.parse(now.asOf) - Date.parse(answer.as_of) > SAME_TIME;
  const lastMonth =
    !!now?.month && !!answer && answer.as_of.slice(0, 7) < now.month;
  const differs =
    now?.known != null && Number(p?.spending ?? NaN) !== Number(now.known);
  const caughtUp = useRef<string>(undefined);
  useEffect(() => {
    if (!outrun || !(lastMonth || differs) || reading || behind) return;
    // Once for each, because an answer can come from a cache.
    if (caughtUp.current === now?.asOf) return;
    caughtUp.current = now?.asOf;
    retry();
  });
  const group = key
    ? [...sides.left, ...sides.right].find((row) =>
        row.items?.some((item) => item.key === key),
      )
    : undefined;
  const selected = group?.key ?? panel?.key;

  function goTo(period: string) {
    setToRecap(false);
    setPanel(undefined);
    setPicked(period);
  }
  /** Until the periods of another length are there. */
  function keepShown() {
    if (result?.period) setPrevious({ ...result, period: result.period, held });
  }
  function changeInterval(value: Interval) {
    if (value === interval) return;
    setPanel(undefined);
    setToRecap(false);
    keepShown();
    setPicked(undefined);
    setInitial(undefined);
    setIntervalName(value);
  }
  function changeView(name: "Flow" | "Compare") {
    setPanel(undefined);
    setCompare(name === "Compare");
  }
  function openRecap(month: string) {
    setPanel(undefined);
    keepShown();
    setIntervalName("month");
    setInitial({ period: month, compare: false });
    select.current?.focus({ preventScroll: true });
    select.current?.scrollIntoView({ block: "center" });
  }
  function focus(selector: string) {
    root.current?.querySelector<HTMLButtonElement>(selector)?.focus();
  }
  function pick(line: Line) {
    setToRecap(false);
    setCursor(undefined);
    if (line.key === panel?.key || (line.key === group?.key && line.items)) {
      setPanel(undefined);
      return;
    }
    setPanel(
      line.category
        ? categoryLine(
            line.category === "uncategorized" ? null : line.category,
            line.amount,
            categories,
          )
        : line,
    );
    // On a phone the panel hides the chart, and an entry of a list replaces the list.
    if (section || panel?.items || window.matchMedia("(width < 700px)").matches)
      requestAnimationFrame(() => focus("[data-back]"));
  }
  function back() {
    setPanel(group);
    requestAnimationFrame(() => {
      const target = group ? "data-item" : "data-line";
      const button = Array.from(
        root.current?.querySelectorAll<HTMLButtonElement>(`[${target}]`) ?? [],
      ).find(
        (row) =>
          row.getAttribute(target) === (key ?? selected) &&
          row.getClientRects().length,
      );
      if (button) button.focus();
      else if (section) select.current?.focus();
      else focus("[aria-pressed=true]");
    });
  }
  const remember = (what: { category?: string; selected?: string } = {}) =>
    rememberSelection(source, {
      interval: chosenInterval,
      section,
      now: now && { picked },
      from: returnTo,
      opened: target?.period ?? saved?.opened,
      compare,
      period: p.period,
      selected: p.period,
      ...what,
    });
  // Undefined while the recaps are asked for.
  const detailComparable =
    detail && !asking
      ? standing(detail, recapped).comparable && recapped !== null
      : undefined;
  const detailPanel = panel && answer && detail && (
    <div
      className={
        "on-ink w-full min-w-0 " +
        (spending ? "" : "min-[700px]:w-[clamp(288px,38%,300px)]")
      }
    >
      <Panel
        line={panel}
        usual={usualMonth(alerts, interval, detail.period, panel.key)}
        asOf={answer.as_of}
        onOpen={source.openTransactions}
        remember={() => remember({ category: key, selected: detail.period })}
        periods={periods}
        end={at}
        at={detailIndex}
        comparable={detailComparable}
        compare={compare && !!detailComparable}
        pick={pick}
        back={back}
        jump={(index) => setCursor(periods[index].period)}
        watch={watch}
        {...vendors}
      />
    </div>
  );
  const main = "min-w-0 flex-1 " + (panel ? "max-[700px]:hidden" : "");
  /** The amounts by name, where ribbons would show something that isn't known. */
  function lists(period: Period) {
    const last = new Date(period.end);
    last.setUTCDate(last.getUTCDate() - 1);
    const link = ledgerLink(
      { dateFrom: period.start, dateTo: last.toISOString().slice(0, 10) },
      source.openTransactions,
      "income",
    );
    // It shows one category, which is not all income when an own one counts as that too.
    const all = !categories.some(({ own }) => own === "income");
    return (
      <Lists
        {...sides}
        incomeLink={
          all
            ? {
                href: link.href,
                onNavigate: () => {
                  remember();
                  link.onNavigate?.();
                },
              }
            : undefined
        }
        selected={selected}
        pick={pick}
      />
    );
  }

  if (paged) {
    const bands = p && known && !compare ? totals(p) : null;
    return (
      <>
        <div>
          <PeriodBar
            ref={select}
            periods={result?.periods ?? []}
            at={result?.period ? result.periods.indexOf(result.period) : -1}
            asOf={result?.asOf ?? ""}
            interval={result?.interval ?? interval}
            busy={answer === undefined ? interval : undefined}
            still={!answer}
            none={
              answer
                ? "No transactions"
                : answer === null
                  ? "Not available"
                  : "Loading…"
            }
            onPick={goTo}
            onInterval={changeInterval}
          >
            {comparable && !asking && (
              <Choices
                strong
                label="View"
                values={["Flow", "Compare"] as const}
                value={compare ? "Compare" : "Flow"}
                onChoose={changeView}
              />
            )}
          </PeriodBar>
          <section
            aria-label="Cash flow"
            className={
              "ink-tile rounded-[1.75rem] " +
              (answer && !waiting ? "" : "min-h-112")
            }
          >
            <div
              ref={root}
              className="on-ink flex flex-col gap-5 p-5 wrap-anywhere sm:p-7 [&_button:focus-visible]:outline-2 [&_button:focus-visible]:outline-offset-2"
            >
              <p aria-live="polite" className="sr-only">
                {result?.period && periodName(result.period.period)}
              </p>
              {!answer || waiting ? (
                <Pending failed={answer === null} retry={retry} />
              ) : !p ? (
                <p>Posted transactions will appear here.</p>
              ) : (
                <>
                  <Headline
                    period={p}
                    asOf={answer.as_of}
                    recap={recap}
                    missing={missing}
                    empty={empty}
                    known={known}
                    unchecked={unchecked}
                    accounts={accounts}
                    numbers={bands?.exact ? "phone" : "always"}
                    action={
                      bands &&
                      show && (
                        <button
                          type="button"
                          className={round + " self-start max-[700px]:hidden"}
                          aria-label="Expand cash flow"
                          aria-haspopup="dialog"
                          onClick={({ currentTarget }) =>
                            show({ period: p.period, compare: false }, () =>
                              currentTarget.focus(),
                            )
                          }
                        >
                          <Maximize2 size={19} />
                        </button>
                      )
                    }
                  />
                  {p.net !== null && (
                    <div className="flex items-start gap-[min(3vw,40px)]">
                      <div className={main + " space-y-5"}>
                        {compare ? (
                          <Changes
                            key={p.period}
                            period={p}
                            asOf={answer.as_of}
                            income={incomeBefore(p, periods[at - 1], recap)}
                            selected={selected}
                            pick={pick}
                          />
                        ) : (
                          <>
                            {bands && <Ribbons {...bands} />}
                            {lists(p)}
                          </>
                        )}
                      </div>
                      {detailPanel}
                    </div>
                  )}
                </>
              )}
            </div>
          </section>
          {p && newest && goesOn(p, answer!.as_of) && (
            <button
              type="button"
              className="mt-2 inline-flex min-h-11 items-center gap-1 rounded-xl px-2 font-bold text-action focus-visible:outline-2 focus-visible:outline-offset-2"
              onClick={() => openRecap(newest.month)}
            >
              View {periodName(newest.month, true)} recap
              <ChevronRight aria-hidden size={18} />
            </button>
          )}
        </div>
        {recap && !compare && !waiting && show && (
          <MonthRecap
            key={recap.month}
            recap={recap}
            before={before}
            show={show}
            onOpen={source.openTransactions}
            remember={() => remember()}
          />
        )}
        {unreviewed && <Retry name="Monthly recap" retry={unreviewed} />}
        {answer && coverage?.(detail, answer.as_of)}
      </>
    );
  }

  if (spending) {
    // An older answer than that of the scene would contradict it.
    const old =
      behind &&
      outrun &&
      (!p ||
        (p.spending !== null &&
          now.known != null &&
          Number(p.spending) !== Number(now.known)));
    const pending = !answer || loading || old || lastMonth;
    const known = result?.period;
    const label =
      p &&
      periodName(p.period, !!now) +
        (goesOn(p, answer!.as_of) ? " so far" : p.partial ? " · Partial" : "");
    // Some accounts can be known for longer than the amount in the scene goes.
    const beyond =
      now &&
      p?.spending != null &&
      Number(p.spending) !== Number(now.known ?? NaN) &&
      ` · ${money(p.spending)}${now.known && !outrun ? " with newer activity" : ""}`;
    return (
      <div className="space-y-4">
        <section aria-label="Amount spent" className="space-y-3">
          {now ? (
            now.scene(pending ? undefined : p)
          ) : (
            <>
              <PeriodBar
                ref={select}
                periods={result?.periods ?? []}
                at={known ? result.periods.indexOf(known) : -1}
                asOf={result?.asOf ?? ""}
                interval={result?.interval ?? interval}
                busy={answer === undefined ? interval : undefined}
                still={!answer}
                none={
                  answer
                    ? "No transactions"
                    : answer === null
                      ? "Not available"
                      : "Loading…"
                }
                onPick={goTo}
                onInterval={changeInterval}
              />
              {(known || answer === undefined) && (
                <PeriodSummary
                  period={known}
                  asOf={result?.asOf ?? ""}
                  missing={result?.missing ?? []}
                  empty={result?.empty ?? []}
                  unchecked={result?.unchecked}
                  accounts={accounts}
                />
              )}
            </>
          )}
        </section>
        {pending ? (
          <div className={tile + " min-h-80"}>
            <Pending
              name="Spending"
              failed={answer === null || old || (lastMonth && !reading)}
              retry={retry}
            />
          </div>
        ) : !p ? (
          <div className={tile}>
            <p>
              {now && periods.length
                ? "No transactions this month yet."
                : "Posted transactions will appear here."}
            </p>
          </div>
        ) : (
          <>
            {!now && periods.length > 1 && (
              <SpendingByPeriod
                key={interval}
                periods={periods}
                at={at}
                asOf={answer.as_of}
                interval={interval}
                onPick={goTo}
              />
            )}
            {(now || p.spending !== null) && (
              <div
                ref={root}
                className="grid items-start gap-4 wrap-anywhere min-[700px]:grid-cols-[minmax(0,6fr)_minmax(0,5fr)] [&_button:focus-visible]:outline-2 [&_button:focus-visible]:outline-offset-2"
              >
                <section
                  aria-label="Where it went"
                  className={
                    tile +
                    (panel
                      ? " max-[700px]:hidden"
                      : merchants.answer?.merchants.length === 0
                        ? " col-span-full"
                        : "")
                  }
                >
                  <h2 className="text-xl font-bold tracking-tight">
                    Where it went
                  </h2>
                  <p className="mb-2 text-sm leading-6 text-muted">
                    {label}
                    {beyond}
                  </p>
                  <RankedSpending period={p} selected={selected} pick={pick} />
                </section>
                {detailPanel ||
                  (p.spending !== null &&
                    merchants.answer?.merchants.length !== 0 && (
                      <section
                        aria-label="Merchants"
                        className={tile + (merchants.answer ? "" : " min-h-80")}
                      >
                        <h2 className="text-xl font-bold tracking-tight">
                          Top merchants
                        </h2>
                        <p className="mb-1 text-sm leading-6 text-muted">
                          {label}
                        </p>
                        {merchants.answer ? (
                          <TopMerchants
                            key={p.period}
                            merchants={merchants.answer.merchants}
                          />
                        ) : (
                          <Pending
                            name="Top merchants"
                            failed={merchants.answer === null}
                            retry={merchants.retry}
                          />
                        )}
                      </section>
                    ))}
              </div>
            )}
          </>
        )}
        {unreviewed && <Retry name="Monthly recap" retry={unreviewed} />}
        {(answer || now) && coverage?.(detail, answer?.as_of)}
      </div>
    );
  }

  const tabs = (
    <header className="flex items-center justify-between gap-2">
      {(canCompare || waiting) && (
        <div
          role="group"
          aria-label="View"
          className="flex rounded-full bg-on-ink-control p-1"
        >
          {(["Flow", "Compare"] as const).map((name, i) => (
            <button
              key={name}
              aria-pressed={compare === Boolean(i)}
              className="min-h-11 rounded-full px-[16px] text-[0.9375rem] font-bold aria-pressed:bg-paper"
              style={{
                color: compare === Boolean(i) ? palette.ink : palette.white,
              }}
              onClick={() => changeView(name)}
            >
              {name}
            </button>
          ))}
        </div>
      )}
      {close && (
        <button
          aria-label={"Back to " + returnTo}
          className={round + " ml-auto"}
          onClick={close}
        >
          <X size={20} />
        </button>
      )}
    </header>
  );
  return (
    <div
      ref={root}
      className="on-ink mx-auto flex max-w-[1280px] flex-col gap-5 px-[16px] pt-5 pb-12 wrap-anywhere min-[700px]:px-[clamp(16px,4.6vw,64px)] min-[700px]:pt-[clamp(20px,2.4vw,32px)] [&_button:focus-visible]:outline-2 [&_button:focus-visible]:outline-offset-2"
    >
      {tabs}
      <section aria-label="Result">
        <div className="flex flex-wrap items-center justify-between">
          <div className="-ml-3 flex min-h-11 min-w-0 items-center gap-1">
            <button
              aria-label="Earlier"
              className="grid size-11 shrink-0 place-items-center disabled:text-muted"
              disabled={at <= 0 || !answer}
              onClick={() => goTo(periods[at - 1].period)}
            >
              <ChevronLeft size={20} />
            </button>
            <strong
              aria-live="polite"
              className="text-center text-[1.0625rem] font-semibold sm:px-3"
            >
              {result?.period && (
                <>
                  {periodName(result.period.period)}{" "}
                  <span className="font-normal text-muted">
                    {suffix(result.period, result.asOf)}
                  </span>
                </>
              )}
            </strong>
            <button
              aria-label="Later"
              className="grid size-11 shrink-0 place-items-center disabled:text-muted"
              disabled={at >= periods.length - 1}
              onClick={() => goTo(periods[at + 1].period)}
            >
              <ChevronRight size={20} />
            </button>
          </div>
          <div
            role="group"
            aria-label="Period"
            className="flex flex-wrap -ml-2.5"
          >
            {intervals.map((value) => (
              <button
                key={value}
                aria-pressed={(result?.interval ?? interval) === value}
                aria-busy={answer === undefined && interval === value}
                className="min-h-11 rounded-full px-2.5 text-[0.9375rem] text-muted capitalize aria-pressed:font-bold aria-pressed:text-inherit"
                onClick={() => changeInterval(value)}
              >
                {value[0].toUpperCase() + value.slice(1)}
              </button>
            ))}
          </div>
        </div>
        {result &&
          !held?.waiting &&
          (result.period?.net != null && !result.known ? (
            <Headline
              period={result.period}
              asOf={result.asOf}
              recap={result.recap}
              missing={result.missing}
              empty={result.empty}
              known={false}
              unchecked={result.unchecked}
              accounts={accounts}
              numbers="always"
            />
          ) : (
            <FullHeadline p={result.period} compare={!!held?.compare} />
          ))}
      </section>
      {!answer || waiting ? (
        <Pending failed={answer === null} retry={retry} />
      ) : !p ? (
        <p>Posted transactions will appear here.</p>
      ) : (
        <div className="flex items-start gap-[min(3vw,40px)]">
          <div className={main}>
            {compare
              ? p.before && (
                  <Compare
                    key={p.period}
                    period={p}
                    selected={selected}
                    pick={pick}
                  />
                )
              : p.net !== null &&
                (known ? (
                  <Flow {...sides} selected={selected} pick={pick} />
                ) : (
                  lists(p)
                ))}
          </div>
          {detailPanel}
        </div>
      )}
      {unreviewed && <Pending name="Monthly recap" failed retry={unreviewed} />}
    </div>
  );
}
