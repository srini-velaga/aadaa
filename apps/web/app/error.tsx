"use client";

import { UnexpectedError } from "./components/unexpected-error";

/** For an error outside the pages of the app, or in the app around them. */
export default function RootError({ error }: { error: Error }) {
  return (
    <main className="wrap pb-8">
      <UnexpectedError error={error} />
    </main>
  );
}
