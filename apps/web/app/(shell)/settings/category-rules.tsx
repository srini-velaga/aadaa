import { Tags } from "lucide-react";
import { useId, useState } from "react";
import { Retry } from "../../components/report";
import {
  categoryEffect,
  categoryLabel,
  countTransactions,
} from "../../components/transactions/transactions.format";
import {
  ICON_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";
import type { TransactionCategoryOption } from "../../components/transactions/transactions.types";
import {
  categories as builtIn,
  choosable,
  UNLINKED_CARDS,
} from "../transactions/filters";
import { EditableRow, useSaves } from "./editable-row";
import { type Rule, ruleName, ruleSource } from "./rules";

const NAME = "Categories you always use";
const spending = choosable(builtIn).filter((category) => category.spending);

/** One keyword, with the panel to change or remove its category. */
function RuleRow({
  rule,
  categories,
  busy,
  onChange,
  onRemove,
}: {
  rule: Rule;
  categories: readonly TransactionCategoryOption[];
  busy: boolean;
  onChange: (category: string) => void;
  onRemove: () => void;
}) {
  const id = useId();
  const [choice, setChoice] = useState(rule.category);
  const count = countTransactions(rule.transactions);
  const name = ruleName(rule);
  // An older rule, for exactly one merchant, stays within the built-in spending ones.
  const choices = rule.keyword === null ? spending : choosable(categories);
  const forCard = rule.category === UNLINKED_CARDS;
  const kind = forCard
    ? "Card in"
    : rule.keyword === null
      ? "Exactly"
      : "Contains";
  return (
    <EditableRow
      name={name}
      title={`${kind} ${name}`}
      note={`${categoryLabel(rule.category, categories)}, used for ${count}`}
      busy={busy}
      unchanged={choice === rule.category}
      changeable={!forCard}
      submitLabel={(task) =>
        task === "change" ? "Save category" : "Stop using it"
      }
      onSubmit={(task) => (task === "change" ? onChange(choice) : onRemove())}
      onReset={() => setChoice(rule.category)}
    >
      {(task) => (
        <>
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
        </>
      )}
    </EditableRow>
  );
}

/** Lists the keywords whose category the person chose for good. */
export function CategoryRules({
  source,
  rules,
  categories,
  reload,
}: {
  source: ReturnType<typeof ruleSource>;
  /** Undefined while loading, and null when they could not be loaded. */
  rules: Rule[] | null | undefined;
  categories: readonly TransactionCategoryOption[];
  reload: () => void;
}) {
  const { busy, run, status } = useSaves(reload);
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
      {status}
      {rules === null ? (
        <Retry name={NAME} retry={reload} />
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
              categories={categories}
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
    </section>
  );
}
