import Link from "next/link";
import { ChevronLeft, ChevronRight, Eye } from "lucide-react";
import { useState } from "react";
import type { components } from "@finance/api-client";
import { ledgerLink, type OpenTransactions } from "../overview/period";
import { Trend } from "./trend";
import { money } from "../overview/format";
import { useCategories } from "../category-list";
import type { Member } from "../watching/model";
import {
  trendStart,
  categoryAmount,
  changeLabel,
  categoryChange,
  ledgerLabel,
  suffix,
  dayLabel,
  periodName,
  spending,
  vendorRows,
  type Line,
  type Period,
  type Vendor,
} from "./model";
import { Pending } from "./requests";

const row =
  "flex min-h-13 w-full items-center justify-between gap-3 rounded-xl px-2.5 text-left font-semibold hover:bg-on-ink-raised aria-expanded:bg-on-ink-raised";

/** Keeping an eye on a merchant or a category, without a budget. */
export interface Watch {
  has: (member: Member) => boolean;
  open: (member: Member) => void;
}

function WatchButton({
  watch,
  member,
  name,
}: {
  watch: Watch;
  member: Member;
  name: string;
}) {
  return (
    <button
      type="button"
      aria-haspopup="dialog"
      onClick={() => watch.open(member)}
      className="inline-flex min-h-11 items-center gap-2 rounded-full bg-on-ink-control px-4 font-semibold hover:bg-on-ink-raised focus-visible:outline-2 focus-visible:outline-offset-2"
    >
      <Eye size={18} aria-hidden />
      {watch.has(member) ? "Watching" : "Watch"}
      <span className="sr-only"> {name}</span>
    </button>
  );
}

function Vendors({
  watch,
  vendors,
  start,
  compare,
}: {
  watch?: Watch;
  vendors: Vendor[];
  start: string;
  compare: boolean;
}) {
  const [open, setOpen] = useState<number>();
  return (
    <ul className="mt-2.5 -mx-[10px]">
      {vendorRows(vendors, start, compare).map((v, index) => {
        const expanded = open === index;
        const name = v.name || "Unknown merchant";
        return (
          <li key={index}>
            <button
              className={row}
              aria-expanded={expanded}
              onClick={() => setOpen(expanded ? undefined : index)}
            >
              <span className="min-w-0">{name}</span>
              <strong className="shrink-0 text-right">
                {compare && v.change !== null
                  ? changeLabel(v.change)
                  : money(v.amount)}
              </strong>
            </button>
            {expanded && (
              <ul className="mb-2 mx-2.5 rounded-xl bg-on-ink-raised px-3 py-1">
                {v.transactions.map((t) => (
                  <li
                    key={t.id}
                    className={
                      "flex justify-between gap-2 leading-8 " +
                      (t.posted_on < start ? "text-muted" : "")
                    }
                  >
                    <span>{dayLabel(t.posted_on)}</span>
                    <span className="shrink-0 text-right">
                      {spending(t.amount)}
                    </span>
                  </li>
                ))}
                {v.truncated && <li>Newest 50</li>}
                {watch && v.name && v.key && (
                  <li className="py-2">
                    <WatchButton
                      watch={watch}
                      member={{ kind: "merchant", id: v.name, key: v.key }}
                      name={v.name}
                    />
                  </li>
                )}
              </ul>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function Panel({
  usual,
  line,
  periods,
  at,
  end = at,
  asOf,
  onOpen,
  remember,
  comparable,
  compare,
  back,
  pick,
  jump,
  answer,
  retry,
  watch,
}: {
  watch?: Watch;
  usual?: string;
  line: Line;
  periods: Period[];
  at: number;
  end?: number;
  asOf: string;
  onOpen?: OpenTransactions;
  remember?: () => void;
  /** Whether the period before is known as well. Undefined while that is asked for. */
  comparable?: boolean;
  compare: boolean;
  back: () => void;
  pick: (line: Line) => void;
  jump: (index: number) => void;
  answer?: components["schemas"]["Vendors"] | null;
  retry: () => void;
}) {
  const p = periods[at];
  const categories = useCategories();
  const category = categories.find(({ id }) => id === line.category);
  const change = comparable
    ? categoryChange(p, line.key, periods[at - 1])
    : null;
  const first = trendStart(end);
  const last = new Date(p.end);
  last.setUTCDate(last.getUTCDate() - 1);
  const link = ledgerLink(
    { dateFrom: p.start, dateTo: last.toISOString().slice(0, 10) },
    onOpen,
    line.key,
  );
  const title = periodName(
    p.period,
    p.period.slice(0, 4) === periods[end].period.slice(0, 4),
  );
  const status = line.items ? "" : suffix(p, asOf);
  const amount = line.items ? line.amount : categoryAmount(p, line.key);
  return (
    <section
      className="min-w-0 tabular-nums rounded-3xl bg-on-ink-panel px-[20px] pt-3.5 pb-4 text-[0.9375rem]"
      aria-label={line.name}
    >
      <div className="-ml-4 -mr-2 flex flex-wrap items-center gap-x-1">
        <div className="flex min-w-0 items-center gap-1">
          <button
            data-back
            aria-label="Back"
            className="grid size-11 shrink-0 place-items-center rounded-full"
            onClick={back}
          >
            <ChevronLeft size={20} />
          </button>
          <h2 className="min-w-0 font-semibold">
            {line.name}
            {!line.items && " · " + title}
            {status && <span className="sr-only"> {status}</span>}
          </h2>
        </div>
        <strong className="ml-auto text-base">{money(amount)}</strong>
      </div>
      {line.items ? (
        <ul className="mt-2.5 -mx-[10px]">
          {line.items.map((item) => {
            const content = (
              <>
                <span className="min-w-0">{item.name}</span>
                <strong className="shrink-0 text-right">
                  {money(item.amount)}
                </strong>
              </>
            );
            return (
              <li key={item.key}>
                {item.category ? (
                  <button
                    data-item={item.key}
                    className={row}
                    onClick={() => pick(item)}
                  >
                    {content}
                  </button>
                ) : (
                  <div className={row}>{content}</div>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <>
          <p className="min-h-6 text-right text-sm text-muted">
            {status && <span aria-hidden="true">{status} · </span>}
            {amount === null
              ? "No transactions"
              : comparable === undefined
                ? null
                : (change ?? "No comparison")}
          </p>
          <Trend
            periods={periods.slice(first, end + 1)}
            current={at - first}
            select={(i) => jump(first + i)}
            line={line}
            usual={usual}
            asOf={asOf}
            change={change}
            ledger={
              amount !== null && (
                <Link
                  prefetch={false}
                  href={link.href}
                  onNavigate={() => {
                    remember?.();
                    link.onNavigate?.();
                  }}
                  className="flex min-h-11 items-center justify-between rounded-full bg-on-ink-raised px-4 font-semibold transition-colors hover:bg-on-ink-control focus-visible:outline-2 focus-visible:outline-offset-2"
                >
                  {ledgerLabel(answer?.vendors, p.start)}
                  <ChevronRight size={18} aria-hidden />
                </Link>
              )
            }
          />
          {watch && category?.spending && (
            <div className="mt-3">
              <WatchButton
                watch={watch}
                member={{ kind: "category", id: category.id }}
                name={line.name}
              />
            </div>
          )}
          {p.spending !== null &&
            (answer ? (
              <Vendors
                key={p.period + line.key}
                watch={watch}
                vendors={answer.vendors}
                start={p.start}
                compare={compare}
              />
            ) : (
              <div className="min-h-16 pt-3">
                <Pending
                  name="Vendors"
                  failed={answer === null}
                  retry={retry}
                />
              </div>
            ))}
        </>
      )}
    </section>
  );
}
