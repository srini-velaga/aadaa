"use client";

import { ChevronRight } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ICON_CLASS } from "../../components/transactions/transactions.styles";

/** A white tile whose sections open one at a time. */
export function SectionTile({ children }: { children: ReactNode }) {
  return (
    <div className="@container mt-4 divide-y divide-hairline rounded-[1.75rem] bg-white px-4 py-1.5 wrap-anywhere text-ink sm:px-6">
      {children}
    </div>
  );
}

/**
 * One line of Settings that opens in place and closes the others. A link to its id
 * opens it too.
 */
export function Section({
  id,
  title,
  note,
  icon,
  open = false,
  openNow = false,
  lazy = false,
  children,
}: {
  id: string;
  title: string;
  note: string;
  icon: ReactNode;
  /** Open from the start. */
  open?: boolean;
  /** Something in it needs the person, so it opens in place of the others. */
  openNow?: boolean;
  /** Nothing inside is loaded before it opens. */
  lazy?: boolean;
  children: ReactNode;
}) {
  const root = useRef<HTMLDetailsElement>(null);
  const [opened, setOpened] = useState(open);

  // The browser keeps track of which one is open, and `open` never changes here.
  useEffect(() => {
    if (openNow && root.current) root.current.open = true;
  }, [openNow]);
  useEffect(() => {
    function follow() {
      const section = root.current;
      if (!section || window.location.hash !== `#${id}`) return;
      section.open = true;
      section.querySelector("summary")?.focus({ preventScroll: true });
      section.scrollIntoView();
    }
    follow();
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, [id]);

  return (
    <details
      ref={root}
      id={id}
      name="settings-section"
      open={open}
      onToggle={(event) => {
        if (event.currentTarget.open) setOpened(true);
      }}
      className="group scroll-mt-4"
    >
      <summary className="flex min-h-18 cursor-pointer list-none items-center gap-3.5 rounded-2xl py-3 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ink [&::-webkit-details-marker]:hidden">
        {/* With very large text, the words need its room. */}
        <span
          aria-hidden="true"
          className={`${ICON_CLASS} @max-[13rem]:hidden`}
        >
          {icon}
        </span>
        <span className="min-w-0 flex-1">
          <h2 className="font-bold tracking-tight">{title}</h2>
          <span className="mt-0.5 block text-sm text-muted">{note}</span>
        </span>
        <ChevronRight
          size={20}
          aria-hidden
          className="shrink-0 text-muted transition-transform group-open:rotate-90 motion-reduce:transition-none"
        />
      </summary>
      {/* Under the title where there is room for it. */}
      <div className="pt-1 pb-5 sm:pl-14.5">
        {lazy && !opened ? null : children}
      </div>
    </details>
  );
}
