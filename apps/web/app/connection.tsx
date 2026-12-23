"use client";
import { useActionState } from "react";
import { Activity } from "lucide-react";
import { checkApi } from "./check";

export function Connection() {
  const [online, action, busy] = useActionState<boolean | null>(checkApi, null);
  return (
    <form action={action} className="flex flex-wrap items-center gap-3">
      <span role="status" className="text-sm">
        {busy
          ? "Checking…"
          : online === null
            ? ""
            : online
              ? "API online"
              : "API unavailable"}
      </span>
      <button
        disabled={busy}
        className="flex cursor-pointer items-center gap-2 rounded-full border border-stone-300 bg-white px-4 py-2 text-sm font-medium hover:bg-stone-100 disabled:opacity-60"
      >
        <Activity size={16} aria-hidden />
        Check API
      </button>
    </form>
  );
}
