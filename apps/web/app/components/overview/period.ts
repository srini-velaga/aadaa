import type { components } from "@finance/api-client";
import { transactionUrl } from "../../(shell)/transactions/filters";
import { EMPTY_TRANSACTION_FILTERS } from "../transactions/transactions.filters";
import { formatTransactionDate as date } from "../transactions/transactions.format";

type Months = components["schemas"]["CashFlow"]["months"];

/** The range of one month, for the API. */
export function monthRange(period: string) {
  const end = new Date(period + "-01");
  end.setUTCMonth(end.getUTCMonth() + 1);
  return { start: period, end: end.toISOString().slice(0, 7) };
}

/** Cash flow always returns a contiguous range, including unknown months. */
function range(months: Months) {
  const last = new Date(months[months.length - 1].period + "-01");
  last.setUTCMonth(last.getUTCMonth() + 1, 0);
  return {
    dateFrom: months[0].period + "-01",
    dateTo: last.toISOString().slice(0, 10),
  };
}

export function coveredDates(months: Months): string {
  const { dateFrom, dateTo } = range(months);
  return `${date(dateFrom)} to ${date(dateTo)}`;
}

/** Only for the demo, because browsers and servers record addresses. */
export function transactionsLink(months: Months, categoryId = ""): string {
  return transactionUrl({
    ...EMPTY_TRANSACTION_FILTERS,
    ...range(months),
    categoryId,
  });
}
