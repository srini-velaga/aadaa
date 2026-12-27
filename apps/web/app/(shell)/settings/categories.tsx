"use client";

import { Shapes } from "lucide-react";
import { useState } from "react";
import { CategoryIcon } from "../../components/category";
import { Retry, useAnswer, useRequest } from "../../components/report";
import {
  CategoryFields,
  effectName,
} from "../../components/transactions/category-fields";
import { countTransactions } from "../../components/transactions/transactions.format";
import {
  ICON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";
import type { NewCategory } from "../../components/transactions/transactions.types";
import type { Session } from "../../session/session";
import { useFirstLoad } from "../../session/use-first-load";
import { withOwn } from "../transactions/filters";
import { CategoryRules } from "./category-rules";
import { EditableRow, useSaves } from "./editable-row";
import { type OwnCategory, ownCategoryUse } from "./own-categories";
import { ruleSource } from "./rules";

const NAME = "Your own categories";

function load(session: Session) {
  const own = ownCategoryUse(session);
  const rules = ruleSource(session);
  return { own, rules, firstOwn: own.list(), firstRules: rules.list() };
}

function CategoryRow({
  category,
  busy,
  onChange,
  onRemove,
}: {
  category: OwnCategory;
  busy: boolean;
  onChange: (value: NewCategory) => void;
  onRemove: () => void;
}) {
  const { id, name, transactions, rules } = category;
  const saved: NewCategory = { name, countsAs: category.counts_as };
  const [value, setValue] = useState(saved);
  const count = countTransactions(transactions);
  const recounts = value.countsAs !== saved.countsAs && transactions > 0;
  return (
    <EditableRow
      name={name}
      title={name}
      note={`${effectName(saved.countsAs)}, ${count}`}
      icon={<CategoryIcon category={id} categories={withOwn([category])} />}
      busy={busy}
      unchanged={
        !value.name.trim() ||
        (value.name === name && value.countsAs === saved.countsAs)
      }
      submitLabel={(task) =>
        task === "remove"
          ? transactions
            ? `Remove from ${count}`
            : "Remove"
          : recounts
            ? `Change ${count}`
            : "Save"
      }
      onSubmit={(task) => (task === "change" ? onChange(value) : onRemove())}
      onReset={() => setValue(saved)}
    >
      {(task) =>
        task === "change" ? (
          <>
            <CategoryFields value={value} disabled={busy} onChange={setValue} />
            {recounts ? (
              <p className="mt-3 text-sm leading-6">
                {count} will{" "}
                {value.countsAs === "not_counted"
                  ? "no longer count"
                  : `count as ${value.countsAs}`}
                , in past months too.
              </p>
            ) : null}
          </>
        ) : (
          <p className="text-sm leading-6">
            {transactions
              ? `${count} will go back to the category from before, in past months too.`
              : "No transaction uses it."}
            {rules === 1
              ? " The keyword that always gives it will be removed too."
              : rules
                ? ` The ${rules} keywords that always give it will be removed too.`
                : ""}
          </p>
        )
      }
    </EditableRow>
  );
}

function OwnCategories({
  source,
  own,
  reload,
}: {
  source: ReturnType<typeof ownCategoryUse>;
  own: OwnCategory[] | null | undefined;
  reload: () => void;
}) {
  const { busy, run, status, started } = useSaves(reload);
  // They are made where a category is chosen, so there is nothing to say without any.
  if (!own?.length && own !== null && !started) return null;
  return (
    <section
      aria-labelledby="own-categories-heading"
      className={`${TILE_CLASS} mb-4 wrap-anywhere text-ink`}
    >
      <span aria-hidden="true" className={ICON_CLASS}>
        <Shapes size={20} />
      </span>
      <h2
        id="own-categories-heading"
        className="mt-4 mb-4 text-2xl font-bold tracking-tight"
      >
        {NAME}
      </h2>
      {status}
      {own === null ? (
        <Retry name={NAME} retry={reload} />
      ) : own?.length ? (
        <ul className="border-b border-ink/10">
          {own.map((category) => (
            <CategoryRow
              // A change that was saved closes its panel.
              key={category.id + category.counts_as + category.name}
              category={category}
              busy={busy}
              onChange={(value) =>
                void run(source.change(category, value), "Saved.")
              }
              onRemove={() =>
                void run(source.remove(category), `${category.name} removed.`)
              }
            />
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function Loaded({
  own: ownSource,
  rules: rulesSource,
  firstOwn,
  firstRules,
}: ReturnType<typeof load>) {
  const ownRequest = useRequest(firstOwn, ownSource.list);
  const rulesRequest = useRequest(firstRules, rulesSource.list);
  const own = useAnswer(ownRequest.request);
  const rules = useAnswer(rulesRequest.request);
  // Each can change what the other shows.
  function reload() {
    ownRequest.retry();
    rulesRequest.retry();
  }
  return (
    <>
      <CategoryRules
        source={rulesSource}
        rules={own === undefined ? undefined : rules}
        categories={withOwn(own ?? [])}
        reload={reload}
      />
      <OwnCategories source={ownSource} own={own} reload={reload} />
    </>
  );
}

/** The owner's own categories, and the ones that a keyword always gives. */
export function Categories({ session }: { session: Session }) {
  const loaded = useFirstLoad(session, load);
  return loaded ? <Loaded {...loaded} /> : null;
}
