import {
  useEffect,
  useRef,
  type FocusEvent,
  type KeyboardEvent,
  type PointerEvent,
} from "react";

/**
 * Makes a scene a slider over its parts, so a pointer, a finger and the arrow keys all
 * pick one, and screen readers hear it. Null is the scene without a pick.
 */
export function useSceneSlider({
  first = 0,
  last,
  current,
  picked,
  nearest,
  onSelect,
  onHover = onSelect,
}: {
  /** -1 where the arrow keys start before the first part, at the whole. */
  first?: 0 | -1;
  last: number;
  current: number;
  picked: boolean;
  /** The part at a place from 0, the left edge, to 1. */
  nearest: (place: number) => number;
  onSelect: (index: number | null) => void;
  /** Where a click keeps a part, what the mouse only passes over. */
  onHover?: (index: number | null) => void;
}) {
  function pick(event: PointerEvent) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    const hovers =
      event.type === "pointermove" &&
      event.pointerType !== "touch" &&
      !event.buttons;
    (hovers ? onHover : onSelect)(nearest((event.clientX - left) / width));
  }

  function handleKeyDown(event: KeyboardEvent) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const next = Math.min(current + 1, last);
    const previous = Math.max(current - 1, first);
    const targets: Record<string, number | null> = {
      ArrowRight: next,
      ArrowUp: next,
      ArrowLeft: previous,
      ArrowDown: previous,
      Home: first,
      End: last,
      Escape: null,
    };
    if (!Object.hasOwn(targets, event.key)) return;
    event.preventDefault();
    const target = targets[event.key];
    onSelect(target === -1 ? null : target);
  }

  // A part picked by touch stays until the next touch elsewhere, which need not move the
  // focus.
  const scene = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!picked) return;
    function clear({ target }: Event) {
      if (!scene.current?.contains(target as Node)) onSelect(null);
    }
    document.addEventListener("pointerdown", clear);
    return () => document.removeEventListener("pointerdown", clear);
  }, [picked, onSelect]);

  return {
    ref: scene,
    role: "slider",
    tabIndex: 0,
    "aria-orientation": "horizontal" as const,
    "aria-valuemin": first + 1,
    "aria-valuemax": last + 1,
    "aria-valuenow": current + 1,
    onKeyDown: handleKeyDown,
    onPointerDown: pick,
    onPointerMove: pick,
    // A finger always leaves when it lifts.
    onPointerLeave: (event: PointerEvent) => {
      if (event.pointerType !== "touch") onHover(null);
    },
    onPointerCancel: () => onSelect(null),
    onBlur: (event: FocusEvent) => {
      if (event.currentTarget === event.target) onSelect(null);
    },
  };
}
