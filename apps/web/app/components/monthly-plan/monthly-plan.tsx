"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useId, useRef, useState } from "react";
import type { Accounts } from "../cash-ahead/model";
import { dayLabel } from "../cash-flow-view/model";
import { PossibleCopies } from "../overview/coverage";
import { BigAmount, linkClass, Tile } from "../overview/tile";
import { actionClass, Outcome } from "../planning/outcome";
import { useChanges } from "../planning/use-changes";
import { useNewVersion, useVersionedAnswers } from "../planning/use-version";
import { Retry } from "../report";
import {
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";
import {
  leftOut,
  linesOf,
  listed,
  monthName,
  result,
  shortfalls,
  whyMissing,
  type Evidence,
  type MonthlyPlan,
  type MonthlyPlanSource,
  type PlanLine,
} from "./model";

const NAME = "Monthly plan";
/** So many rows are shown at first. */
const FIRST = 8;
type Changes = ReturnType<typeof useChanges<MonthlyPlan>>;

/** Loads by itself, so that a forecast never waits for it. */
export function MonthlyPlanTile({
  source,
  accounts,
  version,
}: {
  source: MonthlyPlanSource;
  accounts: Accounts;
  /** Another one when something changed that these figures use. */
  version: number;
}) {
  const { answer, retry } = useVersionedAnswers(NAME, source.load, version);
  if (answer?.list === "none") return null;
  if (!answer)
    return (
      <Tile name={NAME}>
        {answer === undefined ? (
          <p role="status" className="min-h-24 text-sm leading-6 text-muted">
            Loading the monthly plan…
          </p>
        ) : (
          <Retry name={NAME} retry={retry} />
        )}
      </Tile>
    );
  return (
    <Plan
      initial={answer.list}
      source={source}
      accounts={accounts}
      version={version}
      about={answer.about}
    />
  );
}

function Plan({
  initial,
  source,
  accounts,
  version,
  about,
}: {
  initial: MonthlyPlan;
  source: MonthlyPlanSource;
  accounts: Accounts;
  version: number;
  /** The version that `initial` is about. */
  about: number;
}) {
  const changes = useChanges(initial, source.load);
  const { list: plan, place, editing, edit, run, readAgain, button } = changes;
  useNewVersion(version, about, readAgain);
  const on = plan.checked_on;
  return (
    <Tile
      name={NAME}
      note={
        on
          ? `${monthName(plan.month)}, until ${dayLabel(plan.until)}`
          : undefined
      }
    >
      <div ref={place} className="mt-3 wrap-anywhere">
        {(on || editing) && <PossibleCopies warnings={plan.warnings} />}
        {on && <Figures plan={plan} accounts={accounts} />}
        {editing === "check" ? (
          <Check plan={plan} source={source} changes={changes} />
        ) : on ? (
          <>
            <p className="mt-4 text-sm text-muted">
              You checked your paydays, bills and goals on {dayLabel(on)}. What
              was left or overspent last month is not carried over.
            </p>
            <div className="flex flex-wrap gap-x-5">
              <button
                data-focus="check"
                className={actionClass}
                {...button(() => edit("check", "review"))}
              >
                Check again
              </button>
              <button
                className={actionClass}
                {...button(
                  () =>
                    void run(source.turnOff(), {
                      done: "The plan is off. Your paydays, bills and goals stay.",
                    }),
                )}
              >
                Turn off
              </button>
            </div>
          </>
        ) : (
          <>
            <p className="text-sm text-muted">
              See what is left of each month after your bills and savings. It is
              off until you turn it on.
            </p>
            <button
              data-focus="check"
              className={SECONDARY_BUTTON_CLASS + " mt-3"}
              {...button(() => edit("check", "review"))}
            >
              Set up a plan
            </button>
          </>
        )}
        <Outcome {...changes} />
      </div>
    </Tile>
  );
}

function Figures({
  plan,
  accounts,
}: {
  plan: MonthlyPlan;
  accounts: Accounts;
}) {
  const found = result(plan);
  const missing = whyMissing(plan);
  const notes = leftOut(plan);
  const below = shortfalls(plan, accounts);
  return (
    <>
      {found ? (
        <>
          <p className="text-sm text-muted">
            {found.over ? "Over plan by" : "Remaining in plan"}
          </p>
          <p className="mt-1">
            <BigAmount amount={found.amount} className="text-4xl sm:text-5xl" />
          </p>
        </>
      ) : (
        <div className={NOTICE_BOX_CLASS + " flex-col"}>
          <p className="font-semibold">There is no amount yet</p>
          <ul className="space-y-1">
            {missing.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          {plan.missing.includes("bank_news") && (
            <Link
              href="/overview#accounts"
              prefetch={false}
              className={linkClass}
            >
              Open Accounts
            </Link>
          )}
        </div>
      )}
      {below.length > 0 && (
        <ul className={NOTICE_BOX_CLASS + " mt-4 flex-col"}>
          {below.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      <ul aria-label="What it is made of" className="-mx-3 mt-3">
        {linesOf(plan).map((line) => (
          <Line key={line.key} line={line} />
        ))}
      </ul>
      {notes.length > 0 && (
        <ul
          aria-label="Not counted"
          className="mt-3 space-y-1 text-sm text-muted"
        >
          {notes.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
    </>
  );
}

/** One part of the plan. Opening it shows what it adds up. */
function Line({ line }: { line: PlanLine }) {
  const [open, setOpen] = useState(false);
  return (
    <li className={open ? "rounded-[1.125rem] bg-page" : ""}>
      <button
        type="button"
        aria-expanded={open}
        className="group flex min-h-11 w-full items-center gap-3 rounded-[1.125rem] px-3 py-2 text-left hover:bg-page focus-visible:outline-2"
        onClick={() => setOpen(!open)}
      >
        <span className="min-w-0 flex-1">{line.name}</span>
        <span className="font-bold tabular-nums">{line.amount}</span>
        <ChevronRight
          size={20}
          aria-hidden
          className="shrink-0 text-muted group-aria-expanded:rotate-90"
        />
      </button>
      {open && (
        <div className="space-y-3 px-3 pb-3 text-sm">
          {line.groups.map((group) => (
            <div key={group.title ?? line.key}>
              {group.title && (
                <h3 className="flex justify-between gap-3 py-2 font-semibold">
                  {group.title}
                  <span className="tabular-nums">{group.sum}</span>
                </h3>
              )}
              <Rows rows={group.rows} />
            </div>
          ))}
        </div>
      )}
    </li>
  );
}

function Rows({ rows }: { rows: Evidence[] }) {
  const [all, showAll] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  if (!rows.length) return <p className="text-muted">Nothing this month.</p>;
  const shown = all ? rows : rows.slice(0, FIRST);
  return (
    <>
      <ul ref={list} className="divide-y divide-ink/10">
        {shown.map((row) => (
          <li
            key={row.key}
            tabIndex={-1}
            className="flex justify-between gap-3 py-2"
          >
            <span className="min-w-0">
              {row.name}
              <span className="block text-xs leading-5 text-muted">
                {row.note}
              </span>
            </span>
            <span className="shrink-0 tabular-nums">{row.amount}</span>
          </li>
        ))}
      </ul>
      {rows.length > shown.length && (
        <button
          type="button"
          className={actionClass}
          onClick={() => {
            // This button goes, so the first new row gets the focus.
            const next = shown.length;
            showAll(true);
            requestAnimationFrame(() =>
              (
                list.current?.children[next] as HTMLElement | undefined
              )?.focus(),
            );
          }}
        >
          Show all {rows.length}
        </button>
      )}
    </>
  );
}

/** What the owner looks over before the plan counts on it. */
function Check({
  plan,
  source,
  changes,
}: {
  plan: MonthlyPlan;
  source: MonthlyPlanSource;
  changes: Changes;
}) {
  const { close, saveForm } = changes;
  const id = useId();
  const [none, setNone] = useState(plan.no_income);
  const [state, setState] = useState<"saving" | { error: string }>();
  const saving = state === "saving";
  const { bills } = plan.covers;
  const paused = (names: string[]) =>
    names.map((name) => `${name || "Unknown"} (paused)`);
  const paydays = [...plan.covers.paydays, ...paused(plan.paused_pay)];
  const goals = [
    ...plan.covers.goals,
    ...paused(plan.covers.paused_goals),
    ...plan.covers.idle_goals.map((name) => `${name} (nothing this month)`),
  ];
  const stopped = plan.stopped_pay.length > 0;
  const asks = !paydays.length && !stopped;
  const parts: [string, string[], string][] = [
    ["Paydays", paydays, "None confirmed"],
    ["Bills", bills, "None found"],
    ["Savings goals", goals, "None, which is fine"],
  ];
  async function submit() {
    if (saving) return;
    if (asks && !none) {
      setState({
        error: "Confirm a payday first, or say that you expect no income.",
      });
      return;
    }
    setState("saving");
    const error = await saveForm(
      "check",
      source.turnOn({ no_income: asks && none }),
      { done: plan.checked_on ? "The plan is checked." : "The plan is on." },
    );
    if (error) setState({ error });
  }
  return (
    <form
      aria-labelledby={`${id}-title`}
      className="mt-4 rounded-[1.125rem] bg-page p-4 text-sm"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <h3
        id={`${id}-title`}
        tabIndex={-1}
        data-focus="review"
        className="text-base font-semibold"
      >
        Is anything missing?
      </h3>
      <dl className="mt-2 divide-y divide-ink/10">
        {parts.map(([title, names, empty]) => (
          <div key={title} className="py-2">
            <dt className="text-muted">{title}</dt>
            <dd>{names.length ? listed(names, 12) : empty}</dd>
          </div>
        ))}
      </dl>
      {plan.unconfirmed_pay.length > 0 && (
        <p className="mt-2">
          {listed(plan.unconfirmed_pay)}{" "}
          {plan.unconfirmed_pay.length === 1 ? "seems" : "seem"} to pay you
          regularly, but {plan.unconfirmed_pay.length === 1 ? "is" : "are"} not
          confirmed.
        </p>
      )}
      <p className="mt-2 text-muted">
        Paydays and goals are above. Bills are under{" "}
        <Link href="/overview/recurring" prefetch={false} className={linkClass}>
          Recurring payments
        </Link>
        . The plan counts only what is there.
      </p>
      {asks && (
        <label className="mt-3 flex min-h-11 w-fit cursor-pointer items-center gap-3">
          <input
            type="checkbox"
            checked={none}
            disabled={saving}
            className="size-5 accent-action"
            onChange={(event) => {
              setNone(event.target.checked);
              setState(undefined);
            }}
          />
          I expect no regular income
        </label>
      )}
      {typeof state === "object" && (
        <p role="alert" className="mt-2 font-semibold text-error">
          {state.error}
        </p>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="submit"
          aria-disabled={saving}
          className={PRIMARY_BUTTON_CLASS}
        >
          {saving
            ? "Saving…"
            : plan.checked_on
              ? "Yes, this is complete"
              : "It is complete, turn it on"}
        </button>
        <button
          type="button"
          aria-disabled={saving}
          className={SECONDARY_BUTTON_CLASS}
          onClick={() => {
            if (!saving) close("check");
          }}
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
