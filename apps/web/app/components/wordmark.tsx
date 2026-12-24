import Image from "next/image";

export function Wordmark() {
  return (
    <Image
      src="/aadaa-ink.svg"
      alt="aadaa"
      width={632}
      height={166}
      unoptimized
      className="h-8 w-auto min-w-0 object-contain py-1.5"
    />
  );
}
