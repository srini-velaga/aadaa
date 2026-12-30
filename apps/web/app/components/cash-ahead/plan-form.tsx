"use client";

import { useState } from "react";
import { PlanningForm } from "../planning/form";
import {
  canPayFrom,
  canPayTo,
  GONE,
  readPlan,
  type Accounts,
  type PlanDraft,
  type PlannedChoice,
} from "./model";

/** A card payment, a transfer or any other payment on one day. */
export function PlanForm({
  id: given,
  start,
  accounts,
  save,
  onCancel,
}: {
  /** Of the one that is being changed. */
  id?: string;
  start: PlanDraft;
  accounts: NonNullable<Accounts>;
  /** Resolves to what is wrong. After a save, this form is gone. */
  save: (input: {
    id: string;
    plan: PlannedChoice;
  }) => Promise<string | undefined>;
  onCancel: () => void;
}) {
  // The same one when a save is repeated, so that nothing is planned twice.
  const [id] = useState(() => given ?? crypto.randomUUID());
  const [draft, setDraft] = useState(start);
  const { problems, plan } = readPlan(draft);
  const options = (list: NonNullable<Accounts>) =>
    list.map(({ id, name }) => (
      <option key={id} value={id}>
        {name}
      </option>
    ));
  const choose = <option value={GONE}>Choose an account</option>;
  return (
    <PlanningForm
      name="Planned payment"
      action="Save plan"
      note="This moves no money. It only shows what your accounts will hold."
      problems={problems}
      save={async () => plan && save({ id, plan })}
      onCancel={onCancel}
    >
      {({ field, row, changed }) => {
        const change = (next: Partial<PlanDraft>) => {
          changed();
          setDraft({ ...draft, ...next });
        };
        return (
          <>
            {row(
              "from",
              "From",
              <select
                {...field("from")}
                value={draft.from}
                onChange={(event) => change({ from: event.target.value })}
              >
                {draft.from === GONE && choose}
                {options(accounts.filter(canPayFrom))}
              </select>,
            )}
            {row(
              "to",
              "To",
              <select
                {...field("to")}
                value={draft.to}
                onChange={(event) => change({ to: event.target.value })}
              >
                {draft.to === GONE && choose}
                <option value="">Somewhere else</option>
                {options(accounts.filter(canPayTo))}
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
              "dueOn",
              "Day",
              <input
                {...field("dueOn")}
                type="date"
                max="9999-12-31"
                autoComplete="off"
                value={draft.dueOn}
                onChange={(event) => change({ dueOn: event.target.value })}
              />,
            )}
          </>
        );
      }}
    </PlanningForm>
  );
}
