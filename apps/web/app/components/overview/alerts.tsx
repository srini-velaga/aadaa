"use client";

import {
  Banknote,
  CreditCard,
  Check,
  RotateCcw,
  TriangleAlert,
  X,
} from "lucide-react";
import { quarterLink } from "../card-rewards/model";
import Link from "next/link";
import { paymentLink } from "./payments";
import { Suspense, use, useLayoutEffect, useRef, useState } from "react";
import { useCashFlow } from "../cash-flow-view";
import type { Target } from "../cash-flow-view/model";
import { CategoryIcon } from "../category";
import { useCategories } from "../category-list";
import { useAnswer } from "../report";
import {
  alertText,
  destination,
  knownAlerts,
  unread,
  type Alert,
  type AlertList,
} from "./alert-model";
import type { OverviewRequests, OverviewSource } from "./reports";
import { linkClass, LoadingTile, Tile } from "./tile";

type Source = Pick<
  OverviewSource,
  | "loadAlerts"
  | "readAlert"
  | "bringAlertsBack"
  | "openBank"
  | "openQuarter"
  | "openPayment"
  | "loadBreakdown"
  | "loadVendors"
>;

/** The chart also needs alerts that have been read. Keep the last good list on refresh. */
export function useAlerts(
  source: Source,
  initial: OverviewRequests["alerts"],
  accounts: OverviewRequests["accounts"],
) {
  const [request, ask] = useState(initial);
  const first = useAnswer(request);
  const [latest, update] = useState<AlertList>();
  const list = latest ?? first;
  const { dialog, expand, show } = useCashFlow(
    source,
    list ? knownAlerts(list) : [],
  );
  return {
    dialog,
    show,
    expand,
    refresh: async () => {
      const next = await source.loadAlerts().catch(() => null);
      if (next) update(next);
    },
    tile: (
      <Suspense fallback={<LoadingTile name="Alerts" />}>
        <Alerts
          source={source}
          request={request}
          latest={latest}
          accounts={accounts}
          update={update}
          retry={() => ask(source.loadAlerts().catch(() => null))}
          show={show}
        />
      </Suspense>
    ),
  };
}

function Alerts({
  source,
  request,
  latest,
  accounts,
  update,
  retry,
  show,
}: {
  source: Source;
  request: OverviewRequests["alerts"];
  latest?: AlertList;
  accounts: OverviewRequests["accounts"];
  update: (next: AlertList) => void;
  retry: () => void;
  show: (target: Target, focus: () => void) => void;
}) {
  const list = latest ?? use(request);
  if (!list)
    return (
      <Tile name="Alerts">
        <div className="mt-3 flex h-20 items-center justify-between gap-2 text-sm">
          <p role="alert">Alerts could not be loaded.</p>
          <button
            aria-label="Try again: Alerts"
            className={linkClass + " min-h-11 shrink-0"}
            onClick={retry}
          >
            Try again
          </button>
        </div>
      </Tile>
    );
  const alerts = knownAlerts(list);
  // An alert about a card says nothing without an open account.
  if (
    alerts.every((a) => a.kind === "new_quarter") &&
    use(accounts)?.every((a) => a.archived_at != null)
  )
    return null;
  return <Stack alerts={alerts} source={source} update={update} show={show} />;
}

export function QuarterLabel({
  alert: front,
}: {
  alert: Extract<Alert, { kind: "new_quarter" }>;
}) {
  return (
    <>
      <span
        aria-hidden="true"
        className="grid size-10 shrink-0 place-items-center rounded-xl bg-mint"
      >
        <CreditCard size={20} />
      </span>
      <span
        aria-live="polite"
        className="min-w-0 text-sm leading-4 wrap-anywhere"
      >
        <strong className="line-clamp-2">{alertText(front, [])}</strong>
        <span className="line-clamp-2 text-[0.8125rem] text-muted">
          {front.card}. Activate and add yours.
        </span>
      </span>
    </>
  );
}

const round = "grid size-11 shrink-0 place-items-center rounded-full";
const openClass =
  "flex h-full min-w-0 flex-1 items-center gap-2.5 rounded-[1.125rem] pl-2.5 text-left sm:gap-3 sm:pl-3 max-sm:[&>span:first-child]:size-9";
function Stack({
  alerts,
  source,
  update,
  show,
}: {
  alerts: Alert[];
  source: Source;
  update: (next: AlertList) => void;
  show: (target: Target, focus: () => void) => void;
}) {
  const categories = useCategories();
  const [hidden, hide] = useState<string[]>([]);
  const [leaving, slide] = useState<Alert>();
  const [failed, fail] = useState(false);
  const [busy, wait] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const restore = useRef(false);
  const left = unread(alerts, hidden);
  const front = leaving ?? left[0];
  const count =
    left.length + (leaving && !left.some((a) => a.id === leaving.id) ? 1 : 0);
  function focus() {
    root.current?.querySelector<HTMLElement>("a,button")?.focus();
  }
  // When the focused control disappears (including a reset replaced by a failed read).
  useLayoutEffect(() => {
    if (restore.current && document.activeElement === document.body) focus();
    if (!leaving && !hidden.length && !busy) restore.current = false;
  }, [front, leaving, hidden, busy]);
  function read(alert: Alert) {
    if (leaving) return;
    restore.current = !!root.current?.contains(document.activeElement);
    fail(false);
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      slide(alert);
      window.setTimeout(() => slide(undefined), 200);
    }
    // Demo reads stay hidden until reset. Private reads stay hidden through earlier replies.
    hide((ids) => [...ids, alert.id]);
    if (source.readAlert)
      void source.readAlert(alert.id).then((next) => {
        if (next) update(next);
        else fail(true);
        hide((ids) => ids.filter((id) => id !== alert.id));
      });
  }
  async function reset() {
    if (busy) return;
    restore.current = true;
    fail(false);
    if (!source.bringAlertsBack) {
      hide([]);
      return;
    }
    wait(true);
    const next = await source.bringAlertsBack();
    wait(false);
    if (next) update(next);
    else fail(true);
  }
  const target = front && destination(front);
  const label =
    front?.kind === "new_quarter" ? (
      <QuarterLabel alert={front} />
    ) : (
      front && (
        <>
          {front.kind === "bank_sign_in" ? (
            <span
              aria-hidden="true"
              className="grid size-10 shrink-0 place-items-center rounded-xl bg-caution text-warning"
            >
              <TriangleAlert size={20} />
            </span>
          ) : front.kind === "paycheck" ? (
            <span
              aria-hidden="true"
              className="grid size-10 shrink-0 place-items-center rounded-xl bg-groceries-tint text-groceries-text"
            >
              <Banknote size={20} />
            </span>
          ) : (
            <CategoryIcon category={front.category} categories={categories} />
          )}
          <span
            aria-live="polite"
            className="line-clamp-2 text-[0.9375rem] leading-5 font-semibold wrap-anywhere sm:text-base sm:leading-5"
          >
            {alertText(front, categories)}
          </span>
        </>
      )
    );
  return (
    <Tile
      name="Alerts"
      action={
        failed && (
          <span role="alert" className="text-sm font-semibold text-error">
            Could not be saved
          </span>
        )
      }
    >
      <div
        ref={root}
        className="relative mt-3 h-20 overflow-clip [overflow-clip-margin:0.25rem] [&_a:focus-visible]:outline-2 [&_button:focus-visible]:outline-2"
      >
        {front && target ? (
          <>
            {count > 2 && (
              <span
                aria-hidden="true"
                className="absolute inset-x-6 bottom-0 h-10 rounded-[1.125rem] bg-alert-back"
              />
            )}
            {count > 1 && (
              <span
                aria-hidden="true"
                className="absolute inset-x-3 bottom-2 h-10 rounded-[1.125rem] bg-alert-middle"
              />
            )}
            <div
              className={
                "relative flex h-16 items-center rounded-[1.125rem] bg-page " +
                (leaving
                  ? "motion-safe:translate-x-9 motion-safe:opacity-0 motion-safe:transition-[translate,opacity] motion-safe:duration-200"
                  : "")
              }
            >
              {target.bank !== undefined ||
              target.payment !== undefined ||
              target.quarter ? (
                <Link
                  href={
                    target.payment !== undefined
                      ? paymentLink(target.payment, source.openPayment).href
                      : target.quarter
                        ? quarterLink(target.quarter, !!source.openQuarter)
                        : "/accounts"
                  }
                  className={openClass}
                  onNavigate={(event) => {
                    if (leaving) {
                      event.preventDefault();
                      return;
                    }
                    if (target.payment !== undefined)
                      source.openPayment?.(target.payment);
                    else if (target.quarter)
                      source.openQuarter?.(target.quarter);
                    else source.openBank?.(target.bank);
                    read(front);
                  }}
                >
                  {label}
                </Link>
              ) : (
                <button
                  aria-haspopup="dialog"
                  className={openClass}
                  onClick={() => {
                    if (leaving) return;
                    read(front);
                    show(target, focus);
                  }}
                >
                  {label}
                </button>
              )}
              <button
                className={round + " mr-0.5 text-muted sm:mr-1.5"}
                aria-label="Mark as read"
                title="Mark as read"
                onClick={() => read(front)}
              >
                <X size={18} />
              </button>
            </div>
          </>
        ) : (
          <div className="flex h-full items-center justify-between gap-3">
            <span
              role="status"
              className="flex items-center gap-3 font-semibold"
            >
              <span className="grid size-10 shrink-0 place-items-center rounded-full bg-mint">
                <Check size={20} />
              </span>
              All caught up
            </span>
            {alerts.length > 0 && (
              <button
                aria-label="Show the alerts again"
                title="Show again"
                aria-busy={busy}
                onClick={reset}
                className={round + " bg-page"}
              >
                <RotateCcw size={18} />
              </button>
            )}
          </div>
        )}
      </div>
    </Tile>
  );
}
