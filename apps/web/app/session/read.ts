import type { Session } from "./session";

/** Reads as the signed-in owner. Null means it could not be loaded. */
export async function readPrivate<T>(
  session: Session,
  get: (
    ...args: Parameters<Parameters<Session["call"]>[0]>
  ) => Promise<{ data?: T; response: Response }>,
): Promise<T | null> {
  try {
    const { data, response } = await session.call(get);
    return response.ok ? (data ?? null) : null;
  } catch {
    return null;
  }
}
