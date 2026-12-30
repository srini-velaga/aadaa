import {
  type KeyboardEvent,
  type ReactNode,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { AlertCircle, Check, X } from "lucide-react";
import { choosable } from "../../(shell)/transactions/filters";
import { CategoryIcon } from "../category";
import {
  categoryLabel,
  effectiveCategory,
  startingCategory,
  transactionName,
} from "./transactions.format";
import { ERROR_BOX_CLASS, SECONDARY_BUTTON_CLASS } from "./transactions.styles";
import type {
  CategorySaveStatus,
  TransactionCategoryOption,
  TransactionRecord,
} from "./transactions.types";

/** A small window on top of the list. On phones it opens from the bottom. */
export function PickerWindow({
  title,
  children,
  done = false,
  busy = false,
  onClose,
}: {
  title: ReactNode;
  children: ReactNode;
  /** While a save is on its way, whose answer has to be seen here. */
  busy?: boolean;
  /** Closes it, which gives the focus back to what opened it. */
  done?: boolean;
  onClose: () => void;
}) {
  const id = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const pressedBackdropRef = useRef(false);
  // Before the effects of what is inside, which can then choose where the focus goes.
  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);
  useEffect(() => {
    if (done) dialogRef.current?.close();
  }, [done]);
  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={id}
      onCancel={(event) => {
        if (busy) event.preventDefault();
      }}
      onClose={() => {
        // Browsers can close it without asking, when Escape is pressed twice.
        if (busy) dialogRef.current?.showModal();
        else onClose();
      }}
      onPointerDown={({ target, currentTarget }) => {
        pressedBackdropRef.current = target === currentTarget;
      }}
      onClick={({ target, currentTarget }) => {
        if (!busy && target === currentTarget && pressedBackdropRef.current)
          currentTarget.close();
      }}
      className="fixed inset-x-0 bottom-0 m-0 mx-auto mt-auto max-h-[85dvh] w-full max-w-md overflow-hidden rounded-t-[1.75rem] bg-white text-ink [overflow-wrap:anywhere] backdrop:bg-night/40 open:flex sm:my-auto sm:rounded-[1.75rem]"
    >
      <div className="flex min-h-0 w-full flex-col gap-4 p-5 pb-[max(1.25rem,env(safe-area-inset-bottom))]">
        <div className="flex items-start justify-between gap-4">
          <h2
            id={id}
            className="min-w-0 pt-1.5 text-xl font-semibold tracking-tight"
          >
            {title}
          </h2>
          <button
            type="button"
            aria-label="Close"
            aria-disabled={busy}
            onClick={() => {
              if (!busy) dialogRef.current?.close();
            }}
            className={`${SECONDARY_BUTTON_CLASS} w-11 shrink-0 px-0`}
          >
            <X size={18} aria-hidden />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}

/** Every category in one list, for one key press or one tap. */
export function CategoryOptions({
  label,
  options: given,
  categories,
  current,
  busy = false,
  onPick,
}: {
  label: string;
  /** Before the categories, such as going back to the original one. */
  options?: readonly { id: string; label: string; icon: string | null }[];
  categories: readonly TransactionCategoryOption[];
  /** Has a check mark, and is where the keyboard starts. */
  current?: string | null;
  busy?: boolean;
  onPick: (id: string) => void;
}) {
  const id = useId();
  const listRef = useRef<HTMLDivElement>(null);
  const options = [
    ...(given ?? []),
    ...choosable(categories).map((category) => ({
      id: category.id,
      label: category.label,
      icon: category.id,
    })),
  ];
  const [active, setActive] = useState(() =>
    Math.max(
      0,
      options.findIndex((option) => option.id === current),
    ),
  );
  const typed = useRef({ text: "", at: 0 });
  useEffect(() => listRef.current?.focus(), []);
  useEffect(() => {
    listRef.current?.children[active]?.scrollIntoView({ block: "nearest" });
  }, [active]);

  function pick(option: { id: string } | undefined) {
    if (option && !busy) onPick(option.id);
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const last = options.length - 1;
    const now = event.timeStamp;
    const typing = now - typed.current.at < 700 ? typed.current.text : "";
    const next = {
      ArrowDown: Math.min(active + 1, last),
      ArrowUp: Math.max(active - 1, 0),
      Home: 0,
      End: last,
    }[event.key];
    if (next !== undefined) setActive(next);
    else if (event.key === "Enter" || (event.key === " " && !typing)) {
      if (!event.repeat) pick(options[active]);
    } else if (event.key.length === 1) {
      const text = typing + event.key.toLowerCase();
      typed.current = { text, at: now };
      const found = options.findIndex((option) =>
        option.label.toLowerCase().startsWith(text),
      );
      if (found >= 0) setActive(found);
    } else return;
    event.preventDefault();
  }

  return (
    <div
      ref={listRef}
      role="listbox"
      tabIndex={0}
      aria-label={label}
      aria-busy={busy}
      aria-activedescendant={`${id}-${active}`}
      onKeyDown={onKeyDown}
      className={`group -mx-2 min-h-0 overflow-y-auto overscroll-contain rounded-xl focus-visible:outline-2 focus-visible:outline-ink ${busy ? "opacity-60" : ""}`}
    >
      {options.map((option, index) => (
        <div
          key={option.id}
          id={`${id}-${index}`}
          role="option"
          aria-selected={option.id === current}
          onClick={() => {
            setActive(index);
            pick(option);
          }}
          className={`flex min-h-12 cursor-pointer items-center gap-3 rounded-xl px-2 py-1 hover:bg-soft ${index === active ? "group-focus-visible:bg-soft" : ""}`}
        >
          <CategoryIcon category={option.icon} categories={categories} />
          <span className="min-w-0 grow">{option.label}</span>
          {option.id === current && (
            <Check size={18} aria-hidden className="shrink-0" />
          )}
        </div>
      ))}
    </div>
  );
}

export function PickerProblem({ children }: { children: string }) {
  return (
    <p role="alert" className={ERROR_BOX_CLASS}>
      <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
      {children}
    </p>
  );
}

/** Another category for one transaction, straight from the list. */
export function CategoryPicker({
  transaction,
  categories,
  save,
  onSave,
  onClose,
}: {
  transaction: TransactionRecord;
  categories: readonly TransactionCategoryOption[];
  save?: CategorySaveStatus;
  onSave: (categoryOverride: string | null) => void;
  onClose: () => void;
}) {
  const [asked, setAsked] = useState(false);
  const original = transaction.ruleCategory ?? startingCategory(transaction);
  return (
    <PickerWindow
      title={`Category for ${transactionName(transaction)}`}
      done={asked && save?.status === "saved"}
      onClose={onClose}
    >
      {save?.status === "failed" && <PickerProblem>{save.error}</PickerProblem>}
      <CategoryOptions
        label="Category"
        options={
          transaction.categoryOverride === null
            ? []
            : [
                {
                  id: "",
                  label: `${transaction.ruleCategory ? "Use your rule" : "Use original"} (${categoryLabel(original, categories)})`,
                  icon: original,
                },
              ]
        }
        categories={categories}
        current={effectiveCategory(transaction)}
        busy={save?.status === "saving"}
        onPick={(category) => {
          setAsked(true);
          onSave(category || null);
        }}
      />
      <p role="status" className="text-sm text-muted empty:hidden">
        {save?.status === "saving" ? "Saving…" : ""}
      </p>
    </PickerWindow>
  );
}
