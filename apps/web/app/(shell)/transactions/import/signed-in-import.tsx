"use client";

import { FileUp } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { CsvImport } from "../../../components/csv-import/csv-import";
import { EarlierImports } from "../../../components/csv-import/earlier-imports";
import { Loading, Retry, useAnswer } from "../../../components/report";
import { EmptyState } from "../../../components/shell/page-parts";
import { readPrivate } from "../../../session/read";
import type { Session } from "../../../session/session";
import { useFirstLoad } from "../../../session/use-first-load";
import { importSource } from "./private";
import { accountToStartWith } from "../../../components/csv-import/start-with";

function load(session: Session) {
  const loadAccounts = () =>
    readPrivate(session, (api, options) => api.GET("/v1/accounts", options));
  return {
    source: importSource(session),
    loadAccounts,
    accounts: loadAccounts(),
  };
}

function Loaded({ source, loadAccounts, accounts }: ReturnType<typeof load>) {
  const [request, setRequest] = useState(accounts);
  const all = useAnswer(request);
  if (all === undefined) return <Loading name="Accounts" />;
  if (all === null)
    return <Retry name="Accounts" retry={() => setRequest(loadAccounts())} />;
  const open = all.filter(
    ({ source, archived_at }) => source === "manual" && archived_at === null,
  );
  if (!open.length)
    return (
      <div className="grid grid-cols-1 gap-4 wrap-anywhere">
        <EmptyState icon={FileUp} title="No account to import into">
          A file goes into an account that you keep by hand.{" "}
          <Link
            href="/overview#add-account"
            className="font-semibold text-ink underline"
          >
            Add an account
          </Link>
          , then come back. Accounts from a bank get their transactions from the
          bank.
        </EmptyState>
        {/* Those of an archived account can still be undone. */}
        <EarlierImports source={source} accounts={all} />
      </div>
    );
  return (
    <CsvImport
      accounts={open}
      allAccounts={all}
      initialAccount={accountToStartWith()}
      source={source}
    />
  );
}

export default function SignedInImport({ session }: { session: Session }) {
  const loaded = useFirstLoad(session, load);
  return loaded ? <Loaded {...loaded} /> : <Loading name="Accounts" />;
}
