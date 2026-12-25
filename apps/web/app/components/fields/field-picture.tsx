import { useId } from "react";
import { type Field, FIELD_COLORS } from "./fields";

/** One crest for all fields, in a box of 1000 by 200. */
const CREST =
  "M0 40C120 6 250 4 380 24C520 46 640 44 760 22C850 6 930 8 1000 20V200H0Z";
const percent = (part: number) => `${part * 100}%`;

/**
 * Fields side by side under one crest. A field's width is its share, and its name and
 * share stand in it where they fit. Without fields the ground is `mist`.
 */
export function FieldPicture({
  fields,
  selected = null,
  still = false,
}: {
  fields: readonly Field[];
  /** The others are darker. */
  selected?: number | null;
  /** Without the motion of a scene. */
  still?: boolean;
}) {
  const id = useId();
  return (
    <div aria-hidden="true" className="absolute inset-0">
      <svg
        viewBox="0 0 1000 200"
        preserveAspectRatio="none"
        className={`${fields.length > 0 && !still ? "hills" : ""} absolute inset-0 size-full overflow-hidden`}
      >
        <clipPath id={id}>
          <path d={CREST} />
        </clipPath>
        <g>
          <g clipPath={`url(#${id})`}>
            {fields.length === 0 && (
              <rect width="1000" height="200" className="fill-mist" />
            )}
            {fields.map((field, index) => (
              <g key={field.id} data-part="field">
                <rect
                  x={field.left * 1000}
                  width={field.width * 1000}
                  height="200"
                  className={FIELD_COLORS[field.color].fill}
                />
                {selected !== null && selected !== index && (
                  <rect
                    x={field.left * 1000}
                    width={field.width * 1000}
                    height="200"
                    className="fill-ink/25"
                  />
                )}
              </g>
            ))}
            {fields.slice(1).map(({ id: key, left }) => (
              <path
                key={key}
                d={`M${left * 1000} 0V200`}
                strokeWidth="3"
                vectorEffect="non-scaling-stroke"
                className="field-gap"
              />
            ))}
          </g>
        </g>
      </svg>
      {fields.map(({ id: key, name, share, color, left, width }) => (
        <div
          key={key}
          className={`@container absolute inset-y-0 flex items-end ${FIELD_COLORS[color].text}`}
          style={{ left: percent(left), width: percent(width) }}
        >
          <div className="hidden min-w-0 px-1 pb-4 text-[0.8125rem] leading-snug font-semibold @min-[3rem]:block @min-[4rem]:px-2 @min-[7rem]:px-4 @min-[9.5rem]:px-6 @min-[9.5rem]:pb-5 @min-[9.5rem]:text-base forced-colors:bg-[Canvas]">
            <span className="line-clamp-2 hyphens-auto wrap-anywhere">
              {name}
            </span>
            <span className="block font-extrabold tracking-tight whitespace-nowrap @min-[4rem]:text-sm @min-[7rem]:text-xl @min-[9.5rem]:text-3xl">
              {share}
            </span>
          </div>
        </div>
      ))}
    </div>
  );
}
