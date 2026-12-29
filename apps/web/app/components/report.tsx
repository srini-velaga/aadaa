"use client";

import {
  Suspense,
  use,
  useEffect,
  useRef,
  useState,
  useTransition,
  type ComponentType,
  type ReactNode,
} from "react";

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

export function Retry({
  name,
  retry,
  refreshed = false,
  announce = true,
}: {
  name: string;
  retry: () => void;
  announce?: boolean;
  /** Whether it can replace something that was in use. */
  refreshed?: boolean;
}) {
  const buttonRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (refreshed && document.activeElement === document.body)
      buttonRef.current?.focus({ preventScroll: true });
  }, [refreshed]);
  return (
    <div className="rounded-2xl bg-danger p-4">
      <p role={announce ? "alert" : undefined}>{name} could not be loaded.</p>
      <button
        ref={buttonRef}
        type="button"
        onClick={retry}
        aria-label={`Try again: ${name}`}
        className="mt-3 min-h-11 rounded-full border border-ink px-5 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        Try again
      </button>
    </div>
  );
}

function Result<T>({
  request,
  failure,
  children,
}: {
  request: Promise<T | null>;
  failure: ReactNode;
  children: (data: T) => ReactNode;
}) {
  const data = use(request);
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
  return (
    <Suspense fallback={fallback ?? <Loading name={name} />}>
      <Result
        request={request}
        failure={
          <FailureWrapper name={name}>
            <Retry
              name={name}
              retry={retry}
              refreshed={refreshed}
              announce={announceFailure}
            />
          </FailureWrapper>
        }
      >
        {children}
      </Result>
    </Suspense>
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
