// The artwork of the Ink kit, as in public/aadaa-ink.svg. It is part of the page, because
// a picture could not change to the kit's ivory with the appearance.
const A =
  "M 91 12 Q 91 3 95 3 L 116 3 Q 120 3 120 7 L 120 81 Q 120 90 127 86 C 123 108 99 116 90 97 C 81 105 70 110 55 110 C 24 110 0 86 0 55 C 0 24 24 0 55 0 C 70 0 82 5 91 12 Z M 87 55 C 87 39 75 28 59 28 C 43 28 31 39 31 55 C 31 71 43 82 59 82 C 75 82 87 71 87 55 Z";
const D =
  "M 91 12 L 91 -39 Q 91 -43 95 -43 L 116 -43 Q 120 -43 120 -39 L 120 81 Q 120 90 127 86 C 123 108 99 116 90 97 C 81 105 70 110 55 110 C 24 110 0 86 0 55 C 0 24 24 0 55 0 C 70 0 82 5 91 12 Z M 87 55 C 87 39 75 28 59 28 C 43 28 31 39 31 55 C 31 71 43 82 59 82 C 75 82 87 71 87 55 Z";

export function Wordmark() {
  return (
    <svg
      role="img"
      aria-label="aadaa"
      viewBox="0 0 632 166"
      className="h-8 w-auto min-w-0 fill-wordmark py-1.5 forced-colors:fill-[CanvasText]"
    >
      {[A, A, D, A, A].map((letter, index) => (
        <path
          key={index}
          transform={`translate(${4 + 124 * index} 49)`}
          d={letter}
        />
      ))}
    </svg>
  );
}
