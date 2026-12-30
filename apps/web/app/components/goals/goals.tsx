"use client";

import { ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import { dayLabel } from "../cash-flow-view/model";
import { useAnswers } from "../cash-flow-view/requests";
import { money, signed } from "../overview/format";
import { Tile } from "../overview/tile";
import { actionClass, Outcome } from "../planning/outcome";
import { useChanges } from "../planning/use-changes";
import { Retry } from "../report";
import { SECONDARY_BUTTON_CLASS } from "../transactions/transactions.styles";
import { GoalForm, ProgressForm } from "./goal-form";
import {
  editGoal,
  explain,
  monthlyText,
  newGoal,
  share,
  stateText,
  storedGoal,
  thisMonth,
  type Goal,
  type Goals,
  type GoalSource,
} from "./model";

const NAME = "Savings goals";
type Changes = ReturnType<typeof useChanges<Goals>>;

/** Loads by itself, so that a forecast never waits for it. */
export function SavingsGoals({
  source,
  onChange,
}: {
  source: GoalSource;
  /** Something was changed that other figures may use. */
  onChange?: () => void;
}) {
  const { answer, retry } = useAnswers(NAME, source.load);
  if (answer === "none") return null;
  if (!answer)
    return (
      <Tile name={NAME}>
        {answer === undefined ? (
          <p role="status" className="min-h-24 text-sm leading-6 text-muted">
            Loading savings goals…
          </p>
        ) : (
          <Retry name={NAME} retry={retry} />
        )}
      </Tile>
    );
  return <List initial={answer} source={source} onChange={onChange} />;
}

function List({
  initial,
  source,
  onChange,
}: {
  initial: Goals;
  source: GoalSource;
  onChange?: () => void;
}) {
  const changes = useChanges(initial, source.load);
  const { list, place, editing, edit, close, saveForm, button } = changes;
  const [open, setOpen] = useState<string>();
  useEffect(() => {
    if (list !== initial) onChange?.();
  }, [list, initial, onChange]);
  return (
    <Tile name={NAME}>
      <div ref={place} className="mt-3 wrap-anywhere">
        {list.goals.length ? (
          <ul className="-mx-3">
            {list.goals.map((goal) => (
              <Row
                key={goal.id}
                goal={goal}
                month={list.month}
                open={open === goal.id}
                toggle={() => {
                  setOpen(open === goal.id ? undefined : goal.id);
                  // What is typed for a new one stays.
                  if (editing !== "new") close();
                }}
                source={source}
                changes={changes}
              />
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">
            Saving for something? Name it, and see what it takes each month.
          </p>
        )}
        {editing === "new" ? (
          <GoalForm
            start={newGoal()}
            save={async (input) => {
              const saved = source.save({ ...input, isNew: true });
              return saveForm("new", saved, {
                done: `${input.goal.name} is saved.`,
                undo: () => source.remove(input.id),
                // Another goal can be open by now.
                then: () => setOpen(input.id),
              });
            }}
            onCancel={() => close("new")}
          />
        ) : (
          <button
            data-focus="new"
            className={SECONDARY_BUTTON_CLASS + " mt-3"}
            {...button(() => edit("new"))}
          >
            Add a goal
          </button>
        )}
        <Outcome {...changes} />
      </div>
    </Tile>
  );
}

function Row({
  goal,
  month,
  open,
  toggle,
  source,
  changes,
}: {
  goal: Goal;
  month: string;
  open: boolean;
  toggle: () => void;
  source: GoalSource;
  changes: Changes;
}) {
  const monthly = monthlyText(goal, month);
  return (
    <li className={open ? "rounded-[1.125rem] bg-page" : ""}>
      <button
        type="button"
        aria-expanded={open}
        className="group flex min-h-13 w-full items-center gap-3 rounded-[1.125rem] p-3 text-left hover:bg-page focus-visible:outline-2"
        onClick={toggle}
      >
        <span className="min-w-0 flex-1">
          <span className="block font-semibold">{goal.name}</span>
          <span className="block text-sm text-muted">{stateText(goal)}</span>
          <span
            aria-hidden
            className="mt-2 block h-1.5 overflow-hidden rounded-full bg-ink/10"
          >
            <span
              className="block h-full rounded-full bg-action"
              style={{ width: `${share(goal)}%` }}
            />
          </span>
        </span>
        {monthly && (
          <span className="text-right font-bold tabular-nums">
            {money(monthly)}
            <span className="block text-xs font-normal text-muted">
              a month
            </span>
          </span>
        )}
        <ChevronRight
          size={20}
          aria-hidden
          className="shrink-0 text-muted group-aria-expanded:rotate-90"
        />
      </button>
      {open && (
        <Details goal={goal} month={month} source={source} changes={changes} />
      )}
    </li>
  );
}

function Details({
  goal,
  month,
  source,
  changes,
}: {
  goal: Goal;
  month: string;
  source: GoalSource;
  changes: Changes;
}) {
  const { editing, edit, close, run, saveForm, button } = changes;
  const { id, name, progress } = goal;
  const [progressKey, editKey, removeKey] = ["progress", "edit", "remove"].map(
    (each) => `${each}-${id}`,
  );
  const back = () => source.save({ id, goal: storedGoal(goal) });
  if (editing === progressKey)
    return (
      <div className="px-3 pb-3">
        <ProgressForm
          goal={goal}
          save={(input) =>
            saveForm(progressKey, source.saveProgress(input), {
              done: `The progress of ${name} is saved.`,
              undo: () => source.removeProgress({ goal: id, id: input.id }),
            })
          }
          onCancel={() => close(progressKey)}
        />
      </div>
    );
  if (editing === editKey)
    return (
      <div className="px-3 pb-3">
        <GoalForm
          goal={goal}
          start={editGoal(goal)}
          save={(input) =>
            saveForm(editKey, source.save(input), {
              done: `${input.goal.name} is saved.`,
              undo: back,
            })
          }
          onCancel={() => close(editKey)}
        />
      </div>
    );
  const now = thisMonth(goal);
  return (
    <div className="px-3 pb-3 text-sm">
      {explain(goal, month).map((line) => (
        <p key={line} className="mb-2">
          {line}
        </p>
      ))}
      {now && <p className="mb-2 font-semibold">{now}</p>}
      {editing === removeKey ? (
        <div className="flex flex-wrap items-center gap-x-5">
          <p>
            Remove {name}
            {progress.length > 0 && " and its progress"}? Your transactions
            stay.
          </p>
          <button
            data-focus={`${removeKey}-yes`}
            className={actionClass}
            {...button(() => {
              edit(undefined);
              void run(source.remove(id), { done: `${name} is removed.` });
            })}
          >
            Remove
          </button>
          <button className={actionClass} {...button(() => close(removeKey))}>
            Keep it
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap gap-x-5">
          <button
            data-focus={progressKey}
            className={actionClass}
            {...button(() => edit(progressKey))}
          >
            Update progress
          </button>
          <button
            data-focus={editKey}
            className={actionClass}
            {...button(() => edit(editKey))}
          >
            Edit
          </button>
          {goal.state !== "reached" && (
            <button
              className={actionClass}
              {...button(
                () =>
                  void run(
                    source.save({
                      id,
                      goal: { ...storedGoal(goal), paused: !goal.paused },
                    }),
                    {
                      done: `${name} is ${goal.paused ? "resumed" : "paused"}.`,
                      undo: back,
                    },
                  ),
              )}
            >
              {goal.paused ? "Resume" : "Pause"}
            </button>
          )}
          <button
            data-focus={removeKey}
            className={actionClass}
            {...button(() => edit(removeKey, `${removeKey}-yes`))}
          >
            Remove
          </button>
        </div>
      )}
      {progress.length > 0 && (
        <details className="group">
          <summary className="flex min-h-11 w-fit cursor-pointer items-center gap-1 text-muted focus-visible:outline-2 focus-visible:outline-offset-2">
            {progress.length === 1 ? "1 update" : `${progress.length} updates`}
            <ChevronRight
              size={18}
              aria-hidden
              className="shrink-0 group-open:rotate-90"
            />
          </summary>
          <ul className="divide-y divide-ink/10">
            {progress.map((entry) => (
              <li
                key={entry.id}
                className="flex flex-wrap items-center justify-between gap-x-3"
              >
                <span className="text-muted">{dayLabel(entry.made_on)}</span>
                <span className="flex items-center gap-4 tabular-nums">
                  {signed(entry.amount, money(entry.amount))}
                  <button
                    className={actionClass}
                    {...button(
                      () =>
                        void run(
                          source.removeProgress({ goal: id, id: entry.id }),
                          {
                            done: "The update is removed.",
                            undo: () =>
                              source.saveProgress({
                                goal: id,
                                id: entry.id,
                                progress: {
                                  amount: entry.amount,
                                  made_on: entry.made_on,
                                },
                              }),
                          },
                        ),
                    )}
                  >
                    Remove
                    <span className="sr-only">
                      {" "}
                      {money(entry.amount)} of {dayLabel(entry.made_on)}
                    </span>
                  </button>
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
