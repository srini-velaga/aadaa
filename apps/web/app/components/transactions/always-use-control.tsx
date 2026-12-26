import { useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { AlertCircle } from "lucide-react";
import { categoryLabel, countTransactions } from "./transactions.format";
import {
  ERROR_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "./transactions.styles";
import type {
  PreviewRuleResult,
  RulePreview,
  RuleSaveStatus,
  RuleSource,
  TransactionCategoryOption,
  TransactionRecord,
} from "./transactions.types";

/** Only spending categories, so that no rule can hide spending or count a transfer. */
function canAlwaysUse(
  { merchant, categoryOverride, providerCategory }: TransactionRecord,
  categories: readonly TransactionCategoryOption[],
): boolean {
  const isSpending = (id: string | null) =>
    categories.some((category) => category.id === id && category.spending);
  return (
    Boolean(merchant?.trim()) &&
    isSpending(categoryOverride) &&
    (providerCategory === null || isSpending(providerCategory))
  );
}

/** Offers a saved category for every transaction of the merchant, after a count. */
export function AlwaysUseControl({
  transaction,
  categories,
  save: lastSave,
  onPreview,
  onSave,
}: {
  transaction: TransactionRecord;
  categories: readonly TransactionCategoryOption[];
  save?: RuleSaveStatus;
  onPreview: RuleSource["preview"];
  onSave: (category: string, agreedChanges: number | null) => void;
}) {
  const id = useId();
  const questionRef = useRef<HTMLParagraphElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [checking, setChecking] = useState(false);
  const [problem, setProblem] = useState("");
  const [question, setQuestion] = useState<RulePreview | null>(null);
  const asking = question !== null;
  useEffect(() => {
    if (!asking) return;
    // The button that was pressed is gone.
    questionRef.current?.focus();
    // On a phone the answers would be below the edge of the screen.
    questionRef.current?.parentElement?.scrollIntoView({ block: "nearest" });
  }, [asking]);

  const { categoryOverride: category, ruleCategory, merchant } = transaction;
  const settings = (
    <>
      You can change this in{" "}
      <Link href="/settings#categories" className="underline">
        Settings
      </Link>
      .
    </>
  );
  const applies = canAlwaysUse(transaction, categories);
  if (!category || !applies)
    return ruleCategory && !category ? (
      <p className="mt-6 text-sm leading-6 text-muted">
        You always use {categoryLabel(ruleCategory, categories)} for this
        merchant. {settings}
      </p>
    ) : null;

  const label = categoryLabel(category, categories);
  // One for another category says nothing about this one.
  const save = lastSave?.category === category ? lastSave : undefined;
  const saving = save?.status === "saving";
  const busy = checking || saving;
  const done = save?.status === "saved";

  function answer(agreedChanges: number | null) {
    setQuestion(null);
    headingRef.current?.focus();
    if (category) onSave(category, agreedChanges);
  }

  async function check() {
    if (busy || !category) return;
    setChecking(true);
    setProblem("");
    let result: PreviewRuleResult;
    try {
      result = await onPreview({ transactionId: transaction.id, category });
    } catch {
      result = {
        ok: false,
        error: "We could not check what would change. Check your connection.",
      };
    }
    setChecking(false);
    if (!result.ok) return setProblem(result.error);
    // Nothing from before changes, so there is nothing to ask.
    if (result.preview.changes === 0) return answer(0);
    setQuestion(result.preview);
  }

  const error = problem || (save?.status === "failed" ? save.error : "");
  const older = question?.ruleCategory;
  const count = countTransactions(question?.changes ?? 0);
  return (
    <section
      aria-labelledby={`${id}-title`}
      className="mt-6 border-t border-ink/10 pt-5"
    >
      <h3
        id={`${id}-title`}
        ref={headingRef}
        tabIndex={-1}
        className="w-fit rounded text-sm font-medium text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        Every transaction from {merchant}
      </h3>
      {question ? (
        <>
          <p
            ref={questionRef}
            tabIndex={-1}
            className="mt-1.5 text-sm leading-6 text-ink focus-visible:outline-none"
          >
            {older && older !== category
              ? `You always use ${categoryLabel(older, categories)} for this merchant now. Changing it to ${label} also changes ${count} from before.`
              : older
                ? `You already always use ${label} for new ones. ${count} from before would change to it too.`
                : `${count} from before would change to ${label} too.`}{" "}
            Your spending by category in those months changes with them. The
            ones you set yourself stay as they are.
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => answer(question.changes)}
              className={PRIMARY_BUTTON_CLASS}
            >
              Change{" "}
              {question.changes === 1
                ? "it"
                : `all ${question.changes.toLocaleString("en-US")}`}{" "}
              too
            </button>
            {older ? null : (
              <button
                type="button"
                onClick={() => answer(null)}
                className={SECONDARY_BUTTON_CLASS}
              >
                Only new ones
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                setQuestion(null);
                headingRef.current?.focus();
              }}
              className={SECONDARY_BUTTON_CLASS}
            >
              Cancel
            </button>
          </div>
        </>
      ) : (
        <>
          <p className="mt-1.5 text-sm leading-6 text-muted">
            {ruleCategory === category || done ? (
              <>
                You always use {label} for this merchant. {settings}
              </>
            ) : (
              `Use ${label} for this merchant from now on, also in files you upload.`
            )}
          </p>
          {error ? (
            <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
              <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
              {error}
            </p>
          ) : null}
          {ruleCategory === category || done ? null : (
            <button
              type="button"
              aria-disabled={busy}
              onClick={() => void check()}
              className={`${SECONDARY_BUTTON_CLASS} mt-4`}
            >
              Always use {label}
            </button>
          )}
          <p role="status" className="mt-3 min-h-lh text-sm text-ink">
            {checking
              ? "Checking what would change…"
              : saving
                ? "Saving your choice…"
                : done
                  ? save.message
                  : ""}
          </p>
        </>
      )}
    </section>
  );
}
