"use client";

import { useId, useState, type ReactNode } from "react";
import { useSceneSlider } from "../hills/use-scene-slider";
import { money } from "../overview/format";
import { Birds } from "../hills/birds";
import { Sun } from "../hills/sun";
import { SceneAmount } from "../overview/tile";
import { FieldPicture } from "./field-picture";
import type { Field } from "./fields";

const heights = {
  /** With a band below it. */
  low: "h-37.5 sm:h-50",
  high: "h-47.5 sm:h-67.5",
};

/** The scene without figures, for loading and failures in the same place. */
export function SceneFrame({
  size,
  sky = false,
  children,
  band,
  picture = <FieldPicture fields={[]} />,
}: {
  size: keyof typeof heights;
  /** The sun and both birds stand beside the words, with or without a picture. */
  sky?: boolean;
  children: ReactNode;
  band?: ReactNode;
  /** Null leaves out the ground as well. */
  picture?: ReactNode;
}) {
  return (
    <div className="scene relative overflow-hidden wrap-anywhere rounded-[1.75rem] bg-mint">
      {sky && (
        <>
          <Sun />
          <Birds className="top-6 right-19 w-12 sm:top-12 sm:right-[calc(6%+8.5rem)] sm:w-20" />
        </>
      )}
      <div
        className={`relative z-10 min-h-34 p-5 sm:min-h-46 sm:p-8 ${picture === null ? "" : "pb-0 sm:pb-0"} ${sky ? "max-sm:pt-18 sm:pr-[calc(6%+14rem)]" : ""}`}
      >
        <div className="@container">{children}</div>
      </div>
      {picture !== null && (
        <div className={`relative ${heights[size]}`}>{picture}</div>
      )}
      {band}
    </div>
  );
}

/** The loading state. It shows no figure, and is as tall as with one. */
export function LoadingScene({
  size,
  title,
  name,
  announce = true,
  sky,
  band,
}: {
  size: keyof typeof heights;
  sky?: boolean;
  title?: string;
  /** What is loading. */
  name: string;
  announce?: boolean;
  band?: ReactNode;
}) {
  const heading = "min-h-lh font-semibold sm:text-lg";
  return (
    <SceneFrame size={size} sky={sky} band={band}>
      {title ? (
        <h2 className={heading}>{title}</h2>
      ) : (
        <div className={heading} />
      )}
      <SceneAmount />
      <p
        className="mt-2 min-h-[2lh] sm:text-lg lg:min-h-lh"
        role={announce ? "status" : undefined}
      >
        Loading {name}…
      </p>
    </SceneFrame>
  );
}

/**
 * A total and the fields that make it up. It is a slider over them that starts at the
 * total, so a pointer, a finger and the arrow keys put one field in the headline.
 */
export function FieldScene({
  size,
  title,
  amount,
  currency,
  note,
  fields,
  label,
  sky = false,
  band,
}: {
  size: keyof typeof heights;
  /** With the sun and the birds in the sky, and no ground without fields. */
  sky?: boolean;
  title: string;
  amount: string | null;
  currency: string;
  note: ReactNode;
  fields: readonly Field[];
  /** Of the slider. */
  label: string;
  band?: ReactNode;
}) {
  const [selected, setSelected] = useState<number | null>(null);
  const field = selected === null ? null : fields[selected];
  return (
    <SceneFrame
      size={size}
      sky={sky}
      band={band}
      picture={
        fields.length > 0 ? (
          <Slider
            label={label}
            total={`${title}: ${money(amount, currency)}`}
            fields={fields}
            currency={currency}
            selected={selected}
            onSelect={setSelected}
            last={!band}
            sun={!sky}
          />
        ) : sky ? null : undefined
      }
    >
      {/* The total's own words keep their place, so that nothing moves under the pointer. */}
      <div className="grid font-semibold *:[grid-area:1/1] sm:text-lg">
        <h2 className={field ? "opacity-0" : ""}>{title}</h2>
        {field && <p className="truncate">{field.name}</p>}
      </div>
      <SceneAmount amount={field ? field.amount : amount} currency={currency} />
      <div className="mt-2 grid min-h-[2lh] pr-[min(5rem,25%)] text-balance *:[grid-area:1/1] sm:text-lg lg:min-h-lh">
        <p className={field ? "invisible" : ""}>{note}</p>
        {field && <p className="line-clamp-2">{field.note}</p>}
      </div>
    </SceneFrame>
  );
}

function Slider({
  label,
  total,
  fields,
  currency,
  selected,
  onSelect,
  last,
  sun,
}: {
  label: string;
  total: string;
  fields: readonly Field[];
  currency: string;
  selected: number | null;
  onSelect: (index: number | null) => void;
  /** Whether it ends the tile, whose corners are round. */
  last: boolean;
  sun: boolean;
}) {
  const id = useId();
  const slider = useSceneSlider({
    first: -1,
    last: fields.length - 1,
    current: selected ?? -1,
    picked: selected !== null,
    nearest: (place) =>
      Math.max(
        fields.findLastIndex(({ left }) => left <= place),
        0,
      ),
    onSelect,
  });
  const field = selected === null ? null : fields[selected];
  return (
    <>
      {sun && (
        <svg
          aria-hidden="true"
          viewBox="0 0 100 100"
          className="hills-sun absolute -top-10 right-4 size-17 overflow-visible fill-sun sm:-top-19 sm:right-[9%] sm:size-36"
        >
          <circle cx="50" cy="50" r="50" />
        </svg>
      )}
      <div
        {...slider}
        aria-label={label}
        aria-describedby={id}
        aria-valuetext={
          field
            ? `${field.name}: ${money(field.amount, currency)}. ${field.note}`
            : total
        }
        className="group absolute inset-0 touch-pan-y outline-none"
      >
        <span id={id} className="sr-only">
          Use the arrow keys to read each part.
        </span>
        <FieldPicture fields={fields} selected={selected} />
        {/* Two lines, because one color would not show on every field. */}
        <div
          className={`${last ? "rounded-b-[1.75rem]" : ""} pointer-events-none absolute inset-0 border-3 border-ink outline-2 -outline-offset-5 outline-white not-group-focus-visible:hidden`}
        />
      </div>
    </>
  );
}
