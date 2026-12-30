import { Suspense } from "react";
import { SignInFrame } from "../../components/auth/sign-in-frame";
import { hideOnVercel } from "../hide-on-vercel";
import { PickedScene } from "./auth-preview";

export const metadata = {
  title: "Sign-in preview · aadaa",
  description: "Every sign-in screen with made-up answers.",
};

export default function AuthPreviewPage() {
  hideOnVercel();
  return (
    <SignInFrame>
      <Suspense>
        <PickedScene />
      </Suspense>
    </SignInFrame>
  );
}
