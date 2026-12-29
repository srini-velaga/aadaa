import { Suspense } from "react";
import { hideOnVercel } from "../hide-on-vercel";
import { Preview } from "./preview";

export default function Page() {
  hideOnVercel();
  return (
    <Suspense>
      <Preview />
    </Suspense>
  );
}
