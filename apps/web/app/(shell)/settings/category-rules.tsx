"use client";

import { AlertCircle, Tags } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { Retry, useAnswer, useRequest } from "../../components/report";
import {
  categoryEffect,
  categoryLabel,
  countTransactions,
} from "../../components/transactions/transactions.format";
import {
  ERROR_BOX_CLASS,
  ICON_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";
import type { Session } from "../../session/session";
import { useFirstLoad } from "../../session/use-first-load";
import { categories } from "../transactions/filters";
import { type Rule, ruleName, type RuleResult, ruleSource } from "./rules";

const NAME = "Categories you always use";
const spending = categories.filter((category) => category.spending);

function load(session: Session) {
  const source = ruleSource(session);
  return { source, rules: source.list() };
}

/** One keyword, with the panel to change or remove its category. */
function RuleRow({
  rule,
  busy,
  onChange,
  onRemove,
}: {
  rule: Rule;
  busy: boolean;
  onChange: (category: string) => void;
  onRemove: () => void;
}) {
  const id = useId();
  const [task, setTask] = useState<"change" | "remove" | null>(null);
  const [choice, setChoice] = useState(rule.category);
  const panelRef = useRef<HTMLDivElement>(null);
  const changeRef = useRef<HTMLButtonElement>(null);
  const removeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (task) panelRef.current?.focus();
  }, [task]);
  const count = countTransactions(rule.transactions);
  const name = ruleName(rule);
  // An older rule, for exactly one merchant, stays within spending.
  const choices = rule.keyword === null ? spending : categories;

  // Buttons stay focusable while busy, so that a failure keeps the person's place.
  function press(pressed: "change" | "remove") {
    if (busy) return;
    if (task === pressed) close();
    else setTask(pressed);
  }

  function close() {
    (task === "remove" ? removeRef : changeRef).current?.focus();
    setTask(null);
    setChoice(rule.category);
  }

  return (
    <li className="border-t border-ink/10 py-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <div className="min-w-0 flex-1 basis-48">
          <p id={`${id}-name`} className="font-medium">
            {rule.keyword === null ? "Exactly" : "Contains"} {name}
          </p>
          <p className="mt-0.5 text-sm text-muted">
            {categoryLabel(rule.category, categories)}, used for {count}
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            ref={changeRef}
            aria-label={`Change ${name}`}
            aria-expanded={task === "change"}
            aria-disabled={busy}
            onClick={() => press("change")}
            className={SECONDARY_BUTTON_CLASS}
          >
            Change
          </button>
          <button
            type="button"
            ref={removeRef}
            aria-label={`Remove ${name}`}
            aria-expanded={task === "remove"}
            aria-disabled={busy}
            onClick={() => press("remove")}
            className={SECONDARY_BUTTON_CLASS}
          >
            Remove
          </button>
        </div>
      </div>
      {task ? (
        <div
          ref={panelRef}
          tabIndex={-1}
          role="group"
          aria-labelledby={`${id}-name`}
          className="mt-4 rounded-2xl bg-page p-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          {task === "change" ? (
            <>
              <label htmlFor={`${id}-category`} className={LABEL_CLASS}>
                Category to always use
              </label>
              <select
                id={`${id}-category`}
                value={choice}
                disabled={busy}
                onChange={(event) => setChoice(event.target.value)}
                className={INPUT_CLASS}
              >
                {choices.map((category) => (
                  <option key={category.id} value={category.id}>
                    {category.label}
                  </option>
                ))}
              </select>
              <p className="mt-2 text-sm leading-6 text-muted">
                {categoryEffect(choice, categories)}
              </p>
            </>
          ) : null}
          <p className="mt-3 text-sm leading-6">
            {rule.transactions === 0
              ? "No transaction uses this now, so no past month changes."
              : task === "change"
                ? `This also changes ${count} from before, and your income and spending in those months.`
                : `${count} will go back to the category from before. Your income and spending in those months can change with them.`}
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              type="button"
              aria-disabled={busy}
              disabled={task === "change" && choice === rule.category}
              onClick={() => {
                if (busy) return;
                if (task === "change") onChange(choice);
                else onRemove();
              }}
              className={`${PRIMARY_BUTTON_CLASS} disabled:cursor-not-allowed disabled:bg-muted`}
            >
              {task === "change" ? "Save category" : "Stop using it"}
            </button>
            <button
              type="button"
              aria-disabled={busy}
              onClick={() => busy || close()}
              className={SECONDARY_BUTTON_CLASS}
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}
    </li>
  );
}

function Loaded({ source, rules: initial }: ReturnType<typeof load>) {
  const { request, retry } = useRequest(initial, source.list);
  const rules = useAnswer(request);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const statusRef = useRef<HTMLParagraphElement>(null);

  async function run(work: Promise<RuleResult>, done: string) {
    setBusy(true);
    setError("");
    setMessage("");
    const result = await work;
    setBusy(false);
    if (result.ok) {
      setMessage(done);
      // The row can be gone, and its buttons with it.
      statusRef.current?.focus();
    } else setError(result.error);
    // Also after a failure, because the list may be out of date.
    retry();
  }

  return (
    <>
      {error ? (
        <p role="alert" className={`${ERROR_BOX_CLASS} mb-4`}>
          <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
          {error}
        </p>
      ) : null}
      <p
        ref={statusRef}
        role="status"
        tabIndex={-1}
        className={
          message || busy
            ? "mb-4 w-fit rounded text-sm leading-6 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
            : "sr-only"
        }
      >
        {busy ? "Saving your choice…" : message}
      </p>
      {rules === null ? (
        <Retry name={NAME} retry={retry} />
      ) : rules === undefined ? (
        <p role="status">Loading your categories…</p>
      ) : rules.length === 0 ? (
        <p className="leading-7 text-muted">
          None yet. Open a transaction, choose a category for it, then use it
          for new ones too.
        </p>
      ) : (
        <ul className="border-b border-ink/10">
          {rules.map((rule) => (
            <RuleRow
              // A change that was saved closes its panel.
              key={rule.id + rule.category}
              rule={rule}
              busy={busy}
              onChange={(category) =>
                void run(
                  source.change(rule, category),
                  `Saved. ${ruleName(rule)} is now always ${categoryLabel(category, categories)}.`,
                )
              }
              onRemove={() =>
                void run(
                  source.remove(rule),
                  `${ruleName(rule)} no longer has a category you always use.`,
                )
              }
            />
          ))}
        </ul>
      )}
    </>
  );
}

/** Lists the keywords whose category the person chose for good. */
export function CategoryRules({ session }: { session: Session }) {
  const loaded = useFirstLoad(session, load);
  return (
    <section
      id="categories"
      aria-labelledby="categories-heading"
      className={`${TILE_CLASS} mb-4 scroll-mt-4 wrap-anywhere text-ink`}
    >
      <span aria-hidden="true" className={ICON_CLASS}>
        <Tags size={20} />
      </span>
      <h2
        id="categories-heading"
        className="mt-4 text-2xl font-bold tracking-tight"
      >
        {NAME}
      </h2>
      <p className="mt-3 mb-4 max-w-prose leading-7 text-muted">
        Transactions with these words in their description get the category you
        chose. If several match, the longest wins. A category you set on a
        single transaction always comes first.
      </p>
      {loaded ? <Loaded {...loaded} /> : <p>Loading your categories…</p>}
    </section>
  );
}
