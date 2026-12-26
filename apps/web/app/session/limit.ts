/** The API's own words about a limit on what one person can store. See ADR 0014. */
export function limitReached(error: unknown): string | null {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (!Array.isArray(detail)) return null;
  const found = detail.find(({ type }) => type === "limit_reached");
  return found ? `${found.msg}.` : null;
}
