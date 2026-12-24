"use client";

import {
  Fragment,
  Suspense,
  use,
  useState,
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

export function Retry({ name, retry }: { name: string; retry: () => void }) {
  return (
    <div className="rounded-2xl bg-danger p-4">
      <p role="alert">{name} could not be loaded.</p>
      <button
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

export function Report<T>({
  initial,
  load,
  name,
  fallback,
  failureWrapper: FailureWrapper = Fragment,
  children,
}: {
  initial: Promise<T | null>;
  load: () => Promise<T | null>;
  name: string;
  fallback?: ReactNode;
  failureWrapper?: ComponentType<{ children: ReactNode }>;
  children: (data: T) => ReactNode;
}) {
  const [request, setRequest] = useState(initial);
  return (
    <Suspense fallback={fallback ?? <Loading name={name} />}>
      <Result
        request={request}
        failure={
          <FailureWrapper>
            <Retry
              name={name}
              retry={() => setRequest(load().catch(() => null))}
            />
          </FailureWrapper>
        }
      >
        {children}
      </Result>
    </Suspense>
  );
}
