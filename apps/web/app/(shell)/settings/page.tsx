import { Activity, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { PageTitle } from "../../components/shell";
import {
  ICON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";
import { Connection } from "../../connection";
import { signInConfig } from "../../session/config";
import { AppearanceChoice } from "./appearance-choice";
import { PrivateSettings } from "./private-settings";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Settings · aadaa",
  description: "Preferences for aadaa.",
};

export default function SettingsPage() {
  const config = signInConfig();
  return (
    <>
      <PageTitle inMenu={false}>Settings</PageTitle>
      <AppearanceChoice />
      {config && (
        <div className="mt-4">
          <PrivateSettings config={config} />
        </div>
      )}
      <section
        aria-labelledby="privacy-heading"
        className={`${TILE_CLASS} mt-4 wrap-anywhere`}
      >
        <span aria-hidden="true" className={ICON_CLASS}>
          <ShieldCheck size={20} />
        </span>
        <h2
          id="privacy-heading"
          className="mt-4 text-2xl font-bold tracking-tight"
        >
          Privacy
        </h2>
        <p className="mt-3 max-w-prose leading-7 text-muted">
          What we store, why, for how long and who else handles it.
        </p>
        <Link
          href="/privacy"
          prefetch={false}
          className="mt-2 inline-flex min-h-11 items-center font-medium text-ink underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          Read the privacy policy
        </Link>
      </section>
      <section
        aria-labelledby="connection-heading"
        className={`${TILE_CLASS} mt-4 wrap-anywhere`}
      >
        <span aria-hidden="true" className={ICON_CLASS}>
          <Activity size={20} />
        </span>
        <h2
          id="connection-heading"
          className="mt-4 text-2xl font-bold tracking-tight"
        >
          Connection
        </h2>
        <p className="mt-3 max-w-prose leading-7 text-muted">
          Check that the data service is responding.
        </p>
        <div className="mt-4">
          <Connection />
        </div>
      </section>
    </>
  );
}
