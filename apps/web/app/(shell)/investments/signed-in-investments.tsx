"use client";

import { InvestmentAccounts } from "../../components/investments/accounts";
import { Loading } from "../../components/report";
import type { Session } from "../../session/session";
import { useFirstLoad } from "../../session/use-first-load";
import { privateSource } from "./private";

function load(session: Session) {
  const source = privateSource(session);
  return { source, accounts: source.loadInvestments() };
}

export default function SignedInInvestments({ session }: { session: Session }) {
  const investments = useFirstLoad(session, load);
  return investments ? (
    <InvestmentAccounts {...investments} signedIn />
  ) : (
    <Loading name="Investments" announce={false} />
  );
}
