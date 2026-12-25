import type { components } from "@finance/api-client";
import {
  CreditCard,
  Landmark,
  PiggyBank,
  TrendingUp,
  Wallet,
  type LucideIcon,
} from "lucide-react";

type Kind = components["schemas"]["DemoAccount"]["kind"];

const icons: Partial<Record<Kind, LucideIcon>> = {
  savings: PiggyBank,
  credit_card: CreditCard,
  investment: TrendingUp,
  cash: Wallet,
};

/** Always beside the account's name, so it is hidden. */
export function AccountIcon({ kind }: { kind: Kind }) {
  const Icon = icons[kind] ?? Landmark;
  return (
    <span
      aria-hidden="true"
      className="grid size-10 shrink-0 place-items-center rounded-xl bg-other-tint text-other-text"
    >
      <Icon size={20} />
    </span>
  );
}
