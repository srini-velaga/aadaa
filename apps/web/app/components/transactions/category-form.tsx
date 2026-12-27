import { useEffect, useId, useState } from "react";
import { AlertCircle } from "lucide-react";
import { RuleMatches } from "./rule-matches";
import { startingCategory } from "./transactions.filters";
import { categoryEffect, categoryLabel } from "./transactions.format";
import {
  ERROR_BOX_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
} from "./transactions.styles";
import type {
  CategorySaveStatus,
  PreviewRuleResult,
  RuleChoice,
  RulePreview,
  RuleSaveStatus,
  RuleSource,
  TransactionCategoryOption,
  TransactionRecord,
} from "./transactions.types";

const MIN_KEYWORD = 2;
const MAX_KEYWORD = 100;
const TYPING_DELAY_MS = 300;

const SCOPES = [
  { id: "one", label: "Only this one" },
  { id: "new", label: "New ones" },
  { id: "past", label: "Past and new ones" },
] as const;
type Scope = (typeof SCOPES)[number]["id"];

/** Why a category can only be chosen for this one. Null when it can be for others. */
function onlyThisOne(
  { merchant, providerCategory }: TransactionRecord,
  categories: readonly TransactionCategoryOption[],
): string | null {
  const { length } = merchant?.trim() ?? "";
  if (length < MIN_KEYWORD)
    return `Its description is ${length ? "too short" : "empty"}, so your choice is for this transaction only.`;
  const original = categories.find(({ id }) => id === providerCategory);
  if (providerCategory === null || original?.spending) return null;
  return `Its original category is ${categoryLabel(providerCategory, categories)}, so your choice is for this transaction only.`;
}

interface Question {
  category: string;
  /** Null asks for a suggestion. */
  keyword: string | null;
}

/** Asks what a keyword would change, once the person stops typing. */
function usePreview(
  transactionId: string,
  { category, keyword }: Question,
  /** Another value asks again. */
  round: number,
  preview?: RuleSource["preview"],
) {
  const [answer, setAnswer] = useState<
    (Question & { round: number; result: PreviewRuleResult }) | null
  >(null);
  useEffect(() => {
    if (!preview) return;
    let wanted = true;
    const timer = setTimeout(
      async () => {
        let result: PreviewRuleResult;
        try {
          result = await preview({ transactionId, category, keyword });
        } catch {
          result = {
            ok: false,
            error:
              "We could not check what would change. Check your connection.",
          };
        }
        if (wanted) setAnswer({ category, keyword, round, result });
      },
      keyword === null ? 0 : TYPING_DELAY_MS,
    );
    return () => {
      wanted = false;
      clearTimeout(timer);
    };
  }, [transactionId, category, keyword, round, preview]);
  const current =
    answer?.category === category &&
    answer.keyword === keyword &&
    answer.round === round;
  return { result: answer?.result, current };
}

function Problem({ children }: { children: string }) {
  return (
    <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
      <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
      {children}
    </p>
  );
}

/** One category for this transaction, and for others with the same keyword. */
export function CategoryForm({
  transaction,
  categories,
  save,
  onSave,
  ruleSave,
  onPreviewRule,
  onSaveRule,
}: {
  transaction: TransactionRecord;
  categories: readonly TransactionCategoryOption[];
  save?: CategorySaveStatus;
  onSave: (categoryOverride: string | null) => void;
  ruleSave?: RuleSaveStatus;
  /** Without it, a category can only be chosen for this one transaction. */
  onPreviewRule?: RuleSource["preview"];
  onSaveRule?: (choice: RuleChoice) => void;
}) {
  const id = useId();
  // A save that is on its way or failed shows what it was for.
  const unsaved = ruleSave?.status === "saved" ? undefined : ruleSave;
  const [choice, setChoice] = useState(
    unsaved?.category ??
      (save && save.status !== "saved"
        ? save.categoryOverride
        : transaction.categoryOverride) ??
      "",
  );
  const [scope, setScope] = useState<Scope>(
    !unsaved ? "one" : unsaved.agreedChanges === null ? "new" : "past",
  );
  const [typed, setTyped] = useState(unsaved?.keyword ?? null);
  const [suggested, setSuggested] = useState("");
  const [round, setRound] = useState(0);
  const [seenSave, setSeenSave] = useState(ruleSave);
  if (ruleSave !== seenSave) {
    setSeenSave(ruleSave);
    // After a save, also one that failed, other transactions can be left to change.
    setRound(round + 1);
    if (ruleSave?.status === "saved") {
      setChoice(transaction.categoryOverride ?? "");
      setScope("one");
      setTyped(null);
    }
  }

  const canUseForOthers = Boolean(onPreviewRule && onSaveRule);
  const reason = onlyThisOne(transaction, categories);
  const wide =
    canUseForOthers && choice !== "" && reason === null && scope !== "one";
  const saving = save?.status === "saving" || ruleSave?.status === "saving";
  const tooShort = typed !== null && typed.trim().length < MIN_KEYWORD;
  const { result, current } = usePreview(
    transaction.id,
    { category: choice, keyword: typed },
    round,
    wide && !tooShort && !saving ? onPreviewRule : undefined,
  );
  const preview: RulePreview | null = result?.ok ? result.preview : null;
  if (typed === null && preview && current && preview.keyword !== suggested)
    setSuggested(preview.keyword);

  const label = categoryLabel(choice || null, categories);
  const other =
    preview?.ruleCategory && preview.ruleCategory !== choice
      ? categoryLabel(preview.ruleCategory, categories)
      : null;
  // Its transactions could not stay as they are.
  const needsPast = scope === "new" && other !== null;
  const ready = !wide || (preview !== null && current && !tooShort);
  // The button that saves asks again, so it keeps the focus.
  const canRetry =
    wide && !tooShort && current && result?.ok === false && !result.refused;
  const blocked = !canRetry && (saving || !ready || (wide && needsPast));
  const problem = tooShort
    ? `Enter at least ${MIN_KEYWORD} characters.`
    : current && result && !result.ok
      ? result.error
      : null;
  const failure =
    save?.status === "failed"
      ? save.error
      : ruleSave?.status === "failed"
        ? ruleSave.error
        : null;
  const done =
    save?.status === "saved" && choice === (transaction.categoryOverride ?? "")
      ? save.message
      : ruleSave?.status === "saved"
        ? ruleSave.message
        : "";

  function submit() {
    if (blocked) return;
    if (canRetry) return setRound(round + 1);
    if (!wide) return onSave(choice || null);
    if (preview)
      onSaveRule?.({
        category: choice,
        keyword: preview.keyword,
        agreedChanges: scope === "past" ? preview.changes : null,
      });
  }

  return (
    <form
      className="mt-6"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <label htmlFor={`${id}-category`} className={LABEL_CLASS}>
        Your category
      </label>
      <select
        id={`${id}-category`}
        value={choice}
        disabled={saving}
        aria-describedby={`${id}-help`}
        onChange={(event) => setChoice(event.target.value)}
        className={INPUT_CLASS}
      >
        <option value="">
          {transaction.ruleCategory ? "Use your rule" : "Use original"} (
          {categoryLabel(
            transaction.ruleCategory ?? startingCategory(transaction),
            categories,
          )}
          )
        </option>
        {choice === "" ||
        categories.some((category) => category.id === choice) ? null : (
          <option value={choice}>Unknown category</option>
        )}
        {categories.map((category) => (
          <option key={category.id} value={category.id}>
            {category.label}
          </option>
        ))}
      </select>
      <p id={`${id}-help`} className="mt-2 text-sm leading-6 text-muted">
        {!canUseForOthers
          ? "Your choice is for this transaction only and is kept separately."
          : choice === "" && reason === null
            ? "Choose a category for this one. You can use it for others like it too."
            : (reason ?? "")}{" "}
        The original category does not change.
      </p>

      {canUseForOthers && choice !== "" && reason === null ? (
        <fieldset disabled={saving} className="mt-5">
          <legend className={LABEL_CLASS}>Use it for</legend>
          <div className="mt-1.5 flex flex-wrap gap-2">
            {SCOPES.map((option) => (
              <label
                key={option.id}
                className="inline-flex min-h-11 cursor-pointer items-center rounded-full border border-muted bg-white px-4 text-sm font-medium text-ink hover:bg-soft has-checked:border-ink has-checked:bg-ink has-checked:text-white has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink has-disabled:cursor-progress forced-colors:has-checked:outline-2"
              >
                <input
                  type="radio"
                  name={`${id}-scope`}
                  checked={scope === option.id}
                  onChange={() => setScope(option.id)}
                  className="sr-only"
                />
                {option.label}
              </label>
            ))}
          </div>
        </fieldset>
      ) : null}

      {wide ? (
        <>
          <label htmlFor={`${id}-keyword`} className={`${LABEL_CLASS} mt-5`}>
            When the description contains
          </label>
          <input
            id={`${id}-keyword`}
            type="text"
            value={typed ?? suggested}
            maxLength={MAX_KEYWORD}
            disabled={saving}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-invalid={problem !== null && typed !== null}
            aria-describedby={`${id}-keyword-help`}
            onChange={(event) => setTyped(event.target.value)}
            className={INPUT_CLASS}
          />
          <p
            id={`${id}-keyword-help`}
            className="mt-2 text-sm leading-6 text-muted"
          >
            From “{transaction.merchant}”. Capital letters and extra spaces make
            no difference. {categoryEffect(choice, categories)}
          </p>
          {problem ? (
            <Problem>{problem}</Problem>
          ) : needsPast && preview ? (
            <Problem>
              {`Your rule for “${preview.keyword}” already gives ${other}. Choose “Past and new ones” to change it to ${label}, or enter a longer keyword.`}
            </Problem>
          ) : preview ? (
            <RuleMatches
              preview={preview}
              label={label}
              past={scope === "past"}
              startedFrom={transaction.id}
              checking={!current}
            />
          ) : null}
          <p role="status" className="sr-only">
            {!ready || !preview || problem
              ? ""
              : scope === "past"
                ? `${preview.matches} match, ${preview.changes} change.`
                : `${preview.matches} match.`}
          </p>
        </>
      ) : null}

      {failure ? <Problem>{failure}</Problem> : null}
      <button
        type="submit"
        aria-disabled={blocked}
        className={`${PRIMARY_BUTTON_CLASS} mt-4`}
      >
        {saving
          ? "Saving…"
          : !wide
            ? "Save category"
            : canRetry
              ? "Try again"
              : !ready && !problem
                ? "Checking what matches…"
                : scope === "past" && preview?.changes
                  ? `Change ${preview.changes.toLocaleString("en-US")} and use it from now on`
                  : "Use it from now on"}
      </button>
      <p role="status" className="mt-3 text-sm leading-6 text-ink">
        {done}
      </p>
    </form>
  );
}
