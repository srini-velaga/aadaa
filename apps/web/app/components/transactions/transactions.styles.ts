const FOCUS =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";

export const INPUT_CLASS = `mt-1.5 block min-h-11 w-full min-w-0 rounded-xl border border-muted bg-white px-3.5 py-2.5 text-sm text-ink placeholder:text-muted ${FOCUS} disabled:cursor-not-allowed disabled:bg-soft aria-[invalid=true]:border-error aria-[invalid=true]:bg-danger`;

/** The filters above the list, in one row where there is room. */
export const PILL_CLASS = `min-h-11 min-w-0 rounded-full border px-4 text-sm font-medium text-ink placeholder:font-normal placeholder:text-muted ${FOCUS} disabled:cursor-not-allowed disabled:bg-soft aria-[invalid=true]:border-error aria-[invalid=true]:bg-danger`;

export const IDLE_PILL_CLASS = "border-muted bg-white hover:bg-soft";

/** On a filter that narrows the list. */
export const ACTIVE_PILL_CLASS = "border-ink bg-mint";

export const TILE_CLASS = "rounded-[1.75rem] bg-white p-5 sm:p-7";

/** The round-cornered square of an icon that opens a tile. */
export const ICON_CLASS =
  "grid size-11 shrink-0 place-items-center rounded-2xl bg-mint text-ink";

export const LABEL_CLASS = "block text-sm font-medium text-ink";

export const SECONDARY_BUTTON_CLASS = `inline-flex min-h-11 cursor-pointer items-center justify-center gap-1.5 rounded-full border border-muted bg-white px-4 py-2 text-sm font-medium text-ink transition-colors hover:bg-soft ${FOCUS} aria-disabled:cursor-progress aria-disabled:text-ink/65 aria-disabled:border-dashed`;

export const PRIMARY_BUTTON_CLASS = `inline-flex min-h-11 cursor-pointer items-center justify-center gap-1.5 rounded-full bg-action px-5 py-2 text-sm font-medium text-ivory transition-colors hover:bg-ink ${FOCUS} aria-disabled:cursor-progress aria-disabled:bg-muted`;

export const LINK_BUTTON_CLASS = `inline-flex min-h-11 min-w-11 cursor-pointer items-center justify-center rounded-full px-2 text-sm font-semibold text-action underline underline-offset-4 hover:bg-white ${FOCUS}`;

export const ERROR_BOX_CLASS =
  "flex items-start gap-2 rounded-2xl border border-error bg-danger px-4 py-3 text-sm leading-6 text-error";

export const NOTICE_BOX_CLASS =
  "flex items-start gap-2 rounded-2xl border border-warning bg-caution px-4 py-3 text-sm leading-6 text-warning";
