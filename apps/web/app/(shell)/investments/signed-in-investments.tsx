"use client";

import {
  InvestmentAccounts,
  LoadingInvestments,
} from "../../components/investments/accounts";
import type { Session } from "../../session/session";
import { useFirstLoad } from "../../session/use-first-load";
import { investment } from "../accounts/handover";
import { privateSource } from "./private";

function load(session: Session) {
  const source = privateSource(session);
  return {
    source,
    accounts: source.loadInvestments(),
    wanted: investment.take(session),
  };
}

export default function SignedInInvestments({ session }: { session: Session }) {
  const investments = useFirstLoad(session, load);
  return investments ? (
    <InvestmentAccounts {...investments} signedIn />
  ) : (
    <LoadingInvestments announce={false} />
  );
}
