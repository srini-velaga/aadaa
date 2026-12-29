"use client";

import { Monitor, Moon, Sun, SunMoon } from "lucide-react";
import { useSyncExternalStore } from "react";
import {
  APPEARANCES,
  chooseAppearance,
  currentAppearance,
  onAppearanceChange,
} from "../../appearance";
import { fills } from "../../components/category";
import {
  ICON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";

const choices = {
  system: { name: "System", Icon: Monitor },
  light: { name: "Light", Icon: Sun },
  dark: { name: "Dark", Icon: Moon },
};

/** Net worth, a trend and category labels, all made up. */
function Preview() {
  return (
    <figure className="mt-5 max-w-sm">
      <div aria-hidden="true" className="rounded-3xl bg-page p-3">
        <div className="relative h-32 overflow-hidden rounded-2xl bg-mint p-4">
          <p className="text-xs font-semibold">Net worth</p>
          <p className="text-2xl font-extrabold tracking-tight">$12,340</p>
          <svg viewBox="0 0 10 10" className="absolute top-4 right-4 size-8">
            <circle cx="5" cy="5" r="5" className="fill-sun" />
          </svg>
          <svg
            viewBox="0 0 300 60"
            preserveAspectRatio="none"
            className="absolute inset-x-0 bottom-0 h-14 w-full"
          >
            <path
              d="M0 38C60 34 90 44 140 28S230 20 300 8V60H0Z"
              className="fill-hill"
            />
            <path
              d="M0 38C60 34 90 44 140 28S230 20 300 8"
              fill="none"
              strokeWidth="3"
              vectorEffect="non-scaling-stroke"
              className="stroke-ink"
            />
          </svg>
        </div>
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 rounded-2xl bg-white px-4 py-3 text-xs font-semibold">
          {(["housing", "groceries", "dining"] as const).map((category) => (
            <span
              key={category}
              className="flex items-center gap-1.5 capitalize"
            >
              <span className={`size-2.5 rounded-full ${fills[category]}`} />
              {category}
            </span>
          ))}
        </div>
      </div>
      <figcaption className="mt-2 text-sm text-muted">
        Preview with made-up figures
      </figcaption>
    </figure>
  );
}

/** Light, dark or as the device says. Only this browser knows it. */
export function AppearanceChoice() {
  const chosen = useSyncExternalStore(
    onAppearanceChange,
    currentAppearance,
    () => null,
  );
  return (
    <section aria-labelledby="appearance-heading" className={TILE_CLASS}>
      <span aria-hidden="true" className={ICON_CLASS}>
        <SunMoon size={20} />
      </span>
      <h2
        id="appearance-heading"
        className="mt-4 text-2xl font-bold tracking-tight"
      >
        Appearance
      </h2>
      <p id="appearance-note" className="mt-3 leading-7 text-muted">
        System follows this device. Your choice stays in this browser.
      </p>
      <div
        role="radiogroup"
        aria-labelledby="appearance-heading"
        aria-describedby="appearance-note"
        className="mt-4 flex max-w-sm flex-wrap rounded-3xl bg-page p-1"
      >
        {APPEARANCES.map((value) => {
          const { name, Icon } = choices[value];
          return (
            <label
              key={value}
              className="flex min-h-11 flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-full px-2 text-sm font-semibold hover:bg-soft has-checked:bg-ink has-checked:text-white has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink forced-colors:has-checked:outline-2"
            >
              <input
                type="radio"
                name="appearance"
                value={value}
                checked={chosen === value}
                onChange={() => chooseAppearance(value)}
                className="sr-only"
              />
              <Icon size={16} aria-hidden />
              {name}
            </label>
          );
        })}
      </div>
      <Preview />
    </section>
  );
}
