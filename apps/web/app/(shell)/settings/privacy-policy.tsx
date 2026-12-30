import Link from "next/link";

export function PrivacyPolicy() {
  return (
    <div className="pb-2">
      <Link
        href="/privacy"
        prefetch={false}
        className="inline-flex min-h-11 items-center rounded-lg font-semibold text-ink underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        Privacy policy
      </Link>
      <p className="text-sm leading-6 text-muted">
        What aadaa stores, why and for how long.
      </p>
    </div>
  );
}
