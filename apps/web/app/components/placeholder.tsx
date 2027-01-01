/** A quiet bar where something is still loading. Give it a size. It is never an amount. */
export const BAR_CLASS = "rounded-full bg-ink/10 motion-safe:animate-pulse";

/** What a section says while it loads. The bars show it to everyone who sees them. */
export const UNSEEN_CLASS = "sr-only forced-colors:not-sr-only";

/** Lines of a section that is loading. Its title stands above them already. */
export function Placeholder() {
  return (
    <div aria-hidden="true" className="mt-5 space-y-5">
      {["w-3/5", "w-4/5", "w-3/5"].map((width, line) => (
        <div key={line} className={`h-4 ${width} ${BAR_CLASS}`} />
      ))}
    </div>
  );
}
