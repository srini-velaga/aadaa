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
  { href: "/", label: "Overview", icon: House },
  { href: "/accounts", label: "Accounts", icon: Landmark },
  { href: "/transactions", label: "Transactions", icon: ArrowLeftRight },
  { href: "/investments", label: "Investments", icon: ChartLine },
  { href: "/settings", label: "Settings", icon: Settings },
];

/** "page" for the route itself, "true" for the section holding a nested route. */
function currentState(pathname: string, href: string) {
  if (pathname === href) return "page";
  return href !== "/" && pathname.startsWith(`${href}/`) ? "true" : undefined;
}

export function MainNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Main" className="w-full">
      <ul className="grid grid-cols-[repeat(auto-fit,minmax(4rem,1fr))] lg:flex lg:flex-col lg:gap-1">
        {ROUTES.map(({ href, label, icon: Icon }) => (
          <li key={href}>
            <Link
              href={href}
              aria-current={currentState(pathname, href)}
              className="flex min-h-14 flex-col items-center justify-center gap-1 border-b-3 border-transparent text-[0.6875rem] text-[#38544b] hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[#163e34] aria-[current]:border-[#163e34] aria-[current]:text-[#163e34] sm:text-sm sm:aria-[current]:font-semibold lg:min-h-11 lg:flex-row lg:justify-start lg:gap-3 lg:rounded-r-lg lg:border-b-0 lg:border-l-3 lg:px-3 lg:aria-[current]:bg-[#e6eee4] forced-colors:border-[Canvas] forced-colors:aria-[current]:border-[Highlight]"
            >
              <Icon size={18} aria-hidden />
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
