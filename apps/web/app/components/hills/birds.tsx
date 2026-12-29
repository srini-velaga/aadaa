import type { CSSProperties } from "react";
export function Birds({
  className,
  style,
}: {
  className: string;
  style?: CSSProperties;
}) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 92 50"
      className={`hills-birds absolute overflow-visible stroke-ink ${className}`}
      style={style}
      fill="none"
      strokeWidth="4.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <g>
        <path d="M4 34Q18 30 24 44Q32 28 46 26" />
        <path d="M58 12Q68 9 72 18Q78 7 88 6" />
      </g>
    </svg>
  );
}
