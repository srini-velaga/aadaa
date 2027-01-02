import type { ReactNode } from "react";
import { CONTACT, PLAID_PORTAL, POLICIES } from "../components/links";
import { TILE_CLASS } from "../components/transactions/transactions.styles";

/** The day of the last change to the text below. */
const UPDATED = "2027-01-02";

const LIST_CLASS = "list-disc space-y-2 pl-5";
const LINK_CLASS =
  "font-medium text-ink underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";

/** A link that stands alone gets a full target, without moving the text around it. */
function Out({
  to,
  alone = false,
  children,
}: {
  to: string;
  alone?: boolean;
  children: ReactNode;
}) {
  return (
    <a
      href={to}
      className={`${LINK_CLASS} ${alone ? "-my-2 inline-flex min-h-11 items-center" : ""}`}
    >
      {children}
    </a>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-10">
      <h3 className="text-xl font-bold tracking-tight text-ink">{title}</h3>
      <div className="mt-3 space-y-4">{children}</div>
    </section>
  );
}

/** Rows of a name and what there is to say about it. On a phone they stack. */
function Rows({
  rows,
}: {
  rows: [name: ReactNode, ...details: ReactNode[]][];
}) {
  return (
    <dl className="divide-y divide-page border-y border-page">
      {rows.map(([name, ...details], index) => (
        <div
          key={index}
          className="gap-x-6 py-3 sm:grid sm:grid-cols-[11rem_1fr]"
        >
          <dt className="font-semibold text-ink">{name}</dt>
          <dd className="space-y-1">
            {details.map((detail, place) => (
              <p key={place}>{detail}</p>
            ))}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * What aadaa stores, why, for how long and who else handles it. It is a promise, so it
 * describes what the code does and what is about to start, never less. The activity log
 * (RKI-149), page openings (RKI-141) and totals for costs (RKI-143) must not run on the
 * private site before this text is live there. A change that stores more, keeps it longer
 * or sends it to another company changes this text and UPDATED too, and people with an
 * account hear about it first. See docs/adr/0022-export-and-deletion.md.
 */
export function Policy() {
  return (
    <article className={`${TILE_CLASS} leading-7 text-muted sm:p-10`}>
      <h2 className="text-3xl font-extrabold tracking-tight text-ink sm:text-4xl">
        Your privacy at aadaa
      </h2>
      <p className="mt-3 text-sm">
        Last updated:{" "}
        <time dateTime={UPDATED}>
          {new Date(UPDATED).toLocaleDateString("en-US", {
            dateStyle: "long",
            timeZone: "UTC",
          })}
        </time>
      </p>
      <p className="mt-6 text-lg text-ink">
        aadaa shows you your money and can’t move it. We don’t sell your data,
        use it for ads or train AI with it. You can download or delete it in
        Settings at any time.
      </p>

      <Section title="Who we are">
        <p>
          aadaa is run by one person, not a company. It is being tested, so
          accounts are by invitation. It is for people who are 18 or older and
          have accounts in the US.
        </p>
        <p>
          For any question or request about your data, write to{" "}
          <Out to={`mailto:${CONTACT}`}>{CONTACT}</Out>. We keep your messages
          in that mailbox until you ask us to delete them.
        </p>
      </Section>

      <Section title="What we store">
        <Rows
          rows={[
            [
              "Your sign-in",
              "Your email address, your authenticator apps, your passkeys (their public part, name and dates), and the time, internet address and browser of your sign-ins.",
              "From you and your browser.",
            ],
            [
              "Accounts",
              "Names, optional nicknames you give accounts, types, last digits, balances, credit limits, your notes, and for a credit card, which card it is and the bonus categories you add.",
              "From you or your bank.",
            ],
            [
              "Transactions",
              "Dates, amount, merchant and category, the changes you make, the categories and keywords you add, which alerts you have read, and what you watch, with its name and monthly target.",
              "From files you upload, or your bank.",
            ],
            [
              "Your plans",
              "The recurring bills and paydays you set up, with how often, when and how much, the payments and transfers you plan, your savings goals with their name, amount, date and progress, and your monthly plan.",
              "From you.",
            ],
            [
              "Investments",
              "The name, type, sector, quantity, price and value of each one, what you paid, your cash, and what you borrowed to invest.",
              "From your brokerage, if you agree to share them.",
            ],
            [
              "Bank connections",
              "The bank’s name, what you agreed to and when, when we last read your data, when the bank’s permission runs out, when our access ended, and a key that lets us read.",
              "From your bank, through Plaid.",
            ],
            [
              "Uploads",
              "The file’s name, and the file itself until you confirm or cancel.",
              "From you.",
            ],
            [
              "Activity records",
              "When you downloaded your data, disconnected a bank or asked us to delete everything, and when we tried to update a bank.",
              "From aadaa.",
            ],
            [
              "Activity log",
              "The changes you make, such as choosing a category, linking a bank or uploading a file, and when you sign in or a bank connection stops working. Each entry has the time and random IDs, and no amounts, names or search words.",
              "From you, your bank and aadaa.",
            ],
            [
              "Pages you open",
              "The name of the page, such as Transactions, and the time. Nothing about your device or what you searched for. We record this for everyone who is signed in.",
              "From aadaa.",
            ],
          ]}
        />
        <p>
          We store a few details that aadaa doesn’t show yet, such as credit
          limits and what you paid for an investment.
        </p>
        <p>
          We never receive your bank password, and Plaid doesn’t send us full
          account numbers. Of what is in a file you upload, we keep only the
          date, amount and merchant of the transactions you confirm.
        </p>
      </Section>

      <Section title="What we use it for">
        <ul className={LIST_CLASS}>
          <li>
            To show you your accounts, spending and investments, and keep them
            up to date
          </li>
          <li>To sign you in and protect your account</li>
          <li>To find and fix problems</li>
          <li>To see which pages people use, so that we can improve aadaa</li>
          <li>To work out what it costs to run aadaa</li>
          <li>To answer you when you write to us</li>
        </ul>
        <p>
          The person who runs aadaa can technically open the database. They look
          at your data only to fix a problem, to answer a request from you, to
          protect aadaa, or if the law requires it.
        </p>
      </Section>

      <Section title="If you connect a bank">
        <p>
          Connecting a bank is optional. You can type in accounts or upload
          files instead.
        </p>
        <p>
          aadaa uses Plaid to connect. You sign in with Plaid or your bank, and
          we never see your password. Plaid then sends us the accounts you
          choose, their balances and credit limits, and up to two years of
          transactions. It keeps sending new ones until you disconnect. We ask
          separately before we read your investments.
        </p>
        <p>
          We give Plaid a random ID for you, not your name or email address.
          Plaid is a separate company and collects data itself, such as your
          bank sign-in and details about your device.{" "}
          <Out to={POLICIES.plaid}>Plaid’s privacy policy</Out> explains what it
          does with that. At <Out to={PLAID_PORTAL}>my.plaid.com</Out> you can
          see and end connections, and ask Plaid to delete its copy.
        </p>
      </Section>

      <Section title="Who else handles your data">
        <p>
          These companies run parts of aadaa. Each one follows its own privacy
          policy, linked here.
        </p>
        <Rows
          rows={[
            [
              <Out key="link" alone to={POLICIES.supabase}>
                Supabase
              </Out>,
              "Our database and sign-in. It handles everything we store, and your internet address when you sign in.",
            ],
            [
              <Out key="link" alone to={POLICIES.google}>
                Google Cloud
              </Out>,
              "Our server, its logs and our backups. It handles your data as it passes through, backups that are encrypted before they are stored, and the key that locks your bank connections.",
            ],
            [
              <Out key="link" alone to={POLICIES.vercel}>
                Vercel
              </Out>,
              "Our website. It handles your data as it passes through, and your internet address.",
            ],
            [
              <Out key="link" alone to={POLICIES.gmail}>
                Google (Gmail)
              </Out>,
              "Sends our sign-in and security emails. It handles your email address and the emails.",
            ],
            [
              <Out key="link" alone to={POLICIES.cloudflare}>
                Cloudflare
              </Out>,
              "Checks that you are not a robot when you sign in. It handles your internet address and technical details of your browser, and also uses them to improve that check.",
            ],
            [
              <Out key="link" alone to={POLICIES.plaid}>
                Plaid
              </Out>,
              "Connects banks. It handles your data only if you connect a bank, as described above.",
            ],
          ]}
        />
        <p>Nobody else gets your data from us, unless the law requires it.</p>
      </Section>

      <Section title="How long we keep it">
        <Rows
          rows={[
            [
              "Your data",
              "Until you delete everything. That includes the history of a bank you disconnected, balances you corrected and uploads you undid.",
            ],
            [
              "A file you uploaded",
              "Until you confirm or cancel it, or usually for about a day.",
            ],
            [
              "The key to a bank",
              "Until our access has ended after you disconnect. That usually takes minutes, up to about a week if the bank doesn’t answer, and longer only if a fault on our side stops us.",
            ],
            ["Activity log", "1 year, or until you delete everything."],
            [
              "Pages you open",
              "90 days, or until you delete everything. After 90 days we keep only totals for each day and page, without your ID.",
            ],
            ["Nightly backups", "Up to 7 days."],
            [
              "Sign-in and server logs",
              "Up to 30 days. They can hold your email address, internet address and browser, the pages you opened, words you searched for, and random IDs. If a page breaks while you are signed in, they also hold which page it was, the kind of error and where in our code it happened, without anything that identifies you.",
            ],
            [
              "Emails we sent you",
              "In our Gmail account, until we delete them.",
            ],
            [
              "The record of a deletion",
              "We keep it. It holds a random ID and dates, and no name, email address, bank or amount.",
            ],
            [
              "Totals for our costs",
              "We keep them. When you delete everything, we add how many banks you had linked, how many shared investments and how often we updated them each month to one total for all deleted accounts. It has no ID, name, bank or amount.",
            ],
          ]}
        />
      </Section>

      <Section title="Your choices">
        <Rows
          rows={[
            [
              "Correct it",
              "You can change or remove account nicknames, rename the accounts you typed in and correct their balances, undo an upload, choose another category, or leave a transaction out of your totals. Only your bank can correct what it sends. You can also change or remove your plans at any time.",
            ],
            [
              "Download it",
              "Settings gives you one ZIP file of lists that open in a spreadsheet. It leaves out your sign-in details, the keys to your banks, uploads you have not confirmed and technical records.",
            ],
            [
              "Disconnect a bank",
              "Do this on Accounts. We stop reading at once and ask the bank to end our access. Your history stays.",
            ],
            [
              "Delete everything",
              "Do this in Settings. It can’t be undone. Your data and sign-in are usually gone within minutes, and ending access at a bank can take up to about a week. The list above says what stays longer.",
            ],
          ]}
        />
        <p>
          If a bank doesn’t confirm within about a week that our access has
          ended, we delete our key, so we can’t read your data any more. The
          bank may still list aadaa. You can remove it there or at{" "}
          <Out to={PLAID_PORTAL}>my.plaid.com</Out>.
        </p>
        <p>
          Your state’s law may give you more rights. To use them, or if you
          can’t sign in, write to us.
        </p>
      </Section>

      <Section title="How we protect it">
        <ul className={LIST_CLASS}>
          <li>
            Signing in takes a passkey, or a code from your email and one from
            your authenticator app. Your face and fingerprint never leave your
            device. Adding a passkey, downloading, disconnecting and deleting
            need a new code.
          </li>
          <li>
            Your data is encrypted on its way between your browser, our server
            and the database.
          </li>
          <li>
            The keys to your banks are locked with another key that is not in
            the database.
          </li>
          <li>Only the person who runs aadaa can open the backups.</li>
          <li>The server, the database and the backups are in the US.</li>
        </ul>
        <p>
          In case of a breach, we will let you know by email as soon as
          possible.
        </p>
      </Section>

      <Section title="Cookies and tracking">
        <p>
          aadaa sets no cookies and uses no analytics or ad trackers from other
          companies. We record ourselves which pages you open, as described
          above. A “Do Not Track” signal changes nothing. While you are signed
          in, your browser stores your sign-in. It is removed when you sign out.
          If you close the browser without signing out, your sign-in and email
          address stay on that computer until aadaa is opened there again. After
          30 minutes without use, aadaa asks you to sign in again. On a shared
          computer, always sign out. Your browser also remembers that you have
          answered our question about passkeys, so that we ask only once. If you
          choose a light or dark appearance in Settings, only your browser
          remembers it.
        </p>
        <p>
          Plaid’s own window loads only after you agree to connect a bank. What
          it collects falls under Plaid’s policy.
        </p>
      </Section>

      <Section title="The demo">
        <p>
          The demo shows made-up data and needs no sign-in. The only trace of a
          visit is in the server logs described above, and in your browser if
          you choose an appearance.
        </p>
      </Section>

      <Section title="Changes">
        <p>
          The date at the top shows the last change. Before we store more, keep
          it longer or share it with another company, we email everyone who has
          an account.
        </p>
      </Section>
    </article>
  );
}
