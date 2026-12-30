"use client";

import { useState } from "react";
import { localToday } from "../bills/draft";
import { PlanningForm } from "../planning/form";
import {
  monthName,
  readGoal,
  readProgress,
  startMonths,
  type Goal,
  type GoalChoice,
  type GoalDraft,
  type ProgressChoice,
} from "./model";

const optional = <span className="font-normal text-muted"> (if you like)</span>;

export function GoalForm({
  goal: stored,
  start,
  save,
  onCancel,
}: {
  /** The one that is being changed. */
  goal?: Goal;
  start: GoalDraft;
  save: (input: {
    id: string;
    goal: GoalChoice;
  }) => Promise<string | undefined>;
  onCancel: () => void;
}) {
  // The same one when a save is repeated, so that no goal is there twice.
  const [id] = useState(() => stored?.id ?? crypto.randomUUID());
  const [draft, setDraft] = useState(start);
  const { problems, goal } = readGoal(draft, {
    paused: stored?.paused,
    due: stored?.due_on,
  });
  return (
    <PlanningForm
      name="Savings goal"
      action="Save goal"
      note="A goal moves no money and changes none of your totals."
      problems={{ ...problems, startsOn: undefined }}
      save={async () => goal && save({ id, goal })}
      onCancel={onCancel}
    >
      {({ field, row, changed }) => {
        const change = (next: Partial<GoalDraft>) => {
          changed();
          setDraft({ ...draft, ...next });
        };
        const amount = (name: "target" | "start" | "monthly") => (
          <input
            {...field(name)}
            type="text"
            inputMode="decimal"
            autoComplete="off"
            value={draft[name]}
            onChange={(event) => change({ [name]: event.target.value })}
          />
        );
        return (
          <>
            {row(
              "name",
              "Name",
              <input
                {...field("name")}
                type="text"
                maxLength={60}
                autoComplete="off"
                value={draft.name}
                onChange={(event) => change({ name: event.target.value })}
              />,
            )}
            {row("target", "Target", amount("target"))}
            {row(
              "start",
              stored?.progress.length ? "Had at the start" : "Have so far",
              amount("start"),
            )}
            {row(
              "dueOn",
              <>Date{optional}</>,
              <input
                {...field("dueOn")}
                type="date"
                max="9999-12-31"
                autoComplete="off"
                value={draft.dueOn}
                onChange={(event) => change({ dueOn: event.target.value })}
              />,
            )}
            {row(
              "startsOn",
              "First month",
              <select
                {...field("startsOn")}
                value={draft.startsOn}
                onChange={(event) => change({ startsOn: event.target.value })}
              >
                {startMonths(start.startsOn).map((month) => (
                  <option key={month} value={month}>
                    {monthName(month)}
                  </option>
                ))}
              </select>,
            )}
            {row(
              "monthly",
              <>Your own monthly amount{optional}</>,
              amount("monthly"),
            )}
          </>
        );
      }}
    </PlanningForm>
  );
}

/** What was added to a goal, or taken out. */
export function ProgressForm({
  goal,
  save,
  onCancel,
}: {
  goal: Goal;
  save: (input: {
    goal: string;
    id: string;
    progress: ProgressChoice;
  }) => Promise<string | undefined>;
  onCancel: () => void;
}) {
  const [id] = useState(() => crypto.randomUUID());
  const [draft, setDraft] = useState(() => ({
    out: false,
    amount: "",
    madeOn: localToday(),
  }));
  const { problems, progress } = readProgress(draft, goal.saved);
  return (
    <PlanningForm
      name={`Progress of ${goal.name}`}
      action="Save progress"
      note="This only updates the goal. It is no transaction."
      problems={{ out: undefined, ...problems }}
      save={async () => progress && save({ goal: goal.id, id, progress })}
      onCancel={onCancel}
    >
      {({ field, row, changed }) => {
        const change = (next: Partial<typeof draft>) => {
          changed();
          setDraft({ ...draft, ...next });
        };
        return (
          <>
            {row(
              "out",
              "What happened",
              <select
                {...field("out")}
                value={draft.out ? "out" : "in"}
                onChange={(event) =>
                  change({ out: event.target.value === "out" })
                }
              >
                <option value="in">I added money</option>
                <option value="out">I took money out</option>
              </select>,
            )}
            {row(
              "amount",
              "Amount",
              <input
                {...field("amount")}
                type="text"
                inputMode="decimal"
                autoComplete="off"
                value={draft.amount}
                onChange={(event) => change({ amount: event.target.value })}
              />,
            )}
            {row(
              "madeOn",
              "Day",
              <input
                {...field("madeOn")}
                type="date"
                max={localToday()}
                autoComplete="off"
                value={draft.madeOn}
                onChange={(event) => change({ madeOn: event.target.value })}
              />,
            )}
          </>
        );
      }}
    </PlanningForm>
  );
}
