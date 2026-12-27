import type { components } from "@finance/api-client";
import {
  Banknote,
  Car,
  CircleQuestionMark,
  Clapperboard,
  CreditCard,
  HandCoins,
  HeartPulse,
  House,
  Landmark,
  Percent,
  Plane,
  Repeat,
  Send,
  Shapes,
  ShoppingBag,
  ShoppingBasket,
  Utensils,
  Wallet,
  Zap,
  type LucideIcon,
} from "lucide-react";

type Category = components["schemas"]["Category"];

// A category that the API adds has to get an icon here before this compiles.
const icons: Record<Category, LucideIcon> = {
  income: Banknote,
  transfer: Repeat,
  card_payment: CreditCard,
  received_from_people: HandCoins,
  housing: House,
  utilities: Zap,
  groceries: ShoppingBasket,
  dining: Utensils,
  transport: Car,
  shopping: ShoppingBag,
  health: HeartPulse,
  entertainment: Clapperboard,
  travel: Plane,
  fees: Percent,
  sent_to_people: Send,
  cash_and_checks: Wallet,
  loan_payments: Landmark,
  other: Shapes,
};

// Whole class names, because Tailwind only finds those.
const tiles = {
  housing: "bg-housing-tint text-housing-text",
  transport: "bg-transport-tint text-transport-text",
  groceries: "bg-groceries-tint text-groceries-text",
  utilities: "bg-utilities-tint text-utilities-text",
  dining: "bg-dining-tint text-dining-text",
  other: "bg-other-tint text-other-text",
};
export type CategoryColor = keyof typeof tiles;

/** A category keeps its color wherever it appears, whatever its rank. */
export function categoryColor(category: string | null): CategoryColor {
  return category !== null && Object.hasOwn(tiles, category)
    ? (category as CategoryColor)
    : "other";
}

/** Always beside the category's name or a merchant, so it is hidden. */
export function CategoryIcon({ category }: { category: string | null }) {
  const Icon =
    category !== null && Object.hasOwn(icons, category)
      ? icons[category as Category]
      : CircleQuestionMark;
  return (
    <span
      aria-hidden="true"
      className={`grid size-10 shrink-0 place-items-center rounded-xl ${tiles[categoryColor(category)]}`}
    >
      <Icon size={20} />
    </span>
  );
}

/** Beside the name of a category that is our own label, until the owner changes it. */
export function AutoMark() {
  return (
    <span className="inline-block rounded-full bg-mint px-2 text-xs leading-5 font-medium text-ink">
      Auto
    </span>
  );
}

/** Its name on its own color. */
export function CategoryChip({
  category,
  label,
}: {
  category: string | null;
  label: string;
}) {
  return (
    <span
      className={`inline-block rounded-full px-3 py-0.5 text-sm font-medium ${tiles[categoryColor(category)]}`}
    >
      {label}
    </span>
  );
}
