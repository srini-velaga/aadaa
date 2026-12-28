"use client";

import { ChevronDown, Plus, X } from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { loadRewards } from "../../accounts";
import {
  defaults,
  readQuarter,
  rows,
  summary,
  unit,
  type Card,
  type Entry,
  type Product,
  type Quarter,
  type Report,
  type Source,
} from "./model";
import { AddCategory, PickCard, pill } from "./forms";

type Open = { id: string; mode: "rates" | "add" | "pick"; quarter?: Quarter };
function useRewards(
  source: Source,
  cards: string,
  take?: () => Quarter | undefined,
  initial?: Promise<Report | null>,
) {
  const [report, show] = useState<Report | null>();
  const [loaded, markLoaded] = useState("");
  const [attempt, retry] = useState(0);
  const [open, setOpen] = useState<Open>();
  const [busy, wait] = useState(false);
  const products = useRef<Promise<Product[] | null>>(undefined);
  const started = useRef(false);
  useEffect(() => {
    if (!cards) return;
    let current = true;
    Promise.resolve(attempt === 0 && initial ? initial : source.load())
      .catch(() => null)
      .then((answer) => {
        if (!current) return;
        show(answer);
        markLoaded(cards);
        if (answer && !started.current) {
          started.current = true;
          const quarter = take?.();
          if (
            quarter &&
            answer.cards.some(
              (c) => c.account_id === quarter.account_id && c.card,
            )
          )
            setOpen({ id: quarter.account_id, mode: "add", quarter });
        }
      });
    return () => {
      current = false;
    };
  }, [source, cards, attempt, take, initial]);
  return {
    source,
    report,
    refreshing: loaded !== cards,
    show,
    open,
    setOpen,
    busy,
    wait,
    retry: () => {
      show(undefined);
      retry((n) => n + 1);
    },
    products: useCallback(
      () =>
        (products.current ??= source.products!()
          .catch(() => null)
          .then((list) => {
            if (!list) products.current = undefined;
            return list;
          })),
      [source],
    ),
  };
}
const Context = createContext<ReturnType<typeof useRewards> | null>(null);

export function Rewards({
  source,
  cards = "demo",
  take,
  children,
  initial,
}: {
  source: Source;
  initial?: Promise<Report | null>;
  cards?: string;
  take?: () => Quarter | undefined;
  children: ReactNode;
}) {
  const value = useRewards(source, cards, take, initial);
  return <Context value={value}>{children}</Context>;
}

const demo = { load: loadRewards };
function fromAddress() {
  return readQuarter(new URLSearchParams(window.location.search));
}
export function DemoRewards({
  initial,
  children,
}: {
  initial: Promise<Report | null>;
  children: ReactNode;
}) {
  return (
    <Rewards source={demo} initial={initial} take={fromAddress}>
      {children}
    </Rewards>
  );
}

export function CardRewards({ id }: { id: string }) {
  const state = useContext(Context);
  if (!state) return null;
  const { report } = state;
  const card = report?.cards.find((c) => c.account_id === id);
  if (report === undefined || (!card && state.refreshing))
    return (
      <div
        className="mt-1 h-11 w-full rounded-xl bg-page"
        aria-label="Loading rewards"
        role="status"
      />
    );
  if (!report)
    return (
      <div className="mt-1 flex w-full flex-wrap items-center justify-between gap-x-2 text-sm">
        <span role="alert">Rewards could not be loaded.</span>
        <button
          className="min-h-11 font-semibold underline"
          onClick={state.retry}
        >
          Try again
        </button>
      </div>
    );
  if (!card || (!card.card && !state.source.pick)) return null;
  return <Details card={card} report={report} state={state} />;
}

function Details({
  card,
  report,
  state,
}: {
  card: Card;
  report: Report;
  state: ReturnType<typeof useRewards>;
}) {
  const { source, open, setOpen, busy, wait, show } = state;
  const { account_id: id, card: product } = card;
  const mode = open?.id === id ? open.mode : undefined;
  const [error, fail] = useState("");
  const line = useRef<HTMLButtonElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  const change = useRef<HTMLButtonElement>(null);
  const focus = useRef<typeof line | null>(null);
  useLayoutEffect(() => {
    focus.current?.current?.focus();
    focus.current = null;
  });
  function visit(next?: Open["mode"]) {
    if (busy) return;
    fail("");
    setOpen(next ? { id, mode: next } : undefined);
  }
  function cancel() {
    if (busy) return;
    focus.current = mode === "add" ? add : product ? change : line;
    visit(product ? "rates" : undefined);
  }
  async function save(
    action: () => Promise<Card | Report | string | null>,
    removing = false,
  ) {
    if (busy) return;
    wait(true);
    fail("");
    try {
      const answer = await action();
      if (typeof answer === "string") {
        fail(answer);
        return;
      }
      if (!answer) throw new Error();
      if ("cards" in answer) show(answer);
      else
        show(
          (before) =>
            before && {
              ...before,
              cards: before.cards.map((c) =>
                c.account_id === id ? answer : c,
              ),
            },
        );
      focus.current = mode === "pick" ? line : add;
      setOpen({ id, mode: "rates" });
    } catch {
      fail(
        removing
          ? "Could not be removed. Try again."
          : "Could not be saved. Try again.",
      );
    } finally {
      if (removing) focus.current = add;
      wait(false);
    }
  }
  function append(entry: Entry) {
    return save(async () =>
      source.add
        ? source.add(id, entry)
        : {
            ...card,
            added: [
              ...card.added,
              {
                ...entry,
                id: "local-" + crypto.randomUUID(),
                rate: String(Number(entry.rate)),
                starts_on: entry.starts_on ?? null,
                ends_on: entry.ends_on ?? null,
                earned: null,
                limit: null,
              },
            ],
          },
    );
  }
  function remove(key: string) {
    return save(
      async () =>
        source.remove
          ? source.remove(id, key)
          : { ...card, added: card.added.filter((a) => a.id !== key) },
      true,
    );
  }
  const [headline, tail] = summary(card, report.year);
  const controls = { cancel, busy, error };
  return (
    <div
      className="mt-1 w-full min-w-0 text-[0.9375rem] leading-5 wrap-anywhere tabular-nums"
      aria-busy={busy && !!mode}
    >
      {mode === "pick" ? (
        <PickCard
          {...controls}
          products={state.products}
          choose={(key) => save(() => source.pick!(id, key))}
        />
      ) : !product ? (
        <button
          ref={line}
          className={pill + " bg-page"}
          aria-disabled={busy}
          onClick={() => visit("pick")}
        >
          Pick your card to see rewards
        </button>
      ) : (
        <>
          <button
            ref={line}
            className="flex min-h-11 w-full items-center justify-between gap-2 rounded-xl bg-page px-3.5 py-0.5 text-left"
            aria-expanded={!!mode}
            aria-disabled={busy}
            onClick={() => visit(mode ? undefined : "rates")}
          >
            <span>
              <strong>{headline}</strong>
              {tail}
            </span>
            <ChevronDown
              aria-hidden
              size={18}
              className={mode ? "shrink-0 rotate-180" : "shrink-0"}
            />
          </button>
          {mode && (
            <div className="mt-2 px-0.5">
              {source.pick && (
                <div className="flex flex-wrap items-center justify-between gap-x-2">
                  <span className="min-w-0">
                    {product.name}{" "}
                    <span className="text-sm text-muted">{product.issuer}</span>
                  </span>
                  <button
                    ref={change}
                    aria-disabled={busy}
                    className="min-h-11 font-semibold underline underline-offset-4"
                    onClick={() => visit("pick")}
                  >
                    Change card
                  </button>
                </div>
              )}
              <ul className="@container">
                {rows(card, report.year, !source.remove).map(
                  ({ name, rate, dates, remove: key, amount }, index) => (
                    <li
                      key={key ?? index}
                      className="flex min-h-11 items-center gap-2 @max-[14rem]:flex-wrap @max-[14rem]:gap-y-0"
                    >
                      <strong className="min-w-12 shrink-0 text-base @max-[14rem]:min-w-0">
                        {rate}
                      </strong>
                      <span className="min-w-0 flex-1 py-1 @max-[14rem]:order-last @max-[14rem]:basis-full">
                        {name}
                        {dates && (
                          <span className="block text-sm text-muted">
                            {dates}
                          </span>
                        )}
                      </span>
                      {amount !== null && (
                        <strong className="ml-auto max-w-1/3">{amount}</strong>
                      )}
                      {key && (
                        <button
                          aria-label={"Remove " + name + ", " + rate}
                          aria-disabled={busy}
                          className="grid size-11 shrink-0 place-items-center rounded-full bg-page"
                          onClick={() => remove(key)}
                        >
                          <X size={16} />
                        </button>
                      )}
                    </li>
                  ),
                )}
              </ul>
              {mode === "add" ? (
                <AddCategory
                  {...controls}
                  initial={
                    open?.quarter ?? defaults(card, report.year, report.as_of)
                  }
                  unit={unit(product)}
                  submit={append}
                />
              ) : (
                <>
                  {error && (
                    <p role="alert" className="text-sm text-error">
                      {error}
                    </p>
                  )}
                  <button
                    ref={add}
                    className={pill + " mt-2 bg-page"}
                    aria-disabled={busy}
                    onClick={() => visit("add")}
                  >
                    <Plus size={18} aria-hidden />
                    Add a category
                  </button>
                </>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
