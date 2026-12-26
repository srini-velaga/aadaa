import { notFound } from "next/navigation";

/**
 * Every preview page starts with this. A layout is not enough, because a request can
 * claim to have the layout already and then gets the page alone. next.config.mjs decides
 * at build time, so no setting of a server can show the previews.
 */
export function hideOnVercel() {
  if (process.env.HIDE_PREVIEWS) notFound();
}
