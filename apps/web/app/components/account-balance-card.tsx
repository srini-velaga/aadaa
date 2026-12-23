import { useId } from "react";
import {
  AlertCircle,
  Clock,
  CreditCard,
  Inbox,
  Landmark,
  PiggyBank,
  TrendingUp,
  Wallet,
} from "lucide-react";
import {
  ACCOUNT_TYPE_LABELS,
  formatMonetaryAmount,
  formatTimestamp,
  getDefaultBalanceLabel,
  normalizeAccountMask,
} from "./account-balance-card-format";
import type {
  AccountBalanceCardProps,
  AccountType,
  CardSurface,
} from "./account-balance-card.types";

const SURFACE_CLASSES: Record<CardSurface, string> = {
  sage: "bg-[#e7eee3] border-black/10",
  paper: "bg-white border-black/10",
};

const ICON_CHIP_CLASSES: Record<CardSurface, string> = {
  sage: "bg-white/80 border-black/5",
  paper: "bg-[#e6eee4] border-black/5",
};

const BADGE_CLASSES: Record<CardSurface, string> = {
  sage: "bg-white/80 border-black/10 text-[#163e34]",
  paper: "bg-[#e6eee4] border-black/5 text-[#163e34]",
};

function AccountTypeIcon({ accountType }: { accountType: AccountType }) {
  switch (accountType) {
    case "savings":
      return <PiggyBank size={18} aria-hidden="true" />;
    case "credit_card":
      return <CreditCard size={18} aria-hidden="true" />;
    case "investment":
      return <TrendingUp size={18} aria-hidden="true" />;
    case "cash":
      return <Wallet size={18} aria-hidden="true" />;
    case "loan":
    case "checking":
    default:
      return <Landmark size={18} aria-hidden="true" />;
  }
}

function AccountMeta({
  institutionName,
  accountMask,
}: {
  institutionName?: string;
  accountMask?: string | null;
}) {
  if (!institutionName && !accountMask) {
    return null;
  }

  return (
    <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-sm text-[#496359]">
      {institutionName ? (
        <span className="break-words">{institutionName}</span>
      ) : null}
      {institutionName && accountMask ? (
        <span aria-hidden="true" className="select-none">
          ·
        </span>
      ) : null}
      {accountMask ? (
        <span className="whitespace-nowrap">•••• {accountMask}</span>
      ) : null}
    </p>
  );
}

function joinClasses(...classes: Array<string | undefined | false>): string {
  return classes.filter(Boolean).join(" ");
}

/**
 * Reusable, prop-driven account balance card following the Folio visual design.
 * Intentionally independent of data fetching and API clients.
 */
export function AccountBalanceCard(props: AccountBalanceCardProps) {
  const headingId = useId();
  const surface: CardSurface = props.surface ?? "sage";
  const Heading = props.headingLevel ?? "h3";
  const locale = props.locale ?? "en-US";
  const timeZone = props.timeZone ?? "UTC";

  const cardShellClass = joinClasses(
    "flex h-full w-full min-w-0 flex-col rounded-3xl border p-5 text-[#163e34] sm:p-6",
    SURFACE_CLASSES[surface],
    props.className,
  );

  if (props.state === "loading") {
    const label = props.loadingLabel ?? "Loading account balance";
    return (
      <article
        role="status"
        aria-busy="true"
        aria-live="polite"
        aria-label={label}
        className={cardShellClass}
      >
        <span className="sr-only">{label}…</span>
        <div
          aria-hidden="true"
          className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between"
        >
          <div className="flex min-w-0 items-start gap-3">
            <div className="h-10 w-10 shrink-0 rounded-2xl bg-[#cfe0cc] motion-safe:animate-pulse" />
            <div className="min-w-0 flex-1 space-y-2 pt-0.5">
              <div className="h-5 w-40 max-w-full rounded-full bg-[#cfe0cc] motion-safe:animate-pulse" />
              <div className="h-3.5 w-28 max-w-full rounded-full bg-[#d8e6d5] motion-safe:animate-pulse" />
            </div>
          </div>
          <div className="h-6 w-20 shrink-0 rounded-full bg-[#d8e6d5] motion-safe:animate-pulse" />
        </div>

        <div aria-hidden="true" className="mt-6 space-y-2.5">
          <div className="h-3.5 w-24 rounded-full bg-[#d8e6d5] motion-safe:animate-pulse" />
          <div className="h-10 w-44 max-w-full rounded-xl bg-[#cfe0cc] motion-safe:animate-pulse" />
        </div>

        <div aria-hidden="true" className="mt-auto pt-5">
          <div className="border-t border-black/10 pt-4">
            <div className="h-3.5 w-48 max-w-full rounded-full bg-[#d8e6d5] motion-safe:animate-pulse" />
          </div>
        </div>
      </article>
    );
  }

  if (props.state === "empty") {
    const title = props.title ?? "No account connected";
    const description =
      props.description ??
      "Your account balance and last updated time will appear here once an account is available.";

    return (
      <article aria-labelledby={headingId} className={cardShellClass}>
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
          <div
            className={joinClasses(
              "flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border text-[#163e34]",
              ICON_CHIP_CLASSES[surface],
            )}
          >
            <Inbox size={18} aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <Heading
              id={headingId}
              className="font-serif text-2xl tracking-tight text-[#163e34] sm:text-3xl"
            >
              {title}
            </Heading>
            <p className="mt-2 max-w-md text-sm leading-6 text-[#38544b]">
              {description}
            </p>
          </div>
        </div>
      </article>
    );
  }

  if (props.state === "unavailable") {
    const title = props.accountName ?? "Account balance";
    const accountTypeLabel = props.accountType
      ? ACCOUNT_TYPE_LABELS[props.accountType]
      : null;
    const mask = normalizeAccountMask(props.accountMask);
    const reason =
      props.reason ??
      "We could not retrieve the latest balance for this account right now.";
    const lastUpdated = props.lastUpdatedAt
      ? formatTimestamp(props.lastUpdatedAt, locale, timeZone)
      : null;

    return (
      <article
        aria-labelledby={headingId}
        className={joinClasses(
          "flex h-full w-full min-w-0 flex-col rounded-3xl border border-[#d6a25e]/60 bg-[#faf7f0] p-5 text-[#163e34] sm:p-6",
          props.className,
        )}
      >
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="flex min-w-0 items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-[#d6a25e]/50 bg-[#fff1df] text-[#163e34]">
              <AlertCircle size={18} aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <Heading
                id={headingId}
                className="break-words text-lg font-semibold leading-snug tracking-tight text-[#163e34]"
              >
                {title}
              </Heading>
              <AccountMeta
                institutionName={props.institutionName}
                accountMask={mask}
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {accountTypeLabel ? (
              <span className="inline-flex shrink-0 items-center rounded-full border border-black/10 bg-white px-3 py-1 text-xs font-medium text-[#163e34]">
                {accountTypeLabel}
              </span>
            ) : null}
            <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-[#d6a25e]/70 bg-[#fff1df] px-3 py-1 text-xs font-medium text-[#163e34]">
              Unavailable
            </span>
          </div>
        </div>

        <div className="mt-5">
          <p className="font-serif text-2xl tracking-tight text-[#163e34] sm:text-3xl">
            Balance unavailable
          </p>
          <p
            role="status"
            className="mt-2 max-w-prose text-sm leading-6 text-[#38544b]"
          >
            {reason}
          </p>
        </div>

        <div className="mt-auto pt-5">
          <div className="flex flex-wrap items-center gap-2 border-t border-black/10 pt-4 text-xs text-[#496359] sm:text-sm">
            <Clock size={14} aria-hidden="true" className="shrink-0" />
            {lastUpdated ? (
              <span>
                Last updated{" "}
                <time dateTime={lastUpdated.dateTime}>{lastUpdated.label}</time>
              </span>
            ) : (
              <span>Last updated time unavailable</span>
            )}
          </div>
        </div>
      </article>
    );
  }

  // Populated state
  const accountTypeLabel = ACCOUNT_TYPE_LABELS[props.accountType];
  const mask = normalizeAccountMask(props.accountMask);
  const formattedBalance = formatMonetaryAmount(props.balance, locale);
  const normalizedCurrency = props.balance.currency.trim().toUpperCase();
  const normalizedAvailableCurrency = props.availableBalance?.currency
    .trim()
    .toUpperCase();
  const formattedAvailable =
    props.availableBalance && normalizedAvailableCurrency === normalizedCurrency
      ? formatMonetaryAmount(props.availableBalance, locale)
      : null;
  const balanceLabel =
    props.balanceLabel ??
    getDefaultBalanceLabel(props.accountType, props.balance.amount);
  const lastUpdated = formatTimestamp(props.lastUpdatedAt, locale, timeZone);
  const isStale = props.freshness === "stale";

  return (
    <article aria-labelledby={headingId} className={cardShellClass}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 items-start gap-3">
          <div
            className={joinClasses(
              "flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border text-[#163e34]",
              ICON_CHIP_CLASSES[surface],
            )}
          >
            <AccountTypeIcon accountType={props.accountType} />
          </div>
          <div className="min-w-0">
            <Heading
              id={headingId}
              className="break-words text-lg font-semibold leading-snug tracking-tight text-[#163e34]"
            >
              {props.accountName}
            </Heading>
            <AccountMeta
              institutionName={props.institutionName}
              accountMask={mask}
            />
          </div>
        </div>

        <span
          className={joinClasses(
            "inline-flex w-fit shrink-0 items-center rounded-full border px-3 py-1 text-xs font-medium",
            BADGE_CLASSES[surface],
          )}
        >
          {accountTypeLabel}
        </span>
      </div>

      <div className="mt-6">
        <p className="text-xs font-medium uppercase tracking-wide text-[#496359]">
          {balanceLabel}
        </p>

        {formattedBalance ? (
          <div className="mt-1.5 flex flex-wrap items-baseline gap-x-2 gap-y-1">
            <p className="break-words font-serif text-3xl leading-tight tracking-tight text-[#163e34] tabular-nums sm:text-4xl">
              {formattedBalance}
            </p>
            <span className="text-xs font-medium uppercase tracking-wide text-[#496359]">
              {normalizedCurrency}
            </span>
          </div>
        ) : (
          <p
            role="status"
            className="mt-1.5 font-serif text-2xl tracking-tight text-[#163e34] sm:text-3xl"
          >
            Balance unavailable
          </p>
        )}

        {formattedBalance && formattedAvailable ? (
          <p className="mt-1.5 text-sm text-[#38544b] tabular-nums">
            Available: {formattedAvailable}
          </p>
        ) : null}
      </div>

      <div className="mt-auto pt-5">
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-black/10 pt-4 text-xs text-[#496359] sm:text-sm">
          <div className="flex min-w-0 items-center gap-1.5">
            <Clock size={14} aria-hidden="true" className="shrink-0" />
            {lastUpdated ? (
              <span className="break-words">
                Updated{" "}
                <time dateTime={lastUpdated.dateTime}>{lastUpdated.label}</time>
              </span>
            ) : (
              <span>Last updated time unavailable</span>
            )}
          </div>

          {isStale || props.statusNote ? (
            <span
              className={joinClasses(
                "inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium text-[#163e34]",
                isStale
                  ? "border-[#d6a25e]/70 bg-[#fff1df]"
                  : BADGE_CLASSES[surface],
              )}
            >
              {isStale ? (
                <AlertCircle
                  size={12}
                  aria-hidden="true"
                  className="shrink-0"
                />
              ) : null}
              {props.statusNote ?? "Update delayed"}
            </span>
          ) : null}
        </div>
      </div>
    </article>
  );
}
