"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { dayLabel } from "../cash-flow-view/model";
import {
  Bills,
  billsSoon,
  DateBox,
  UPCOMING,
  UpcomingTile,
  upcomingRow,
} from "../forecast/upcoming";
import { useSceneSlider } from "../hills/use-scene-slider";
import { money, signed } from "../overview/format";
import {
  paymentLink,
  type OpenPayment,
  type Recurring,
} from "../overview/payments";
import { BigAmount, linkClass, LoadingTile, Tile } from "../overview/tile";
import { actionClass, OutOfDate, Outcome } from "../planning/outcome";
import { localToday } from "../bills/draft";
import { useChanges } from "../planning/use-changes";
import { useNewVersion, useVersionedAnswers } from "../planning/use-version";
import { Retry } from "../report";
import {
  INPUT_CLASS,
  NOTICE_BOX_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";
import {
  belowZero,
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
  movingDays,
  movementNote,
  nameOf,
  planName,
  sameDue,
  listsMoves,
  stillDue,
  stored,
  unseen,
  WIDTH,
  withheldText,
  type AccountAhead,
  type Accounts,
  type CashAhead,
  type CashAheadSource,
  type DayAhead,
  type Moving,
  type Planned,
} from "./model";
import { PlanForm } from "./plan-form";

const NAME = "Projected balance";
type Changes = ReturnType<typeof useChanges<CashAhead>>;

/** Where the parts go that are not beside the balance. */
interface Places {
  warning: HTMLElement | null;
  upcoming: HTMLElement | null;
}
interface Known {
  recurring?: Recurring;
  open?: OpenPayment;
  /** What is upcoming where no account can show it. */
  bills?: ReactNode;
}

/** Loads by itself, so that an estimate never waits for it. */
export function CashAheadTile({
  source,
  accounts,
  first,
  onArrived,
  version,
  onChange,
  ...rest
}: {
  source: CashAheadSource;
  accounts: Accounts;
  /** The account from which the page was opened. */
  first?: string;
  /** Called once that account is shown, so that it is not picked again. */
  onArrived: () => void;
  /** Another one when something changed that these figures use. */
  version: number;
  /** Something was planned that other figures may use. */
  onChange?: () => void;
} & Places &
  Known) {
  const { answer, retry } = useVersionedAnswers(NAME, source.load, version);
  const { bills, recurring, open, upcoming } = rest;
  if (answer === undefined)
    return (
      <>
        <Tile name={NAME}>
          <p role="status" className="min-h-72 text-sm leading-6 text-muted">
            Loading the next 30 days…
          </p>
        </Tile>
        {upcoming &&
          createPortal(
            <LoadingTile name={UPCOMING} announce={false} />,
            upcoming,
          )}
      </>
    );
  if (!answer || answer.list === "none")
    return (
      <>
        {!answer && (
          <Tile name={NAME}>
            <Retry name={NAME} retry={retry} />
          </Tile>
        )}
        {bills &&
          upcoming &&
          createPortal(
            <UpcomingTile recurring={recurring} open={open}>
              {bills}
            </UpcomingTile>,
            upcoming,
          )}
      </>
    );
  return (
    <Ahead
      initial={answer.list}
      source={source}
      accounts={accounts}
      first={first}
      onArrived={onArrived}
      version={version}
      about={answer.about}
      onChange={onChange}
      {...rest}
    />
  );
}

function NoAccount() {
  return (
    <p className="text-sm text-muted">
      Add a checking, savings or cash account to see what it will hold.{" "}
      <Link href="/overview#add-account" prefetch={false} className={linkClass}>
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

/** What a day starts with and what is left, and what can be done about it. */
function Day({
  day,
  name,
  accounts,
  open,
  children,
}: {
  day: Moving;
  name: string;
  accounts: Accounts;
  open?: OpenPayment;
  children: (id: string) => ReactNode;
}) {
  const row = "flex justify-between gap-3 border-t border-ink/10 py-2";
  const plans = day.movements.filter(({ kind }) => kind === "planned").length;
  return (
    <div className="px-3 pb-3 text-sm">
      {day.start !== undefined && day.end !== undefined && (
        <dl className="tabular-nums">
          <div className={row}>
            <dt className="text-muted">{name} before</dt>
            <dd>{money(day.start)}</dd>
          </div>
          <div className={row + " font-semibold"}>
            <dt>Projected after</dt>
            <dd>{money(day.end)}</dd>
          </div>
        </dl>
      )}
      {day.movements.map((movement) =>
        movement.kind === "bill" ? (
          <Link
            key={movement.kind + sameDue(movement)}
            {...paymentLink(movement.id, open)}
            className={linkClass + " flex min-h-11 w-fit items-center"}
          >
            Open {movement.name || "this bill"}
          </Link>
        ) : (
          movement.kind === "planned" && (
            <div key={movement.kind + sameDue(movement)}>
              {plans > 1 && (
                <p className="pt-2 font-medium">
                  {movementName(movement, accounts)}
                </p>
              )}
              {children(movement.id)}
            </div>
          )
        ),
      )}
    </div>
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
      {/* On another day, it would be taken for one that is still to come. */}
      {accounts && !planned.moved && (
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
  onChange,
  warning,
  upcoming,
  recurring,
  open: openPayment,
  bills,
}: {
  initial: CashAhead;
  source: CashAheadSource;
  accounts: Accounts;
  first?: string;
  onArrived: () => void;
  version: number;
  /** The version that `initial` is about. */
  about: number;
  onChange?: () => void;
} & Places &
  Known) {
  const id = useId();
  const changes = useChanges(initial, source.load);
  const { list, place, editing, edit, close, saveForm, readAgain, button } =
    changes;
  useEffect(() => {
    if (list !== initial) onChange?.();
  }, [list, initial, onChange]);
  useNewVersion(version, about, readAgain);
  const [account, setAccount] = useState(first);
  const [day, setDay] = useState<string>();
  const [open, setOpen] = useState<string>();
  const balance = useRef<HTMLDivElement>(null);
  // Someone who came from an account sees it at once, also when it is far below.
  useEffect(() => {
    if (!first) return;
    balance.current?.scrollIntoView({ block: "center" });
    onArrived();
  }, [first, onArrived]);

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
  const low = list.accounts.flatMap((each) => {
    const owner = accounts?.find(({ id }) => id === each.account_id)?.name;
    const text = belowZero(each, owner ?? "One account");
    return text ? [{ ...text, id: each.account_id }] : [];
  });
  const moving = current ? movingDays(current) : [];
  const here = new Set(current?.movements.map(sameDue));
  const known = !!current && listsMoves(current, recurring);
  const soon = recurring && billsSoon(recurring);
  // Such as those that a card pays.
  const others = (soon ?? []).filter(
    ({ due, payment }) =>
      !here.has(sameDue(due)) &&
      stillDue(due, payment, list, accounts, recurring),
  );
  const elsewhere = known ? others : [];
  const nothing =
    soon?.length === 0 &&
    list.accounts.every(({ movements }) => !movements.length);
  const note = accounts ? `${name} · Next 30 days` : "Next 30 days";
  return (
    <>
      <Tile
        name={NAME}
        // The choice of an account names it.
        note={list.accounts.length > 1 ? "Next 30 days" : current && note}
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
      >
        {changes.old && <OutOfDate {...changes} />}
        <div ref={balance} className="mt-3">
          {!current ? (
            <NoAccount />
          ) : current.withheld ? (
            <p className="text-sm text-muted">
              {withheldText(current)}{" "}
              {current.withheld !== "currency" && (
                <Link
                  href="/overview#accounts"
                  prefetch={false}
                  className={linkClass}
                >
                  Open Accounts
                </Link>
              )}
            </p>
          ) : (
            <Figures
              key={current.account_id}
              name={name}
              ahead={current}
              day={day}
              pick={setDay}
            />
          )}
        </div>
      </Tile>
      {warning &&
        createPortal(
          low.length > 0 && (
            <ul
              aria-label="Below zero"
              className="space-y-1 rounded-[1.25rem] bg-caution px-4 py-3 leading-6 text-warning"
            >
              {low.map(({ id, falls, then }) => (
                <li key={id}>
                  <strong>{falls}</strong> {then}
                </li>
              ))}
              {changes.old && <li>This may be out of date.</li>}
            </ul>
          ),
          warning,
        )}
      {upcoming &&
        createPortal(
          <UpcomingTile
            note={known ? note : undefined}
            recurring={recurring}
            open={openPayment}
          >
            <div ref={place}>
              {asked.length > 0 && (
                <ul aria-label="Did these happen?" className="mt-3 space-y-2">
                  {asked.map((each) => (
                    <li
                      key={each.id}
                      className={NOTICE_BOX_CLASS + " flex-col"}
                    >
                      <p>
                        {planName(each, accounts)}, {money(each.amount)},{" "}
                        {missedText(each)} It does not count any more.
                      </p>
                      {actions(each)}
                    </li>
                  ))}
                </ul>
              )}
              {(!known || !recurring) &&
                (recurring && current ? (
                  <Bills soon={others} open={openPayment} />
                ) : (
                  bills
                ))}
              {moving.length > 0 && (
                <ul aria-label="Days with movements" className="-mx-3 mt-2">
                  {moving.map((each) => {
                    if (!opens(each))
                      return (
                        <li key={each.day}>
                          <div
                            className={upcomingRow + " hover:bg-transparent"}
                          >
                            <DayRow day={each} accounts={accounts} />
                          </div>
                        </li>
                      );
                    const shown = open === each.day;
                    return (
                      <li
                        key={each.day}
                        className={shown ? "rounded-[1.125rem] bg-page" : ""}
                      >
                        <button
                          type="button"
                          aria-expanded={shown}
                          className={upcomingRow}
                          onClick={() => {
                            setOpen(shown ? undefined : each.day);
                            setDay(each.day);
                            leaveDay();
                          }}
                        >
                          <DayRow day={each} accounts={accounts} />
                        </button>
                        {shown && (
                          <Day
                            day={each}
                            name={name}
                            accounts={accounts}
                            open={openPayment}
                          >
                            {(plan) =>
                              actions(
                                list.planned.find(({ id }) => id === plan),
                              )
                            }
                          </Day>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
              {known && !moving.length && (
                <p className="mt-2 text-sm text-muted">
                  {nothing
                    ? "No scheduled payments or confirmed paydays yet."
                    : "Nothing is scheduled for this account."}
                </p>
              )}
              {elsewhere.length > 0 && (
                <details className="group/more mt-1">
                  <summary className="flex min-h-11 w-fit cursor-pointer items-center gap-1 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2">
                    {elsewhere.length === 1
                      ? "1 bill from another account"
                      : `${elsewhere.length} bills from other accounts`}
                    <ChevronRight
                      size={18}
                      aria-hidden
                      className="shrink-0 group-open/more:rotate-90"
                    />
                  </summary>
                  <Bills soon={elsewhere} open={openPayment} />
                </details>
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
                          <span className="tabular-nums">
                            {money(each.amount)}
                          </span>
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
          </UpcomingTile>,
          upcoming,
        )}
    </>
  );
}

/** Without a balance, only a bill or a plan has something to open. */
const opens = ({ start, movements }: Moving) =>
  start !== undefined ||
  movements.some(({ kind }) => kind === "bill" || kind === "planned");

/** The day with all that moves on it. */
function DayRow({ day, accounts }: { day: Moving; accounts: Accounts }) {
  return (
    <>
      <DateBox day={day.day} />
      <span className="min-w-0 flex-1 space-y-2">
        {day.movements.map((movement) => (
          <span
            key={movement.kind + sameDue(movement)}
            className="flex flex-wrap items-center justify-between gap-x-3"
          >
            <span className="min-w-0">
              <span className="block font-semibold">
                {movementName(movement, accounts)}
              </span>
              <span className="block text-sm text-muted">
                {movementNote(movement)}
              </span>
            </span>
            <span
              className={
                "ml-auto font-bold tabular-nums" +
                (isNegative(movement.amount) ? "" : " text-action")
              }
            >
              {movement.about && "about "}
              {signed(movement.amount, money(movement.amount))}
            </span>
          </span>
        ))}
        {day.end !== undefined && isNegative(day.end) && (
          <span className="block text-sm font-semibold text-error">
            Below zero after this
          </span>
        )}
      </span>
      {opens(day) && (
        <ChevronRight
          size={20}
          aria-hidden
          className="shrink-0 text-muted group-aria-expanded:rotate-90"
        />
      )}
    </>
  );
}

/** The balance alone, with the day that the chart has picked. */
function Figures({
  name,
  ahead,
  day,
  pick,
}: {
  name: string;
  ahead: AccountAhead;
  day?: string;
  pick: (day: string) => void;
}) {
  const days = daysOf(ahead);
  const summary = headline(ahead);
  const lowest = days.findIndex((each) => each.day === ahead.lowest?.day);
  const chosen = days.findIndex((each) => each.day === day);
  const picked = chosen < 0 ? Math.max(lowest, 0) : chosen;
  const shown = days[picked];
  const notes = leftOut(ahead);
  const { since, movements } = ahead;
  if (!summary) return null;
  return (
    <>
      <p className="text-sm text-muted">
        Starting balance {money(ahead.today)} ·{" "}
        {dayLabel(ahead.balance_on ?? "")}
        {since.length > 0 &&
          `, with ${since.length} ${since.length === 1 ? "transaction" : "transactions"} since`}
      </p>
      {movements.length > 0 && (
        <>
          <p className="mt-3">
            <BigAmount
              amount={summary.amount}
              className="text-3xl sm:text-4xl"
            />
          </p>
          <p className="mt-1 text-sm text-muted">{summary.label}</p>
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
        </>
      )}
      <p className="mt-3 text-sm text-muted">
        {movements.length
          ? "Only scheduled payments and confirmed paydays are included. Everyday spending is excluded."
          : "Nothing with a date is known for this account yet, so there is nothing to project."}
      </p>
      <details className="group">
        <summary className="flex min-h-11 w-fit cursor-pointer items-center gap-1 text-sm text-muted focus-visible:outline-2 focus-visible:outline-offset-2">
          What counts
          {notes.length > 0 && `, and ${notes.length} left out`}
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
          <li>Card payments and transfers count only if you plan them.</li>
          <li>
            Each figure is for the end of a day. A payment can still come on
            another day or cost more.
          </li>
        </ul>
      </details>
    </>
  );
}
