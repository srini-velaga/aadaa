"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { localToday } from "../bills/draft";
import { useAnswers } from "../cash-flow-view/requests";
import { dayLabel } from "../cash-flow-view/model";
import type { AccountNames } from "../overview/coverage";
import { exactMoney, money } from "../overview/format";
import { ledgerLink, type OpenTransactions } from "../overview/period";
import { linkClass, Tile } from "../overview/tile";
import { Retry } from "../report";
import { UNCATEGORIZED_FILTER } from "../transactions/transactions.filters";
import {
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";
import {
  changePayday,
  comingSkips,
  confirmed,
  editSuggestion,
  expectAgain,
  newPayday,
  often,
  pause,
  payRhythms,
  resume,
  skipNext,
  status,
  undoPayday,
  type Payday,
  type PaydayDraft,
  type Paydays,
  type PaydayResult,
  type PaydaySource,
  type PaydaySuggestion,
} from "./draft";
import { PaydayForm } from "./payday-form";

const action = linkClass + " min-h-11 text-sm font-medium";
const NAME = "Paydays";
const ANY_DAY = { dateFrom: "", dateTo: "" };
const payer = (name: string) => name || "Unknown source";
const about = ({ varies, expected }: Pick<Payday, "varies" | "expected">) =>
  (varies ? "about " : "") + money(expected);

/** Loads by itself, so that a forecast never waits for it. Suggestions are apart. */
export function ExpectedIncome({
  source,
  accounts,
  onOpen,
  onChange,
  onList,
  confirmed,
}: {
  source: PaydaySource;
  accounts: AccountNames;
  onOpen?: OpenTransactions;
  /** Something was changed that other figures may use. */
  onChange?: () => void;
  /** All that is known now. */
  onList?: (list: Paydays) => void;
  /** Where the confirmed ones go. */
  confirmed: HTMLElement | null;
}) {
  const { answer, retry } = useAnswers(NAME, source.load);
  if (answer === "none") return null;
  if (!answer)
    return (
      confirmed &&
      createPortal(
        <Tile name={NAME}>
          {answer === undefined ? (
            <p role="status" className="min-h-24 text-sm leading-6 text-muted">
              Loading paydays…
            </p>
          ) : (
            <Retry name={NAME} retry={retry} />
          )}
        </Tile>,
        confirmed,
      )
    );
  return (
    <Income
      initial={answer}
      source={source}
      accounts={accounts}
      onOpen={onOpen}
      onChange={onChange}
      onList={onList}
      place={confirmed}
    />
  );
}

function Deposits({ rows }: { rows: Payday["deposits"] }) {
  return (
    <ul className="divide-y divide-ink/10 text-sm">
      {rows.map((row) => (
        <li key={row.id} className="flex justify-between gap-3 py-2">
          <span className="text-muted">{dayLabel(row.posted_on)}</span>
          <span className="tabular-nums">{exactMoney(row.amount)}</span>
        </li>
      ))}
    </ul>
  );
}

const suggestionKey = (s: PaydaySuggestion) =>
  `suggestion-${s.deposits[0]?.id}`;
const sameSource = (a: PaydaySuggestion, b: PaydaySuggestion) =>
  a.account_id === b.account_id && a.name === b.name;

/** A form replaces what it was opened from. */
type Editing = {
  key: string;
  draft: PaydayDraft;
  before?: Payday;
  /** Kept, because another change can take it out of the list. */
  suggestion?: PaydaySuggestion;
  deposit?: Paydays["sources"][number];
};
/** Without an undo, it was one itself. */
type Changed = {
  done: string;
  undo?: (now: readonly Payday[]) => Promise<PaydayResult>;
};

function Income({
  initial,
  source,
  accounts,
  onOpen,
  onChange,
  onList,
  place,
}: {
  initial: Paydays;
  source: PaydaySource;
  accounts: AccountNames;
  onOpen?: OpenTransactions;
  onChange?: () => void;
  onList?: (list: Paydays) => void;
  place: HTMLElement | null;
}) {
  const [list, setList] = useState(initial);
  useEffect(() => onList?.(list), [list, onList]);
  useEffect(() => {
    if (list !== initial) onChange?.();
  }, [list, initial, onChange]);
  const [open, setOpen] = useState<string>();
  const [editing, edit] = useState<Editing>();
  const [choosing, choose] = useState(false);
  const [busy, wait] = useState(false);
  const [failed, fail] = useState<string>();
  const [changed, setChanged] = useState<Changed>();
  // What a change led to is said where the change was made.
  const [suggested, atSuggestion] = useState(false);
  // What gets the focus once it is there. What had it can be gone by then.
  const focus = useRef<string>(undefined);
  const tile = useRef<HTMLDivElement>(null);
  const suggestionTile = useRef<HTMLDivElement>(null);
  const unsure = useRef(false);
  const shown = useRef<string>(undefined);
  useEffect(() => {
    shown.current = editing?.key;
  });
  useEffect(() => {
    const key = focus.current;
    if (!key) return;
    const target = [suggestionTile, tile]
      .map(({ current }) =>
        current?.querySelector<HTMLElement>(`[data-focus="${key}"]`),
      )
      .find(Boolean);
    if (!target) return;
    focus.current = undefined;
    target.focus();
  });
  // What was asked before a change must not replace what the change returned.
  const answers = useRef(0);
  const take = (next: Paydays) => {
    answers.current++;
    setList(next);
    // A payday that is gone takes its form along.
    edit((now) =>
      now?.before && !next.paydays.some((p) => p.id === now.before?.id)
        ? undefined
        : now,
    );
  };
  const account = (id: string) => accounts?.find((a) => a.id === id)?.name;
  const { paydays, sources } = list;
  const own = editing?.suggestion;
  // One that got another deposit stays as it was while its form is open.
  const suggestions =
    own && !list.suggestions.some((s) => suggestionKey(s) === editing.key)
      ? [own, ...list.suggestions.filter((s) => !sameSource(s, own))]
      : list.suggestions;
  const button = (run: () => void) =>
    ({
      type: "button",
      "aria-disabled": busy,
      onClick: () => {
        if (!busy) run();
      },
    }) as const;

  /** After a change without an answer, because it may have been stored. */
  async function readAgain() {
    unsure.current = false;
    // An undo writes all of a payday, so it could take this change back too.
    setChanged(undefined);
    // Of two that overlap, only the later one knows the last change.
    const asked = ++answers.current;
    const next = await source.load();
    if (next && next !== "none" && asked === answers.current) take(next);
  }
  function closeForm() {
    edit(undefined);
    if (unsure.current) void readAgain();
  }
  async function change(
    request: Promise<PaydayResult>,
    next: Changed,
    here = suggested,
  ) {
    atSuggestion(here);
    wait(true);
    fail(undefined);
    const answer = await request;
    if (answer.ok) {
      take(answer.list);
      setChanged(next);
      focus.current = next.undo ? "undo" : "done";
    } else {
      fail(answer.error);
      await readAgain();
    }
    wait(false);
  }
  const put = (
    id: string,
    payday: Parameters<typeof source.save>[0]["payday"],
  ) => source.save({ id, payday });
  const update = (
    p: Payday,
    payday: Parameters<typeof source.save>[0]["payday"],
    done: string,
  ) =>
    void change(
      put(p.id, payday),
      { done, undo: (now) => undoPayday(source, p, now) },
      false,
    );

  const form = (key: string) =>
    editing?.key === key && (
      <PaydayForm
        start={editing.draft}
        before={editing.before}
        source={{
          preview: source.preview,
          save: async (input) => {
            const answer = await source.save(input);
            if (answer.ok) unsure.current = false;
            else if (shown.current === key) unsure.current = true;
            else {
              // The form was closed while it was saved.
              atSuggestion(!!editing.suggestion);
              fail(answer.error);
              void readAgain();
            }
            return answer;
          },
        }}
        account={account}
        onSaved={(next, id) => {
          const { before, suggestion: from } = editing;
          atSuggestion(!!from);
          const saved = next.paydays.find((p) => p.id === id);
          fail(undefined);
          take(next);
          setChanged({
            done: `${payer(saved?.name ?? "")} is saved.`,
            undo: (now) =>
              before ? undoPayday(source, before, now) : source.remove(id),
          });
          // Another form can be open by now.
          if (shown.current !== key) return;
          edit(undefined);
          choose(false);
          setOpen(id);
          focus.current = "undo";
        }}
        onCancel={() => {
          closeForm();
          focus.current = key;
        }}
      />
    );

  function suggestion(s: PaydaySuggestion) {
    const [newest] = s.deposits;
    if (!newest) return null;
    const key = suggestionKey(s);
    const name = payer(s.name);
    const into = account(s.account_id);
    const either = s.other_rhythm;
    return (
      <li key={key} className="rounded-[1.125rem] bg-page p-4">
        <h3 className="font-semibold">{name}</h3>
        {editing?.key === key ? (
          form(key)
        ) : (
          <>
            <p className="mt-1 text-sm">
              {either
                ? `${payRhythms[s.rhythm]} or ${payRhythms[either].toLowerCase()}? `
                : `${often(s)}, `}
              {about(s)}
              {into && ` into ${into}`}
            </p>
            {!either && (
              <p className="text-sm">
                {s.next_on < localToday() ? "Expected" : "Next"}{" "}
                {dayLabel(s.next_on)}
              </p>
            )}
            <details className="group">
              <summary className="flex min-h-11 w-fit cursor-pointer items-center gap-1 text-sm text-muted focus-visible:outline-2">
                From {s.deposits.length} deposits
                <ChevronRight
                  size={18}
                  aria-hidden
                  className="shrink-0 group-open:rotate-90"
                />
              </summary>
              <Deposits rows={s.deposits} />
            </details>
            <div className="mt-1 flex flex-wrap gap-2">
              {either ? (
                [s.rhythm, either].map((rhythm, i) => (
                  <button
                    key={rhythm}
                    data-focus={i ? undefined : key}
                    className={SECONDARY_BUTTON_CLASS}
                    {...button(() =>
                      edit({
                        key,
                        suggestion: s,
                        draft: editSuggestion(s, rhythm),
                      }),
                    )}
                  >
                    {payRhythms[rhythm]}
                    <span className="sr-only">, {name}</span>
                  </button>
                ))
              ) : (
                <>
                  <button
                    className={PRIMARY_BUTTON_CLASS}
                    {...button(() => {
                      const id = crypto.randomUUID();
                      void change(
                        put(id, confirmed(s)),
                        {
                          done: `${name} is confirmed.`,
                          undo: () => source.remove(id),
                        },
                        true,
                      );
                    })}
                  >
                    Confirm<span className="sr-only"> {name}</span>
                  </button>
                  <button
                    data-focus={key}
                    className={SECONDARY_BUTTON_CLASS}
                    {...button(() =>
                      edit({ key, suggestion: s, draft: editSuggestion(s) }),
                    )}
                  >
                    Edit<span className="sr-only"> {name}</span>
                  </button>
                </>
              )}
              <button
                className={SECONDARY_BUTTON_CLASS}
                {...button(() => {
                  const deposit = newest.id;
                  void change(
                    source.dismiss({ deposit, dismissed: true }),
                    {
                      done: `${name} is not suggested any more.`,
                      undo: () => source.dismiss({ deposit, dismissed: false }),
                    },
                    true,
                  );
                })}
              >
                Dismiss<span className="sr-only"> {name}</span>
              </button>
            </div>
          </>
        )}
      </li>
    );
  }

  function details(p: Payday) {
    const name = payer(p.name);
    const next = p.next_on;
    const into = account(p.account_id);
    return (
      <div className="px-3 pb-3">
        <p className="text-sm text-muted">
          {often(p)}
          {into && `, into ${into}`}
        </p>
        <Deposits rows={p.deposits.slice(0, 6)} />
        <div className="mt-1 flex flex-wrap gap-x-5">
          <button
            data-focus={p.id + "-change"}
            className={action}
            {...button(() =>
              edit({
                key: p.id + "-change",
                draft: changePayday(p),
                before: p,
              }),
            )}
          >
            Change
          </button>
          {next && (
            <button
              className={action}
              {...button(() =>
                update(p, skipNext(p, next), `${dayLabel(next)} is skipped.`),
              )}
            >
              Skip {dayLabel(next)}
            </button>
          )}
          {comingSkips(p).map((day) => (
            <button
              key={day}
              className={action}
              {...button(() =>
                update(p, expectAgain(p, day), `${dayLabel(day)} is expected.`),
              )}
            >
              Expect {dayLabel(day)} again
            </button>
          ))}
          {p.state === "paused" ? (
            <button
              className={action}
              {...button(() => update(p, resume(p), `${name} goes on.`))}
            >
              Resume
            </button>
          ) : (
            p.state !== "stopped" && (
              <button
                className={action}
                {...button(() => update(p, pause(p), `${name} is paused.`))}
              >
                Pause
              </button>
            )
          )}
          <button
            className={action}
            {...button(
              () =>
                void change(
                  source.remove(p.id),
                  {
                    done: `${name} is removed.`,
                    undo: (now) => undoPayday(source, p, now),
                  },
                  false,
                ),
            )}
          >
            Remove
          </button>
        </div>
      </div>
    );
  }

  const outcome = (failed || changed) && (
    <>
      {failed && (
        <p role="alert" className="mt-3 text-sm font-semibold text-error">
          {failed}
        </p>
      )}
      {changed && (
        <p className="mt-3 flex min-h-11 flex-wrap items-center gap-x-3 text-sm">
          <span role="status" tabIndex={-1} data-focus="done">
            {changed.done}
          </span>
          {/* A form would save what it was opened with, over the undo. */}
          {changed.undo && !editing && (
            <button
              data-focus="undo"
              className={action}
              {...button(
                () =>
                  changed.undo &&
                  void change(changed.undo(paydays), { done: "Undone." }),
              )}
            >
              Undo
            </button>
          )}
          <button
            className={action}
            {...button(() => {
              // The button goes away with the words.
              const place = tile.current ?? suggestionTile.current;
              if (place) place.tabIndex = -1;
              place?.focus({ preventScroll: true });
              setChanged(undefined);
            })}
          >
            Dismiss
          </button>
        </p>
      )}
    </>
  );
  const chosen = editing?.deposit;
  const known = (
    <Tile name={NAME}>
      <div ref={tile} className="mt-3 wrap-anywhere">
        {paydays.length > 0 && (
          <ul className="-mx-3">
            {paydays.map((p) => {
              const current = open === p.id;
              return (
                <li
                  key={p.id}
                  className={current ? "rounded-[1.125rem] bg-page" : ""}
                >
                  <button
                    type="button"
                    aria-expanded={current}
                    className="group flex min-h-13 w-full items-center gap-3 rounded-[1.125rem] p-3 text-left hover:bg-page focus-visible:outline-2"
                    onClick={() => {
                      setOpen(current ? undefined : p.id);
                      closeForm();
                    }}
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block font-semibold">
                        {payer(p.name)}
                      </span>
                      <span className="block text-sm text-muted">
                        {status(p)}
                      </span>
                    </span>
                    {p.next_on && (
                      <span className="text-right font-bold tabular-nums">
                        {about(p)}
                      </span>
                    )}
                    <ChevronRight
                      size={20}
                      aria-hidden
                      className="shrink-0 text-muted group-aria-expanded:rotate-90"
                    />
                  </button>
                  {current &&
                    (editing?.key === p.id + "-change" ? (
                      <div className="px-3 pb-3">{form(p.id + "-change")}</div>
                    ) : (
                      details(p)
                    ))}
                </li>
              );
            })}
          </ul>
        )}
        {!paydays.length && !suggestions.length && (
          <>
            <p className="text-sm text-muted">
              {sources.length
                ? "No regular pay found. It takes"
                : "Regular pay shows here after"}{" "}
              three similar deposits that count as income. Without a category,
              they don’t.
            </p>
            <Link
              {...ledgerLink(ANY_DAY, onOpen, UNCATEGORIZED_FILTER)}
              prefetch={false}
              className={action + " flex w-fit items-center"}
            >
              See those without a category
            </Link>
          </>
        )}
        {(chosen || sources.length > 0) &&
          (chosen ? (
            <div className="mt-3 rounded-[1.125rem] bg-page p-4">
              <h3 className="font-semibold">{payer(chosen.merchant ?? "")}</h3>
              {form(`source-${chosen.id}`)}
            </div>
          ) : (
            <>
              <button
                type="button"
                data-focus="add"
                aria-expanded={choosing}
                className={action + " mt-2"}
                onClick={() => choose(!choosing)}
              >
                {paydays.length || suggestions.length
                  ? "Add another payday"
                  : "Set up a payday"}
              </button>
              {choosing && (
                <ul
                  aria-label="Choose a deposit"
                  className="divide-y divide-ink/10 rounded-[1.125rem] bg-page px-4"
                >
                  {sources.map((row) => (
                    <li key={row.id}>
                      <button
                        data-focus={`source-${row.id}`}
                        className="flex min-h-12 w-full items-center gap-3 py-2 text-left text-sm focus-visible:outline-2"
                        {...button(() =>
                          edit({
                            key: `source-${row.id}`,
                            deposit: row,
                            draft: newPayday(row.id),
                          }),
                        )}
                      >
                        <span className="min-w-0 flex-1">
                          {payer(row.merchant ?? "")}
                          <span className="block text-xs leading-5 text-muted">
                            {dayLabel(row.posted_on)}
                          </span>
                        </span>
                        <span className="tabular-nums">
                          {exactMoney(row.amount)}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          ))}
        {!suggested && outcome}
      </div>
    </Tile>
  );
  const several = suggestions.length > 1;
  // A suggestion says it all until there is something else.
  const more =
    paydays.length > 0 ||
    !suggestions.length ||
    sources.length > 0 ||
    chosen ||
    (!suggested && outcome);
  return (
    <>
      {suggestions.length > 0 ? (
        <Tile
          name={several ? "Are these your paydays?" : "Is this your payday?"}
        >
          <div ref={suggestionTile}>
            <ul aria-label="Suggested paydays" className="mt-3 space-y-3">
              {suggestions.map(suggestion)}
            </ul>
            <p className="mt-3 text-sm text-muted">
              Excluded from projections until confirmed.
            </p>
            {suggested && outcome}
          </div>
        </Tile>
      ) : (
        suggested &&
        outcome && (
          <div
            ref={suggestionTile}
            className="rounded-[1.75rem] bg-white px-5 pt-2 pb-5 sm:px-7"
          >
            {outcome}
          </div>
        )
      )}
      {place && more && createPortal(known, place)}
    </>
  );
}
