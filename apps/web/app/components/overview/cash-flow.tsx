"use client";

import type { components } from "@finance/api-client";
import Link from "next/link";
import { useMemo, type ReactNode } from "react";
import { CashFlowChart } from "../charts";
import { amountDirection } from "../transactions/transactions.format";
import { Coverage, type AccountNames } from "./coverage";
import { money } from "./format";
import {
  coveredPeriod,
  linkTo,
  unfinishedMonth,
  type OpenTransactions,
} from "./period";
import { BigAmount, linkClass, Tile } from "./tile";

export function CashFlow({
  expand,
  sharedCoverage = false,
  report,
  accounts,
  onOpen,
}: {
  report: components["schemas"]["CashFlow"];
  expand?: ReactNode;
  sharedCoverage?: boolean;
  accounts: AccountNames;
  onOpen?: OpenTransactions;
}) {
  const { total, months, currency } = report;
  const unfinished = unfinishedMonth(report);
  const monthly = useMemo(
    () => ({ currency, months, unfinished }),
    [currency, months, unfinished],
  );
  if (report.coverage.total === 0) return null;
  const income = (
    <Link
      {...linkTo(months, onOpen, "income")}
      className={
        linkClass + " -my-3 inline-flex min-h-11 min-w-11 items-center"
      }
    >
      {money(total.income)}
    </Link>
  );
  const direction = total.net === null ? null : amountDirection(total.net);
  return (
    <Tile name="Cash flow" note={coveredPeriod(report)} ink action={expand}>
      <p className="mt-4">
        <BigAmount amount={total.net} className="text-4xl sm:text-5xl" />
      </p>
      <p className="mt-2 text-muted">
        {direction === "in" && <>kept from {income} of income</>}
        {direction === "none" && <>left from {income} of income</>}
        {direction === "out" && <>More was spent than the {income} of income</>}
        {direction === null && <>Income {income}</>}
      </p>
      {months.some(({ net }) => net !== null) ? (
        <CashFlowChart
          className="lg:flex lg:flex-1 lg:flex-col"
          state="ready"
          data={monthly}
        />
      ) : (
        <CashFlowChart
          state="empty"
          message="No income or spending is known for these months yet. They appear here once an account has posted transactions in USD."
        />
      )}
      {!sharedCoverage && (
        <div className="mt-auto">
          <Coverage report={report} accounts={accounts} />
        </div>
      )}
    </Tile>
  );
}
