"use client";

import { ChevronLeft, ChevronRight, Maximize2, X } from "lucide-react";
import {
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import type { components } from "@finance/api-client";
import { palette } from "../../palette";
import { wentOnFrom } from "../focus";
import { useCategories } from "../category-list";
import { usualMonth, type Alert } from "../overview/alert-model";
import { BigAmount } from "../overview/tile";
import { amountDirection } from "../transactions/transactions.format";
import { money } from "../overview/format";
import { RankedFlow, RankedSpending } from "./ranked";
import { Compare, Flow } from "./charts";
import {
  categoryLine,
  comparison,
  flow,
  magnitude,
  opening,
  type Target,
  periodName,
  suffix,
  type Line,
  type Period,
} from "./model";
import { rememberSelection, returningSelection } from "./return";
import { Panel, type Watch } from "./panel";
import { Pending, useAnswers, type Source } from "./requests";
export type { Source } from "./requests";

const round =
  "grid size-[44px] shrink-0 place-items-center rounded-full bg-on-ink-control";
export function useCashFlow(
  source: Source,
  alerts: Alert[] = [],
  returnTo = "Overview",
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
          />
        )}
      </dialog>
    ),
  };
}

function Headline({ p, compare }: { p?: Period; compare: boolean }) {
  const before = p && comparison(p);
  if (compare && !before) return <p>Nothing earlier to compare with.</p>;
  if (!p) return <p>No transactions</p>;
  if (p.net === null) return <p>No transactions</p>;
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

type Interval = components["schemas"]["Interval"];
export function View({
  coverage,
  returnTo,
  section,
  source,
  close,
  target,
  alerts,
  watch,
}: {
  target?: Target;
  alerts: Alert[];
  /** Left out where nothing can be saved. */
  watch?: Watch;
  source: Source;
  close?: () => void;
  returnTo?: string;
  section?: "Spending" | "Cash flow";
  /** Below the figures. Without a period there are no transactions yet. */
  coverage?: (period: Period | undefined, asOf: string) => ReactNode;
}) {
  const [saved] = useState(() => {
    const value = returningSelection(source);
    return value?.section === section && !target ? value : undefined;
  });
  const [interval, setIntervalName] = useState<Interval>(
    saved?.interval ?? "month",
  );
  const [cursor, setCursor] = useState<number>();
  const [index, setIndex] = useState<number>();
  const [previous, setPrevious] = useState<{
    period: Period;
    asOf: string;
    interval: Interval;
  }>();
  const [comparing, setCompare] = useState(target?.compare ?? false);
  const [panel, setPanel] = useState<Line>();
  const spending = section === "Spending";
  const compare = !spending && comparing;
  const [lastSection, setLastSection] = useState(section);
  if (lastSection !== section) {
    setLastSection(section);
    setPanel(undefined);
  }
  const categories = useCategories();
  const root = useRef<HTMLDivElement>(null);
  const { answer, retry } = useAnswers(interval, () =>
    source.loadBreakdown(interval),
  );
  const periods = answer?.periods ?? [];
  const [initial, setInitial] = useState(target ?? saved);
  if (initial && saved && section !== saved.section) setInitial(undefined);
  else if (initial && answer) {
    const start = opening(periods, initial, categories);
    setInitial(undefined);
    setIndex(start.index);
    setCompare(start.compare);
    setPanel(start.panel);
    setCursor(start.cursor);
  }
  useLayoutEffect(() => {
    if (
      initial ||
      (!saved && !(target && window.matchMedia("(width < 700px)").matches))
    )
      return;
    const back = root.current?.querySelector<HTMLButtonElement>("[data-back]");
    // The dialog itself takes focus on opening. On the page, leave anyone
    // who moved to a calendar control while the breakdown loaded there.
    if (back && !wentOnFrom(section ? back : root.current)) back.focus();
  }, [initial, target, saved, section]);
  const at = index ?? periods.length - 1;
  const p = periods[at];
  // Keep the last named result above the loading status until the new one arrives.
  const result = answer
    ? { period: p, asOf: answer.as_of, interval }
    : previous;
  const key = panel?.category;
  const detailIndex = key ? (cursor ?? at) : at;
  const detail = periods[detailIndex];
  const vendors = useAnswers(
    key && detail?.spending != null ? detail.period + ":" + key : undefined,
    () => source.loadVendors(detail.period, key!),
  );
  const sides =
    p && !compare && !spending ? flow(p, categories) : { left: [], right: [] };
  const group = key
    ? [...sides.left, ...sides.right].find((row) =>
        row.items?.some((item) => item.key === key),
      )
    : undefined;
  const selected = group?.key ?? panel?.key;

  function focus(selector: string) {
    root.current?.querySelector<HTMLButtonElement>(selector)?.focus();
  }
  function pick(line: Line) {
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
      else focus("[aria-pressed=true]");
    });
  }
  const tabs = !spending && (
    <header className="flex items-center justify-between gap-2">
      <div
        role="group"
        aria-label="View"
        className="flex rounded-full bg-on-ink-control p-1"
      >
        {["Flow", "Compare"].map((name, i) => (
          <button
            key={name}
            aria-pressed={compare === Boolean(i)}
            className="min-h-11 rounded-full px-[16px] text-[0.9375rem] font-bold aria-pressed:bg-paper"
            style={{
              color: compare === Boolean(i) ? palette.ink : palette.white,
            }}
            onClick={() => {
              setPanel(undefined);
              setCompare(Boolean(i));
            }}
          >
            {name}
          </button>
        ))}
      </div>
      {close && (
        <button
          aria-label={"Back to " + returnTo}
          className={round}
          onClick={close}
        >
          <X size={20} />
        </button>
      )}
    </header>
  );
  return (
    <>
      <div
        className={
          section
            ? "min-h-140 rounded-[1.75rem] " +
              (spending ? "bg-white" : "ink-tile")
            : undefined
        }
      >
        <div
          ref={root}
          className={
            (spending ? "" : "on-ink ") +
            "mx-auto flex max-w-[1280px] flex-col gap-5 wrap-anywhere [&_button:focus-visible]:outline-2 [&_button:focus-visible]:outline-offset-2 " +
            (section
              ? "p-5 sm:p-7"
              : "px-[16px] pt-5 pb-12 min-[700px]:px-[clamp(16px,4.6vw,64px)] min-[700px]:pt-[clamp(20px,2.4vw,32px)]")
          }
        >
          {!section && tabs}
          <section aria-label="Result">
            <div
              className={
                section
                  ? "flex flex-wrap-reverse items-center justify-between gap-x-4 sm:flex-row-reverse"
                  : "flex flex-wrap items-center justify-between"
              }
            >
              <div className="-ml-3 flex min-h-11 min-w-0 items-center gap-1">
                <button
                  aria-label="Earlier"
                  className="grid size-11 shrink-0 place-items-center disabled:text-muted"
                  disabled={at <= 0 || !answer}
                  onClick={() => {
                    setPanel(undefined);
                    setIndex(at - 1);
                  }}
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
                        {section && result.period.partial
                          ? result.period.end > result.asOf.slice(0, 10)
                            ? "so far · Partial"
                            : "· Partial"
                          : suffix(result.period, result.asOf)}
                      </span>
                    </>
                  )}
                </strong>
                <button
                  aria-label="Later"
                  className="grid size-11 shrink-0 place-items-center disabled:text-muted"
                  disabled={at >= periods.length - 1}
                  onClick={() => {
                    setPanel(undefined);
                    setIndex(at + 1);
                  }}
                >
                  <ChevronRight size={20} />
                </button>
              </div>
              <div
                role="group"
                aria-label="Period"
                className={
                  section ? "flex flex-wrap gap-1" : "flex flex-wrap -ml-2.5"
                }
              >
                {(["month", "quarter", "year"] as const).map((value) => (
                  <button
                    key={value}
                    aria-pressed={(result?.interval ?? interval) === value}
                    aria-busy={answer === undefined && interval === value}
                    className={
                      "min-h-11 rounded-full px-2.5 text-[0.9375rem] text-muted capitalize aria-pressed:font-bold aria-pressed:text-inherit " +
                      (section
                        ? spending
                          ? "aria-pressed:bg-page"
                          : "aria-pressed:bg-on-ink-control"
                        : "")
                    }
                    onClick={() => {
                      if (value === interval) return;
                      setPanel(undefined);
                      setPrevious(result);
                      setIndex(undefined);
                      setInitial(undefined);
                      setIntervalName(value);
                    }}
                  >
                    {value[0].toUpperCase() + value.slice(1)}
                  </button>
                ))}
              </div>
            </div>
            {section && result?.period && (
              <Summary
                period={result.period}
                spending={spending}
                compare={compare}
              />
            )}
            {result && (!section || result.period) && !spending && (
              <Headline p={result.period} compare={compare} />
            )}
          </section>
          {section && tabs}
          {!answer ? (
            <Pending name={section} failed={answer === null} retry={retry} />
          ) : !p ? (
            <p>Posted transactions will appear here.</p>
          ) : (
            <div className="flex items-start gap-[min(3vw,40px)]">
              <div
                className={
                  "min-w-0 flex-1 " + (panel ? "max-[700px]:hidden" : "")
                }
              >
                {spending ? (
                  <RankedSpending period={p} selected={selected} pick={pick} />
                ) : compare ? (
                  p.before && (
                    <Compare
                      key={p.period}
                      period={p}
                      selected={selected}
                      pick={pick}
                    />
                  )
                ) : (
                  p.net !== null &&
                  (section ? (
                    <>
                      <RankedFlow {...sides} selected={selected} pick={pick} />
                      <div className="max-[700px]:hidden">
                        <Flow {...sides} selected={selected} pick={pick} />
                      </div>
                    </>
                  ) : (
                    <Flow {...sides} selected={selected} pick={pick} />
                  ))
                )}
              </div>
              {panel && (
                <div className="on-ink w-full min-w-0 min-[700px]:w-[clamp(288px,38%,300px)]">
                  <Panel
                    line={panel}
                    usual={usualMonth(
                      alerts,
                      interval,
                      detail.period,
                      panel.key,
                    )}
                    asOf={answer.as_of}
                    onOpen={source.openTransactions}
                    remember={() =>
                      rememberSelection(source, {
                        interval,
                        section,
                        from: returnTo,
                        opened: target?.period ?? saved?.opened,
                        compare,
                        period: p.period,
                        selected: detail.period,
                        category: key,
                      })
                    }
                    periods={periods}
                    end={at}
                    at={detailIndex}
                    compare={compare && !!detail.before}
                    pick={pick}
                    back={back}
                    jump={setCursor}
                    watch={watch}
                    {...vendors}
                  />
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      {answer && coverage?.(detail, answer.as_of)}
    </>
  );
}

export function Summary({
  period,
  spending,
  compare,
}: {
  compare: boolean;
  period: Period;
  spending: boolean;
}) {
  return spending ? (
    <h2 className="mt-4 flex flex-wrap items-baseline justify-between gap-x-3 text-xl font-bold">
      Spending{" "}
      <BigAmount className="text-3xl sm:text-4xl" amount={period.spending} />
    </h2>
  ) : (
    <div className="my-4 flex flex-wrap gap-x-6 gap-y-1 tabular-nums">
      <span>
        In <strong>{money(period.income)}</strong>
      </span>
      <span>
        Out <strong>{money(period.spending)}</strong>
      </span>
      {compare && (
        <span>
          Net <strong>{money(period.net)}</strong>
        </span>
      )}
    </div>
  );
}
