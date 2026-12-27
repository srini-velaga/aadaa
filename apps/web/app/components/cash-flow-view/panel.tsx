import { ChevronLeft } from "lucide-react";
import { useState } from "react";
import type { components } from "@finance/api-client";
import { money, exactMoney } from "../overview/format";
import {
  categoryAmount,
  changeLabel,
  comparison,
  dayLabel,
  periodName,
  size,
  whole,
  spending,
  vendorRows,
  type Line,
  type Period,
  type Vendor,
} from "./model";
import { Pending } from "./requests";

const row =
  "flex min-h-13 w-full items-center justify-between gap-3 rounded-xl px-2.5 text-left font-semibold hover:bg-on-ink-raised aria-expanded:bg-on-ink-raised";

function Vendors({
  vendors,
  start,
  compare,
}: {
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
              <span>{name}</span>
              <strong className="shrink-0">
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
                    <span className="shrink-0">{spending(t.amount)}</span>
                  </li>
                ))}
                {v.truncated && <li>Newest 50</li>}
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
  compare,
  back,
  pick,
  jump,
  answer,
  retry,
}: {
  usual?: string;
  line: Line;
  periods: Period[];
  at: number;
  compare: boolean;
  back: () => void;
  pick: (line: Line) => void;
  jump: (index: number) => void;
  answer?: components["schemas"]["Vendors"] | null;
  retry: () => void;
}) {
  const p = periods[at];
  const before = comparison(p);
  const first = Math.max(0, at - 5);
  const bars = periods.slice(first, at + 1).map((period) => ({
    period: period.period,
    amount: categoryAmount(period, line.key),
  }));
  const max = Math.max(
    size(usual ?? "0"),
    ...bars.map((b) => size(b.amount ?? "0")),
  );
  const was = p.categories.find(
    (c) => (c.category ?? "uncategorized") === line.key,
  )?.before;
  const amount = line.items ? line.amount : categoryAmount(p, line.key);
  return (
    <section
      className="min-w-0 rounded-3xl bg-on-ink-panel px-[20px] pt-3.5 pb-4 text-[0.9375rem]"
      aria-label={line.name}
    >
      <div className="-ml-[12px] flex items-center gap-1 text-xl font-bold">
        <button
          data-back
          aria-label="Back"
          className="grid size-11 shrink-0 place-items-center rounded-full"
          onClick={back}
        >
          <ChevronLeft size={20} />
        </button>
        <h2 className="flex-1">{line.name}</h2>
        <strong>{amount === null ? "–" : money(amount)}</strong>
      </div>
      {line.items ? (
        <ul className="mt-2.5 -mx-[10px]">
          {line.items.map((item) => {
            const content = (
              <>
                <span>{item.name}</span>
                <strong className="shrink-0">{money(item.amount)}</strong>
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
          {before && (
            <p className="text-right text-muted">
              {money(was ?? "0")} {before.prefix} {before.name}
            </p>
          )}
          {usual && (
            <p className="mt-3.5 flex items-center gap-1.5 text-[0.8125rem]">
              <span
                aria-hidden="true"
                className="w-4.5 border-t-2 border-dashed border-white"
              />
              <span>
                Usual <span aria-hidden="true">{whole(usual)}</span>
                <span className="sr-only">{exactMoney(usual)}</span>
              </span>
            </p>
          )}
          <div className="relative -mx-[8px] mt-3.5 flex">
            {usual && (
              <span
                aria-hidden="true"
                className="pointer-events-none absolute inset-x-0 z-10 border-t-2 border-dashed border-white"
                style={{
                  bottom: `calc(1.25rem + ${(64 * size(usual)) / max}px)`,
                }}
              />
            )}
            {bars.map(({ period, amount }, i) => {
              const value = size(amount ?? "0");
              const current = i + first === at;
              return (
                <button
                  key={period}
                  className="flex min-h-23 min-w-0 flex-1 flex-col justify-end gap-1 px-0.5 text-xs aria-pressed:font-bold"
                  aria-pressed={current}
                  aria-label={
                    periodName(period) +
                    ", " +
                    (amount === null ? "no transactions" : exactMoney(amount))
                  }
                  onClick={() => jump(i + first)}
                >
                  {value > 0 && (
                    <span
                      className="rounded-t"
                      style={{
                        height: Math.max(3, (64 * value) / max),
                        background: line.fill,
                        opacity: current ? 1 : 0.7,
                      }}
                    />
                  )}
                  <span>
                    {periodName(period, true).slice(
                      0,
                      period.length === 4 ? 4 : 3,
                    )}
                  </span>
                </button>
              );
            })}
          </div>
          {p.spending !== null &&
            (!compare || p.before) &&
            (answer ? (
              <Vendors
                key={p.period + line.key}
                vendors={answer.vendors}
                start={p.start}
                compare={compare}
              />
            ) : (
              <Pending failed={answer === null} retry={retry} />
            ))}
        </>
      )}
    </section>
  );
}
