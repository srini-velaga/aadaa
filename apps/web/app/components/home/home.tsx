import Link from "next/link";
import { Wordmark } from "../wordmark";
import { CASE_STUDY, REPOSITORY } from "../links";
import { Excerpts } from "./excerpts";
import { HomeLandscape } from "./landscape";

export const homeIntroduction =
  "See what you own, where your money goes and what’s coming up.";

const footerLink =
  "inline-flex min-h-11 items-center text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";

/** Null leaves out every link to that place. */
interface Places {
  signIn: string | null;
  /** What goes before a demo page's path. Empty on the demo itself. */
  demo: string | null;
}

function Header({ signIn }: Places) {
  return (
    <header className="bg-mint">
      <div className="wrap flex flex-wrap items-center justify-between gap-3 py-5">
        <Wordmark />
        {signIn && (
          <nav aria-label="Main" className="flex flex-wrap items-center gap-1">
            <p id="invitation" className="text-sm">
              By invitation
            </p>
            <Link
              href={signIn}
              prefetch={false}
              aria-describedby="invitation"
              className="inline-flex min-h-11 items-center rounded-full px-4 font-semibold hover:bg-white max-sm:-mr-2 sm:-mr-4 focus-visible:outline-2 focus-visible:outline-ink"
            >
              Sign in
            </Link>
          </nav>
        )}
      </div>
    </header>
  );
}

function Opening({ signIn, demo }: Places) {
  // Without a demo, signing in is all that is left to do here.
  const [label, href, note] =
    demo !== null
      ? ["Try the demo", demo + "/overview", "Made-up data · No sign-in needed"]
      : ["Sign in", signIn, "Accounts are by invitation"];
  return (
    <div className="isolate overflow-hidden bg-mint">
      <div className="wrap pt-[clamp(1.5rem,6vw,5.25rem)]">
        <h1 className="max-w-[13ch] text-[clamp(2.75rem,7vw,5.5rem)] leading-none font-extrabold tracking-[-0.035em] text-balance">
          Your money, in one clear view.
        </h1>
        <p className="mt-6 max-w-[31em] text-[clamp(1.0625rem,1.6vw,1.25rem)] leading-normal">
          {homeIntroduction}
        </p>
        {href && (
          <div className="mt-7 flex flex-wrap items-center gap-x-5 gap-y-3">
            <Link
              href={href}
              prefetch={false}
              className="inline-flex min-h-13 w-full items-center justify-center rounded-full bg-ink px-7 text-lg font-bold text-white transition-colors hover:bg-action focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink sm:w-auto"
            >
              {label}
            </Link>
            <p>{note}</p>
          </div>
        )}
      </div>
      <HomeLandscape />
    </div>
  );
}

function Demo({ demo }: { demo: string }) {
  return (
    <section
      aria-labelledby="demo"
      className="bg-night pt-[clamp(1.5rem,4vw,3rem)] pb-[clamp(3rem,6vw,5rem)] text-paper"
    >
      <div className="wrap">
        <h2
          id="demo"
          className="text-[clamp(1.75rem,3.4vw,2.75rem)] leading-tight font-extrabold tracking-tight text-balance"
        >
          What can you see?
        </h2>
        <Excerpts demo={demo} />
      </div>
    </section>
  );
}

export function Home(places: Places) {
  return (
    <>
      <Header {...places} />
      <main>
        <Opening {...places} />
        {places.demo !== null && <Demo demo={places.demo} />}
      </main>
      <footer className="wrap flex flex-wrap items-center justify-between gap-x-8 gap-y-3 pt-8 pb-10">
        <div>
          <p className="font-semibold">
            View-only · aadaa can’t move your money
          </p>
          <p className="mt-1 text-sm text-muted">
            For US accounts, by invitation while it is being tested
          </p>
        </div>
        <ul className="flex flex-wrap gap-x-6">
          <li>
            <Link href="/privacy" prefetch={false} className={footerLink}>
              Privacy policy
            </Link>
          </li>
          <li>
            <a href={CASE_STUDY} className={footerLink}>
              How it was built
            </a>
          </li>
          <li>
            <a href={REPOSITORY} className={footerLink}>
              Code on GitHub
            </a>
          </li>
        </ul>
      </footer>
    </>
  );
}
