import {
  useEffect,
  useRef,
  useState,
  useTransition,
  type ReactNode,
} from "react";
import { CashFlow } from "../../components/overview/cash-flow";
import type { AccountNames } from "../../components/overview/coverage";
import {
  firstMonth,
  YEAR,
  type Period,
} from "../../components/overview/period";
import { PeriodChoice } from "../../components/overview/period-choice";
import type {
  OverviewRequests,
  OverviewSource,
} from "../../components/overview/reports";
import { Spending } from "../../components/overview/spending";
import { Section, useRequest } from "../../components/report";

/** Rolling totals end at the latest transaction, independently of the calendar picker. */
export function PeriodTotals({
  source,
  flow,
  accounts,
  expand,
  version,
}: {
  source: OverviewSource;
  flow: OverviewRequests["flow"];
  accounts: AccountNames;
  expand: ReactNode;
  /** A new one reads the totals again. */
  version: number;
}) {
  const [period, setPeriod] = useState<Period>(YEAR);
  const [changing, start] = useTransition();
  async function load(next: Period) {
    // Something may have been imported since the page opened.
    if (next === YEAR) return source.loadCashFlow();
    const initial = (await flow) ?? (await source.loadCashFlow());
    if (!initial) return initial;
    const month = initial.months.at(-1)?.period;
    if (!month) return initial;
    const report = await source.loadCashFlow({
      start: firstMonth(next, month),
    });
    const latest = report?.months.at(-1)?.period;
    return latest && latest !== month
      ? source.loadCashFlow({ start: firstMonth(next, latest) })
      : report;
  }
  const request = useRequest(flow, () => load(period));
  const read = useRef(version);
  useEffect(() => {
    if (read.current === version) return;
    read.current = version;
    request.refresh(false);
  }, [version, request]);
  return (
    <div className="grid gap-4">
      <PeriodChoice
        inline
        period={period}
        changing={changing}
        message={changing ? "Loading the " + period.words + "…" : ""}
        onChoose={(next) => {
          setPeriod(next);
          start(() => request.change(() => load(next)));
        }}
      />
      <Section {...request} name="Period totals">
        {(report) =>
          report.coverage.total === 0 ? (
            <p>Add an account to see totals.</p>
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,10fr)_minmax(0,7fr)]">
              <Spending
                report={report}
                accounts={accounts}
                onOpen={source.openTransactions}
              />
              <CashFlow
                report={report}
                accounts={accounts}
                onOpen={source.openTransactions}
                expand={expand}
                sharedCoverage
              />
            </div>
          )
        }
      </Section>
    </div>
  );
}
