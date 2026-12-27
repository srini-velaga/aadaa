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
  WalletCards,
  Zap,
  type LucideIcon,
} from "lucide-react";
import type { TransactionCategoryOption } from "./transactions/transactions.types";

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
  unlinked_cards: WalletCards,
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

// Whole class names, because Tailwind only finds those.
export const fills: Record<CategoryColor, string> = {
  housing: "bg-housing",
  transport: "bg-transport",
  groceries: "bg-groceries",
  utilities: "bg-utilities",
  dining: "bg-dining",
  other: "bg-other",
};

/** A category keeps its color wherever it appears, whatever its rank. */
export function categoryColor(category: string | null): CategoryColor {
  return category !== null && Object.hasOwn(tiles, category)
    ? (category as CategoryColor)
    : "other";
}

/** The first letter or emoji, which can be several characters long. */
function firstLetter(name: string) {
  const [first] = new Intl.Segmenter("en-US").segment(name);
  return first?.segment.toUpperCase();
}

/**
 * Always beside the category's name or a merchant, so it is hidden. An own category has
 * no icon that anyone chose, so it shows its first letter.
 */
export function CategoryIcon({
  category,
  categories = [],
}: {
  category: string | null;
  /** To find the name of an own one. */
  categories?: readonly TransactionCategoryOption[];
}) {
  const own = categories.find(({ id, own }) => own && id === category);
  const Icon =
    category !== null && Object.hasOwn(icons, category)
      ? icons[category as Category]
      : CircleQuestionMark;
  return (
    <span
      aria-hidden="true"
      className={`grid size-10 shrink-0 place-items-center rounded-xl ${tiles[categoryColor(category)]}`}
    >
      {own ? (
        <span className="text-lg font-semibold">{firstLetter(own.label)}</span>
      ) : (
        <Icon size={20} />
      )}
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
