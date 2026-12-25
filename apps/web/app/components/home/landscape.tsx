/** The Overview landscape, drawn for the full width of the window. */
export function HomeLandscape() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 1440 520"
      className="home-landscape"
      preserveAspectRatio="xMaxYMax slice"
    >
      <circle cx="1090" cy="190" r="150" className="fill-series-secondary" />
      <path
        className="fill-mint"
        data-hill="far"
        d="M0 420Q240 300 520 340T1010 280T1440 190V600H0Z"
      />
      <path
        data-hill="middle"
        d="M0 370Q260 300 560 400T1080 380T1440 300V600H0Z"
      />
      <path
        className="fill-action"
        data-hill="near"
        d="M0 480Q340 470 680 410T1180 340T1440 380V600H0Z"
      />
      <path className="fill-ink" d="M0 505Q420 520 800 478T1440 410V600H0Z" />
      <g
        className="stroke-ink"
        strokeWidth="5"
        strokeLinecap="round"
        fill="none"
      >
        <path d="M806 150q16 0 25 13q8-18 27-21M900 96q11 2 18 10q8-14 22-16" />
      </g>
    </svg>
  );
}
