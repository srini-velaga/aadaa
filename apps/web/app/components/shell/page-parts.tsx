import type { LucideIcon } from "lucide-react";
import { ICON_CLASS, TILE_CLASS } from "../transactions/transactions.styles";

export function PageTitle({
  inMenu = true,
  beside,
  withButton = false,
  children,
}: {
  /** The menu marks the page on a phone, so there the title is only spoken. */
  inMenu?: boolean;
  /** On its line, and below it where there is no room. */
  beside?: React.ReactNode;
  /** Shares its line with a button of the page, so it is on a phone too. */
  withButton?: boolean;
  children: React.ReactNode;
}) {
  if (withButton)
    return (
      <div className="pt-3 pb-2 sm:pt-6 sm:pb-5">
        <h1 className="text-2xl leading-11 font-extrabold tracking-tight sm:text-[2rem] sm:leading-10">
          {children}
        </h1>
      </div>
    );
  return (
    <div
      className={`${inMenu ? "h-5 sm:h-auto sm:pt-6 sm:pb-5" : "pt-6 pb-5"} ${beside ? "flex flex-wrap items-center justify-between gap-x-4 gap-y-3" : ""}`}
    >
      <h1
        className={`text-[2rem] leading-10 wrap-anywhere font-extrabold tracking-tight ${inMenu ? "max-sm:sr-only" : ""} ${beside ? "max-sm:text-[1.625rem]" : ""}`}
      >
        {children}
      </h1>
      {beside}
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
