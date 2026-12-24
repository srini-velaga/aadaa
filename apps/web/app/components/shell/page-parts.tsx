import type { LucideIcon } from "lucide-react";

export function PageTitle({ children }: { children: React.ReactNode }) {
  return (
    <h1 className="my-9 text-4xl wrap-anywhere font-semibold tracking-tight sm:my-12 sm:text-5xl">
      {children}
    </h1>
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
