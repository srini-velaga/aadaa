"use client";

import { Check, ChevronRight, CreditCard, X } from "lucide-react";
import Link from "next/link";
import { use, useRef, useState } from "react";
import { quarterLink } from "../card-rewards/model";
import { useCategories } from "../category-list";
import { Section, useRequest } from "../report";
import {
  alertText,
  destination,
  knownAlerts,
  type Alert,
  type AlertList,
} from "./alert-model";
import { paymentLink } from "./payments";
import type { OverviewRequests, OverviewSource } from "./reports";
import { linkClass } from "./tile";
import { sendToTrends } from "../cash-flow-view/return";

type Source = Pick<
  OverviewSource,
  | "sessionId"
  | "loadAlerts"
  | "readAlert"
  | "bringAlertsBack"
  | "openBank"
  | "openQuarter"
  | "openPayment"
>;
const row =
  "flex min-h-11 items-center gap-2 rounded-xl px-3 py-2 font-semibold wrap-anywhere hover:bg-page focus-visible:outline-2 focus-visible:outline-offset-2";

export function Decisions({
  alerts,
  count,
  openBank,
}: {
  alerts: Alert[];
  count?: number;
  openBank?: Source["openBank"];
}) {
  const banks = new Map<string, string>();
  for (const alert of alerts) {
    if (alert.kind === "bank_sign_in")
      banks.set(alert.connection_id, alert.institution_name || "one bank");
  }
  if (!banks.size && !count) return null;
  return (
    <section
      aria-label="Outstanding actions"
      className="divide-y divide-ink/10 rounded-[1.75rem] bg-white p-2 text-sm sm:px-4 sm:text-base"
    >
      {[...banks].map(([id, name]) => (
        <div key={id}>
          <Link
            href="/accounts"
            onNavigate={() => openBank?.(id)}
            className={row}
          >
            Reconnect {name}
            <span className="ml-auto text-action">Fix</span>
            <ChevronRight size={18} aria-hidden className="shrink-0" />
          </Link>
        </div>
      ))}
      {!!count && (
        <Link href="/transactions#review" className={row}>
          {count === 1 ? "1 item needs review" : count + " items need review"}
          <span className="ml-auto text-action">Review</span>
          <ChevronRight size={18} aria-hidden className="shrink-0" />
        </Link>
      )}
    </section>
  );
}

export function QuarterLabel({
  alert,
}: {
  alert: Extract<Alert, { kind: "new_quarter" }>;
}) {
  return (
    <>
      <span
        aria-hidden
        className="grid size-10 shrink-0 place-items-center rounded-xl bg-mint"
      >
        <CreditCard size={20} />
      </span>
      <span>
        {alertText(alert, [])}
        <span className="block font-normal text-muted">
          {alert.card}. Activate and add yours.
        </span>
      </span>
    </>
  );
}

export function Alerts({
  source,
  initial,
  count,
  accounts,
}: {
  source: Source;
  initial: OverviewRequests["alerts"];
  count?: number;
  accounts: OverviewRequests["accounts"];
}) {
  const request = useRequest(initial, source.loadAlerts);
  const [latest, update] = useState<AlertList>();
  const review = <Decisions alerts={[]} count={count} />;
  return (
    <Section
      {...request}
      name="Alerts"
      fallback={
        <>
          {review}
          <p role="status" className="min-h-11 text-sm text-muted">
            Loading alerts…
          </p>
        </>
      }
      failureWrapper={({ children }) => (
        <>
          {review}
          {children}
        </>
      )}
    >
      {(list) => (
        <Inbox
          source={source}
          list={latest ?? list}
          count={count}
          accounts={accounts}
          update={update}
        />
      )}
    </Section>
  );
}

function Inbox({
  source,
  list,
  count,
  accounts,
  update,
}: {
  source: Source;
  list: AlertList;
  count?: number;
  accounts: OverviewRequests["accounts"];
  update: (list: AlertList) => void;
}) {
  const categories = useCategories();
  const [busy, wait] = useState(false);
  const [failed, fail] = useState(false);
  const summary = useRef<HTMLElement>(null);
  const alerts = [...new Map(knownAlerts(list).map((a) => [a.id, a])).values()];
  const noAccount =
    alerts.length &&
    alerts.every((a) => a.kind === "new_quarter") &&
    use(accounts)?.every((a) => a.archived_at != null);
  async function save(id?: string) {
    if (busy) return;
    wait(true);
    fail(false);
    const write =
      id === undefined ? source.bringAlertsBack?.() : source.readAlert?.(id);
    const next = write
      ? await write.catch(() => null)
      : {
          ...list,
          alerts: list.alerts.map((a) => ({
            ...a,
            read: id !== undefined && (a.read || a.id === id),
          })),
        };
    wait(false);
    if (next) update(next);
    else fail(true);
  }
  return (
    <>
      <Decisions alerts={alerts} count={count} openBank={source.openBank} />
      {alerts.length > 0 && !noAccount && (
        <details className="-my-2 rounded-3xl px-2 text-sm open:my-0 open:bg-white sm:px-4">
          <summary
            ref={summary}
            className="ml-auto w-fit min-h-11 cursor-pointer rounded-lg px-2 py-3 font-semibold text-action focus-visible:outline-2 focus-visible:outline-offset-2"
          >
            View all alerts
          </summary>
          <section aria-label="Alerts" className="pb-2" aria-busy={busy}>
            {failed && (
              <p role="alert" className="text-error">
                Could not be saved. Try again.
              </p>
            )}
            <ul className="divide-y divide-ink/10">
              {alerts.map((alert) => {
                const target = destination(alert);
                const href =
                  target.bank !== undefined
                    ? "/accounts"
                    : target.quarter
                      ? quarterLink(target.quarter, !!source.openQuarter)
                      : target.payment !== undefined
                        ? paymentLink(target.payment, source.openPayment).href
                        : "/trends#cash-flow";
                return (
                  <li key={alert.id} className="flex items-center gap-2">
                    <Link
                      href={href}
                      className={row + " min-w-0 flex-1"}
                      onNavigate={() => {
                        if (target.bank !== undefined)
                          source.openBank?.(target.bank);
                        else if (target.quarter)
                          source.openQuarter?.(target.quarter);
                        else if (target.payment !== undefined)
                          source.openPayment?.(target.payment);
                        else sendToTrends(source, target);
                        if (!alert.read) void save(alert.id);
                      }}
                    >
                      {alert.kind === "new_quarter" ? (
                        <QuarterLabel alert={alert} />
                      ) : (
                        alertText(alert, categories)
                      )}
                    </Link>
                    <button
                      type="button"
                      className="grid size-11 shrink-0 place-items-center rounded-full text-muted hover:bg-page focus-visible:outline-2 focus-visible:outline-offset-2"
                      aria-label={alert.read ? "Read" : "Mark as read"}
                      title={alert.read ? "Read" : "Mark as read"}
                      aria-disabled={busy || alert.read}
                      onClick={() => {
                        if (!alert.read) void save(alert.id);
                      }}
                    >
                      {alert.read ? <Check size={18} /> : <X size={18} />}
                    </button>
                  </li>
                );
              })}
            </ul>
            {alerts.some((a) => a.read) && (
              <button
                className={linkClass + " ml-3 min-h-11"}
                aria-disabled={busy}
                onClick={() => {
                  if (!busy) {
                    summary.current?.focus();
                    void save();
                  }
                }}
              >
                Restore alerts
              </button>
            )}
          </section>
        </details>
      )}
    </>
  );
}
