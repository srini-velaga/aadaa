"use client";

import {
  Suspense,
  use,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useTransition,
  type ComponentType,
  type ReactNode,
  type RefObject,
} from "react";
import { flushSync } from "react-dom";
import { PRIMARY_BUTTON_CLASS } from "./transactions/transactions.styles";

// Route fallbacks show the same text. Only the section waiting on data announces it.
export function Loading({
  name,
  announce = true,
}: {
  name: string;
  announce?: boolean;
}) {
  return (
    <p
      className="rounded-2xl bg-soft p-6"
      role={announce ? "status" : undefined}
    >
      Loading {name.toLowerCase()}…
    </p>
  );
}

/** Names what failed, right where it belongs. What did load stays as it is. */
export function Retry({
  name,
  retry,
  refreshed = false,
  announce = true,
  place,
}: {
  name: string;
  retry: () => void;
  announce?: boolean;
  /** Whether it can replace something that was in use. */
  refreshed?: boolean;
  /** Has the focus while it is tried again, and gives it back after another failure. */
  place?: RefObject<HTMLElement | null>;
}) {
  const buttonRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (refreshed && document.activeElement === document.body)
      buttonRef.current?.focus({ preventScroll: true });
  }, [refreshed]);
  // A layout effect, because it also runs when this was only hidden while it loaded.
  useLayoutEffect(() => {
    if (place?.current && document.activeElement === place.current)
      buttonRef.current?.focus({ preventScroll: true });
  }, [place]);
  // The button goes away while it loads. What is around it takes the focus then.
  useLayoutEffect(() => {
    const button = buttonRef.current;
    return () => {
      if (!button || document.activeElement !== button) return;
      const around: HTMLElement[] = [];
      for (let next = button.parentElement; next; next = next.parentElement)
        around.push(next);
      queueMicrotask(() => {
        if (document.activeElement !== document.body) return;
        const home = around.find((each) => each.isConnected);
        if (!home || home === document.body) return;
        if (!home.hasAttribute("tabindex")) home.tabIndex = -1;
        home.classList.add("outline-none");
        home.focus({ preventScroll: true });
      });
    };
  }, []);
  return (
    <div className="rounded-2xl bg-soft p-4">
      <p role={announce ? "alert" : undefined}>{name} could not be loaded.</p>
      <button
        ref={buttonRef}
        type="button"
        onClick={retry}
        aria-label={`Try again: ${name}`}
        className={`${PRIMARY_BUTTON_CLASS} mt-3`}
      >
        Try again
      </button>
    </div>
  );
}

function Result<T>({
  request,
  failure,
  onLoaded,
  children,
}: {
  request: Promise<T | null>;
  failure: ReactNode;
  onLoaded: (request: Promise<T | null>) => void;
  children: (data: T) => ReactNode;
}) {
  const data = use(request);
  const loaded = data !== null;
  useEffect(() => {
    if (loaded) onLoaded(request);
  }, [loaded, request, onLoaded]);
  return data === null ? failure : children(data);
}

function Unwrapped({ children }: { children: ReactNode }) {
  return children;
}

/** The answer from before, if the next one could not be loaded. */
export async function orBefore<T>(
  next: Promise<T | null>,
  before: Promise<T | null>,
) {
  return (await next) ?? before;
}

/** A read that can be tried again. Sections that share it load and fail together. */
export function useRequest<T>(
  initial: Promise<T | null>,
  load: () => Promise<T | null>,
) {
  const [request, setRequest] = useState(initial);
  const [refreshed, setRefreshed] = useState(false);
  const [, startTransition] = useTransition();
  // A save can end after another period was chosen, and then reads that one.
  const newest = useRef(load);
  useEffect(() => {
    newest.current = load;
  });
  const ask = () => setRequest(load().catch(() => null));
  return {
    request,
    refreshed,
    retry: ask,
    /** Reads something else. In a transition, the old answer stays until it arrives. */
    change: (next: () => Promise<T | null>) =>
      setRequest(next().catch(() => null)),
    /**
     * The old answer stays on screen until the new one arrives. If none does, it stays
     * where nothing is known to have changed, because it can still be right.
     */
    refresh: (changed: boolean) =>
      startTransition(() => {
        const next = newest.current().catch(() => null);
        setRefreshed(true);
        setRequest((before) => (changed ? next : orBefore(next, before)));
      }),
  };
}

/** Undefined while loading, and null when it could not be loaded. */
export function useAnswer<T>(request: Promise<T>) {
  return useLatestAnswer(request).answer;
}

/** With whether it is for this request. Until that one is known, the last one stays. */
export function useLatestAnswer<T>(request: Promise<T>) {
  const [known, setKnown] = useState<{ answer: T; request: Promise<T> }>();
  useEffect(() => {
    let current = true;
    request.then((value) => {
      if (current) setKnown({ answer: value, request });
    });
    return () => {
      current = false;
    };
  }, [request]);
  return { answer: known?.answer, current: known?.request === request };
}

export function Section<T>({
  request,
  refreshed,
  retry,
  name,
  fallback,
  failureWrapper: FailureWrapper = Unwrapped,
  announceFailure = true,
  children,
}: Pick<ReturnType<typeof useRequest<T>>, "request" | "retry"> & {
  refreshed?: boolean;
  name: string;
  fallback?: ReactNode;
  /** Only one section announces a shared request failure. */
  announceFailure?: boolean;
  failureWrapper?: ComponentType<{ name: string; children: ReactNode }>;
  children: (data: T) => ReactNode;
}) {
  const place = useRef<HTMLParagraphElement>(null);
  const [retried, setRetried] = useState(false);
  const [loaded, setLoaded] = useState<Promise<T | null>>();
  /** The button goes away, so the focus waits here, where the section will be. */
  function tryAgain() {
    flushSync(() => setRetried(true));
    place.current?.focus({ preventScroll: true });
    retry();
  }
  const section = (
    <Suspense fallback={fallback ?? <Loading name={name} />}>
      <Result
        request={request}
        onLoaded={setLoaded}
        failure={
          <FailureWrapper name={name}>
            <Retry
              name={name}
              retry={tryAgain}
              refreshed={refreshed}
              announce={announceFailure}
              place={place}
            />
          </FailureWrapper>
        }
      >
        {children}
      </Result>
    </Suspense>
  );
  return (
    <>
      {retried && (
        <p ref={place} role="status" tabIndex={-1} className="sr-only">
          {loaded === request ? `${name} loaded.` : ""}
        </p>
      )}
      {section}
    </>
  );
}

export function Report<T>({
  initial,
  load,
  name,
  children,
}: {
  initial: Promise<T | null>;
  load: () => Promise<T | null>;
  name: string;
  children: (data: T) => ReactNode;
}) {
  return (
    <Section {...useRequest(initial, load)} name={name}>
      {children}
    </Section>
  );
}
