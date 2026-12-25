import type { LucideIcon } from "lucide-react";
import { ICON_CLASS, TILE_CLASS } from "../transactions/transactions.styles";

export function PageTitle({
  inMenu = true,
  children,
}: {
  /** The menu names the page on a phone, so there the title is only spoken. */
  inMenu?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className={inMenu ? "h-5 sm:h-auto sm:pt-6 sm:pb-5" : "pt-6 pb-5"}>
      <h1
        className={`text-[2rem] leading-10 wrap-anywhere font-extrabold tracking-tight ${inMenu ? "max-sm:sr-only" : ""}`}
      >
        {children}
      </h1>
    </div>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  children,
}: {
  icon: LucideIcon;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className={TILE_CLASS}>
      <span aria-hidden="true" className={ICON_CLASS}>
        <Icon size={20} />
      </span>
      <h2 className="mt-4 text-xl font-bold tracking-tight">{title}</h2>
      <p className="mt-2 max-w-prose leading-7 text-muted">{children}</p>
    </section>
  );
}
