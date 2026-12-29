import type { paths } from "@finance/api-client";

export type PageName =
  paths["/v1/browser-errors"]["post"]["requestBody"]["content"]["application/json"]["page"];

const PAGES = new Map<string, PageName>([
  ["/", "home"],
  ["/overview", "overview"],
  ["/trends", "trends"],
  ["/accounts", "accounts"],
  ["/transactions", "transactions"],
  ["/transactions/import", "import"],
  ["/investments", "investments"],
  ["/settings", "settings"],
  ["/sign-in", "sign-in"],
]);

/** The only thing about an address that is ever sent anywhere. */
export function pageName(pathname: string): PageName {
  return PAGES.get(pathname.replace(/(.)\/$/, "$1")) ?? "other";
}
