const FOCUS =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34]";

export const INPUT_CLASS = `mt-1.5 block min-h-11 w-full min-w-0 rounded-xl border border-[#163e34]/20 bg-white px-3.5 py-2.5 text-sm text-[#163e34] placeholder:text-[#496359] ${FOCUS} disabled:cursor-not-allowed disabled:bg-[#f3f2ed] aria-[invalid=true]:border-[#b9382c] aria-[invalid=true]:bg-[#fff8f7]`;

export const LABEL_CLASS = "block text-sm font-medium text-[#163e34]";

export const SECONDARY_BUTTON_CLASS = `inline-flex min-h-11 cursor-pointer items-center justify-center gap-1.5 rounded-full border border-[#163e34]/20 bg-white px-4 py-2 text-sm font-medium text-[#163e34] transition-colors hover:bg-[#e6eee4] ${FOCUS} aria-disabled:cursor-progress aria-disabled:opacity-70`;

export const PRIMARY_BUTTON_CLASS = `inline-flex min-h-11 cursor-pointer items-center justify-center gap-1.5 rounded-full bg-[#163e34] px-5 py-2 text-sm font-medium text-[#fafaf7] transition-colors hover:bg-[#1f5346] ${FOCUS} aria-disabled:cursor-progress aria-disabled:opacity-70`;

export const ERROR_BOX_CLASS =
  "flex items-start gap-2 rounded-2xl border border-[#c94a3d]/50 bg-[#fdf2f0] px-4 py-3 text-sm leading-6 text-[#8f251b]";

export const NOTICE_BOX_CLASS =
  "flex items-start gap-2 rounded-2xl border border-[#d6a25e]/60 bg-[#faf7f0] px-4 py-3 text-sm leading-6 text-[#6d4c21]";
