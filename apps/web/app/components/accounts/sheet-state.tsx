"use client";

import Link from "next/link";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import { readQuarter, type Quarter } from "../card-rewards/model";

/** The accounts, their banks and the archived ones, in a sheet on Overview. The ways to
 * add one are at "#add-account". */
export const MANAGE_ACCOUNTS = "/overview#accounts";

export type Way = "file" | "type" | "bank";

/** What an alert leads to. A new object asks again for the same one. */
export interface SheetTarget {
  bank?: string;
  quarter?: Quarter;
}

const views: Record<string, "manage" | "add" | undefined> = {
  "#accounts": "manage",
  "#add-account": "add",
};

function useSheetState() {
  const [open, setOpen] = useState(false);
  /** What is in the sheet is only read once someone wants to see it. */
  const [visited, setVisited] = useState(false);
  /** The way to add an account that is open, or the question which one. */
  const [way, setWay] = useState<Way | "ask" | null>(null);
  /** Whether only the adding was asked for, so that leaving it closes the sheet. */
  const [direct, setDirect] = useState(false);
  const [target, setTarget] = useState<SheetTarget>();
  /** Set while a bank is being connected, which must not be dropped. */
  const connecting = useRef(false);

  const show = useCallback((view: "manage" | "add", next?: SheetTarget) => {
    setOpen(true);
    setVisited(true);
    // Copies, so that the same alert can lead to its card again.
    setTarget(
      next && { ...next, quarter: next.quarter && { ...next.quarter } },
    );
    if (connecting.current) return;
    setWay(view === "add" ? "ask" : null);
    setDirect(view === "add");
  }, []);

  // The address opens it too, and the browser's own Back closes it.
  useEffect(() => {
    let current = true;
    function follow() {
      if (!current) return;
      const view = views[window.location.hash];
      // The demo has the quarter of an alert in the address.
      const quarter = readQuarter(new URLSearchParams(window.location.search));
      if (view) show(view, { quarter });
      else setOpen(false);
    }
    queueMicrotask(follow);
    window.addEventListener("popstate", follow);
    return () => {
      current = false;
      window.removeEventListener("popstate", follow);
    };
  }, [show]);

  return useMemo(() => {
    function visit(view: "manage" | "add", next?: SheetTarget) {
      show(view, next);
      const hash = view === "add" ? "#add-account" : "#accounts";
      if (views[window.location.hash])
        window.history.replaceState(window.history.state, "", hash);
      else window.history.pushState({ accountsSheet: true }, "", hash);
    }
    return {
      open,
      visited,
      way,
      setWay,
      direct,
      target,
      manage: (next?: SheetTarget) => visit("manage", next),
      add: () => visit("add"),
      setConnecting(on: boolean) {
        connecting.current = on;
      },
      close() {
        setOpen(false);
        if (window.history.state?.accountsSheet) window.history.back();
        else if (views[window.location.hash])
          window.history.replaceState(
            null,
            "",
            window.location.pathname + window.location.search,
          );
      },
    };
  }, [open, visited, way, direct, target, show]);
}

export type AccountsSheet = ReturnType<typeof useSheetState>;
const Context = createContext<AccountsSheet | null>(null);

export function AccountsSheetState({ children }: { children: ReactNode }) {
  return <Context value={useSheetState()}>{children}</Context>;
}

/** Null on every page but Overview. */
export const useAccountsSheet = () => useContext(Context);

/** Opens the sheet where it is on this page, and leads to it from any other. */
export function AccountsLink({
  target,
  href = MANAGE_ACCOUNTS,
  onNavigate,
  ...link
}: Omit<ComponentProps<typeof Link>, "href" | "onNavigate" | "target"> & {
  target?: SheetTarget;
  /** For a new tab, where the demo has the target in the address. */
  href?: string;
  onNavigate?: () => void;
}) {
  const sheet = useAccountsSheet();
  return (
    <Link
      prefetch={false}
      {...link}
      href={href}
      onNavigate={(event) => {
        onNavigate?.();
        if (!sheet) return;
        event.preventDefault();
        sheet.manage(target);
      }}
    />
  );
}
