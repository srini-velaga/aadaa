"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  ArrowLeftRight,
  ChartLine,
  House,
  Landmark,
  Settings,
} from "lucide-react";

const ROUTES = [
  { href: "/overview", label: "Overview", icon: House },
  { href: "/accounts", label: "Accounts", icon: Landmark },
  { href: "/transactions", label: "Transactions", icon: ArrowLeftRight },
  { href: "/investments", label: "Investments", icon: ChartLine },
  { href: "/settings", label: "Settings", icon: Settings },
];

/** "page" for the route itself, "true" for the section holding a nested route. */
function currentState(pathname: string, href: string) {
  if (pathname === href) return "page";
  return pathname.startsWith(`${href}/`) ? "true" : undefined;
}

export function MainNav() {
  const pathname = usePathname();
  return (
    // One menu for both sizes: a bar that stays at the bottom of a small window, and a
    // pill in the header of a wide one. globals.css places it.
    <nav
      aria-label="Main"
      className="main-menu w-full border-t border-ink/10 bg-white lg:w-auto lg:rounded-[1.75rem] lg:border-0 lg:p-1"
    >
      <ul className="mx-auto flex max-w-xl lg:max-w-none lg:flex-wrap lg:justify-center lg:gap-1">
        {ROUTES.map(({ href, label, icon: Icon }) => (
          // Longer names get more room, so that all five fit in any font.
          <li key={href} className="min-w-11 flex-auto lg:flex-none">
            {/* The label stops growing where five of them would no longer fit. */}
            <Link
              href={href}
              aria-current={currentState(pathname, href)}
              className="flex h-[min(4rem,72px)] flex-col items-center justify-center gap-1 border-t-3 border-transparent text-[min(0.6875rem,3.2vw)] text-muted hover:bg-soft focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ink aria-[current]:border-ink aria-[current]:font-semibold aria-[current]:text-ink sm:text-[min(0.75rem,16px)] lg:h-auto lg:min-h-11 lg:rounded-full lg:border-2 lg:px-4 lg:text-[0.9375rem] lg:font-medium lg:aria-[current]:bg-ink lg:aria-[current]:text-white lg:focus-visible:outline-offset-2 forced-colors:border-[Canvas] forced-colors:aria-[current]:border-[Highlight]"
            >
              <Icon size={20} aria-hidden className="lg:hidden" />
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
