/** The space that the words above the hills leave for the sun. */
export const BESIDE_SUN = "sm:pr-[calc(6%+9.5rem)] max-sm:[&>h2]:pr-14";

/**
 * It stands in the sky beside the words of a tile with hills, so that neither the hills
 * nor their labels cover it.
 */
export function Sun() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 100 100"
      className="hills-sun absolute top-4 right-4 size-12 overflow-visible fill-sun sm:top-8 sm:right-[6%] sm:size-32"
    >
      <circle cx="50" cy="50" r="50" />
    </svg>
  );
}
