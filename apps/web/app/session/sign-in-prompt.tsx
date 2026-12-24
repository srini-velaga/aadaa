import Link from "next/link";

export function SignInPrompt({ subject }: { subject: string }) {
  return (
    <p role="status">
      <Link
        href="/sign-in"
        className="inline-flex min-h-11 items-center font-medium underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        Sign in
      </Link>{" "}
      to see your {subject}.
    </p>
  );
}
