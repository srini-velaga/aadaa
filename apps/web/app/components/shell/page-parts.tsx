import type { LucideIcon } from "lucide-react";

export function PageTitle({ children }: { children: React.ReactNode }) {
  return (
    // The menu names the page on a phone, so there the title is only spoken.
    <div className="h-5 sm:h-auto sm:pt-6 sm:pb-5">
      <h1 className="text-[2rem] leading-10 wrap-anywhere font-extrabold tracking-tight max-sm:sr-only">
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
    <section className="rounded-3xl border border-ink/10 bg-soft p-6 sm:p-10">
      <span className="inline-flex rounded-full bg-white p-3">
        <Icon size={22} aria-hidden />
      </span>
      <h2 className="mt-5 text-xl font-semibold tracking-tight">{title}</h2>
      <p className="mt-2 max-w-prose leading-7 text-muted">{children}</p>
    </section>
  );
}
