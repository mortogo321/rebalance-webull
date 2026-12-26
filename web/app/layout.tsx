import type { Metadata } from "next";
import Link from "next/link";
import { logOut } from "@/app/actions";
import { Form } from "@/components/form";
import { Button } from "@/components/ui";
import { getSupabase } from "@/lib/supabase";
import "@/app/globals.css";

export const metadata: Metadata = {
  title: { default: "Rebalance", template: "%s · Rebalance" },
  description: "Bots that keep a stock portfolio at its target weights",
};

export default async function Layout({ children }: LayoutProps<"/">) {
  const supabase = await getSupabase();
  const { data } = await supabase.auth.getClaims();
  return (
    <html lang="en">
      <body className="min-h-screen">
        <header className="border-b border-border bg-surface">
          <div className="mx-auto flex max-w-4xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 text-sm">
            <Link href="/" prefetch={false} className="text-base font-semibold">
              Rebalance
            </Link>
            {data && (
              <>
                <nav className="order-last flex w-full gap-4 sm:order-none sm:w-auto">
                  <Link href="/" prefetch={false} className="text-muted hover:text-ink">
                    Bots
                  </Link>
                  <Link href="/transactions" prefetch={false} className="text-muted hover:text-ink">
                    Transactions
                  </Link>
                  <Link href="/connection" prefetch={false} className="text-muted hover:text-ink">
                    Webull
                  </Link>
                </nav>
                <span className="ml-auto hidden text-muted sm:inline">{data.claims.email}</span>
                <Form action={logOut} className="ml-auto sm:ml-0">
                  <Button variant="secondary">Log out</Button>
                </Form>
              </>
            )}
          </div>
        </header>
        <main className="mx-auto max-w-4xl space-y-6 px-4 py-8">{children}</main>
      </body>
    </html>
  );
}
