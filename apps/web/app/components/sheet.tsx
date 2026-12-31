"use client";

import { X } from "lucide-react";
import {
  useEffect,
  useEffectEvent,
  useId,
  useLayoutEffect,
  useRef,
  useSyncExternalStore,
  type ReactNode,
  type Ref,
} from "react";
import { createPortal } from "react-dom";

const never = () => () => {};

/** The phone's keyboard lies over the page, so the sheet stands on top of it. */
function watchKeyboard(sheet: HTMLElement) {
  const view = window.visualViewport;
  if (!view) return () => {};
  function fit() {
    // Pinching to zoom changes the same sizes, and moves nothing.
    const covered =
      view!.scale > 1
        ? 0
        : Math.max(0, window.innerHeight - view!.height - view!.offsetTop);
    sheet.style.setProperty("--keyboard", `${covered}px`);
  }
  fit();
  view.addEventListener("resize", fit);
  view.addEventListener("scroll", fit);
  return () => {
    view.removeEventListener("resize", fit);
    view.removeEventListener("scroll", fit);
  };
}

/** Keeps the page behind it still, and where it was. */
function holdPage() {
  const root = document.documentElement;
  const shell = document.querySelector<HTMLElement>(".app-shell");
  const { overflow, paddingRight } = root.style;
  // Without its scrollbar the page would get wider and move.
  const bar = window.innerWidth - root.clientWidth;
  root.style.overflow = "hidden";
  if (bar > 0) root.style.paddingRight = `${bar}px`;
  if (shell) shell.inert = true;
  return () => {
    root.style.overflow = overflow;
    root.style.paddingRight = paddingRight;
    if (shell) shell.inert = false;
  };
}

const visible = (element: Element) =>
  element.checkVisibility({ visibilityProperty: true });

/** Tab goes from the last control in the sheet to the first, and back. */
function keepTab(event: KeyboardEvent, sheet: HTMLElement) {
  const from = document.activeElement;
  if (!from || !sheet.contains(from)) return;
  // Plaid's window lies over the sheet and has to stay within reach.
  if ([...document.querySelectorAll("iframe")].some(visible)) return;
  const controls = [
    ...sheet.querySelectorAll<HTMLElement>(
      "a[href], button, input, select, textarea, summary, [tabindex]",
    ),
  ].filter(
    (control) =>
      control.tabIndex >= 0 &&
      !control.matches(":disabled") &&
      visible(control),
  );
  // The focus can also be on a heading, which Tab itself never reaches.
  const ahead = event.shiftKey
    ? Node.DOCUMENT_POSITION_PRECEDING
    : Node.DOCUMENT_POSITION_FOLLOWING;
  if (controls.some((to) => from.compareDocumentPosition(to) & ahead)) return;
  event.preventDefault();
  controls.at(event.shiftKey ? -1 : 0)?.focus();
}

/**
 * A panel over the page, from the right on wide windows and from the bottom on phones.
 * What is in it stays while it is closed, so that nothing typed or begun is lost.
 *
 * It is not a modal dialog element. Plaid's window goes into the page itself, and one of
 * those would lie on top of it and keep every key and click from it.
 */
export function Sheet({
  open,
  title,
  titleRef,
  back,
  action,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  /** Gets the focus when the sheet opens. */
  titleRef?: Ref<HTMLHeadingElement>;
  /** Stands above the title. */
  back?: ReactNode;
  /** Stands beside the title. */
  action?: ReactNode;
  onClose: () => void;
  children: ReactNode;
}) {
  const id = useId();
  const inBrowser = useSyncExternalStore(
    never,
    () => true,
    () => false,
  );
  const sheet = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const shown = open && inBrowser;

  // What had the focus before. React puts it back where it was while it takes the sheet
  // away, so it can only move after that.
  const opener = useRef<Element>(null);
  useLayoutEffect(() => {
    if (!shown) {
      const before = opener.current;
      if (!before) return;
      opener.current = null;
      // What opened it can be gone, for example after the page loaded again.
      const back =
        before instanceof HTMLElement &&
        before !== document.body &&
        before.isConnected
          ? before
          : document.getElementById("main-content");
      back?.focus({ preventScroll: true });
      return;
    }
    opener.current = document.activeElement;
    const release = holdPage();
    sheet.current!.querySelector<HTMLElement>("[data-sheet-title]")?.focus({
      preventScroll: true,
    });
    return release;
  }, [shown]);

  // Another view starts at its top.
  useEffect(() => {
    scroller.current?.scrollTo(0, 0);
  }, [title]);

  useEffect(() => (shown ? watchKeyboard(sheet.current!) : undefined), [shown]);

  const close = useEffectEvent(onClose);
  useEffect(() => {
    if (!shown) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented) return;
      // A dialog of its own, such as the one before signing out, comes first.
      if (document.querySelector("dialog[open]")) return;
      if (event.key === "Tab") keepTab(event, sheet.current!);
      if (event.key !== "Escape") return;
      event.preventDefault();
      close();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [shown]);

  if (!inBrowser) return null;
  return createPortal(
    <div
      className={`fixed inset-0 z-40 print:hidden ${open ? "" : "pointer-events-none"}`}
    >
      <div
        aria-hidden
        onClick={onClose}
        className={`absolute inset-0 bg-night/40 motion-safe:transition-opacity motion-safe:duration-200 ${open ? "" : "opacity-0"}`}
      />
      <div
        ref={sheet}
        role="dialog"
        aria-modal="true"
        aria-labelledby={id}
        className={
          "absolute inset-x-0 bottom-(--keyboard,0px) flex max-h-[calc(100dvh-var(--keyboard,0px)-env(safe-area-inset-top)-1rem)] flex-col overflow-hidden rounded-t-[1.75rem] bg-page text-ink shadow-xl motion-safe:duration-300 motion-safe:ease-[cubic-bezier(0.16,1,0.3,1)] md:inset-y-0 md:right-0 md:bottom-0 md:left-auto md:max-h-none md:w-[min(34rem,90vw)] md:rounded-l-[1.75rem] md:rounded-tr-none " +
          (open
            ? "motion-safe:transition-transform"
            : "invisible max-md:translate-y-full motion-safe:transition-[transform,visibility] md:translate-x-full")
        }
      >
        <div className="flex shrink-0 items-start justify-between gap-3 px-4 pt-3 pb-2 sm:px-6 sm:pt-5">
          <div className="min-w-0">
            {back}
            <div className="flex min-h-11 flex-wrap items-center gap-x-4 gap-y-1">
              <h2
                id={id}
                ref={titleRef}
                data-sheet-title
                tabIndex={-1}
                className="rounded-lg text-2xl font-extrabold tracking-tight wrap-anywhere focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
              >
                {title}
              </h2>
              {action}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="grid size-11 shrink-0 cursor-pointer place-items-center rounded-full bg-white hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            <X size={20} aria-hidden />
          </button>
        </div>
        <div
          ref={scroller}
          className="min-h-0 grow overflow-y-auto overscroll-contain px-4 pt-1 pb-[calc(1.5rem+env(safe-area-inset-bottom))] sm:px-6"
        >
          {children}
        </div>
      </div>
    </div>,
    document.body,
  );
}
