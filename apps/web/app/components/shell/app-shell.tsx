import { Layers, Monitor } from "lucide-react";
import { MainNav } from "./main-nav";

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <>
      <a
        href="#main-content"
        className="fixed top-3 left-3 z-20 -translate-y-20 rounded-full bg-[#163e34] px-4 py-2.5 text-sm font-medium text-white focus:translate-y-0 focus:outline-2 focus:outline-offset-2 focus:outline-[#163e34]"
      >
        Skip to main content
      </a>
      <div className="lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
        <header className="flex flex-wrap items-center justify-between gap-y-4 border-b border-black/10 pt-4 lg:sticky lg:top-0 lg:h-dvh lg:flex-col lg:flex-nowrap lg:items-stretch lg:justify-start lg:gap-y-8 lg:overflow-y-auto lg:border-r lg:border-b-0 lg:px-4 lg:py-7">
          <div className="flex items-center gap-2 pl-[5%] text-2xl font-semibold tracking-tight lg:pl-3">
            <Layers aria-hidden />
            Folio
          </div>
          <span className="mr-[5%] flex items-center gap-2 rounded-full bg-[#e6eee4] px-3 py-1.5 text-sm lg:order-last lg:mt-auto lg:mr-0 lg:self-start">
            <Monitor size={15} aria-hidden />
            Local preview
          </span>
          <MainNav />
        </header>
        <main id="main-content" tabIndex={-1} className="pb-6 outline-none">
          <div className="wrap">{children}</div>
        </main>
      </div>
    </>
  );
}
