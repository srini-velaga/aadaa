"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { dayLabel } from "../cash-flow-view/model";
import { useAnswers } from "../cash-flow-view/requests";
import { useSceneSlider } from "../hills/use-scene-slider";
import { money, signed } from "../overview/format";
import { BigAmount, linkClass, Tile } from "../overview/tile";
import { actionClass, Outcome } from "../planning/outcome";
import { localToday } from "../bills/draft";
import { useChanges } from "../planning/use-changes";
import { Retry } from "../report";
import {
  INPUT_CLASS,
  NOTICE_BOX_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";
import {
  canPayFrom,
  daysOf,
  drawSteps,
  editPlan,
  GONE,
  headline,
  HEIGHT,
  isNegative,
  leftOut,
  missed,
  missedText,
  movementName,
  movementNote,
  nameOf,
  planName,
  stored,
  unseen,
  WIDTH,
  withheldText,
  type AccountAhead,
  type Accounts,
  type CashAhead,
  type CashAheadSource,
  type DayAhead,
  type Planned,
} from "./model";
import { PlanForm } from "./plan-form";

const NAME = "Next 30 days";
type Changes = ReturnType<typeof useChanges<CashAhead>>;

/** Loads by itself, so that a forecast never waits for it. */
export function CashAheadTile({
  source,
  accounts,
  first,
  onArrived,
  version,
}: {
  source: CashAheadSource;
  accounts: Accounts;
  /** The account from which the page was opened. */
  first?: string;
  /** Called once that account is shown, so that it is not picked again. */
  onArrived: () => void;
  /** Another one when something changed that these figures use. */
  version: number;
}) {
  // The answer is about the version when it was asked, which can change meanwhile.
  const latest = useRef(version);
  useEffect(() => {
    latest.current = version;
  }, [version]);
  const load = useCallback(async () => {
    const asked = latest.current;
    const list = await source.load();
    return list && { list, asked };
  }, [source]);
  const { answer, retry } = useAnswers(NAME, load);
  if (answer?.list === "none") return null;
  if (!answer)
    return (
      <Tile name={NAME}>
        {answer === undefined ? (
          <p role="status" className="min-h-96 text-sm leading-6 text-muted">
            Loading the next 30 days…
          </p>
        ) : (
          <Retry name={NAME} retry={retry} />
        )}
      </Tile>
    );
  return (
    <Ahead
      initial={answer.list}
      source={source}
      accounts={accounts}
      first={first}
      onArrived={onArrived}
      version={version}
      about={answer.asked}
    />
  );
}

function NoAccount() {
  return (
    <p className="text-sm text-muted">
      Add a checking, savings or cash account to see what it will hold.{" "}
      <Link href="/accounts" prefetch={false} className={linkClass}>
        Add an account
      </Link>
    </p>
  );
}

function Chart({
  name,
  days,
  picked,
  pick,
}: {
  name: string;
  days: DayAhead[];
  picked: number;
  pick: (index: number) => void;
}) {
  const clip = useId();
  const { line, area, zero } = drawSteps(days.map(({ end }) => end));
  const day = days[picked];
  const slider = useSceneSlider({
    current: picked,
    last: days.length - 1,
    picked: false,
    nearest: (place) =>
      Math.max(0, Math.min(days.length - 1, Math.floor(place * days.length))),
    // The day stays when the pointer goes on to the list.
    onSelect: (i) => {
      if (i !== null && i !== picked) pick(i);
    },
  });
  const middle = ((picked + 0.5) / days.length) * WIDTH;
  return (
    <div
      {...slider}
      aria-label={`${name} at the end of each day`}
      aria-valuetext={[
        dayLabel(day.day),
        money(day.end),
        ...(isNegative(day.end) ? ["below zero"] : []),
      ].join(", ")}
      className="mt-4 cursor-crosshair touch-pan-y rounded-lg focus-visible:outline-2 focus-visible:outline-offset-2"
    >
      <svg
        aria-hidden="true"
        className="h-36 w-full"
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        preserveAspectRatio="none"
        fill="none"
        stroke="currentColor"
      >
        <clipPath id={clip + "-above"}>
          <rect width={WIDTH} height={zero} />
        </clipPath>
        <clipPath id={clip + "-below"}>
          <rect y={zero} width={WIDTH} height={HEIGHT - zero} />
        </clipPath>
        <path
          d={area}
          stroke="none"
          clipPath={`url(#${clip}-above)`}
          className="fill-mist"
        />
        <path
          d={area}
          stroke="none"
          clipPath={`url(#${clip}-below)`}
          className="fill-peach"
        />
        <path
          d={`M0 ${zero}H${WIDTH}`}
          className="text-muted"
          vectorEffect="non-scaling-stroke"
        />
        <path d={line} strokeWidth="2" vectorEffect="non-scaling-stroke" />
        <path
          d={`M${middle} 0V${HEIGHT}`}
          className="text-action"
          strokeDasharray="4 3"
          strokeWidth="2"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
      <div
        aria-hidden
        className="flex justify-between pt-1 text-xs text-muted tabular-nums"
      >
        <span>{dayLabel(days[0].day)}</span>
        <span>{dayLabel(days[days.length - 1].day)}</span>
      </div>
    </div>
  );
}

/** What one day starts with, what moves, and what is left. */
function Day({
  day,
  accounts,
  children,
}: {
  day: DayAhead;
  accounts: Accounts;
  children: (id: string) => React.ReactNode;
}) {
  const row = "flex justify-between gap-3 py-2";
  return (
    <dl className="px-3 pb-3 text-sm tabular-nums">
      <div className={row}>
        <dt className="text-muted">Before</dt>
        <dd>{money(day.start)}</dd>
      </div>
      {day.movements.map((movement) => (
        <div
          key={movement.kind + movement.id}
          className="border-t border-ink/10"
        >
          <div className={row}>
            <dt className="min-w-0">
              {movementName(movement, accounts)}
              <span className="block text-xs leading-5 text-muted">
                {movementNote(movement)}
              </span>
            </dt>
            <dd className="shrink-0">
              {signed(movement.amount, money(movement.amount))}
            </dd>
          </div>
          {movement.kind === "planned" && children(movement.id)}
        </div>
      ))}
      <div className={row + " border-t border-ink/10 font-semibold"}>
        <dt>End of the day</dt>
        <dd>{money(day.end)}</dd>
      </div>
    </dl>
  );
}

/** What can be done about something that is planned. */
function PlanActions({
  planned,
  accounts,
  source,
  changes,
}: {
  planned: Planned;
  accounts: Accounts;
  source: CashAheadSource;
  changes: Changes;
}) {
  const { editing, edit, close, run, saveForm, button } = changes;
  const key = `plan-${planned.id}`;
  const start = accounts && editPlan(planned, accounts);
  // On another day, it would be taken for one that is still to come.
  const hasLeft = planned.state === "pending" || planned.state === "left";
  // One whose day has passed or whose account is closed can't be planned again.
  const back =
    planned.due_on < localToday() || start?.from === GONE || start?.to === GONE
      ? undefined
      : () => source.save({ id: planned.id, plan: stored(planned) });
  if (editing === key && start)
    return (
      <PlanForm
        id={planned.id}
        start={start}
        accounts={accounts}
        save={(input) =>
          saveForm(key, source.save(input), {
            done: "The plan is saved.",
            undo: back,
          })
        }
        onCancel={() => close(key)}
      />
    );
  const spoken = (
    <span className="sr-only">: {planName(planned, accounts)}</span>
  );
  return (
    <div className="flex flex-wrap gap-x-5">
      {accounts && !hasLeft && (
        <button
          data-focus={key}
          className={actionClass}
          {...button(() => edit(key))}
        >
          Change{spoken}
        </button>
      )}
      <button
        className={actionClass}
        {...button(
          () =>
            void run(source.remove(planned.id), {
              done: "The plan is removed.",
              undo: back,
            }),
        )}
      >
        Remove{spoken}
      </button>
    </div>
  );
}

function Ahead({
  initial,
  source,
  accounts,
  first,
  onArrived,
  version,
  about,
}: {
  initial: CashAhead;
  source: CashAheadSource;
  accounts: Accounts;
  first?: string;
  onArrived: () => void;
  version: number;
  /** The version that `initial` is about. */
  about: number;
}) {
  const id = useId();
  const changes = useChanges(initial, source.load);
  const { list, place, editing, edit, close, saveForm, readAgain, button } =
    changes;
  const read = useRef(about);
  useEffect(() => {
    if (read.current === version) return;
    read.current = version;
    void readAgain();
  }, [version, readAgain]);
  const [account, setAccount] = useState(first);
  const [day, setDay] = useState<string>();
  const [open, setOpen] = useState<string>();
  // Someone who came from an account sees it at once, also when it is far below.
  useEffect(() => {
    if (!first) return;
    place.current?.scrollIntoView({ block: "center" });
    onArrived();
  }, [first, onArrived, place]);

  const current =
    list.accounts.find(({ account_id }) => account_id === account) ??
    list.accounts.find(({ withheld }) => !withheld) ??
    (list.accounts[0] as AccountAhead | undefined);
  const name = nameOf(accounts, current?.account_id ?? null);
  const actions = (planned: Planned | undefined) =>
    planned && (
      <PlanActions
        planned={planned}
        accounts={accounts}
        source={source}
        changes={changes}
      />
    );
  // The form of a plan goes away with the day that it is in, but no other form does.
  const leaveDay = () => {
    if (
      current?.movements.some(
        ({ kind, id }) => kind === "planned" && editing === `plan-${id}`,
      )
    )
      close();
  };
  const asked = missed(list);
  const next = unseen(list);
  const far = next.every(({ due_on }) => due_on > list.until);
  const from =
    accounts?.find(
      (each) => each.id === current?.account_id && canPayFrom(each),
    ) ?? accounts?.find(canPayFrom);
  return (
    <Tile
      name={NAME}
      action={
        list.accounts.length > 1 && (
          <div className="w-full sm:w-auto">
            <label htmlFor={`${id}-account`} className="sr-only">
              Account
            </label>
            <select
              id={`${id}-account`}
              value={current?.account_id}
              onChange={(event) => {
                setAccount(event.target.value);
                setDay(undefined);
                setOpen(undefined);
                leaveDay();
              }}
              className={INPUT_CLASS + " mt-0"}
            >
              {list.accounts.map(({ account_id }) => (
                <option key={account_id} value={account_id}>
                  {nameOf(accounts, account_id)}
                </option>
              ))}
            </select>
          </div>
        )
      }
      note={list.accounts.length === 1 && accounts ? name : undefined}
    >
      <div ref={place} className="mt-3 wrap-anywhere">
        {asked.length > 0 && (
          <ul aria-label="Did these happen?" className="mb-4 space-y-2">
            {asked.map((each) => (
              <li key={each.id} className={NOTICE_BOX_CLASS + " flex-col"}>
                <p>
                  {planName(each, accounts)}, {money(each.amount)},{" "}
                  {missedText(each)} It does not count any more.
                </p>
                {actions(each)}
              </li>
            ))}
          </ul>
        )}
        {!current ? (
          <NoAccount />
        ) : current.withheld ? (
          <p className="text-sm text-muted">
            {withheldText(current)}{" "}
            {current.withheld !== "currency" && (
              <Link href="/accounts" prefetch={false} className={linkClass}>
                Open Accounts
              </Link>
            )}
          </p>
        ) : (
          <Figures
            key={current.account_id}
            name={name}
            ahead={current}
            accounts={accounts}
            day={day}
            pick={setDay}
            open={open}
            setOpen={(next) => {
              setOpen(next);
              leaveDay();
            }}
            plan={(id) => actions(list.planned.find((each) => each.id === id))}
          />
        )}
        {next.length > 0 && (
          <details className="group mt-2">
            <summary className="flex min-h-11 w-fit cursor-pointer items-center gap-1 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2">
              {next.length} {far ? "planned for later" : "more planned"}
              <ChevronRight
                size={18}
                aria-hidden
                className="shrink-0 group-open:rotate-90"
              />
            </summary>
            <ul className="divide-y divide-ink/10 text-sm">
              {next.map((each) => (
                <li key={each.id} className="pt-2">
                  <p className="flex justify-between gap-3">
                    <span>
                      {planName(each, accounts)}
                      <span className="block text-xs leading-5 text-muted">
                        {dayLabel(each.due_on)}
                        {each.state === "pending" && ", pending"}
                        {each.state === "left" && ", on its way"}
                      </span>
                    </span>
                    <span className="tabular-nums">{money(each.amount)}</span>
                  </p>
                  {actions(each)}
                </li>
              ))}
            </ul>
          </details>
        )}
        {from &&
          accounts &&
          (editing === "new" ? (
            <PlanForm
              start={{ from: from.id, to: "", amount: "", dueOn: "" }}
              accounts={accounts}
              save={(input) =>
                saveForm("new", source.save(input), {
                  done: "The plan is saved.",
                  undo: () => source.remove(input.id),
                })
              }
              onCancel={() => close("new")}
            />
          ) : (
            <button
              data-focus="new"
              className={SECONDARY_BUTTON_CLASS + " mt-3"}
              {...button(() => edit("new"))}
            >
              Plan a payment or transfer
            </button>
          ))}
        <Outcome {...changes} />
      </div>
    </Tile>
  );
}

function Figures({
  name,
  ahead,
  accounts,
  day,
  pick,
  open,
  setOpen,
  plan,
}: {
  name: string;
  ahead: AccountAhead;
  accounts: Accounts;
  day?: string;
  pick: (day: string) => void;
  open?: string;
  setOpen: (day?: string) => void;
  plan: (id: string) => React.ReactNode;
}) {
  const days = daysOf(ahead);
  const summary = headline(ahead);
  const lowest = days.findIndex((each) => each.day === ahead.lowest?.day);
  const chosen = days.findIndex((each) => each.day === day);
  const picked = chosen < 0 ? Math.max(lowest, 0) : chosen;
  const shown = days[picked];
  const moving = days.filter(({ movements }) => movements.length);
  const notes = leftOut(ahead);
  if (!summary) return null;
  return (
    <>
      <p className="text-sm text-muted">{summary.label}</p>
      <p className="mt-1">
        <BigAmount amount={summary.amount} className="text-4xl sm:text-5xl" />
      </p>
      {summary.note && (
        <p className="mt-2 text-sm font-semibold">{summary.note}</p>
      )}
      <p className="mt-1 text-sm text-muted">
        {money(ahead.today)} today, from the balance of{" "}
        {dayLabel(ahead.balance_on ?? "")}
        {ahead.since.length > 0 &&
          ` and ${ahead.since.length} ${ahead.since.length === 1 ? "transaction" : "transactions"} since`}
      </p>
      <Chart
        name={name}
        days={days}
        picked={picked}
        pick={(i) => pick(days[i].day)}
      />
      <p className="mt-2 flex min-h-lh justify-between gap-3 text-sm">
        <span>
          {dayLabel(shown.day)}
          {!shown.movements.length && ", nothing expected"}
        </span>
        <span className="font-semibold">{money(shown.end)}</span>
      </p>
      {moving.length ? (
        <ul aria-label="Days with movements" className="-mx-3 mt-2">
          {moving.map((each) => {
            const current = open === each.day;
            const [one, ...others] = each.movements;
            return (
              <li
                key={each.day}
                className={current ? "rounded-[1.125rem] bg-page" : ""}
              >
                <button
                  type="button"
                  aria-expanded={current}
                  className="group flex min-h-13 w-full items-center gap-3 rounded-[1.125rem] p-3 text-left hover:bg-page focus-visible:outline-2"
                  onClick={() => {
                    setOpen(current ? undefined : each.day);
                    pick(each.day);
                  }}
                >
                  <span className="min-w-0 flex-1">
                    <span className="block font-semibold">
                      {movementName(one, accounts)}
                      {others.length > 0 && ` and ${others.length} more`}
                    </span>
                    <span className="block text-sm text-muted">
                      {dayLabel(each.day)}
                    </span>
                  </span>
                  <span className="text-right font-bold tabular-nums">
                    {money(each.end)}
                    {isNegative(each.end) && (
                      <span className="block text-xs font-semibold text-error">
                        Below zero
                      </span>
                    )}
                  </span>
                  <ChevronRight
                    size={20}
                    aria-hidden
                    className="shrink-0 text-muted group-aria-expanded:rotate-90"
                  />
                </button>
                {current && (
                  <Day day={each} accounts={accounts}>
                    {plan}
                  </Day>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="mt-2 text-sm text-muted">
          Nothing with a date is known for this account yet.
        </p>
      )}
      <details className="group">
        <summary className="flex min-h-11 w-fit cursor-pointer items-center gap-1 text-sm text-muted focus-visible:outline-2 focus-visible:outline-offset-2">
          Everyday spending is not in this
          {notes.length > 0 && `, and ${notes.length} more`}
          <ChevronRight
            size={18}
            aria-hidden
            className="shrink-0 group-open:rotate-90"
          />
        </summary>
        <ul className="space-y-2 pb-2 text-sm">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
          <li>
            Groceries and other everyday spending have no date, so they are left
            out. Card payments and transfers count only if you plan them.
          </li>
          <li>
            Each figure is for the end of a day. A payment can still come on
            another day or cost more.
          </li>
        </ul>
      </details>
    </>
  );
}
