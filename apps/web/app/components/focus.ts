/**
 * Whether someone went on to another part of the page than `place`.
 *
 * A form that is disabled while it waits loses the focus to the page. A click on plain
 * text, and in Safari one on a button, gives it to the element around it, such as `main`.
 * In both cases they are still where they were.
 */
export function wentOnFrom(place: HTMLElement | null) {
  const { activeElement } = document;
  if (!place || !activeElement) return false;
  return !activeElement.contains(place) && !place.contains(activeElement);
}
