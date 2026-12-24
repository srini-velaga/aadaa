"use client";

import { Suspense, use, useState, type ReactNode } from "react";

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
  retry,
  name,
  children,
}: {
  request: Promise<T | null>;
  retry: () => void;
  name: string;
  children: (data: T) => ReactNode;
}) {
  const data = use(request);
  return data === null ? <Retry name={name} retry={retry} /> : children(data);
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
  const [request, setRequest] = useState(initial);
  return (
    <Suspense
      fallback={
        <p className="rounded-2xl bg-soft p-6" role="status">
          Loading {name.toLowerCase()}…
        </p>
      }
    >
      <Result
        request={request}
        retry={() => setRequest(load().catch(() => null))}
        name={name}
      >
        {children}
      </Result>
    </Suspense>
  );
}
