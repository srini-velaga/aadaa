const base = "px-2 text-sm leading-6 text-muted";

/** What a scene covers. Beside the page's title it is still below the scene on phones. */
export const SCENE_NOTE_CLASS = {
  below: base,
  beside:
    base +
    " sm:absolute sm:right-0 sm:bottom-full sm:max-w-[60%] sm:px-0 sm:pb-7 sm:text-right",
};
