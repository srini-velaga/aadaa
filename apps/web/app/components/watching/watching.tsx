import Link from "next/link";
import { ChevronRight, Pencil } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { periodName } from "../cash-flow-view/model";
import { ledgerLink, type OpenTransactions } from "../overview/period";
import { Retry } from "../report";
import { describe, type Watched } from "./model";
import type { useWatches } from "./use-watches";

const row =
  "grid min-h-16 w-full grid-cols-[1fr_auto] items-center gap-x-3 gap-y-1 rounded-xl py-2 text-left hover:bg-page focus-visible:outline-2 focus-visible:outline-offset-2 sm:px-3";

/** Merchants and categories that the person asked to keep an eye on. */
export function Watching({
  watches: { report, loading, failed, refresh, show },
  month,
  onOpen,
  onEdit,
}: {
  watches: ReturnType<typeof useWatches>;
  /** YYYY-MM. The latest month without it. */
  month?: string;
  onOpen?: OpenTransactions;
  onEdit: (watch: Watched) => void;
}) {
  const id = useId();
  const [managing, setManaging] = useState(false);
  useEffect(() => show(month), [show, month]);
  if (failed)
    return <Retry name="What you watch" retry={refresh} refreshed={!!report} />;
  // Nothing takes up room before someone asks for it.
  if (!report?.watches.length) return null;
  const { period, start } = report;
  const last = start && new Date(start);
  if (last) last.setUTCMonth(last.getUTCMonth() + 1, 0);
  const until = last ? last.toISOString().slice(0, 10) : "";
  const ended = !!until && until < report.as_of.slice(0, 10);
  return (
    <section
      aria-labelledby={id}
      aria-busy={loading}
      className="rounded-[1.75rem] bg-white p-5 tabular-nums sm:p-7"
    >
      <div className="flex min-h-11 items-center justify-between gap-3">
        <h2 id={id} className="text-xl font-bold">
          Watching
          {period && (
            <>
              {" · "}
              {periodName(period, true)}{" "}
              <span className="text-base font-normal text-muted">
                {start &&
                  [!ended && "so far", report.partial && "· Partial"]
                    .filter(Boolean)
                    .join(" ")}
              </span>
            </>
          )}
        </h2>
        <button
          type="button"
          onClick={() => setManaging(!managing)}
          className="min-h-11 shrink-0 rounded-full border border-muted px-4 text-sm font-medium hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          {managing ? "Done" : "Manage"}
        </button>
      </div>
      <ul className="mt-2">
        {report.watches.map((watch) => {
          const text = describe(watch, report);
          const content = (
            <>
              <span className="min-w-0 font-semibold">{watch.name}</span>
              <span className="flex min-w-0 items-center justify-end gap-1 text-right font-bold">
                {text.spent}
                {managing ? (
                  <Pencil size={16} aria-hidden className="shrink-0" />
                ) : (
                  <ChevronRight size={16} aria-hidden className="shrink-0" />
                )}
              </span>
              {text.share !== undefined && (
                <span
                  aria-hidden
                  className="col-span-full h-2 overflow-hidden rounded-full bg-page"
                >
                  <span
                    className={`block h-full rounded-full ${text.over ? "bg-error" : "bg-action"}`}
                    style={{ width: text.share + "%" }}
                  />
                </span>
              )}
              {text.note && (
                <span
                  className={`col-span-full text-right text-sm ${text.over ? "font-semibold text-error" : "text-muted"}`}
                >
                  {text.note}
                </span>
              )}
            </>
          );
          const link = ledgerLink(
            { dateFrom: start ?? "", dateTo: until },
            onOpen,
            "",
            { id: watch.id, name: watch.name },
          );
          return (
            <li key={watch.id}>
              {managing ? (
                <button
                  type="button"
                  className={row}
                  onClick={() => onEdit(watch)}
                >
                  <span className="sr-only">Edit </span>
                  {content}
                </button>
              ) : (
                <Link
                  prefetch={false}
                  href={link.href}
                  onNavigate={link.onNavigate}
                  className={row}
                >
                  {content}
                </Link>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
