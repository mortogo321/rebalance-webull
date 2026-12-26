import type { Metadata } from "next";
import Link from "next/link";
import { signUp } from "@/app/actions";
import { LoginPage } from "@/components/login-page";

export const metadata: Metadata = { title: "Sign up" };

export default function Page() {
  return (
    <LoginPage title="Sign up" action={signUp} isNew>
      You already have an account?{" "}
      <Link href="/login" className="text-accent underline">
        Log in
      </Link>
    </LoginPage>
  );
}
