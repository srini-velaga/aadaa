import type { Links } from "./banks";

export const noneLeft = ({ used, limit }: Links) => used >= limit;

/** The limit can be lowered below what somebody has used already. */
export const linksUsed = ({ used, limit }: Links) =>
  used > limit
    ? "All free bank links used"
    : `${used} of ${limit} free bank ${limit === 1 ? "link" : "links"} used`;

/** What takes the place of connecting a bank once every link is used. */
export const NONE_LEFT =
  "You have used all your free bank links. You can still upload a file or enter an account by hand.";

/** How to go on with a bank that can only be connected as new. */
export const connectAsNew = (links: Links | null) =>
  links && noneLeft(links)
    ? "You have no free bank link left, so you can’t connect it again. Its accounts keep their history, and their last balances still count. Archive them before you upload a file or enter the account by hand."
    : "To go on, archive its accounts, then connect the bank as new. That uses another free bank link.";

/** What people read before they link a bank. */
export function FreeLinks({ links }: { links: Links }) {
  const { limit } = links;
  return (
    <div className="mt-4 max-w-prose space-y-2 rounded-2xl bg-page p-4 leading-7">
      <p className="font-bold">
        You can link {limit} {limit === 1 ? "bank" : "banks"} in total, for
        free.
      </p>
      <p>
        All your accounts at one bank count as one if they share a sign-in.
        Disconnecting a bank does not free up a link. Repairing a connection
        does not use one.
      </p>
      <p>Uploads and accounts you enter by hand are always free.</p>
      <p className="text-muted">{linksUsed(links)}.</p>
    </div>
  );
}
