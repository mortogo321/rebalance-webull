import type { Metadata } from "next";
import Link from "next/link";
import { logIn } from "@/app/actions";
import { LoginPage } from "@/components/login-page";

export const metadata: Metadata = { title: "Log in" };

export default function Page() {
  return (
    <LoginPage title="Log in" action={logIn}>
      New here?{" "}
      <Link href="/signup" className="text-accent underline">
        Create an account
      </Link>
    </LoginPage>
  );
}
