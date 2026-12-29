/** The ground, which stays in place through loading, data and failures. */
export function Ground() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 1000 100"
      preserveAspectRatio="none"
      className="absolute inset-x-0 bottom-0 h-[29%] w-full fill-night"
    >
      <path d="M0 40C160 6 300 28 470 38C660 49 820 2 1000 20V100H0Z" />
    </svg>
  );
}
