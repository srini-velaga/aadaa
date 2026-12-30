import { type FormEvent, useId, useState } from "react";
import { ChevronLeft, Plus, X } from "lucide-react";
import { useCategories } from "../category-list";
import {
  CategoryOptions,
  PickerProblem,
  PickerWindow,
} from "../transactions/category-picker";
import { categoryLabel } from "../transactions/transactions.format";
import {
  INPUT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";
import {
  has,
  MAX_MEMBERS,
  MAX_NAME,
  membersOf,
  readTarget,
  watchable,
  type Member,
  type SavedWatch,
  type Watched,
  type WatchSource,
} from "./model";

/** What the window opened for: something to watch, or a watch to change. */
export type Asked =
  | { member: Member; watch?: undefined }
  | { watch: Watched; member?: undefined };

function Fields({
  newId,
  watch,
  member,
  source,
  saving,
  setSaving,
  onFailed,
  onSaved,
}: {
  /** What a new watch is saved under. Trying again needs the same one. */
  newId: string;
  watch?: Watched;
  member?: Member;
  source: WatchSource;
  saving: boolean;
  setSaving: (saving: boolean) => void;
  onFailed: () => void;
  onSaved: (message: string) => void;
}) {
  const id = useId();
  const categories = useCategories();
  const label = (of: Member) =>
    of.kind === "category" ? categoryLabel(of.id, categories) : of.id;
  const [name, setName] = useState(
    watch?.name ?? (member ? label(member).slice(0, MAX_NAME).trim() : ""),
  );
  const [target, setTarget] = useState(watch?.target ?? "");
  const [members, setMembers] = useState<Member[]>(() => {
    const known = watch ? membersOf(watch) : [];
    return member && !(watch && has(watch, member))
      ? [...known, member]
      : known;
  });
  const [step, setStep] = useState<"fields" | "category" | "remove">("fields");
  const [problem, setProblem] = useState<{ on: string; text: string }>();

  async function send(ask: () => Promise<SavedWatch>, message: string) {
    if (saving) return;
    setSaving(true);
    setProblem(undefined);
    const result = await ask();
    setSaving(false);
    if (result.ok) return onSaved(message);
    onFailed();
    setProblem({ on: "", text: result.error });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const amount = target.trim() ? readTarget(target) : null;
    if (!name.trim())
      return setProblem({ on: "name", text: "Give it a name." });
    if (target.trim() && !amount)
      return setProblem({
        on: "target",
        text: "Enter an amount above zero, such as 400.",
      });
    if (!members.length)
      return setProblem({ on: "", text: "Add a category to watch." });
    if (members.length > MAX_MEMBERS)
      return setProblem({
        on: "",
        text: `It can include up to ${MAX_MEMBERS}. Leave something out first.`,
      });
    const ids = (kind: Member["kind"]) =>
      members.filter((one) => one.kind === kind).map((one) => one.id);
    const choice = {
      name: name.trim(),
      target: amount,
      merchants: ids("merchant"),
      categories: ids("category"),
    };
    void send(
      () => (watch ? source.change(watch, choice) : source.add(newId, choice)),
      watch ? `Saved ${name.trim()}.` : `Watching ${name.trim()}.`,
    );
  }

  if (step === "category")
    return (
      <>
        <button
          type="button"
          onClick={() => setStep("fields")}
          className={`${SECONDARY_BUTTON_CLASS} self-start`}
        >
          <ChevronLeft size={18} aria-hidden /> Back
        </button>
        <CategoryOptions
          label="Category to watch"
          categories={watchable(categories).filter(
            (category) =>
              !members.some(
                (one) => one.kind === "category" && one.id === category.id,
              ),
          )}
          onPick={(picked) => {
            setMembers([...members, { kind: "category", id: picked }]);
            setProblem(undefined);
            setStep("fields");
          }}
        />
      </>
    );
  if (step === "remove" && watch)
    return (
      <>
        {problem && <PickerProblem>{problem.text}</PickerProblem>}
        <p>Stop watching {watch.name}? Your transactions stay as they are.</p>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            autoFocus
            aria-disabled={saving}
            className={PRIMARY_BUTTON_CLASS}
            onClick={() =>
              void send(
                () => source.remove(watch.id),
                `Stopped watching ${watch.name}.`,
              )
            }
          >
            Stop watching
          </button>
          <button
            type="button"
            className={SECONDARY_BUTTON_CLASS}
            onClick={() => {
              setProblem(undefined);
              setStep("fields");
            }}
          >
            Keep it
          </button>
        </div>
      </>
    );
  const wrong = (field: string) =>
    problem?.on === field
      ? { "aria-invalid": true, "aria-describedby": `${id}-${field}-problem` }
      : {};
  const reason = (field: string) =>
    problem?.on === field && (
      <p
        id={`${id}-${field}-problem`}
        role="alert"
        className="mt-1.5 text-sm text-error"
      >
        {problem.text}
      </p>
    );
  return (
    <form
      noValidate
      onSubmit={submit}
      className="-m-1 flex min-h-0 flex-col gap-4 overflow-y-auto p-1"
    >
      {problem?.on === "" && <PickerProblem>{problem.text}</PickerProblem>}
      <div>
        <label htmlFor={`${id}-name`} className={LABEL_CLASS}>
          Name
        </label>
        <input
          id={`${id}-name`}
          autoComplete="off"
          maxLength={MAX_NAME}
          value={name}
          onChange={(event) => {
            setName(event.target.value);
            setProblem(undefined);
          }}
          className={INPUT_CLASS}
          {...wrong("name")}
        />
        {reason("name")}
      </div>
      <div>
        <label htmlFor={`${id}-target`} className={LABEL_CLASS}>
          Monthly target in dollars{" "}
          <span className="font-normal text-muted">(optional)</span>
        </label>
        <input
          id={`${id}-target`}
          autoComplete="off"
          inputMode="decimal"
          maxLength={16}
          value={target}
          onChange={(event) => {
            setTarget(event.target.value);
            setProblem(undefined);
          }}
          className={INPUT_CLASS}
          {...wrong("target")}
        />
        {reason("target")}
      </div>
      <div>
        <p id={`${id}-members`} className={LABEL_CLASS}>
          Includes
        </p>
        <ul aria-labelledby={`${id}-members`} className="mt-1.5">
          {members.map((one) => (
            <li
              key={one.kind + one.id}
              className="flex min-h-11 items-center justify-between gap-2"
            >
              <span className="min-w-0">
                {label(one)}
                {one.kind === "merchant" && (
                  <span className="text-sm text-muted"> · merchant</span>
                )}
              </span>
              <button
                type="button"
                aria-label={`Leave out ${label(one)}`}
                onClick={() => setMembers(members.filter((of) => of !== one))}
                className="grid size-11 shrink-0 place-items-center rounded-full hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-[-2px]"
              >
                <X size={18} aria-hidden />
              </button>
            </li>
          ))}
        </ul>
        {members.length < MAX_MEMBERS && (
          <button
            type="button"
            onClick={() => setStep("category")}
            className={`${SECONDARY_BUTTON_CLASS} mt-1`}
          >
            <Plus size={16} aria-hidden /> Add a category
          </button>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          aria-disabled={saving}
          className={PRIMARY_BUTTON_CLASS}
        >
          {saving ? "Saving…" : watch ? "Save" : "Watch"}
        </button>
        {watch && (
          <button
            type="button"
            onClick={() => {
              setProblem(undefined);
              setStep("remove");
            }}
            className={SECONDARY_BUTTON_CLASS}
          >
            Stop watching
          </button>
        )}
      </div>
    </form>
  );
}

export function WatchForm({
  asked: { watch, member },
  known,
  loading,
  source,
  onSaved,
  onClose,
}: {
  asked: Asked;
  /** Every watch there is, for adding something to one of them. */
  known: readonly Watched[];
  /** Whether newer ones are on their way, such as after the last change. */
  loading: boolean;
  source: WatchSource;
  onSaved: (message: string) => void;
  /** With whether a change failed, which may have been saved all the same. */
  onClose: (failed: boolean) => void;
}) {
  const id = useId();
  // Not in the fields, which start over when another watch is chosen.
  const [newId] = useState(() => crypto.randomUUID());
  const [failed, setFailed] = useState(false);
  // What is watched already opens where it is.
  const [chosen, choose] = useState<string>();
  // The fields start from the newest list, and then keep what is typed.
  const [ready, setReady] = useState(false);
  if (!ready && !loading) {
    setReady(true);
    choose((watch ?? (member && known.find((one) => has(one, member))))?.id);
  }
  const [done, setDone] = useState(false);
  const [saving, setSaving] = useState(false);
  const edited = known.find((one) => one.id === chosen) ?? watch;
  return (
    <PickerWindow
      title={edited ? `Edit ${edited.name}` : "Watch"}
      done={done}
      busy={saving}
      onClose={() => onClose(failed && !done)}
    >
      {!ready && <p role="status">Loading…</p>}
      {ready && member && known.length > 0 && (
        <div>
          <label htmlFor={id} className={LABEL_CLASS}>
            Add to
          </label>
          <select
            id={id}
            value={chosen ?? ""}
            disabled={saving}
            onChange={(event) => choose(event.target.value || undefined)}
            className={INPUT_CLASS}
          >
            <option value="">Something new to watch</option>
            {known.map((one) => (
              <option key={one.id} value={one.id}>
                {one.name}
              </option>
            ))}
          </select>
        </div>
      )}
      {ready && (
        <Fields
          key={edited?.id ?? ""}
          newId={newId}
          watch={edited}
          member={member}
          source={source}
          saving={saving}
          setSaving={setSaving}
          onFailed={() => setFailed(true)}
          onSaved={(message) => {
            setDone(true);
            onSaved(message);
          }}
        />
      )}
    </PickerWindow>
  );
}
