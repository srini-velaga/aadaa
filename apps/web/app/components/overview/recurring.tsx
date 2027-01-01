"use client";
import { ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { BillForm } from "../bills/bill-form";
import {
  changeBill,
  stopBill,
  undoBill,
  type BillResult,
  type BillSource,
} from "../bills/draft";
import { CategoryIcon } from "../category";
import { useCategories } from "../category-list";
import { addAmounts } from "../charts/charts-format";
import { Section, useRequest } from "../report";
import { money } from "./format";
import { History, schedule } from "./history";
import { merchant, type Payment, type Recurring } from "./payments";
import { BigAmount, linkClass } from "./tile";

type Choice = { id: string; dropped: boolean };
type Request = Promise<Recurring | null>;
type Source = {
  load: () => Request;
  save?: (choice: Choice) => Request;
  /** Without it, no schedule can be set here. */
  bills?: BillSource;
};
export function demoChoice(list: Recurring, { id, dropped }: Choice) {
  const payments = list.payments.map((p) =>
    p.id === id ? { ...p, dropped } : p,
  );
  const active = payments.filter((p) => !p.stopped && !p.dropped);
  return {
    ...list,
    payments,
    a_month: addAmounts(active.map((p) => p.a_month)),
    a_year: addAmounts(active.map((p) => p.a_year)),
  };
}

const card = "@container min-w-0 rounded-[1.75rem] bg-white p-5 sm:p-7";
const columns =
  "w-full grid-cols-[auto_minmax(0,1fr)_fit-content(46%)_auto] items-center gap-x-2 @max-[15rem]:grid-cols-[auto_minmax(0,1fr)_auto] @min-[32rem]:grid-cols-[auto_minmax(0,1fr)_9.5rem_9.5rem_auto] @min-[32rem]:gap-x-3";
const action = linkClass + " min-h-11 text-sm font-medium";
export function RecurringTitle() {
  return (
    <div className="flex items-center gap-3 pt-3 pb-4 sm:pt-6">
      <Link
        aria-label="Back to Overview"
        href="/overview"
        className="grid size-11 shrink-0 place-items-center rounded-full bg-white focus-visible:outline-2"
      >
        <ChevronLeft size={20} />
      </Link>
      <h1 className="text-2xl font-extrabold tracking-tight sm:text-[2rem]">
        Recurring payments
      </h1>
    </div>
  );
}
export function PendingPayments({ announce = true }: { announce?: boolean }) {
  return (
    <div className={card + " min-h-160"}>
      <p role={announce ? "status" : undefined}>Loading recurring payments…</p>
      {Array.from({ length: 6 }, (_, i) => (
        <div
          key={i}
          className="mt-6 flex items-center gap-3"
          aria-hidden="true"
        >
          <span className="size-10 rounded-xl bg-page" />
          <span className="h-4 w-1/3 rounded bg-page" />
          <span className="ml-auto h-4 w-1/5 rounded bg-page" />
        </div>
      ))}
    </div>
  );
}
export function RecurringReport({
  source,
  initial,
  selected,
}: {
  source: Source;
  initial: Request;
  selected?: string;
}) {
  return (
    <Section
      {...useRequest(initial, source.load)}
      name="Recurring payments"
      fallback={<PendingPayments />}
    >
      {(list) => (
        <PaymentList initial={list} source={source} selected={selected} />
      )}
    </Section>
  );
}
function Details({ payment: p }: { payment: Payment }) {
  const categories = useCategories();
  return (
    <>
      <CategoryIcon category={p.category} categories={categories} />
      <span>
        <span className="block font-semibold">{merchant(p.name)}</span>
        <span className="block text-sm text-muted">{schedule(p)}</span>
      </span>
      <span className="text-right font-bold @max-[15rem]:col-span-full @max-[15rem]:row-start-2">
        {!p.stopped && (
          <>
            <span className="sr-only">Month </span>
            {p.varies && "about "}
            {money(p.a_month)}
            <span className="block text-sm font-normal text-muted @min-[32rem]:hidden">
              {money(p.a_year)} a year
            </span>
          </>
        )}
      </span>
      <span className="hidden text-right text-muted @min-[32rem]:block">
        {!p.stopped && (
          <>
            <span className="sr-only">Year </span>
            {money(p.a_year)}
          </>
        )}
      </span>
      <ChevronRight
        size={20}
        className="text-muted group-aria-expanded:rotate-90"
      />
    </>
  );
}
export function PaymentList({
  initial,
  source,
  selected,
}: {
  initial: Recurring;
  source: Source;
  selected?: string;
}) {
  const [list, setList] = useState(initial);
  const [open, setOpen] = useState(selected);
  const [expanded, expand] = useState(false);
  const [busy, wait] = useState(false);
  const [failed, fail] = useState<string | false>(false);
  const [editing, edit] = useState<string>();
  /** What the last change of a schedule replaced. */
  const [changed, setChanged] = useState<{ before: Payment; done: string }>();
  // A null target means the undo button. Undefined leaves focus where it is.
  const focus = useRef<string | null | undefined>(selected);
  const rows = useRef(new Map<string, HTMLButtonElement>());
  const undo = useRef<HTMLButtonElement>(null);
  const tile = useRef<HTMLDivElement>(null);
  const unsure = useRef(false);
  const shown = useRef(editing);
  useEffect(() => {
    shown.current = editing;
  });
  const { bills } = source;
  const visible = list.payments
    .filter((p) => !p.dropped)
    .sort((a, b) => Number(a.stopped) - Number(b.stopped));
  const dropped = list.payments.filter((p) => p.dropped);
  const many = dropped.length > 1;
  useEffect(() => {
    const id = focus.current;
    if (id === undefined) return;
    focus.current = undefined;
    if (id === null) undo.current?.focus();
    else rows.current.get(id)?.focus();
  }, [list, busy, editing]);
  async function choose(choice: Choice) {
    if (busy) return;
    wait(true);
    fail(false);
    const answer = source.save
      ? await source.save(choice)
      : demoChoice(list, choice);
    if (!answer) fail("Could not be saved");
    setChanged(undefined);
    const next = answer ?? (await source.load());
    if (next) {
      const item = next.payments.find((p) => p.id === choice.id);
      if (item?.dropped === choice.dropped) {
        focus.current = choice.dropped ? null : choice.id;
        setOpen(undefined);
        expand(false);
      }
      setList(next);
    }
    wait(false);
  }
  /** After a change without an answer, because it may have been stored. */
  async function readAgain() {
    unsure.current = false;
    const next = await source.load();
    if (next) setList(next);
  }
  function closeForm() {
    edit(undefined);
    if (unsure.current) void readAgain();
  }
  /** Stops or removes a schedule, or takes the last change back. */
  async function change(
    before: Payment,
    request: Promise<BillResult> | null,
    done?: string,
  ) {
    if (!request) return;
    wait(true);
    fail(false);
    const answer = await request;
    if (answer.ok) {
      // Without a schedule, it can be found by itself again, under another ID.
      const [newest] = before.transactions;
      const same =
        answer.list.payments.find((p) => p.id === before.id) ??
        answer.list.payments.find((p) =>
          p.transactions.some(({ id }) => id === newest?.id),
        );
      focus.current = done ? null : same?.id;
      setChanged(done ? { before, done } : undefined);
      setOpen(done ? undefined : same?.id);
      setList(answer.list);
    } else {
      fail(answer.error);
      await readAgain();
    }
    wait(false);
  }
  function actions(p: Payment, bills: BillSource) {
    const name = merchant(p.name);
    const button = {
      type: "button",
      className: action,
      "aria-busy": busy,
      "aria-disabled": busy,
    } as const;
    return (
      <>
        <button
          {...button}
          onClick={() => {
            if (busy) return;
            fail(false);
            edit(p.id);
          }}
        >
          {p.schedule?.stopped_on ? "Start again" : "Change schedule"}
        </button>
        {p.schedule && !p.stopped && (
          <button
            {...button}
            onClick={() => {
              if (!busy)
                void change(p, stopBill(bills, p), `${name} is stopped.`);
            }}
          >
            Stop
          </button>
        )}
        {p.schedule && (
          <button
            {...button}
            onClick={() => {
              if (!busy)
                void change(
                  p,
                  bills.remove(p.id),
                  `The schedule of ${name} is removed.`,
                );
            }}
          >
            Remove schedule
          </button>
        )}
      </>
    );
  }
  return (
    <div ref={tile} className={card + " relative tabular-nums"}>
      {failed && (
        <span
          role="alert"
          className="absolute top-0 right-4 max-w-full rounded bg-white text-sm font-semibold text-error"
        >
          {failed}
        </span>
      )}
      {visible.length ? (
        <>
          <BigAmount
            amount={list.a_month}
            className="block text-4xl sm:text-5xl"
          />
          <p className="mt-2 mb-4 text-muted sm:mb-6">
            a month, {money(list.a_year)} a year
          </p>
          <div
            aria-hidden="true"
            className={
              columns +
              " hidden pb-1 text-right text-sm text-muted @min-[32rem]:grid"
            }
          >
            <span className="col-start-3">Month</span>
            <span>Year</span>
            <span className="w-5" />
          </div>
          <ul className="-mx-3">
            {visible.map((p) => {
              const current = open === p.id;
              return (
                <li
                  key={p.id}
                  className={current ? "rounded-[1.125rem] bg-page" : ""}
                >
                  <button
                    ref={(button) => {
                      if (button) rows.current.set(p.id, button);
                      else rows.current.delete(p.id);
                    }}
                    data-payment={p.id}
                    className={
                      columns +
                      " grid group rounded-[1.125rem] p-3 text-left hover:bg-page focus-visible:outline-2"
                    }
                    aria-expanded={current}
                    onClick={() => {
                      setOpen(current ? undefined : p.id);
                      closeForm();
                    }}
                  >
                    <Details payment={p} />
                  </button>
                  {current && (
                    <div className="px-4 pt-2 pb-3">
                      <History payment={p} />
                      {bills && editing === p.id ? (
                        <BillForm
                          start={changeBill(p)}
                          source={{
                            preview: bills.preview,
                            save: async (input) => {
                              const answer = await bills.save(input);
                              if (answer.ok) unsure.current = false;
                              else if (shown.current === p.id)
                                unsure.current = true;
                              else {
                                // The form was closed while it was saved.
                                fail(answer.error);
                                void readAgain();
                              }
                              return answer;
                            },
                          }}
                          onSaved={(next, id) => {
                            focus.current = id;
                            edit(undefined);
                            setOpen(id);
                            setChanged({
                              before: { ...p, id },
                              done: `${merchant(p.name)} is saved.`,
                            });
                            setList(next);
                          }}
                          onCancel={() => {
                            closeForm();
                            focus.current = p.id;
                          }}
                        />
                      ) : (
                        <div className="mt-2 flex flex-wrap gap-x-5">
                          {bills && actions(p, bills)}
                          {!p.schedule && (
                            <button
                              className={action}
                              aria-busy={busy}
                              aria-disabled={busy}
                              onClick={() =>
                                choose({ id: p.id, dropped: true })
                              }
                            >
                              Not recurring
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      ) : (
        <p>No recurring payments yet.</p>
      )}
      {bills && changed && (
        <p className="mt-4 flex flex-wrap items-center gap-x-3 text-sm">
          <span role="status">{changed.done}</span>
          <button
            ref={undo}
            type="button"
            className={action}
            aria-busy={busy}
            aria-disabled={busy}
            onClick={() => {
              const { before } = changed;
              if (!busy)
                void change(
                  before,
                  undoBill(bills, before.id, before, list.payments),
                );
            }}
          >
            Undo
          </button>
          <button
            type="button"
            className={action}
            aria-disabled={busy}
            onClick={() => {
              if (busy) return;
              // The list was there before the words, and stays.
              if (tile.current) tile.current.tabIndex = -1;
              tile.current?.focus({ preventScroll: true });
              setChanged(undefined);
            }}
          >
            Dismiss
          </button>
        </p>
      )}
      {dropped.length > 0 && (
        <>
          <button
            className={action + " mt-4"}
            ref={changed ? undefined : undo}
            aria-expanded={many ? expanded : undefined}
            aria-busy={busy}
            aria-disabled={busy}
            onClick={() => {
              if (!busy) {
                if (many) expand(!expanded);
                else void choose({ id: dropped[0].id, dropped: false });
              }
            }}
          >
            Bring back {many ? dropped.length : merchant(dropped[0].name)}
          </button>
          {many && expanded && (
            <ul>
              {dropped.map((p) => (
                <li
                  key={p.id}
                  className="flex flex-wrap items-center justify-between gap-x-4"
                >
                  {merchant(p.name)}
                  <button
                    className={action}
                    aria-busy={busy}
                    aria-disabled={busy}
                    onClick={() => choose({ id: p.id, dropped: false })}
                  >
                    Bring back
                    <span className="sr-only"> {merchant(p.name)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
