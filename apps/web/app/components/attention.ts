import { createContext, useContext, useEffect, useRef } from "react";

/** Opens the section around it. Nothing to do where there is none. */
export const AttentionContext = createContext<() => void>(() => {});

/**
 * Opens the section that this is in for something the person has to see, each time
 * that it changes. On arrival, a link to a section comes first.
 */
export function useAttention(news: unknown) {
  const open = useContext(AttentionContext);
  const arriving = useRef(true);
  useEffect(() => {
    const linked = arriving.current && window.location.hash !== "";
    arriving.current = false;
    if (news && !linked) open();
  }, [news, open]);
}
