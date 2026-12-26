import type { ReactNode } from "react";
import { Form, type FormAction } from "@/components/form";
import { Button, Card, Field } from "@/components/ui";

/** The pages for the login and the sign-up only differ in some words. */
export function LoginPage({
  title,
  action,
  isNew = false,
  children,
}: {
  title: string;
  action: FormAction;
  isNew?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto max-w-sm space-y-6">
      <h1 className="text-balance text-center text-xl font-semibold">
        Bots that keep your portfolio in balance
      </h1>
      <Card title={title}>
        <Form action={action}>
          <Field label="Email" name="email" type="email" autoComplete="email" required />
          <Field
            label="Password"
            name="password"
            type="password"
            autoComplete={isNew ? "new-password" : "current-password"}
            minLength={isNew ? 8 : undefined}
            hint={isNew ? "At least 8 characters" : undefined}
            required
          />
          <Button>{title}</Button>
        </Form>
      </Card>
      <p className="text-center text-sm text-muted">{children}</p>
    </div>
  );
}
