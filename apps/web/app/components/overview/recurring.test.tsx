import { renderToStaticMarkup as render } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { recurring } from "../../preview/looking-ahead/fixtures";
import { own } from "../../preview/cash-flow/fixtures";
import { CategoryList } from "../category-list";
import { paymentLink } from "./payments";
import { demoChoice, PaymentList } from "./recurring";

function list(name = "normal", selected?: string) {
  return render(
    <PaymentList
      initial={recurring(name)}
      selected={selected}
      source={{ load: async () => null }}
    />,
  );
}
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

it("uses a fallback for missing merchants", () => {
  const data = recurring();
  data.payments[0].name = "";
  expect(
    render(<PaymentList initial={data} source={{ load: async () => null }} />),
  ).toContain("Unknown merchant");
});
it("uses the owner's category icon", () => {
  const data = recurring();
  data.payments[0].category = own.id;
  const html = render(
    <CategoryList value={[own]}>
      <PaymentList initial={data} source={{ load: async () => null }} />
    </CategoryList>,
  );
  expect(html.split(">" + own.label[0].toUpperCase() + "<")).toHaveLength(2);
});
