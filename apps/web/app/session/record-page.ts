import type { paths } from "@finance/api-client";
import { pageName } from "./page-name";
import type { Session } from "./session";

type Opening =
  paths["/v1/page-openings"]["post"]["requestBody"]["content"]["application/json"];

// An object, so that a page that is missing here does not compile.
const RECORDED: Record<Opening["page"], true> = {
  overview: true,
  trends: true,
  accounts: true,
  transactions: true,
  import: true,
  investments: true,
  settings: true,
};

const isRecorded = (page: string): page is Opening["page"] =>
  Object.hasOwn(RECORDED, page);

/** The page's own requests go first, and one that is left at once does not count. */
const WAIT_MS = 1000;

/**
 * Records that the signed-in person opened a page, by its name only. Nothing waits for
 * it, and nobody sees it fail. Call what it returns when the page is left.
 */
export function recordPage(session: Session, pathname: string) {
  const page = pageName(pathname);
  if (!isRecorded(page)) return;
  const timer = setTimeout(() => {
    session
      .call((api, options) =>
        api.POST("/v1/page-openings", { ...options, body: { page } }),
      )
      .catch(() => {});
  }, WAIT_MS);
  return () => clearTimeout(timer);
}
