import type { paths } from "@finance/api-client";
import type { Session } from "./session";

type Report =
  paths["/v1/browser-errors"]["post"]["requestBody"]["content"]["application/json"];

const PAGES = new Map<string, Report["page"]>([
  ["/", "home"],
  ["/overview", "overview"],
  ["/accounts", "accounts"],
  ["/transactions", "transactions"],
  ["/transactions/import", "import"],
  ["/investments", "investments"],
  ["/settings", "settings"],
  ["/sign-in", "sign-in"],
]);

/** Code can give an error any name, so only these are passed on. */
const TYPES: Report["type"][] = [
  "Error",
  "TypeError",
  "RangeError",
  "ReferenceError",
  "SyntaxError",
  "AbortError",
  "ChunkLoadError",
  "InvalidStateError",
  "NotFoundError",
  "QuotaExceededError",
  "SecurityError",
  "TimeoutError",
];

/** The API takes no more than this for one error. */
const MAX_PLACES = 10;
/** One broken page can fail again and again. Loading it anew starts over. */
const MAX_REPORTS = 5;

// Vercel serves our code from the folder "immutable", and a local build does not.
const PLACE =
  /^\/_next\/static\/(?:immutable\/)?chunks\/((?:turbopack-)?[0-9a-z_-]{13}\.js)(?:\?[^:]*)?(:\d{1,6}:\d{1,8})\)?$/;

/** Chrome begins the stack with the error's text, which can quote anything. */
function withoutText({ stack, message }: Error) {
  const calls = String(stack);
  const start = calls.indexOf(message);
  return start >= 0 && /^[\w$]*(: )?$/.test(calls.slice(0, start))
    ? calls.slice(start + message.length)
    : calls;
}

function places(error: Error, origin: string) {
  const found: string[] = [];
  for (const line of withoutText(error).split("\n")) {
    const from = line.indexOf(`${origin}/_next/`);
    const place = from >= 0 && PLACE.exec(line.slice(from + origin.length));
    if (place) found.push(place[1] + place[2]);
  }
  return found.slice(0, MAX_PLACES);
}

/**
 * What may be known about an error: the page's name, its type and the places in our
 * code. Its text stays here, because it can quote what is on the page.
 */
export function describeError(
  error: unknown,
  pathname: string,
  origin: string,
): Report {
  const page = PAGES.get(pathname.replace(/(.)\/$/, "$1")) ?? "other";
  try {
    if (error instanceof Error)
      return {
        page,
        type: TYPES.find((type) => type === error.name) ?? "other",
        places: places(error, origin),
      };
  } catch {
    // Something else was thrown that only looks like an error.
  }
  return { page, type: "other", places: [] };
}

/**
 * Tells the API about errors that nothing in the app expected. Returns what an error
 * page calls. Without a session nothing is sent, so the demo reports nothing.
 */
export function watchErrors(session: Session) {
  const sent = new Set<string>();
  // A page can fail before it is known whether someone is signed in.
  const held: Report[] = [];
  const isKnown = () => session.getSnapshot().flow !== null;

  function deliver(body: Report) {
    const key = JSON.stringify(body);
    if (!session.getSnapshot().sessionId || sent.has(key)) return;
    if (sent.size >= MAX_REPORTS) return;
    sent.add(key);
    session
      .call((api, options) =>
        // Goes on when the person loads the page again at once.
        api.POST("/v1/browser-errors", { ...options, body, keepalive: true }),
      )
      .catch(() => {});
  }

  function send(
    error: unknown,
    replacedPage: boolean,
    pathname = window.location.pathname,
  ) {
    const body = describeError(error, pathname, window.location.origin);
    // Browser extensions and Plaid's script fail in our page too.
    if (!replacedPage && !body.places.length) return;
    if (isKnown()) deliver(body);
    else if (held.length < MAX_REPORTS) held.push(body);
  }

  session.subscribe(() => {
    if (isKnown()) held.splice(0).forEach(deliver);
  });
  window.addEventListener("error", ({ error }) => send(error, false));
  window.addEventListener("unhandledrejection", ({ reason }) =>
    send(reason, false),
  );
  return (error: unknown, pathname?: string) => send(error, true, pathname);
}
