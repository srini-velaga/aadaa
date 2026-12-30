"use client";

import { SunMoon } from "lucide-react";
import { useSyncExternalStore } from "react";
import {
  APPEARANCES,
  chooseAppearance,
  currentAppearance,
  onAppearanceChange,
} from "../../appearance";
import { Section } from "./section";

const choices = {
  system: { name: "System", scheme: "scheme-light-dark" },
  light: { name: "Light", scheme: "scheme-light" },
  dark: { name: "Dark", scheme: "scheme-dark" },
};

/** The home page's landscape, in the colors that the choice would give. */
function Sample({ scheme }: { scheme: string }) {
  return (
    <svg
      viewBox="0 0 120 54"
      preserveAspectRatio="xMaxYMid slice"
      aria-hidden="true"
      className={`h-14 w-full rounded-xl bg-mint ${scheme}`}
    >
      <circle cx="95" cy="22" r="8" className="fill-sun" />
      <path d="M0 44C28 28 62 26 120 40V54H0Z" className="fill-hill" />
    </svg>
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
    <Section
      id="appearance"
      title="Appearance"
      note="Choose how aadaa looks"
      icon={<SunMoon size={20} />}
      open
    >
      <div
        role="radiogroup"
        aria-label="Appearance"
        aria-describedby="appearance-note"
        className="flex gap-2 sm:gap-2.5"
      >
        {APPEARANCES.map((value) => {
          const { name, scheme } = choices[value];
          return (
            <label
              key={value}
              className="grid min-w-0 flex-1 cursor-pointer gap-1.5 rounded-2xl border-2 border-transparent bg-page p-1.5 pb-2 text-center text-sm font-semibold hover:bg-soft has-checked:border-action has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink forced-colors:has-checked:border-[Highlight]"
            >
              <input
                type="radio"
                name="appearance"
                value={value}
                checked={chosen === value}
                onChange={() => chooseAppearance(value)}
                className="sr-only"
              />
              <Sample scheme={scheme} />
              {name}
            </label>
          );
        })}
      </div>
      <p id="appearance-note" className="mt-3 text-sm leading-6 text-muted">
        Applies to this browser.
      </p>
    </Section>
  );
}
