import { useEffect, useRef, useState } from "react";
import { ArrowRight } from "lucide-react";
import {
  CategoryOptions,
  PickerProblem,
  PickerWindow,
} from "./category-picker";
import {
  categoryEffect,
  categoryLabel,
  countTransactions,
} from "./transactions.format";
import {
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "./transactions.styles";
import type {
  PreviewSelectionResult,
  SaveSelectionResult,
  SelectedRow,
  SelectionSource,
  TransactionCategoryOption,
  TransactionRecord,
} from "./transactions.types";

/** What they have now, such as “Groceries” or “Groceries 2, Travel 1”. */
export function describeBefore(
  rows: readonly SelectedRow[],
  categories: readonly TransactionCategoryOption[],
): string {
  const counts = [
    ...Map.groupBy(rows, ({ category }) => categoryLabel(category, categories)),
  ].sort(
    ([a, some], [b, others]) =>
      others.length - some.length || a.localeCompare(b),
  );
  if (counts.length > 3) return `${counts.length} categories`;
  return counts
    .map(
      ([label, { length }]) => label + (counts.length > 1 ? ` ${length}` : ""),
    )
    .join(", ");
}

/** Why some of the chosen ones stay as they are. */
export function describeUnchanged(rows: readonly SelectedRow[]): string[] {
  const count = (...outcomes: SelectedRow["outcome"][]) =>
    rows.filter(({ outcome }) => outcomes.includes(outcome)).length;
  const moves = count("transfer", "card_payment");
  const gone = count("not_found");
  return [
    moves === 1
      ? "1 may move money between accounts or pay a card. Open it to change it."
      : moves > 1 &&
        `${moves} may move money between accounts or pay a card. Open each one to change it.`,
    gone === 1
      ? "1 was replaced by a newer version."
      : gone > 1 && `${gone} were replaced by newer versions.`,
  ].filter((reason) => reason !== false);
}

/** One category for the chosen transactions, after a look at what would change. */
export function ChangeSelection({
  chosen,
  categories,
  source,
  onSaved,
  onOutdated,
  onClose,
}: {
  chosen: readonly string[];
  categories: readonly TransactionCategoryOption[];
  source: SelectionSource;
  onSaved: (
    transactions: readonly TransactionRecord[],
    message: string,
    changed: readonly string[],
  ) => void;
  /** After a save that was refused, or that nobody confirmed. */
  onOutdated: () => void;
  onClose: () => void;
}) {
  // The list behind can be read again meanwhile.
  const [ids] = useState(chosen);
  const [category, setCategory] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  const [answer, setAnswer] = useState<{
    key: string;
    result: PreviewSelectionResult;
  } | null>(null);
  const [save, setSave] = useState<
    "idle" | "saving" | "saved" | Extract<SaveSelectionResult, { ok: false }>
  >("idle");
  const saving = useRef(false);
  const stepRef = useRef<HTMLParagraphElement>(null);
  const key = `${category} ${round}`;
  const { preview } = source;

  useEffect(() => stepRef.current?.focus(), [category]);
  useEffect(() => {
    if (category === null) return;
    let wanted = true;
    void preview({ category, ids })
      .catch(() => ({
        ok: false as const,
        error: "We could not check what would change. Check your connection.",
      }))
      .then((result) => wanted && setAnswer({ key, result }));
    return () => {
      wanted = false;
    };
  }, [preview, category, ids, key]);

  const result = answer?.key === key ? answer.result : null;
  const rows = result?.ok ? result.rows : [];
  const changing = rows.filter(({ outcome }) => outcome === "changes");
  const same = rows.filter(({ outcome }) => outcome === "same").length;
  const reasons = describeUnchanged(rows);
  const failed = typeof save === "object" ? save : null;
  const again = result?.ok === false || failed?.outdated;
  const label = categoryLabel(category, categories);

  async function submit() {
    if (saving.current || !result) return;
    if (again) {
      setSave("idle");
      return setRound(round + 1);
    }
    if (!category || !changing.length) return;
    saving.current = true;
    setSave("saving");
    const saved = await source
      .save({
        category,
        rows: changing.map(({ id, category: before }) => ({
          id,
          category: before,
        })),
      })
      .catch(() => ({
        ok: false as const,
        error:
          "We could not confirm that this was saved. Try again to be sure.",
      }));
    saving.current = false;
    if (!saved.ok) {
      setSave(saved);
      return onOutdated();
    }
    onSaved(
      saved.transactions,
      `${countTransactions(changing.length)} changed to ${label}.`,
      changing.map(({ id }) => id),
    );
    setSave("saved");
  }

  if (category === null)
    return (
      <PickerWindow
        title={`Change ${countTransactions(ids.length)}`}
        onClose={onClose}
      >
        <CategoryOptions
          label="New category"
          categories={categories}
          onPick={setCategory}
        />
      </PickerWindow>
    );
  return (
    <PickerWindow
      title="Check before you save"
      done={save === "saved"}
      busy={save === "saving"}
      onClose={onClose}
    >
      <div className="min-h-0 space-y-3 overflow-y-auto">
        <p
          ref={stepRef}
          tabIndex={-1}
          className="flex flex-wrap items-center gap-x-2 text-lg font-semibold outline-none"
        >
          {changing.length > 0 && (
            <>
              {describeBefore(changing, categories)}
              <ArrowRight size={18} aria-hidden className="shrink-0" />
              <span className="sr-only"> to </span>
            </>
          )}
          {label}
        </p>
        <p role="status" className="text-sm">
          {!result
            ? "Checking what would change…"
            : result.ok &&
              [
                changing.length
                  ? `${changing.length} will change`
                  : "Nothing would change",
                same > 0 && `${same} already ${label}`,
                rows.length - changing.length - same > 0 &&
                  `${rows.length - changing.length - same} can’t change here`,
              ]
                .filter(Boolean)
                .join(" · ")}
        </p>
        {reasons.map((reason) => (
          <p key={reason} className="text-sm leading-6 text-muted">
            {reason}
          </p>
        ))}
        {changing.length > 0 && (
          <p className="text-sm leading-6 text-muted">
            {categoryEffect(category, categories)} Only the ones you selected
            change.
          </p>
        )}
        {result?.ok === false && <PickerProblem>{result.error}</PickerProblem>}
        {failed && <PickerProblem>{failed.error}</PickerProblem>}
      </div>
      <div className="flex flex-wrap gap-2">
        {(!result || again || changing.length > 0) && (
          <button
            type="button"
            aria-disabled={!result || save === "saving"}
            onClick={() => void submit()}
            className={PRIMARY_BUTTON_CLASS}
          >
            {save === "saving"
              ? "Saving…"
              : !result
                ? "Checking…"
                : again
                  ? "Check again"
                  : `Change ${countTransactions(changing.length)}`}
          </button>
        )}
        <button
          type="button"
          aria-disabled={save === "saving"}
          onClick={() => {
            if (saving.current) return;
            setSave("idle");
            setCategory(null);
          }}
          className={SECONDARY_BUTTON_CLASS}
        >
          Another category
        </button>
      </div>
    </PickerWindow>
  );
}
