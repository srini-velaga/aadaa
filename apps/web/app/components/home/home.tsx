import Link from "next/link";
import { Wordmark } from "../wordmark";
import { CASE_STUDY, REPOSITORY } from "../links";
import { Excerpts } from "./excerpts";
import { HomeLandscape } from "./landscape";

export const homeIntroduction =
  "See your net worth, understand your spending and explore your investments in one place.";

const pill =
  "inline-flex min-h-13 items-center justify-center rounded-full px-7 text-lg font-bold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2";
const heading =
  "text-[clamp(2.125rem,4.4vw,3.375rem)] leading-[1.05] font-extrabold tracking-tight text-balance";
const footerLink =
  "inline-flex min-h-11 items-center text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";

/** Null leaves out every link to that place. */
interface Places {
  signIn: string | null;
  /** What goes before a demo page's path. Empty on the demo itself. */
  demo: string | null;
}

function Header({ signIn, demo }: Places) {
  return (
    <header className="bg-mint">
      <div className="wrap flex flex-wrap items-center justify-between gap-3 py-5">
        <Wordmark />
        <nav aria-label="Main" className="flex flex-wrap items-center gap-1">
          {signIn && (
            <Link
              href={signIn}
              prefetch={false}
              className="inline-flex min-h-11 items-center rounded-full px-4 font-medium hover:bg-white focus-visible:outline-2 focus-visible:outline-ink"
            >
              Sign in
            </Link>
          )}
          {demo !== null && (
            <Link
              href={demo + "/overview"}
              prefetch={false}
              className="inline-flex min-h-11 items-center rounded-full bg-ink px-5 font-semibold text-white hover:bg-action focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
            >
              Try the demo
            </Link>
          )}
        </nav>
      </div>
    </header>
  );
}

function Opening({ signIn, demo }: Places) {
  return (
    <div className="isolate overflow-hidden bg-mint">
      <div className="wrap pt-[clamp(2rem,6vw,5.25rem)]">
        <h1 className="max-w-[13ch] text-[clamp(2.75rem,7vw,5.5rem)] leading-none font-extrabold tracking-[-0.035em] text-balance">
          Your money, in one clear view
        </h1>
        <p className="mt-6 max-w-[31em] text-[clamp(1.0625rem,1.6vw,1.25rem)] leading-normal">
          {homeIntroduction} aadaa only looks. It can’t move your money.
        </p>
        <div className="mt-7 flex flex-wrap items-center gap-x-5 gap-y-3">
          {demo !== null ? (
            <>
              <Link
                href={demo + "/overview"}
                prefetch={false}
                className={`${pill} w-full bg-ink text-white hover:bg-action focus-visible:outline-ink sm:w-auto`}
              >
                Try the demo
              </Link>
              <p>Made-up data. No sign-in needed.</p>
            </>
          ) : (
            signIn && (
              <Link
                href={signIn}
                prefetch={false}
                className={`${pill} w-full bg-ink text-white hover:bg-action focus-visible:outline-ink sm:w-auto`}
              >
                Sign in
              </Link>
            )
          )}
        </div>
      </div>
      <HomeLandscape />
    </div>
  );
}

function Demo({ demo }: { demo: string }) {
  return (
    <section
      aria-labelledby="demo"
      className="bg-ink pt-[clamp(2.5rem,5vw,4rem)] pb-[clamp(4rem,8vw,6.5rem)] text-white"
    >
      <div className="wrap">
        <div className="flex flex-wrap items-end justify-between gap-6">
          <div>
            <h2 id="demo" className={heading}>
              Take a look around
            </h2>
            <p className="mt-3.5 max-w-[34em] text-lg leading-normal">
              The demo is the real app, filled with a year of made-up money.
              Pick a page and start there.
            </p>
          </div>
          <Link
            href={demo + "/overview"}
            prefetch={false}
            className={`${pill} bg-mint text-ink hover:bg-white focus-visible:outline-white`}
          >
            Open the demo
          </Link>
        </div>
        <Excerpts demo={demo} />
      </div>
    </section>
  );
}

function Accounts({ signIn, demo }: Places) {
  return (
    <section
      aria-labelledby="accounts"
      className="bg-peach py-[clamp(3.5rem,7vw,6rem)]"
    >
      <div className="wrap flex flex-wrap items-center justify-between gap-8">
        <div>
          <h2 id="accounts" className={heading}>
            Ready for your own?
          </h2>
          <p className="mt-3.5 max-w-[32em] text-lg leading-normal">
            Accounts are by invitation while aadaa is being tested.
            {signIn &&
              " If you have one, sign in with your email and your authenticator app."}
          </p>
        </div>
        <div className="flex flex-wrap gap-3">
          {signIn && (
            <Link
              href={signIn}
              prefetch={false}
              className={`${pill} bg-ink text-white hover:bg-action focus-visible:outline-ink`}
            >
              Sign in
            </Link>
          )}
          {demo !== null && (
            <Link
              href={demo + "/overview"}
              prefetch={false}
              className={`${pill} border border-ink hover:bg-white focus-visible:outline-ink`}
            >
              Try the demo
            </Link>
          )}
        </div>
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
        <Accounts {...places} />
      </main>
      <footer className="wrap flex flex-wrap items-center gap-x-8 gap-y-4 pt-9 pb-11">
        <Wordmark />
        <p className="flex-1 basis-64 text-muted">
          A view-only money app for US accounts
        </p>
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
