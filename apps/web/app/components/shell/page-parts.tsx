import type { LucideIcon } from "lucide-react";

export function PageTitle({ children }: { children: React.ReactNode }) {
  return (
    <h1 className="my-9 text-4xl wrap-anywhere font-medium tracking-tight sm:my-12 sm:text-5xl">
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
    <section className="rounded-3xl border border-black/10 bg-[#e7eee3] p-6 sm:p-10">
      <span className="inline-flex rounded-full bg-white/80 p-3">
        <Icon size={22} aria-hidden />
      </span>
      <h2 className="mt-5 text-xl font-medium tracking-tight">{title}</h2>
      <p className="mt-2 max-w-prose leading-7 text-[#38544b]">{children}</p>
    </section>
  );
}
