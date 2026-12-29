import { renderToStaticMarkup as render } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { forecast, recurring } from "../../preview/looking-ahead/fixtures";
import { CategoryList } from "../category-list";
import { own } from "../../preview/cash-flow/fixtures";
import { explained } from "./expected-detail";
import { LookingAhead } from "./looking-ahead";
import { paymentLink, type Forecast } from "./payments";
import { demoChoice, PaymentList } from "./recurring";

function tile(data: Forecast) {
  return render(<LookingAhead {...data} show={vi.fn()} loadMonth={vi.fn()} />);
}
function list(name = "normal", selected?: string) {
  return render(
    <PaymentList
      initial={recurring(name)}
      selected={selected}
      source={{ load: async () => null }}
    />,
  );
}
it("shows whole estimates, the first three distinct payments and exact savings", () => {
  const data = forecast();
  data.recurring.upcoming.unshift(data.recurring.upcoming[0]);
  const html = tile(data);
  expect(html).toMatch(
    /Likely costs in January.*\$2,563<.*Recurring payments due.*\$1,620<.*Other spending · typical month.*\$943</,
  );
  expect(html).toMatch(
    /Coming up.*Rent,.*Jan 10.*Power company.*about \$87.13.*Phone/,
  );
  expect(html.match(/\?payment=/g)).toHaveLength(3);
  expect(html).toContain("All 4 payments due");
  expect(html).not.toContain("Netflix");
  expect(html).toMatch(
    /Saved in November.*\$416.53.*42%.*\$116.53 in cash.*\$300.00 to savings and investments/,
  );
});
// What an API without the months and the payments behind the parts answers.
function older(parts: { total: string; recurring: string; other: string }) {
  return parts as NonNullable<Forecast["ahead"]["expected"]>;
}
it("leaves nonpositive amounts out of the bar and says when nothing is due", () => {
  const data = forecast("none");
  data.ahead.saved = null;
  const html = tile(data);
  expect(html).not.toMatch(
    /All recurring|Coming up|>Recurring payments due<|payments due|Saved in|border-t/,
  );
  expect(html).toContain("No recurring payments forecast for January");
  expect(html.match(/flex-grow:/g)).toHaveLength(1);
  data.ahead.expected = older({
    total: "100",
    recurring: "115",
    other: "-15",
  });
  const negative = tile(data);
  expect(negative).toContain("-$15");
  expect(negative.match(/flex-grow:/g)).toHaveLength(1);
  data.ahead.expected = older({
    recurring: "0.25",
    total: "0.25",
    other: "0",
  });
  expect(tile(data)).not.toContain("Other spending");
});
it("keeps the summary and says so when the details are missing", () => {
  const data = forecast();
  data.ahead.expected = older({
    total: "2563.00",
    recurring: "1620.00",
    other: "943.00",
  });
  const html = tile(data);
  expect(html).toContain("Details aren’t available right now.");
  expect(html).toMatch(/\$2,563<.*Recurring payments due.*\$1,620</);
  expect(html).not.toMatch(/aria-haspopup="dialog" class="flex min-h-11/);
});
it("shows cents when whole dollars would not add up", () => {
  const data = forecast();
  data.ahead.expected = older({
    total: "3.00",
    recurring: "1.50",
    other: "1.50",
  });
  expect(tile(data)).toMatch(/\$3\.00<.*\$1\.50<.*\$1\.50</);
});
it("explains only parts that add up to the estimate", () => {
  const expected = forecast().ahead.expected!;
  expect(explained(expected)?.due).toHaveLength(4);
  expect(explained({ ...expected, recurring: "1.00" })).toBeNull();
  expect(explained({ ...expected, other: "944.00" })).toBeNull();
  // Halfway between two months can be half a cent, which is rounded.
  const months = expected.months.slice(0, 2).map((m, i) => ({
    ...m,
    middle: true,
    amount: i ? "10.00" : "10.01",
    categories: [{ category: null, amount: i ? "10.00" : "10.01" }],
  }));
  const half = {
    ...expected,
    due: [],
    recurring: "0",
    other: "10.01",
    total: "10.01",
  };
  expect(explained({ ...half, months })).not.toBeNull();
});
it("keeps the list reachable while the estimate waits", () => {
  const data = forecast("new");
  data.recurring = recurring();
  const html = tile(data);
  expect(html).toMatch(
    /All recurring.*Ready in February.*1 of 3 full months.*Coming up/,
  );
  expect(html.match(/flex-1 rounded-md bg-action/g)).toHaveLength(1);
  expect(html.match(/flex-1 rounded-md bg-page/g)).toHaveLength(2);
  data.ahead.ready_in = null;
  data.recurring = recurring("empty");
  expect(tile(data)).toContain("Not ready yet");
  expect(tile(data)).not.toMatch(/All recurring|Coming up/);
});
it.each([
  ["moved", "$700.00 to savings and investments", "$283.47 taken from cash"],
  ["back", "$500.00 in cash", "$83.47 back from savings and investments"],
])("labels both sides with only one bar for %s", (name, first, second) => {
  const html = tile(forecast(name)).split("Saved in")[1];
  expect(html).toContain(first);
  expect(html.indexOf(second)).toBeGreaterThan(html.indexOf(first));
  expect(html.match(/flex-grow:/g)).toHaveLength(1);
});
it.each([
  ["0", "416.53", "to savings and investments", "in cash"],
  ["416.53", "0.00", "in cash", "to savings"],
])("omits a zero piece (%s in cash)", (in_cash, moved, present, absent) => {
  const data = forecast("partial");
  Object.assign(data.ahead.saved!, { in_cash, moved, percent: "0.24" });
  const html = tile(data).split("Saved in November (partial)")[1];
  expect(html).toContain("under 1%");
  expect(html).toContain(present);
  expect(html).not.toContain(absent);
  expect(html.match(/flex-grow:/g)).toHaveLength(1);
  data.ahead.saved!.percent = null;
  expect(tile(data)).not.toContain("%");
});
it("has no breakdown for a shortfall or zero saved", () => {
  const data = forecast("overspent");
  expect(tile(data)).toMatch(/Overspent in November.*\$23.17/);
  expect(tile(data).split("Overspent")[1]).not.toMatch(/%|flex-grow|in cash/);
  Object.assign(data.ahead.saved!, { saved: "0", overspent: null });
  expect(tile(data)).toMatch(/Saved in November.*\$0.00/);
  expect(tile(data).split("Saved in")[1]).not.toMatch(/%|flex-grow|in cash/);
});
it("keeps private IDs out of links", () => {
  const send = vi.fn();
  const link = paymentLink("id", send);
  expect(link.href).toBe("/overview/recurring");
  link.onNavigate?.();
  expect(send).toHaveBeenCalledWith("id");
  expect(paymentLink("id").href).toBe("/overview/recurring?payment=id");
});
it("shows the totals and both rates, with stopped payments last and unpriced", () => {
  expect(list()).toMatch(
    /\$1,620<span.*\.12.*a month, \$19,441.44 a year.*Month.*Year.*Rent.*Next Jan 10.*\$17,400.00 a year.*about \$87.13/,
  );
  const html = list("stopped", "rent");
  expect(html).toMatch(
    /Netflix.*Rent.*Stopped, last paid Oct 12.*Past payments/,
  );
  expect(html).not.toContain("$17,400");
  expect(list("empty")).toContain("No recurring payments yet.");
  expect(list("empty")).not.toContain("$");
  expect(list("normal", "absent")).not.toContain("Past payments");
});
it("uses a fallback for missing merchants", () => {
  const data = forecast();
  data.recurring.payments[0].name = "";
  expect(tile(data)).toContain("Unknown merchant");
  expect(
    render(
      <PaymentList
        initial={data.recurring}
        source={{ load: async () => null }}
      />,
    ),
  ).toContain("Unknown merchant");
});
it.each([
  ["stream", "Next Jan 10", 8, "May"],
  ["paper", "Weekly, next Dec 17", 6, "Dec 10"],
  ["flowers", "Every two weeks, next Dec 24", 6, "Dec 10"],
  ["water", "Quarterly, next Mar 10", 4, "Jun ’25"],
  ["club", "Twice a year, next Jun 10", 4, "Jun ’25"],
  ["books", "Yearly, next Dec 10", 3, "2023"],
] as const)("labels the history of %s", (id, next, count, label) => {
  const html = list("rhythms", id);
  expect(html).toContain(next);
  expect(html.match(/aria-expanded="true"/g)).toHaveLength(1);
  const history = html.split('aria-label="Past payments"')[1].split("</ul>")[0];
  expect(history.match(/<li /g)).toHaveLength(count);
  expect(history).toContain(">" + label + "<");
  expect(history).not.toContain("-$");
  expect(history.match(/mb-1 flex/g)).toHaveLength(2);
});
it("names every bar, labeling changes and all varying prices", () => {
  const html = list("normal", "stream");
  expect(html).toMatch(/May 10, 2025: \$14.99.*Dec 10, 2025: \$17.99/);
  expect(list("normal", "power").match(/mb-1 flex/g)).toHaveLength(8);
  // On a phone, prices that all differ are whole dollars. One new price keeps its cents.
  expect(list("normal", "power")).toMatch(/hidden">\$87.13<.*hidden">87</);
  expect(html).toMatch(/hidden">\$17.99<.*hidden">17.99</);
  const data = recurring();
  data.payments[3].transactions[2].amount = "-10.00";
  const changed = render(
    <PaymentList
      initial={data}
      selected="stream"
      source={{ load: async () => null }}
    />,
  );
  expect(changed.match(/mb-1 flex/g)).toHaveLength(4);
  expect(changed).toContain("Oct 10, 2025: $10");
});
it("sums each rate separately in the demo, leaving out stopped and dropped payments", () => {
  const before = recurring("stopped");
  const after = demoChoice(before, { id: "stream", dropped: true });
  expect(after).toMatchObject({ a_month: "152.13", a_year: "1825.56" });
  expect(demoChoice(after, { id: "stream", dropped: false })).toEqual(before);
  expect(list("dropped")).toContain("Bring back 3");
});

it("uses the owner's category icon even before there are three full months", () => {
  const data = forecast("new");
  data.recurring = recurring();
  data.recurring.payments[0].category = own.id;
  const html = render(
    <CategoryList value={[own]}>
      <LookingAhead {...data} show={vi.fn()} loadMonth={vi.fn()} />
      <PaymentList
        initial={data.recurring}
        source={{ load: async () => null }}
      />
    </CategoryList>,
  );
  expect(html.split(">" + own.label[0].toUpperCase() + "<")).toHaveLength(3);
});
it("keeps dropped payments reachable without an upcoming payment", () => {
  const data = forecast("new");
  data.recurring = recurring();
  data.recurring.payments.forEach((p) => (p.dropped = true));
  data.recurring.upcoming = [];
  expect(tile(data)).toContain("All recurring");
  expect(tile(data)).not.toContain("Coming up");
});
