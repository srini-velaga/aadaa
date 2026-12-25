import {
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";

/** Buttons that a save really disables, so that nothing is sent twice. */
export const SAVE_BUTTON_CLASS = `${PRIMARY_BUTTON_CLASS} disabled:cursor-not-allowed disabled:bg-muted`;

const IDLE = "disabled:cursor-not-allowed disabled:border-dashed";

export const ACTION_BUTTON_CLASS = `${SECONDARY_BUTTON_CLASS} ${IDLE} disabled:text-ink/65`;

const WARNING =
  "inline-flex min-h-11 cursor-pointer items-center justify-center gap-1.5 rounded-full px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-warning";

export const ARCHIVE_BUTTON_CLASS = `${WARNING} ${IDLE} border border-warning bg-white text-warning hover:bg-caution disabled:text-ink/65`;

export const CONFIRM_ARCHIVE_CLASS = `${WARNING} bg-warning text-white hover:bg-ink disabled:cursor-not-allowed disabled:bg-muted`;

export const HINT_CLASS = "mt-1 text-sm leading-5 text-muted";

export const FIELD_ERROR_CLASS = "mt-1.5 text-sm font-medium text-error";

/** The panel that opens in an account. */
export const PANEL_CLASS = "mt-4 rounded-2xl bg-page p-4 sm:p-5";
