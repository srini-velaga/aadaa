"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowLeftRight, House, TrendingUp } from "lucide-react";
import { useEffect, useState } from "react";

const ROUTES = [
  { href: "/overview", label: "Overview", icon: House },
  { href: "/trends", label: "Trends", icon: TrendingUp },
  { href: "/transactions", label: "Transactions", icon: ArrowLeftRight },
];

/** "page" for the route itself, "true" for the section holding a nested route. */
function currentState(pathname: string, href: string) {
  if (pathname === href) return "page";
  return pathname.startsWith(`${href}/`) ? "true" : undefined;
}

export function MainNav() {
  const pathname = usePathname();
  // Escape puts away the name that a pointer or the keyboard brought up.
  const [quiet, setQuiet] = useState(false);
  useEffect(() => {
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape") setQuiet(true);
    }
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, []);
  return (
    // One menu for both sizes: icons in a bar that stays at the bottom of a small window,
    // and names in a pill in the header of a wide one. globals.css places it.
    <nav
      aria-label="Main"
      onFocus={() => setQuiet(false)}
      className="main-menu w-full max-lg:order-last border-t border-ink/10 bg-white lg:w-auto lg:rounded-[1.75rem] lg:border-0 lg:p-1"
    >
      <ul className="mx-auto flex max-w-xl lg:max-w-none lg:flex-wrap lg:justify-center lg:gap-1">
        {ROUTES.map(({ href, label, icon: Icon }) => (
          <li key={href} className="min-w-11 flex-1 lg:flex-none">
            <Link
              href={href}
              aria-label={label}
              onPointerEnter={() => setQuiet(false)}
              aria-current={currentState(pathname, href)}
              className="group relative flex h-[min(4rem,72px)] items-center justify-center text-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ink aria-[current]:text-ink lg:h-auto lg:min-h-11 lg:rounded-full lg:border-2 lg:border-transparent lg:px-4 lg:text-[0.9375rem] lg:font-medium lg:hover:bg-soft lg:aria-[current]:bg-ink lg:aria-[current]:font-semibold lg:aria-[current]:text-white lg:focus-visible:outline-offset-2 lg:forced-colors:border-[Canvas] lg:forced-colors:aria-[current]:border-[Highlight]"
            >
              {/* The edge tells the current page apart where mint is faint. */}
              <span className="rounded-full border-2 border-transparent px-4 py-1.5 group-hover:bg-soft group-aria-[current]:border-action group-aria-[current]:bg-mint lg:hidden forced-colors:border-[Canvas] forced-colors:group-aria-[current]:border-[Highlight]">
                <Icon
                  aria-hidden
                  className="size-[min(1.375rem,30px)] stroke-[1.75] group-aria-[current]:stroke-[2.5]"
                />
              </span>
              {/* On a narrow phone the outer ones would stick out of the window. */}
              <span
                className={`max-sm:in-[li:first-child]:left-1 max-sm:in-[li:last-child]:right-1 max-lg:invisible max-lg:absolute max-lg:bottom-full max-lg:rounded-full max-lg:bg-night max-lg:px-2.5 max-lg:py-1 max-lg:text-[min(0.8125rem,20px)] max-lg:font-semibold max-lg:text-paper forced-colors:max-lg:border ${quiet ? "" : "max-lg:group-hover:visible max-lg:group-focus-visible:visible"}`}
              >
                {label}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
